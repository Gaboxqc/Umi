"""STT engine: NVIDIA's Parakeet TDT 0.6B v3 on the CPU (Gabox's choice, 2026-12-31; docs/DECISIONS.md).

About half of Whisper small's wrong words in both languages, 0.24 s at most on Gabox's PC even while the graphics card
was busy, and no VRAM. It runs through onnx-asr (ONNX Runtime), int8.

    stt, wake = load_hearing(settings.stt)      # Parakeet for talking, Whisper for her name while she sleeps
    stt.transcribe(event.audio)                 # contract interface, like WhisperSTT

What it can't do, and what happens instead:

- It doesn't say which language it heard: ``lang`` comes from the words (``umi.language``), ``"?"`` when they don't
  tell, and then the turn keeps the last language used (turn rule 7).
- It writes "Umi" as "Omi", or in Russian letters. At the start or the end of what was said, that is put right.
- It knows 25 languages and can't be told to stay with two. Text in another alphabet, or no text at all, goes to Whisper.
- Noise: it writes nothing, and then a lone "Umi" from Whisper doesn't count either.
"""
from __future__ import annotations

import logging
import math
import re
import threading
import unicodedata
from typing import Any

from umi.engines.stt import MIN_AUDIO_MS, SAMPLE_RATE, Transcript, WhisperSTT, is_hallucination, is_loop, pcm16_to_float
from umi.language import detect_lang
from umi.settings import REPO_DIR, STTSettings

log = logging.getLogger("umi")

MODEL = "nemo-parakeet-tdt-0.6b-v3"             # onnx-asr's name for istupakov/parakeet-tdt-0.6b-v3-onnx on Hugging Face
REVISION = "14bad591109f9512ad41f964d38c55b3c5d4a67e"

# How Parakeet writes her name (PC, 2026-12-31: 48 clips of "Umi"). Only where a name is called (first or last), so "omi" inside a sentence stays.
_NAME = r"(?:omi|oomi|oomy|oomie|boomy|boomie|loomy|gumi|umy|umie|umee|ummi|umii|uumi|humi|homi|уми|оми|юми|умі|омі|умми)"
_GREETING = r"(?:hola|hey|hi|hello|oye|ey|ok|okay|bueno|buenas|gracias|thanks)"
_NAME_FIRST = re.compile(rf"^(\W*(?:{_GREETING}\W+)?){_NAME}\b", re.I)
_NAME_LAST = re.compile(rf"(,\s*){_NAME}(\W*)$", re.I)


def fix_her_name(text: str) -> str:
    """"Omi, abre Steam" -> "Umi, abre Steam"."""
    return _NAME_LAST.sub(r"\1Umi\2", _NAME_FIRST.sub(r"\1Umi", text, count=1))


def only_her_name(text: str) -> bool:
    return bool(re.fullmatch(r"\W*(?:umi\W*)+", text, re.I))


def other_alphabet(text: str) -> bool:
    """Russian, Greek... letters: neither Spanish nor English, so it misheard."""
    return any(c.isalpha() and not unicodedata.name(c, "LATIN").startswith(("LATIN", "FEMININE", "MASCULINE")) for c in text)


class ParakeetSTT:
    """The ``STT`` interface (contract section 6). ``backup`` hears what this one can't."""

    def __init__(self, settings: STTSettings, backup: Any, model: Any = None):
        self.settings = settings
        self.backup = backup
        self._model = model                     # tests pass a fake; load() creates the real one
        self._lock = threading.Lock()

    def load(self) -> None:
        if self._model is None:
            import onnx_asr
            import onnxruntime

            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = self.settings.parakeet_threads
            # A folder that isn't there yet is downloaded to (0.7 GB, once); one that is there is used without internet.
            model = onnx_asr.load_model(MODEL, path=REPO_DIR / self.settings.parakeet_dir, revision=REVISION,
                                        quantization="int8", sess_options=options, providers=["CPUExecutionProvider"])
            self._model = model.with_timestamps()               # the timestamped result carries the probabilities
        if self.settings.warmup:
            import numpy as np

            self._model.recognize((np.random.default_rng(0).standard_normal(SAMPLE_RATE) * 0.001).astype(np.float32))

    def transcribe(self, pcm16: bytes, sample_rate: int = SAMPLE_RATE, language: str | None = None) -> Transcript:
        if self._model is None:
            raise RuntimeError("ParakeetSTT.load() wasn't called")
        audio = pcm16_to_float(pcm16, sample_rate)
        duration_ms = round(1000 * len(audio) / SAMPLE_RATE)
        if duration_ms < MIN_AUDIO_MS:
            return Transcript("", "?", 0.0, 0.0, duration_ms)
        with self._lock:
            heard = self._model.recognize(audio)
        text = fix_her_name(heard.text.strip())
        if not text or other_alphabet(text):
            log.info("hearing: Parakeet heard %s, asking Whisper", "another alphabet" if text else "nothing")
            backup = self.backup.transcribe(pcm16, sample_rate, language)
            # Whisper's hotword is her name, and it writes just that on silence, hiss and hum (PC, 2026-12-31).
            return Transcript("", "?", 0.0, 0.0, duration_ms) if not text and only_her_name(backup.text) else backup
        if is_hallucination(text) or is_loop(text):
            return Transcript("", "?", 0.0, 0.0, duration_ms)
        lang = detect_lang(text)
        probs = heard.logprobs or []
        confidence = math.exp(sum(probs) / len(probs)) if len(probs) else 0.0
        return Transcript(text, lang, round(min(1.0, confidence), 3), 0.0 if lang == "?" else 1.0, duration_ms)


def load_hearing(settings: STTSettings) -> tuple[Any, Any]:
    """(what hears the user, what listens for her name while she sleeps), loaded. Parakeet heard "Umi" in only 16 of 48
    clips and Whisper in 45, so Whisper always loads. Without Parakeet, Whisper does both."""
    whisper = WhisperSTT(settings)
    whisper.load()
    if settings.engine == "whisper":
        return whisper, whisper
    try:
        parakeet = ParakeetSTT(settings, whisper)
        parakeet.load()
    except Exception:  # noqa: BLE001 - no library, no model, no internet the first time: she still hears
        log.exception("hearing: Parakeet didn't load, Whisper hears everything")
        return whisper, whisper
    return parakeet, whisper
