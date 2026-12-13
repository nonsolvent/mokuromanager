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
