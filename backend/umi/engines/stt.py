"""STT engine: what the user said, and in which language (docs/CONTRACTS.md sections 4 and 6, task B4).

faster-whisper on the GPU (B0; model from settings, ``small`` by default). The VAD has already cut the
utterance, so Whisper's own VAD filter stays off.

    stt = WhisperSTT(settings.stt)
    stt.load()                                  # loads the model and warms it up
    t = stt.transcribe(event.audio)             # contract interface: 16 kHz PCM16 in
    t.text, t.lang, t.confidence                # "¿Ya comiste?", "es", 0.83

Timestamps stay on: with ``without_timestamps=True`` small looped on a clipped line that it gets
right with them (PC, B4). A loop that still gets through comes back as empty text.

Language (turn rule 7): Umi speaks Spanish and English only. Whisper sometimes hears a short
Spanish line as Portuguese or Italian; then the line is transcribed again as whichever of Spanish
and English Whisper rated higher. ``lang`` is ``"?"`` only when nothing was said.

The model library loads only in ``load()``, so the rest of the backend and its tests run without
it. Transcribing is blocking: the core calls it from a worker thread.
"""
from __future__ import annotations

import logging
import math
import os
import re
import threading
import zlib
from dataclasses import dataclass
from pathlib import Path

from umi.settings import STTSettings

log = logging.getLogger("umi")

SAMPLE_RATE = 16000
LANGS = ("es", "en")
MIN_AUDIO_MS = 100              # shorter than this is not worth a model call
# Decoding temperatures: greedy first; faster-whisper retries hotter when a pass looks like a loop
# (compression ratio over 2.4) or is unlikely. Without the retries, small once looped "No, no, no, ..."
# for 447 characters on a clipped Spanish line (PC, B4).
TEMPERATURES = (0.0, 0.2, 0.4, 0.6)
# A hotter retry samples this many candidates. faster-whisper's 5, each free to ramble to 448 tokens, made some short
# commands take ~3 s longer than others on the friend's PC (8 GB test, 2026-12-30: the likely cause, from the log).
BEST_OF = 1
LOOP_RATIO = 2.4                # gzip ratio above which text is a repetition loop (Whisper's own test)

# Lines Whisper writes on silence or noise (its training data was full of video credits). Only whole
# transcripts that match are dropped; a real "gracias" or "thank you" is kept. A guess to grow in B7.
HALLUCINATIONS = {
    "thanks for watching", "thank you for watching", "thanks for watching and see you next time",
    "please subscribe", "subtitles by the amara.org community",
    "gracias por ver", "gracias por ver el video", "gracias por ver el vídeo", "suscríbete",
    "subtítulos realizados por la comunidad de amara.org", "subtítulos por la comunidad de amara.org",
}


def max_tokens_for(seconds: float) -> int:
    """Tokens one pass may write: well over what the fastest talker says in ``seconds`` (timestamps and hotwords
    included), so a pass that loops ends soon."""
    return min(220, 30 + math.ceil(12 * seconds))


@dataclass(frozen=True)
class Transcript:
    text: str
    lang: str                   # "es" | "en" | "?"
    confidence: float           # 0-1: mean token probability of the kept segments
    lang_probability: float = 0.0
    duration_ms: int = 0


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


def pcm16_to_float(pcm16: bytes, sample_rate: int = SAMPLE_RATE):
    """PCM16 little-endian mono → float32 in [-1, 1] at 16 kHz (linear resampling if needed)."""
    import numpy as np

    audio = np.frombuffer(pcm16, dtype="<i2").astype(np.float32) / 32768.0
    if sample_rate != SAMPLE_RATE and len(audio):
        n = max(1, round(len(audio) * SAMPLE_RATE / sample_rate))
        audio = np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype(np.float32)
    return audio


def is_loop(text: str) -> bool:
    """Whisper stuck repeating itself: the text compresses far better than speech does."""
    data = text.encode("utf-8")
    return len(data) > 40 and len(data) / len(zlib.compress(data)) > LOOP_RATIO


def is_hallucination(text: str) -> bool:
    norm = re.sub(r"[¡!¿?,]|\.(?=\s|$)", " ", text.lower())   # keeps the dot in "amara.org"
    norm = " ".join(norm.split())
    return norm in HALLUCINATIONS


def int8_refused(err: Exception) -> bool:
    """The card can't run Whisper's int8 maths: cuBLAS says so, or CTranslate2 does before trying."""
    text = str(err)
    return "CUBLAS_STATUS_NOT_SUPPORTED" in text or "do not support efficient" in text


class WhisperSTT:
    """The ``STT`` interface (contract section 6) on faster-whisper."""

    def __init__(self, settings: STTSettings | None = None, model=None):
        self.settings = settings or STTSettings()
        self._model = model         # tests pass a fake; load() creates the real one
        self._lock = threading.Lock()

    def load(self) -> None:
        s = self.settings
        if self._model is None:
            add_cuda_dlls()
            try:
                self._model = self._new_model(s.compute_type)
                self._warm_up()
                return
            except (RuntimeError, ValueError) as err:
                if not (s.device == "cuda" and s.compute_type.startswith("int8") and int8_refused(err)):
                    raise
                # RTX 50 cards: some int8 products aren't supported there (CTranslate2 issue 1865). float16 is.
                log.warning("hearing: this card refused %s (%s), using float16", s.compute_type, err)
                self._model = None                      # frees the first copy before the second loads
            self._model = self._new_model("float16")
        self._warm_up()

    def _new_model(self, compute_type: str):
        from faster_whisper import WhisperModel

        s = self.settings
        return WhisperModel(s.model, device=s.device, compute_type=compute_type)

    def _warm_up(self) -> None:
        if self.settings.warmup:
            import numpy as np

            # One second of quiet noise runs the encoder and decoder once.
            noise = (np.random.default_rng(0).standard_normal(SAMPLE_RATE) * 0.001).astype(np.float32)
            segments, _ = self._run(noise, "en")
            list(segments)

    def transcribe(self, pcm16: bytes, sample_rate: int = SAMPLE_RATE,
                   language: str | None = None) -> Transcript:
        if self._model is None:
            raise RuntimeError("WhisperSTT.load() wasn't called")
        audio = pcm16_to_float(pcm16, sample_rate)
        duration_ms = round(1000 * len(audio) / SAMPLE_RATE)
        if duration_ms < MIN_AUDIO_MS:
            return Transcript("", "?", 0.0, 0.0, duration_ms)
        forced = language if language in LANGS else None
        with self._lock:
            segments, info = self._run(audio, forced)
            lang = forced or info.language
            lang_p = 1.0 if forced else float(info.language_probability)
            if lang not in LANGS:
                probs = dict(info.all_language_probs or [])
                lang = max(LANGS, key=lambda code: probs.get(code, 0.0))
                lang_p = float(probs.get(lang, 0.0))
                segments, _ = self._run(audio, lang)
            kept = [s for s in segments if s.text.strip()]   # the decoding happens here
        text = " ".join(s.text.strip() for s in kept).strip()
        if not text or is_hallucination(text) or is_loop(text):
            return Transcript("", "?", 0.0, lang_p, duration_ms)
        confidence = math.exp(sum(s.avg_logprob for s in kept) / len(kept))
        return Transcript(text, lang, round(min(1.0, confidence), 3), round(lang_p, 3), duration_ms)

    def _run(self, audio, language: str | None):
        """One Whisper pass. The language is detected right away; the segments are a generator that
        decodes when read, so a pass in the wrong language costs only the detection."""
        s = self.settings
        segments, info = self._model.transcribe(
            audio, language=language, beam_size=s.beam_size, temperature=list(TEMPERATURES),
            condition_on_previous_text=False, without_timestamps=False, vad_filter=False,
            hotwords=s.hotwords or None, best_of=BEST_OF, max_new_tokens=max_tokens_for(len(audio) / SAMPLE_RATE))
        return segments, info
