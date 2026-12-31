"""First start on another PC: install her libraries (backend/requirements-lock.txt) with pip, telling the setup window
how much has arrived. Run by setup.ps1 with the new venv's Python.

    backend\\.venv\\Scripts\\python.exe setup\\install_libraries.py
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

import window

SETUP = Path(__file__).resolve().parent
PIP = [sys.executable, "-m", "pip", "install", "--no-deps", "--retries", "10", "--timeout", "60",
       "--extra-index-url", "https://download.pytorch.org/whl/cu128",
       "-r", str(SETUP.parent / "backend" / "requirements-lock.txt")]
UNITS = {"bytes": 1, "kB": 1e3, "MB": 1e6, "GB": 1e9}
FILE = re.compile(r"\s*(?:Downloading|Using cached) (\S+)(?: \(([\d.]+) (bytes|kB|MB|GB)\))?")
PROGRESS = re.compile(r"\s*Progress (\d+) of (\d+)")


def follow(lines: Iterable[str], meter: window.Meter) -> str:
    """Reads pip's output (--progress-bar raw) to the end. Returns its last error, if any."""
    before = size = 0.0                                 # bytes of the files before this one, and of this one
    error = ""
    for line in lines:
        if got := PROGRESS.match(line):
            size = float(got[2]) or size
            meter.show(before + float(got[1]))
            continue                                    # four a second: not for the log
        print(line.rstrip(), flush=True)
        if file := FILE.match(line):
            before, size = before + size, float(file[2] or 0) * UNITS[file[3] or "bytes"]
            meter.show(before, file[1].rsplit("/", 1)[-1].split("-")[0])
        elif line.startswith("Installing collected packages"):
            window.tell("busy", text="Unpacking her libraries. This takes a few minutes")
        elif line.startswith("ERROR:"):
            error = line.removeprefix("ERROR:").strip()
    return error


def main() -> int:
    if not window.ON:
        return subprocess.call(PIP)
    pins = json.loads((SETUP / "downloads.json").read_text(encoding="utf-8"))
    window.tell("busy", text="Asking for the list of libraries")
    pip = subprocess.Popen([*PIP, "--progress-bar", "raw"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, encoding="utf-8", errors="replace")
    assert pip.stdout is not None
    error = follow(pip.stdout, window.Meter(pins["libraries"]["bytes"]))
    if code := pip.wait():
        window.tell("why", text=f"Her libraries didn't install. Check the internet and try again. ({error or f'code {code}'})")
    return code


if __name__ == "__main__":
    sys.exit(main())
