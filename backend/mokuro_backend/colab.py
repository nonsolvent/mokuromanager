"""Runs OCR on a free Google Colab GPU through Google's official `colab` CLI.

The CLI needs Python 3.12, so it has its own environment and is only ever run as
a subprocess. Colab produces the per-page files: in our mokuro fork's _ocr_cpt cache for the
Legacy model, in bokuno's _ocr_bokuno for the Fast one. finish.py (Legacy) or bokuno
(Fast) then builds the .mokuro and .html from them on this computer.

A machine is set up for one kind of job: (engine, machine), where machine is "gpu" (a T4) or
"cpu". The Legacy model only runs on the GPU. A job of another kind gets a new machine.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
import zipfile
from collections import deque
from pathlib import Path
from typing import Callable

from natsort import natsorted

from . import models
from .layout import REQUIREMENTS, WINDOWS, env_colab
from .library import PAGE_EXTS
# On Windows colab.exe is a launcher: killing only it would leave the real CLI running.
from .processes import kill_tree, new_group

GPU = "T4"  # the only GPU on the free tier
MACHINES = ("gpu", "cpu")
PART_BYTES = 16 * 1024 * 1024
COLAB_URL = "https://colab.research.google.com/"
# The machine sends a heartbeat every few seconds, so a longer silence means it's gone.
SILENCE_SECONDS = 180
# Heartbeats without any output for this long mean the work itself is stuck.
STUCK_SECONDS = 900
COMMAND_SECONDS = 600
# What each engine needs on the machine besides its packages (the Fast list brings bokuno from GitHub).
# colab_fast_worker reuses colab_worker's plumbing.
REMOTE_FILES = {
    "legacy": ("colab_worker.py", "protocol.py"),
    "fast": ("colab_fast_worker.py", "colab_worker.py", "protocol.py"),
}
WORKER = {"legacy": "colab_worker.py", "fast": "colab_fast_worker.py"}
CACHE_DIR = {"legacy": "_ocr_cpt", "fast": "_ocr_bokuno"}


def requirements_for(engine: str, machine: str) -> str:
    """The same package versions as local processing with that engine."""
    if engine == "legacy":
        return "cuda"
    return "fast-cuda" if machine == "gpu" else "fast"


def describe(machine: str) -> str:
    return f"{GPU} GPU" if machine == "gpu" else "CPU"
SIGN_IN_PROMPT = "To authorize colab-cli"

# Waits for a process to end, if one is given, then stops a machine: <pid> <colab> <session>.
STOP_SCRIPT = 'while [ -n "$1" ] && kill -0 "$1" 2>/dev/null; do sleep 1; done; exec "$2" stop -s "$3"'
STOP_SCRIPT_WINDOWS = """
import ctypes, subprocess, sys
from ctypes import wintypes
pid, cli, session = sys.argv[1:]
if pid:
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = wintypes.HANDLE, wintypes.DWORD
    SYNCHRONIZE, INFINITE = 0x00100000, 0xFFFFFFFF
    process = kernel32.OpenProcess(SYNCHRONIZE, False, int(pid))
    if process:
        kernel32.WaitForSingleObject(process, INFINITE)
subprocess.Popen([cli, "stop", "-s", session])
"""

SETUP_CODE = """
import os, shutil, subprocess, sys, tempfile
env = {k: v for k, v in os.environ.items() if not k.startswith("UV_") and k != "PYTHONPATH"}
if not shutil.which("uv"):
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "uv"], check=True)
for command in (
    ["uv", "venv", "--clear", "--python", "3.11", "/content/mm_venv"],
    ["uv", "pip", "install", "--python", "/content/mm_venv/bin/python", "--no-deps", "-r", "/content/mm_requirements.txt"],
):
    with tempfile.NamedTemporaryFile("w") as log, open(log.name, errors="replace") as output:
        process = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT)
        running = True
        while running:
            try:
                process.wait(5)
                running = False
            except subprocess.TimeoutExpired:
                pass
            print(output.read(), end="")
            print('\\n{"event": "alive", "data": {}}', flush=True)
    if process.returncode:
        raise SystemExit(1)
"""

RUN_CODE = """
import os, shutil, subprocess, sys, zipfile
job, parts, worker, args = {job!r}, {parts!r}, {worker!r}, {args!r}
folder = "/content/" + job
os.makedirs(folder, exist_ok=True)
try:
    for part in parts:
        with zipfile.ZipFile("/content/" + part) as zf:
            zf.extractall(folder)
        os.remove("/content/" + part)
    env = {{k: v for k, v in os.environ.items() if k != "PYTHONPATH"}}
    env["TOKENIZERS_PARALLELISM"] = "false"
    with open("/content/mm_worker.log", "w+") as log:
        worker = subprocess.Popen(
            ["/content/mm_venv/bin/python", "/content/" + worker, folder, *args],
            env=env, stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf-8",
        )
        for line in worker.stdout:
            print(line, end="", flush=True)
        if worker.wait():
            log.seek(0)
            print(log.read()[-4000:], file=sys.stderr)
            raise SystemExit(1)
finally:
    shutil.rmtree(folder, ignore_errors=True)
"""


class ColabError(Exception):
    """Colab itself failed, so other jobs waiting for it would fail too."""

    # Opening Colab in a browser might fix it.
    open_colab = False


class MaybeTermsError(ColabError):
    """Google answers the same way when the terms aren't accepted and when it's out of machines."""

    open_colab = True


class PageError(Exception):
    """One image can't be read. Colab is fine."""


class Cancelled(Exception):
    pass


def page_paths(folder: Path) -> list[Path]:
    """The images mokuro will OCR, as in mokuro.volume.Volume.get_img_paths."""
    images = natsorted(
        p.relative_to(folder) for p in folder.glob("**/*") if p.is_file() and p.suffix.lower() in PAGE_EXTS
    )
    return list({p.with_suffix(""): p for p in images}.values())


def cache_path(folder: Path, page: Path, engine: str = "legacy") -> Path:
    return (folder.parent / CACHE_DIR[engine] / folder.name / page).with_suffix(".json")


def is_cached(folder: Path, page: Path, engine: str = "legacy") -> bool:
    try:
        data = json.loads(cache_path(folder, page, engine).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return False
    # As the fork and bokuno decide when resuming: only pages of the same model version count.
    engine_id, revision = (
        (models.LEGACY_ENGINE_ID, models.LEGACY_REVISION) if engine == "legacy" else ("bokuno", models.FAST_REVISION)
    )
    stamp = data.get("ocr_engine") if isinstance(data, dict) else None
    return isinstance(stamp, dict) and stamp.get("id") == engine_id and stamp.get("model_revision") == revision


def save_page(folder: Path, page: Path, text: str, engine: str = "legacy") -> None:
    data = json.loads(text)
    if not isinstance(data, dict) or "blocks" not in data:
        raise ColabError("Colab sent back an unreadable page")
    target = cache_path(folder, page, engine)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    partial.write_text(text, encoding="utf-8")
    partial.replace(target)


def split_parts(folder: Path, pages: list[tuple[str, Path]]) -> list[list[tuple[str, Path]]]:
    """Group pages into uploads of about PART_BYTES, as each is sent in one request."""
    parts: list[list[tuple[str, Path]]] = []
    size = 0
    for item in pages:
        bytes_ = (folder / item[1]).stat().st_size
        if not parts or size + bytes_ > PART_BYTES:
            parts.append([])
            size = 0
        parts[-1].append(item)
        size += bytes_
    return parts


def explain(output: str) -> str:
    if SIGN_IN_PROMPT in output:
        return "Your Google sign-in has expired. Connect your account again"
    if "Allocation refused" in output or "Backend rejected" in output:
        return "Colab has no free GPU for you right now. This is usually a temporary usage limit"
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return lines[-1].removeprefix("[colab] ") if lines else "Colab stopped without an explanation"


def failure(output: str) -> ColabError:
    if "Colab Terms of Service" in output:
        return MaybeTermsError(
            "Colab couldn't start a GPU machine. Either this account hasn't accepted Colab's terms yet, "
            "or no machine is free. Google doesn't say which. If you've never used Colab, open it and accept the terms"
        )
    return ColabError(explain(output))


class Colab:
    def __init__(
        self, state_dir: Path, cli: Path | None = None, emit: Callable[..., None] = lambda event, /, **data: None
    ):
        self.emit = emit
        self.log_lines: deque[str] = deque(maxlen=300)
        self.last_output = 0.0
        self.state_dir = state_dir
        self.cli = cli or env_colab(state_dir / "colab-venv")
        # Holds the CLI's session tokens and history, apart from any personal use of it.
        self.home = state_dir / "colab-home"
        self.log_path = state_dir / "colab.log"
        self.email: str | None = None
        self.session: str | None = None
        self.kind: tuple[str, str] | None = None  # (engine, machine) the machine is set up for
        self.ready = False
        self.broken = False
        self.watchers: dict[str, subprocess.Popen] = {}  # per running machine: the process that stops it if the app dies
        self.process: subprocess.Popen | None = None
        self.interruptible = True
        self.cancelled = False
        self.lock = threading.Lock()
        self.login: subprocess.Popen | None = None
        self.login_lock = threading.Lock()

    def log(self, text: str) -> None:
        """Add to the log shown in the app."""
        self.last_output = time.monotonic()
        for line in text.splitlines():
            if line.strip():
                line = f"{time.strftime('%H:%M:%S')}  {line.rstrip()}"
                self.log_lines.append(line)
                self.emit("colab.log", line=line)

    def logs(self) -> list[str]:
        return list(self.log_lines)

    def open_site(self) -> None:
        webbrowser.open(COLAB_URL)

    # Account

    def installed(self) -> bool:
        return self.cli.is_file()

    def _env(self) -> dict[str, str]:
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        env.update(PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
        env["USERPROFILE" if WINDOWS else "HOME"] = str(self.home)
        return env

    def status(self) -> dict:
        if self.installed() and self.email is None:
            try:
                result = subprocess.run(
                    [self.cli, "whoami"], env=self._env(), stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60,
                )
                if result.returncode == 0:
                    self._signed_in(result.stdout)
            except subprocess.TimeoutExpired:
                pass
        return {"installed": self.installed(), "email": self.email}

    def _signed_in(self, output: str) -> None:
        match = re.search(r"Email\s*:\s*(\S+@\S+)", output)
        self.email = match.group(1) if match else "Google account"

    def connect(self) -> dict:
        """Open Google's sign-in page. The code it shows goes to submit_code."""
        if not self.installed():
            raise ColabError("The Colab tool isn't installed")
        self.cancel_connect()
        with self.login_lock:
            login = self.login = subprocess.Popen(
                [self.cli, "whoami"], env=self._env(), stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", **new_group(),
            )
        output = ""
        for line in login.stdout:
            output += line
            if line.strip().startswith("https://accounts.google.com/"):
                webbrowser.open(line.strip())
                return {"needsCode": True, "email": None}
        if login.wait() != 0:
            raise ColabError(explain(output))
        self._signed_in(output)
        return {"needsCode": False, "email": self.email}

    def submit_code(self, code: str) -> dict:
        with self.login_lock:
            login, self.login = self.login, None
        if login is None or login.poll() is not None:
            raise ColabError("The sign-in has timed out. Start again")
        try:
            output, _ = login.communicate(code.strip() + "\n", timeout=120)
        except subprocess.TimeoutExpired:
            kill_tree(login)
            login.wait()
            raise ColabError("Google didn't answer in time. Start again") from None
        if "Could not save the OAuth token" in output:
            raise ColabError(
                "The sign-in couldn't be saved in Windows Credential Manager" if WINDOWS
                else "The sign-in couldn't be saved because your system keyring is locked or missing"
            )
        if login.returncode != 0:
            raise ColabError("Google didn't accept that code. Start again to get a new one")
        self._signed_in(output)
        return {"email": self.email}

    def cancel_connect(self) -> None:
        with self.login_lock:
            login, self.login = self.login, None
        if login and login.poll() is None:
            kill_tree(login)
            login.wait()

    def disconnect(self) -> None:
        result = subprocess.run(
            [self.cli, "logout"], env=self._env(), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60,
        )
        if result.returncode != 0:
            raise ColabError(explain(result.stdout))
        self.email = None

    # Running a volume. Called from the job thread, except cancel().

    def begin(self) -> None:
        self.cancelled = False

    def cancel(self) -> None:
        with self.lock:
            self.cancelled = True
            # Killing `colab new` could leave a machine running that nobody knows about.
            if self.process and self.interruptible:
                kill_tree(self.process)

    def _command(
        self,
        *args: str,
        code: str | None = None,
        on_event: Callable[[str, dict], None] | None = None,
        interruptible: bool = True,
    ) -> None:
        # exec streams OCR results on stdout, so its stderr is kept apart.
        with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as errors:
            with self.lock:
                if self.cancelled:
                    raise Cancelled
                self.interruptible = interruptible
                process = self.process = subprocess.Popen(
                    [self.cli, *args], env=self._env(),
                    stdin=subprocess.PIPE if code else subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=errors, text=True, encoding="utf-8", **new_group(),
                )
            # Commands are bounded here: exec by silence (the machine sends a heartbeat every 5 s), the
            # others by time. exec's own --timeout isn't enough: the CLI was seen to lose its connection
            # and then wait forever without printing anything.
            timed_out = threading.Event()
            silent = threading.Event()
            finished = threading.Event()
            last_line = [time.monotonic()]

            def give_up() -> None:
                timed_out.set()
                kill_tree(process)

            def watch_silence() -> None:
                while not finished.wait(1):
                    if time.monotonic() - last_line[0] > SILENCE_SECONDS:
                        silent.set()
                        kill_tree(process)
                        return

            timer = threading.Timer(COMMAND_SECONDS, give_up) if code is None else None
            if timer:
                timer.start()
            else:
                threading.Thread(target=watch_silence, daemon=True).start()
            output = ""
            try:
                if code:
                    try:
                        process.stdin.write(code)
                        process.stdin.close()
                    except BrokenPipeError:
                        pass  # it exited early; the exit code below says why
                for line in process.stdout:
                    last_line[0] = time.monotonic()
                    if line.startswith('{"event"'):
                        self._on_event(json.loads(line), on_event)
                    else:
                        output += line
                        if code:
                            self.log(line)
            except BaseException:
                # Only here: a command that worked can still be exiting after its output ends, above all on Windows.
                if code:
                    kill_tree(process)
                raise
            finally:
                finished.set()
                if timer:
                    timer.cancel()
                process.wait()
                with self.lock:
                    self.process = None
                errors.seek(0)
                output += errors.read()
                with self.log_path.open("a", encoding="utf-8") as log:
                    log.write(f"$ colab {args[0]} (exit {process.returncode})\n{output}\n")
        if self.cancelled:
            raise Cancelled
        if silent.is_set():
            error = ColabError("Lost the connection to Colab")
            self.log(f"Failed: {error} (nothing arrived for {SILENCE_SECONDS // 60} minutes)")
            raise error
        if process.returncode != 0:
            if SIGN_IN_PROMPT in output:
                self.email = None
            if timed_out.is_set():
                error = ColabError(f"Google didn't answer within {COMMAND_SECONDS // 60} minutes")
            else:
                error = failure(output)
            self.log(f"Failed: {error}")
            raise error

    def _on_event(self, message: dict, on_event: Callable[[str, dict], None] | None) -> None:
        event, data = message["event"], message["data"]
        if event == "alive":
            if time.monotonic() - self.last_output > STUCK_SECONDS:
                raise ColabError(f"Colab was connected but did nothing for {STUCK_SECONDS // 60} minutes")
            self.emit("colab.alive")
        elif event == "log":
            self.log(data["text"])
        elif on_event:
            on_event(event, data)

    def _upload(self, local: Path, name: str) -> None:
        self._command("upload", "-s", self.session, str(local), f"content/{name}")

    def _prepare_machine(self, on_state: Callable[[str], None], engine: str, machine: str) -> None:
        if self.ready and self.kind != (engine, machine):
            self.log(f"This job needs a {describe(machine)} machine with the {engine.title()} model. Replacing the current one")
            self.release(keep=False)
        if self.ready:
            try:
                self._command("status", "-s", self.session)
                return
            except ColabError:
                # Google removes idle machines, so this is normal after a long break.
                self.log("The previous machine is gone. Starting a new one")
                self.release(keep=False)
        on_state("starting")
        self.log(f"Asking Google for a free {describe(machine)} machine")
        self.session = f"mokuro-{uuid.uuid4().hex[:8]}"
        accelerator = ["--gpu", GPU] if machine == "gpu" else []  # no flag: a CPU machine
        self._command("new", "-s", self.session, *accelerator, interruptible=False)
        # Stops the machine even if this process is killed or crashes. Ended when the machine is stopped.
        self.watchers[self.session] = self._stop_detached(self.session, os.getpid())
        self.emit("colab.machine", on=True)
        on_state("installing")
        self.log("Machine started. " + ("Installing mokuro" if engine == "legacy" else "Installing the Fast model"))
        self._upload(REQUIREMENTS / f"{requirements_for(engine, machine)}.txt", "mm_requirements.txt")
        for name in REMOTE_FILES[engine]:
            self._upload(Path(__file__).with_name(name), name)
        self._command("exec", "-s", self.session, "--timeout", str(SILENCE_SECONDS), code=SETUP_CODE)
        self.log("Installation finished")
        self.kind = (engine, machine)
        self.ready = True

    def process_volume(
        self,
        folder: Path,
        on_state: Callable[[str], None],
        on_upload: Callable[[int, int], None],
        on_page: Callable[[int, int], None],
        engine: str = "legacy",
        machine: str = "gpu",
        workers: int = 1,
    ) -> None:
        """Fill in the volume's missing cached pages, with the Legacy or the Fast model.
        workers (Fast only): 1, or 0 for one page at a time per CPU of the machine (decided there)."""
        if engine == "legacy":
            machine = "gpu"  # mokuro on a 2-core Colab CPU would be slower than almost any computer
        if machine not in MACHINES:
            raise ValueError(f"Unknown Colab machine: {machine}")
        try:
            self._process_volume(folder, on_state, on_upload, on_page, engine, machine, workers)
        except PageError:
            raise
        except BaseException:
            self.broken = True
            raise

    def _process_volume(self, folder, on_state, on_upload, on_page, engine, machine, workers=1) -> None:
        pages = page_paths(folder)
        missing = [p for p in pages if not is_cached(folder, p, engine)]
        done = len(pages) - len(missing)
        on_page(done, len(pages))
        if not missing:
            return
        self._prepare_machine(on_state, engine, machine)

        # Numbered names keep titles and folder names off the remote machine.
        waiting = {f"{i:06d}": page for i, page in enumerate(missing)}
        job = f"mm_{uuid.uuid4().hex[:8]}"
        on_state("uploading")
        on_upload(0, len(missing))
        uploaded = 0
        names = []
        parts = split_parts(folder, list(waiting.items()))
        for number, part in enumerate(parts):
            size = sum((folder / page).stat().st_size for _, page in part) / 1e6
            self.log(f"Uploading part {number + 1} of {len(parts)} ({len(part)} pages, {size:.1f} MB)")
            # Windows may still have the file open right after a cancel. The next start deletes leftovers.
            with tempfile.TemporaryDirectory(
                prefix="upload-", dir=self.state_dir, ignore_cleanup_errors=True
            ) as temp:
                archive = Path(temp) / "part.zip"
                with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as zf:
                    for key, page in part:
                        zf.write(folder / page, key + page.suffix.lower())
                names.append(f"{job}_{number}.zip")
                self._upload(archive, names[-1])
            uploaded += len(part)
            on_upload(uploaded, len(missing))

        on_state("loading")
        self.log("Upload finished. Loading the OCR models")

        def on_event(event: str, data: dict) -> None:
            nonlocal done
            if event == "ready":
                self.log("Models loaded. Reading pages")
                on_state("running")
            elif event == "page":
                page = waiting.get(data["page"])
                if page is None:
                    raise ColabError("Colab sent back a page that wasn't asked for")
                save_page(folder, page, data["text"], engine)
                del waiting[data["page"]]
                done += 1
                self.log(f"Finished page {done} of {len(pages)}")
                on_page(done, len(pages))
            elif event == "invalid":
                raise PageError(f"{waiting.get(data['page'], 'A page')}: {data['error']}")
            elif event == "failed":
                raise ColabError(data["error"])

        self._command(
            "exec", "-s", self.session, "--timeout", str(SILENCE_SECONDS),
            # The Fast worker is told the device: on a GPU machine it fails rather than quietly use the CPU.
            code=RUN_CODE.format(
                job=job, parts=names, worker=WORKER[engine],
                args=[] if engine == "legacy" else ["cuda" if machine == "gpu" else "cpu", str(workers)],
            ),
            on_event=on_event,
        )
        if waiting:
            raise ColabError("Colab stopped before every page was finished")

    # Giving the machine back

    def release(self, keep: bool) -> str | None:
        """Stop the machine, or with keep only a broken one. Returns any problem."""
        if self.session is None or (keep and not self.broken):
            return None
        session, self.session = self.session, None
        self.ready = self.broken = False
        self.kind = None
        self.log("Shutting down the Colab machine")
        self.emit("colab.machine", on=False)
        try:
            result = subprocess.run(
                [self.cli, "stop", "-s", session], env=self._env(), stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120,
            )
            output, stopped = result.stdout, result.returncode == 0 or "not found" in result.stdout
        except subprocess.TimeoutExpired:
            output, stopped = "timed out", False
        with self.log_path.open("a", encoding="utf-8") as log:
            log.write(f"$ colab stop\n{output}\n")
        if not stopped:
            return (
                "The Colab machine may still be running and using your free quota. "
                "You can end it at colab.research.google.com under Runtime > Manage sessions."
            )
        self.log("Machine shut down")
        watcher = self.watchers.pop(session, None)
        if watcher:
            kill_tree(watcher)
            watcher.wait()
        # The CLI records everything it ran, including the OCR text.
        (self.home / ".config/colab-cli/history" / f"{session}.jsonl").unlink(missing_ok=True)
        return None

    def _stop_detached(self, session: str, after_pid: int | None = None) -> subprocess.Popen:
        """Stop a machine from a process that outlives the app."""
        if WINDOWS:
            # Not the Colab tool's own Python: Windows couldn't update or remove that folder while it waits.
            command = [sys.executable, "-c", STOP_SCRIPT_WINDOWS]
            options = {"creationflags": subprocess.CREATE_NO_WINDOW, "cwd": self.state_dir}
        else:
            command = ["/bin/sh", "-c", STOP_SCRIPT, "sh"]
            options = {"start_new_session": True}
        return subprocess.Popen(
            [*command, str(after_pid or ""), str(self.cli), session], env=self._env(),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options,
        )

    def shutdown(self) -> None:
        self.cancel()
        with self.lock:
            # Only `colab new` is still alive here. Its machine can be stopped once it exists.
            pid = self.process.pid if self.process and not self.interruptible else None
        session = self.session
        if session:
            self._stop_detached(session, pid)
        with self.login_lock:
            if self.login:
                kill_tree(self.login)

    def clean_up_after_crash(self) -> None:
        """Stop machines and delete uploads left by an app that didn't exit normally."""
        for leftover in self.state_dir.glob("upload-*"):
            shutil.rmtree(leftover, ignore_errors=True)
        shutil.rmtree(self.home / ".config/colab-cli/history", ignore_errors=True)
        try:
            sessions = json.loads((self.home / ".config/colab-cli/sessions.json").read_text())
        except (FileNotFoundError, ValueError):
            return
        if self.installed():
            for session in sessions:
                self._stop_detached(session)
