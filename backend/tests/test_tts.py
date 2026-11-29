"""Tests for backend/umi/engines/tts.py with a fake model (task B3). No GPU needed."""
from __future__ import annotations

import io
import json
import threading
import wave

import numpy as np
import pytest

from umi.engines.tts import (
    SILENCE_STOP_S, AudioClip, QwenTTS, VoiceRefs, float_to_pcm16, max_new_tokens_for, pause_after_ms,
    regroup,
)
from umi.reply_parser import EMOTIONS
from umi.settings import TTSSettings

SR = 24000
CHUNK = int(SR * 0.64)  # about one chunk_size=8 chunk


def tone(seconds=0.64, amp=0.3):
    t = np.arange(int(SR * seconds)) / SR
    return (amp * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def quiet(seconds=0.64):
    return np.zeros(int(SR * seconds), dtype=np.float32)


@pytest.fixture
def refs_dir(tmp_path):
    clips = {}
    for lang in ("es", "en"):
        for emo in ("neutral", "happy", "sad"):
            clips[f"{lang}_{emo}"] = {"wav": f"{lang}_{emo}.wav", "text": f"{lang} {emo} line"}
    (tmp_path / "refs.json").write_text(json.dumps({"clips": clips}), encoding="utf-8")
    return tmp_path


class FakeBackend:
    def __init__(self, chunks=None):
        self.calls = []
        self.chunks = chunks if chunks is not None else [tone(), tone(), tone()]
        self.warmed = False
        self.closed = 0

    def warmup(self, prefill_len=100):
        self.warmed = True

    def generate_voice_clone_streaming(self, **kw):
        self.calls.append(kw)
        backend = self

        def gen():
            try:
                for c in backend.chunks:
                    yield c, SR, {}
            finally:
                backend.closed += 1
        return gen()


def make(refs_dir, chunks=None, **settings):
    backend = FakeBackend(chunks)
    tts = QwenTTS(TTSSettings(refs_dir=str(refs_dir), **settings), backend=backend)
    tts.load()
    return tts, backend


# --------------------------------------------------------------------------- helpers


def test_max_new_tokens_scales_with_text_and_stays_capped():
    short = max_new_tokens_for("Hi.")
    line = max_new_tokens_for("Have you eaten anything today? I don't want you getting sick.")
    assert short == 50                      # 4 s floor at 12.5 Hz
    assert 150 < line < 400                 # far below the 2048 that ran away
    assert max_new_tokens_for("x" * 10000) == 2048


def test_float_to_pcm16_clips_and_converts():
    pcm = float_to_pcm16(np.array([0.0, 1.0, -1.0, 2.0], dtype=np.float32))
    assert np.frombuffer(pcm, "<i2").tolist() == [0, 32767, -32767, 32767]


def test_audio_clip_wav_and_duration():
    clip = AudioClip(float_to_pcm16(tone(0.5)), SR)
    assert clip.duration_ms == 500
    with wave.open(io.BytesIO(clip.wav_bytes())) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (1, 2, SR, SR // 2)


def test_pause_after_covers_every_emotion():
    assert all(pause_after_ms(e) > 0 for e in EMOTIONS)
    assert pause_after_ms("made-up") == pause_after_ms("neutral")


# --------------------------------------------------------------------------- reference clips


def test_refs_pick_the_emotion_clip_and_fall_back_to_neutral(refs_dir):
    refs = VoiceRefs(refs_dir)
    assert refs.get("es", "happy") == (refs_dir / "es_happy.wav", "es happy line")
    assert refs.get("en", "teasing") == (refs_dir / "en_neutral.wav", "en neutral line")  # no clip
    assert refs.get("en", "bogus")[0].name == "en_neutral.wav"
    assert refs.get("pt", "sad")[0].name == "en_sad.wav"  # unknown language: English


def test_refs_per_emotion_off_always_uses_neutral(refs_dir):
    assert VoiceRefs(refs_dir, per_emotion=False).get("es", "sad")[0].name == "es_neutral.wav"


def test_refs_missing_manifest_says_how_to_make_it(tmp_path):
    with pytest.raises(FileNotFoundError, match="tts_check.py design"):
        VoiceRefs(tmp_path)


def test_refs_need_a_neutral_clip_per_language(tmp_path):
    (tmp_path / "refs.json").write_text(json.dumps({"clips": {"es_neutral": {"wav": "a", "text": "b"}}}))
    with pytest.raises(ValueError, match="en_neutral"):
        VoiceRefs(tmp_path)


# --------------------------------------------------------------------------- synthesis


def test_synthesize_passes_language_ref_and_caps(refs_dir):
    tts, backend = make(refs_dir)
    clip = tts.synthesize("¡Qué bueno verte!", "happy", "es")
    assert [c["text"] for c in backend.calls[:2]] == ["Hola.", "Hi."]   # warm-up words
    call = backend.calls[2]
    assert call["language"] == "Spanish"
    assert call["ref_audio"].endswith("es_happy.wav") and call["ref_text"] == "es happy line"
    assert call["max_new_tokens"] == max_new_tokens_for("¡Qué bueno verte!")
    assert call["chunk_size"] == 8
    assert clip.sample_rate == SR and 1900 < clip.duration_ms < 2000
    assert backend.warmed and backend.closed == 3          # 2 warm-up words + this sentence


def test_text_is_cleaned_before_speaking(refs_dir):
    tts, backend = make(refs_dir)
    tts.synthesize("Wait—WHAT... really?", "surprised", "en")
    assert backend.calls[-1]["text"] == "Wait, what. really?"


def test_empty_text_makes_no_call(refs_dir):
    tts, backend = make(refs_dir)
    before = len(backend.calls)
    assert tts.synthesize("...", "neutral", "en").duration_ms == 0
    assert len(backend.calls) == before


def test_trailing_silence_stops_generation_and_is_trimmed(refs_dir):
    # speech, then a long run of silence like the 159 s runaway clip
    chunks = [tone(), tone()] + [quiet() for _ in range(200)]
    tts, backend = make(refs_dir, chunks)
    clip = tts.synthesize("Have you eaten anything today?", "worried", "en")
    assert clip.duration_ms == 2 * 640
    assert backend.closed == 3


def test_short_pause_between_words_is_kept(refs_dir):
    chunks = [tone(), quiet(), tone()]
    tts, _ = make(refs_dir, chunks)
    assert tts.synthesize("One. Two.", "neutral", "en").duration_ms == 3 * 640
    assert SILENCE_STOP_S > 0.64


def test_cancel_stops_the_stream(refs_dir):
    tts, backend = make(refs_dir, [tone() for _ in range(10)])
    cancel = threading.Event()
    got = []
    for chunk in tts.stream("A long sentence here.", "happy", "en", cancel=cancel):
        got.append(chunk)
        cancel.set()
    assert len(got) == 1 and backend.closed == 3


def test_stream_before_load_is_an_error(refs_dir):
    tts = QwenTTS(TTSSettings(refs_dir=str(refs_dir)), backend=None)
    with pytest.raises(RuntimeError, match="load"):
        list(tts.stream("hi", "happy", "en"))


def test_regroup_makes_a_short_first_chunk_then_full_ones():
    assert [len(g) for g in regroup(range(20), 3, 8)] == [3, 8, 8, 1]
    assert [len(g) for g in regroup(range(2), 3, 8)] == [2]
    assert [len(g) for g in regroup(range(16), 8, 8)] == [8, 8]
    assert list(regroup([], 3, 8)) == []
    assert [g for g in regroup(range(5), 2, 3)] == [[0, 1], [2, 3, 4]]


def test_small_first_chunk_falls_back_to_the_library_without_its_internals(refs_dir):
    # The fake has no _prepare_generation: the library's streaming is used as before.
    tts, backend = make(refs_dir, first_chunk_size=3)
    assert len(list(tts.stream("Hola.", "happy", "es"))) == 3
    assert backend.calls[-1]["chunk_size"] == 8
