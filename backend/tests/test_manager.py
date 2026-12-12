"""Runs the real manager process over its stdio protocol."""
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from PIL import Image

BACKEND = Path(__file__).resolve().parents[1]


class Client:
    def __init__(self, root: Path, *args: str):
        browser = root / "browser.sh"
        browser.write_text(f'#!/bin/sh\necho "$1" >> "{root}/opened"\n')
        browser.chmod(0o755)
        self.process = subprocess.Popen(
            [sys.executable, "-m", "mokuro_backend.manager", *(args or ("--root", str(root)))],
            cwd=BACKEND,
            env={**os.environ, "BROWSER": f"{browser} %s"},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        self.next_id = 0
        self.events = []

    def send(self, method, **params):
        self.next_id += 1
        self.process.stdin.write(json.dumps({"id": self.next_id, "method": method, "params": params}) + "\n")
        self.process.stdin.flush()
        return self.next_id

    def call(self, method, **params):
        request_id = self.send(method, **params)
        while True:
            message = json.loads(self.process.stdout.readline())
            if "event" in message:
                self.events.append(message)
            elif message["id"] == request_id:
                return message


@pytest.fixture
def client(tmp_path):
    c = Client(tmp_path)
    yield c
    c.process.stdin.close()
    c.process.wait(timeout=10)


def test_manager_stays_free_of_torch():
    code = "import sys, mokuro_backend.manager; sys.exit('torch' in sys.modules or 'transformers' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], cwd=BACKEND).returncode == 0


def test_import_flow_with_overwrite_conflict(client, tmp_path):
    volume = tmp_path / "in/Vol"
    volume.mkdir(parents=True)
    (volume / "1.png").write_bytes(b"x")

    first = client.call("import.prepare", paths=[str(volume)])["result"]
    assert first["conflicts"] == []
    client.call("import.apply", importId=first["importId"])
    assert (tmp_path / "manga/Vol/1.png").exists()

    second = client.call("import.prepare", paths=[str(volume)])["result"]
    assert second["conflicts"][0]["name"] == "Vol"
    client.call("import.discard", importId=second["importId"])
    assert not list((tmp_path / "temp/imports").iterdir())


def test_an_import_problem_is_reported_once(client, tmp_path):
    (tmp_path / "bad.zip").write_bytes(b"x")
    prepared = client.call("import.prepare", paths=[str(tmp_path / "bad.zip")])["result"]
    applied = client.call("import.apply", importId=prepared["importId"])["result"]
    assert len(prepared["errors"]) == 1 and applied["errors"] == []


def test_errors_come_back_as_responses(client, tmp_path):
    assert "Not a library volume" in client.call("volume.read", path=str(tmp_path))["error"]
    assert "error" in client.call("no.such.method")


def test_generate_is_refused_when_mokuro_exists(client, tmp_path):
    volume = tmp_path / "manga/Vol"
    volume.mkdir(parents=True)
    (tmp_path / "manga/Vol.mokuro").write_text("{}")
    assert "already has" in client.call("ocr.enqueue", path=str(volume))["error"]


def test_export_needs_a_mokuro_file(client, tmp_path):
    volume = tmp_path / "manga/Vol"
    volume.mkdir(parents=True)
    response = client.call("volume.export", path=str(volume), savePath=str(tmp_path / "x.zip"))
    assert "does not exist yet" in response["error"]


def test_library_stdout_noise_does_not_break_the_protocol(tmp_path):
    code = (
        "import os, sys\n"
        "from mokuro_backend.protocol import Channel\n"
        "c = Channel()\n"
        "print('noise from a library')\n"
        "sys.stdout.flush()\n"
        "os.system('echo noise from a child')\n"
        "c.event('ok')\n"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True)
    assert result.stdout.strip() == '{"event": "ok", "data": {}}'


def test_event_data_may_use_any_field_name():
    code = "from mokuro_backend.protocol import Channel; Channel().event('job.updated', name='Vol', event_name='x')"
    result = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True)
    assert json.loads(result.stdout)["data"] == {"name": "Vol", "event_name": "x"}


def test_exclude_removes_a_volume_and_rejects_outside_paths(client, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    assert "Not a library volume" in client.call("volume.exclude", path=str(outside))["error"]
    assert outside.is_dir()
    assert "Not a library volume" in client.call("volume.exclude", path=str(tmp_path / "manga"))["error"]

    volume = tmp_path / "manga/Vol"
    volume.mkdir(parents=True)
    (volume / "1.png").write_bytes(b"x")
    assert "error" not in client.call("volume.exclude", path=str(volume))
    assert not volume.exists()


def test_read_creates_the_html_from_an_imported_mokuro(client, tmp_path):
    volume = tmp_path / "manga/S/巻 1"
    (volume / "sub").mkdir(parents=True)
    pages = []
    for name in ("1.png", "sub/2.png"):
        Image.new("RGB", (60, 80)).save(volume / name)
        block = {"box": [1, 2, 30, 40], "vertical": True, "font_size": 12, "lines_coords": [[[1, 2], [3, 2], [3, 9], [1, 9]]], "lines": [f"漫画{name}"]}
        pages.append({"version": "0.2.2", "img_width": 60, "img_height": 80, "blocks": [block], "img_path": name})
    mokuro = volume.parent / "巻 1.mokuro"
    mokuro.write_text(json.dumps({"version": "0.2.2", "title": "S", "title_uuid": "t", "volume": "巻 1", "volume_uuid": "v", "pages": pages}))
    before = mokuro.read_bytes()

    assert "error" not in client.call("volume.read", path=str(volume))

    html = (volume.parent / "巻 1.html").read_text(encoding="utf-8")
    assert "漫画1.png" in html and "漫画sub/2.png" in html
    assert mokuro.read_bytes() == before
    assert {p.name for p in volume.parent.iterdir()} == {"巻 1", "巻 1.mokuro", "巻 1.html"}

    # An image the .mokuro doesn't know is reported, not guessed.
    (volume.parent / "巻 1.html").unlink()
    Image.new("RGB", (60, 80)).save(volume / "3.png")
    assert "no text for 3.png" in client.call("volume.read", path=str(volume))["error"]


def test_finished_zip_works_fully_without_any_ocr_setup(tmp_path):
    page = {"version": "0.2.2", "img_width": 60, "img_height": 80, "blocks": [], "img_path": "1.png"}
    data = {"version": "0.2.2", "title": "S", "title_uuid": "t", "volume": "巻1", "volume_uuid": "v", "pages": [page]}
    Image.new("RGB", (60, 80)).save(tmp_path / "1.png")
    for name, html in (("with-html", True), ("without-html", False)):
        with zipfile.ZipFile(tmp_path / f"{name}.zip", "w") as zf:
            zf.write(tmp_path / "1.png", f"{name}/巻1/1.png")
            zf.writestr(f"{name}/巻1.mokuro", json.dumps(data))
            if html:
                zf.writestr(f"{name}/巻1.html", "original")
    library = tmp_path / "lib"
    client = Client(
        tmp_path, "--data", str(tmp_path / "data"), "--config", str(tmp_path / "config.json"),
        "--default-library", str(library), "--uv", str(tmp_path / "no-uv"),
    )
    try:
        assert not client.call("setup.status")["result"]["parts"]["local"]["installed"]
        zips = [str(tmp_path / "with-html.zip"), str(tmp_path / "without-html.zip")]
        prepared = client.call("import.prepare", paths=zips)["result"]
        assert client.call("import.apply", importId=prepared["importId"])["result"]["errors"] == []
        volumes = client.call("library.list")["result"]
        assert len(volumes) == 2 and all(v["hasMokuro"] for v in volumes)
        for number, volume in enumerate(volumes):
            for method, extra in (("read", {}), ("openInReader", {}), ("export", {"savePath": str(tmp_path / f"out{number}.zip")})):
                assert "error" not in client.call(f"volume.{method}", path=volume["path"], **extra)
            assert zipfile.ZipFile(tmp_path / f"out{number}.zip").namelist()
        assert (library / "with-html/巻1.html").read_text() == "original"
        assert (library / "without-html/巻1.html").is_file()
    finally:
        client.process.stdin.close()
        client.process.wait(timeout=10)


def test_windows_opens_pages_by_path(monkeypatch, tmp_path):
    from mokuro_backend import manager

    opened = []
    monkeypatch.setattr(manager, "WINDOWS", True)
    monkeypatch.setattr(manager.os, "startfile", opened.append, raising=False)
    manager.open_page(tmp_path / "テスト 第1巻.html")
    assert opened == [tmp_path / "テスト 第1巻.html"]
