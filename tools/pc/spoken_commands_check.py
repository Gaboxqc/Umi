"""T8 check for A1 (spoken path): every PC command, 2 phrasings per language, said in her voice, heard by
Whisper, and read by the core's command reader against this PC's Start menu. Nothing is run: no app opens,
no window closes, the volume and mic stay as they are, the PC stays on.

    python tools\\pc\\spoken_commands_check.py            # her voice; needs the GPU (voice + Whisper)
    python tools\\pc\\spoken_commands_check.py --list     # the 32 phrasings, to read aloud
    python tools\\pc\\spoken_commands_check.py --voseo    # 20 more with voseo ("abrí", "cerrame"); goes with the other two
    python tools\\pc\\spoken_commands_check.py --recording "$HOME\\Documents\\Sound recordings\\umi.m4a"

--recording (T8, A1 in Gabox's own voice): one recording of the 32 phrasings read in order, with a pause of about
2 s after each (Windows Sound Recorder's .m4a is fine). It is cut into utterances by the same VAD and pauses the
core uses, then each one is heard by Whisper (no voice model is loaded) and read as above. Her synthetic voice
scored 25/32 in run t8, with Whisper mishearing her ("Umi Sierra Braille"), so A1 is judged on his voice.

Each line prints what Whisper heard and what the core read. A1's typed path is the same reader on the typed
words (backend/tests/test_commands.py, test_audio.py); the real actions were checked one by one in T2-T5.
"""
from __future__ import annotations

import argparse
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

VOSEO = [
    ("es", "Umi, abrí Steam.", "open", "steam"),
    ("es", "Abrime Brave, porfa.", "open", "brave"),
    ("es", "¿Podés abrir Brave?", "open", "brave"),
    ("es", "¿Me abrís Steam, vos?", "open", "steam"),
    ("es", "Poné Steam.", "open", "steam"),
    ("es", "Umi, cerrá Brave.", "close", "brave"),
    ("es", "Cerrame el Notepad.", "close", "notepad"),
    ("es", "Cerrá todas las ventanas.", "close_all", ""),
    ("es", "Umi, cerrá todo.", "close_all", ""),
    ("es", "Cambiá a Steam.", "switch", "steam"),
    ("es", "Umi, cambiame a Brave.", "switch", "brave"),
    ("es", "Minimizá todo, porfa.", "minimize_all", ""),
    ("es", "Umi, subí el volumen.", "volume", "up"),
    ("es", "Bajale al volumen.", "volume", "down"),
    ("es", "Poné el volumen a treinta.", "volume", "30"),
    ("es", "Silenciá mi micrófono por quince minutos.", "mute_mic", "900"),
    ("es", "Encendé el micrófono.", "unmute_mic", ""),
    ("es", "Umi, apagá la compu.", "shutdown", ""),
    ("es", "Apagame la computadora, porfa.", "shutdown", ""),
    ("es", "Umi, dormite.", "sleep", ""),
]


def detail(command) -> str:
    if command.action == "volume":
        return command.amount
    if command.action == "mute_mic":
        return str(command.seconds)
    return command.app.lower()


def utterances(path: Path, settings) -> list[bytes]:
    """The recording cut the way the core cuts the mic: SileroVAD with the turn pauses, one PCM16 clip per
    speech_end."""
    from faster_whisper import decode_audio
    from umi.engines.stt import SAMPLE_RATE
    from umi.engines.vad import SPEECH_END, SileroVAD

    audio = decode_audio(str(path), sampling_rate=SAMPLE_RATE)
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
    pcm += b"\0" * (SAMPLE_RATE * 2 * 3)              # 3 s of silence so the last phrasing ends
    vad = SileroVAD(settings.vad, speculative_pause_ms=settings.turns.speculative_pause_ms,
                    commit_pause_ms=settings.turns.commit_pause_ms)
    vad.load()
    return [e.audio for e in vad.feed(pcm) if e.kind == SPEECH_END]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="print the phrasings to read aloud, then stop")
    parser.add_argument("--voseo", action="store_true", help="the voseo phrasings instead")
    parser.add_argument("--recording", type=Path, help="his own recording of the phrasings, in order")
    args = parser.parse_args()
    phrases = VOSEO if args.voseo else PHRASES
    if args.list:
        for i, (lang, words, _, _) in enumerate(phrases, 1):
            print(f"{i:2}. [{lang}] {words}")
        return 0
    if sys.platform != "win32":
        print("This check runs only on Windows.")
        return 2
    from umi.engines.parakeet import load_hearing
    from umi.engines.stt import SAMPLE_RATE, pcm16_to_float
    from umi.pc import load_pc

    settings = Settings.load()
    pc = load_pc()
    if pc is None:
        print("No Start menu here.")
        return 2
    t0 = time.perf_counter()
    stt, _ = load_hearing(settings.stt)
    if args.recording:
        if not args.recording.is_file():
            print(f"No recording at {args.recording}")
            return 2
        clips = utterances(args.recording, settings)
        print(f"Whisper loaded and the recording cut into {len(clips)} utterances in "
              f"{time.perf_counter() - t0:.1f} s\n")
        if len(clips) != len(phrases):
            for i, clip in enumerate(clips, 1):
                print(f"{i:2}. heard {stt.transcribe(clip, SAMPLE_RATE).text!r}")
            print(f"\n{len(clips)} utterances, not {len(phrases)}: no verdict. Record again with a longer pause "
                  "(about 2 s) after each phrasing and none inside one.")
            return 2
        said = "you said"
    else:
        from umi.engines.tts import QwenTTS
        tts = QwenTTS(settings.tts)
        tts.load()
        clips = []
        for lang, words, _, _ in phrases:
            clip = tts.synthesize(words, "neutral", lang)
            audio = pcm16_to_float(clip.pcm16, clip.sample_rate)
            clips.append((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
        print(f"Voice and Whisper loaded, {len(clips)} phrasings said in {time.perf_counter() - t0:.1f} s\n")
        said = "she said"

    passed = 0
    per_lang: dict[str, int] = {}
    for (lang, words, action, want), pcm in zip(phrases, clips, strict=True):
        heard = stt.transcribe(pcm, SAMPLE_RATE)
        command = read(heard.text, pc.known)
        ok = command is not None and command.action == action and (not want or detail(command) == want)
        passed += ok
        per_lang[f"{lang} {action}"] = per_lang.get(f"{lang} {action}", 0) + ok
        got = f"{command.action} {detail(command)}".strip() if command else "no command"
        print(f"{'PASS' if ok else 'FAIL'}  [{lang}] {said} {words!r}\n      heard {heard.text!r} → {got}")
    print(f"\n{passed}/{len(phrases)} phrasings read right.")
    if args.voseo:                              # one phrasing for some commands, so A1's "2 each" doesn't apply
        return 0 if passed == len(phrases) else 1
    short = [k for k, n in per_lang.items() if n < 2]
    print("A1 (2 phrasings per language per command): " + ("PASS" if not short else f"FAIL: {', '.join(short)}"))
    return 0 if not short else 1


if __name__ == "__main__":
    sys.exit(main())
