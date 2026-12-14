"""Runs the real manager process over its stdio protocol."""
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from mokuro_backend import models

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


def test_import_reports_the_volumes_it_brought(client, tmp_path):
    for name in ("A", "B"):
        (tmp_path / "in" / name).mkdir(parents=True)
        (tmp_path / "in" / name / "1.png").write_bytes(b"x")
    loose = tmp_path / "loose.png"
    loose.write_bytes(b"x")

    first = client.call("import.prepare", paths=[str(tmp_path / "in/A"), str(loose)])["result"]
    names = {Path(p).name for p in client.call("import.apply", importId=first["importId"])["result"]["volumes"]}
    assert names == {"A"} | {n for n in names if n.startswith("unnamed_volume_")} and len(names) == 2

    # Replacing A reports it again; volumes already there and untouched (the loose one) are not reported.
    second = client.call("import.prepare", paths=[str(tmp_path / "in/A"), str(tmp_path / "in/B")])["result"]
    assert [c["name"] for c in second["conflicts"]] == ["A"]
    result = client.call("import.apply", importId=second["importId"])["result"]
    assert sorted(Path(p).name for p in result["volumes"]) == ["A", "B"]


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


def test_a_development_manager_logs_what_started_each_job_and_with_which_model(client, tmp_path):
    volume = tmp_path / "manga/Vol"
    volume.mkdir(parents=True)
    (tmp_path / "manga/Vol.mokuro").write_text("{}")  # refused, and still logged
    client.call("ocr.enqueue", path=str(volume), target="colab", engine="legacy", source="Retry on Colab", selected="fast", stored="fast")
    client.call("ocr.enqueue", path=str(volume), engine="fast", source="Generate", selected="fast")
    first, second = (tmp_path / ".mokuromanager/jobs.log").read_text(encoding="utf-8").splitlines()
    assert "Retry on Colab: engine=legacy (Setup: fast, DIFFERENT; saved: fast) target=colab" in first
    assert "Generate: engine=fast (Setup: fast; saved: nothing) target=local" in second and str(volume) in second


def test_an_installed_manager_keeps_no_job_log(tmp_path):
    library = tmp_path / "lib"
    (library / "Vol").mkdir(parents=True)
    (library / "Vol.mokuro").write_text("{}")
    client = Client(
        tmp_path, "--data", str(tmp_path / "data"), "--config", str(tmp_path / "config.json"),
        "--default-library", str(library), "--uv", str(tmp_path / "no-uv"),
    )
    try:
        client.call("ocr.enqueue", path=str(library / "Vol"), engine="fast", source="Generate", selected="legacy")
    finally:
        client.process.stdin.close()
        client.process.wait(timeout=10)
    assert not list(tmp_path.rglob("jobs.log"))


def test_export_needs_a_mokuro_file(client, tmp_path):
    volume = tmp_path / "manga/Vol"
    volume.mkdir(parents=True)
    response = client.call("volume.export", path=str(volume), savePath=str(tmp_path / "x.zip"))
    assert "does not exist yet" in response["error"]


def test_exporting_several_volumes_and_importing_them_elsewhere(client, tmp_path):
    from mokuro_backend import file_import

    for rel in ("manga/T/V1", "manga/Solo"):
        (tmp_path / rel).mkdir(parents=True)
        (tmp_path / rel / "1.png").write_bytes(b"png")
    (tmp_path / "manga/T/V1.mokuro").write_text("{}")
    bundle = tmp_path / "out" / "two.zip"
    bundle.parent.mkdir()
    paths = [str(tmp_path / "manga/T/V1"), str(tmp_path / "manga/Solo")]
    response = client.call("library.exportMany", paths=paths, savePath=str(bundle), exportId="e1")
    assert response["result"] == {"cancelled": False}
    progress = [e["data"] for e in client.events if e["event"] == "export.progress"]
    assert progress and progress[-1]["id"] == "e1" and progress[-1]["done"] == progress[-1]["total"] > 0
    assert "error" in client.call("library.exportMany", paths=[str(tmp_path / "out")], savePath=str(bundle))

    other = tmp_path / "other"
    other.mkdir()
    file_import.prepare_import([bundle], other).apply()
    assert {p.relative_to(other / "manga").as_posix() for p in (other / "manga").rglob("*") if p.is_file()} == {
        "T/V1/1.png", "T/V1.mokuro", "Solo/1.png"}


def test_listing_the_library_moves_out_the_pages_older_versions_kept_in_it(client, tmp_path):
    for rel in ("manga/T/Done", "manga/T/Half"):
        (tmp_path / rel).mkdir(parents=True)
        (tmp_path / rel / "1.png").write_bytes(b"png")
    (tmp_path / "manga/T/Done.mokuro").write_text("{}")
    for rel in ("Done", "Half"):
        (tmp_path / "manga/T/_ocr_cpt" / rel).mkdir(parents=True)
        (tmp_path / "manga/T/_ocr_cpt" / rel / "1.json").write_text("{}")
    volumes = client.call("library.list")["result"]
    assert [(v["name"], v["hasOcrPages"]) for v in volumes] == [("Done", False), ("Half", True)]
    assert not (tmp_path / "manga/T/_ocr_cpt").exists()
    assert [p.relative_to(tmp_path / ".mokuromanager/pages").parts[1:] for p in (tmp_path / ".mokuromanager/pages").rglob("1.json")] == [
        ("best", "T", "Half", "1.json")]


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


def test_read_uses_bokunos_viewer_for_fast_model_volumes(client, tmp_path):
    volume = tmp_path / "manga/S/巻 1"
    volume.mkdir(parents=True)
    Image.new("RGB", (60, 80)).save(volume / "1.png")
    block = {"box": [1, 2, 30, 40], "vertical": True, "font_size": 12, "lines_coords": [], "lines": ["速い漫画"]}
    page = {"version": "0.1.0", "img_width": 60, "img_height": 80, "blocks": [block], "img_path": "1.png"}
    data = {"version": "0.1.0", "title": "S", "volume": "巻 1", "volume_uuid": "v", "ocr_engine": {"id": "bokuno"}, "pages": [page]}
    (volume.parent / "巻 1.mokuro").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    assert "error" not in client.call("volume.read", path=str(volume))

    html = (volume.parent / "巻 1.html").read_text(encoding="utf-8")
    assert "速い漫画" in html and '"bokuno:" + data.id' in html
    assert "mokuro" not in html.lower()  # no About text, no mokuro code


def test_fast_jobs_need_the_fast_env_in_a_project_folder(client, tmp_path):
    volume = tmp_path / "manga/S/V"
    volume.mkdir(parents=True)
    Image.new("RGB", (60, 80)).save(volume / "1.png")
    reply = client.call("ocr.enqueue", path=str(volume), target="local", engine="fast")
    assert "Fast model isn't set up" in reply["error"]


def test_the_apps_fast_model_pins_match_bokuno():
    import bokuno.models

    from mokuro_backend import models

    assert (models.FAST_REPO, models.FAST_REVISION) == (bokuno.models.REPO_ID, bokuno.models.REVISION)
    assert models.FAST_FILES == bokuno.models.FILES


def test_every_list_pins_the_same_bokuno_commit():
    from importlib.metadata import distribution

    from mokuro_backend.layout import REQUIREMENTS

    lines = {
        line for name in ("base", "fast", "fast-cuda")
        for line in (REQUIREMENTS / f"{name}.txt").read_text().splitlines() if line.startswith("bokuno")
    }
    assert len(lines) == 1
    url = lines.pop().split(" @ ")[1]
    assert "github.com/nonsolvent/bokuno/archive/" in url and len(url.rsplit("/", 1)[1]) == len("0" * 40 + ".tar.gz")
    # The development environment runs the same bokuno.
    assert json.loads(distribution("bokuno").read_text("direct_url.json"))["url"] == url


FAST_VENV = BACKEND.parent / ".mokuromanager/fast-venv"


@pytest.mark.skipif(not FAST_VENV.is_dir(), reason="no Fast environment in this project folder")
@pytest.mark.parametrize("workers", [1, 2])
def test_a_fast_model_job_writes_mokuro_and_html_without_touching_mokuros_cache(tmp_path, workers):
    import shutil
    import time

    (tmp_path / ".mokuromanager").mkdir()
    (tmp_path / ".mokuromanager/fast-venv").symlink_to(FAST_VENV)
    volume = tmp_path / "manga/Sample/巻 1"
    shutil.copytree(BACKEND / "tests/ocr_sample/pages", volume)
    client = Client(tmp_path)
    try:
        assert "error" not in client.call("ocr.enqueue", path=str(volume), target="local", engine="fast", workers=workers)
        deadline = time.monotonic() + 120
        job = None
        while time.monotonic() < deadline:
            job = next(j for j in client.call("ocr.jobs")["result"] if j["path"] == str(volume))
            if job["state"] in ("done", "failed"):
                break
            time.sleep(0.5)
        assert job["state"] == "done", job
        assert job["engine"] == "fast" and job["workers"] == workers
        data = json.loads((volume.parent / "巻 1.mokuro").read_text(encoding="utf-8"))
        assert data["ocr_engine"]["id"] == "bokuno" and len(data["pages"]) == 2
        texts = {line for page in data["pages"] for block in page["blocks"] for line in block["lines"]}
        assert "今日はとても" in texts
        # Big text capped, small text kept; every line an upright rectangle, so readers of the
        # .mokuro draw no diagonal text (backend/tests/reader_parity checks the real reader).
        blocks = [block for page in data["pages"] for block in page["blocks"]]
        assert blocks and all(block["font_size"] == min(block["font_size_raw"], 40) for block in blocks)
        for quad in (quad for block in blocks for quad in block["lines_coords"]):
            assert len({x for x, _ in quad}) == 2 and len({y for _, y in quad}) == 2
            assert min(quad[2][0] - quad[0][0], quad[2][1] - quad[0][1]) <= 40
        assert (volume.parent / "巻 1.html").is_file()
        # Pages are kept outside the library while the job runs, and deleted once the volume is done.
        assert sorted(p.name for p in volume.parent.iterdir()) == ["巻 1", "巻 1.html", "巻 1.mokuro"]
        assert not list((tmp_path / ".mokuromanager/pages").rglob("*.json"))
        assert any(e["event"] == "system.device" and e["data"]["device"] == "cpu" for e in client.events)
    finally:
        client.process.stdin.close()
        client.process.wait(timeout=10)
    # Closing the app leaves no worker behind, nor any of the page workers.
    assert wait_until(lambda: not processes_using(tmp_path)), processes_using(tmp_path)


def processes_using(folder: Path, but_not: str = "mokuro_backend.manager") -> list[str]:
    """Command lines of running processes that mention the folder (Linux), apart from the manager."""
    found = []
    for cmdline in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            text = cmdline.read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if str(folder) in text and but_not not in text:
            found.append(text)
    return found


def wait_until(condition, seconds=10.0) -> bool:
    import time

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.2)
    return condition()


@pytest.mark.skipif(not FAST_VENV.is_dir() or not Path("/proc").is_dir(), reason="needs the Fast environment and /proc")
def test_cancelling_a_fast_job_with_pages_at_once_stops_every_page_worker(tmp_path):
    import shutil

    (tmp_path / ".mokuromanager").mkdir()
    (tmp_path / ".mokuromanager/fast-venv").symlink_to(FAST_VENV)
    volume = tmp_path / "manga/S/V"
    volume.mkdir(parents=True)
    for i in range(60):
        shutil.copy(BACKEND / "tests/ocr_sample/pages/001.png", volume / f"{i:03d}.png")
    client = Client(tmp_path)
    try:
        assert "error" not in client.call("ocr.enqueue", path=str(volume), target="local", engine="fast", workers=3)
        saved = lambda: list((tmp_path / ".mokuromanager/pages").glob("*/fast/S/V/*.json"))  # noqa: E731
        assert wait_until(lambda: len(saved()) >= 3, 60)
        # Pages are saved as they finish, not all at the end (a bug once), so this is mid-volume.
        job = next(j for j in client.call("ocr.jobs")["result"] if j["path"] == str(volume))
        assert job["state"] == "running" and job["done"] < job["total"] == 60, job
        assert len(processes_using(tmp_path)) >= 4  # the worker and its 3 page workers (and a tracker)
        client.call("ocr.cancel", path=str(volume))
        assert wait_until(lambda: not processes_using(tmp_path)), processes_using(tmp_path)
        # The job is marked a moment after its processes are gone, when the app sees the worker's output close.
        state = lambda: next(j for j in client.call("ocr.jobs")["result"] if j["path"] == str(volume))["state"]
        assert wait_until(lambda: state() == "cancelled", 5), state()
    finally:
        client.process.stdin.close()
        client.process.wait(timeout=10)


@pytest.mark.skipif(not models.models_ready(), reason="the Legacy model isn't downloaded on this computer")
def test_a_legacy_job_reads_with_the_fork_and_redoes_pages_of_other_models(tmp_path):
    import shutil
    import time

    volume = tmp_path / "manga/Sample/巻 1"
    shutil.copytree(BACKEND / "tests/ocr_sample/pages", volume)
    # A page from mokuro 0.2.2 (_ocr) and one from another CPT-flex revision: neither may be reused.
    old = volume.parent / "_ocr/巻 1/001.json"
    old.parent.mkdir(parents=True)
    old.write_text('{"blocks": []}')
    from mokuro_backend import pages

    pages.configure(tmp_path / ".mokuromanager", tmp_path / "manga")  # as the manager will
    stale = pages.folder(volume, "legacy") / "002.json"
    stale.parent.mkdir(parents=True)
    stale.write_text(json.dumps({"blocks": [], "ocr_engine": {"id": "mokuro-cpt", "model_revision": "old"}}))
    client = Client(tmp_path)
    try:
        assert "error" not in client.call("ocr.enqueue", path=str(volume), target="local", engine="legacy")
        deadline = time.monotonic() + 300
        job = None
        while time.monotonic() < deadline:
            job = next(j for j in client.call("ocr.jobs")["result"] if j["path"] == str(volume))
            if job["state"] in ("done", "failed"):
                break
            time.sleep(0.5)
        assert job["state"] == "done", job
        data = json.loads((volume.parent / "巻 1.mokuro").read_text(encoding="utf-8"))
        assert data["ocr_engine"]["id"] == models.LEGACY_ENGINE_ID
        assert data["ocr_engine"]["model_revision"] == models.LEGACY_REVISION
        expected = json.loads((BACKEND / "tests/ocr_sample/expected.json").read_text(encoding="utf-8"))
        assert [[b["lines"] for b in p["blocks"]] for p in data["pages"]] == [
            [b["lines"] for b in p["blocks"]] for p in expected
        ]
        assert (volume.parent / "巻 1.html").is_file()
        assert not old.parent.exists()  # mokuro 0.2.2's leftover pages go once the volume is finished
        assert not stale.parent.exists()  # and its own, kept outside the library while it ran
    finally:
        client.process.stdin.close()
        client.process.wait(timeout=10)
    # Closing the app leaves no worker behind, nor any of the fork's helper processes.
    assert wait_until(lambda: not processes_using(tmp_path)), processes_using(tmp_path)


@pytest.mark.parametrize("engine", [None, "bokuno"])
def test_a_moved_volume_gets_its_page_written_again_by_read(client, tmp_path, engine):
    volume = tmp_path / "manga/S/Vol"
    volume.mkdir(parents=True)
    Image.new("RGB", (60, 80)).save(volume / "1.png")
    block = {"box": [1, 2, 30, 40], "vertical": True, "font_size": 12, "lines_coords": [[[1, 2], [3, 2], [3, 9], [1, 9]]], "lines": ["移動"]}
    page = {"version": "0.4.0", "img_width": 60, "img_height": 80, "blocks": [block], "img_path": "1.png"}
    data = {"version": "0.4.0", "title": "S", "title_uuid": "t", "volume": "Vol", "volume_uuid": "v", "pages": [page]}
    if engine:
        data["ocr_engine"] = {"id": engine}
    (volume.parent / "Vol.mokuro").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    (volume.parent / "Vol.html").write_text("old page")

    result = client.call("library.move", path=str(volume), name="Moved", title="Other")["result"]

    moved = tmp_path / "manga/Other/Moved"
    assert result == {"path": str(moved)} and not (tmp_path / "manga/S").exists()
    # The old page linked the old folder; Read writes the new one when the volume is opened.
    assert not (tmp_path / "manga/Other/Moved.html").exists()
    assert "error" not in client.call("volume.read", path=str(moved))
    html = (tmp_path / "manga/Other/Moved.html").read_text(encoding="utf-8")
    assert "移動" in html and "Moved/1.png" in html and "Vol/1.png" not in html
    assert json.loads((tmp_path / "manga/Other/Moved.mokuro").read_text(encoding="utf-8"))["volume_uuid"] == "v"


def test_remove_ocr_through_the_manager(client, tmp_path):
    volume = tmp_path / "manga/Vol"
    volume.mkdir(parents=True)
    Image.new("RGB", (60, 80)).save(volume / "1.png")
    (tmp_path / "manga/Vol.mokuro").write_text("{}")
    (tmp_path / "manga/_ocr_cpt/Vol").mkdir(parents=True)
    assert "error" not in client.call("volume.removeOcr", path=str(volume))
    assert sorted(p.name for p in (tmp_path / "manga").iterdir()) == ["Vol"] and (volume / "1.png").exists()
    assert "Not a library volume" in client.call("volume.removeOcr", path=str(tmp_path))["error"]


def test_numbering_through_the_manager(client, tmp_path):
    paths = []
    for name in ("b", "a"):
        volume = tmp_path / "manga/S" / name
        volume.mkdir(parents=True)
        Image.new("RGB", (60, 80)).save(volume / "1.png")
        paths.append(str(volume))
    result = client.call("library.renameMany", renames=[{"path": paths[0], "name": "S - Volume 1"}, {"path": paths[1], "name": "S - Volume 2"}])
    assert [Path(p).name for p in result["result"]] == ["S - Volume 1", "S - Volume 2"]
    assert sorted(p.name for p in (tmp_path / "manga/S").iterdir()) == ["S - Volume 1", "S - Volume 2"]


def test_renaming_a_title_through_the_manager(client, tmp_path):
    for name in ("a", "b"):
        volume = tmp_path / "manga/S" / name
        volume.mkdir(parents=True)
        Image.new("RGB", (60, 80)).save(volume / "1.png")
    result = client.call("library.renameTitle", title="S", name="New S")["result"]
    assert [(Path(r["from"]).name, str(Path(r["to"]).relative_to(tmp_path / "manga"))) for r in result] == [("a", "New S/a"), ("b", "New S/b")]
    assert [p.name for p in (tmp_path / "manga").iterdir()] == ["New S"]
    assert "not a title folder" in client.call("library.renameTitle", title="../x", name="y")["error"]


def test_moving_several_volumes_is_one_request(client, tmp_path):
    paths = []
    for name in ("A", "B", "C"):
        volume = tmp_path / "manga/Old" / name
        volume.mkdir(parents=True)
        Image.new("RGB", (60, 80)).save(volume / "1.png")
        paths.append(str(volume))
    (tmp_path / "manga/New/C").mkdir(parents=True)
    Image.new("RGB", (60, 80)).save(tmp_path / "manga/New/C/1.png")
    result = client.call("library.moveMany", moves=[{"path": p, "name": Path(p).name, "title": "New"} for p in paths])["result"]
    assert [list(r) for r in result] == [["path"], ["path"], ["conflict"]]
    assert sorted(p.name for p in (tmp_path / "manga/New").iterdir()) == ["A", "B", "C"]
