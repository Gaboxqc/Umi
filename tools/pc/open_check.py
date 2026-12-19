"""T2 PC check: can the core find and open apps from the Start menu? (Windows only, no model needed)

    python tools\\pc\\open_check.py                       # list what the names below find, opens nothing
    python tools\\pc\\open_check.py --launch Steam        # really open (or bring to the front) one app
    python tools\\pc\\open_check.py --names "epic,xbox app,riot,photoshop"

The finding and opening code is the core's own (backend/umi/apps.py, backend/umi/pc.py), so what this
prints is what she will do when you say "Umi, abre <name>".
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from umi.apps import AppIndex, load_start_apps  # noqa: E402
from umi.pc import PC, WindowsDesktop  # noqa: E402

DEFAULT_NAMES = ["Steam", "Brave", "Epic Games Launcher", "epic", "Xbox", "Riot Client", "Stean", "Photoshop"]


def main() -> int:
    if sys.platform != "win32":
        print("This check runs only on Windows.")
        return 2
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--names", help="comma-separated names to look up (default: a fixed list)")
    ap.add_argument("--launch", help="open this app for real (or bring its window to the front)")
    ap.add_argument("--list", action="store_true", help="print every app in the Start menu index")
    args = ap.parse_args()

    started = time.perf_counter()
    index = AppIndex(load_start_apps)
    apps = index.apps()
    print(f"Start menu: {len(apps)} apps, read in {time.perf_counter() - started:.1f} s")
    if args.list:
        for app in sorted(apps, key=lambda a: a.name.lower()):
            print(f"  {app.name}  ->  {app.app_id}")

    names = [n.strip() for n in args.names.split(",")] if args.names else DEFAULT_NAMES
    print("\nWhat each name finds:")
    for name in names:
        found = index.find(name)
        shown = ", ".join(a.name for a in found.apps) or "-"
        print(f"  {name!r:24} {found.kind:8} {shown}")

    if args.launch:
        print(f"\nOpening {args.launch!r} ...")
        result = PC(index, WindowsDesktop()).open(args.launch)
        print(f"  {result.status}  app={result.app!r}  choices={result.choices}  why={result.why!r}")
        if result.status == "opened":
            print("  Run the same command again while it is open: it should say 'switched'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
