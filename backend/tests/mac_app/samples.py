"""Makes the files the walkthrough imports, from the generated pages in ocr_sample. No real manga."""
from __future__ import annotations

import json
import shutil
import struct
import subprocess
import uuid
import zipfile
import zlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# Long enough that the Local OCR steps find it still running: the fork reads several pages at once,
# and 14 pages were done on GitHub's Mac before the walkthrough looked.
LONG_PAGES = 40

PAGES = sorted((Path(__file__).resolve().parents[1] / "ocr_sample/pages").glob("*.png"))
EXPECTED = PAGES[0].parents[1] / "expected.json"
COLORS = ["#2f6f8f", "#8f5a2f", "#4f7f3f", "#7a4b8f", "#9a3f4f", "#3f4f9a", "#80702a"]


def make_pages(folder: Path, label: str, count: int) -> Path:
    """Pages with a coloured strip, so covers and pages can be told apart in the pictures."""
    folder.mkdir(parents=True)
    color = COLORS[zlib.crc32(label.encode()) % len(COLORS)]
    for number in range(1, count + 1):
        page = Image.open(PAGES[(number - 1) % len(PAGES)]).convert("RGB")
        draw = ImageDraw.Draw(page)
        draw.rectangle((0, 1330, 1000, 1420), fill=color)
        draw.text((40, 1345), f"{label}  {number}/{count}", fill="white", font=ImageFont.load_default(46))
        page.save(folder / f"{number:03}.png")
    return folder


def zip_folder(folder: Path, target: Path, extra: dict[str, str] | None = None, keep_folder: bool = False) -> None:
    with zipfile.ZipFile(target, "w") as zf:
        for file in sorted(folder.iterdir()):
            zf.write(file, f"{folder.name}/{file.name}" if keep_folder else file.name)
        for name, text in (extra or {}).items():
            zf.writestr(name, text)


def stored_rar(folder: Path, target: Path) -> None:
    """A RAR 4 archive without compression, which is simple enough to write by hand."""

    def block(kind: int, flags: int, body: bytes, data: bytes = b"") -> bytes:
        head = struct.pack("<BHH", kind, flags, 7 + len(body)) + body
        return struct.pack("<H", zlib.crc32(head) & 0xFFFF) + head + data

    out = b"Rar!\x1a\x07\x00" + block(0x73, 0, b"\0" * 6)
    for file in sorted(folder.iterdir()):
        data, name = file.read_bytes(), file.name.encode("ascii")
        body = struct.pack("<IIBIIBBHI", len(data), len(data), 3, zlib.crc32(data), 0x5A210000, 20, 0x30, len(name), 0o100644)
        out += block(0x74, 0x8000, body + name, data)
    target.write_bytes(out + block(0x7B, 0x4000, b""))


def make_rar(folder: Path, target: Path) -> str:
    rar = shutil.which("rar")
    if rar:
        subprocess.run([rar, "a", "-m5", "-ep", "-idq", str(target), str(folder)], check=True)
        return "compressed"
    stored_rar(folder, target)
    return "uncompressed"


def mokuro_file(volume: Path) -> str:
    texts = json.loads(EXPECTED.read_text(encoding="utf-8"))
    pages = [dict(texts[i % len(texts)], img_path=image.name) for i, image in enumerate(sorted(volume.glob("*.png")))]
    return json.dumps({
        "version": "0.2.2", "title": "Finished", "title_uuid": str(uuid.uuid4()),
        "volume": volume.name, "volume_uuid": str(uuid.uuid4()), "pages": pages,
    }, ensure_ascii=False)


def make_all(root: Path, downloads: Path) -> dict:
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    series = downloads / "Sample Series"
    shutil.rmtree(series, ignore_errors=True)
    make_pages(series / "巻 1", "Series 1", 2)
    make_pages(series / "巻 2", "Series 2", 2)
    zipped = make_pages(root / "work/zipped", "Zipped", 3)
    zip_folder(zipped, root / "Zipped Volume.zip")
    finished = make_pages(root / "work/Finished Book", "Finished", 4)
    zip_folder(finished, root / "Finished.zip", {"Finished Book.mokuro": mokuro_file(finished)}, keep_folder=True)
    kind = make_rar(make_pages(root / "work/rar", "Rar", 2), root / "Rar Volume.rar")
    (root / "Broken.zip").write_bytes(b"this is not a zip file")
    return {
        "series": series, "zip": root / "Zipped Volume.zip", "rar": root / "Rar Volume.rar", "rar_kind": kind,
        "finished": root / "Finished.zip", "broken": root / "Broken.zip",
        "loose": make_pages(root / "Loose Pages", "Loose", 3), "long": make_pages(root / "Long Volume", "Long", LONG_PAGES),
    }
