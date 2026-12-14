"""Stands in for Google's `colab` program, to show the app's Colab screens. Contacts nobody.

The shebang is added when it is installed. Its folder is in the file `root` beside it.
"""
import ast
import json
import re
import sys
import time
import zipfile
from pathlib import Path

root = Path(Path(__file__).resolve().with_name("fake-root").read_text())
mode = (root / "mode").read_text() if (root / "mode").exists() else ""
signed_in = root / "signed-in"
args = sys.argv[1:]
with (root / "calls").open("a") as calls:
    calls.write(" ".join(args) + "\n")


def emit(event, **data):
    print(json.dumps({"event": event, "data": data}), flush=True)


if args[0] == "whoami":
    if not signed_in.exists():
        print("To authorize colab-cli, visit this URL in any browser:", file=sys.stderr)
        print("  https://accounts.google.com/o/oauth2/auth?fake-sign-in-for-testing=1", file=sys.stderr, flush=True)
        if input("Enter the authorization code: ") != "good":
            sys.exit(1)
        signed_in.touch()
    print("Email:         fake.account@example.com")
elif args[0] == "logout":
    signed_in.unlink(missing_ok=True)
elif args[0] == "new":
    time.sleep(6)
    if mode == "no-gpu":
        print("[colab] Allocation refused (precondition failed).", file=sys.stderr)
        sys.exit(1)
elif args[0] == "upload":
    time.sleep(1)
    (root / Path(args[4]).name).write_bytes(Path(args[3]).read_bytes())
elif args[0] == "exec":
    code = sys.stdin.read()
    # colab.py's job line: "job, parts, worker, args = 'job-…', ['part-1.zip', …], 'colab_worker.py', […]"
    line = re.search(r"^job, parts\b[^=]*= (.*)$", code, re.M)
    parts = repr(ast.literal_eval(line.group(1))[1]) if line else None
    if not parts:
        for line in ("Downloading torch (fake)", "Installed 60 packages (fake)"):
            print(line, flush=True)
            time.sleep(3)
            emit("alive")
    else:
        pages = json.loads((root / "expected.json").read_text(encoding="utf-8"))
        emit("alive")
        time.sleep(4)
        emit("ready")
        for part in ast.literal_eval(parts):
            for number, name in enumerate(sorted(zipfile.ZipFile(root / part).namelist())):
                time.sleep(4)
                emit("page", page=Path(name).stem, text=json.dumps(pages[number % len(pages)], ensure_ascii=False))
        emit("done")
