"""Runs the real manager process over its stdio protocol."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]


class Client:
    def __init__(self, root: Path):
        self.process = subprocess.Popen(
            [sys.executable, "-m", "mokuro_backend.manager", "--root", str(root)],
            cwd=BACKEND,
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
