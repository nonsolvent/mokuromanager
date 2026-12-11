"""Layout expectations were checked against the original app's code on the same inputs."""
import zipfile
from pathlib import Path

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
