"""Stage B check (task B3): Umi speaks a Stage A transcript, sentence by sentence, with emotion.

Uses the production voice engine (backend/umi/engines/tts.py): each segment of each reply is spoken
with its emotion's reference clip, and the whole conversation is also written as one file with the
pauses between sentences, so it can be listened to in one go.

Usage (PowerShell, venv active; run with llama-server loaded for real numbers):
    python tools\\stage_b\\speak_transcript.py --out $env:TEMP\\umi_transcript
    python tools\\stage_b\\speak_transcript.py --raw tools\\stage_a\\results\\<run>\\raw.jsonl --scenario feelings --out ...
    python tools\\stage_b\\speak_transcript.py --reply '[happy]"¡Hola!" [teasing]"¿Me extrañaste?"' --out ...

Needs the voice libraries (backend/requirements-voice.txt) and the reference clips in voice/refs.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))

from umi.engines.tts import AudioClip, QwenTTS, pause_after_ms  # noqa: E402
from umi.language import detect_lang  # noqa: E402
from umi.reply_parser import parse_reply  # noqa: E402
from umi.settings import Settings  # noqa: E402

# A short Stage A-style exchange in both languages (replies as the 9B writes them).
SAMPLE = [
    ("en", '[happy]"Hey, you\'re back!" [teasing]"Did you finally finish that homework, or are you hiding from it?"'),
    ("en", '[sad]"Oh no, that sounds really rough." [affectionate]"Come here, tell me what happened, okay?"'),
    ("es", '[excited]"¡No puede ser, ganaste la partida!" [flustered]"B-bueno, yo sabía que podías, ¿eh?"'),
    ("es", '[worried]"¿Ya comiste algo hoy?" [annoyed]"Hmph, no me digas que otra vez solo café."'),
]


def load_replies(args) -> list[tuple[str, str]]:
    if args.reply:
        lang = detect_lang(args.reply)
        return [(lang if lang in ("es", "en") else "en", args.reply)]
    if args.raw:
        rows = [json.loads(line) for line in Path(args.raw).read_text(encoding="utf-8").splitlines() if line]
        rows = [r for r in rows if (not args.scenario or r["scenario"] == args.scenario) and r["run"] == args.run]
        return [(r["lang"] if r["lang"] in ("es", "en") else detect_lang(r["raw"]), r["raw"])
                for r in rows][: args.limit]
    return SAMPLE


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--reply", default=None, help="one reply in the reply format")
    ap.add_argument("--raw", default=None, help="a persona-test raw.jsonl")
    ap.add_argument("--scenario", default=None)
    ap.add_argument("--run", type=int, default=1)
    ap.add_argument("--limit", type=int, default=8, help="replies to speak from --raw")
    ap.add_argument("--settings", default=None)
    args = ap.parse_args()

    settings = Settings.load(args.settings)
    tts = QwenTTS(settings.tts)
    t0 = time.perf_counter()
    tts.load()
    print(f"Voice loaded in {time.perf_counter() - t0:.1f} s (per-emotion clips: {settings.tts.per_emotion})")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    whole: list[AudioClip] = []
    firsts, speeds = [], []
    n = 0
    for lang, raw in load_replies(args):
        for seg in parse_reply(raw).all_segments:
            t0 = time.perf_counter()
            first, chunks = None, []
            for chunk in tts.stream(seg.text, seg.emotion, lang):
                if first is None:
                    first = time.perf_counter() - t0
                chunks.append(chunk)
            took = time.perf_counter() - t0
            clip = AudioClip.join(chunks)
            name = f"{n:02d}_{lang}_{seg.emotion}.wav"
            (out / name).write_bytes(clip.wav_bytes())
            seconds = clip.duration_ms / 1000
            if first is not None:
                firsts.append(first)
                speeds.append(seconds / took if took else 0)
            print(f"  {name}: [{seg.emotion}] {seg.text}\n      first audio {first or 0:.2f} s · "
                  f"{seconds:.1f} s in {took:.2f} s")
            whole.append(clip)
            pause = pause_after_ms(seg.emotion)
            whole.append(AudioClip(b"\0\0" * (clip.sample_rate * pause // 1000), clip.sample_rate))
            n += 1
    if whole:
        (out / "all.wav").write_bytes(AudioClip.join(whole).wav_bytes())
    if firsts:
        print(f"\n{n} sentences · first audio median {statistics.median(firsts):.2f} s "
              f"(max {max(firsts):.2f} s) · speed median {statistics.median(speeds):.1f}x real time")
    print(f"Listen to {out} (all.wav is the whole conversation).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
