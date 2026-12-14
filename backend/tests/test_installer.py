"""The installed app's layout and setup, against a fake `uv`."""
import json
import subprocess
import sys
import threading
import time
from importlib.metadata import distributions
from pathlib import Path
from types import SimpleNamespace

import pytest

from mokuro_backend import installer as installer_module
from mokuro_backend import models
from mokuro_backend.installer import Installer
from mokuro_backend.layout import MACOS, REQUIREMENTS, Layout

BACKEND = Path(__file__).resolve().parents[1]
FAKE_UV = """#!/bin/sh
echo "$@" >> {root}/calls
mode=$(cat {root}/mode 2>/dev/null)
case "$1" in
  venv) for d; do :; done; mkdir -p "$d/bin"; printf '#!/bin/sh\\n[ "$(cat {root}/mode)" != broken ]\\n' > "$d/bin/python"; chmod +x "$d/bin/python";;
  pip) echo "Downloading torch (181MiB)"; [ "$mode" = slow ] && {{ sleep 30 & echo $! > {root}/helper; wait; }}; [ "$mode" != offline ];;
esac
"""


def pins(name):
    lines = (REQUIREMENTS / f"{name}.txt").read_text().splitlines()
    # bokuno, the mokuro fork and manga-ocr-cpt come from GitHub (URLs, not versions): checked below and in test_manager.
    return dict(line.split("==") for line in lines if not line.startswith("#") and " @ " not in line)


def test_package_lists_match_the_development_environment():
    here = {d.metadata["Name"].lower().replace("_", "-"): d.version for d in distributions()}
    here["opencv-python-headless"] = here.pop("opencv-python")
    cuda, cpu, torch = pins("cuda"), pins("cpu"), pins("cpu-torch")
    assert cuda == {k: here[k] for k in cuda}
    # bokuno: pure Python, for the manager (base.txt); its OCR packages are never in mokurovenv.
    assert set(here) - set(cuda) == {
        "pip", "pytest", "pluggy", "iniconfig", "tkinterdnd2", "rarfile", "bokuno", "mokuro", "manga-ocr-cpt"
    }
    assert cpu.items() <= cuda.items()
    assert torch == {k: cuda[k] + "+cpu" for k in ("torch", "torchvision")}
    gpu_only = set(cuda) - set(cpu) - set(torch)
    assert all(n == "triton" or n.startswith(("nvidia-", "cuda-")) for n in gpu_only)
    assert {k: v for k, v in pins("base").items() if k != "rarfile"}.items() <= cuda.items()


def test_library_stays_put_when_the_appimage_moves(tmp_path):
    config = tmp_path / "config/config.json"
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first = Layout.installed(tmp_path / "data", config, tmp_path / "a/manga", Path("uv"))
    assert first.library == tmp_path / "a/manga" and first.library_found()
    moved = Layout.installed(tmp_path / "data", config, tmp_path / "b/manga", Path("uv"))
    assert moved.library == tmp_path / "a/manga"
    assert not (tmp_path / "b/manga").exists()
    # A missing library (say, an unplugged drive) is reported, not recreated empty.
    (tmp_path / "a/manga").rmdir()
    assert not Layout.installed(tmp_path / "data", config, tmp_path / "b/manga", Path("uv")).library_found()
    assert not (tmp_path / "a/manga").exists()


def test_unusable_default_folder_asks_for_one(tmp_path):
    layout = Layout.installed(tmp_path / "d", tmp_path / "c.json", tmp_path / "missing/manga", Path("uv"))
    assert layout.library is None and not (tmp_path / "c.json").exists()


@pytest.fixture
def setup(tmp_path, monkeypatch):
    uv = tmp_path / "uv"
    uv.write_text(FAKE_UV.format(root=tmp_path))
    uv.chmod(0o755)
    (tmp_path / "mode").write_text("")
    layout = Layout.installed(tmp_path / "data", tmp_path / "c.json", tmp_path / "manga", uv)
    layout.data.mkdir()
    ocr = SimpleNamespace(
        local_in_use=lambda engine=None: False, colab_in_use=lambda: False,
        stop_idle_worker=lambda engine=None: None, release_colab=lambda: None,
    )
    monkeypatch.setattr(models, "models_ready", lambda: True)
    monkeypatch.setattr(models, "fast_model_ready", lambda: True)
    # Removing deletes model files: never the real ones in ~/.cache.
    hub = tmp_path / "hub"
    monkeypatch.setattr(models, "DETECTOR_PATH", tmp_path / "detector/comictextdetector.pt")
    monkeypatch.setattr(models, "legacy_repo_dir", lambda: hub / "legacy")
    monkeypatch.setattr(models, "fast_repo_dir", lambda: hub / "fast")
    monkeypatch.setattr(installer_module, "MACOS", False)
    monkeypatch.setattr(installer_module.shutil, "disk_usage", lambda p: SimpleNamespace(free=100e9))
    result = Installer(layout, lambda event, /, **data: None, ocr, SimpleNamespace(email=None))
    result.mode = (tmp_path / "mode").write_text
    result.calls = lambda: (tmp_path / "calls").read_text()
    return result


def part(setup, name):
    return setup.status()["parts"][name]["installed"]


def test_local_then_nvidia_then_back(setup):
    with pytest.raises(ValueError, match="isn't set up"):
        setup.check_ready("local")
    setup.install("local")
    setup.check_ready("local")
    assert part(setup, "local") and not part(setup, "nvidia")
    assert ("torch-macos" if MACOS else "whl/cpu") in setup.calls()
    setup.install("nvidia")
    assert part(setup, "local") and part(setup, "nvidia")
    setup.remove("nvidia")
    assert part(setup, "local") and not part(setup, "nvidia")
    setup.remove("local")
    assert not part(setup, "local")
    assert not list(setup.envs.iterdir())


@pytest.mark.parametrize("mode,message", [("offline", "Could not install the packages"), ("broken", "don't work")])
def test_a_failed_change_keeps_what_worked(setup, mode, message):
    setup.install("local")
    setup.mode(mode)
    with pytest.raises(RuntimeError, match=message):
        setup.install("nvidia")
    assert part(setup, "local") and not part(setup, "nvidia")
    assert setup.status()["working"] is None


def test_cancel(setup):
    setup.mode("slow")
    results = []
    thread = threading.Thread(target=lambda: results.append(setup.install("colab")))
    thread.start()
    helper = setup.layout.uv.with_name("helper")
    while not (setup.process and helper.exists() and helper.read_text().strip()):
        time.sleep(0.02)
    with pytest.raises(ValueError, match="still running"):
        setup.install("local")
    setup.cancel()
    thread.join(10)
    assert results == [{"cancelled": True}]
    # What uv had started is gone too. Otherwise it breaks the next attempt.
    state = subprocess.run(["ps", "-o", "stat=", "-p", helper.read_text().strip()], capture_output=True, text=True).stdout
    assert not state.strip() or state.startswith("Z")
    assert not part(setup, "colab")


def test_unfinished_builds_are_not_continued(setup):
    cache = setup.layout.data / "uv-cache"
    for name in ("sdists-v9/unidic-lite/src/build/sys.dic", "builds-v0/x", "wheels-v5/torch"):
        (cache / name).parent.mkdir(parents=True)
        (cache / name).write_text("half")
    setup.mode("offline")
    with pytest.raises(RuntimeError):
        setup.install("local")
    assert [p.name for p in cache.iterdir()] == ["wheels-v5"]  # finished downloads are kept for the next try


def test_new_package_list_is_offered_as_an_update(setup):
    setup.install("colab")
    assert not setup.status()["parts"]["colab"]["outdated"]
    (setup.envs / "colab/.installed").write_text("colab older")
    assert setup.status()["parts"]["colab"]["outdated"]


def url_pins(name):
    lines = (REQUIREMENTS / f"{name}.txt").read_text().splitlines()
    return dict(line.split(" @ ") for line in lines if " @ " in line and not line.startswith("bokuno"))


def test_every_list_pins_the_same_fork_and_recognizer_commits():
    from importlib.metadata import distribution

    cpu, cuda, base = url_pins("cpu"), url_pins("cuda"), url_pins("base")
    assert cpu == cuda and set(cpu) == {"mokuro", "manga-ocr-cpt"} and base == {"mokuro": cpu["mokuro"]}
    assert cpu["mokuro"].startswith("https://github.com/nonsolvent/mokuro/archive/")
    assert cpu["manga-ocr-cpt"].startswith("https://github.com/muscgab/manga-ocr-CPT/archive/")
    for name, url in cpu.items():
        assert len(url.rsplit("/", 1)[1]) == len("0" * 40 + ".tar.gz")
        # The development environment runs the same commits.
        assert json.loads(distribution(name).read_text("direct_url.json"))["url"] == url


def test_the_apps_legacy_model_pins_match_the_fork():
    from mokuro import stamp

    assert (models.LEGACY_REPO, models.LEGACY_REVISION) == (stamp.MODEL, stamp.REVISION)
    assert models.LEGACY_ENGINE_ID == stamp.ENGINE["id"]


def test_files_written_without_torch_match_mokuros(tmp_path):
    from PIL import Image

    from mokuro.stamp import ENGINE

    page = {
        "version": "0.4.0", "img_width": 60, "img_height": 80,
        "blocks": [{"box": [1, 2, 30, 40], "vertical": True, "font_size": 12, "lines_coords": [[[1.0, 2.0], [3.0, 2.0], [3.0, 9.0], [1.0, 9.0]]], "lines": ["漫画<&"]}],
        "ocr_engine": ENGINE,
    }
    outputs = []
    original = (
        "import sys; from pathlib import Path; from mokuro import MokuroGenerator;"
        "from mokuro.volume import VolumeCollection; from mokuro.legacy.overlay_generator import generate_legacy_html;"
        "c = VolumeCollection(); c.add_path_in(Path(sys.argv[1])); v = next(iter(c));"
        "MokuroGenerator().process_volume(v); generate_legacy_html(v, as_one_file=True)"
    )
    blocked = (
        "import runpy, sys; sys.modules['torch'] = None; sys.modules['transformers'] = None;"
        "runpy.run_module('mokuro_backend.finish', run_name='__main__')"
    )
    for name, code in (("original", original), ("finish", blocked)):
        volume = tmp_path / name / "S/巻 1"
        (volume / "sub").mkdir(parents=True)
        cache = volume.parent / "_ocr_cpt" / volume.name
        (cache / "sub").mkdir(parents=True)
        for image in ("1.png", "10.png", "2.png", "sub/1.png"):
            Image.new("RGB", (60, 80)).save(volume / image)
            (cache / image).with_suffix(".json").write_text(json.dumps(page, ensure_ascii=False), encoding="utf-8")
        # finish.py gets the pages folder from the manager (pages.py); the fork alone keeps it beside the volume.
        subprocess.run([sys.executable, "-c", code, str(volume), str(cache)], cwd=BACKEND, check=True, capture_output=True)
        data = json.loads((volume.parent / "巻 1.mokuro").read_text())
        assert data.pop("title_uuid")
        uuid = data.pop("volume_uuid")
        viewer = (volume.parent / "巻 1.html").read_text(encoding="utf-8")
        assert f'"id":"{uuid}"' in viewer  # the viewer keeps the reading place per volume
        outputs.append((json.dumps(data), viewer.replace(uuid, "<volume_uuid>")))
    assert outputs[0] == outputs[1]


def test_windows_lists_match_the_others():
    cuda = pins("cuda")
    assert pins("cuda-torch-windows") == {k: cuda[k] + "+cu128" for k in ("torch", "torchvision")}
    assert not set(pins("windows")) & set(cuda)
    linux, windows = pins("colab-cli"), pins("colab-cli-windows")
    assert set(linux) - set(windows) == {"jeepney", "secretstorage", "pexpect", "ptyprocess"}
    assert windows.items() - linux.items() == {("colorama", "0.4.6"), ("pywin32-ctypes", "0.2.3")}


def test_macs_are_not_offered_nvidia(setup, monkeypatch):
    monkeypatch.setattr(installer_module, "MACOS", True)
    assert set(setup.status()["parts"]) == {"local", "colab", "fast"}


def test_fast_model_installs_beside_legacy_and_removes_only_its_own(setup):
    with pytest.raises(ValueError, match="Fast model isn't set up"):
        setup.check_ready("local", "fast")
    setup.install("fast")
    assert "fast.txt" in setup.calls() and "whl/cpu" not in setup.calls()
    setup.check_ready("local", "fast")
    with pytest.raises(ValueError, match="Local processing isn't set up"):
        setup.check_ready("local")  # the Legacy model is a separate install
    assert part(setup, "fast") and not part(setup, "local") and not part(setup, "fastNvidia")
    setup.install("fastNvidia")
    assert "fast-cuda.txt" in setup.calls()
    assert part(setup, "fast") and part(setup, "fastNvidia")
    setup.remove("fastNvidia")
    assert part(setup, "fast") and not part(setup, "fastNvidia")

    setup.install("local")
    legacy, fast = models.legacy_repo_dir(), models.fast_repo_dir()
    for folder in (legacy, fast):
        folder.mkdir(parents=True)
    models.DETECTOR_PATH.parent.mkdir(parents=True)
    models.DETECTOR_PATH.write_text("x")
    setup.remove("local")
    assert not legacy.exists() and not models.DETECTOR_PATH.exists() and fast.exists()
    assert part(setup, "fast")
    setup.remove("fast")
    assert not fast.exists() and not list(setup.envs.iterdir())


def test_colab_jobs_check_colab_even_with_the_fast_model(setup):
    setup.install("colab")
    setup.check_ready("colab", "fast")  # Colab always runs the Legacy model


def test_mac_list_matches_the_others():
    cuda = pins("cuda")
    assert pins("torch-macos") == {k: cuda[k] for k in ("torch", "torchvision")}


def test_the_cpp_runtime_goes_beside_every_compiled_module(tmp_path):
    """Windows: Python loads an extension's DLLs from its own folder, not from Scripts. pyclipper (Fast) failed
    on a fresh Windows when the runtime was only beside torch and ONNX Runtime."""
    from mokuro_backend.installer import copy_runtime
    env = tmp_path / "env"
    site = env / "Lib" / "site-packages"
    (env / "Scripts").mkdir(parents=True)
    (env / "Scripts" / "msvcp140.dll").write_bytes(b"runtime")
    (env / "Scripts" / "msvcp140_1.dll").write_bytes(b"runtime 1")
    for module in ("pyclipper/_pyclipper.cp311-win_amd64.pyd", "onnxruntime/capi/onnxruntime_pybind11_state.pyd",
                   "numpy/core/_multiarray_umath.cp311-win_amd64.pyd", "torch/_C.cp311-win_amd64.pyd"):
        (site / module).parent.mkdir(parents=True, exist_ok=True)
        (site / module).write_bytes(b"")
    (site / "torch" / "lib").mkdir()
    (site / "plain").mkdir()
    copy_runtime(env)
    for folder in ("pyclipper", "onnxruntime/capi", "numpy/core", "torch", "torch/lib"):
        assert (site / folder / "msvcp140.dll").read_bytes() == b"runtime", folder
        assert (site / folder / "msvcp140_1.dll").exists(), folder
    assert not (site / "plain" / "msvcp140.dll").exists()


def test_the_fast_check_imports_pyclipper_before_onnxruntime():
    from mokuro_backend.installer import CHECK_FAST
    assert CHECK_FAST.index("pyclipper") < CHECK_FAST.index("onnxruntime")
