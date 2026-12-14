"""OCR worker for the Fast model: bokuno (PP-OCRv6_manga on ONNX Runtime), one volume at a time.

Runs in the Fast environment, which has bokuno and no torch or mokuro. Same protocol as
ocr_worker.py: commands as JSON lines on stdin, events on the protocol channel. Cancelling
kills this process; bokuno saves every finished page in _ocr_bokuno, so a retry resumes.
bokuno writes the .mokuro and its own .html viewer.

Usage: python -m mokuro_backend.fast_worker [--workers N]. N pages are read at once, each in
its own process with its own models (bokuno's workers). On the CPU that uses more cores. With an
NVIDIA GPU, each worker also loads the model into the GPU: while one prepares a page on the CPU
(image, crops, layout), another can be reading on the GPU, so the GPU waits less. Untested on a GPU.
"""
from __future__ import annotations

import argparse
import os
import queue
import threading
import traceback
from typing import TextIO

from .protocol import Channel, claim_stdin


def read_commands(stdin: TextIO, commands: queue.Queue) -> None:
    import json

    for line in stdin:
        if line.strip():
            commands.put(json.loads(line))
    # The manager has gone away, even if it was killed. Don't outlive it, and take the page
    # workers (Pages at once) along: they would otherwise keep their models loaded.
    from multiprocessing import active_children

    for child in active_children():
        child.kill()
    os._exit(0)


def main() -> None:
    channel = Channel()
    commands: queue.Queue = queue.Queue()
    threading.Thread(target=read_commands, args=(claim_stdin(), commands), daemon=True).start()

    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=1)
    workers = max(1, parser.parse_args().workers)

    from bokuno import Bokuno

    # NVIDIA GPU when the env has the CUDA build and the GPU works, else the CPU.
    engine = Bokuno(device="auto")
    device = engine.ocr.device  # loads the models, to learn the device
    if workers > 1:
        # The worker processes load their own. Given the device found here, so a worker that can't
        # use the GPU fails instead of quietly reading on the CPU.
        engine = Bokuno(device=device, workers=workers)
    channel.event("ready", device=device)

    from . import pages

    current: dict = {}
    pages.point_bokuno(lambda _folder: current["pages"])
    while True:
        command = commands.get()
        path = command["path"]
        current["pages"] = command["pages"]
        try:
            engine.process_volume(
                path,
                html=True,
                progress=lambda done, total: channel.event("page", path=path, done=done, total=total),
            )
            channel.event("done", path=path)
        except Exception as e:
            traceback.print_exc()
            channel.event("failed", path=path, error=f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
