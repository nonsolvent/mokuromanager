"""Runs on the Colab machine for the Fast model, next to colab_worker.py and protocol.py.

bokuno (installed from GitHub with the Fast package list) reads every image in a folder; each
finished page goes back as a JSON line, stamped like bokuno's own page files, so the app saves it
in _ocr_bokuno and bokuno resumes from it later, on Colab or on this computer. Never imported by
the app itself.

Usage: python colab_fast_worker.py <folder> <cuda|cpu> [workers]
workers: 1 (default) reads one page at a time; 0 reads one page per CPU of this machine at once,
each in its own process with its own copy of the model, sent back in the order they finish.
"""
from __future__ import annotations

import json
import os
import sys
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from multiprocessing import get_context
from pathlib import Path

from colab_worker import main
from protocol import Channel

_ocr = None


def _start(device: str, threads: int) -> None:
    global _ocr
    from bokuno.page import PageOcr

    _ocr = PageOcr(threads=threads, device=device)


def _read(path: str) -> dict:
    return _ocr(path)


def run(channel: Channel) -> None:
    from bokuno.page import InvalidImage, PageOcr
    from bokuno.volume import engine_info

    folder, device = Path(sys.argv[1]), sys.argv[2]
    workers = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    if workers == 0:
        workers = os.cpu_count() or 1
    pages = sorted(folder.iterdir())
    stamp = engine_info()

    def send(path: Path, page: dict) -> None:
        page["ocr_engine"] = stamp
        channel.event("page", page=path.stem, text=json.dumps(page, ensure_ascii=False))

    # "cuda" fails if the GPU can't be used (old driver, missing libraries) instead of quietly using the CPU.
    ocr = PageOcr(device=device)
    channel.event("log", text=f"bokuno runs on the {'GPU' if ocr.device == 'cuda' else 'CPU'}, {workers} page(s) at once")
    channel.event("ready")

    if workers <= 1 or len(pages) <= 1:
        for path in pages:
            try:
                page = ocr(path)
            except InvalidImage as e:
                channel.event("invalid", page=path.stem, error=str(e))
                return
            send(path, page)
        channel.event("done")
        return

    del ocr  # each worker loads its own
    threads = max(1, (os.cpu_count() or 1) // workers)
    with ProcessPoolExecutor(workers, mp_context=get_context("spawn"), initializer=_start, initargs=(device, threads)) as pool:
        futures = {pool.submit(_read, str(path)): path for path in pages}
        pending = set(futures)
        while pending:
            ready, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in ready:
                path = futures[future]
                try:
                    page = future.result()
                except InvalidImage as e:
                    channel.event("invalid", page=path.stem, error=str(e))
                    for other in pending:
                        other.cancel()
                    return
                send(path, page)
    channel.event("done")


if __name__ == "__main__":
    main(run)
