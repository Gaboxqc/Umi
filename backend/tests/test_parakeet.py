"""Tests for backend/umi/engines/parakeet.py with a fake model. No onnx-asr or model needed."""
from __future__ import annotations

import sys
from types import SimpleNamespace

import numpy as np
import pytest

from umi.engines import parakeet
from umi.engines.parakeet import ParakeetSTT, fix_her_name, load_hearing, other_alphabet
from umi.engines.stt import Transcript
from umi.settings import STTSettings

ONE_SECOND = b"\x10\x00" * 16000


class FakeParakeet:
    def __init__(self, text="Hola Umi, ¿cómo estás?", logprobs=(-0.1, -0.3)):
        self.text, self.logprobs, self.heard = text, list(logprobs), []

    def recognize(self, audio):
        self.heard.append(len(audio))
        return SimpleNamespace(text=self.text, logprobs=self.logprobs)


class FakeWhisper:
    def __init__(self, text="Umi, abre Steam."):
        self.text, self.calls = text, 0

    def load(self):
        pass

    def transcribe(self, pcm16, sample_rate=16000, language=None):
        self.calls += 1
        return Transcript(self.text, "es", 0.8, 0.9, 1000)


def make(text="Hola Umi, ¿cómo estás?", **settings):
    model, whisper = FakeParakeet(text), FakeWhisper()
    stt = ParakeetSTT(STTSettings(warmup=False, **settings), whisper, model=model)
    stt.load()
    return stt, model, whisper


def test_transcribe_returns_text_language_and_confidence():
    stt, model, whisper = make()
    assert stt.transcribe(ONE_SECOND) == Transcript("Hola Umi, ¿cómo estás?", "es", round(float(np.exp(-0.2)), 3), 1.0, 1000)
    assert model.heard == [16000] and whisper.calls == 0


@pytest.mark.parametrize("text, lang", [("Can you open the door?", "en"), ("Cambia a Steam", "es"), ("Umi, inicia Discord.", "es"),
                                        ("Umi, sierra Spotify.", "es"), ("Steam", "?")])
def test_the_language_comes_from_the_words(text, lang):
    stt, _, _ = make(text)
    assert stt.transcribe(ONE_SECOND).lang == lang


@pytest.mark.parametrize("heard, fixed", [
    ("Omi, abre Steam.", "Umi, abre Steam."), ("Hey Umy, open Brave.", "Hey Umi, open Brave."),
    ("Boomy switch to brave.", "Umi switch to brave."), ("Hey! Oomie!", "Hey! Umi!"), ("Gumi cierra todo.", "Umi cierra todo."),
    ("Уми.", "Umi."), ("Buenas noches, omi.", "Buenas noches, Umi."), ("Umi, hola", "Umi, hola"),
    ("Mi amigo Omi vino ayer.", "Mi amigo Omi vino ayer."), ("Homie, what's up?", "Homie, what's up?"),
])
def test_her_name_is_put_right_where_she_is_called(heard, fixed):
    assert fix_her_name(heard) == fixed


@pytest.mark.parametrize("text", ["", "  ", "Привет, как дела", "Καλημέρα"])
def test_what_it_cannot_hear_goes_to_whisper(text):
    stt, _, whisper = make(text)
    assert stt.transcribe(ONE_SECOND).text == "Umi, abre Steam." and whisper.calls == 1


def test_a_lone_umi_from_whisper_is_noise_when_parakeet_heard_nothing():
    stt, _, whisper = make("")                          # PC, 2026-12-31: hiss and hum came out as "Umi"
    whisper.text = "Umi."
    assert stt.transcribe(ONE_SECOND).text == ""
    whisper.text = "Umi, para."
    assert stt.transcribe(ONE_SECOND).text == "Umi, para."
    stt, _, whisper = make("Умный")                     # it heard words, so Whisper's answer counts
    whisper.text = "Umi."
    assert stt.transcribe(ONE_SECOND).text == "Umi."


def test_spanish_and_accents_are_the_latin_alphabet():
    assert not other_alphabet("¿Qué año, ñandú, 1ª vez? Über!") and other_alphabet("Уми")


def test_loops_and_credits_come_back_empty_and_a_click_makes_no_call():
    for text in ("No, " * 110, "Gracias por ver el video."):
        stt, _, whisper = make(text)
        assert stt.transcribe(ONE_SECOND).text == "" and whisper.calls == 0
    stt, model, _ = make()
    assert stt.transcribe(b"\x00\x00" * 800).text == "" and model.heard == []


def test_load_runs_int8_on_the_cpu_from_the_models_folder(monkeypatch):
    asked = {}

    def load_model(name, **kw):
        asked.update(kw, name=name)
        return SimpleNamespace(with_timestamps=lambda: FakeParakeet())

    monkeypatch.setitem(sys.modules, "onnx_asr", SimpleNamespace(load_model=load_model))
    monkeypatch.setitem(sys.modules, "onnxruntime", SimpleNamespace(SessionOptions=SimpleNamespace))
    ParakeetSTT(STTSettings(), FakeWhisper()).load()
    assert asked["name"] == "nemo-parakeet-tdt-0.6b-v3" and asked["quantization"] == "int8"
    assert asked["providers"] == ["CPUExecutionProvider"] and asked["sess_options"].intra_op_num_threads == 4
    assert asked["path"] == parakeet.REPO_DIR / "models" / "parakeet"


def test_whisper_listens_for_her_name_and_stands_in(monkeypatch):
    whisper = FakeWhisper()
    monkeypatch.setattr(parakeet, "WhisperSTT", lambda settings: whisper)
    monkeypatch.setattr(ParakeetSTT, "load", lambda self: None)
    talking, asleep = load_hearing(STTSettings())
    assert isinstance(talking, ParakeetSTT) and asleep is whisper and talking.backup is whisper
    assert load_hearing(STTSettings(engine="whisper")) == (whisper, whisper)

    def broken(self):
        raise OSError("no model")

    monkeypatch.setattr(ParakeetSTT, "load", broken)
    assert load_hearing(STTSettings()) == (whisper, whisper)
