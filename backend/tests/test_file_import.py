"""Layout expectations were checked against the original app's code on the same inputs."""
import zipfile
from pathlib import Path

from types import SimpleNamespace

import pytest

from mokuro_backend import file_import, library


def tree(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def write(path: Path, text="x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def make_zip(path: Path, members: dict[str, str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in members.items():
            zf.writestr(name, text)
    return path


def do_import(paths, root):
    prepared = file_import.prepare_import(paths, root)
    return prepared, prepared.apply()


def test_single_folder(tmp_path):
    write(tmp_path / "in/Vol/1.png")
    do_import([tmp_path / "in/Vol"], tmp_path)
    assert tree(tmp_path / "manga") == {"Vol/1.png"}


def test_series_folder_keeps_title_and_volume(tmp_path):
    write(tmp_path / "in/Series/Vol1/1.png")
    write(tmp_path / "in/Series/Vol2/1.png")
    do_import([tmp_path / "in/Series"], tmp_path)
    assert tree(tmp_path / "manga") == {"Series/Vol1/1.png", "Series/Vol2/1.png"}


def test_deep_folder_flattens_to_parent_and_name(tmp_path):
    write(tmp_path / "in/A/B/C/1.png")
    do_import([tmp_path / "in/A"], tmp_path)
    assert tree(tmp_path / "manga") == {"B/C/1.png"}


def test_zip_of_images_is_a_volume(tmp_path):
    archive = make_zip(tmp_path / "in/Vol.zip", {"1.png": "x", "2.png": "x"})
    do_import([archive], tmp_path)
    assert tree(tmp_path / "manga") == {"Vol/1.png", "Vol/2.png"}


def test_zip_with_root_folder_layout_matches_original(tmp_path):
    archive = make_zip(tmp_path / "in/S.zip", {"S/cover.png": "x", "S/Vol1/1.png": "x"})
    do_import([archive], tmp_path)
    assert tree(tmp_path / "manga") == {"S/S/cover.png", "S/Vol1/1.png"}


def test_loose_files_are_grouped_into_one_unnamed_volume(tmp_path):
    a = write(tmp_path / "in/1.png")
    b = write(tmp_path / "in/2.png")
    do_import([a, b], tmp_path)
    files = tree(tmp_path / "manga")
    assert len(files) == 2
    assert len({f.split("/")[0] for f in files}) == 1
    assert next(iter(files)).startswith("unnamed_volume_")


def test_sources_are_copied_not_moved(tmp_path):
    source = write(tmp_path / "in/Vol/1.png")
    do_import([tmp_path / "in/Vol"], tmp_path)
    assert source.exists()


def test_exported_zip_reimports_beside_its_mokuro(tmp_path):
    volume = tmp_path / "manga/Vol"
    write(volume / "1.png")
    write(tmp_path / "manga/Vol.mokuro", "{}")
    out = tmp_path / "out/Vol.zip"
    out.parent.mkdir()
    library.export_zip(volume, out)
    with zipfile.ZipFile(out) as zf:
        assert set(zf.namelist()) == {"Vol/1.png", "Vol.mokuro"}

    other = tmp_path / "other"
    other.mkdir()
    do_import([out], other)
    assert tree(other / "manga") == {"Vol/Vol/1.png", "Vol/Vol.mokuro"}
    assert library.scan(other / "manga")[0]["hasMokuro"]


def test_unrelated_import_does_not_delete_earlier_volumes(tmp_path):
    """The original app's shared temp/ wiped earlier volumes here."""
    archive = make_zip(tmp_path / "in/S.zip", {"S/Vol1/1.png": "x"})
    do_import([archive], tmp_path)
    write(tmp_path / "manga/S/Vol1.mokuro", "{}")
    write(tmp_path / "in/Other/1.png")
    before = tree(tmp_path / "manga")

    do_import([tmp_path / "in/Other"], tmp_path)

    assert tree(tmp_path / "manga") == before | {"Other/1.png"}


def test_temp_is_removed_after_apply_and_discard(tmp_path):
    archive = make_zip(tmp_path / "in/V.zip", {"1.png": "x"})
    prepared, _ = do_import([archive], tmp_path)
    assert not prepared.temp_dir.exists()
    prepared = file_import.prepare_import([archive], tmp_path)
    assert prepared.temp_dir.exists()
    prepared.discard()
    assert not prepared.temp_dir.exists()
    assert (tmp_path / "manga/V/1.png").exists()


def test_conflicts_are_reported_before_anything_changes(tmp_path):
    write(tmp_path / "in/S/V/1.png")
    do_import([tmp_path / "in/S"], tmp_path)
    write(tmp_path / "manga/S/V.mokuro", "{}")

    prepared = file_import.prepare_import([tmp_path / "in/S"], tmp_path)
    conflicts = {c["name"]: c for c in prepared.conflicts()}

    assert conflicts["S"]["files"] == 2
    assert conflicts["S"]["ocrFiles"] == 1
    assert (tmp_path / "manga/S/V.mokuro").exists()
    prepared.discard()
    assert (tmp_path / "manga/S/V.mokuro").exists()


def test_confirmed_reimport_replaces_the_folder(tmp_path):
    write(tmp_path / "in/S/V/1.png")
    do_import([tmp_path / "in/S"], tmp_path)
    write(tmp_path / "manga/S/V.mokuro", "{}")
    do_import([tmp_path / "in/S"], tmp_path)
    assert tree(tmp_path / "manga") == {"S/V/1.png"}


def test_importing_a_library_folder_does_not_destroy_it(tmp_path):
    write(tmp_path / "manga/Vol/1.png")
    prepared, errors = do_import([tmp_path / "manga/Vol"], tmp_path)
    assert tree(tmp_path / "manga") == {"Vol/1.png"}
    assert "already in the library" in errors[0]


def test_bad_archive_is_reported_and_others_still_import(tmp_path):
    bad = write(tmp_path / "in/bad.zip", "not a zip")
    good = make_zip(tmp_path / "in/good.zip", {"1.png": "x"})
    _, errors = do_import([bad, good], tmp_path)
    assert (tmp_path / "manga/good/1.png").exists()
    assert any("bad.zip" in e for e in errors)


def test_missing_path_is_reported(tmp_path):
    _, errors = do_import([tmp_path / "nope"], tmp_path)
    assert "Not found" in errors[0]


def test_finished_output_is_only_imported_from_a_zip(tmp_path):
    write(tmp_path / "in/S/V/1.png")
    write(tmp_path / "in/S/V.mokuro", "{}")
    write(tmp_path / "in/S/V.HTML")
    _, errors = do_import([tmp_path / "in/S"], tmp_path)
    assert tree(tmp_path / "manga") == {"S/V/1.png"}
    assert len(errors) == 1 and "V.mokuro" in errors[0] and "ZIP" in errors[0]

    archive = make_zip(tmp_path / "in/Z.zip", {"V/1.png": "x", "V.mokuro": "{}", "V.html": "x"})
    _, errors = do_import([archive], tmp_path)
    assert {"Z/V/1.png", "Z/V.mokuro", "Z/V.html"} <= tree(tmp_path / "manga") and not errors


def test_loose_finished_output_is_refused(tmp_path):
    _, errors = do_import([write(tmp_path / "in/V.mokuro", "{}"), write(tmp_path / "in/V.html")], tmp_path)
    assert tree(tmp_path / "manga") == set() and not list((tmp_path / "manga").iterdir())
    assert "V.mokuro, V.html" in errors[0]


def test_finished_output_in_a_rar_is_skipped(tmp_path, monkeypatch):
    def fake_extract(rar_list, temp_dir, errors):
        write(temp_dir / "R/V/1.png")
        write(temp_dir / "R/V.mokuro", "{}")

    monkeypatch.setattr(file_import, "extract_rar", fake_extract)
    _, errors = do_import([write(tmp_path / "in/R.rar")], tmp_path)
    assert tree(tmp_path / "manga") == {"R/V/1.png"} and "V.mokuro" in errors[0]


@pytest.mark.parametrize(
    "archive,members,volume",
    [
        ("Vol.zip", ["Vol/1.png", "Vol.mokuro", "Vol.html"], "Vol/Vol"),
        ("S.zip", ["V1/1.png", "V1.mokuro", "V1.html", "V2/1.png", "V2.mokuro", "V2.html"], "S/V1"),
        ("S.zip", ["S/V1/1.png", "S/V1.mokuro", "S/V1.html"], "S/V1"),
        ("download.zip", ["S/V1/1.png", "S/V1.mokuro", "S/V1.html"], "S/V1"),
        ("download.zip", ["a/S/V1/1.png", "a/S/V1.mokuro", "a/S/V1.html"], "S/V1"),
        ("V1.zip", ["1.png", "V1.mokuro", "V1.html"], "V1"),
        ("S.zip", ["V1/1.png", "V1/V1.mokuro", "V1/V1.html"], "S/V1"),
    ],
)
def test_finished_zip_is_recognised_in_any_layout(tmp_path, archive, members, volume):
    _, errors = do_import([make_zip(tmp_path / "in" / archive, dict.fromkeys(members, "{}"))], tmp_path)
    manga = tmp_path / "manga"
    found = library.scan(manga)
    assert not errors
    assert str(manga / volume) in [v["path"] for v in found]
    assert all(v["hasMokuro"] and v["hasHtml"] for v in found)


def test_html_for_another_folder_name_is_left_out(tmp_path):
    do_import([make_zip(tmp_path / "in/renamed.zip", {"1.png": "x", "V1.mokuro": "{}", "V1.html": "x"})], tmp_path)
    assert tree(tmp_path / "manga") == {"renamed/1.png", "renamed.mokuro"}


@pytest.mark.parametrize("macos_can_read_it", [True, False])
def test_rar_on_a_mac_without_other_tools(tmp_path, monkeypatch, macos_can_read_it):
    import rarfile

    class FakeRar:
        def __init__(self, *args): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def infolist(self): return [SimpleNamespace(filename=n, file_size=4, is_file=lambda: True) for n in ("1.png", "2.png")]

        def extractall(self, path):
            (path / "1.png").write_bytes(b"pa")
            raise rarfile.BadRarFile("Failed the read enough data")

    def bsdtar(command, **options):
        for name in ("1.png", "2.png") if macos_can_read_it else ("1.png",):
            (command[-1] / name).write_bytes(b"page")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(rarfile, "RarFile", FakeRar)
    monkeypatch.setattr(file_import, "MACOS", True)
    monkeypatch.setattr(file_import.subprocess, "run", bsdtar)
    monkeypatch.setenv("PATH", "/usr/bin")
    _, errors = do_import([write(tmp_path / "in/R.rar")], tmp_path)
    if macos_can_read_it:
        assert tree(tmp_path / "manga") == {"R/1.png", "R/2.png"} and not errors
    else:
        assert not tree(tmp_path / "manga") and "Install unar" in errors[0]


def test_keep_existing_imports_only_what_is_new(tmp_path):
    manga = tmp_path / "manga"
    write(manga / "A/1.png", "old A")
    write(manga / "A.mokuro", "{}")
    write(manga / "S/V1/1.png", "old V1")
    write(tmp_path / "in/A/1.png", "new A")
    write(tmp_path / "in/B/1.png", "B")
    write(tmp_path / "in/S/V1/1.png", "new V1")
    write(tmp_path / "in/S/V2/1.png", "V2")
    loose = write(tmp_path / "loose.png")

    prepared = file_import.prepare_import(
        [tmp_path / "in/A", tmp_path / "in/B", tmp_path / "in/S", loose], tmp_path
    )
    assert {c["name"] for c in prepared.conflicts()} == {"A", "S", "S/V1"}
    assert prepared.apply(keep_existing=True) == []

    files = tree(manga)
    unnamed = {f for f in files if f.startswith("unnamed_volume_")}
    assert files - unnamed == {"A/1.png", "A.mokuro", "B/1.png", "S/V1/1.png", "S/V2/1.png"} and len(unnamed) == 1
    assert (manga / "A/1.png").read_text() == "old A" and (manga / "S/V1/1.png").read_text() == "old V1"
    assert not list(file_import.imports_root(tmp_path).iterdir())


def test_replace_is_still_the_default(tmp_path):
    write(tmp_path / "manga/A/1.png", "old")
    write(tmp_path / "in/A/1.png", "new")
    do_import([tmp_path / "in/A"], tmp_path)
    assert (tmp_path / "manga/A/1.png").read_text() == "new"
