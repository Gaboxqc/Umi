"""Stage B check (task B4): Umi's hearing, the VAD and speech-to-text engines on known clips.

``make`` writes test clips with known words and known gaps: Umi's own voice (the TTS engine) says
user-style lines in Spanish and English, with silence placed so that the speech start, pause and
end events have a right answer. ``run`` streams each clip through the VAD in 20 ms frames, the way
the WebSocket will, transcribes every utterance and checks the events, the text and the language.

Usage (PowerShell, venv active; llama-server can stay off, this needs only the voice and Whisper):
    python tools\\stage_b\\hearing_check.py make --out voice\\samples\\hearing
    python tools\\stage_b\\hearing_check.py run --clips voice\\samples\\hearing
    python tools\\stage_b\\hearing_check.py run --wav my_clip.wav --text "Hola Umi" --lang es
    python tools\\stage_b\\hearing_check.py run --wav voice\\samples\\mine\\*.m4a

A recording named es_*.m4a / en_*.m4a is checked as that language; a .txt with the same name holds
what it says (without one, the script just prints what it heard).

``--wav`` takes your own recordings (WAV at any sample rate, or .m4a/.mp3 from Voice Recorder). Don't commit clips of your voice;
voice/samples/ is gitignored.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
import wave
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))

from umi.engines.parakeet import load_hearing  # noqa: E402
from umi.engines.stt import SAMPLE_RATE, pcm16_to_float  # noqa: E402
from umi.engines.vad import FRAME_BYTES, SPEECH_END, SPEECH_PAUSE, SileroVAD  # noqa: E402
from umi.settings import Settings  # noqa: E402

LINES = {
    "es_greet": ("es", "Hola Umi, ¿cómo estás hoy?"),
    "es_win": ("es", "Hoy gané tres partidas seguidas y estoy muy contento."),
    "es_milk": ("es", "¿Me recuerdas comprar leche mañana?"),
    "es_short": ("es", "Hola, Umi."),
    "en_greet": ("en", "Hey Umi, how was your day?"),
    "en_project": ("en", "I finally finished the project I was working on."),
    "en_mom": ("en", "Can you remind me to call my mom tonight?"),
    "en_short": ("en", "Good night."),
}

# Clips: lists of line ids and gaps (seconds of silence) between them.
CLIPS = {
    "es_single": ["es_win"],
    "en_single": ["en_project"],
    "es_short": ["es_short"],
    "en_short": ["en_short"],
    "es_short_pause": ["es_greet", 0.65, "es_milk"],      # one utterance with a pause in it
    "en_short_pause": ["en_greet", 0.65, "en_mom"],
    "es_long_pause": ["es_greet", 1.6, "es_milk"],        # two utterances
    "en_long_pause": ["en_greet", 1.6, "en_mom"],
    "mixed": ["es_win", 1.6, "en_project"],               # language changes between utterances
}
LEAD_S, TRAIL_S = 0.6, 1.5
START_TOLERANCE_MS = 150


def to_16k(clip) -> np.ndarray:
    return pcm16_to_float(clip.pcm16, clip.sample_rate)


def speech_span(audio: np.ndarray) -> tuple[int, int]:
    """First and last sample of the take's speech: 20 ms windows louder than quiet (RMS 0.01),
    grouped into runs that allow 150 ms dips; runs shorter than 100 ms at either end are clicks
    or tails, not words (one es take had a 64 ms blip 300 ms after its last word)."""
    win = SAMPLE_RATE // 50
    n = len(audio) // win
    rms = np.sqrt(np.mean(audio[: n * win].reshape(n, win) ** 2, axis=1))
    loud = np.flatnonzero(rms > 0.01)
    if not len(loud):
        return 0, len(audio)
    runs, first, last = [], loud[0], loud[0]
    for i in loud[1:]:
        if (i - last) * 20 > 150:
            runs.append((first, last))
            first = i
        last = i
    runs.append((first, last))
    words = [r for r in runs if (r[1] - r[0] + 1) * 20 >= 100] or runs
    return int(words[0][0] * win), int((words[-1][1] + 1) * win)


def trim(audio: np.ndarray, pad_ms: int = 40) -> np.ndarray:
    """The take without its leading and trailing silence, so the gaps placed between takes are the
    real pauses."""
    a, b = speech_span(audio)
    pad = SAMPLE_RATE * pad_ms // 1000
    return audio[max(0, a - pad): b + pad]


def make(args) -> int:
    from umi.engines.tts import QwenTTS

    settings = Settings.load(args.settings)
    tts = QwenTTS(settings.tts)
    t0 = time.perf_counter()
    tts.load()
    print(f"Voice loaded in {time.perf_counter() - t0:.1f} s")
    spoken = {}
    for key, (lang, text) in LINES.items():
        spoken[key] = trim(to_16k(tts.synthesize(text, "neutral", lang)))
        print(f"  {key}: {text} ({len(spoken[key]) / SAMPLE_RATE:.1f} s)")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(0)
    manifest = {}
    for name, parts in CLIPS.items():
        audio = [np.zeros(int(LEAD_S * SAMPLE_RATE), np.float32)]
        utterances, pos = [], len(audio[0])
        for part in parts:
            if isinstance(part, float):
                audio.append(np.zeros(int(part * SAMPLE_RATE), np.float32))
                pos += len(audio[-1])
                if part * 1000 < settings.turns.commit_pause_ms:
                    utterances[-1]["pauses"] += 1
                    utterances[-1]["merge_next"] = True
                continue
            lang, text = LINES[part]
            a, b = speech_span(spoken[part])
            if utterances and utterances[-1].pop("merge_next", False):
                u = utterances[-1]
                u["text"] += " " + text
                u["end_ms"] = round(1000 * (pos + b) / SAMPLE_RATE)
            else:
                utterances.append({"lang": lang, "text": text, "pauses": 0,
                                   "start_ms": round(1000 * (pos + a) / SAMPLE_RATE),
                                   "end_ms": round(1000 * (pos + b) / SAMPLE_RATE)})
            audio.append(spoken[part])
            pos += len(spoken[part])
        audio.append(np.zeros(int(TRAIL_S * SAMPLE_RATE), np.float32))
        write_wav(out / f"{name}.wav", np.concatenate(audio))
        manifest[name] = {"wav": f"{name}.wav", "utterances": utterances}
    # Quiet room noise: no speech at all.
    write_wav(out / "noise.wav", (0.003 * rng.standard_normal(3 * SAMPLE_RATE)).astype(np.float32))
    manifest["noise"] = {"wav": "noise.wav", "utterances": []}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(manifest)} clips in {out}")
    return 0


def write_wav(path: Path, audio: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())


def read_wav(path: Path) -> bytes:
    """Any WAV → 16 kHz mono PCM16. Other formats (a phone or Voice Recorder .m4a) go through
    faster-whisper's decoder."""
    if path.suffix.lower() != ".wav":
        from faster_whisper import decode_audio

        return (np.clip(decode_audio(str(path), sampling_rate=SAMPLE_RATE), -1, 1) * 32767).astype("<i2").tobytes()
    with wave.open(str(path)) as w:
        ch, sw, sr, raw = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.readframes(w.getnframes())
    if sw != 2:
        raise SystemExit(f"{path}: need 16-bit PCM, got {8 * sw}-bit")
    a = np.frombuffer(raw, "<i2")
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1).astype("<i2")
    return (pcm16_to_float(a.tobytes(), sr) * 32767).astype("<i2").tobytes()


def words(text: str) -> list[str]:
    return re.findall(r"[a-záéíóúüñ0-9']+", text.lower())


def word_accuracy(ref: str, hyp: str) -> float:
    r, h = words(ref), words(hyp)
    if not r:
        return 1.0 if not h else 0.0
    d = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        prev, d[0] = d[0], i
        for j, hw in enumerate(h, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (rw != hw))
    return max(0.0, 1 - d[-1] / len(r))


def vram_used_mib() -> int | None:
    import subprocess

    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
        return int(out.strip().splitlines()[0])
    except Exception:
        return None


def run(args) -> int:
    settings = Settings.load(args.settings)
    if args.model:
        settings.stt.model = args.model
    clips: dict[str, dict] = {}
    base = Path(args.clips) if args.clips else Path(".")
    if args.clips:
        clips = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    import glob

    paths = [Path(p) for pattern in args.wav or [] for p in (sorted(glob.glob(pattern)) or [pattern])]
    for wav in paths:   # PowerShell doesn't expand *.m4a, so the script does
        text = args.text
        if text is None and wav.with_suffix(".txt").exists():      # what the clip says, if written down
            text = wav.with_suffix(".txt").read_text(encoding="utf-8").strip()
        lang = wav.stem[:2] if wav.stem[:2] in ("es", "en") else args.lang
        utts = [{"lang": lang, "text": text}] if text else None
        clips[wav.stem] = {"wav": str(wav.resolve()), "utterances": utts}
    if not clips:
        raise SystemExit("Nothing to check: pass --clips (from `make`) or --wav")

    before = vram_used_mib()
    t0 = time.perf_counter()
    stt, _ = load_hearing(settings.stt)
    after = vram_used_mib()
    vram = f", +{after - before} MiB VRAM" if before is not None and after is not None else ""
    print(f"{type(stt).__name__} (and Whisper {settings.stt.model}, {settings.stt.compute_type}) loaded and warm in "
          f"{time.perf_counter() - t0:.1f} s{vram}")
    turns = settings.turns
    print(f"Pauses: speculative {turns.speculative_pause_ms} ms, commit {turns.commit_pause_ms} ms\n")

    failures, stt_times, frame_costs = [], [], []
    for name, clip in clips.items():
        pcm = read_wav(base / clip["wav"])
        vad = SileroVAD(settings.vad, speculative_pause_ms=turns.speculative_pause_ms,
                        commit_pause_ms=turns.commit_pause_ms)
        vad.load()
        events, heard = [], []
        for i in range(0, len(pcm), FRAME_BYTES):
            t = time.perf_counter()
            event = vad.process(pcm[i:i + FRAME_BYTES])
            frame_costs.append(time.perf_counter() - t)
            if event is None:
                continue
            events.append(event)
            if event.kind in (SPEECH_PAUSE, SPEECH_END):
                t = time.perf_counter()
                tr = stt.transcribe(event.audio)
                took = time.perf_counter() - t
                stt_times.append(took)
                if event.kind == SPEECH_END:
                    heard.append((event, tr, took))
        print(f"{name} ({len(pcm) / 2 / SAMPLE_RATE:.1f} s)")
        for e in events:
            extra = " (resumed)" if e.resumed else " (forced)" if e.forced else ""
            print(f"  {e.at_ms:6d} ms  {e.kind}{extra}")
        expected = clip["utterances"]
        for k, (e, tr, took) in enumerate(heard):
            want = expected[k] if expected and k < len(expected) else None
            acc = word_accuracy(want["text"], tr.text) if want else None
            line = f"  heard [{tr.lang} p={tr.lang_probability:.2f}] {tr.text!r} in {took:.2f} s"
            if want:
                line += f" · words {acc:.0%}"
            print(line)
            if not want:
                continue
            problems = []
            if tr.lang != want["lang"]:
                problems.append(f"language {tr.lang}, want {want['lang']}")
            if acc < args.min_accuracy:
                problems.append(f"text {tr.text!r}, want {want['text']!r}")
            if "start_ms" in want:
                if abs(e.start_ms - want["start_ms"]) > START_TOLERANCE_MS:
                    problems.append(f"speech start {e.start_ms} ms, want ~{want['start_ms']}")
                late = e.at_ms - want["end_ms"]
                if not turns.commit_pause_ms - START_TOLERANCE_MS <= late <= turns.commit_pause_ms + START_TOLERANCE_MS:
                    problems.append(f"speech end {late} ms after the words, want ~{turns.commit_pause_ms}")
                pauses = sum(1 for x in events if x.kind == SPEECH_PAUSE and x.start_ms == e.start_ms)
                if pauses != want["pauses"] + 1:
                    problems.append(f"{pauses} pauses, want {want['pauses'] + 1}")
            failures += [f"{name}: {p}" for p in problems]
        if expected is not None and len(heard) != len(expected):
            failures.append(f"{name}: {len(heard)} utterances, want {len(expected)}")
        print()

    if stt_times:
        print(f"Speech-to-text: median {statistics.median(stt_times):.2f} s, max {max(stt_times):.2f} s "
              f"per utterance ({len(stt_times)} calls)")
    if frame_costs:
        print(f"VAD on the CPU: {1000 * statistics.mean(frame_costs):.2f} ms per 20 ms frame on average")
    if failures:
        print(f"\nFAIL ({len(failures)}):")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("\nPASS: every utterance came back with the right words, language and events.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make", help="write the test clips in Umi's voice")
    m.add_argument("--out", default=str(REPO / "voice" / "samples" / "hearing"))
    m.add_argument("--settings", default=None)
    r = sub.add_parser("run", help="VAD + speech-to-text on the clips")
    r.add_argument("--clips", default=None, help="folder written by make")
    r.add_argument("--wav", nargs="*", help="your own recordings")
    r.add_argument("--text", default=None, help="what the --wav clip says (one utterance)")
    r.add_argument("--lang", default="es", choices=["es", "en"])
    r.add_argument("--model", default=None, help="Whisper model, overriding settings (small, large-v3-turbo)")
    r.add_argument("--min-accuracy", type=float, default=0.8)
    r.add_argument("--settings", default=None)
    args = ap.parse_args()
    return make(args) if args.cmd == "make" else run(args)


if __name__ == "__main__":
    sys.exit(main())
