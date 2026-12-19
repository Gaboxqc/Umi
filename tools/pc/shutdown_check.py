"""T4 PC check: the shutdown countdown and its cancel (Windows only, no model needed).

    python tools\\pc\\shutdown_check.py            # starts the 30 s countdown, cancels it after 5 s (the PC stays on)
    python tools\\pc\\shutdown_check.py --real     # starts it and leaves it: the PC turns off in 30 s (save your work)

The calls are the core's own (backend/umi/pc.py): ``shutdown.exe /s /t 30``, then ``shutdown.exe /a``.
By voice: "Umi, apaga la compu" → she asks → "sí" → the countdown → "Umi, cancela".
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from umi.apps import AppIndex  # noqa: E402
from umi.confirm import SHUTDOWN_S  # noqa: E402
from umi.pc import PC, WindowsDesktop  # noqa: E402


def main() -> int:
    if sys.platform != "win32":
        print("This check runs only on Windows.")
        return 2
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--real", action="store_true", help="don't cancel: the PC really turns off")
    args = ap.parse_args()

    pc = PC(AppIndex(lambda: []), WindowsDesktop())
    print(f"Starting the {SHUTDOWN_S} s shutdown countdown ...")
    if not pc.shutdown(SHUTDOWN_S):
        print("FAILED: Windows refused the shutdown (see the log above).")
        return 1
    if args.real:
        print(f"The PC turns off in {SHUTDOWN_S} s. To stop it: shutdown /a")
        return 0
    time.sleep(5)
    ok = pc.abort_shutdown()
    print("Cancelled: the PC stays on." if ok else "FAILED to cancel! Run: shutdown /a")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
