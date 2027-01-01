"""What the setup tells its window (frontend/src-tauri/src/setup.rs reads it, frontend/src/Setup.tsx shows it): one
line per event, "@umi " and a JSON object. Without the window (setup.ps1 run by hand in a console) nothing is told.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time

ON = os.environ.get("UMI_SETUP_WINDOW") == "1"


def tell(kind: str, **fields) -> None:
    if ON:
        print("@umi " + json.dumps({"t": kind, **fields}), flush=True)      # ASCII: the pipe's code page can't break it


def fail(why: str) -> SystemExit:
    """The reason to show, for ``raise fail(...)``."""
    tell("why", text=why)
    return SystemExit(why)


class Meter:
    """Bytes downloaded out of a total, told at most four times a second and never going back."""

    def __init__(self, total: int, every_s: float = 0.25) -> None:
        self.total, self.every_s = total, every_s
        self.what, self.top, self.last = "", 0, 0.0
        self.lock = threading.Lock()                    # Hugging Face downloads several files at once

    def show(self, done: float, what: str | None = None) -> None:
        with self.lock:
            new = what is not None and what != self.what
            self.what = self.what if what is None else what
            self.top = max(self.top, min(int(done), self.total))
            now = time.monotonic()
            if new or self.top == self.total or now - self.last >= self.every_s:
                self.last = now
                tell("bytes", done=self.top, total=self.total, what=self.what)
                if not ON and sys.stdout.isatty():      # by hand, in a console
                    print(f"\r    {100 * self.top // max(self.total, 1)}% ", end="", flush=True)
