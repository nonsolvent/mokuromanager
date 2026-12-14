"""Colab support against a fake `colab` program. Nothing here uses the network."""
import json
import sys
import time
from pathlib import Path

import pytest

from mokuro_backend import colab as colab_module
from mokuro_backend import models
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
    if mode == "silent":  # seen with the real CLI: it loses the connection, then waits without a word
        print("RuntimeError: Connection was lost.", file=sys.stderr, flush=True)
        time.sleep(60)
    if "parts" in code:
        print("[colab] some banner")
        emit = lambda event, **data: print(json.dumps(dict(event=event, data=data)), flush=True)
        emit("alive")
        emit("log", text="Downloading model")
        emit("ready")
        count = 0
        found = re.search(r"job, parts, worker, args = '[^']*', (\\[[^\\]]*\\]), '([^']*)', (\\[[^\\]]*\\])", code)
        worker, worker_args = found.group(2), eval(found.group(3))
        with (root / "workers").open("a") as f:
            f.write(worker + " " + " ".join(worker_args) + "\\n")
        stamp = (
            dict(id="bokuno", model_revision={revision!r}) if worker == "colab_fast_worker.py"
            else dict(id="mokuro-cpt", model_revision={legacy_revision!r})
        )
        for part in eval(found.group(1)):
            for name in sorted(zipfile.ZipFile(root / "remote" / part).namelist()):
                if mode == "hang":
                    time.sleep(60)
                if mode == "invalid":
                    emit("invalid", page=Path(name).stem, error="Corrupted file")
                    sys.exit(0)
                if mode == "drop" and count == 1:
                    sys.exit("Connection was lost.")
                page = dict(blocks=[], name=name, ocr_engine=stamp)
                emit("page", page=Path(name).stem, text=json.dumps(page))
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
    cli.write_text(FAKE_CLI.format(
        python=sys.executable, root=str(root), revision=models.FAST_REVISION, legacy_revision=models.LEGACY_REVISION
    ))
    cli.chmod(0o755)
    state = tmp_path / "state"
    state.mkdir()
    colab = Colab(state, cli)
    colab.fake = root
    colab.calls = lambda: [line.split()[0] for line in (root / "calls").read_text().splitlines()]
    return colab


def saved(volume: Path, engine: str = "legacy") -> Path:
    """Where the manager keeps a volume's finished pages (pages.py), outside the library."""
    from mokuro_backend import pages

    return pages.folder(volume, engine)


@pytest.fixture
def volume(tmp_path):
    folder = tmp_path / "manga/S/巻 1"
    (folder / "extra").mkdir(parents=True)
    for name in ("1.png", "2.JPG", "10.webp", "extra/1.png", "cover.gif"):
        (folder / name).write_bytes(b"x" * 100)
    return folder


def process(colab, folder, engine="legacy", machine="gpu"):
    states, pages = [], []
    colab.begin()
    colab.process_volume(folder, states.append, lambda *a: None, lambda *a: pages.append(a), engine, machine)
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


def test_pages_land_in_the_forks_cache_and_finished_ones_are_not_uploaded(fake, volume, monkeypatch):
    monkeypatch.setattr(colab_module, "PART_BYTES", 150)
    cache = saved(volume)
    cache.mkdir(parents=True)
    kept = {"blocks": ["kept"], "ocr_engine": {"id": "mokuro-cpt", "model_revision": models.LEGACY_REVISION}}
    (cache / "1.json").write_text(json.dumps(kept))
    (cache / "2.json").write_text('{"blo')  # half-written
    (cache / "10.json").write_text('{"blocks": ["manga-ocr-base"]}')  # from mokuro 0.2.2 or another revision
    old = volume.parent / "_ocr" / volume.name  # mokuro 0.2.2's cache is never used
    old.mkdir(parents=True)
    (old / "extra").mkdir()
    (old / "extra/1.json").write_text('{"blocks": ["old"]}')

    states, pages = process(fake, volume)

    assert states == ["starting", "installing", "uploading", "loading", "running"]
    assert pages == [(1, 4), (2, 4), (3, 4), (4, 4)]
    assert json.loads((cache / "1.json").read_text()) == kept
    assert json.loads((cache / "10.json").read_text())["ocr_engine"]["model_revision"] == models.LEGACY_REVISION
    assert json.loads((old / "extra/1.json").read_text()) == {"blocks": ["old"]}
    assert sorted(p.relative_to(cache).as_posix() for p in cache.rglob("*") if p.is_file()) == [
        "1.json", "10.json", "2.json", "extra/1.json",
    ]
    assert not (volume.parent / "_ocr_cpt").exists()  # nothing in the library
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
        "from mokuro_backend import pages; pages.configure(Path(sys.argv[1]), Path(sys.argv[3]).parents[1]);"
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
    assert len(list(saved(volume).rglob("*.json"))) == 1
    fake.release(keep=True)  # a broken machine is never kept
    assert fake.calls()[-1] == "stop"


def test_a_silent_command_is_given_up_and_its_machine_replaced(fake, volume, monkeypatch):
    monkeypatch.setattr(colab_module, "SILENCE_SECONDS", 2)
    (fake.fake / "mode").write_text("silent")
    started = time.monotonic()
    with pytest.raises(ColabError, match="Lost the connection to Colab"):
        process(fake, volume)
    assert time.monotonic() - started < 30 and fake.process is None
    assert fake.release(keep=True) is None  # a broken machine is never kept
    assert fake.calls()[-1] == "stop" and fake.session is None


def test_stopping_a_machine_ends_its_stop_watcher(fake, volume):
    process(fake, volume)
    watcher = fake.watchers[fake.session]
    assert watcher.poll() is None  # waits for the app to end
    fake.release(keep=False)
    assert fake.watchers == {} and watcher.poll() is not None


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
    for text in ("free T4 GPU machine", "Uploading part 1 of 1 (4 pages", "Downloading model", "Finished page 4 of 4"):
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
    (tmp_path / "mokuro/utils.py").write_text(
        "from json import JSONEncoder as NumpyEncoder\nclass InvalidImage(Exception): pass\n"
    )
    (tmp_path / "mokuro/manga_page_ocr.py").write_text(
        "import time\n"
        "class MangaPageOcr:\n"
        "    def __init__(self): print('loading model', flush=True); time.sleep(0.3)\n"
        "    def __call__(self, path):\n"
        "        if path.stem == '000001': raise RuntimeError('out of memory')\n"
        "        return {'blocks': ['漫画']}\n"
    )
    with zipfile.ZipFile(tmp_path / "p.zip", "w") as zf:
        zf.writestr("000000.png", "x")
        zf.writestr("000001.png", "x")
    result = remote(colab_module.RUN_CODE.format(job="mm_job", parts=["p.zip"], worker="colab_worker.py", args=[]))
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


def new_calls(colab):
    return [line for line in (colab.fake / "calls").read_text().splitlines() if line.startswith("new")]


def test_fast_model_on_a_cpu_machine(fake, volume):
    from mokuro_backend.layout import REQUIREMENTS

    states, pages = process(fake, volume, "fast", "cpu")
    assert pages[-1] == (4, 4)
    assert "--gpu" not in new_calls(fake)[0]  # no accelerator: a CPU machine
    remote = fake.fake / "remote"
    assert (remote / "mm_requirements.txt").read_bytes() == (REQUIREMENTS / "fast.txt").read_bytes()
    assert "nonsolvent/bokuno/archive/" in (remote / "mm_requirements.txt").read_text()  # bokuno from GitHub
    assert not list(remote.glob("*.whl"))
    assert {"colab_fast_worker.py", "colab_worker.py", "protocol.py"} <= {p.name for p in remote.iterdir()}
    assert not (remote / "ocr_engine.py").exists()
    assert (fake.fake / "workers").read_text() == "colab_fast_worker.py cpu 1\n"
    cache = saved(volume, "fast")
    assert sorted(p.relative_to(cache).as_posix() for p in cache.rglob("*.json")) == [
        "1.json", "10.json", "2.json", "extra/1.json",
    ]
    assert not saved(volume).exists()  # the Legacy model's pages stay apart
    assert "free CPU machine" in "\n".join(fake.logs())


def test_fast_model_on_the_gpu_installs_the_cuda_build_and_insists_on_the_gpu(fake, volume):
    from mokuro_backend.layout import REQUIREMENTS

    process(fake, volume, "fast", "gpu")
    assert "--gpu T4" in new_calls(fake)[0]
    assert (fake.fake / "remote/mm_requirements.txt").read_bytes() == (REQUIREMENTS / "fast-cuda.txt").read_bytes()
    assert (fake.fake / "workers").read_text() == "colab_fast_worker.py cuda 1\n"


def test_legacy_model_always_gets_a_gpu(fake, volume):
    process(fake, volume, "legacy", "cpu")
    assert "--gpu T4" in new_calls(fake)[0]
    assert (fake.fake / "workers").read_text() == "colab_worker.py \n"


def test_a_job_of_another_kind_gets_a_new_machine_and_the_same_kind_reuses_it(fake, volume, tmp_path):
    others = []
    for name in ("B", "C", "D"):
        folder = tmp_path / "manga" / name
        folder.mkdir(parents=True)
        (folder / "1.png").write_bytes(b"x")
        others.append(folder)
    process(fake, volume, "legacy", "gpu")
    process(fake, others[0], "fast", "gpu")
    process(fake, others[1], "fast", "gpu")
    process(fake, others[2], "fast", "cpu")
    calls = fake.calls()
    assert calls.count("new") == 3 and calls.count("stop") == 2
    assert fake.kind == ("fast", "cpu")


def test_fast_resume_only_counts_pages_of_the_same_model(fake, volume):
    cache = saved(volume, "fast")
    cache.mkdir(parents=True)
    good = {"blocks": ["kept"], "ocr_engine": {"id": "bokuno", "model_revision": models.FAST_REVISION}}
    (cache / "1.json").write_text(json.dumps(good))
    (cache / "2.json").write_text(json.dumps({"blocks": [], "ocr_engine": {"id": "bokuno", "model_revision": "old"}}))
    _, pages = process(fake, volume, "fast", "cpu")
    assert pages[0] == (1, 4)
    assert json.loads((cache / "1.json").read_text()) == good
    assert json.loads((cache / "2.json").read_text())["ocr_engine"]["model_revision"] == models.FAST_REVISION


def test_fast_colab_volume_is_finished_here_from_the_wheel_without_onnx(tmp_path):
    """After Colab, bokuno writes .mokuro and .html from the cached pages, with the manager's Python."""
    from PIL import Image

    from mokuro_backend.ocr_service import Job

    volume = tmp_path / "manga/S/巻 1"
    volume.mkdir(parents=True)
    cache = saved(volume, "fast")
    cache.mkdir(parents=True)
    for name in ("1.png", "2.png"):
        Image.new("RGB", (60, 80)).save(volume / name)
        page = {"version": "0.1.0", "img_width": 60, "img_height": 80, "ocr_engine": {"id": "bokuno", "model_revision": models.FAST_REVISION},
                "blocks": [{"box": [1, 2, 60, 80], "vertical": True, "font_size": 50, "lines": ["大きい"],
                            "lines_coords": [[[5, 2], [55, 4], [52, 80], [2, 78]]]}]}
        (cache / name).with_suffix(".json").write_text(json.dumps(page))
    service = OcrService(tmp_path / "log", lambda event, /, **data: None, lambda: None, Colab(tmp_path / "state"))
    job = Job(path=str(volume), name=volume.name, target="colab", engine="fast")
    service._write_outputs(job)
    assert job.state == "done", (tmp_path / "log").read_text()
    data = json.loads((volume.parent / "巻 1.mokuro").read_text(encoding="utf-8"))
    assert [p["img_path"] for p in data["pages"]] == ["1.png", "2.png"]
    block = data["pages"][0]["blocks"][0]
    assert (block["font_size"], block["font_size_raw"]) == (40, 50)  # big text capped
    (quad,) = block["lines_coords"]  # upright, and no thicker than the cap
    assert len({x for x, _ in quad}) == 2 and len({y for _, y in quad}) == 2 and quad[1][0] - quad[0][0] == 40
    html = (volume.parent / "巻 1.html").read_text(encoding="utf-8")
    assert '"fs_raw":50' in html


def test_pages_at_once_only_applies_to_the_fast_model_on_this_computer(service, volume, tmp_path):
    service.enqueue(volume, "local", "fast", workers=3)
    others = []
    for name in ("B", "C"):
        folder = tmp_path / "manga" / name
        folder.mkdir()
        (folder / "1.png").write_bytes(b"x")
        others.append(folder)
    service.enqueue(others[0], "local", "legacy", workers=3)
    service.enqueue(others[1], "colab", "fast", "cpu", workers=1)
    assert [j["workers"] for j in service.snapshot()] == [3, 1, 1]  # Legacy reads one page at a time
    with pytest.raises(ValueError, match="at least 1"):
        service.enqueue(tmp_path / "manga", "local", "fast", workers=0)


def test_pages_at_once_on_colab_is_one_per_cpu_of_the_machine(fake, volume):
    fake.begin()
    fake.process_volume(volume, lambda *a: None, lambda *a: None, lambda *a: None, "fast", "cpu", 0)
    assert (fake.fake / "workers").read_text() == "colab_fast_worker.py cpu 0\n"


def test_colab_jobs_take_only_one_page_or_one_per_cpu(service, volume):
    with pytest.raises(ValueError, match="On Colab"):
        service.enqueue(volume, "colab", "fast", "cpu", workers=4)
    service.enqueue(volume, "colab", "fast", "cpu", workers=0)
    assert service.snapshot()[0]["workers"] == 0


FAST_VENV = Path(colab_module.__file__).resolve().parents[2] / ".mokuromanager/fast-venv"


@pytest.mark.skipif(not FAST_VENV.is_dir(), reason="no Fast environment in this project folder")
@pytest.mark.parametrize("workers", ["1", "0"])
def test_the_fast_colab_worker_reads_every_page(tmp_path, workers):
    """Runs the script meant for the Colab machine here, with the real bokuno."""
    import shutil
    import subprocess

    sample = Path(colab_module.__file__).resolve().parents[1] / "tests/ocr_sample/pages"
    folder = tmp_path / "job"
    folder.mkdir()
    for i in range(4):
        shutil.copy(sample / ("001.png" if i % 2 == 0 else "002.png"), folder / f"{i:06d}.png")
    here = Path(colab_module.__file__).parent
    result = subprocess.run(
        [str(FAST_VENV / "bin/python"), str(here / "colab_fast_worker.py"), str(folder), "cpu", workers],
        capture_output=True, text=True, timeout=120, cwd=tmp_path,
    )
    messages = [json.loads(line) for line in result.stdout.splitlines()]
    pages = {m["data"]["page"]: json.loads(m["data"]["text"]) for m in messages if m["event"] == "page"}
    assert sorted(pages) == ["000000", "000001", "000002", "000003"], result.stdout[-2000:]
    assert messages[-1]["event"] == "done"
    assert all(p["ocr_engine"]["id"] == "bokuno" and p["blocks"] for p in pages.values())
    assert pages["000000"]["blocks"] == pages["000002"]["blocks"]  # same page, same text, whichever worker read it


def test_cancel_all_stops_the_running_job_and_starts_no_other(service, volume, tmp_path):
    (service.colab.fake / "mode").write_text("hang")
    others = []
    for name in ("B", "C"):
        other = tmp_path / "manga" / name
        other.mkdir()
        (other / "1.png").write_bytes(b"x")
        others.append(other)
    for folder in (volume, *others):
        service.enqueue(folder, "colab")
    wait_for(lambda: service.snapshot()[0]["state"] == "running" and service.colab.process)
    service.cancel_all()
    wait_for(lambda: all(j["state"] == "cancelled" for j in service.snapshot()))
    time.sleep(0.5)
    assert all(j["state"] == "cancelled" for j in service.snapshot()) and service.finished == []


def test_finishing_a_volume_deletes_every_models_saved_pages(service, volume):
    for cache in (volume.parent / "_ocr" / volume.name, saved(volume, "fast")):
        cache.mkdir(parents=True)
        (cache / "1.json").write_text("{}")
    service.enqueue(volume, "colab")
    wait_for(lambda: service.snapshot()[0]["state"] == "done")
    assert not (volume.parent / "_ocr").exists() and not saved(volume, "fast").exists() and not saved(volume).exists()
    assert sorted(p.name for p in volume.parent.iterdir()) == ["巻 1"]  # (the fixture writes no .mokuro)
    service.release_colab()
