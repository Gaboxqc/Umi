"""Tests for backend/umi/engines/vad.py with a fake model (task B4). The real Silero model is checked
too when faster-whisper is installed."""
from __future__ import annotations

import numpy as np
import pytest

from umi.engines.vad import (
    FRAME_BYTES, SAMPLE_RATE, SPEECH_END, SPEECH_PAUSE, SPEECH_START, WINDOW, WINDOW_MS, SileroVAD,
)
from umi.settings import VADSettings

W = WINDOW_MS  # 32 ms


class LoudIsSpeech:
    """Probability from loudness: tone windows are speech (0.9), quiet ones are not (0.05).
    ``probs`` overrides the value for given window numbers."""

    def __init__(self, probs=None):
        self.calls = 0
        self.probs = probs or {}
        self.resets = 0

    def reset(self):
        self.resets += 1

    def __call__(self, window):
        i, self.calls = self.calls, self.calls + 1
        if i in self.probs:
            return self.probs[i]
        return 0.9 if float(np.sqrt(np.mean(window * window))) > 0.02 else 0.05


def tone(ms):
    t = np.arange(int(SAMPLE_RATE * ms / 1000)) / SAMPLE_RATE
    return (0.3 * np.sin(2 * np.pi * 220 * t) * 32767).astype("<i2").tobytes()


def quiet(ms):
    return b"\0\0" * int(SAMPLE_RATE * ms / 1000)


def make(**kw):
    model = kw.pop("model", None) or LoudIsSpeech()
    pauses = {k: kw.pop(k) for k in ("speculative_pause_ms", "commit_pause_ms") if k in kw}
    vad = SileroVAD(VADSettings(**kw), model=model, **pauses)
    vad.load()
    return vad, model


def frames(pcm):
    return [pcm[i:i + FRAME_BYTES] for i in range(0, len(pcm), FRAME_BYTES)]


def run(vad, pcm):
    """Feed 20 ms frames the way the WebSocket does; collect every event."""
    return [e for f in frames(pcm) if (e := vad.process(f)) is not None]


def kinds(events):
    return [(e.kind, e.resumed) if e.kind == SPEECH_START else e.kind for e in events]


def test_the_model_starts_afresh_after_a_quiet_spell_but_never_inside_an_utterance():
    vad, model = make(fresh_after_ms=320)               # 10 windows
    before = model.resets
    run(vad, quiet(1000))
    assert model.resets == before + 3
    run(vad, tone(640))
    during = model.resets
    run(vad, quiet(640))                                # a pause inside the utterance
    assert vad.speaking and model.resets == during
    never, model = make(fresh_after_ms=0)
    before = model.resets
    run(never, quiet(1000))
    assert model.resets == before


def test_one_utterance_start_pause_end_on_the_right_frames():
    vad, _ = make()
    events = run(vad, quiet(480) + tone(1024) + quiet(1500))
    assert kinds(events) == [(SPEECH_START, False), SPEECH_PAUSE, SPEECH_END]
    start, pause, end = events
    assert start.start_ms == 480                          # first speech window
    assert start.at_ms == 480 + 64                        # after min_speech_ms of speech
    speech_end = 480 + 1024
    assert speech_end + 500 <= pause.at_ms < speech_end + 500 + W
    assert speech_end + 900 <= end.at_ms < speech_end + 900 + W
    assert not vad.speaking


def test_utterance_audio_has_pre_speech_and_a_short_tail():
    vad, _ = make()
    end = run(vad, quiet(480) + tone(1024) + quiet(1500))[-1]
    # 200 ms before speech (6 windows) + speech + 200 ms tail
    assert end.audio_ms == pytest.approx(6 * W + 1024 + 6 * W, abs=W)
    assert end.audio[6 * WINDOW * 2: 6 * WINDOW * 2 + 64] == tone(1024)[:64]


def test_a_short_pause_resumes_the_same_utterance():
    vad, _ = make()
    events = run(vad, tone(640) + quiet(640) + tone(640) + quiet(1200))
    assert kinds(events) == [(SPEECH_START, False), SPEECH_PAUSE, (SPEECH_START, True), SPEECH_PAUSE, SPEECH_END]
    first_pause, end = events[1], events[-1]
    assert end.start_ms == events[0].start_ms == events[2].start_ms
    assert end.audio_ms > first_pause.audio_ms + 1000     # both halves


def test_a_long_pause_makes_two_utterances():
    vad, _ = make()
    events = run(vad, tone(640) + quiet(1200) + tone(640) + quiet(1200))
    assert kinds(events) == [(SPEECH_START, False), SPEECH_PAUSE, SPEECH_END] * 2
    assert events[3].start_ms == pytest.approx(640 + 1200, abs=W)


def test_a_click_is_not_speech():
    vad, _ = make(min_speech_ms=96)
    assert run(vad, quiet(300) + tone(40) + quiet(300) + tone(64) + quiet(1000)) == []


def test_hysteresis_keeps_speech_going_between_the_thresholds():
    # windows 0-4 sure speech, then 40 windows at 0.5: below threshold 0.6, above neg_threshold 0.45
    model = LoudIsSpeech({i: 0.95 for i in range(5)} | {i: 0.5 for i in range(5, 45)})
    vad, _ = make(model=model)
    events = run(vad, quiet(45 * W) + quiet(1200))
    assert kinds(events) == [(SPEECH_START, False), SPEECH_PAUSE, SPEECH_END]
    assert events[1].at_ms >= 45 * W + 500                # no pause while at 0.5

    # ... but 0.5 alone never starts speech
    model = LoudIsSpeech({i: 0.5 for i in range(40)})
    vad, _ = make(model=model)
    assert run(vad, quiet(40 * W)) == []


def test_a_soft_onset_is_dated_back():
    # quiet, then 5 windows rising through 0.45-0.57 (a soft "Ho-"), then sure speech
    model = LoudIsSpeech({i: 0.05 for i in range(20)} | {20 + i: 0.5 for i in range(5)}
                         | {25 + i: 0.9 for i in range(20)})
    vad, _ = make(model=model)
    events = run(vad, quiet(45 * W) + quiet(1200))
    start, end = events[0], events[-1]
    assert start.start_ms == round(20 * W)                # not 25 * W, where 0.6 was reached
    assert end.audio_ms == pytest.approx((5 + 25) * W + 6 * W, abs=W)   # 200 ms before the onset
    # the PC take: one window dips to 0.44 just before the start; the lookback bridges it
    pc = [0.14, 0.17, 0.08, 0.13, 0.50, 0.57, 0.56, 0.47, 0.44]
    model = LoudIsSpeech({i: 0.05 for i in range(20)} | {20 + i: p for i, p in enumerate(pc)}
                         | {29 + i: 0.9 for i in range(20)})
    vad, _ = make(model=model)
    assert run(vad, quiet(49 * W))[0].start_ms == round(24 * W)
    # two low windows in a row end the lookback
    model = LoudIsSpeech({i: 0.05 for i in range(20)} | {20: 0.5, 21: 0.3, 22: 0.3, 23: 0.5}
                         | {24 + i: 0.9 for i in range(20)})
    vad, _ = make(model=model)
    assert run(vad, quiet(44 * W))[0].start_ms == round(23 * W)


def test_long_talk_is_cut_at_max_utterance():
    vad, _ = make(max_utterance_s=2.0)
    events = run(vad, tone(3000) + quiet(1200))
    assert [e.kind for e in events][:2] == [SPEECH_START, SPEECH_END]
    assert events[1].forced and events[1].audio_ms == pytest.approx(2000, abs=2 * W)
    assert events[2].kind == SPEECH_START                 # still talking: a new utterance
    assert events[-1].kind == SPEECH_END and not events[-1].forced


def test_pauses_come_from_turn_settings():
    vad, _ = make(speculative_pause_ms=200, commit_pause_ms=400)
    events = run(vad, tone(640) + quiet(600))
    assert [e.kind for e in events] == [SPEECH_START, SPEECH_PAUSE, SPEECH_END]
    assert events[2].at_ms - 640 < 400 + W


def test_big_chunks_give_the_same_events_as_frames():
    pcm = quiet(300) + tone(640) + quiet(640) + tone(640) + quiet(1200)
    a, _ = make()
    b, _ = make()
    by_frame = run(a, pcm)
    by_chunk = b.feed(pcm)
    assert [(e.kind, e.at_ms, e.audio) for e in by_frame] == [(e.kind, e.at_ms, e.audio) for e in by_chunk]
    # process() with one big chunk hands the events out one call at a time
    c, _ = make()
    got = [c.process(pcm)] + [c.process(b"") for _ in range(len(by_chunk))]
    assert [e.kind for e in got if e] == [e.kind for e in by_chunk]


def test_reset_drops_the_utterance_and_the_model_state():
    vad, model = make()
    run(vad, tone(640))
    assert vad.speaking
    vad.reset()
    assert not vad.speaking and model.resets >= 2        # once at start, once now
    assert run(vad, quiet(1200)) == []


def test_process_before_load_is_an_error():
    with pytest.raises(RuntimeError, match="load"):
        SileroVAD().process(quiet(20))


def test_real_silero_model_streams_like_the_batched_one():
    fw = pytest.importorskip("faster_whisper")
    pytest.importorskip("onnxruntime")
    from pathlib import Path

    from faster_whisper.vad import SileroVADModel

    from umi.engines.vad import SileroModel

    path = Path(fw.__file__).parent / "assets" / "silero_vad_v6.onnx"
    rng = np.random.default_rng(1)
    audio = np.frombuffer(tone(1000) + quiet(500), "<i2").astype(np.float32) / 32768
    audio = (audio + 0.003 * rng.standard_normal(len(audio))).astype(np.float32)
    audio = audio[: len(audio) // WINDOW * WINDOW]
    batched = SileroVADModel(str(path))(audio).reshape(-1)
    model = SileroModel(path)
    streamed = [model(w) for w in audio.reshape(-1, WINDOW)]
    assert np.allclose(batched, streamed, atol=1e-5)

    vad = SileroVAD()
    vad.load()
    assert run(vad, quiet(2000)) == []                    # silence is silence
