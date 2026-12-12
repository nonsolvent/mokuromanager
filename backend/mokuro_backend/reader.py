"""Hands a volume to the web reader at reader.mokuro.app.

The reader imports from a link: `#/upload?cbz=<url>` makes it fetch that .cbz, and the
.mokuro with the same name beside it, from the user's browser. The URL here is a server on
127.0.0.1, so the volume goes straight from this process to the browser.
"""
from __future__ import annotations

import json
import os
import plistlib
import shutil
import subprocess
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
NOT_SAFARI = ("Google Chrome", "Firefox", "Microsoft Edge", "Brave Browser")


def safari_is_default() -> bool:
    settings = Path.home() / "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist"
    try:
        handlers = plistlib.loads(settings.read_bytes()).get("LSHandlers", [])
    except (OSError, ValueError, plistlib.InvalidFileException):
        handlers = []
    chosen = [h.get("LSHandlerRoleAll", "") for h in handlers if h.get("LSHandlerURLScheme") == "https"]
    return not chosen or chosen[0].lower() == "com.apple.safari"


def open_link(link: str) -> str | None:
    """Opens the link. Safari never lets a website load something from this computer, so on a Mac that
    uses it, another browser is opened. Returns its name."""
    if not MACOS or os.environ.get("BROWSER") or not safari_is_default():
        webbrowser.open(link)
        return None
    for name in NOT_SAFARI:
        if subprocess.run(["/usr/bin/open", "-a", name, link], stdin=subprocess.DEVNULL, capture_output=True).returncode == 0:
            return name
    raise RuntimeError(
        "Safari can't import volumes from this app. Install Chrome or Firefox, or use Export ZIP and upload the file at reader.mokuro.app"
    )


def write_cbz(folder: Path, out: BinaryIO) -> None:
    """The images mokuro lists in the .mokuro, at the same relative paths."""
    # Stored, not deflated: images don't shrink, and the reader is waiting.
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED, strict_timestamps=False) as zf:
        for page in sorted(folder.rglob("*")):
            if page.is_file() and page.suffix.lower() in PAGE_EXTS:
                zf.write(page, arcname=page.relative_to(folder))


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
        self.volumes: dict[str, tuple[Path, bool]] = {}
        self.server: ThreadingHTTPServer | None = None
        self.lock = threading.Lock()

    def link(self, folder: Path, manga_dir: Path) -> str:
        source = mokuro_path(folder)
        if not source.exists():
            raise FileNotFoundError(f"{source.name} does not exist yet")
        standalone = folder.parent == manga_dir
        # Other local programs and websites can reach the port, but can't guess this.
        token = uuid.uuid4().hex
        with self.lock:
            if self.server is None:
                self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
                threading.Thread(target=self.server.serve_forever, name="reader", daemon=True).start()
            self.volumes[token] = (folder, standalone)
        # The reader takes the series and volume names from the last two parts.
        series = folder.name if standalone else folder.parent.name
        path = "/".join(quote(part, safe="") for part in (token, series, f"{folder.name}.cbz"))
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
                    if entry and path.endswith(".cbz"):
                        write_cbz(entry[0], body)
                    elif entry and path.endswith(".mokuro"):
                        body.write(mokuro_data(*entry))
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
