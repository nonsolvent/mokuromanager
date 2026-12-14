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
import time
import traceback
import uuid
import webbrowser
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import file_import, library, models, pages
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


class ExportCancelled(Exception):
    pass


class Manager:
    def __init__(self, layout: Layout, channel: Channel):
        self.layout = layout
        self.channel = channel
        self.commands = claim_stdin()
        self.state_dir = layout.data
        self.thumb_dir = self.state_dir / "thumbs"
        self.pending_imports: dict[str, file_import.PreparedImport] = {}
        self.cancelled_exports: set[str] = set()
        self.import_lock = threading.Lock()
        self.html_lock = threading.Lock()
        self.downloading = threading.Lock()
        self.requests = ThreadPoolExecutor(max_workers=4, thread_name_prefix="request")
        self.thumbs = ThreadPoolExecutor(max_workers=max(2, (os.cpu_count() or 4) // 4), thread_name_prefix="thumb")
        file_import.clean_stale_imports(layout.temp_root)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        pages.configure(self.state_dir, layout.library)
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
            "library.list": self.list_library,
            "library.setFolder": self.set_library_folder,
            "library.move": self.move_volume,
            "library.renameMany": self.rename_many,
            "library.renameTitle": self.rename_title,
            "library.moveMany": self.move_many,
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
            "ocr.cancelAll": self.ocr.cancel_all,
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
            "volume.openManyInReader": self.open_many_in_reader,
            "volume.export": self.export_volume,
            "library.exportMany": self.export_many,
            "export.cancel": self.cancel_export,
            "volume.exclude": self.exclude_volume,
            "volume.removeOcr": self.remove_ocr,
            "volume.ocrInfo": lambda path: library.ocr_made_by(self.volume(path)),
            "models.download": self.download_models,
        }

    @property
    def manga_dir(self) -> Path:
        if not self.layout.library_found():
            raise FileNotFoundError(f"The library folder was not found: {self.layout.library or 'not chosen yet'}")
        return self.layout.library

    def list_library(self) -> list[dict]:
        if not self.layout.library_found():
            return []
        old: list[Path] = []
        volumes = library.scan(self.manga_dir, old)
        if old:  # page folders an older version kept in the library
            with self.import_lock:
                busy = {Path(p).resolve() for p in self.ocr.busy_paths()}
                pages.migrate([d for d in old if not any(b.parent == d.parent for b in busy)])
            volumes = library.scan(self.manga_dir)
        return volumes

    def set_library_folder(self, path: str) -> None:
        if self.ocr.busy_paths():
            raise ValueError("Wait for the running jobs to finish before changing the library folder.")
        with self.import_lock:
            self.layout.set_library(Path(path))
            pages.configure(self.state_dir, self.layout.library)
        self.channel.event("library.changed")

    def enqueue(
        self, path: str, target: str = "local", engine: str = "legacy", machine: str = "gpu", workers: int = 1,
        source: str = "", selected: str = "", stored: str = "",
    ) -> None:
        """machine: the Colab machine for the Fast model, "gpu" or "cpu". The Legacy model always uses the GPU.
        workers: pages the Fast model reads at once. On Colab only 1, or 0 for as many as the machine has CPUs.
        source, selected, stored: what started the job, the model chosen in Setup then and its saved copy, for the
        development log."""
        if not self.layout.managed:
            self._log_job(path, target, engine, machine, workers, source, selected, stored)
        self.installer.check_ready(target, engine)
        local_fast = target == "local" and engine == "fast"
        if local_fast and not self.layout.managed and not self.layout.fast_python.exists():
            raise ValueError(f"The Fast model isn't set up in this project folder: {self.layout.fast_python} is missing.")
        self.ocr.enqueue(self.volume(path), target, engine, machine, workers)

    def _log_job(self, path, target, engine, machine, workers, source, selected, stored) -> None:
        """Development builds only (a project folder): one line per job asked for, kept across starts, to trace
        a job that ran with another model than the one chosen in Setup."""
        line = (f"{datetime.now().isoformat(timespec='seconds')}  {source or '?'}: engine={engine}"
                f" (Setup: {selected or '?'}{', DIFFERENT' if selected and selected != engine else ''};"
                f" saved: {stored or 'nothing'})"
                f" target={target} machine={machine} workers={workers}  {path}\n")
        try:
            with (self.state_dir / "jobs.log").open("a", encoding="utf-8") as log:
                log.write(line)
        except OSError:
            traceback.print_exc()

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

    def _import_progress(self, import_id: str):
        """"import.progress" events (bytes, at most ~10 a second) for the import panel's bar."""
        last = [0.0]

        def report(stage: str, done: int, total: int) -> None:
            now = time.monotonic()
            if import_id and (now - last[0] >= 0.1 or done == total):
                last[0] = now
                self.channel.event("import.progress", id=import_id, stage=stage, done=done, total=total)

        return report

    def import_prepare(self, paths: list[str], importId: str = "") -> dict:
        """importId: chosen by the UI, so that progress events reach it before this returns."""
        with self.import_lock:
            prepared = file_import.prepare_import(
                [Path(p) for p in paths], self.layout.temp_root, self.manga_dir, self._import_progress(importId)
            )
        import_id = importId or uuid.uuid4().hex
        self.pending_imports[import_id] = prepared
        return {"importId": import_id, "conflicts": prepared.conflicts(), "errors": prepared.errors}

    def import_apply(self, importId: str, keepExisting: bool = False) -> dict:
        """keepExisting: import only what isn't in the library yet, instead of replacing it."""
        prepared = self.pending_imports.pop(importId)
        with self.import_lock:
            busy = self.ocr.busy_paths()
            for conflict in [] if keepExisting else prepared.conflicts():
                target = Path(conflict["path"]).resolve()
                if any(b.resolve() == target or target in b.resolve().parents for b in busy):
                    prepared.discard()
                    raise ValueError(f"{conflict['name']} is being processed. Wait for it to finish, then import again.")
            reported = len(prepared.errors)  # by import_prepare
            before = {v["path"] for v in library.scan(self.manga_dir)}
            replaced = [] if keepExisting else [Path(c["path"]) for c in prepared.conflicts()]
            errors = prepared.apply(keepExisting, self._import_progress(importId))[reported:]
            # What this import brought: new volumes, and those in folders it replaced (for Generate automatically).
            volumes = [
                v["path"] for v in library.scan(self.manga_dir)
                if v["path"] not in before or any(r == Path(v["path"]) or r in Path(v["path"]).parents for r in replaced)
            ]
        self.channel.event("library.changed")
        return {"errors": errors, "volumes": volumes}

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

    def open_many_in_reader(self, paths: list[str]) -> None:
        """One link for all of them, of any titles: the reader imports every volume it brings."""
        open_link(self.reader.link_many([self.volume(path) for path in paths], self.manga_dir))

    def export_volume(self, path: str, savePath: str, exportId: str = "") -> dict:
        return self._export(exportId, lambda progress: library.export_zip(self.volume(path), Path(savePath), progress))

    def export_many(self, paths: list[str], savePath: str, exportId: str = "") -> dict:
        folders = [self.volume(p).resolve() for p in paths]
        return self._export(exportId, lambda progress: library.export_many(folders, self.manga_dir.resolve(), Path(savePath), progress))

    def cancel_export(self, exportId: str) -> None:
        self.cancelled_exports.add(exportId)

    def _export(self, export_id: str, run) -> dict:
        """Runs an export with "export.progress" events (bytes, at most ~10 a second) for the Activity panel.
        Cancel stops it after the file being written; the unfinished ZIP is deleted."""
        last = [0.0]

        def progress(done: int, total: int) -> None:
            if export_id in self.cancelled_exports:
                raise ExportCancelled
            now = time.monotonic()
            if export_id and (now - last[0] >= 0.1 or done == total):
                last[0] = now
                self.channel.event("export.progress", id=export_id, done=done, total=total)

        try:
            run(progress)
        except ExportCancelled:
            return {"cancelled": True}
        finally:
            self.cancelled_exports.discard(export_id)
        return {"cancelled": False}

    def move_volume(self, path: str, name: str, title: str | None = None, overwrite: bool = False) -> dict:
        """Rename a volume, or move it to another title. Returns {"path"} or {"conflict"} (see library)."""
        folder = self.volume(path)
        with self.import_lock:
            busy = [b.resolve() for b in self.ocr.busy_paths()]
            target = (self.manga_dir / (title.strip() if title and title.strip() else "") / name.strip()).resolve()
            for checked in (folder.resolve(), target):
                if any(b == checked or checked in b.parents or b in checked.parents for b in busy):
                    raise ValueError(f"{checked.name} is being processed. Cancel it or wait for it to finish first.")
            result = library.move_volume(folder, self.manga_dir, name, title, overwrite)
        if "path" in result:
            # library patched the folder name into the .html (or deleted a page it didn't recognise,
            # which Read writes again). Rebuilding it here took about a second per volume.
            result.pop("html")
            self.ocr.dismiss(path)
        self.channel.event("library.changed")
        return result

    def move_many(self, moves: list[dict], overwrite: bool = False) -> list[dict]:
        """moves: [{"path", "name", "title"}]. One request and one library refresh for all of them (a refresh
        per volume made moving several slow). Per volume: {"path"}, {"conflict"} or {"error"}."""
        results = []
        with self.import_lock:
            busy = [b.resolve() for b in self.ocr.busy_paths()]
            for move in moves:
                try:
                    folder = self.volume(move["path"])
                    title = (move.get("title") or "").strip()
                    target = (self.manga_dir / title / move["name"].strip()).resolve()
                    for checked in (folder.resolve(), target):
                        if any(b == checked or checked in b.parents or b in checked.parents for b in busy):
                            raise ValueError("OCR is running. Cancel it first.")
                    result = library.move_volume(folder, self.manga_dir, move["name"], title or None, overwrite)
                    result.pop("html", None)
                    if "path" in result:
                        self.ocr.dismiss(move["path"])
                except (ValueError, OSError) as e:
                    result = {"error": str(e)}
                results.append(result)
        self.channel.event("library.changed")
        return results

    def rename_many(self, renames: list[dict]) -> list[str]:
        """renames: [{"path", "name"}] of one title. Returns the new paths, in the same order."""
        folders = [(self.volume(r["path"]), r["name"]) for r in renames]
        with self.import_lock:
            busy = [b.resolve() for b in self.ocr.busy_paths()]
            for folder, _ in folders:
                target = folder.resolve()
                if any(b == target or target in b.parents for b in busy):
                    raise ValueError(f"{folder.name} is being processed. Cancel it or wait for it to finish first.")
            results = library.rename_many(self.manga_dir, folders)
        for folder, _ in folders:
            self.ocr.dismiss(str(folder))
        self.channel.event("library.changed")
        return [r["path"] for r in results]

    def rename_title(self, title: str, name: str) -> list[dict]:
        """Rename a title folder with all its volumes. Returns [{"from", "to"}] volume paths."""
        folder = (self.manga_dir / title).resolve()
        if folder.parent != self.manga_dir.resolve():
            raise ValueError(f"{title} is not a title folder.")
        with self.import_lock:
            if any(folder in b.resolve().parents for b in self.ocr.busy_paths()):
                raise ValueError(f"OCR is running in {title}. Cancel it or wait for it to finish first.")
            moved = library.rename_title(self.manga_dir / title, self.manga_dir, name)
        for old, _ in moved:
            self.ocr.dismiss(str(old))
        self.channel.event("library.changed")
        return [{"from": str(old), "to": str(new)} for old, new in moved]

    def remove_ocr(self, path: str) -> None:
        folder = self.volume(path)
        with self.import_lock:
            target = folder.resolve()
            if any(b.resolve() == target or target in b.resolve().parents for b in self.ocr.busy_paths()):
                raise ValueError(f"{folder.name} is being processed. Cancel it or wait for it to finish first.")
            library.remove_ocr(folder, self.manga_dir)
        self.ocr.dismiss(path)
        self.channel.event("library.changed")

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
