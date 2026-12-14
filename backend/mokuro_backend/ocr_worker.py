"""OCR worker process: loads torch and the models, then runs one volume at a time.

Commands arrive as JSON lines on stdin and events leave on the protocol channel.
Cancelling is done by killing this process and the helper processes the mokuro fork starts
(processes.kill_tree). That is safe because finished pages are already saved in the fork's
_ocr_cpt cache, and a half-written page is simply redone.
"""
from __future__ import annotations

import os
import queue
import threading
import traceback
from pathlib import Path
from typing import TextIO

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

from .protocol import Channel, claim_stdin


def read_commands(stdin: TextIO, commands: queue.Queue) -> None:
    import json

    for line in stdin:
        if line.strip():
            commands.put(json.loads(line))
    # The manager has gone away, even if it was killed. Don't outlive it, and take the fork's
    # helper processes along: os._exit skips the exit handlers that would stop them.
    from multiprocessing import active_children

    for child in active_children():
        child.kill()
    os._exit(0)


def main() -> None:
    channel = Channel()
    commands: queue.Queue = queue.Queue()
    threading.Thread(target=read_commands, args=(claim_stdin(), commands), daemon=True).start()

    import torch
    from mokuro.cache import cache
    from mokuro.legacy.overlay_generator import generate_legacy_html
    from mokuro.volume import VolumeCollection

    from .layout import MACOS
    from .models import DETECTOR_DIR
    from .ocr_engine import ProgressGenerator

    cache.root = DETECTOR_DIR

    # On a Mac, the fork would pick the GPU (MPS) by itself. Others reported crashes there, so it is opt-in.
    use_mps = MACOS and os.environ.get("MOKUROMANAGER_MPS") == "1" and torch.backends.mps.is_available()
    device = "cuda" if torch.cuda.is_available() else "mps" if use_mps else "cpu"
    channel.event("ready", device=device)

    current: dict = {}
    from . import pages

    pages.point_mokuro(lambda _folder: current["pages"])
    generator = ProgressGenerator(
        force_cpu=MACOS and not use_mps,
        on_status=lambda status: channel.event("status", path=current["path"], status=status),
        on_page=lambda done, total: channel.event("page", path=current["path"], done=done, total=total),
    )

    while True:
        command = commands.get()
        path = command["path"]
        current["path"], current["pages"] = path, command["pages"]
        try:
            collection = VolumeCollection()
            collection.add_path_in(Path(path))
            for title in collection.titles.values():
                title.set_uuid()
            volume = next(iter(collection))
            generator.process_volume(volume)
            channel.event("status", path=path, status="rendering")
            generate_legacy_html(volume, as_one_file=True)
            channel.event("done", path=path)
        except Exception as e:
            traceback.print_exc()
            channel.event("failed", path=path, error=f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
