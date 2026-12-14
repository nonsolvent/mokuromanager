"""Library scan, covers and ZIP export, following the original app's rules."""
from __future__ import annotations

import base64
import hashlib
import html
import io
import json
import os
import re
import shutil
import stat
import time
import uuid
import zipfile
from pathlib import Path
from urllib.parse import quote

from natsort import natsorted, ns
from PIL import Image

from . import pages


# Read-only files reach a library: from a disc, from RAR or 7-Zip archives that keep the flag. Windows
# refuses to delete them ("Access is denied"), so deleting clears the flag, and imports never bring it.
def writable(path: Path) -> None:
    mode = path.stat().st_mode
    if not mode & stat.S_IWRITE:
        os.chmod(path, stat.S_IMODE(mode) | stat.S_IWRITE)


def _clear_and_retry(func, path, _info) -> None:
    # Windows: the file's own read-only flag. Elsewhere: the folder it's in.
    for target in (os.path.dirname(path), path):
        try:
            os.chmod(target, stat.S_IMODE(os.stat(target).st_mode) | stat.S_IWRITE | stat.S_IEXEC * os.path.isdir(target))
        except OSError:
            pass
    func(path)


def remove_tree(path: Path, ignore_errors: bool = False) -> None:
    try:
        shutil.rmtree(path, onerror=_clear_and_retry)
    except OSError:
        if not ignore_errors:
            raise


def remove_file(path: Path, missing_ok: bool = False) -> None:
    try:
        path.unlink(missing_ok=missing_ok)
    except PermissionError:
        os.chmod(path, stat.S_IWRITE)
        path.unlink(missing_ok=missing_ok)

COVER_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}
# The formats mokuro will OCR (mokuro.volume.Volume.get_img_paths).
PAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
THUMB_SIZE = (360, 520)


def mokuro_path(folder: Path) -> Path:
    return folder.parent / f"{folder.name}.mokuro"


def html_path(folder: Path) -> Path:
    return folder.parent / f"{folder.name}.html"


class _Listing:
    """What the scan needs from one folder: its subfolders, its files, and its cover and page count."""
    __slots__ = ("mtime", "dirs", "files", "cover", "pages")

    def __init__(self, mtime: int, dirs: set[str], files: set[str], cover: str | None, pages: int):
        self.mtime, self.dirs, self.files, self.cover, self.pages = mtime, dirs, files, cover, pages


# Folder path -> its listing, kept while the folder's modification time stays the same. Adding,
# removing or renaming anything in a folder changes that time, so a rescan reads only the folders
# that changed. Reading every page name and sorting them for the cover took ~3.5 ms per volume,
# and the app rescans after each rename or move (1.1 s for 300 volumes, ~10 ms with this).
_listings: dict[str, _Listing] = {}
# Some file systems (FAT, exFAT) keep times in steps of up to 2 s: a folder changed that recently
# might change again within the same time, so it isn't kept.
_SETTLED_NS = 2_000_000_000


def _extension(name: str) -> str:
    """os.path.splitext(name)[1].lower(), without its cost on every page of a large library."""
    dot = name.rfind(".")
    return name[dot:].lower() if dot > 0 and name[:dot].strip(".") else ""


_DIGITS = re.compile(r"(\d+)")


def _natural(name: str) -> list:
    parts = _DIGITS.split(name.casefold())
    parts[1::2] = [int(part) for part in parts[1::2]]
    return parts


def _first_page(images: list[str]) -> str | None:
    """natsorted(images, alg=ns.IGNORECASE)[0], which took most of a first scan by ranking every page.
    A plain natural key finds the first ones; natsort only settles ties among them (0.png and 00.png)."""
    if not images:
        return None
    keys = [_natural(name) for name in images]
    lowest = min(keys)
    tied = [name for name, key in zip(images, keys) if key == lowest]
    return tied[0] if len(tied) == 1 else natsorted(tied, alg=ns.IGNORECASE)[0]


def _listing(folder: str) -> _Listing | None:
    try:
        mtime = os.stat(folder).st_mtime_ns
    except OSError:
        _listings.pop(folder, None)
        return None
    cached = _listings.get(folder)
    if cached and cached.mtime == mtime:
        return cached
    dirs: set[str] = set()
    files: set[str] = set()
    images: list[str] = []
    pages = 0
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                name = entry.name
                try:
                    if entry.is_dir(follow_symlinks=False):  # as os.walk: symlinked folders aren't entered
                        dirs.add(name)
                    elif entry.is_file():
                        files.add(name)
                        extension = _extension(name)
                        if extension in COVER_EXTS:
                            images.append(name)
                            pages += extension in PAGE_EXTS
                except OSError:
                    continue
    except OSError:
        return None
    cover = _first_page(images)
    listing = _Listing(mtime, dirs, files, cover, pages)
    if time.time_ns() - mtime > _SETTLED_NS:
        _listings[folder] = listing
    else:
        _listings.pop(folder, None)
    return listing


def describe_volume(folder: Path, manga_dir: Path, waiting: set[tuple[str, ...]] | None = None) -> dict | None:
    """waiting: pages.waiting(manga_dir), when describing many volumes."""
    """A volume is any folder directly holding at least one image."""
    own = _listing(str(folder))
    if not own or not own.cover:
        return None
    parent = _listing(str(folder.parent))
    beside = parent.files if parent else set()
    standalone = folder.parent == manga_dir

    def has_pages(cache: str) -> bool:
        if not parent or cache not in parent.dirs:
            return False
        pages = _listing(str(folder.parent / cache))
        return bool(pages and folder.name in pages.dirs)

    return {
        "path": str(folder),
        "name": folder.name,
        "title": None if standalone else folder.parent.name,
        "cover": str(folder / own.cover),
        "pages": own.pages,
        "hasMokuro": f"{folder.name}.mokuro" in beside,
        "hasHtml": f"{folder.name}.html" in beside,
        # Saved OCR pages, also of a volume that was cancelled halfway (_ocr: the original app's).
        "hasOcrPages": any(has_pages(cache) for cache in CACHE_DIRS) or (
            pages.has_any(folder) if waiting is None else (*os.path.relpath(folder, manga_dir).split(os.sep),) in waiting
        ),
    }


def scan(manga_dir: Path, old_pages: list[Path] | None = None) -> list[dict]:
    """old_pages: gets the page folders older versions kept in the library (pages.migrate moves them)."""
    if not manga_dir.is_dir():
        return []
    volumes = []
    waiting = pages.waiting(manga_dir)
    todo = [str(manga_dir)]
    while todo:
        root = todo.pop()
        listing = _listing(root)
        if not listing:
            continue
        # The page caches hold one file per page and never a volume: walking them doubled the time.
        todo.extend(os.path.join(root, d) for d in listing.dirs if d not in CACHE_DIRS)
        if old_pages is not None:
            old_pages.extend(Path(root) / d for d in listing.dirs if d in pages.OLD_DIRS)
        if root != str(manga_dir) and listing.cover:
            volume = describe_volume(Path(root), manga_dir, waiting)
            if volume:
                volumes.append(volume)
    return natsorted(volumes, key=lambda v: (v["title"] or v["name"], v["name"]), alg=ns.IGNORECASE)


def thumbnail_data_url(cover: Path, cache_dir: Path) -> str:
    stat = cover.stat()
    # By the file itself, not its folder: a renamed or moved volume keeps its thumbnail.
    key = hashlib.sha1(f"{cover.name}|{stat.st_mtime_ns}|{stat.st_size}".encode()).hexdigest()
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
CACHE_DIRS = ("_ocr", "_ocr_cpt", "_ocr_bokuno")  # _ocr: mokuro 0.2.2, before the fork


# bokuno's file handling and viewer need only the standard library and natsort, so the manager
# runs them itself (bokuno is in its environment), without the Fast install. With every page
# already in _ocr_bokuno (after Colab), process_volume loads no model.


def write_bokuno_html(folder: Path) -> None:
    from bokuno.html import write_html

    write_html(folder)


def finish_bokuno_volume(folder: Path) -> None:
    from bokuno import Bokuno

    pages.point_bokuno(lambda volume: pages.folder(volume, "fast"))
    Bokuno().process_volume(folder, html=True)


def ocr_made_by(folder: Path) -> dict | None:
    """What made the volume's text, from its .mokuro: {"model", "detail"}. None without a .mokuro.

    Our mokuro fork and bokuno stamp the .mokuro with ocr_engine; older mokuro versions don't.
    """
    try:
        with mokuro_path(folder).open(encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    engine = data.get("ocr_engine") if isinstance(data.get("ocr_engine"), dict) else {}
    revision = str(engine.get("model_revision") or "")[:7]
    if engine.get("id") == "mokuro-cpt":
        return {"model": "Best", "detail": f"{engine.get('model', 'manga-ocr-base-CPT-flex')} ({revision}), {engine.get('generator', 'mokuro')}"}
    if engine.get("id") == "bokuno":
        version = f" {engine['model_version']}" if engine.get("model_version") else ""
        return {"model": "Fast", "detail": f"{engine.get('model', 'PP-OCRv6_manga')}{version} ({revision}), {engine.get('generator', 'bokuno')}"}
    if engine.get("id"):
        return {"model": str(engine["id"]), "detail": str(engine.get("generator") or "")}
    return {"model": "mokuro", "detail": f"mokuro {data.get('version', '')} with manga-ocr-base".replace("  ", " ")}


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
                remove_tree(item)
        elif not (item.stem in children and item.suffix.lower() in (".mokuro", ".html")):
            remove_file(item)
    if not children:
        folder.rmdir()

    mokuro_path(folder).unlink(missing_ok=True)
    html_path(folder).unlink(missing_ok=True)
    for cache in CACHE_DIRS:
        remove_tree(folder.parent / cache / folder.name, ignore_errors=True)
    pages.remove(folder)

    _remove_if_empty(folder.parent, manga_dir)


def drop_pages(folder: Path) -> None:
    """After a volume is finished: its saved pages, of every model, were only there to resume. The
    .mokuro holds the text, and Read makes the .html from it. Also any mokuro 0.2.2 left half-done."""
    pages.remove(folder)
    for cache in CACHE_DIRS:
        remove_tree(folder.parent / cache / folder.name, ignore_errors=True)
        root = folder.parent / cache
        if root.is_dir() and not any(root.iterdir()):
            root.rmdir()


def remove_ocr(folder: Path, manga_dir: Path) -> None:
    """Delete a volume's OCR output (.mokuro, .html, saved pages of every model). The images stay."""
    mokuro_path(folder).unlink(missing_ok=True)
    html_path(folder).unlink(missing_ok=True)
    for cache in CACHE_DIRS:
        remove_tree(folder.parent / cache / folder.name, ignore_errors=True)
    pages.remove(folder)
    _remove_if_empty(folder.parent, manga_dir)


def _remove_if_empty(parent: Path, manga_dir: Path) -> None:
    """Don't leave an empty title folder, or empty page caches, behind."""
    while True:
        for cache in CACHE_DIRS:
            ocr = parent / cache
            if ocr.is_dir() and not any(ocr.iterdir()):
                ocr.rmdir()
        if parent == manga_dir or any(parent.iterdir()):
            break
        parent.rmdir()
        parent = parent.parent


# Not allowed in names on Windows, so not anywhere: a library can move between computers.
FORBIDDEN = set('<>:"/\\|?*')


def _clean_name(name: str, what: str) -> str:
    name = name.strip()
    if (
        not name or name in (".", "..") or name.endswith(".") or name in CACHE_DIRS
        or any(c in FORBIDDEN or ord(c) < 32 for c in name)
    ):
        raise ValueError(f"{what} can't be \u201c{name}\u201d. Leave out / \\ : * ? \" < > | and don't end it with a dot.")
    return name


def _same(a: Path, b: Path) -> bool:
    """True when both name the same file, as with a change of case on Windows or macOS."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _move(source: Path, target: Path) -> None:
    if not source.exists():
        return
    if _same(source, target):
        # Only the case changes: go through a temporary name, or nothing would happen.
        step = source.with_name(source.name + ".mm-moving")
        source.rename(step)
        step.rename(target)
        return
    if target.is_dir():
        remove_tree(target)  # a page cache left by a volume that's gone
    elif target.exists():
        remove_file(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(target))


def move_volume(folder: Path, manga_dir: Path, name: str, title: str | None, overwrite: bool = False) -> dict:
    """Rename a volume and/or move it into another title folder (none: a single volume in manga/).

    Its .mokuro, .html and page caches move along. The .mokuro gets the new name and title but keeps its
    volume_uuid, so readers keep their progress. Returns {"path", "html"}, where html says the .html has
    to be written again (it links the images by folder name), or {"conflict"} when the name is taken
    and overwrite isn't set.
    """
    name = _clean_name(name, "A volume name")
    title = _clean_name(title, "A title") if title and title.strip() else None
    parent = manga_dir / title if title else manga_dir
    target = parent / name
    if target == folder:
        return {"path": str(folder), "html": False}

    children = sorted(
        item.name for item in folder.iterdir() if item.is_dir() and item.name not in CACHE_DIRS and _holds_images(item)
    )
    if children:
        raise ValueError(f"{folder.name} holds other volumes ({', '.join(children)}). Move those out first.")
    if title and parent.is_dir() and any(p.is_file() and p.suffix.lower() in COVER_EXTS for p in parent.iterdir()):
        raise ValueError(f"{title} is a volume, not a title. Choose another title.")

    if not _same(target, folder) and (target.exists() or mokuro_path(target).exists() or html_path(target).exists()):
        if target.is_dir() and not any(p.is_file() and p.suffix.lower() in COVER_EXTS for p in target.iterdir()):
            raise ValueError(f"{target.relative_to(manga_dir)} is a title folder. Choose another name.")
        if not overwrite:
            files = [p for p in target.rglob("*") if p.is_file()] if target.is_dir() else []
            files += [p for p in (mokuro_path(target), html_path(target)) if p.exists()]
            return {"conflict": {
                "path": str(target), "name": str(target.relative_to(manga_dir)), "files": len(files),
                "ocrFiles": sum(p.suffix.lower() in (".mokuro", ".html") for p in files),
            }}
        if target.is_dir():
            exclude_volume(target, manga_dir)
        else:
            mokuro_path(target).unlink(missing_ok=True)
            html_path(target).unlink(missing_ok=True)

    had_mokuro = mokuro_path(folder).exists()
    had_html = html_path(folder).exists()
    old_parent = folder.parent
    _move(folder, target)
    _move(mokuro_path(folder), mokuro_path(target))
    _move_html(folder, target)
    for cache in CACHE_DIRS:
        _move(old_parent / cache / folder.name, parent / cache / name)
    pages.move(folder, target)

    if had_mokuro:
        # mokuro names the series after the folder above the volume: the library folder for single volumes.
        values = {"title": parent.name, "volume": name}
        if parent != old_parent:
            values["title_uuid"] = _title_uuid(parent, target) or str(uuid.uuid4())
        _patch_mokuro(mokuro_path(target), values)

    if parent != old_parent:
        _remove_if_empty(old_parent, manga_dir)
    return {"path": str(target), "html": had_html}


def rename_many(manga_dir: Path, renames: list[tuple[Path, str]]) -> list[dict]:
    """Rename volumes of one title together, e.g. to number them. Names may be swapped among them.

    Refuses before touching anything when a new name is taken by a volume outside the batch.
    Returns move_volume's result per volume ({"path", "html"}), in the same order.
    """
    renames = [(folder, _clean_name(name, "A volume name")) for folder, name in renames]
    parents = {folder.parent for folder, _ in renames}
    if len(parents) != 1:
        raise ValueError("Only volumes of one title can be renamed together.")
    parent = parents.pop()
    names = [name for _, name in renames]
    if len(set(names)) != len(names):
        raise ValueError("Two volumes would get the same name.")
    own = {folder.name for folder, _ in renames}
    for _, name in renames:
        target = parent / name
        if name not in own and (target.exists() or mokuro_path(target).exists() or html_path(target).exists()):
            raise ValueError(f"{target.relative_to(manga_dir)} already exists. Rename or move it first.")
    title = None if parent == manga_dir else parent.name

    # Through temporary names first, so that swaps (Volume 2 -> Volume 1 and back) work.
    staged = []
    for folder, name in renames:
        if folder.name == name:
            staged.append((folder, name, {"path": str(folder), "html": False}))
            continue
        step = f"{folder.name}.mm-renaming-{uuid.uuid4().hex[:8]}"
        first = move_volume(folder, manga_dir, step, title)
        staged.append((Path(first["path"]), name, first))
    results = []
    for folder, name, first in staged:
        if folder.name == name:
            results.append(first)
            continue
        final = move_volume(folder, manga_dir, name, title)
        results.append({"path": final["path"], "html": first["html"]})
    return results


def rename_title(title_dir: Path, manga_dir: Path, name: str) -> list[tuple[Path, Path]]:
    """Rename a title folder. Everything of its volumes is inside it (folders, .mokuro, .html, page
    caches), so it all moves along. Each .mokuro gets the new title and keeps its title_uuid, so
    readers keep the series. The .html pages link images by volume folder, which doesn't change;
    only the "<volume> – <title>" page title is patched (both models write bokuno's viewer).
    Returns (old, new) volume folders.
    A name that is taken is refused: Move to title… merges titles."""
    name = _clean_name(name, "A title")
    if title_dir.parent != manga_dir or not title_dir.is_dir():
        raise ValueError(f"{title_dir.name} is not a title folder.")
    if any(p.is_file() and p.suffix.lower() in COVER_EXTS for p in title_dir.iterdir()):
        raise ValueError(f"{title_dir.name} is a volume, not a title.")
    target = manga_dir / name
    if target == title_dir:
        return []
    if not _same(target, title_dir) and (target.exists() or mokuro_path(target).exists() or html_path(target).exists()):
        raise ValueError(f"{name} already exists. To put these volumes into it, select them and use Move to title.")
    volumes = sorted(
        item for item in title_dir.iterdir() if item.is_dir() and item.name not in CACHE_DIRS and _holds_images(item)
    )
    _move(title_dir, target)
    pages.move(title_dir, target)
    old_title = title_dir.name
    for volume in volumes:
        moved = target / volume.name
        if mokuro_path(moved).exists():
            _patch_mokuro(mokuro_path(moved), {"title": name})
        page = html_path(moved)
        if page.exists():
            text = page.read_text(encoding="utf-8")
            old_head = f"<title>{html.escape(volume.name)} – {html.escape(old_title)}</title>"
            if old_head in text:
                new_head = f"<title>{html.escape(volume.name)} – {html.escape(name)}</title>"
                page.write_text(text.replace(old_head, new_head, 1), encoding="utf-8")
    return [(volume, target / volume.name) for volume in volumes]


def _move_html(folder: Path, target: Path) -> None:
    """The reader page links its images by folder name, so a renamed volume gets the new name patched in.
    Both viewers (mokuro's and bokuno's) write each link as quote(folder) + "/" + image. A page in a form
    not recognised here is deleted instead; Read writes a new one from the .mokuro."""
    source = html_path(folder)
    if not source.exists():
        return
    old, new = quote(folder.name), quote(target.name)
    text = source.read_text(encoding="utf-8")
    patched, links = re.subn(r'(url\((?:&quot;|")|"src":")' + re.escape(old) + "/", lambda m: m.group(1) + new + "/", text)
    patched = patched.replace(f"<title>{html.escape(folder.name)}", f"<title>{html.escape(target.name)}", 1)
    source.unlink()
    if links:
        html_path(target).write_text(patched, encoding="utf-8")


def _header_field(key: str) -> re.Pattern:
    return re.compile(r'("' + re.escape(key) + r'"\s*:\s*)("(?:[^"\\]|\\.)*"|null)')


def _patch_mokuro(path: Path, values: dict) -> None:
    """Set top-level fields of a .mokuro. mokuro and bokuno both write them before "pages", so only that
    small header is edited, not the whole file (parsing and writing it again took ~50 ms per volume).
    Anything else (a field missing, another layout) goes through a full rewrite."""
    text = path.read_text(encoding="utf-8")
    end = text.find('"pages"')
    head = text[:end] if end > 0 else ""
    for key, value in values.items():
        head, found = _header_field(key).subn(lambda m: m.group(1) + json.dumps(value, ensure_ascii=False), head, count=1)
        if not found:
            break
    else:
        if end > 0:
            path.write_text(head + text[end:], encoding="utf-8")
            return
    try:
        data = json.loads(text)
    except ValueError:
        return
    if isinstance(data, dict):
        data.update(values)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _title_uuid(parent: Path, volume: Path) -> str | None:
    """The title_uuid the other volumes of a title already use, so readers keep them in one series.
    Read from the start of each file, where both writers put it."""
    for other in natsorted(parent.glob("*.mokuro"), key=lambda p: p.name):
        if other == mokuro_path(volume):
            continue
        try:
            with other.open(encoding="utf-8") as f:
                start = f.read(16384)
            found = _header_field("title_uuid").search(start[: start.find('"pages"')] if '"pages"' in start else start)
            value = json.loads(found.group(2)) if found else json.loads(other.read_text(encoding="utf-8")).get("title_uuid")
        except (OSError, ValueError, AttributeError):
            continue
        if value:
            return value
    return None


def _zip_date(path: Path) -> tuple:
    """A file's date as ZIP can hold it: 1980 to 2107. Dates outside, or that can't be read, become the
    nearest end (1980 for unreadable ones): Windows' localtime fails before 1970, and pages dated 1970 exist."""
    try:
        date = tuple(time.localtime(path.stat().st_mtime)[:6])
    except (OSError, OverflowError, ValueError):
        return (1980, 1, 1, 0, 0, 0)
    return max((1980, 1, 1, 0, 0, 0), min(date, (2107, 12, 31, 23, 59, 58)))


def zip_add(zf: zipfile.ZipFile, path: Path, arcname: str, compress_type: int | None = None) -> None:
    """ZipFile.write, but for any date (see _zip_date)."""
    info = zipfile.ZipInfo(str(arcname).replace(os.sep, "/"), date_time=_zip_date(path))
    info.external_attr = (path.stat().st_mode & 0xFFFF) << 16
    info.compress_type = zf.compression if compress_type is None else compress_type
    with path.open("rb") as source, zf.open(info, "w", force_zip64=True) as target:
        shutil.copyfileobj(source, target, 1024 * 1024)


# Marks a ZIP made by export_many. Import puts each volume listed in it back at the same place
# (file_import.EXPORT_MARKER, owner's approval), instead of the usual rules for ZIPs.
EXPORT_MARKER = "mokuromanager-export.json"


def _progress_of(files: list[Path], progress):
    """progress(done, total) in bytes, after each file. It may raise to stop the export."""
    total = sum(f.stat().st_size for f in files)
    done = 0
    if progress:
        progress(0, total)

    def advance(file: Path) -> None:
        nonlocal done
        done += file.stat().st_size
        if progress:
            progress(done, total)

    return advance


def export_many(folders: list[Path], manga_dir: Path, save_path: Path, progress=None) -> None:
    """Several volumes in one ZIP that another mokuro manager imports as they were: each volume at
    its library path (<title>/<volume> or <volume>) with its .mokuro beside it, and a list of them.
    No .html: Read makes it from the .mokuro. Images are stored, not compressed (they don't shrink)."""
    volumes = []
    for folder in folders:
        rel = folder.relative_to(manga_dir)
        if len(rel.parts) not in (1, 2):
            raise ValueError(f"{folder.name} is not in a title or directly in the library")
        volumes.append((folder, rel.as_posix()))
    contents = [(folder, rel, sorted(f for f in folder.iterdir() if f.is_file())) for folder, rel in volumes]
    advance = _progress_of([f for _, _, files in contents for f in files], progress)
    temp = save_path.with_name(save_path.name + ".part")
    try:
        with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(EXPORT_MARKER, json.dumps({"app": "mokuro manager", "format": 1, "volumes": [r for _, r in volumes]},
                                                  ensure_ascii=False, indent=1))
            for folder, rel, files in contents:
                for file in files:
                    stored = file.suffix.lower() in COVER_EXTS
                    zip_add(zf, file, f"{rel}/{file.name}", zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED)
                    advance(file)
                if mokuro_path(folder).exists():
                    zip_add(zf, mokuro_path(folder), f"{rel}.mokuro")
        temp.replace(save_path)
    finally:
        temp.unlink(missing_ok=True)


def export_zip(folder: Path, save_path: Path, progress=None) -> None:
    source = mokuro_path(folder)
    if not source.exists():
        raise FileNotFoundError(f"{source.name} does not exist yet")
    files = [f for f in sorted(folder.rglob("*")) if f.is_file()]
    advance = _progress_of(files, progress)
    temp = save_path.with_name(save_path.name + ".part")
    try:
        with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as zf:
            for file in files:  # a file's path brings its folders
                zip_add(zf, file, file.relative_to(folder.parent).as_posix())
                advance(file)
            zip_add(zf, source, source.name)
        temp.replace(save_path)
    finally:
        temp.unlink(missing_ok=True)
