"""Stage E S7 check: does "Umi" wake her, and how often does something else? (requirements S2-S4)

    python tools\\stage_e\\wake_check.py --names umi.m4a --others frases.m4a
    python tools\\stage_e\\wake_check.py --log "2026-12-30 14:00" --minutes 60

--names: one recording of you saying "Umi" 20 times (10 the Spanish way, 10 the English way), with a pause of about
2 s after each. --others: one recording of 10 short sentences WITHOUT her name ("¿qué hora es?", "turn on the
light"...), same pauses. Each is cut by the same VAD and pauses the core uses, and every sound of at most
sleep.wake_max_s goes to Whisper, exactly as while she sleeps (backend/umi/session.py, _on_vad_asleep). Needs the GPU
for Whisper only; the core doesn't have to run. Nothing is run or saved. Pass: 9 of 10 or better per language
(S2, 18/20 overall here), and no wake from --others.

--log: after leaving her asleep in the app for an hour of normal room noise and talk without saying her name, count
the wakes in data\\logs\\core.log in that hour (S3: at most 2). Every "awake (name, heard ...)" line in it is a false
wake.

Whisper's spellings of her name go in backend/umi/wake.py (WAKE_WORDS); a miss here shows what it heard.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))

from umi.settings import Settings  # noqa: E402
from umi.wake import heard_name  # noqa: E402


def sounds(path: Path, settings) -> list[bytes]:
    """The recording cut the way the core cuts the mic: one PCM16 clip per speech_end."""
    import numpy as np
    from faster_whisper import decode_audio
    from umi.engines.stt import SAMPLE_RATE
    from umi.engines.vad import SPEECH_END, SileroVAD

    audio = decode_audio(str(path), sampling_rate=SAMPLE_RATE)
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes() + b"\0" * (SAMPLE_RATE * 2 * 3)
    vad = SileroVAD(settings.vad, speculative_pause_ms=settings.turns.speculative_pause_ms,
                    commit_pause_ms=settings.turns.commit_pause_ms)
    vad.load()
    return [e.audio for e in vad.feed(pcm) if e.kind == SPEECH_END]


def run(path: Path, stt, settings, expect_wake: bool) -> tuple[list[int], int, list[float]]:
    """(wakes in the first 10 sounds and in the rest, sounds, seconds per Whisper call) for one recording."""
    from umi.engines.stt import SAMPLE_RATE

    clips = sounds(path, settings)
    wakes, took = [0, 0], []
    print(f"\n{path.name}: {len(clips)} sounds ({'each should wake her' if expect_wake else 'none should'})")
    for i, clip in enumerate(clips, 1):
        seconds = len(clip) / 2 / SAMPLE_RATE
        if seconds > settings.sleep.wake_max_s:
            print(f"{i:3}. {seconds:4.1f} s  too long: dropped unheard")
            continue
        t0 = time.perf_counter()
        heard = stt.transcribe(clip, SAMPLE_RATE)
        took.append(time.perf_counter() - t0)
        name = heard_name(heard.text)
        wakes[i > 10] += name is not None
        ok = (name is not None) == expect_wake
        print(f"{i:3}. {seconds:4.1f} s  {'ok  ' if ok else 'MISS' if expect_wake else 'FALSE'}  heard {heard.text!r}"
              + (f" → wake ({name})" if name else ""))
    return wakes, len(clips), took


def count_log(since: str, minutes: float) -> int:
    start = datetime.strptime(since, "%Y-%m-%d %H:%M")
    end = start + timedelta(minutes=minutes)
    log = REPO / Settings.load().run.logs_dir / "core.log"
    if not log.is_file():
        print(f"No log at {log}")
        return 2
    stamp = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)")
    wakes, asleep_lines = [], 0
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        m = stamp.match(line)
        if not m:
            continue
        at = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
        if not start <= at < end:
            continue
        if " asleep (" in line:
            asleep_lines += 1
        if " awake (name" in line:
            wakes.append(line)
    print(f"{start:%Y-%m-%d %H:%M} to {end:%H:%M}: {asleep_lines} times asleep, {len(wakes)} wakes by name")
    for line in wakes:
        print("   " + line)
    ok = len(wakes) <= 2
    print(f"S3 (at most 2 false wakes in the hour): {'PASS' if ok else 'FAIL'} (every wake by name counts: don't say \"Umi\" in that hour)")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--names", type=Path, help='a recording of "Umi" said 20 times')
    ap.add_argument("--others", type=Path, help="a recording of 10 sentences without her name")
    ap.add_argument("--log", metavar="'YYYY-MM-DD HH:MM'", help="count wakes in core.log from this time")
    ap.add_argument("--minutes", type=float, default=60)
    args = ap.parse_args()
    if args.log:
        return count_log(args.log, args.minutes)
    if not args.names and not args.others:
        ap.print_help()
        return 2
    from umi.engines.stt import WhisperSTT

    settings = Settings.load()
    stt = WhisperSTT(settings.stt)
    stt.load()
    results, took = [], []
    if args.names:
        wakes, n, t = run(args.names, stt, settings, True)
        took += t
        ok = n == 20 and all(w >= 9 for w in wakes)
        results.append(ok)
        print(f'"Umi" the Spanish way: woke her {wakes[0]} of {min(n, 10)}; the English way: {wakes[1]} of '
              f'{max(n - 10, 0)} ({"PASS" if ok else "FAIL"}: 9 of 10 or better each, S2)')
        if n != 20:
            print(f"   The recording cut into {n} sounds, not 20: leave about 2 s after each name.")
    if args.others:
        wakes, n, t = run(args.others, stt, settings, False)
        took += t
        false, heard = sum(wakes), len(t)
        ok = false == 0 and heard > 0
        results.append(ok)
        print(f"Without her name: {false} false wakes of {heard} heard ({'PASS' if ok else 'FAIL'}"
              + (": nothing short enough reached Whisper)" if heard == 0 else ")"))
    if took:
        took.sort()
        median = took[len(took) // 2]
        pause = settings.turns.commit_pause_ms / 1000
        ok = median + pause <= 1.5
        results.append(ok)
        print(f"Wake time: {pause:.1f} s of silence + Whisper median {median:.2f} s = {pause + median:.2f} s "
              f"({'PASS' if ok else 'FAIL'}: 1.5 s or less, S4)")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
