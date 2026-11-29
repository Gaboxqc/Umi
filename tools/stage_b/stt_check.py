"""Stage B check (task B0): speech-to-text candidate on the GPU, next to the 9B.

Transcribes WAV files with faster-whisper and reports text, detected language, speed and the
VRAM the model adds (nvidia-smi before and after loading). Also runs the Silero VAD model that
ships with faster-whisper, on the CPU, to show where speech starts and ends.

Setup (PowerShell, venv active). Downloads are allowed: they are models and libraries.
    pip install faster-whisper nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"

Usage, with llama-server already running so the VRAM numbers are real:
    python tools\\stage_b\\stt_check.py clip_es.wav clip_en.wav
    python tools\\stage_b\\stt_check.py clip.wav --model small --compute int8_float16

WAV files: any sample rate, mono or stereo (faster-whisper resamples to 16 kHz).
Don't commit clips of your own voice.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path


def add_cuda_dlls() -> None:
    """On Windows, make the pip-installed cuBLAS / cuDNN DLLs findable by CTranslate2."""
    if os.name != "nt":
        return
    import site
    for root in site.getsitepackages() + [site.getusersitepackages()]:
        nvidia = Path(root) / "nvidia"
        if not nvidia.is_dir():
            continue
        for bin_dir in nvidia.glob("*/bin"):
            os.add_dll_directory(str(bin_dir))
            os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")


def vram_used_mib() -> int | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
        return int(out.strip().splitlines()[0])
    except Exception:
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("wavs", nargs="+")
    ap.add_argument("--model", default="large-v3-turbo")
    ap.add_argument("--compute", default="int8_float16", help="CTranslate2 compute type")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--beam", type=int, default=1, help="beam size (1 = greedy, fastest)")
    args = ap.parse_args()

    add_cuda_dlls()
    from faster_whisper import WhisperModel, decode_audio
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    before = vram_used_mib()
    t0 = time.perf_counter()
    model = WhisperModel(args.model, device=args.device, compute_type=args.compute)
    load_s = time.perf_counter() - t0
    after_load = vram_used_mib()
    print(f"Model {args.model} ({args.compute}) on {args.device}: loaded in {load_s:.1f} s")
    if before is not None and after_load is not None:
        print(f"VRAM: {before} MiB before, {after_load} MiB after loading (+{after_load - before} MiB)")

    peak = after_load
    for wav in args.wavs:
        audio = decode_audio(wav, sampling_rate=16000)
        seconds = len(audio) / 16000
        t0 = time.perf_counter()
        speech = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=300))
        vad_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        segments, info = model.transcribe(audio, beam_size=args.beam, language=None,
                                          condition_on_previous_text=False)
        text = " ".join(s.text.strip() for s in segments)  # the generator runs here
        stt_s = time.perf_counter() - t0
        used = vram_used_mib()
        if used is not None and (peak is None or used > peak):
            peak = used
        spans = ", ".join(f"{s['start'] / 16000:.2f}-{s['end'] / 16000:.2f}s" for s in speech) or "none"
        print(f"\n{wav} ({seconds:.1f} s of audio)")
        print(f"  language: {info.language} (p={info.language_probability:.2f})")
        print(f"  text: {text}")
        print(f"  transcribe: {stt_s:.2f} s ({seconds / stt_s:.1f}x real time) · VAD on CPU: {vad_s * 1000:.0f} ms")
        print(f"  speech spans (Silero VAD): {spans}")
    if peak is not None and before is not None:
        print(f"\nPeak VRAM seen: {peak} MiB (+{peak - before} MiB over the starting {before} MiB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
