"""T7 PC check: which folders count as game folders, and is a game running now? (Windows, no model needed)

    python tools\\pc\\games_check.py               # the folders found for Steam, Epic, Riot and the Xbox app
    python tools\\pc\\games_check.py --watch       # every 3 s: the game umi-run would pause for (Ctrl+C to stop)

The calls are umi-run's own (backend/umi/games.py). Start a game from each launcher while --watch runs: each
must show up within a few seconds, and "no game" must come back after it closes.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from umi.games import find_places, game_roots, process_paths, running_game  # noqa: E402
from umi.settings import Settings  # noqa: E402


def main() -> int:
    if sys.platform != "win32":
        print("This check runs only on Windows.")
        return 2
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--watch", action="store_true", help="print the running game every 3 s")
    args = ap.parse_args()

    places = find_places()
    roots = game_roots(places, Settings.load().run.game_folders)
    print(f"Steam: {places.steam}  Epic manifests: {places.epic_manifests}  drives: {[str(d) for d in places.drives]}")
    print(f"{len(roots)} game folders:")
    for root in roots:
        print(f"  {root}")
    if not args.watch:
        game = running_game(process_paths(), roots)
        print(f"Running game now: {game or 'none'}")
        return 0
    last = "?"
    try:
        while True:
            game = running_game(process_paths(), roots) or "no game"
            if game != last:
                print(f"{time.strftime('%H:%M:%S')}  {game}")
                last = game
            time.sleep(3)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
