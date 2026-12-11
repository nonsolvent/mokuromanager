"""Newline-delimited JSON over a private copy of stdout.

Libraries used here print to stdout, and child processes such as a browser
inherit it. Either would corrupt the protocol or hold the pipe open, so the
real stdout is duplicated for our own use and fd 1 is pointed at stderr.
"""
from __future__ import annotations

import json
import os
import sys
import threading
from typing import Any


class Channel:
    def __init__(self) -> None:
        sys.stdout.flush()
        self._out = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
        os.dup2(2, 1)
        self._lock = threading.Lock()

    def send(self, message: dict[str, Any]) -> None:
        line = json.dumps(message, ensure_ascii=False)
        with self._lock:
            self._out.write(line + "\n")
            self._out.flush()

    def event(self, event_name: str, /, **data: Any) -> None:
        self.send({"event": event_name, "data": data})
