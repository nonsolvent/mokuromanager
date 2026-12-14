"""Runs on the Colab machine, next to a copy of protocol.py. The mokuro fork comes with the packages.

Reads every image in a folder and sends each finished page back as a JSON line,
so the app can save it straight away. It is never imported by the app itself.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path

from protocol import Channel


def send_heartbeats(channel: Channel) -> None:
    while True:
        channel.event("alive")
        time.sleep(5)


def relay_output(channel: Channel, pipe: int) -> None:
    """Send what libraries print, such as model download progress, to the app's log."""
    last_progress = 0.0
    with os.fdopen(pipe, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if "%|" in line:  # a progress bar redraws many times a second
                if time.monotonic() - last_progress < 2:
                    continue
                last_progress = time.monotonic()
            if line.strip():
                channel.event("log", text=line.strip())


def main(work=None) -> None:
    """work(channel) does the OCR; colab_fast_worker passes its own."""
    read_end, write_end = os.pipe()
    os.dup2(write_end, 2)
    channel = Channel()  # also points stdout at the pipe
    threading.Thread(target=relay_output, args=(channel, read_end), daemon=True).start()
    threading.Thread(target=send_heartbeats, args=(channel,), daemon=True).start()
    try:
        (work or run)(channel)
    except Exception as e:
        channel.event("log", text=traceback.format_exc())
        channel.event("failed", error=f"{type(e).__name__}: {e}")


def run(channel: Channel) -> None:
    import torch

    if not torch.cuda.is_available():
        channel.event("failed", error="Colab gave us a machine without a working GPU")
        return

    from mokuro.manga_page_ocr import MangaPageOcr
    from mokuro.utils import InvalidImage, NumpyEncoder

    ocr = MangaPageOcr()
    channel.event("ready")
    for path in sorted(Path(sys.argv[1]).iterdir()):
        try:
            result = ocr(path)
        except InvalidImage as e:
            channel.event("invalid", page=path.stem, error=str(e))
            return
        # The same text mokuro.utils.dump_json would write, stamped with the model like the fork's own pages.
        channel.event("page", page=path.stem, text=json.dumps(result, ensure_ascii=False, cls=NumpyEncoder))
    channel.event("done")


if __name__ == "__main__":
    main()
