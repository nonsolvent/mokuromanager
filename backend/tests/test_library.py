import json
import pytest
from pathlib import Path

from PIL import Image

from mokuro_backend import library


def png(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (800, 1200), "white").save(path)


def test_scan_finds_volumes_and_their_state(tmp_path):
    manga = tmp_path / "manga"
    png(manga / "Solo/2.png")
    png(manga / "Solo/10.png")
    png(manga / "Series/Vol1/1.png")
    (manga / "Series/Vol1.mokuro").write_text("{}")
    (manga / "Series/Vol1.html").write_text("")
    (manga / "_ocr/Solo").mkdir(parents=True)
    (manga / "_ocr/Solo/2.json").write_text("{}")

    volumes = {v["name"]: v for v in library.scan(manga)}

    assert set(volumes) == {"Solo", "Vol1"}
    assert volumes["Solo"]["title"] is None
    assert volumes["Solo"]["pages"] == 2
    assert Path(volumes["Solo"]["cover"]).name == "2.png"
    assert not volumes["Solo"]["hasMokuro"]
    assert volumes["Vol1"]["title"] == "Series"
    assert volumes["Vol1"]["hasMokuro"] and volumes["Vol1"]["hasHtml"]


def test_gif_only_folder_counts_as_volume_but_has_no_ocr_pages(tmp_path):
    png(tmp_path / "manga/Gifs/1.gif")
    volume = library.scan(tmp_path / "manga")[0]
    assert volume["name"] == "Gifs"
    assert volume["pages"] == 0


def test_thumbnail_is_small_and_cached(tmp_path):
    cover = tmp_path / "1.png"
    png(cover)
    cache = tmp_path / "thumbs"
    first = library.thumbnail_data_url(cover, cache)
    assert first.startswith("data:image/webp;base64,")
    assert len(list(cache.iterdir())) == 1
    assert library.thumbnail_data_url(cover, cache) == first
    assert len(list(cache.iterdir())) == 1


def tree(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def ocr_output(folder: Path):
    (folder.parent / f"{folder.name}.mokuro").write_text("{}")
    (folder.parent / f"{folder.name}.html").write_text("")
    cache = folder.parent / "_ocr" / folder.name
    cache.mkdir(parents=True)
    (cache / "1.json").write_text("{}")


def test_exclude_removes_volume_and_ocr_output_only(tmp_path):
    manga = tmp_path / "manga"
    png(manga / "Series/Vol1/1.png")
    png(manga / "Series/Vol2/1.png")
    ocr_output(manga / "Series/Vol1")
    ocr_output(manga / "Series/Vol2")

    library.exclude_volume(manga / "Series/Vol1", manga)

    assert tree(manga) == {"Series/Vol2/1.png", "Series/Vol2.mokuro", "Series/Vol2.html", "Series/_ocr/Vol2/1.json"}


def test_excluding_last_volume_removes_empty_title_folder(tmp_path):
    manga = tmp_path / "manga"
    png(manga / "Series/Vol1/1.png")
    ocr_output(manga / "Series/Vol1")

    library.exclude_volume(manga / "Series/Vol1", manga)

    assert list(manga.iterdir()) == []
    assert manga.is_dir()


def test_excluding_a_top_level_volume_keeps_the_others(tmp_path):
    manga = tmp_path / "manga"
    png(manga / "A/1.png")
    png(manga / "B/1.png")
    ocr_output(manga / "A")
    ocr_output(manga / "B")

    library.exclude_volume(manga / "A", manga)

    assert tree(manga) == {"B/1.png", "B.mokuro", "B.html", "_ocr/B/1.json"}


def test_excluding_a_folder_keeps_volumes_nested_inside_it(tmp_path):
    manga = tmp_path / "manga"
    png(manga / "S/cover.png")
    (manga / "S/notes.txt").write_text("x")
    (manga / "S/empty_dir").mkdir()
    png(manga / "S/Vol1/1.png")
    ocr_output(manga / "S/Vol1")
    ocr_output(manga / "S")

    library.exclude_volume(manga / "S", manga)

    assert tree(manga) == {"S/Vol1/1.png", "S/Vol1.mokuro", "S/Vol1.html", "S/_ocr/Vol1/1.json"}
    assert [v["name"] for v in library.scan(manga)] == ["Vol1"]


def test_exclude_also_removes_the_fast_models_page_cache(tmp_path):
    manga = tmp_path / "manga"
    png(manga / "Series/Vol1/1.png")
    png(manga / "Series/Vol2/1.png")
    for vol in ("Vol1", "Vol2"):
        cache = manga / "Series/_ocr_bokuno" / vol
        cache.mkdir(parents=True)
        (cache / "1.json").write_text("{}")
    library.exclude_volume(manga / "Series/Vol1", manga)
    assert tree(manga) == {"Series/Vol2/1.png", "Series/_ocr_bokuno/Vol2/1.json"}
    library.exclude_volume(manga / "Series/Vol2", manga)
    assert list(manga.iterdir()) == []


def test_volumes_made_by_the_fast_model_are_recognised(tmp_path):
    folder = tmp_path / "S/V"
    folder.mkdir(parents=True)
    mokuro = tmp_path / "S/V.mokuro"
    assert not library.made_by_bokuno(folder)
    mokuro.write_text('{"version": "0.2.2", "pages": []}')
    assert not library.made_by_bokuno(folder)
    mokuro.write_text('{"version": "0.1.0", "ocr_engine": {"id": "bokuno"}, "pages": []}')
    assert library.made_by_bokuno(folder)
    mokuro.write_text("not json")
    assert not library.made_by_bokuno(folder)


def volume_with_output(manga: Path, rel: str, title_uuid: str = "t-old", engine: str | None = None) -> Path:
    folder = manga / rel
    png(folder / "1.png")
    data = {"version": "0.4.0", "title": folder.parent.name, "title_uuid": title_uuid, "volume": folder.name,
            "volume_uuid": "v-" + folder.name, "pages": [{"img_path": "1.png", "blocks": []}]}
    if engine:
        data["ocr_engine"] = {"id": engine}
    (folder.parent / f"{folder.name}.mokuro").write_text(json.dumps(data, ensure_ascii=False))
    (folder.parent / f"{folder.name}.html").write_text("old page")
    for cache in library.CACHE_DIRS:
        (folder.parent / cache / folder.name).mkdir(parents=True)
        (folder.parent / cache / folder.name / "1.json").write_text("{}")
    return folder


def mokuro_of(path: Path) -> dict:
    return json.loads(path.with_name(path.name + ".mokuro").read_text(encoding="utf-8"))


def test_renaming_moves_everything_that_belongs_to_the_volume(tmp_path):
    manga = tmp_path / "manga"
    folder = volume_with_output(manga, "Series/Vol1")
    result = library.move_volume(folder, manga, " 第1巻 ", "Series")
    target = manga / "Series/第1巻"
    assert result == {"path": str(target), "html": True}
    assert tree(manga) == {"Series/第1巻/1.png", "Series/第1巻.mokuro"} | {f"Series/{c}/第1巻/1.json" for c in library.CACHE_DIRS}
    data = mokuro_of(target)
    assert (data["volume"], data["title"], data["title_uuid"], data["volume_uuid"]) == ("第1巻", "Series", "t-old", "v-Vol1")


def test_moving_to_another_title_joins_its_series_and_removes_the_empty_one(tmp_path):
    manga = tmp_path / "manga"
    folder = volume_with_output(manga, "Old/Vol1")
    volume_with_output(manga, "New/Vol2", title_uuid="t-new")
    library.move_volume(folder, manga, "Vol1", "New")
    assert not (manga / "Old").exists()
    data = mokuro_of(manga / "New/Vol1")
    assert (data["title"], data["title_uuid"], data["volume_uuid"]) == ("New", "t-new", "v-Vol1")

    # A new title gets a new series id; no title makes a single volume, named after the library folder as mokuro does.
    library.move_volume(manga / "New/Vol1", manga, "Vol1", "Brand new")
    assert mokuro_of(manga / "Brand new/Vol1")["title_uuid"] not in ("t-old", "t-new")
    library.move_volume(manga / "Brand new/Vol1", manga, "Vol1", None)
    assert mokuro_of(manga / "Vol1")["title"] == "manga" and not (manga / "Brand new").exists()
    assert (manga / "_ocr_cpt/Vol1/1.json").exists() and not (manga / "New/_ocr_cpt/Vol1").exists()


def test_a_taken_name_asks_first_then_replaces(tmp_path):
    manga = tmp_path / "manga"
    folder = volume_with_output(manga, "S/A")
    volume_with_output(manga, "S/B")
    png(manga / "S/B/2.png")
    result = library.move_volume(folder, manga, "B", "S")
    assert result == {"conflict": {"path": str(manga / "S/B"), "name": "S/B", "files": 4, "ocrFiles": 2}}
    assert (manga / "S/A").exists()

    library.move_volume(folder, manga, "B", "S", overwrite=True)
    assert tree(manga / "S/B") == {"1.png"} and mokuro_of(manga / "S/B")["volume_uuid"] == "v-A"
    assert not (manga / "S/A").exists() and not (manga / "S/_ocr_cpt/A").exists()


def test_a_volume_without_ocr_moves_too(tmp_path):
    manga = tmp_path / "manga"
    png(manga / "Solo/1.png")
    assert library.move_volume(manga / "Solo", manga, "Solo", "Series") == {"path": str(manga / "Series/Solo"), "html": False}
    assert tree(manga) == {"Series/Solo/1.png"}


def test_moves_that_would_break_the_layout_are_refused(tmp_path):
    import pytest

    manga = tmp_path / "manga"
    folder = volume_with_output(manga, "S/A")
    png(manga / "Single/1.png")
    png(manga / "Parent/1.png")
    png(manga / "Parent/Child/1.png")
    for name, title, message in [
        ("a/b", "S", "can't be"),
        ("A.", "S", "can't be"),
        ("_ocr_cpt", "S", "can't be"),
        ("A", "Single", "is a volume, not a title"),
        ("S", None, "is a title folder"),
    ]:
        with pytest.raises(ValueError, match=message):
            library.move_volume(folder, manga, name, title)
    with pytest.raises(ValueError, match="holds other volumes"):
        library.move_volume(manga / "Parent", manga, "Other", None)
    assert (manga / "S/A/1.png").exists() and library.move_volume(folder, manga, "A", "S") == {"path": str(folder), "html": False}


def test_removing_ocr_keeps_the_images(tmp_path):
    manga = tmp_path / "manga"
    folder = volume_with_output(manga, "S/A")
    volume_with_output(manga, "S/B")
    assert library.describe_volume(folder, manga)["hasOcrPages"]
    library.remove_ocr(folder, manga)
    assert tree(manga / "S") == {"A/1.png", "B/1.png", "B.mokuro", "B.html"} | {f"{c}/B/1.json" for c in library.CACHE_DIRS}
    described = library.describe_volume(folder, manga)
    assert not (described["hasMokuro"] or described["hasHtml"] or described["hasOcrPages"])

    library.remove_ocr(manga / "S/B", manga)  # the last one: the emptied cache folders go too
    assert tree(manga) == {"S/A/1.png", "S/B/1.png"} and sorted(p.name for p in (manga / "S").iterdir()) == ["A", "B"]


def test_numbering_volumes_with_swaps(tmp_path):
    import pytest

    manga = tmp_path / "manga"
    a = volume_with_output(manga, "S/Volume 2")
    b = volume_with_output(manga, "S/Volume 1")
    c = volume_with_output(manga, "S/extra")
    results = library.rename_many(manga, [(a, "Volume 1"), (b, "Volume 2"), (c, "Volume 3")])
    assert [Path(r["path"]).name for r in results] == ["Volume 1", "Volume 2", "Volume 3"]
    assert all(r["html"] for r in results)
    assert mokuro_of(manga / "S/Volume 1")["volume_uuid"] == "v-Volume 2"
    assert mokuro_of(manga / "S/Volume 3")["volume"] == "Volume 3"
    assert not [p for p in manga.rglob("*") if "mm-renaming" in p.name]
    assert {p.name for p in (manga / "S/_ocr_cpt").iterdir()} == {"Volume 1", "Volume 2", "Volume 3"}

    other = volume_with_output(manga, "S/Other")
    with pytest.raises(ValueError, match="already exists"):
        library.rename_many(manga, [(other, "Volume 3")])
    with pytest.raises(ValueError, match="same name"):
        library.rename_many(manga, [(manga / "S/Volume 1", "X"), (manga / "S/Volume 2", "X")])
    single = volume_with_output(manga, "Single")
    with pytest.raises(ValueError, match="one title"):
        library.rename_many(manga, [(other, "A"), (single, "B")])
    assert (manga / "S/Other").exists() and (manga / "S/Volume 1").exists()


def test_info_tells_which_model_made_the_text(tmp_path):
    manga = tmp_path / "manga"
    png(manga / "V/1.png")
    folder = manga / "V"
    assert library.ocr_made_by(folder) is None
    stamps = [
        ({"version": "0.4.0", "ocr_engine": {"id": "mokuro-cpt", "generator": "mokuro 0.4.0", "model": "muscgab/manga-ocr-base-CPT-flex", "model_revision": "9cc15742f8dc"}},
         {"model": "Best", "detail": "muscgab/manga-ocr-base-CPT-flex (9cc1574), mokuro 0.4.0"}),
        ({"version": "0.1.0", "ocr_engine": {"id": "bokuno", "generator": "bokuno 0.1.0", "model": "Kellenok/PP-OCRv6_manga", "model_version": "v0.3", "model_revision": "d65838996a00"}},
         {"model": "Fast", "detail": "Kellenok/PP-OCRv6_manga v0.3 (d658389), bokuno 0.1.0"}),
        ({"version": "0.2.2"}, {"model": "mokuro", "detail": "mokuro 0.2.2 with manga-ocr-base"}),
    ]
    for data, expected in stamps:
        (manga / "V.mokuro").write_text(json.dumps({**data, "pages": []}))
        assert library.ocr_made_by(folder) == expected


def test_a_finished_volume_keeps_no_saved_pages(tmp_path, page_store):
    manga = tmp_path / "manga"
    folder = volume_with_output(manga, "S/A")
    volume_with_output(manga, "S/B")
    stored = save_pages(folder, "fast")
    library.drop_pages(folder)
    assert not any((manga / "S" / c / "A").exists() for c in library.CACHE_DIRS) and not stored.exists()
    assert all((manga / "S" / c / "B").exists() for c in library.CACHE_DIRS)  # other volumes untouched
    assert not (tmp_path / "data/pages").exists() or not list((tmp_path / "data/pages").rglob("*"))


def save_pages(volume: Path, engine: str) -> Path:
    from mokuro_backend import pages

    folder = pages.folder(volume, engine)
    folder.mkdir(parents=True)
    (folder / "1.json").write_text("{}")
    return folder


def stored_volumes(tmp_path: Path) -> set[str]:
    """Volumes with saved pages, as <model>/<library path>."""
    root = next((tmp_path / "data/pages").iterdir(), None)
    return {p.parent.relative_to(root).as_posix() for p in root.rglob("1.json")} if root else set()


def test_saved_pages_are_kept_outside_the_library_and_follow_their_volume(tmp_path):
    manga = tmp_path / "manga"
    for rel in ("S/A", "S/B", "Lone"):
        png(manga / rel / "1.png")
    for rel in ("S/A", "S/B", "Lone"):
        save_pages(manga / rel, "legacy")
    save_pages(manga / "S/A", "fast")
    assert [v["hasOcrPages"] for v in library.scan(manga)] == [True, True, True]
    assert stored_volumes(tmp_path) == {"best/S/A", "best/S/B", "best/Lone", "fast/S/A"}
    assert tree(manga) == {"S/A/1.png", "S/B/1.png", "Lone/1.png"}  # the library holds only volumes

    library.move_volume(manga / "S/A", manga, "A2", "T")
    assert stored_volumes(tmp_path) == {"best/T/A2", "best/S/B", "best/Lone", "fast/T/A2"}
    library.move_volume(manga / "Lone", manga, "Lone", "T")
    library.rename_title(manga / "T", manga, "U")
    assert stored_volumes(tmp_path) == {"best/U/A2", "best/U/Lone", "best/S/B", "fast/U/A2"}
    library.remove_ocr(manga / "U/A2", manga)
    library.exclude_volume(manga / "S/B", manga)
    assert stored_volumes(tmp_path) == {"best/U/Lone"}
    assert [(v["name"], v["hasOcrPages"]) for v in library.scan(manga)] == [("A2", False), ("Lone", True)]


def test_pages_older_versions_kept_in_the_library_move_out_or_go(tmp_path):
    from mokuro_backend import pages

    manga = tmp_path / "manga"
    for rel in ("S/Done", "S/Half", "Lone"):
        png(manga / rel / "1.png")
    (manga / "S/Done.mokuro").write_text("{}")
    for cache, rel in (("S/_ocr_cpt", "Done"), ("S/_ocr_cpt", "Half"), ("S/_ocr_bokuno", "Half"),
                       ("S/_ocr_cpt", "Gone"), ("_ocr_bokuno", "Lone"), ("S/_ocr", "Half")):
        (manga / cache / rel).mkdir(parents=True)
        (manga / cache / rel / "1.json").write_text("{}")
    old: list[Path] = []
    library.scan(manga, old)
    assert sorted(p.relative_to(manga).as_posix() for p in old) == ["S/_ocr_bokuno", "S/_ocr_cpt", "_ocr_bokuno"]
    pages.migrate(old)
    assert stored_volumes(tmp_path) == {"best/S/Half", "fast/S/Half", "fast/Lone"}
    # Only mokuro 0.2.2's _ocr (the original app's) stays where it was.
    assert tree(manga) == {"S/Done/1.png", "S/Done.mokuro", "S/Half/1.png", "Lone/1.png", "S/_ocr/Half/1.json"}


@pytest.mark.parametrize("viewer", ["mokuro", "bokuno"])
def test_a_renamed_volume_keeps_a_working_page(tmp_path, viewer):
    import subprocess
    import sys
    from urllib.parse import quote

    manga = tmp_path / "manga"
    folder = manga / "S/Vol 1"
    png(folder / "001.png")
    block = {"box": [1, 2, 30, 40], "vertical": True, "font_size": 12, "lines_coords": [[[1, 2], [3, 2], [3, 9], [1, 9]]], "lines": ["テスト"]}
    page = {"version": "0.4.0", "img_width": 800, "img_height": 1200, "blocks": [block], "img_path": "001.png"}
    data = {"version": "0.4.0", "title": "S", "title_uuid": "t", "volume": "Vol 1", "volume_uuid": "v", "pages": [page]}
    if viewer == "bokuno":
        data["ocr_engine"] = {"id": "bokuno"}
    (manga / "S/Vol 1.mokuro").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    if viewer == "bokuno":
        library.write_bokuno_html(folder)
    else:
        backend = Path(library.__file__).parents[1]
        subprocess.run([sys.executable, "-m", "mokuro_backend.finish", "--html", str(folder)], cwd=backend, check=True)
    before = (manga / "S/Vol 1.html").read_text(encoding="utf-8")
    assert quote("Vol 1") + "/001.png" in before

    library.move_volume(folder, manga, "第2巻 新", "S")

    after = (manga / "S/第2巻 新.html").read_text(encoding="utf-8")
    assert quote("第2巻 新") + "/001.png" in after and quote("Vol 1") + "/" not in after
    assert "<title>第2巻 新" in after and "テスト" in after
    assert not (manga / "S/Vol 1.html").exists()
    assert len(after) - len(before) == (len(quote("第2巻 新")) - len(quote("Vol 1"))) * before.count(quote("Vol 1") + "/") + (len("第2巻 新") - len("Vol 1"))


def test_the_mokuro_header_is_patched_without_touching_the_pages(tmp_path):
    path = tmp_path / "v.mokuro"
    pages = [{"img_path": "1.png", "blocks": [{"lines": ['"title": "fake"']}]}]
    original = {"version": "0.4.0", "title": 'Old "S"', "title_uuid": "t", "volume": "v", "volume_uuid": "u", "pages": pages}
    path.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
    library._patch_mokuro(path, {"title": 'New "シリーズ" \\ 2', "volume": "第1巻", "title_uuid": "t2"})
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data == {**original, "title": 'New "シリーズ" \\ 2', "volume": "第1巻", "title_uuid": "t2"}
    assert path.read_text(encoding="utf-8").endswith(json.dumps({"pages": pages}, ensure_ascii=False)[1:])

    # A field the header doesn't have yet: the whole file is written again, with it added.
    path.write_text(json.dumps({"version": "0.2.2", "title": "S", "volume": "v", "pages": pages}), encoding="utf-8")
    library._patch_mokuro(path, {"title_uuid": "t3"})
    assert json.loads(path.read_text(encoding="utf-8"))["title_uuid"] == "t3"


def test_the_scan_skips_page_caches_but_finds_every_volume(tmp_path):
    manga = tmp_path / "manga"
    png(manga / "S/V/1.png")
    png(manga / "Solo/1.png")
    png(manga / "_ocr_cpt/S/fake.png")  # never a volume
    (manga / "S/_ocr/V").mkdir(parents=True)
    assert sorted(v["path"] for v in library.scan(manga)) == [str(manga / "S/V"), str(manga / "Solo")]


def test_renaming_a_title_moves_all_its_volumes_and_keeps_the_series_id(tmp_path):
    manga = tmp_path / "manga"
    volume_with_output(manga, "Old/巻 1")
    volume_with_output(manga, "Old/巻 2")
    (manga / "Old/巻 2.html").write_text("<head><title>巻 2 – Old</title></head>")  # the viewer's page title

    moved = library.rename_title(manga / "Old", manga, " 新しい名前 ")

    assert moved == [(manga / "Old/巻 1", manga / "新しい名前/巻 1"), (manga / "Old/巻 2", manga / "新しい名前/巻 2")]
    assert not (manga / "Old").exists()
    assert {p.split("/", 1)[0] for p in tree(manga)} == {"新しい名前"}
    for cache in library.CACHE_DIRS:
        assert (manga / "新しい名前" / cache / "巻 1/1.json").exists()
    for vol in ("巻 1", "巻 2"):
        data = mokuro_of(manga / "新しい名前" / vol)
        assert (data["title"], data["title_uuid"], data["volume"]) == ("新しい名前", "t-old", vol)
    assert (manga / "新しい名前/巻 2.html").read_text() == "<head><title>巻 2 – 新しい名前</title></head>"
    assert (manga / "新しい名前/巻 1.html").read_text() == "old page"  # a page in another form is left as it is


def test_renaming_a_title_only_changes_case_too(tmp_path):
    manga = tmp_path / "manga"
    volume_with_output(manga, "series/Vol1")
    library.rename_title(manga / "series", manga, "Series")
    assert [p.name for p in manga.iterdir()] == ["Series"]
    assert mokuro_of(manga / "Series/Vol1")["title"] == "Series"


def test_renaming_a_title_refuses_taken_names_volumes_and_bad_names(tmp_path):
    manga = tmp_path / "manga"
    volume_with_output(manga, "A/Vol1")
    volume_with_output(manga, "B/Vol1")
    png(manga / "Solo/1.png")
    with pytest.raises(ValueError, match="already exists"):
        library.rename_title(manga / "A", manga, "B")
    with pytest.raises(ValueError, match="already exists"):
        library.rename_title(manga / "A", manga, "Solo")
    with pytest.raises(ValueError, match="is a volume"):
        library.rename_title(manga / "Solo", manga, "Other")
    with pytest.raises(ValueError, match="can't be"):
        library.rename_title(manga / "A", manga, "a/b")
    assert library.rename_title(manga / "A", manga, "A") == []
    assert (manga / "A/Vol1").is_dir() and (manga / "B/Vol1").is_dir()


# ---- the scan keeps folder listings while a folder is unchanged

def _age(root: Path) -> None:
    """Folders older than a few seconds, so the scan keeps their listings (it doesn't for fresh ones)."""
    import os
    old = 1_600_000_000
    for folder in [root, *[p for p in root.rglob("*") if p.is_dir()]]:
        os.utime(folder, (old, old))


def _page(folder: Path, name: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (4, 6), "white").save(folder / name)


def _by_path(manga: Path) -> dict:
    return {Path(v["path"]).relative_to(manga).as_posix(): v for v in library.scan(manga)}


def test_the_scan_sees_every_change_to_folders_it_kept(tmp_path):
    manga = tmp_path / "manga"
    _page(manga / "T" / "V1", "002.png")
    _page(manga / "T" / "V1", "010.png")
    _page(manga / "Solo", "1.jpg")
    _age(manga)
    first = _by_path(manga)
    assert set(first) == {"T/V1", "Solo"}
    assert first["T/V1"]["cover"].endswith("002.png") and first["T/V1"]["pages"] == 2
    assert library._listings, "aged folders are kept"
    assert _by_path(manga) == first

    # A finished volume: .mokuro and .html appear beside it.
    (manga / "T" / "V1.mokuro").write_text("{}")
    (manga / "T" / "V1.html").write_text("")
    v1 = _by_path(manga)["T/V1"]
    assert v1["hasMokuro"] and v1["hasHtml"]

    # A page before the old cover, and saved OCR pages.
    _age(manga)
    _page(manga / "T" / "V1", "001.png")
    (manga / "T" / "_ocr_bokuno" / "V1").mkdir(parents=True)
    v1 = _by_path(manga)["T/V1"]
    assert v1["cover"].endswith("001.png") and v1["pages"] == 3 and v1["hasOcrPages"]

    # Renamed, then moved to single volumes.
    _age(manga)
    (manga / "T" / "V1").rename(manga / "T" / "V2")
    assert set(_by_path(manga)) == {"T/V2", "Solo"}
    _age(manga)
    (manga / "T" / "V2").rename(manga / "V2")
    after = _by_path(manga)
    assert set(after) == {"V2", "Solo"} and after["V2"]["title"] is None

    # A volume removed, and the last image of another.
    _age(manga)
    import shutil
    shutil.rmtree(manga / "V2")
    (manga / "Solo" / "1.jpg").unlink()
    assert _by_path(manga) == {}


def test_the_scan_does_not_keep_folders_changed_just_now(tmp_path):
    manga = tmp_path / "manga"
    _page(manga / "V", "1.png")
    library.scan(manga)
    assert str(manga / "V") not in library._listings


def test_swapping_names_keeps_each_volumes_saved_pages(tmp_path):
    from mokuro_backend import pages

    manga = tmp_path / "manga"
    for name in ("Volume 1", "Volume 2"):
        png(manga / "S" / name / "1.png")
        (save_pages(manga / "S" / name, "fast") / "1.json").write_text(name)
    library.rename_many(manga, [(manga / "S/Volume 1", "Volume 2"), (manga / "S/Volume 2", "Volume 1")])
    assert (pages.folder(manga / "S/Volume 2", "fast") / "1.json").read_text() == "Volume 1"
    assert (pages.folder(manga / "S/Volume 1", "fast") / "1.json").read_text() == "Volume 2"
    assert stored_volumes(tmp_path) == {"fast/S/Volume 1", "fast/S/Volume 2"}


def test_a_scan_finds_saved_pages_of_any_model_and_picks_the_natural_first_cover(tmp_path, page_store):
    manga = tmp_path / "manga"
    for name in ("S/A", "S/B", "Single", "Other"):
        for page in ("10.png", "9.png", "cover.JPG"):
            (manga / name).mkdir(parents=True, exist_ok=True)
            (manga / name / page).write_bytes(b"x")
    for volume, engine in (("S/A", "legacy"), ("Single", "fast")):
        folder = page_store.folder(manga / volume, engine)
        folder.mkdir(parents=True)
        (folder / "1.json").write_text("{}")
    page_store.folder(manga / "Other", "fast").mkdir(parents=True)  # a folder without pages doesn't count

    found = {v["path"]: v for v in library.scan(manga)}
    assert {Path(p).relative_to(manga).as_posix() for p, v in found.items() if v["hasOcrPages"]} == {"S/A", "Single"}
    assert all(v == library.describe_volume(Path(p), manga) for p, v in found.items())  # same as one at a time
    assert {Path(v["cover"]).name for v in found.values()} == {"9.png"} and found[str(manga / "Single")]["pages"] == 3
