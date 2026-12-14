"""Hands a volume to the web reader at reader.mokuro.app.

The reader imports from a link: `#/upload?cbz=<url>` makes it fetch that .cbz, and the
.mokuro with the same name beside it, from the user's browser. The URL here is a server on
127.0.0.1, so the volume goes straight from this process to the browser.

Several volumes go in one link: the reader imports every volume of an archive it is linked to,
as from its upload dialog. Each is a folder at the archive's root with its .mokuro beside it
(the reader pairs them only there), named "<title> - <volume>" so volumes of different titles
with the same name stay apart. Series and volume names come from each .mokuro, not the folder.
Checked in the real reader, volumes of two titles plus a standalone one.
"""
from __future__ import annotations

import json
import os
import plistlib
import shutil
import tempfile
import threading
import uuid
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import BinaryIO
from urllib.parse import quote, urlencode, urlsplit

from .layout import MACOS
from .library import PAGE_EXTS, mokuro_path

READER = "https://reader.mokuro.app"


def safari_is_default() -> bool:
    settings = Path.home() / "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist"
    try:
        handlers = plistlib.loads(settings.read_bytes()).get("LSHandlers", [])
    except (OSError, ValueError, plistlib.InvalidFileException):
        handlers = []
    chosen = [h.get("LSHandlerRoleAll", "") for h in handlers if h.get("LSHandlerURLScheme") == "https"]
    return not chosen or chosen[0].lower() == "com.apple.safari"


def open_link(link: str) -> None:
    """In the user's own browser, never another one. Safari doesn't let a website load anything from this computer."""
    if MACOS and not os.environ.get("BROWSER") and safari_is_default():
        raise RuntimeError(
            "Safari doesn't allow this import. Use Export ZIP and upload the file at reader.mokuro.app. "
            "It also works if your default browser is Chrome or Firefox"
        )
    webbrowser.open(link)


def write_cbz(folder: Path, out: BinaryIO) -> None:
    """The images mokuro lists in the .mokuro, at the same relative paths."""
    # Stored, not deflated: images don't shrink, and the reader is waiting.
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED, strict_timestamps=False) as zf:
        for page in sorted(folder.rglob("*")):
            if page.is_file() and page.suffix.lower() in PAGE_EXTS:
                zf.write(page, arcname=page.relative_to(folder))


def title_of(folder: Path, standalone: bool) -> str:
    return folder.name if standalone else folder.parent.name


def write_bundle(volumes: list[tuple[Path, bool]], out: BinaryIO) -> None:
    """Several volumes in one archive, each with its .mokuro (see the module)."""
    used: set[str] = set()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED, strict_timestamps=False) as zf:
        for folder, standalone in volumes:
            base = folder.name if standalone else f"{folder.parent.name} - {folder.name}"
            unique, n = base, 2
            while unique.casefold() in used:
                unique, n = f"{base} ({n})", n + 1
            used.add(unique.casefold())
            base = unique
            for page in sorted(folder.rglob("*")):
                if page.is_file() and page.suffix.lower() in PAGE_EXTS:
                    zf.write(page, arcname=f"{base}/{page.relative_to(folder).as_posix()}")
            zf.writestr(f"{base}.mokuro", mokuro_data(folder, standalone))


def mokuro_data(folder: Path, standalone: bool) -> bytes:
    data = mokuro_path(folder).read_bytes()
    if not standalone:
        return data
    # mokuro takes the series from the parent folder, which here is the library itself:
    # every standalone volume would end up in one series called "manga".
    volume = json.loads(data)
    volume["title"] = folder.name
    volume["title_uuid"] = str(uuid.uuid5(uuid.NAMESPACE_URL, volume["volume_uuid"]))
    return json.dumps(volume, ensure_ascii=False).encode()


class ReaderServer:
    """Started on first use. Links work until the app closes."""

    def __init__(self, temp_dir: Path):
        self.temp_dir = temp_dir
        # A token's volumes: one for a single link, several for a bundle.
        self.volumes: dict[str, list[tuple[Path, bool]]] = {}
        self.server: ThreadingHTTPServer | None = None
        self.lock = threading.Lock()

    def link(self, folder: Path, manga_dir: Path) -> str:
        return self.link_many([folder], manga_dir)

    def link_many(self, folders: list[Path], manga_dir: Path) -> str:
        """One link for these volumes: the volume's own .cbz for one, a bundle for several."""
        for folder in folders:
            source = mokuro_path(folder)
            if not source.exists():
                raise FileNotFoundError(f"{source.name} does not exist yet")
        entries = [(folder, folder.parent == manga_dir) for folder in folders]
        # Other local programs and websites can reach the port, but can't guess this.
        token = uuid.uuid4().hex
        with self.lock:
            if self.server is None:
                self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
                threading.Thread(target=self.server.serve_forever, name="reader", daemon=True).start()
            self.volumes[token] = entries
        # The reader shows the last two parts as series and volume in its prompt.
        titles = sorted({title_of(*entry) for entry in entries})
        if len(entries) == 1:
            series, name = titles[0], f"{folders[0].name}.cbz"
        else:
            series = titles[0] if len(titles) == 1 else f"{len(titles)} titles"
            name = f"{len(entries)} volumes.zip"
        path = "/".join(quote(part, safe="") for part in (token, series, name))
        cbz = f"http://127.0.0.1:{self.server.server_port}/{path}"
        return f"{READER}/#/upload?{urlencode({'cbz': cbz})}"

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                path = urlsplit(self.path).path
                entry = owner.volumes.get(path.split("/")[1])
                # Unlinked while open, so nothing is left behind even if the app is killed.
                # Not in /tmp, which is often RAM.
                with tempfile.TemporaryFile(dir=owner.temp_dir) as body:
                    if entry and len(entry) > 1 and path.endswith(".zip"):
                        write_bundle(entry, body)
                    elif entry and len(entry) == 1 and path.endswith(".cbz"):
                        write_cbz(entry[0][0], body)
                    elif entry and len(entry) == 1 and path.endswith(".mokuro"):
                        body.write(mokuro_data(*entry[0]))
                    else:  # the reader also tries for a cover, then makes its own
                        self.send_response(404)
                        self._finish_headers(0)
                        return
                    size = body.tell()
                    body.seek(0)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self._finish_headers(size)
                    shutil.copyfileobj(body, self.wfile, 1024 * 1024)

            def _finish_headers(self, size: int) -> None:
                self.send_header("Access-Control-Allow-Origin", READER)
                self.send_header("Content-Length", str(size))
                self.end_headers()

        return Handler
