"""TTS engine: Umi's voice (docs/CONTRACTS.md sections 1 and 6, task B3).

Qwen3-TTS 0.6B Base through faster-qwen3-tts (CUDA graphs, streaming). The 0.6B model can't follow
instructions, so each sentence clones Umi's voice from the reference clip of its emotion and
language (contract section 1, since v0.3):

    tts = QwenTTS(Settings.load().tts)
    tts.load()                                    # ~10 s, plus ~1.6 s of CUDA-graph warm-up
    clip = tts.synthesize("¡Hola!", "happy", "es")   # contract interface: one AudioClip
    for chunk in tts.stream("¡Hola!", "happy", "es", cancel=event):   # ~0.67 s chunks
        play(chunk)

With ``first_chunk_size`` set (B7), a sentence's first chunk is shorter, so her first audio comes
sooner; ``qwen_stream`` runs the model step by step for that.

Guards, from the B3 runs on the PC:
- ``max_new_tokens`` is capped by text length: with sampling on, one short line once ran to the
  2048-token default (159 s, mostly silence).
- Generation stops after ``SILENCE_STOP_S`` of near-silence once speech has started, and the
  trailing silence is trimmed.

The model libraries (torch, faster-qwen3-tts) load only in ``load()``, so the rest of the backend and
its tests run without them. Synthesis is blocking: the core calls it from a worker thread.
"""
from __future__ import annotations

import io
import json
import math
import threading
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator

from umi.reply_parser import DEFAULT_EMOTION, EMOTIONS
from umi.settings import REPO_DIR, TTSSettings
from umi.tts_text import voice_text

LANG_NAMES = {"es": "Spanish", "en": "English"}
CODEC_HZ = 12.5                 # Qwen3-TTS-12Hz: codec steps per second of audio
SILENCE_RMS = 0.01              # below this a chunk counts as silent (speech chunks measured 0.03-0.14)
SILENCE_STOP_S = 1.5            # stop after this much silence once speech has started

# Silence after each sentence, per emotion, sent as audio.chunk `pause_after_ms`. Guesses to tune
# by ear in B7 (OpenAmika keeps the same kind of table, all at 200 ms).
PAUSE_AFTER_MS = {
    "neutral": 250, "happy": 200, "excited": 150, "teasing": 200, "affectionate": 300,
    "flustered": 150, "surprised": 200, "sad": 400, "worried": 300, "annoyed": 200,
}


def max_new_tokens_for(text: str) -> int:
    """Codec steps allowed for one sentence: ~2.5x the time a slow speaker would need, at least 4 s.
    Measured speech runs ~14-20 characters per second; 8 chars/s is the slow end."""
    seconds = max(4.0, 2.5 * len(text) / 8.0)
    return min(2048, math.ceil(seconds * CODEC_HZ))


def regroup(frames: Iterable, first: int, rest: int) -> Iterator[list]:
    """Group a stream of codec frames into chunks: ``first`` frames, then ``rest`` frames each. The
    last chunk may be shorter."""
    want, group = max(1, first), []
    for frame in frames:
        group.append(frame)
        if len(group) >= want:
            yield group
            want, group = max(1, rest), []
    if group:
        yield group


def pause_after_ms(emotion: str) -> int:
    return PAUSE_AFTER_MS.get(emotion, PAUSE_AFTER_MS[DEFAULT_EMOTION])


def float_to_pcm16(audio) -> bytes:
    """Float audio in [-1, 1] (numpy array, torch tensor or list) → PCM16 little-endian bytes."""
    import numpy as np

    if hasattr(audio, "detach"):
        audio = audio.detach().float().cpu().numpy()
    arr = np.asarray(audio, dtype=np.float32).reshape(-1)
    arr = np.clip(arr, -1.0, 1.0)
    return (arr * 32767.0).round().astype("<i2").tobytes()


def _rms(pcm16: bytes) -> float:
    import numpy as np

    if not pcm16:
        return 0.0
    arr = np.frombuffer(pcm16, dtype="<i2").astype(np.float32) / 32767.0
    return float(np.sqrt(np.mean(arr * arr)))


@dataclass(frozen=True)
class AudioClip:
    """Mono PCM16 audio. ``wav_bytes()`` for audio.chunk (`mime` audio/wav)."""

    pcm16: bytes
    sample_rate: int

    @property
    def duration_ms(self) -> int:
        return round(1000 * len(self.pcm16) / 2 / self.sample_rate) if self.sample_rate else 0

    def wav_bytes(self) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.sample_rate)
            w.writeframes(self.pcm16)
        buf.seek(0)  # gotcha from the earlier attempt
        return buf.read()

    @staticmethod
    def join(clips: list["AudioClip"]) -> "AudioClip":
        if not clips:
            return AudioClip(b"", 24000)
        return AudioClip(b"".join(c.pcm16 for c in clips), clips[0].sample_rate)


class VoiceRefs:
    """The reference clips in ``refs_dir`` (contract section 1): ``<lang>_<emotion>.wav`` + refs.json."""

    def __init__(self, refs_dir: str | Path, per_emotion: bool = True):
        self.dir = Path(refs_dir)
        if not self.dir.is_absolute():
            self.dir = REPO_DIR / self.dir
        manifest = self.dir / "refs.json"
        if not manifest.exists():
            raise FileNotFoundError(
                f"No {manifest}. Make Umi's reference clips first: "
                "python tools\\stage_b\\tts_check.py design --out voice\\refs")
        self.clips: dict[str, dict] = json.loads(manifest.read_text(encoding="utf-8"))["clips"]
        self.per_emotion = per_emotion
        for lang in LANG_NAMES:
            if f"{lang}_{DEFAULT_EMOTION}" not in self.clips:
                raise ValueError(f"{manifest} has no {lang}_{DEFAULT_EMOTION} clip (the fallback)")

    def get(self, language: str, emotion: str) -> tuple[Path, str]:
        """(wav path, what it says) for this sentence; the language's neutral clip if missing."""
        lang = language if language in LANG_NAMES else "en"
        emo = emotion if (self.per_emotion and emotion in EMOTIONS) else DEFAULT_EMOTION
        clip = self.clips.get(f"{lang}_{emo}") or self.clips[f"{lang}_{DEFAULT_EMOTION}"]
        return self.dir / clip["wav"], clip["text"]


class QwenTTS:
    """The ``TTS`` interface (contract section 6) on faster-qwen3-tts."""

    def __init__(self, settings: TTSSettings | None = None, refs: VoiceRefs | None = None,
                 backend=None):
        self.settings = settings or TTSSettings()
        self.refs = refs or VoiceRefs(self.settings.refs_dir, self.settings.per_emotion)
        self._backend = backend     # tests pass a fake; load() creates the real one
        self._lock = threading.Lock()  # one generation at a time on the GPU
        self.last_timings: dict[str, float] = {}   # first-chunk stage times (small-first-chunk path)

    def load(self) -> None:
        if self._backend is None:
            from faster_qwen3_tts import FasterQwen3TTS

            self._backend = FasterQwen3TTS.from_pretrained(self.settings.model)
        if self.settings.warmup:
            if hasattr(self._backend, "warmup"):
                self._backend.warmup(prefill_len=100)
            # The graph warm-up doesn't cover the first real call (PC: 1.1 s to first audio vs
            # 0.4 s after), so speak one throwaway word per language now.
            for lang, word in (("es", "Hola."), ("en", "Hi.")):
                for _ in self.stream(word, DEFAULT_EMOTION, lang):
                    pass

    def synthesize(self, text: str, emotion: str, language: str) -> AudioClip:
        return AudioClip.join(list(self.stream(text, emotion, language)))

    def stream(self, text: str, emotion: str, language: str,
               cancel: threading.Event | None = None) -> Iterator[AudioClip]:
        """Audio chunks for one sentence as they are made. Stops early when ``cancel`` is set."""
        if self._backend is None:
            raise RuntimeError("QwenTTS.load() wasn't called")
        spoken = voice_text(text).strip()
        if not spoken:
            return
        ref_audio, ref_text = self.refs.get(language, emotion)
        first = self.settings.first_chunk_size
        with self._lock:
            self.last_timings = {}
            if 0 < first != self.settings.chunk_size and hasattr(self._backend, "_prepare_generation"):
                from umi.engines.qwen_stream import stream_voice_clone

                gen = stream_voice_clone(
                    self._backend, text=spoken, language=LANG_NAMES.get(language, "English"),
                    ref_audio=str(ref_audio), ref_text=ref_text,
                    max_new_tokens=max_new_tokens_for(spoken), first=first,
                    rest=self.settings.chunk_size, timings=self.last_timings)
            else:
                gen = self._backend.generate_voice_clone_streaming(
                    text=spoken, language=LANG_NAMES.get(language, "English"), ref_audio=str(ref_audio),
                    ref_text=ref_text, chunk_size=self.settings.chunk_size,
                    max_new_tokens=max_new_tokens_for(spoken))
            try:
                yield from self._guarded(gen, cancel)
            finally:
                close = getattr(gen, "close", None)
                if close:
                    close()

    def _guarded(self, gen, cancel: threading.Event | None) -> Iterator[AudioClip]:
        """Pass chunks on, but stop on cancel or after a long silence once speech has started;
        silent chunks are held back until speech resumes, so trailing silence is dropped."""
        heard, held_s = False, 0.0
        held: list[AudioClip] = []
        for chunk, sr, *_ in gen:
            if cancel is not None and cancel.is_set():
                return
            clip = AudioClip(float_to_pcm16(chunk), int(sr))
            if not clip.pcm16:
                continue
            if _rms(clip.pcm16) >= SILENCE_RMS:
                heard = True
                for h in held:
                    yield h
                held, held_s = [], 0.0
                yield clip
            elif not heard:
                yield clip  # leading quiet: keep, the model's onset can be soft
            else:
                held.append(clip)
                held_s += clip.duration_ms / 1000
                if held_s >= SILENCE_STOP_S:
                    return
