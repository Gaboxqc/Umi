"""T3 PC check: close, switch, minimize all, close all (Windows only, no model needed).

    python tools\\pc\\windows_check.py                     # list the windows and what "all" would touch; changes nothing
    python tools\\pc\\windows_check.py --switch Brave
    python tools\\pc\\windows_check.py --close Brave
    python tools\\pc\\windows_check.py --minimize-all
    python tools\\pc\\windows_check.py --close-all          # really closes your windows (save your work first)

The code is the core's own (backend/umi/pc.py), so what this does is what she does when you ask her.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path, PureWindowsPath

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from umi.apps import AppIndex, load_start_apps  # noqa: E402
from umi.pc import PC, WindowsDesktop, kept_by_all  # noqa: E402


def main() -> int:
    if sys.platform != "win32":
        print("This check runs only on Windows.")
        return 2
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--switch", help="bring this app to the front (or open it)")
    ap.add_argument("--close", help="close this app's windows")
    ap.add_argument("--minimize-all", action="store_true", help="minimize every app window")
    ap.add_argument("--close-all", action="store_true", help="close every app window (not hers, not terminals)")
    args = ap.parse_args()

    desktop = WindowsDesktop()
    own = desktop.own_pids()
    print(f"This process and its parents: {sorted(own)}")
    print("\nWindows (Alt+Tab list); 'keep' = never touched by minimize all / close all:")
    for win in desktop.windows():
        mark = "keep" if kept_by_all(win, own) else "    "
        print(f"  {mark}  {PureWindowsPath(win.exe).name:28} pid {win.pid:<6} {win.cls:24} {win.title[:60]!r}")

    pc = PC(AppIndex(load_start_apps), desktop)
    if args.switch:
        print(f"\nswitch {args.switch!r} -> {pc.switch(args.switch)}")
    if args.close:
        print(f"\nclose {args.close!r} -> {pc.close(args.close)}")
    if args.minimize_all:
        print(f"\nminimize_all -> {pc.minimize_all()}")
    if args.close_all:
        print(f"\nclose_all -> {pc.close_all()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
