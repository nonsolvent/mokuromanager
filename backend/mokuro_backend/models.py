"""Check for and download the OCR models without importing torch.

Files go where our mokuro fork looks for them: the detector in its cache folder, the
recognizer (manga-ocr-base-CPT-flex, pinned) in the Hugging Face cache.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Callable

# Must match the fork's mokuro/stamp.py: test_installer.py checks it.
LEGACY_REPO = "muscgab/manga-ocr-base-CPT-flex"
LEGACY_REVISION = "9cc15742f8dc37cb5222a6569839bc774dfc0392"
LEGACY_FILES = ("model.safetensors", "config.json", "nar_vocabulary_6817.json")
LEGACY_ENGINE_ID = "mokuro-cpt"
# Earlier versions read with manga-ocr-base. Removing the Legacy model also deletes it.
OLD_LEGACY_REPO = "kha-white/manga-ocr-base"
DETECTOR_URL = "https://github.com/zyddnys/manga-image-translator/releases/download/beta-0.2.1/comictextdetector.pt"
# The installed app keeps the models with its other files (see layout.py).
DETECTOR_DIR = Path(os.environ.get("MOKUROMANAGER_MODELS") or Path.home() / ".cache" / "manga-ocr")
DETECTOR_PATH = DETECTOR_DIR / "comictextdetector.pt"


def repo_dir(repo: str) -> Path:
    from huggingface_hub.constants import HF_HUB_CACHE

    return Path(HF_HUB_CACHE) / ("models--" + repo.replace("/", "--"))


def legacy_repo_dir() -> Path:
    return repo_dir(LEGACY_REPO)


def ocr_model_ready() -> bool:
    snapshot = legacy_repo_dir() / "snapshots" / LEGACY_REVISION
    return all((snapshot / name).is_file() for name in LEGACY_FILES)


def models_ready() -> bool:
    return DETECTOR_PATH.is_file() and ocr_model_ready()


# The Fast model (bokuno). Must match bokuno's models.py: test_fast_model.py checks it against the wheel.
FAST_REPO = "Kellenok/PP-OCRv6_manga"
FAST_REVISION = "d65838996a00ef6b1c73ca3a700d7a8c5fbbef8a"
FAST_FILES = ("det/manga_det.onnx", "rec/manga_rec.onnx", "ppocrv6_dict.txt")


def fast_repo_dir() -> Path:
    return repo_dir(FAST_REPO)


def fast_model_ready() -> bool:
    snapshot = fast_repo_dir() / "snapshots" / FAST_REVISION
    return all((snapshot / name).is_file() for name in FAST_FILES)


def _download_detector(report: Callable[[int], None]) -> None:
    import requests

    DETECTOR_PATH.parent.mkdir(parents=True, exist_ok=True)
    partial = DETECTOR_PATH.with_suffix(".part")
    done = 0
    with requests.get(DETECTOR_URL, stream=True, timeout=30) as response:
        response.raise_for_status()
        with partial.open("wb") as f:
            for chunk in response.iter_content(1 << 16):
                f.write(chunk)
                done += len(chunk)
                report(done)
    partial.replace(DETECTOR_PATH)


def download_models(on_progress: Callable[[int, int], None]) -> None:
    """Download whatever is missing, reporting (bytes done, bytes total)."""
    from huggingface_hub import HfApi, snapshot_download

    info = HfApi().model_info(LEGACY_REPO, revision=LEGACY_REVISION, files_metadata=True)
    ocr_total = sum(s.size or 0 for s in info.siblings or [] if s.rfilename in LEGACY_FILES)
    detector_needed = not DETECTOR_PATH.is_file()
    # Only used for the progress bar.
    detector_total = 79_948_869 if detector_needed else 0
    total = ocr_total + detector_total

    detector_done = [0]
    if detector_needed:

        def report(done: int) -> None:
            detector_done[0] = done
            on_progress(done, total)

        _download_detector(report)

    stop = threading.Event()

    def poll_cache_size() -> None:
        blobs = legacy_repo_dir() / "blobs"
        while not stop.wait(0.5):
            size = sum(p.stat().st_size for p in blobs.glob("*") if p.is_file()) if blobs.is_dir() else 0
            on_progress(detector_done[0] + min(size, ocr_total), total)

    poller = threading.Thread(target=poll_cache_size, daemon=True)
    poller.start()
    try:
        snapshot_download(LEGACY_REPO, revision=LEGACY_REVISION, allow_patterns=list(LEGACY_FILES))
    finally:
        stop.set()
        poller.join()
    on_progress(total, total)


if __name__ == "__main__":
    # The installer runs this as a process so that it can be cancelled.
    download_models(lambda done, total: print(f"progress {done} {total}", flush=True))
