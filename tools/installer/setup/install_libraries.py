"""First start on another PC: install her libraries (backend/requirements-lock.txt) with pip, telling the setup window
how much has arrived. Run by setup.ps1 with the new venv's Python.

    backend\\.venv\\Scripts\\python.exe setup\\install_libraries.py downloads\\torch-...whl ...
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

import window

SETUP = Path(__file__).resolve().parent
LOCK = SETUP.parent / "backend" / "requirements-lock.txt"
PIP = [sys.executable, "-m", "pip", "install", "--no-deps", "--retries", "10", "--timeout", "60",
       "--extra-index-url", "https://download.pytorch.org/whl/cu128", "-r"]
UNITS = {"bytes": 1, "kB": 1e3, "MB": 1e6, "GB": 1e9}
FILE = re.compile(r"\s*(?:Downloading|Using cached) (\S+)(?: \(([\d.]+) (bytes|kB|MB|GB)\))?")
PROGRESS = re.compile(r"\s*Progress (\d+) of (\d+)")


def with_wheels(lock: str, wheels: list[Path]) -> str:
    """The list, with the libraries whose file is already here taken from it: pip can't continue a half download, so
    setup.ps1 gets the big ones first."""
    here = {wheel.name.split("-")[0].replace("_", "-"): wheel.resolve().as_uri() for wheel in wheels}
    lines = [f"{name} @ {here[name]}" if (name := line.split("==")[0]) in here else line for line in lock.splitlines()]
    return "\n".join(lines) + "\n"


def follow(lines: Iterable[str], meter: window.Meter, before: float = 0.0) -> str:
    """Reads pip's output (--progress-bar raw) to the end. ``before``: bytes that came before pip. Returns its last
    error, if any."""
    size = 0.0                                         # bytes of the files before this one, and of this one
    error = ""
    for line in lines:
        if got := PROGRESS.match(line):
            size = float(got[2]) or size
            meter.show(before + float(got[1]))
            continue                                    # four a second: not for the log
        print(line.rstrip(), flush=True)
        file = FILE.match(line)
        if file and not file[1].endswith(".metadata"):  # those are a few kB each, read before the real downloads
            before, size = before + size, float(file[2] or 0) * UNITS[file[3] or "bytes"]
            meter.show(before, file[1].rsplit("/", 1)[-1].split("-")[0])
        elif line.startswith("Installing collected packages"):
            window.tell("busy", text="Unpacking her libraries. This takes a few minutes")
        elif line.startswith("ERROR:"):
            error = line.removeprefix("ERROR:").strip()
    return error


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("wheels", type=Path, nargs="*", help="the files setup.ps1 already downloaded")
    wheels = ap.parse_args().wheels
    wanted = SETUP.parent / "downloads" / "requirements.txt"
    wanted.write_text(with_wheels(LOCK.read_text(encoding="utf-8"), wheels), encoding="utf-8")
    if not window.ON:
        return subprocess.call([*PIP, str(wanted)])
    pins = json.loads((SETUP / "downloads.json").read_text(encoding="utf-8"))
    window.tell("busy", text="Reading the list of libraries")
    pip = subprocess.Popen([*PIP, str(wanted), "--progress-bar", "raw"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, encoding="utf-8", errors="replace")
    assert pip.stdout is not None
    error = follow(pip.stdout, window.Meter(pins["libraries"]["bytes"]), sum(wheel["bytes"] for wheel in pins["wheels"]))
    if code := pip.wait():
        window.tell("why", text=f"Her libraries didn't install. Check the internet and try again. ({error or f'code {code}'})")
    return code


if __name__ == "__main__":
    sys.exit(main())
