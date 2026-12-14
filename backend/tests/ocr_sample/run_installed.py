"""Runs the sample pages through the installed app's backend and compares with the mokuro fork's own output.

Usage: run_installed.py <uv> <work folder>. Needs the packages in base.txt. Installs the rest, about 2 GB.
expected.json comes from make_expected.py on Linux. Not collected by pytest.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def note(kind: str, text: str) -> None:
    print(f"::{kind}::" + text.replace("%", "%25").replace("\n", "%0A"), flush=True)


def main() -> None:
    uv, work = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    data, library = work / "data", work / "manga"
    volume = library / "Sample" / "巻 1"
    shutil.rmtree(library, ignore_errors=True)
    shutil.copytree(HERE / "pages", volume)
    data.mkdir(parents=True, exist_ok=True)
    (work / "config.json").write_text(json.dumps({"library": str(library)}), encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(HERE.parents[1]), MOKUROMANAGER_MODELS=str(data / "models"),
               HF_HOME=str(data / "models/huggingface"))
    manager = subprocess.Popen(
        [sys.executable, "-m", "mokuro_backend.manager", "--data", data, "--config", work / "config.json",
         "--default-library", library, "--uv", uv],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8", env=env,
    )

    def send(number: int, method: str, **params) -> None:
        manager.stdin.write(json.dumps({"id": number, "method": method, "params": params}) + "\n")
        manager.stdin.flush()

    def wait(done):
        for line in manager.stdout:
            message = json.loads(line)
            if message.get("error"):
                raise SystemExit(f"{message['error']}")
            if message.get("event") == "system.device":
                note("notice", f"OCR device: {message['data']['device']}")
            if done(message):
                return message
        raise SystemExit("The manager stopped")

    try:
        started = time.time()
        send(1, "setup.install", part="local")
        wait(lambda m: m.get("id") == 1)
        note("notice", f"Setup took {time.time() - started:.0f} s")
        started = time.time()
        send(2, "ocr.enqueue", path=str(volume), target="local")
        job = wait(lambda m: m.get("event") == "job.updated" and m["data"]["state"] in ("done", "failed", "cancelled"))["data"]
        if job["state"] != "done":
            raise SystemExit(f"OCR {job['state']}: {job['error']}")
        note("notice", f"OCR took {time.time() - started:.0f} s, including loading the models")
        send(3, "setup.install", part="colab")
        wait(lambda m: m.get("id") == 3)
        note("notice", "The Colab tool is installed and starts")
    except SystemExit as e:
        log = data / "ocr-worker.log"
        tail = log.read_text(encoding="utf-8", errors="replace")[-3000:] if log.exists() else ""
        note("error", f"{e}\n{tail}")
        raise
    finally:
        manager.stdin.close()
        manager.wait(30)

    if not volume.with_name(volume.name + ".html").exists():
        raise SystemExit("No .html was written")
    actual = json.loads(volume.with_name(volume.name + ".mokuro").read_text(encoding="utf-8"))["pages"]
    expected = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
    text = [[b["lines"] for b in p["blocks"]] for p in actual]
    wanted = [[b["lines"] for b in p["blocks"]] for p in expected]
    if text != wanted:
        note("error", f"The text differs.\nExpected: {wanted}\nActual: {text}")
        raise SystemExit(1)
    note("notice", f"Text is identical to the fork's on Linux: {sum(len(b) for p in text for b in p)} lines. "
                   f"Positions are {'identical too' if actual == expected else 'slightly different'}.")


if __name__ == "__main__":
    main()
