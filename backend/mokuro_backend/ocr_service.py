"""Queue of OCR jobs, run one at a time in a separate worker process or on Colab."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import traceback
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from .colab import Cancelled, Colab, ColabError
from .library import mokuro_path
from .models import models_ready

# Frees the worker's memory after this long with nothing to do.
IDLE_SECONDS = 300
ACTIVE_STATES = ("queued", "starting", "installing", "uploading", "loading", "running", "rendering")
TARGETS = ("local", "colab")


@dataclass
class Job:
    path: str
    name: str
    target: str = "local"
    state: str = "queued"
    done: int = 0
    total: int = 0
    uploaded: int = 0
    toUpload: int = 0
    error: str | None = None
    openColab: bool = False


class OcrService:
    def __init__(
        self, log_path: Path, emit: Callable[..., None], on_finished: Callable[[], None], colab: Colab,
        local_python: Path = Path(sys.executable),
    ):
        self.log_path = log_path
        self.emit = emit
        self.on_finished = on_finished
        self.colab = colab
        self.local_python = local_python
        self.colab_lock = threading.Lock()  # held while using or stopping the Colab machine
        self.on_colab = False
        self.jobs: list[Job] = []
        self.condition = threading.Condition()
        self.worker: subprocess.Popen | None = None
        self.device: str | None = None
        self.cancelling: str | None = None
        threading.Thread(target=self._run, daemon=True).start()

    # Called from request threads

    def enqueue(self, folder: Path, target: str = "local") -> None:
        if target not in TARGETS:
            raise ValueError(f"Unknown processing option: {target}")
        path = str(folder)
        if mokuro_path(folder).exists():
            raise ValueError(f"{folder.name} already has a .mokuro file")
        with self.condition:
            if self._active_job(path):
                raise ValueError(f"{folder.name} is already queued")
            self.jobs = [j for j in self.jobs if j.path != path]
            job = Job(path=path, name=folder.name, target=target)
            self.jobs.append(job)
            self.condition.notify_all()
        self._publish(job)

    def cancel(self, path: str) -> None:
        with self.condition:
            job = self._active_job(path)
            if job is None:
                return
            if job.state == "queued":
                job.state = "cancelled"
            else:
                self.cancelling = path
                if self.on_colab:
                    self.colab.cancel()
                elif self.worker:
                    self.worker.kill()
        self._publish(job)

    def dismiss(self, path: str) -> None:
        with self.condition:
            self.jobs = [j for j in self.jobs if j.path != path or j.state in ACTIVE_STATES]

    def snapshot(self) -> list[dict]:
        with self.condition:
            return [asdict(j) for j in self.jobs]

    def busy_paths(self) -> list[Path]:
        with self.condition:
            return [Path(j.path) for j in self.jobs if j.state in ACTIVE_STATES]

    def local_in_use(self) -> bool:
        with self.condition:
            return any(j.target == "local" and j.state in ACTIVE_STATES for j in self.jobs)

    def stop_idle_worker(self) -> None:
        """For replacing or removing the packages it has loaded. Only while no local job exists."""
        if self.worker:
            self.worker.kill()
            self.worker.wait()
        self.device = None

    def colab_in_use(self) -> bool:
        with self.condition:
            return self.on_colab or any(j.target == "colab" and j.state in ACTIVE_STATES for j in self.jobs)

    def shutdown(self) -> None:
        self.colab.shutdown()
        if self.worker:
            self.worker.kill()

    # Internals

    def _active_job(self, path: str) -> Job | None:
        return next((j for j in self.jobs if j.path == path and j.state in ACTIVE_STATES), None)

    def _publish(self, job: Job) -> None:
        self.emit("job.updated", **asdict(job))

    def _start_worker(self) -> subprocess.Popen:
        env = dict(os.environ)
        if models_ready():
            # Skips Hugging Face's network checks when loading.
            env["HF_HUB_OFFLINE"] = "1"
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("ab") as log:
            return subprocess.Popen(
                [self.local_python, "-m", "mokuro_backend.ocr_worker"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=log,
                env=env,
                text=True,
                encoding="utf-8",
                bufsize=1,
            )

    def _stop_worker(self) -> None:
        if self.worker:
            self.worker.kill()
            self.worker.wait()
            self.worker = None

    def _run(self) -> None:
        while True:
            with self.condition:
                job = next((j for j in self.jobs if j.state == "queued"), None)
                if job is None:
                    timeout = IDLE_SECONDS if self.worker else None
                    self.condition.wait(timeout)
                    job = next((j for j in self.jobs if j.state == "queued"), None)
                    if job is None:
                        self._stop_worker()
                        continue
                job.state = "starting" if job.target == "colab" else "loading"
            self._publish(job)
            try:
                if job.target == "local":
                    self._process(job)
                elif self._process_on_colab(job):
                    self._write_outputs(job)
            except Exception as e:
                # This thread runs every job, so it has to survive.
                traceback.print_exc()
                self._finish_crashed(job, f"{type(e).__name__}: {e}")
            self._publish(job)
            self.on_finished()
            # A healthy machine stays on for the next volume until the app closes.
            self._release_colab(keep=True)

    def _process_on_colab(self, job: Job) -> bool:
        """Do the OCR on Colab. True means every page is in mokuro's cache."""

        def on_state(state: str) -> None:
            job.state = state
            self._publish(job)

        def on_upload(done: int, total: int) -> None:
            job.uploaded, job.toUpload = done, total
            self._publish(job)

        def on_page(done: int, total: int) -> None:
            job.done, job.total = done, total
            self._publish(job)

        with self.condition:
            self.colab.begin()
            self.on_colab = True
            if self.cancelling == job.path:
                self.colab.cancel()
        error: Exception | None = None
        try:
            with self.colab_lock:
                self.colab.process_volume(Path(job.path), on_state, on_upload, on_page)
        except Cancelled:
            pass
        except Exception as e:
            error = e
            traceback.print_exc()

        stopped = []
        with self.condition:
            self.on_colab = False
            if self.cancelling == job.path:
                self.cancelling = None
                job.state = "cancelled"
                return False
            if error is None:
                job.state = "rendering"
            else:
                self._finish_crashed(job, str(error) or type(error).__name__)
                job.openColab = getattr(error, "open_colab", False)
                if isinstance(error, ColabError):
                    # The rest would hit the same problem, so let the user decide.
                    stopped = [j for j in self.jobs if j.target == "colab" and j.state == "queued"]
                    for other in stopped:
                        self._finish_crashed(other, str(error))
                        other.openColab = error.open_colab
        for other in stopped:
            self._publish(other)
        self._publish(job)
        return error is None

    def release_colab(self) -> None:
        if self.colab_in_use():
            raise ValueError("Colab is processing a volume. Cancel it or wait for it to finish first.")
        self._release_colab(keep=False)

    def _release_colab(self, keep: bool) -> None:
        try:
            with self.colab_lock:
                problem = self.colab.release(keep)
        except Exception as e:
            traceback.print_exc()
            problem = f"Could not stop the Colab machine: {e}"
        if problem:
            self.emit("colab.problem", text=problem)

    def _write_outputs(self, job: Job) -> None:
        """Takes a moment and needs no torch, so Colab works without local processing."""
        with self.log_path.open("ab") as log:
            result = subprocess.run(
                [sys.executable, "-m", "mokuro_backend.finish", job.path],
                stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            )
        with self.condition:
            self.cancelling = None
        if result.returncode == 0:
            job.state = "done"
        else:
            self._finish_crashed(job, f"Could not write the reader files. See {self.log_path}")

    def _process(self, job: Job) -> None:
        try:
            if self.worker is None or self.worker.poll() is not None:
                self.worker = self._start_worker()
            self.worker.stdin.write(json.dumps({"path": job.path}) + "\n")
            self.worker.stdin.flush()
            with self.condition:
                if self.cancelling == job.path:
                    self.worker.kill()
        except OSError as e:
            self._finish_crashed(job, f"Could not start OCR: {e}")
            return

        for line in self.worker.stdout:
            message = json.loads(line)
            event, data = message["event"], message["data"]
            if event == "ready":
                self.device = data["device"]
                self.emit("system.device", device=self.device)
            elif event == "status":
                job.state = data["status"]
                self._publish(job)
            elif event == "page":
                job.done, job.total = data["done"], data["total"]
                if job.state == "loading" and job.done > 0:
                    job.state = "running"
                self._publish(job)
            elif event == "done":
                job.state = "done"
                self.cancelling = None
                return
            elif event == "failed":
                job.state, job.error = "failed", data["error"]
                self.cancelling = None
                return

        # stdout closed before the job finished: the worker was killed or crashed.
        code = self.worker.wait()
        self.worker = None
        if self.cancelling == job.path:
            job.state = "cancelled"
            self.cancelling = None
        else:
            self._finish_crashed(job, f"The OCR process stopped unexpectedly (exit code {code}). See {self.log_path}")

    def _finish_crashed(self, job: Job, error: str) -> None:
        job.state, job.error = "failed", error
