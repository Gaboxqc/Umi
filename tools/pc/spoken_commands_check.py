"""T8 check for A1 (spoken path): every PC command, 2 phrasings per language, said in her voice, heard by
Whisper, and read by the core's command reader against this PC's Start menu. Nothing is run: no app opens,
no window closes, the volume and mic stay as they are, the PC stays on.

    python tools\\pc\\spoken_commands_check.py            # needs the GPU (voice + Whisper); llama-server can run

Each line prints what Whisper heard and what the core read. A1's typed path is the same reader on the typed
words (backend/tests/test_commands.py, test_audio.py); the real actions were checked one by one in T2-T5.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))

from umi.commands import read  # noqa: E402
from umi.settings import Settings  # noqa: E402

# (lang, words, expected action, expected app or amount or seconds, as str)
PHRASES = [
    ("es", "Umi, abre Steam.", "open", "steam"),
    ("es", "¿Me abres Brave, porfa?", "open", "brave"),
    ("en", "Umi, open Steam.", "open", "steam"),
    ("en", "Can you open Brave, please?", "open", "brave"),
    ("es", "Umi, cierra Brave.", "close", "brave"),
    ("es", "Ciérrame el Notepad.", "close", "notepad"),
    ("en", "Close Brave, please.", "close", "brave"),
    ("en", "Umi, close Steam.", "close", "steam"),
    ("es", "Cambia a Steam.", "switch", "steam"),
    ("es", "Umi, cámbiame a Brave.", "switch", "brave"),
    ("en", "Switch to Steam.", "switch", "steam"),
    ("en", "Umi, switch to Brave.", "switch", "brave"),
    ("es", "Minimiza todo, porfa.", "minimize_all", ""),
    ("es", "Umi, minimiza todas las ventanas.", "minimize_all", ""),
    ("en", "Minimize everything.", "minimize_all", ""),
    ("en", "Umi, minimize all the windows.", "minimize_all", ""),
    ("es", "Cierra todas las ventanas.", "close_all", ""),
    ("es", "Umi, cierra todo.", "close_all", ""),
    ("en", "Close all windows, please.", "close_all", ""),
    ("en", "Umi, close everything.", "close_all", ""),
    ("es", "Umi, sube el volumen.", "volume", "up"),
    ("es", "Pon el volumen a treinta.", "volume", "30"),
    ("en", "Turn up the volume.", "volume", "up"),
    ("en", "Set the volume to thirty.", "volume", "30"),
    ("es", "Silencia mi micrófono por quince minutos.", "mute_mic", "900"),
    ("es", "Umi, silencia el micro por media hora.", "mute_mic", "1800"),
    ("en", "Mute my mic for twenty minutes.", "mute_mic", "1200"),
    ("en", "Umi, mute my microphone for half an hour.", "mute_mic", "1800"),
    ("es", "Umi, apaga la compu.", "shutdown", ""),
    ("es", "Apaga la computadora, porfa.", "shutdown", ""),
    ("en", "Umi, turn off my PC.", "shutdown", ""),
    ("en", "Shut down the computer, please.", "shutdown", ""),
]


def detail(command) -> str:
    if command.action == "volume":
        return command.amount
    if command.action == "mute_mic":
        return str(command.seconds)
    return command.app.lower()


def main() -> int:
    if sys.platform != "win32":
        print("This check runs only on Windows.")
        return 2
    from umi.engines.stt import SAMPLE_RATE, WhisperSTT, pcm16_to_float
    from umi.engines.tts import QwenTTS
    from umi.pc import load_pc

    settings = Settings.load()
    pc = load_pc()
    if pc is None:
        print("No Start menu here.")
        return 2
    tts, stt = QwenTTS(settings.tts), WhisperSTT(settings.stt)
    t0 = time.perf_counter()
    tts.load()
    stt.load()
    print(f"Voice and Whisper loaded in {time.perf_counter() - t0:.1f} s\n")

    passed = 0
    per_lang: dict[str, int] = {}
    for lang, words, action, want in PHRASES:
        clip = tts.synthesize(words, "neutral", lang)
        audio = pcm16_to_float(clip.pcm16, clip.sample_rate)
        pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
        heard = stt.transcribe(pcm, SAMPLE_RATE)
        command = read(heard.text, pc.known)
        ok = command is not None and command.action == action and (not want or detail(command) == want)
        passed += ok
        per_lang[f"{lang} {action}"] = per_lang.get(f"{lang} {action}", 0) + ok
        got = f"{command.action} {detail(command)}".strip() if command else "no command"
        print(f"{'PASS' if ok else 'FAIL'}  [{lang}] said {words!r}\n      heard {heard.text!r} → {got}")
    print(f"\n{passed}/{len(PHRASES)} phrasings read right.")
    short = [k for k, n in per_lang.items() if n < 2]
    print("A1 (2 phrasings per language per command): " + ("PASS" if not short else f"FAIL: {', '.join(short)}"))
    return 0 if not short else 1


if __name__ == "__main__":
    sys.exit(main())
