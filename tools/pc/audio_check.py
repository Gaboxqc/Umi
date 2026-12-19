"""T5 PC check: the volume and the mic, with the core's own calls (Windows only, no model needed).

    python tools\\pc\\audio_check.py                 # volume: up, down, to 30, then back to where it was
    python tools\\pc\\audio_check.py --mute 10       # mutes the mic for 10 s, then unmutes it

The calls are the core's own (backend/umi/audio.py, pycaw). Watch the volume flyout or the mixer, and the
mic's mute in Settings > System > Sound > Input. By voice: "Umi, sube el volumen", "volumen a 30",
"silencia mi micrófono por 2 minutos".
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from umi.audio import Audio, WindowsEndpoints  # noqa: E402


def main() -> int:
    if sys.platform != "win32":
        print("This check runs only on Windows.")
        return 2
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mute", type=float, metavar="SECONDS", help="mute the mic for this long, then unmute it")
    args = ap.parse_args()
    audio = Audio(WindowsEndpoints())

    if args.mute:
        print(f"Muting the mic for {args.mute:g} s ...")
        if not audio.mute_mic(True):
            print("FAILED: Windows refused to mute the mic (or there is no mic).")
            return 1
        time.sleep(args.mute)
        ok = audio.mute_mic(False)
        print("Unmuted: OK" if ok else "FAILED: the mic is still muted. Unmute it in Settings > Sound > Input.")
        return 0 if ok else 1

    start = audio.volume("up")
    if start is None:
        print("FAILED: Windows refused to read the volume.")
        return 1
    print(f"up:    {start.before}% -> {start.now}%")
    time.sleep(1.5)
    for how in ("down", "30"):
        level = audio.volume(how)
        print(f"{how + ':':6} {level.before}% -> {level.now}%" if level else f"{how}: FAILED")
        time.sleep(1.5)
    back = audio.volume(str(start.before))
    print(f"back:  {back.now}%" if back else "back: FAILED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
