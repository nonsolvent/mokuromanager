import io
import json
import urllib.error
import urllib.request
import zipfile
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from mokuro_backend.reader import READER, ReaderServer


def make_volume(folder, title):
    (folder / "extra").mkdir(parents=True)
    (folder / "1.png").write_bytes(b"one")
    (folder / "extra/2.JPG").write_bytes(b"two")
    (folder / "notes.txt").write_text("not a page")
    data = {"title": title, "title_uuid": "t", "volume": folder.name, "volume_uuid": "v", "pages": []}
    (folder.parent / f"{folder.name}.mokuro").write_text(json.dumps(data))


def cbz_url(link):
    assert link.startswith(f"{READER}/#/upload?")
    return parse_qs(urlsplit(link).fragment.split("?", 1)[1])["cbz"][0]


def get(url):
    with urllib.request.urlopen(url) as response:
        assert response.headers["Access-Control-Allow-Origin"] == READER
        return response.read()


def test_reader_gets_the_pages_and_the_mokuro(tmp_path):
    manga = tmp_path / "manga"
    folder = manga / "よつばと! #1" / "100% 第1巻?"
    make_volume(folder, "よつばと! #1")

    url = cbz_url(ReaderServer(tmp_path).link(folder, manga))

    assert [unquote(p) for p in urlsplit(url).path.split("/")[2:]] == ["よつばと! #1", "100% 第1巻?.cbz"]
    with zipfile.ZipFile(io.BytesIO(get(url))) as zf:
        assert {name: zf.read(name) for name in zf.namelist()} == {"1.png": b"one", "extra/2.JPG": b"two"}
    sidecar = get(url.removesuffix(".cbz") + ".mokuro")
    assert sidecar == (folder.parent / f"{folder.name}.mokuro").read_bytes()
    assert [p.name for p in tmp_path.iterdir()] == ["manga"]


def test_standalone_volume_is_its_own_series(tmp_path):
    manga = tmp_path / "manga"
    make_volume(manga / "Solo", "manga")
    url = cbz_url(ReaderServer(tmp_path).link(manga / "Solo", manga))

    data = json.loads(get(url.removesuffix(".cbz") + ".mokuro"))

    assert (data["title"], data["volume"], data["volume_uuid"]) == ("Solo", "Solo", "v")
    assert data["title_uuid"] != "t"
    assert json.loads((manga / "Solo.mokuro").read_text())["title"] == "manga"


def test_only_linked_volumes_are_served(tmp_path):
    manga = tmp_path / "manga"
    make_volume(manga / "Solo", "manga")
    url = cbz_url(ReaderServer(tmp_path).link(manga / "Solo", manga))
    token = urlsplit(url).path.split("/")[1]
    for bad in (url.replace(token, "0" * 32), url.removesuffix(".cbz") + ".webp", url.split(token)[0]):
        with pytest.raises(urllib.error.HTTPError, match="404"):
            get(bad)


def test_a_volume_without_ocr_is_refused(tmp_path):
    (tmp_path / "manga/Solo").mkdir(parents=True)
    with pytest.raises(FileNotFoundError, match="does not exist yet"):
        ReaderServer(tmp_path).link(tmp_path / "manga/Solo", tmp_path / "manga")


@pytest.mark.parametrize("default,works", [("com.google.chrome", True), ("org.mozilla.firefox", True), ("com.apple.safari", False), (None, False)])
def test_safari_users_are_told_and_no_other_browser_is_opened(tmp_path, monkeypatch, default, works):
    import plistlib

    from mokuro_backend import reader

    opened = []
    monkeypatch.setattr(reader, "MACOS", True)
    monkeypatch.delenv("BROWSER", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(reader.webbrowser, "open", opened.append)
    if default:
        settings = tmp_path / "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist"
        settings.parent.mkdir(parents=True)
        settings.write_bytes(plistlib.dumps({"LSHandlers": [{"LSHandlerURLScheme": "https", "LSHandlerRoleAll": default}]}))
    if works:
        reader.open_link("https://x")
    else:
        with pytest.raises(RuntimeError, match="Safari doesn't allow"):
            reader.open_link("https://x")
    assert opened == (["https://x"] if works else [])
