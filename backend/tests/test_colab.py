"""Colab support against a fake `colab` program. Nothing here uses the network."""
import json
import sys
import time
from pathlib import Path

import pytest

from mokuro_backend import colab as colab_module
from mokuro_backend.colab import Cancelled, Colab, ColabError, PageError
from mokuro_backend.ocr_service import OcrService

# Behaves like the CLI: uploads land in a folder, exec reads code from stdin.
FAKE_CLI = '''#!{python}
import json, os, re, sys, time, zipfile
from pathlib import Path
root = Path({root!r})
mode = (root / "mode").read_text() if (root / "mode").exists() else ""
args = sys.argv[1:]
with (root / "calls").open("a") as f:
    f.write(" ".join(args) + "\\n")
command = args[0]
if command == "new":
    if mode == "no-gpu":
        print("[colab] Allocation refused (precondition failed).", file=sys.stderr)
        sys.exit(1)
    if mode == "terms":
        sys.exit("[colab] Backend returned HTTP 503. Accept the Colab Terms of Service.")
    if mode == "slow-new":
        time.sleep(1)
elif command == "status":
    if mode == "gone":
        sys.exit("[colab] Session not found.")
elif command == "upload":
    (root / "remote" / Path(args[4]).name).write_bytes(Path(args[3]).read_bytes())
elif command == "whoami":
    if mode == "signed-in":
        print("Email:         me@example.com")
    else:
        print("To authorize colab-cli, visit this URL in any browser:", file=sys.stderr)
        print("  https://accounts.google.com/o/oauth2/auth?x=1", file=sys.stderr, flush=True)
        if input("Enter the authorization code: ") != "good":
            sys.exit(1)
        print("Email:         me@example.com")
elif command == "exec":
    code = sys.stdin.read()
    compile(code, "remote", "exec")
    if "parts" in code:
        print("[colab] some banner")
        emit = lambda event, **data: print(json.dumps(dict(event=event, data=data)), flush=True)
        emit("alive")
        emit("log", text="Downloading model")
        emit("ready")
        count = 0
        for part in eval(re.search(r"parts = .*?, (\\[.*\\])", code).group(1)):
            for name in sorted(zipfile.ZipFile(root / "remote" / part).namelist()):
                if mode == "hang":
                    time.sleep(60)
                if mode == "invalid":
                    emit("invalid", page=Path(name).stem, error="Corrupted file")
                    sys.exit(0)
                if mode == "drop" and count == 1:
                    sys.exit("Connection was lost.")
                emit("page", page=Path(name).stem, text=json.dumps(dict(blocks=[], name=name)))
                count += 1
        emit("done")
    if mode == "slow-exit":
        sys.stdout.flush()
        os.close(1)
        time.sleep(0.3)
        os._exit(0)
'''


@pytest.fixture
def fake(tmp_path):
    root = tmp_path / "fake"
    (root / "remote").mkdir(parents=True)
    cli = root / "colab"
    cli.write_text(FAKE_CLI.format(python=sys.executable, root=str(root)))
    cli.chmod(0o755)
    state = tmp_path / "state"
    state.mkdir()
    colab = Colab(state, cli)
    colab.fake = root
    colab.calls = lambda: [line.split()[0] for line in (root / "calls").read_text().splitlines()]
    return colab


@pytest.fixture
def volume(tmp_path):
    folder = tmp_path / "manga/S/巻 1"
    (folder / "extra").mkdir(parents=True)
    for name in ("1.png", "2.JPG", "10.webp", "extra/1.png", "cover.gif"):
        (folder / name).write_bytes(b"x" * 100)
    return folder


def process(colab, folder):
    states, pages = [], []
    colab.begin()
    colab.process_volume(folder, states.append, lambda *a: None, lambda *a: pages.append(a))
    return states, pages


def test_page_selection_matches_mokuro(volume):
    code = (
        "import sys; from pathlib import Path; from mokuro.volume import Volume;"
        "print('\\n'.join(map(str, Volume(Path(sys.argv[1])).get_img_paths().values())))"
    )
    import subprocess

    (volume / "1.jpg").write_bytes(b"x")  # same stem as 1.png: mokuro keeps one
    expected = subprocess.run([sys.executable, "-c", code, str(volume)], capture_output=True, text=True).stdout.split("\n")
    assert [str(p) for p in colab_module.page_paths(volume)] == expected[:-1]


def test_pages_land_in_mokuros_cache_and_finished_ones_are_not_uploaded(fake, volume, monkeypatch):
    monkeypatch.setattr(colab_module, "PART_BYTES", 150)
    cache = volume.parent / "_ocr" / volume.name
    cache.mkdir(parents=True)
    (cache / "1.json").write_text('{"blocks": ["kept"]}')
    (cache / "2.json").write_text('{"blo')  # half-written

    states, pages = process(fake, volume)

    assert states == ["starting", "installing", "uploading", "loading", "running"]
    assert pages == [(1, 4), (2, 4), (3, 4), (4, 4)]
    assert json.loads((cache / "1.json").read_text()) == {"blocks": ["kept"]}
    assert sorted(p.relative_to(cache).as_posix() for p in cache.rglob("*") if p.is_file()) == [
        "1.json", "10.json", "2.json", "extra/1.json",
    ]
    assert len(list((fake.fake / "remote").glob("mm_*_*.zip"))) == 3
    assert not list(fake.state_dir.glob("upload-*"))


def test_machine_is_reused_then_stopped(fake, volume, tmp_path):
    process(fake, volume)
    other = tmp_path / "manga/Other"
    other.mkdir()
    (other / "1.png").write_bytes(b"x")
    assert fake.release(keep=True) is None
    process(fake, other)
    assert fake.release(keep=False) is None
    assert fake.calls().count("new") == 1
    assert fake.calls()[-1] == "stop"
    assert fake.session is None


def test_a_command_that_exits_after_its_output_ends_is_not_a_failure(fake, volume):
    (fake.fake / "mode").write_text("slow-exit")
    assert process(fake, volume)[1][-1] == (4, 4)


def test_machine_removed_by_google_is_replaced(fake, volume, tmp_path):
    process(fake, volume)
    other = tmp_path / "manga/Other"
    other.mkdir()
    (other / "1.png").write_bytes(b"x")
    (fake.fake / "mode").write_text("gone")
    process(fake, other)
    assert fake.calls().count("new") == 2


def test_machine_is_stopped_when_the_app_is_killed(fake, volume):
    import subprocess

    code = (
        "import os, signal, sys; from pathlib import Path; from mokuro_backend.colab import Colab;"
        "c = Colab(Path(sys.argv[1]), Path(sys.argv[2])); c.process_volume(Path(sys.argv[3]), *[lambda *a: None] * 3);"
        "os.kill(os.getpid(), signal.SIGKILL)"
    )
    backend = Path(colab_module.__file__).parents[1]
    result = subprocess.run([sys.executable, "-c", code, str(fake.state_dir), str(fake.cli), str(volume)], cwd=backend)
    assert result.returncode == -9
    wait_for(lambda: fake.calls()[-1] == "stop")


def test_lost_connection_keeps_finished_pages(fake, volume):
    (fake.fake / "mode").write_text("drop")
    with pytest.raises(ColabError, match="Connection was lost"):
        process(fake, volume)
    assert len(list((volume.parent / "_ocr").rglob("*.json"))) == 1
    fake.release(keep=True)  # a broken machine is never kept
    assert fake.calls()[-1] == "stop"


def test_clear_messages(fake, volume):
    (fake.fake / "mode").write_text("no-gpu")
    with pytest.raises(ColabError, match="no free GPU"):
        process(fake, volume)
    (fake.fake / "mode").write_text("invalid")
    fake.release(keep=False)
    with pytest.raises(PageError, match="1.png: Corrupted file"):
        process(fake, volume)


def test_log_shows_each_step(fake, volume):
    events = []
    fake.emit = lambda event, /, **data: events.append(event)
    process(fake, volume)
    log = "\n".join(fake.logs())
    for text in ("free T4 machine", "Uploading part 1 of 1 (4 pages", "Downloading model", "Finished page 4 of 4"):
        assert text in log
    assert "blocks" not in log and "alive" not in log
    assert "colab.alive" in events and "colab.log" in events


def test_connected_but_stuck_is_given_up(fake, volume, monkeypatch):
    monkeypatch.setattr(colab_module, "STUCK_SECONDS", -1)
    with pytest.raises(ColabError, match="did nothing"):
        process(fake, volume)


def test_possible_terms_problem_offers_to_open_colab(service, volume):
    (service.colab.fake / "mode").write_text("terms")
    service.enqueue(volume, "colab")
    wait_for(lambda: service.snapshot()[0]["state"] == "failed")
    assert service.snapshot()[0]["openColab"]
    assert "terms" in service.snapshot()[0]["error"]


def test_remote_code_streams_output_and_heartbeats(tmp_path):
    """Runs the code meant for Colab here, with stand-ins for uv, torch and mokuro."""
    import os
    import shutil
    import subprocess
    import zipfile

    (tmp_path / "bin").mkdir()
    uv = tmp_path / "bin/uv"
    uv.write_text("#!/bin/sh\necho Downloading torch $1\n[ $1 = venv ] || exit 3\n")
    uv.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}/bin:{os.environ['PATH']}"}

    def remote(code):
        code = code.replace("/content", str(tmp_path))
        return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=30)

    setup = remote(colab_module.SETUP_CODE)
    assert setup.returncode == 1
    assert "Downloading torch venv\n" in setup.stdout and "Downloading torch pip\n" in setup.stdout
    assert '\n{"event": "alive", "data": {}}\n' in setup.stdout

    (tmp_path / "mm_venv/bin").mkdir(parents=True)
    python = tmp_path / "mm_venv/bin/python"
    python.write_text(f'#!/bin/sh\nexec {sys.executable} "$@"\n')
    python.chmod(0o755)
    for name in ("colab_worker.py", "protocol.py"):
        shutil.copy(Path(colab_module.__file__).with_name(name), tmp_path)
    (tmp_path / "torch.py").write_text("class cuda:\n    is_available = staticmethod(lambda: True)\n")
    (tmp_path / "mokuro").mkdir()
    (tmp_path / "mokuro/__init__.py").write_text("")
    (tmp_path / "mokuro/manga_page_ocr.py").write_text("class InvalidImage(Exception): pass\n")
    (tmp_path / "mokuro/utils.py").write_text("from json import JSONEncoder as NumpyEncoder\n")
    (tmp_path / "ocr_engine.py").write_text(
        "import time\n"
        "class BatchedPageOcr:\n"
        "    def __init__(self): print('loading model', flush=True); time.sleep(0.3)\n"
        "    def __call__(self, path):\n"
        "        if path.stem == '000001': raise RuntimeError('out of memory')\n"
        "        return {'blocks': ['漫画']}\n"
    )
    with zipfile.ZipFile(tmp_path / "p.zip", "w") as zf:
        zf.writestr("000000.png", "x")
        zf.writestr("000001.png", "x")
    result = remote(colab_module.RUN_CODE.format(job="mm_job", parts=["p.zip"]))
    messages = [json.loads(line) for line in result.stdout.splitlines()]
    by_event = {m["event"]: m["data"] for m in messages}
    assert json.loads(by_event["page"]["text"]) == {"blocks": ["漫画"]}
    assert by_event["failed"]["error"] == "RuntimeError: out of memory"
    assert {"event": "log", "data": {"text": "loading model"}} in messages
    assert "alive" in by_event
    assert not (tmp_path / "mm_job").exists()


def test_sign_in(fake, monkeypatch):
    opened = []
    monkeypatch.setattr(colab_module.webbrowser, "open", opened.append)
    assert fake.status() == {"installed": True, "email": None}
    assert fake.connect()["needsCode"]
    assert opened == ["https://accounts.google.com/o/oauth2/auth?x=1"]
    with pytest.raises(ColabError, match="didn't accept"):
        fake.submit_code("bad")
    fake.connect()
    assert fake.submit_code(" good ") == {"email": "me@example.com"}
    (fake.fake / "mode").write_text("signed-in")
    assert fake.connect() == {"needsCode": False, "email": "me@example.com"}


def wait_for(condition):
    deadline = time.monotonic() + 15
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.02)


@pytest.fixture
def service(fake, monkeypatch, tmp_path):
    events = []
    service = OcrService(tmp_path / "log", lambda event, /, **data: events.append((event, data)), lambda: None, fake)
    service.events = events
    service.finished = []

    def finish(job):  # stands in for the torch worker and finish.py
        service.finished.append(job.name)
        job.state = "done"

    monkeypatch.setattr(service, "_process", finish)
    monkeypatch.setattr(service, "_write_outputs", finish)
    return service


def test_colab_job_is_finished_on_this_computer(service, volume):
    service.enqueue(volume, "colab")
    wait_for(lambda: service.snapshot()[0]["state"] == "done")
    assert service.finished == [volume.name]
    time.sleep(0.3)
    assert service.colab.session and "stop" not in service.colab.calls()  # kept for the next volume
    service.release_colab()
    assert service.colab.session is None and service.colab.calls()[-1] == "stop"


def test_colab_failure_also_stops_waiting_colab_jobs_but_not_local_ones(service, volume, tmp_path):
    (service.colab.fake / "mode").write_text("no-gpu")
    others = [tmp_path / "manga/B", tmp_path / "manga/C"]
    for other in others:
        other.mkdir()
        (other / "1.png").write_bytes(b"x")
    service.enqueue(volume, "colab")
    service.enqueue(others[0], "colab")
    service.enqueue(others[1], "local")
    wait_for(lambda: [j["state"] for j in service.snapshot()] == ["failed", "failed", "done"])
    assert service.finished == ["C"]


@pytest.mark.parametrize("mode,state", [("hang", "running"), ("slow-new", "starting")])
def test_cancel_stops_the_machine(service, volume, mode, state):
    (service.colab.fake / "mode").write_text(mode)
    service.enqueue(volume, "colab")
    wait_for(lambda: service.snapshot()[0]["state"] == state and service.colab.process)
    service.cancel(str(volume))
    wait_for(lambda: service.snapshot()[0]["state"] == "cancelled")
    wait_for(lambda: service.colab.calls()[-1] == "stop")
    assert service.finished == []


def test_closing_the_app_while_a_machine_starts_still_stops_it(fake, volume):
    import threading

    (fake.fake / "mode").write_text("slow-new")

    def run():
        with pytest.raises(Cancelled):
            process(fake, volume)

    thread = threading.Thread(target=run)
    thread.start()
    wait_for(lambda: fake.process and (fake.fake / "calls").exists())
    fake.shutdown()
    thread.join()
    wait_for(lambda: fake.calls() == ["new", "stop"])


def test_crash_leftovers_are_cleaned_up(fake):
    (fake.state_dir / "upload-x").mkdir()
    config = fake.home / ".config/colab-cli"
    config.mkdir(parents=True)
    (config / "sessions.json").write_text('{"mokuro-old": {}}')
    fake.clean_up_after_crash()
    wait_for(lambda: (fake.fake / "calls").exists() and "stop -s mokuro-old" in (fake.fake / "calls").read_text())
    assert not (fake.state_dir / "upload-x").exists()
