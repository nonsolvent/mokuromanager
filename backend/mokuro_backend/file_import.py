"""Import logic ported from the original app.

The layout rules are unchanged. A top-level folder or archive becomes
manga/<name>, a nested folder becomes manga/<parent>/<name>, and loose files
become manga/unnamed_volume_<id>.

Differences from the original, all of them safety fixes:
  * each import extracts into its own temp folder, deleted afterwards. A shared
    temp/ made later imports delete earlier volumes.
  * preparing and applying are separate, so overwrites can be confirmed first.
  * a folder is never overwritten by itself (dropping a folder from manga/).
  * errors are collected and shown rather than printed.

Finished volumes (.mokuro, .html) are only imported from a ZIP, which keeps them
together with their images. Anywhere else those files are skipped. They are placed
beside their volume, whatever the folders in the ZIP look like.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .layout import MACOS
import json

from .library import CACHE_DIRS, COVER_EXTS, EXPORT_MARKER, remove_file, remove_tree, writable

IMPORTS_SUBDIR = "imports"
FINISHED_EXTS = {".mokuro", ".html"}


class Progress:
    """Bytes unpacked or placed so far, for the import's progress bar. report(stage, done, total)."""

    def __init__(self, report=None):
        self.report = report
        self.stage = ""
        self.done = 0
        self.total = 0

    def start(self, stage: str, total: int) -> None:
        self.stage, self.done, self.total = stage, 0, total
        self._send()

    def add(self, size: int) -> None:
        self.done += size
        self._send()

    def placed(self, path: Path) -> None:
        try:
            self.add(path.stat().st_size)
        except OSError:
            pass

    def _send(self) -> None:
        if self.report and self.total:
            self.report(self.stage, min(self.done, self.total), self.total)


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def sort_file_type(list_of_files, dir_list=None, rar_list=None, zip_list=None, single_volume_dir_list=None, depth=0):
    if dir_list is None:
        dir_list = []
    if rar_list is None:
        rar_list = []
    if zip_list is None:
        zip_list = []
    if single_volume_dir_list is None:
        single_volume_dir_list = []

    for file in list_of_files:
        if file.is_dir():
            if depth == 0:
                single_volume_dir_list.append(file)
            else:
                dir_list.append(file)
            sort_file_type(list(file.iterdir()), dir_list, rar_list, zip_list, single_volume_dir_list, depth + 1)
        elif file.suffix.lower() == ".rar":
            rar_list.append(file)
        elif file.suffix.lower() == ".zip":
            zip_list.append(file)

    return dir_list, rar_list, zip_list, single_volume_dir_list


def is_finished_output(file: Path) -> bool:
    return file.suffix.lower() in FINISHED_EXTS


def skip_message(skipped: list[str]) -> str:
    names = ", ".join(skipped[:3]) + (f" and {len(skipped) - 3} more" if len(skipped) > 3 else "")
    return f"Skipped {names}. Finished volumes can only be imported as a ZIP that holds the images and the .mokuro file"


def extract_zip(zip_list, temp_dir, errors, progress=None):
    progress = progress or Progress()
    for file in zip_list:
        extract_path = temp_dir / file.stem
        try:
            with zipfile.ZipFile(file, "r") as zip_ref:
                extract_path.mkdir(exist_ok=True)
                for member in zip_ref.infolist():
                    zip_ref.extract(member, extract_path)
                    progress.add(member.file_size)
        except Exception as e:
            errors.append(f"Could not extract {file.name}: {e}")


def unpack_with_macos(file, rar, extract_path):
    """macOS's own tool often can't give single files out of a RAR, which is how rarfile asks for them."""
    remove_tree(extract_path)
    extract_path.mkdir()
    result = subprocess.run(["/usr/bin/bsdtar", "-xf", file, "-C", extract_path], stdin=subprocess.DEVNULL, capture_output=True)
    wanted = {i.filename: i.file_size for i in rar.infolist() if i.is_file()}
    complete = all((extract_path / n).is_file() and (extract_path / n).stat().st_size == size for n, size in wanted.items())
    if result.returncode != 0 or not complete:
        remove_tree(extract_path)  # half a volume would look like a whole one
        raise ValueError(
            "macOS can't read this kind of RAR by itself. Install unar from Homebrew, or unpack the file yourself and import the folder"
        )


def extract_rar(rar_list, temp_dir, errors, progress=None):
    progress = progress or Progress()
    if not rar_list:
        return
    import rarfile

    if os.name == "nt":
        # Their installers don't add them to PATH.
        programs = os.environ.get("ProgramFiles", r"C:\Program Files")
        for folder in (rf"{programs}\7-Zip", rf"{programs}\WinRAR"):
            if folder not in os.environ["PATH"]:
                os.environ["PATH"] += os.pathsep + folder
        rarfile.BSDTAR_TOOL = "tar"  # comes with Windows; only used without the others
    if MACOS:
        # Apps don't get the PATH of the terminal, which has Homebrew's folders.
        for folder in ("/opt/homebrew/bin", "/usr/local/bin"):
            if folder not in os.environ["PATH"].split(os.pathsep):
                os.environ["PATH"] += os.pathsep + folder
    for file in rar_list:
        extract_path = temp_dir / file.stem
        try:
            with rarfile.RarFile(file, "r") as rar_ref:
                extract_path.mkdir(exist_ok=True)
                try:
                    rar_ref.extractall(extract_path)
                except rarfile.BadRarFile:
                    if not MACOS:
                        raise
                    unpack_with_macos(file, rar_ref, extract_path)
        except rarfile.RarCannotExec:
            errors.append(f"Could not extract {file.name}: RAR files need unrar, unar or 7zip installed on this computer")
        except Exception as e:
            errors.append(f"Could not extract {file.name}: {e}")
        progress.add(_size(file))  # a whole archive at a time: the RAR tools report nothing on the way


def _loose(filelist):
    return [f for f in filelist if not (f.is_dir() or f.suffix.lower() in (".rar", ".zip")) and not is_finished_output(f)]


def group_noparent_files(filelist, manga_dir, errors, skipped, progress=None):
    progress = progress or Progress()
    filelist = [f for f in filelist if not (f.is_dir() or f.suffix.lower() in (".rar", ".zip"))]
    skipped += [f.name for f in filelist if is_finished_output(f)]
    filelist = [f for f in filelist if not is_finished_output(f)]
    if not filelist:
        return None

    dest_path = manga_dir / ("unnamed_volume_" + uuid.uuid4().hex[:8])
    try:
        dest_path.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        errors.append(f"Could not create {dest_path}: {e}")
        return None

    for file in filelist:
        try:
            shutil.copy2(file, dest_path / file.name)
            writable(dest_path / file.name)
            progress.placed(dest_path / file.name)
        except Exception as e:
            errors.append(f"Could not copy {file.name}: {e}")
    return dest_path


def read_bundle(folder: Path, errors: list[str]) -> list[tuple[Path, str]]:
    """An extracted ZIP made by library.export_many: (volume folder, its library path) for each listed
    volume. Owner's approval: such a ZIP goes back exactly where it was, not by the rules above."""
    try:
        listed = json.loads((folder / EXPORT_MARKER).read_text(encoding="utf-8"))["volumes"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        errors.append(f"Could not read the volume list in {folder.name}: {e}")
        return []
    found = []
    for rel in listed:
        parts = Path(str(rel)).parts if isinstance(rel, str) else ()
        safe = len(parts) in (1, 2) and not any(p in ("", ".", "..") or p in CACHE_DIRS or "\\" in p for p in parts)
        if not safe or Path(str(rel)).is_absolute() or not (folder / rel).is_dir():
            errors.append(f"Skipped {rel!r} from {folder.name}: not a volume in it")
            continue
        found.append((folder / rel, "/".join(parts)))
    return found


def _all_dirs(dir_list, dir_list_temp, single_volume, single_volume_temp):
    return (
        [(d, True, True) for d in single_volume_temp]
        + [(d, False, True) for d in dir_list_temp]
        + [(d, True, False) for d in single_volume]
        + [(d, False, False) for d in dir_list]
    )


def destination(my_dir: Path, is_shallow: bool, manga_dir: Path) -> Path:
    if is_shallow:
        return manga_dir / my_dir.name
    return manga_dir / my_dir.parent.name / my_dir.name


def _would_destroy_source(source: Path, dest: Path) -> bool:
    source, dest = source.resolve(), dest.resolve()
    return source == dest or dest in source.parents


def place_finished_output(folders, manga_dir, errors):
    """Move each extracted .mokuro and .html beside its volume, once the images are in place."""
    for my_dir, dest_dir in folders:
        files = [f for f in my_dir.iterdir() if f.is_file() and is_finished_output(f)]
        loose = [f for f in files if not (my_dir / f.stem).is_dir()]
        # A single .mokuro among the images belongs to them.
        inside = len({f.stem for f in loose if f.suffix.lower() == ".mokuro"}) == 1 and dest_dir.is_dir() and any(
            f.is_file() and f.suffix.lower() in COVER_EXTS for f in dest_dir.iterdir()
        )
        for file in files:
            if file not in loose:
                target = destination(my_dir / file.stem, False, manga_dir).parent / file.name
            elif inside:
                if file.suffix.lower() == ".html" and file.stem != dest_dir.name:
                    continue  # its links name another folder. Read makes a new one.
                target = dest_dir.parent / (dest_dir.name + file.suffix.lower())
            else:
                target = dest_dir / file.name
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(file, target)
                writable(target)
            except Exception as e:
                errors.append(f"Could not add {file.name}: {e}")


def place_bundled(bundled, manga_dir, errors, keep=(), progress=None):
    progress = progress or Progress()
    """Each volume of an exported ZIP at its own library path, with its .mokuro (and .html, if any) beside it."""
    for my_dir, rel in bundled:
        dest = manga_dir / rel
        if dest in keep:
            continue
        try:
            if dest.exists():
                remove_tree(dest)
            dest.mkdir(parents=True)
            for file in my_dir.iterdir():
                if file.is_file():
                    shutil.move(file, dest / file.name)
                    writable(dest / file.name)
                    progress.placed(dest / file.name)
            for ext in sorted(FINISHED_EXTS):
                output = my_dir.parent / f"{my_dir.name}{ext}"
                if output.is_file():
                    shutil.move(output, dest.parent / output.name)
        except Exception as e:
            errors.append(f"Could not add {rel}: {e}")


def move_files(dir_list, dir_list_temp, single_volume, single_volume_temp, manga_dir, errors, skipped, keep=(), progress=None):
    """keep: library folders that stay as they are ("Keep existing"); what would go there is left out."""
    progress = progress or Progress()
    extracted = []
    made = []
    for my_dir, is_shallow, is_temp in _all_dirs(dir_list, dir_list_temp, single_volume, single_volume_temp):
        dest_path = destination(my_dir, is_shallow, manga_dir)
        if dest_path in keep:
            continue

        if not is_temp and _would_destroy_source(my_dir, dest_path):
            errors.append(f"Skipped {my_dir}: it is already in the library")
            continue

        if dest_path.exists():
            try:
                remove_tree(dest_path)
            except Exception as e:
                errors.append(f"Could not replace {dest_path}: {e}")
                continue
        try:
            dest_path.mkdir(parents=True, exist_ok=True)
            made.append(dest_path)
        except Exception as e:
            errors.append(f"Could not create {dest_path}: {e}")
            continue

        if is_temp:
            extracted.append((my_dir, dest_path))
        for file in my_dir.iterdir():
            if file.is_file():
                if is_finished_output(file):
                    if not is_temp:
                        skipped.append(file.name)
                    continue
                try:
                    if is_temp:
                        shutil.move(file, dest_path / file.name)
                        writable(dest_path / file.name)
                    else:
                        shutil.copy2(file, dest_path / file.name)
                        writable(dest_path / file.name)
                    progress.placed(dest_path / file.name)
                except Exception as e:
                    errors.append(f"Could not add {file.name}: {e}")
    place_finished_output(extracted, manga_dir, errors)
    # A folder that only held folders, like the root folder of S.zip (S/V/...), got a library folder
    # (manga/S/S) and nothing to put in it. Deepest first, so a parent emptied that way goes too.
    for folder in sorted(set(made), key=lambda p: len(p.parts), reverse=True):
        try:
            if folder != manga_dir and folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
        except OSError:
            pass


@dataclass
class PreparedImport:
    dropped: list[Path]
    manga_dir: Path
    temp_dir: Path
    dir_list: list[Path]
    single_volume: list[Path]
    dir_list_temp: list[Path]
    single_volume_temp: list[Path]
    errors: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    # From ZIPs made by Export ZIP of several volumes: (extracted volume folder, its library path).
    bundled: list[tuple[Path, str]] = field(default_factory=list)

    def _destinations(self):
        for my_dir, is_shallow, is_temp in _all_dirs(self.dir_list, self.dir_list_temp, self.single_volume, self.single_volume_temp):
            yield my_dir, destination(my_dir, is_shallow, self.manga_dir), is_temp
        for my_dir, rel in self.bundled:
            yield my_dir, self.manga_dir / rel, True

    def conflicts(self) -> list[dict]:
        """Existing library folders this import would replace, with what they hold."""
        found: dict[Path, dict] = {}
        for my_dir, dest, is_temp in self._destinations():
            if dest in found or not dest.is_dir():
                continue
            if not is_temp and _would_destroy_source(my_dir, dest):
                continue
            files = [p for p in dest.rglob("*") if p.is_file()]
            if files:
                found[dest] = {
                    "path": str(dest),
                    "name": str(dest.relative_to(self.manga_dir)),
                    "files": len(files),
                    "ocrFiles": sum(p.suffix.lower() in (".mokuro", ".html") for p in files),
                }
        return list(found.values())

    def _bytes_to_place(self, keep) -> int:
        total = sum(_size(f) for f in _loose(self.dropped))
        for my_dir, dest, is_temp in self._destinations():
            if dest in keep or (not is_temp and _would_destroy_source(my_dir, dest)):
                continue
            total += sum(_size(f) for f in my_dir.iterdir() if f.is_file() and not is_finished_output(f))
        return total

    def apply(self, keep_existing: bool = False, report=None) -> list[str]:
        """keep_existing: leave the folders in conflicts() as they are and import only the rest.
        report(stage, done, total): bytes placed in the library so far."""
        keep = {Path(c["path"]) for c in self.conflicts()} if keep_existing else set()
        progress = Progress(report)
        try:
            progress.start("copy", self._bytes_to_place(keep))
            group_noparent_files(self.dropped, self.manga_dir, self.errors, self.skipped, progress)
            move_files(
                self.dir_list,
                self.dir_list_temp,
                self.single_volume,
                self.single_volume_temp,
                self.manga_dir,
                self.errors,
                self.skipped,
                keep,
                progress,
            )
            place_bundled(self.bundled, self.manga_dir, self.errors, keep, progress)
            if self.skipped:
                self.errors.append(skip_message(self.skipped))
        finally:
            self.discard()
        return self.errors

    def discard(self) -> None:
        remove_tree(self.temp_dir, ignore_errors=True)


def imports_root(root: Path) -> Path:
    return root / "temp" / IMPORTS_SUBDIR


def clean_stale_imports(root: Path) -> None:
    remove_tree(imports_root(root), ignore_errors=True)


def _unpacked_size(zip_list, rar_list) -> int:
    total = sum(_size(f) for f in rar_list)
    for file in zip_list:
        try:
            with zipfile.ZipFile(file) as zf:
                total += sum(i.file_size for i in zf.infolist())
        except Exception:
            pass  # extract_zip reports it
    return total


def prepare_import(dropped_files: list[Path], root: Path, manga_dir: Path | None = None, report=None) -> PreparedImport:
    """report(stage, done, total): bytes unpacked from the archives so far."""
    manga_dir = manga_dir or root / "manga"
    manga_dir.mkdir(exist_ok=True)
    temp_dir = imports_root(root) / uuid.uuid4().hex
    temp_dir.mkdir(parents=True)

    errors: list[str] = []
    skipped: list[str] = []
    existing = []
    for path in dropped_files:
        if path.exists():
            existing.append(path)
        else:
            errors.append(f"Not found: {path}")

    try:
        dir_list, rar_list, zip_list, single_volume = sort_file_type(existing)
        progress = Progress(report)
        progress.start("unpack", _unpacked_size(zip_list, rar_list))
        extract_rar(rar_list, temp_dir, errors, progress)
        for file in [p for p in temp_dir.rglob("*") if p.is_file() and is_finished_output(p)]:
            skipped.append(file.name)
            remove_file(file)
        extract_zip(zip_list, temp_dir, errors, progress)
        extracted = list(temp_dir.iterdir())
        bundles = [d for d in extracted if (d / EXPORT_MARKER).is_file()]
        bundled = [volume for bundle in bundles for volume in read_bundle(bundle, errors)]
        dir_list_temp, _, _, single_volume_temp = sort_file_type([d for d in extracted if d not in bundles])
    except Exception:
        remove_tree(temp_dir, ignore_errors=True)
        raise

    return PreparedImport(
        dropped=existing,
        manga_dir=manga_dir,
        temp_dir=temp_dir,
        dir_list=dir_list,
        single_volume=single_volume,
        dir_list_temp=dir_list_temp,
        single_volume_temp=single_volume_temp,
        errors=errors,
        skipped=skipped,
        bundled=bundled,
    )
