"""Library scan, covers and ZIP export, following the original app's rules."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import shutil
import zipfile
from pathlib import Path

from natsort import natsorted, ns
from PIL import Image

COVER_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}
# The formats mokuro will OCR (mokuro.volume.Volume.get_img_paths).
PAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
THUMB_SIZE = (360, 520)


def mokuro_path(folder: Path) -> Path:
    return folder.parent / f"{folder.name}.mokuro"


def html_path(folder: Path) -> Path:
    return folder.parent / f"{folder.name}.html"


def describe_volume(folder: Path, manga_dir: Path) -> dict | None:
    """A volume is any folder directly holding at least one image."""
    images = [
        item
        for item in folder.iterdir()
        if item.is_file() and item.suffix.lower() in COVER_EXTS
    ]
    if not images:
        return None
    cover = natsorted(images, key=lambda p: p.name, alg=ns.IGNORECASE)[0]
    standalone = folder.parent == manga_dir
    return {
        "path": str(folder),
        "name": folder.name,
        "title": None if standalone else folder.parent.name,
        "cover": str(cover),
        "pages": sum(p.suffix.lower() in PAGE_EXTS for p in images),
        "hasMokuro": mokuro_path(folder).exists(),
        "hasHtml": html_path(folder).exists(),
    }


def scan(manga_dir: Path) -> list[dict]:
    if not manga_dir.is_dir():
        return []
    volumes = []
    for folder in manga_dir.rglob("*"):
        if folder.is_dir():
            volume = describe_volume(folder, manga_dir)
            if volume:
                volumes.append(volume)
    return natsorted(volumes, key=lambda v: (v["title"] or v["name"], v["name"]), alg=ns.IGNORECASE)


def thumbnail_data_url(cover: Path, cache_dir: Path) -> str:
    stat = cover.stat()
    key = hashlib.sha1(f"{cover}|{stat.st_mtime_ns}|{stat.st_size}".encode()).hexdigest()
    cached = cache_dir / f"{key}.webp"
    if cached.is_file():
        data = cached.read_bytes()
    else:
        with Image.open(cover) as img:
            img.draft("RGB", THUMB_SIZE)
            img = img.convert("RGB")
            img.thumbnail(THUMB_SIZE)
            buffer = io.BytesIO()
            img.save(buffer, "WEBP", quality=82, method=4)
        data = buffer.getvalue()
        cache_dir.mkdir(parents=True, exist_ok=True)
        temp = cached.with_suffix(".tmp")
        temp.write_bytes(data)
        temp.replace(cached)
    return "data:image/webp;base64," + base64.b64encode(data).decode("ascii")


def _holds_images(folder: Path) -> bool:
    return any(p.is_file() and p.suffix.lower() in COVER_EXTS for p in folder.rglob("*"))


# Per-page OCR caches beside the volumes: mokuro's, and bokuno's (the Fast model), kept apart so
# a volume never mixes pages from both.
CACHE_DIRS = ("_ocr", "_ocr_bokuno")


# bokuno's file handling and viewer need only the standard library and natsort, so the manager
# runs them itself (bokuno is in its environment), without the Fast install. With every page
# already in _ocr_bokuno (after Colab), process_volume loads no model.


def write_bokuno_html(folder: Path) -> None:
    from bokuno.html import write_html

    write_html(folder)


def finish_bokuno_volume(folder: Path) -> None:
    from bokuno import Bokuno

    Bokuno().process_volume(folder, html=True)


def made_by_bokuno(folder: Path) -> bool:
    """True for a .mokuro written by the Fast model, which stamps itself in it."""
    try:
        with mokuro_path(folder).open(encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return False
    engine = data.get("ocr_engine") if isinstance(data, dict) else None
    return isinstance(engine, dict) and engine.get("id") == "bokuno"


def exclude_volume(folder: Path, manga_dir: Path) -> None:
    """Delete a volume and its OCR output from the library.

    A volume folder can also contain other volumes (manga/S/ next to manga/S/Vol1/).
    Those stay, along with their .mokuro, .html and page caches.
    """
    children = {
        item.name for item in folder.iterdir() if item.is_dir() and item.name not in CACHE_DIRS and _holds_images(item)
    }
    for item in folder.iterdir():
        if item.is_dir():
            if item.name not in children and not (item.name in CACHE_DIRS and children):
                shutil.rmtree(item)
        elif not (item.stem in children and item.suffix.lower() in (".mokuro", ".html")):
            item.unlink()
    if not children:
        folder.rmdir()

    mokuro_path(folder).unlink(missing_ok=True)
    html_path(folder).unlink(missing_ok=True)
    for cache in CACHE_DIRS:
        shutil.rmtree(folder.parent / cache / folder.name, ignore_errors=True)

    # Don't leave an empty title folder behind.
    parent = folder.parent
    while True:
        for cache in CACHE_DIRS:
            ocr = parent / cache
            if ocr.is_dir() and not any(ocr.iterdir()):
                ocr.rmdir()
        if parent == manga_dir or any(parent.iterdir()):
            break
        parent.rmdir()
        parent = parent.parent


def export_zip(folder: Path, save_path: Path) -> None:
    source = mokuro_path(folder)
    if not source.exists():
        raise FileNotFoundError(f"{source.name} does not exist yet")
    temp = save_path.with_name(save_path.name + ".part")
    try:
        with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as zf:
            for file in folder.rglob("*"):
                zf.write(file, arcname=file.relative_to(folder.parent))
            zf.write(source, arcname=source.name)
        temp.replace(save_path)
    finally:
        temp.unlink(missing_ok=True)
