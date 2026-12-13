"""Manager process: everything except OCR. It must never import torch.

Speaks newline-delimited JSON with the app shell:
  in:  {"id": 1, "method": "library.list", "params": {}}
  out: {"id": 1, "result": ...} or {"id": 1, "error": "..."}
  out: {"event": "job.updated", "data": {...}}
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import traceback
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import file_import, library, models
from .colab import Colab
from .installer import Installer
from .layout import WINDOWS, Layout
from .ocr_service import OcrService
from .processes import physical_cores
from .protocol import Channel, claim_stdin
from .reader import ReaderServer, open_link


def open_page(html: Path) -> None:
    if WINDOWS:
        # Windows can't find file:// links with Japanese names, and webbrowser then falls back to Internet Explorer.
        os.startfile(html)
    else:
        webbrowser.open(html.as_uri())


class Manager:
    def __init__(self, layout: Layout, channel: Channel):
        self.layout = layout
        self.channel = channel
        self.commands = claim_stdin()
        self.state_dir = layout.data
        self.thumb_dir = self.state_dir / "thumbs"
        self.pending_imports: dict[str, file_import.PreparedImport] = {}
        self.import_lock = threading.Lock()
        self.html_lock = threading.Lock()
        self.downloading = threading.Lock()
        self.requests = ThreadPoolExecutor(max_workers=4, thread_name_prefix="request")
        self.thumbs = ThreadPoolExecutor(max_workers=max(2, (os.cpu_count() or 4) // 4), thread_name_prefix="thumb")
        file_import.clean_stale_imports(layout.temp_root)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.colab = Colab(self.state_dir, layout.colab_cli, emit=channel.event)
        self.colab.clean_up_after_crash()
        self.ocr = OcrService(
            self.state_dir / "ocr-worker.log",
            emit=channel.event,
            on_finished=lambda: channel.event("library.changed"),
            colab=self.colab,
            local_python=layout.local_python,
            fast_python=layout.fast_python,
        )
        self.reader = ReaderServer(self.state_dir)
        self.installer = Installer(layout, channel.event, self.ocr, self.colab)
        self.methods = {
            "system.info": self.system_info,
            "library.list": lambda: library.scan(self.manga_dir) if self.layout.library_found() else [],
            "library.setFolder": self.set_library_folder,
            "setup.status": self.installer.status,
            "setup.install": self.installer.install,
            "setup.remove": self.installer.remove,
            "setup.cancel": self.installer.cancel,
            "library.thumbs": self.request_thumbs,
            "import.prepare": self.import_prepare,
            "import.apply": self.import_apply,
            "import.discard": self.import_discard,
            "ocr.enqueue": self.enqueue,
            "ocr.cancel": self.ocr.cancel,
            "ocr.dismiss": self.ocr.dismiss,
            "ocr.jobs": self.ocr.snapshot,
            "colab.status": self.colab.status,
            "colab.shutDown": self.ocr.release_colab,
            "colab.logs": self.colab.logs,
            "colab.openSite": self.colab.open_site,
            "colab.connect": self.colab.connect,
            "colab.submitCode": self.colab.submit_code,
            "colab.cancelConnect": self.colab.cancel_connect,
            "colab.disconnect": self.disconnect_colab,
            "volume.read": self.read_volume,
            "volume.openInReader": self.open_in_reader,
            "volume.export": self.export_volume,
            "volume.exclude": self.exclude_volume,
            "models.download": self.download_models,
        }

    @property
    def manga_dir(self) -> Path:
        if not self.layout.library_found():
            raise FileNotFoundError(f"The library folder was not found: {self.layout.library or 'not chosen yet'}")
        return self.layout.library

    def set_library_folder(self, path: str) -> None:
        if self.ocr.busy_paths():
            raise ValueError("Wait for the running jobs to finish before changing the library folder.")
        with self.import_lock:
            self.layout.set_library(Path(path))
        self.channel.event("library.changed")

    def enqueue(
        self, path: str, target: str = "local", engine: str = "legacy", machine: str = "gpu", workers: int = 1
    ) -> None:
        """machine: the Colab machine for the Fast model, "gpu" or "cpu". The Legacy model always uses the GPU.
        workers: pages the Fast model reads at once. On Colab only 1, or 0 for as many as the machine has CPUs."""
        self.installer.check_ready(target, engine)
        local_fast = target == "local" and engine == "fast"
        if local_fast and not self.layout.managed and not self.layout.fast_python.exists():
            raise ValueError(f"The Fast model isn't set up in this project folder: {self.layout.fast_python} is missing.")
        self.ocr.enqueue(self.volume(path), target, engine, machine, workers)

    def volume(self, path: str) -> Path:
        folder = Path(path)
        if self.manga_dir.resolve() not in folder.resolve().parents or not folder.is_dir():
            raise ValueError(f"Not a library volume: {path}")
        return folder

    def system_info(self) -> dict:
        return {
            "managed": self.layout.managed,
            "library": str(self.layout.library) if self.layout.library else None,
            "libraryFound": self.layout.library_found(),
            "device": self.ocr.device,
            "modelsReady": models.models_ready(),
            # For Pages at once: the default is one page per physical core.
            "physicalCores": physical_cores(),
            "logicalCores": os.cpu_count() or 1,
        }

    def request_thumbs(self, covers: list[str]) -> None:
        for cover in covers:
            self.thumbs.submit(self.make_thumb, cover)

    def make_thumb(self, cover: str) -> None:
        try:
            url = library.thumbnail_data_url(Path(cover), self.thumb_dir)
            self.channel.event("thumb.ready", cover=cover, url=url)
        except Exception as e:
            self.channel.event("thumb.failed", cover=cover, error=str(e))

    def import_prepare(self, paths: list[str]) -> dict:
        with self.import_lock:
            prepared = file_import.prepare_import([Path(p) for p in paths], self.layout.temp_root, self.manga_dir)
        import_id = uuid.uuid4().hex
        self.pending_imports[import_id] = prepared
        return {"importId": import_id, "conflicts": prepared.conflicts(), "errors": prepared.errors}

    def import_apply(self, importId: str) -> dict:
        prepared = self.pending_imports.pop(importId)
        with self.import_lock:
            busy = self.ocr.busy_paths()
            for conflict in prepared.conflicts():
                target = Path(conflict["path"]).resolve()
                if any(b.resolve() == target or target in b.resolve().parents for b in busy):
                    prepared.discard()
                    raise ValueError(f"{conflict['name']} is being processed. Wait for it to finish, then import again.")
            reported = len(prepared.errors)  # by import_prepare
            errors = prepared.apply()[reported:]
        self.channel.event("library.changed")
        return {"errors": errors}

    def import_discard(self, importId: str) -> None:
        prepared = self.pending_imports.pop(importId, None)
        if prepared:
            prepared.discard()

    def read_volume(self, path: str) -> None:
        folder = self.volume(path)
        html = library.html_path(folder)
        with self.html_lock:
            if not html.exists():
                self.make_html(folder)
        open_page(html.resolve())

    def make_html(self, folder: Path) -> None:
        """For volumes imported with only a .mokuro. Needs no OCR packages.

        Volumes made by the Fast model get bokuno's viewer (pure Python, in the manager's own
        environment); others get mokuro's, as before.
        """
        if not library.mokuro_path(folder).exists():
            raise FileNotFoundError(f"{library.html_path(folder).name} does not exist yet")
        if library.made_by_bokuno(folder):
            library.write_bokuno_html(folder)
            self.channel.event("library.changed")
            return
        result = subprocess.run(
            [sys.executable, "-m", "mokuro_backend.finish", "--html", str(folder)],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if result.returncode != 0:
            print(result.stderr, file=sys.stderr)
            reason = (result.stderr.strip().splitlines() or ["unknown error"])[-1]
            raise RuntimeError(f"Could not create the page to read: {reason}")
        self.channel.event("library.changed")

    def open_in_reader(self, path: str) -> None:
        open_link(self.reader.link(self.volume(path), self.manga_dir))

    def export_volume(self, path: str, savePath: str) -> None:
        library.export_zip(self.volume(path), Path(savePath))

    def exclude_volume(self, path: str) -> None:
        folder = self.volume(path)
        with self.import_lock:
            target = folder.resolve()
            if any(b.resolve() == target or target in b.resolve().parents for b in self.ocr.busy_paths()):
                raise ValueError(f"{folder.name} is being processed. Cancel it or wait for it to finish first.")
            library.exclude_volume(folder, self.manga_dir)
        self.ocr.dismiss(path)
        self.channel.event("library.changed")

    def disconnect_colab(self) -> None:
        self.ocr.release_colab()  # needs the sign-in
        self.colab.disconnect()

    def download_models(self) -> None:
        if not self.downloading.acquire(blocking=False):
            return
        try:
            models.download_models(lambda done, total: self.channel.event("models.progress", done=done, total=total))
        finally:
            self.downloading.release()

    def handle(self, message: dict) -> None:
        request_id = message.get("id")
        try:
            result = self.methods[message["method"]](**message.get("params", {}))
            self.channel.send({"id": request_id, "result": result})
        except Exception as e:
            traceback.print_exc()
            self.channel.send({"id": request_id, "error": str(e) or type(e).__name__})

    def serve(self) -> None:
        for line in self.commands:
            if line.strip():
                self.requests.submit(self.handle, json.loads(line))
        self.installer.cancel()
        self.ocr.shutdown()
        for prepared in self.pending_imports.values():
            prepared.discard()
        os._exit(0)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, help="run from a project folder")
    parser.add_argument("--data", type=Path, help="run as the installed app, with its files here")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--default-library", type=Path)
    parser.add_argument("--uv", type=Path)
    args = parser.parse_args()
    if args.root:
        layout = Layout.project(args.root.resolve())
    else:
        layout = Layout.installed(args.data, args.config, args.default_library, args.uv)
    Manager(layout, Channel()).serve()


if __name__ == "__main__":
    main()
