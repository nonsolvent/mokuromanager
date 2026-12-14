"""Installs and removes the optional parts of the installed app with uv.

Each part is a separate environment in <data>/envs. It is built in a staging
folder, checked, and only then moved into place, so a half-finished install never
counts. uv's download cache is kept until an install succeeds, so a retry resumes.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from . import models
from .colab import Colab
from .layout import MACOS, REQUIREMENTS, WINDOWS, Layout, env_python
from .ocr_service import OcrService
from .processes import kill_tree

PYTORCH_CPU = "https://download.pytorch.org/whl/cpu"
PYTORCH_CUDA = "https://download.pytorch.org/whl/cu128"
MIN_NVIDIA_DRIVER = 525  # the oldest that runs CUDA 12
MIN_NVIDIA_DRIVER_FAST = 580  # the Fast model's ONNX Runtime uses CUDA 13

CHECK_LEGACY = "import torch, torchvision, cv2, jaconv, manga_ocr_cpt.model, mokuro.manga_page_ocr"
# The Fast model's check also downloads its model files (23 MB), so an installed Fast env has them.
# In the worker's order: bokuno.page loads pyclipper before ONNX Runtime. The other way round, ONNX Runtime
# loaded msvcp140 from its own folder first and pyclipper reused it, so the check passed on a fresh Windows
# and the worker then failed there ("DLL load failed while importing _pyclipper").
CHECK_FAST = "import bokuno.page, pyclipper, cv2, onnxruntime; from bokuno import models; paths = models.model_paths()"

def copy_runtime(env: Path) -> None:
    """Puts Microsoft's C++ runtime (from windows-runtime.txt, installed into Scripts) beside every compiled
    module of the env: Python loads an extension's DLLs from the extension's own folder and from Windows', not
    from Scripts or PATH. torch keeps its DLLs in torch/lib. pyclipper (Fast) failed on a fresh Windows without it."""
    runtime = list((env / "Scripts").glob("msvcp140*.dll"))
    if not runtime:
        return
    site = env / "Lib" / "site-packages"
    folders = {pyd.parent for pyd in site.rglob("*.pyd")}
    folders |= {folder for folder in (site / "torch" / "lib", site / "onnxruntime" / "capi") if folder.is_dir()}
    for folder in folders:
        for dll in runtime:
            if not (folder / dll.name).exists():
                shutil.copy2(dll, folder)


# Per variant: environment folder, Python, [(requirements, extra uv arguments)], check, GB free needed.
VARIANTS = {
    "cpu": (
        "local", "3.11",
        [("cpu-torch", ["--index-url", PYTORCH_CPU]), ("cpu", [])],
        CHECK_LEGACY, 5,
    ),
    "cuda": (
        "local", "3.11", [("cuda", [])],
        f"{CHECK_LEGACY}; torch.zeros(1).cuda()", 18,
    ),
    "colab": ("colab", "3.12", [("colab-cli", [])], "import colab_cli.cli", 1),
    # The Fast model: bokuno on ONNX Runtime. The lists pin bokuno to a commit of its GitHub repo.
    "fast-cpu": ("fast", "3.11", [("fast", [])], CHECK_FAST, 1),
    "fast-cuda": ("fast", "3.11", [("fast-cuda", [])], f"{CHECK_FAST}; models.session(paths.det, device='cuda')", 5),
}
if WINDOWS:
    # PyPI's torch is CPU-only there. PyTorch's own CUDA build includes the NVIDIA libraries.
    extras = [("cpu", []), ("windows", []), ("windows-runtime", [])]
    VARIANTS["cpu"] = (*VARIANTS["cpu"][:2], [VARIANTS["cpu"][2][0], *extras], *VARIANTS["cpu"][3:])
    VARIANTS["cuda"] = (
        *VARIANTS["cuda"][:2], [("cuda-torch-windows", ["--index-url", PYTORCH_CUDA]), *extras], *VARIANTS["cuda"][3:]
    )
    VARIANTS["colab"] = (*VARIANTS["colab"][:2], [("colab-cli-windows", [])], *VARIANTS["colab"][3:])
    # The Fast packages need msvcp140 too (pyclipper, ONNX Runtime; copy_runtime). Tested in the Windows 10 VM.
    for name in ("fast-cpu", "fast-cuda"):
        env, python, steps, check, gb = VARIANTS[name]
        VARIANTS[name] = (env, python, [*steps, ("windows-runtime", [])], check, gb)
if MACOS:
    # PyPI's torch is the Mac build. There are none for Intel Macs any more.
    VARIANTS["cpu"] = (*VARIANTS["cpu"][:2], [("torch-macos", []), ("cpu", [])], *VARIANTS["cpu"][3:])
VARIANT_FOR = {"local": "cpu", "nvidia": "cuda", "colab": "colab", "fast": "fast-cpu", "fastNvidia": "fast-cuda"}
FAST_PARTS = ("fast", "fastNvidia")


def engine_of(part: str) -> str:
    return "fast" if part in FAST_PARTS else "legacy"



class Cancelled(Exception):
    pass


def fingerprint(variant: str) -> str:
    """Changes when a new app version needs other packages."""
    digest = hashlib.sha256()
    for name, _ in VARIANTS[variant][2]:
        digest.update((REQUIREMENTS / f"{name}.txt").read_bytes())
    return f"{variant} {digest.hexdigest()}"


def move_folder(source: Path, target: Path) -> None:
    """Windows refuses while a virus scanner or a process that just ended still has a file open."""
    for attempts_left in reversed(range(20)):
        try:
            source.rename(target)
            return
        except PermissionError:
            if not WINDOWS or not attempts_left:
                raise
            time.sleep(0.5)


def kill_with_helpers(process: subprocess.Popen) -> None:
    """uv builds some packages in processes of its own. Left running, they break the next attempt."""
    kill_tree(process)


def folder_megabytes(folder: Path) -> int:
    total = 0
    for parent, _, names in os.walk(folder):
        for name in names:
            try:
                total += os.lstat(os.path.join(parent, name)).st_size
            except FileNotFoundError:
                pass  # uv moves files around while it works
    return total // 1_000_000


def nvidia_gpu(min_driver: int = MIN_NVIDIA_DRIVER) -> tuple[str | None, str | None]:
    """(GPU name, why it can't be used)."""
    tool = shutil.which("nvidia-smi")
    if not tool:
        return None, "No NVIDIA driver found"
    try:
        result = subprocess.run(
            [tool, "--query-gpu=name,driver_version", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=15,
        )
        name, version = result.stdout.splitlines()[0].rsplit(",", 1)
        major = int(version.strip().split(".")[0])
    except (subprocess.TimeoutExpired, OSError, IndexError, ValueError):
        return None, "The NVIDIA driver isn't working"
    if major < min_driver:
        return name, f"The NVIDIA driver is too old ({version.strip()}). Version {min_driver} or newer is needed"
    return name, None


class Installer:
    def __init__(self, layout: Layout, emit: Callable[..., None], ocr: OcrService, colab: Colab):
        self.layout = layout
        self.emit = emit
        self.ocr = ocr
        self.colab = colab
        self.envs = layout.data / "envs"
        self.log_path = layout.data / "setup.log"
        self.lock = threading.Lock()
        self.working: str | None = None
        self.process: subprocess.Popen | None = None
        self.cancelled = False

    # State

    def _installed_as(self, env: str) -> str:
        try:
            return (self.envs / env / ".installed").read_text()
        except FileNotFoundError:
            return ""

    def status(self) -> dict:
        if not self.layout.managed:
            return {"managed": False, "working": None, "parts": {}}
        gpu, problem = nvidia_gpu()
        local, colab = self._installed_as("local"), self._installed_as("colab")
        is_cuda = local.startswith("cuda ")
        variant = "cuda" if is_cuda else "cpu"
        current = local == fingerprint(variant)
        ready = bool(local) and models.models_ready()
        parts = {
            "local": {"installed": ready, "outdated": ready and not is_cuda and not current},
            "nvidia": {
                "installed": ready and is_cuda, "outdated": ready and is_cuda and not current,
                "gpu": gpu, "problem": problem,
            },
            "colab": {"installed": bool(colab), "outdated": bool(colab) and colab != fingerprint("colab")},
        }
        fast = self._installed_as("fast")
        fast_cuda = fast.startswith("fast-cuda ")
        fast_current = fast == fingerprint("fast-cuda" if fast_cuda else "fast-cpu")
        fast_ready = bool(fast) and models.fast_model_ready()
        parts["fast"] = {"installed": fast_ready, "outdated": fast_ready and not fast_cuda and not fast_current}
        if gpu and not problem:
            # Same GPU, but CUDA 13 wants a newer driver than the Legacy model's CUDA 12.
            problem = nvidia_gpu(MIN_NVIDIA_DRIVER_FAST)[1]
        parts["fastNvidia"] = {
            "installed": fast_ready and fast_cuda, "outdated": fast_ready and fast_cuda and not fast_current,
            "gpu": gpu, "problem": problem,
        }
        if MACOS:
            # Neither PyTorch nor ONNX Runtime has a CUDA build for Macs, not even for external GPUs.
            del parts["nvidia"], parts["fastNvidia"]
        return {"managed": True, "working": self.working, "parts": parts}

    def check_ready(self, target: str, engine: str = "legacy") -> None:
        if not self.layout.managed:
            return
        env = "colab" if target == "colab" else "fast" if engine == "fast" else "local"
        if self.working and VARIANTS[VARIANT_FOR[self.working]][0] == env:
            raise ValueError("Wait for the setup to finish first.")
        if not self._installed_as(env):
            name = {"colab": "Colab", "fast": "Local processing with the Fast model", "local": "Local processing"}[env]
            raise ValueError(f"{name} isn't set up yet.")

    # Changes

    def _begin(self, part: str) -> None:
        if not self.layout.managed:
            raise ValueError("This copy runs from its project folder and manages its packages there.")
        if part not in VARIANT_FOR:
            raise ValueError(f"Unknown part: {part}")
        with self.lock:
            if self.working:
                raise ValueError("Another setup step is still running.")
            self.working = part
            self.cancelled = False
        in_use = self.ocr.colab_in_use() if part == "colab" else self.ocr.local_in_use(engine_of(part))
        if in_use:
            self.working = None
            raise ValueError("Wait for the running jobs to finish first.")

    def install(self, part: str) -> dict:
        self._begin(part)
        try:
            self._build(VARIANT_FOR[part])
            if part in FAST_PARTS:
                if not models.fast_model_ready():  # deleted since the install, which downloads it
                    self._say(part, "Downloading the OCR model")
                    self._run(
                        [env_python(self.envs / "fast"), "-c", "from bokuno import models; models.model_paths()"],
                        "Could not download the OCR model",
                    )
            elif part != "colab" and not models.models_ready():
                self._say(part, "Downloading the OCR models")
                self._run([sys.executable, "-m", "mokuro_backend.models"], "Could not download the OCR models")
        except Cancelled:
            return {"cancelled": True}
        finally:
            self.working = None
        return {"cancelled": False}

    def remove(self, part: str) -> None:
        """Removing NVIDIA support goes back to the CPU version."""
        if part in ("nvidia", "fastNvidia"):
            self.install("fast" if part == "fastNvidia" else "local")
            return
        self._begin(part)
        try:
            if part == "colab":
                self.ocr.release_colab()
                if self.colab.email:
                    self.colab.disconnect()
            elif part == "fast":
                self.ocr.stop_idle_worker("fast")
                shutil.rmtree(models.fast_repo_dir(), ignore_errors=True)
            else:
                # Only the Legacy model's files: the Fast model's live in the same folder.
                self.ocr.stop_idle_worker("legacy")
                models.DETECTOR_PATH.unlink(missing_ok=True)
                shutil.rmtree(models.legacy_repo_dir(), ignore_errors=True)
                shutil.rmtree(models.repo_dir(models.OLD_LEGACY_REPO), ignore_errors=True)
            self._discard(self.envs / VARIANTS[VARIANT_FOR[part]][0])
        finally:
            self.working = None

    def cancel(self) -> None:
        with self.lock:
            self.cancelled = True
            if self.process:
                kill_with_helpers(self.process)

    # Internals

    def _say(self, part: str | None, text: str) -> None:
        self.emit("setup.progress", part=part, text=text, done=0, total=0)

    def _run(self, command: list, failure: str) -> None:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("UV_", "PIP_")) and k != "VIRTUAL_ENV"}
        env.update(
            UV_CACHE_DIR=str(self.layout.data / "uv-cache"),
            UV_PYTHON_INSTALL_DIR=str(self.layout.data / "python"),
            UV_NO_CONFIG="1",
            UV_HTTP_TIMEOUT="120",
            HF_HUB_DISABLE_PROGRESS_BARS="1",  # models.py reports its own progress
        )
        with self.lock:
            if self.cancelled:
                raise Cancelled
            process = self.process = subprocess.Popen(
                [str(c) for c in command], env=env, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                start_new_session=True,  # its own group, see kill_with_helpers
            )
        last = ""
        finished = threading.Event()

        def report_size() -> None:
            # uv prints nothing during one long download, which would look stuck.
            while not finished.wait(2):
                size = folder_megabytes(self.layout.data / "uv-cache")
                if last and not finished.is_set():
                    self._say(self.working, f"{last} ({size} MB so far)")

        if command[0] == self.layout.uv:
            threading.Thread(target=report_size, daemon=True).start()
        with self.log_path.open("a", encoding="utf-8") as log:
            for line in process.stdout:
                if line.startswith("progress "):
                    done, total = map(int, line.split()[1:])
                    self.emit("setup.progress", part=self.working, text="Downloading the OCR models", done=done, total=total)
                    continue
                log.write(line)
                if line.strip():
                    last = line.strip()
                    self._say(self.working, last)
        process.wait()
        finished.set()
        with self.lock:
            self.process = None
        if self.cancelled:
            raise Cancelled
        if process.returncode != 0:
            raise RuntimeError(f"{failure}: {last}. See {self.log_path}")

    def _build(self, variant: str) -> None:
        env, python, steps, check, gigabytes = VARIANTS[variant]
        if self._installed_as(env) == fingerprint(variant):
            return
        self.envs.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(self.envs).free / 1e9
        if free < gigabytes:
            raise RuntimeError(f"This needs about {gigabytes} GB of free space while installing, and {free:.1f} GB is left")

        # What an interrupted build left behind. uv would go on from there and install cut-off files as if they were fine.
        for pattern in ("sdists-*", "builds-*"):
            for folder in (self.layout.data / "uv-cache").glob(pattern):
                shutil.rmtree(folder, ignore_errors=True)
        staging = self.envs / f".new-{env}"
        shutil.rmtree(staging, ignore_errors=True)
        uv = self.layout.uv
        try:
            self._say(self.working, f"Installing Python {python}")
            self._run([uv, "venv", "--relocatable", "--managed-python", "--python", python, staging], "Could not install Python")
            for name, extra in steps:
                self._run(
                    [uv, "pip", "install", "--python", env_python(staging), "--no-deps", *extra,
                     "-r", REQUIREMENTS / f"{name}.txt"],
                    "Could not install the packages",
                )
            if WINDOWS:
                copy_runtime(staging)
            self._say(self.working, "Checking that it works")
            self._run([env_python(staging), "-c", check], "The installed packages don't work on this computer")
            (staging / ".installed").write_text(fingerprint(variant))
            if env in ("local", "fast"):
                self.ocr.stop_idle_worker("fast" if env == "fast" else "legacy")
            self._discard(self.envs / env)
            move_folder(staging, self.envs / env)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(self.layout.data / "uv-cache", ignore_errors=True)

    def _discard(self, folder: Path) -> None:
        """Rename first, so an interrupted delete can't leave something that looks installed."""
        trash = self.envs / f".old-{folder.name}"
        shutil.rmtree(trash, ignore_errors=True)
        if folder.exists():
            move_folder(folder, trash)
            shutil.rmtree(trash, ignore_errors=True)
