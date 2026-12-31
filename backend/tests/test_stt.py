"""Tests for backend/umi/engines/stt.py with a fake Whisper model (task B4). No GPU needed."""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from umi.engines.stt import SAMPLE_RATE, Transcript, WhisperSTT, is_hallucination, is_loop, max_tokens_for, pcm16_to_float
from umi.settings import STTSettings


def seg(text, logprob=-0.2):
    return SimpleNamespace(text=text, avg_logprob=logprob)


class FakeWhisper:
    """Answers per language: ``texts[lang]``; ``detected`` is what language detection says."""

    def __init__(self, texts=None, detected="es", probs=None):
        self.texts = texts or {"es": [" ¿Ya comiste algo hoy?"], "en": [" Did you eat today?"]}
        self.detected = detected
        self.probs = probs or [(detected, 0.9)]
        self.calls = []
        self.decoded = []

    def transcribe(self, audio, language=None, **kw):
        self.calls.append(dict(kw, language=language, seconds=len(audio) / SAMPLE_RATE))
        lang = language or self.detected
        info = SimpleNamespace(language=lang, language_probability=1.0 if language else self.probs[0][1],
                               all_language_probs=None if language else self.probs)

        def gen():
            self.decoded.append(lang)
            yield from (seg(t) for t in self.texts.get(lang, []))
        return gen(), info


def make(model=None, **settings):
    model = model or FakeWhisper()
    stt = WhisperSTT(STTSettings(**settings), model=model)
    stt.load()
    return stt, model


def speech(seconds=1.0):
    t = np.arange(int(SAMPLE_RATE * seconds)) / SAMPLE_RATE
    return (0.3 * np.sin(2 * np.pi * 220 * t) * 32767).astype("<i2").tobytes()


def test_transcribe_returns_text_language_and_confidence():
    stt, model = make()
    t = stt.transcribe(speech())
    assert t == Transcript("¿Ya comiste algo hoy?", "es", round(float(np.exp(-0.2)), 3), 0.9, 1000)
    call = model.calls[-1]
    assert call["language"] is None and call["beam_size"] == 1 and call["vad_filter"] is False
    assert call["hotwords"] == "Umi" and call["condition_on_previous_text"] is False
    assert call["without_timestamps"] is False and call["temperature"][0] == 0.0  # see the loop test


def test_warmup_runs_once_at_load():
    stt, model = make()
    assert len(model.calls) == 1 and model.decoded == ["en"]
    _, model = make(warmup=False)
    assert model.calls == []


def test_other_language_is_redone_as_spanish_or_english():
    # short Spanish heard as Portuguese: the Portuguese pass is never decoded
    model = FakeWhisper(texts={"es": [" Hola, Umi."], "pt": [" Olá, Umi."]}, detected="pt",
                        probs=[("pt", 0.5), ("es", 0.4), ("en", 0.05)])
    stt, _ = make(model, warmup=False)
    t = stt.transcribe(speech())
    assert (t.text, t.lang, t.lang_probability) == ("Hola, Umi.", "es", 0.4)
    assert [c["language"] for c in model.calls] == [None, "es"] and model.decoded == ["es"]


def test_forced_language_skips_detection():
    stt, model = make(warmup=False)
    t = stt.transcribe(speech(), language="en")
    assert (t.text, t.lang, t.lang_probability) == ("Did you eat today?", "en", 1.0)
    assert model.calls[-1]["language"] == "en"
    stt.transcribe(speech(), language="fr")               # not hers: detect instead
    assert model.calls[-1]["language"] is None


def test_segments_are_joined():
    model = FakeWhisper(texts={"en": [" Hey Umi.", " ", " How are you?"]}, detected="en")
    stt, _ = make(model, warmup=False)
    assert stt.transcribe(speech()).text == "Hey Umi. How are you?"


def test_silence_and_hallucinations_come_back_empty():
    for texts in ([], [" Thanks for watching!"], [" Subtítulos realizados por la comunidad de Amara.org"]):
        model = FakeWhisper(texts={"en": texts, "es": texts}, detected="en")
        stt, _ = make(model, warmup=False)
        t = stt.transcribe(speech())
        assert (t.text, t.lang, t.confidence) == ("", "?", 0.0)


def test_a_repetition_loop_comes_back_empty():
    loop = " " + "No, " * 110                               # the 447-character loop seen on the PC
    stt, _ = make(FakeWhisper(texts={"es": [loop]}), warmup=False)
    assert stt.transcribe(speech()).text == ""
    assert not is_loop("No, no, no.") and not is_loop("Hoy gané tres partidas seguidas y estoy muy contento.")
    assert not is_loop("Hey Umi, how was your day? Can you remind me to call my mom tonight?")


def test_real_thanks_is_kept():
    assert not is_hallucination("Thank you!") and not is_hallucination("Gracias, Umi.")
    assert is_hallucination("  ¡Gracias por ver el video!  ")


def test_too_short_audio_makes_no_call():
    stt, model = make(warmup=False)
    assert stt.transcribe(speech(0.05)).text == "" and model.calls == []


def test_other_sample_rates_are_resampled():
    stt, model = make(warmup=False)
    t = np.arange(48000) / 48000
    pcm = (0.3 * np.sin(2 * np.pi * 220 * t) * 32767).astype("<i2").tobytes()
    assert stt.transcribe(pcm, sample_rate=48000).duration_ms == 1000
    assert model.calls[-1]["seconds"] == pytest.approx(1.0)


def test_pcm16_to_float_scale():
    out = pcm16_to_float(np.array([0, 16384, -32768], "<i2").tobytes())
    assert out.dtype == np.float32 and out.tolist() == [0.0, 0.5, -1.0]


def test_transcribe_before_load_is_an_error():
    with pytest.raises(RuntimeError, match="load"):
        WhisperSTT(model=None).transcribe(speech())


class RefusesInt8(FakeWhisper):
    """An RTX 50 card before the int8 fix: the first decode fails."""

    def __init__(self, error):
        super().__init__()
        self.error = error

    def transcribe(self, audio, language=None, **kw):
        raise self.error


def load_with(monkeypatch, first, **settings):
    asked = []

    def new_model(self, compute_type):
        asked.append(compute_type)
        return first if len(asked) == 1 else FakeWhisper()

    monkeypatch.setattr(WhisperSTT, "_new_model", new_model)
    stt = WhisperSTT(STTSettings(**settings))
    stt.load()
    return stt, asked


def test_a_card_that_refuses_int8_gets_float16(monkeypatch):
    error = RuntimeError("cuBLAS failed with status CUBLAS_STATUS_NOT_SUPPORTED")
    stt, asked = load_with(monkeypatch, RefusesInt8(error))
    assert asked == ["int8_float16", "float16"]
    assert stt.transcribe(speech()).text == "¿Ya comiste algo hoy?"


def test_a_card_that_takes_int8_keeps_it(monkeypatch):
    _, asked = load_with(monkeypatch, FakeWhisper())
    assert asked == ["int8_float16"]


def test_other_load_errors_are_not_hidden(monkeypatch):
    with pytest.raises(RuntimeError, match="out of memory"):
        load_with(monkeypatch, RefusesInt8(RuntimeError("CUDA failed with error out of memory")))


def test_a_pass_that_loops_ends_soon():
    # friend's PC, 2026-12-30: short commands with hotter retries took ~3 s longer than others
    stt, model = make()
    stt.transcribe(speech(1.5))
    call = model.calls[-1]
    assert call["best_of"] == 1 and call["max_new_tokens"] == max_tokens_for(1.5) == 48
    assert max_tokens_for(30) == 220             # with the hotwords, still under Whisper's 448
