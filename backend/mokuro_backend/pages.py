"""Where a volume's finished OCR pages wait until the whole volume is done: in the app's data folder,
not in the library (owner's choice: the library holds only volumes, .mokuro and .html).

  <data>/pages/<library key>/<model>/<title>/<volume>/<page>.json   (or <model>/<volume>/ for single volumes)

The key keeps two libraries apart. A volume's pages are deleted once its .mokuro is written; they
are only there to resume a cancelled or crashed job. Older versions kept them beside the volumes,
in _ocr_cpt/ (Best) and _ocr_bokuno/ (Fast): `migrate` moves those of unfinished volumes here and
deletes the rest. mokuro 0.2.2's _ocr/ is the original app's and stays where it is.

The fork and bokuno both put their pages beside the volume, so the workers point them here
(`point_mokuro`, `point_bokuno`): one volume at a time, the folder sent with each job.
"""
from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

MODELS = {"legacy": "best", "fast": "fast"}
OLD_DIRS = {"_ocr_cpt": "legacy", "_ocr_bokuno": "fast"}

_root: Path | None = None
_library: Path | None = None


def configure(data: Path, library: Path | None) -> None:
    global _root, _library
    _library = library.resolve() if library else None
    _root = data / "pages" / hashlib.sha256(str(_library).encode("utf-8")).hexdigest()[:16] if _library else None


def folder(volume: Path, engine: str) -> Path:
    return _root / MODELS[engine] / _relative_new(volume)


def _in_library(path: Path) -> bool:
    try:
        _relative_new(path)
        return True
    except (RuntimeError, ValueError):
        return False


def has_any(volume: Path) -> bool:
    if not _in_library(volume):
        return False
    return any(_has_files(folder(volume, engine)) for engine in MODELS)


def waiting(manga_dir: Path) -> set[tuple[str, ...]] | None:
    """Every volume with saved pages, for any model, as its path inside the library (title, volume) or
    (volume,): one walk of the store, which is nearly always empty, instead of a look per volume.
    None if manga_dir isn't the library this store belongs to."""
    if _root is None or manga_dir.resolve() != _library:
        return None
    found: set[tuple[str, ...]] = set()
    for model in MODELS.values():
        base = _root / model
        for path, _, files in os.walk(base):
            if files:
                found.add(Path(path).relative_to(base).parts)
    return found


def _has_files(path: Path) -> bool:
    try:
        with os.scandir(path) as entries:
            return any(True for _ in entries)
    except OSError:
        return False


def remove(volume: Path, engines=MODELS) -> None:
    if not _in_library(volume):
        return
    for engine in engines:
        path = folder(volume, engine)
        _remove(path)
        _prune(path.parent, _root.parent)


def move(old: Path, new: Path) -> None:
    """After a volume or title folder moved in the library (old and new: its paths, both in the library)."""
    if not (_in_library(old) and _in_library(new)):
        return
    for engine in MODELS:
        source, target = _root / MODELS[engine] / _relative_new(old), _root / MODELS[engine] / _relative_new(new)
        if source.exists() and source != target:
            _remove(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(source, target)
            _prune(source.parent, _root.parent)


def _relative_new(path: Path) -> Path:
    # A path that may not exist (any more): resolve its parent, which does.
    if _root is None or _library is None:
        raise RuntimeError("No library chosen")
    return (path.parent.resolve() / path.name).relative_to(_library)


def _prune(path: Path, stop: Path) -> None:
    while path != stop and stop in path.parents:
        try:
            path.rmdir()
        except OSError:
            return
        path = path.parent


def migrate(old_dirs: list[Path]) -> None:
    """Old page folders found in the library (<title>/_ocr_cpt, <title>/_ocr_bokuno): pages of volumes
    still without a .mokuro move here, the others are deleted."""
    for cache in old_dirs:
        engine = OLD_DIRS.get(cache.name)
        if engine is None or not cache.is_dir():
            continue
        for item in list(cache.iterdir()):
            volume = cache.parent / item.name
            target = folder(volume, engine) if volume.is_dir() else None
            if item.is_dir() and target and not (cache.parent / f"{item.name}.mokuro").exists() and not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(item, target)
            elif item.is_dir():
                _remove(item)
            else:
                item.unlink(missing_ok=True)
        try:
            cache.rmdir()
        except OSError:
            pass


def _remove(path: Path) -> None:
    from .library import remove_tree

    remove_tree(path, ignore_errors=True)


def point_mokuro(get) -> None:
    """The mokuro fork keeps each volume's pages in Volume.path_ocr_cache; get(volume folder) says where."""
    from mokuro.volume import Volume

    Volume.path_ocr_cache = property(lambda volume: Path(get(volume.path_in)))


def point_bokuno(get) -> None:
    """bokuno keeps them in Volume.path_ocr, set when a volume is opened; get(volume folder) says where."""
    from bokuno import volume as bokuno_volume

    cls = bokuno_volume.Volume
    init = getattr(cls, "_original_init", cls.__init__)

    def patched(self, path):
        init(self, path)
        self.path_ocr = Path(get(self.path))

    cls._original_init = init
    cls.__init__ = patched
