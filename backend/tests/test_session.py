"""Tests for backend/umi/session.py: the voice flow of contract section 3 with fake engines (task B5)."""
from __future__ import annotations

import asyncio
import base64
import io
import threading
import wave

from fastapi.testclient import TestClient
from test_turns import FakeLLM, run
from test_vad import LoudIsSpeech, frames, quiet, tone

from umi.app import create_app
from umi.engines.stt import Transcript
from umi.engines.tts import AudioClip
from umi.engines.vad import SileroVAD
from umi.session import Engines, VoiceSession
from umi.settings import Settings
from umi.turns import interruption_prefix

R_EN = '[happy]"Hey, good to see you!" [teasing]"Did you miss me?"'
R_ES = '[happy]"¡Hola!" [teasing]"¿Me extrañaste?"'


class FakeSTT:
    """Hears the scripted texts in order, one per call (the last one again when they run out).
    An utterance with a pause is two calls: the speculative one and the final one."""

    def __init__(self, *texts, lang="en"):
        self.texts = list(texts) or ["Hello Umi"]
        self.lang = lang
        self.calls: list[int] = []            # audio ms per call

    def transcribe(self, pcm16, sample_rate=16000, language=None):
        self.calls.append(round(len(pcm16) / 32))
        text = self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]
        return Transcript(text, self.lang if text else "?", 0.9, 0.99, self.calls[-1])


def plain_settings() -> Settings:
    """Settings without the B7 pause: FakeLLM plays whole scripts and doesn't model a prefill.
    test_the_llm_waits_until_the_first_sentence_is_voiced covers the pause."""
    settings = Settings()
    settings.turns.pause_for_voice_ms = 0
    settings.memory.enabled = False         # never open the real data/memory.db from a test
    return settings


class FakeTTS:
    def __init__(self, gate: threading.Event | None = None):
        self.calls: list[tuple[str, str, str]] = []
        self.gate = gate

    def synthesize(self, text, emotion, language):
        self.calls.append((text, emotion, language))
        if self.gate is not None:
            self.gate.wait(5)
        return AudioClip(b"\1\0" * 2400, 24000)  # 100 ms


def make_vad():
    vad = SileroVAD(model=LoudIsSpeech())
    vad.load()
    return vad


class Client:
    """A fake client around one VoiceSession."""

    def __init__(self, *scripts, heard=(), lang="en", voice=True, hearing=True, gate=None, settings=None):
        self.llm = FakeLLM(*scripts)
        self.stt = FakeSTT(*heard, lang=lang)
        self.tts = FakeTTS(gate)
        engines = Engines(self.llm, "You are Umi.", tts=self.tts if voice else None,
                          stt=self.stt if hearing else None, make_vad=make_vad if hearing else None,
                          problems=[] if voice and hearing else ["Umi's voice didn't load: test"])
        self.got: list[dict] = []
        self.session = VoiceSession(engines, settings or plain_settings(), self._receive)

    async def _receive(self, msg):
        self.got.append(msg)

    async def say(self, **msg):
        await self.session.handle_message(msg)

    async def talk(self, pcm):
        for frame in frames(pcm):
            await self.session.handle_audio(frame)

    async def start(self):
        await self.say(type="hello", client="main", contract="0.14")
        await self.say(type="mic.set", on=True)

    def of(self, kind, **match):
        return [m for m in self.got if m["type"] == kind and all(m.get(k) == v for k, v in match.items())]

    def states(self):
        return [m["state"] for m in self.of("state")]


def test_a_spoken_turn_end_to_end():
    async def main():
        c = Client(R_EN, heard=["Hello Umi, how are you?"])
        await c.start()
        await c.talk(tone(640) + quiet(1200))
        await c.session.drain()

        partial, = c.of("transcript.partial")
        final, = c.of("transcript.final")
        begin, = c.of("turn.begin")
        assert partial["turn_id"] == final["turn_id"] == begin["turn_id"]   # the speculative turn stood
        assert final == {"type": "transcript.final", "turn_id": begin["turn_id"],
                         "text": "Hello Umi, how are you?", "lang": "en"}
        assert begin["source"] == "voice"
        assert [m["seq"] for m in c.of("reply.segment")] == [0, 1]
        audio = c.of("audio.chunk")
        assert [(a["seq"], a["index"], a["emotion"], a["last"]) for a in audio] == [
            (0, 0, "happy", False), (0, 1, "happy", True), (1, 0, "teasing", False), (1, 1, "teasing", True)]
        with wave.open(io.BytesIO(base64.b64decode(audio[0]["audio_b64"]))) as w:
            assert w.getframerate() == 24000 and w.getnframes() == 2400
        assert audio[0]["duration_ms"] == 100 and audio[0]["pause_after_ms"] > 0 and audio[0]["mime"] == "audio/wav"
        assert audio[1]["audio_b64"] == "" and audio[1]["duration_ms"] == 0       # the end of the sentence
        assert c.of("turn.end") == [{"type": "turn.end", "turn_id": begin["turn_id"], "status": "done"}]
        assert c.tts.calls == [("Hey, good to see you!", "happy", "en"), ("Did you miss me?", "teasing", "en")]
        assert len(c.stt.calls) == 2 and c.stt.calls[1] > c.stt.calls[0] - 1    # pause, then the end
        assert c.llm.requests[0][-1]["content"].startswith("Hello Umi, how are you?")
        assert c.states() == ["idle", "listening", "thinking"]

        tid = begin["turn_id"]
        await c.say(type="playback.started", turn_id=tid, seq=0)
        assert c.session.turns.find(tid).protected
        await c.say(type="playback.finished", turn_id=tid, seq=0)
        await c.say(type="playback.started", turn_id=tid, seq=1)
        await c.say(type="playback.finished", turn_id=tid, seq=1)
        assert [(m["state"], m["emotion"]) for m in c.of("state")][3:] == [
            ("speaking", "happy"), ("speaking", "teasing"), ("idle", "neutral")]
        await c.session.close()
    run(main())


def test_talking_on_after_a_short_pause_cancels_the_speculative_turn():
    async def main():
        c = Client(R_ES, R_ES, heard=["Hola Umi", "Hola Umi, ¿qué tal?"], lang="es")
        await c.start()
        await c.talk(tone(640) + quiet(600))       # short pause: speculative turn starts
        await c.session.drain()
        first, = c.of("turn.begin")
        await c.talk(tone(640))                     # ...and the user goes on
        assert c.of("turn.end", turn_id=first["turn_id"])[-1]["status"] == "cancelled"
        await c.talk(quiet(1200))
        await c.session.drain()

        final, = c.of("transcript.final")
        assert final["text"] == "Hola Umi, ¿qué tal?" and final["lang"] == "es"
        assert final["turn_id"] != first["turn_id"]
        assert c.of("turn.end", turn_id=final["turn_id"])[0]["status"] == "done"
        # the cancelled turn left no trace in what the LLM sees
        last = c.llm.requests[-1]
        assert [m["role"] for m in last] == ["system", "user"]
        assert last[-1]["content"].startswith("Hola Umi, ¿qué tal?")
        assert c.stt.calls[-1] > 1200                # the final transcript covers both halves
        await c.session.close()
    run(main())


def test_barge_in_marks_the_turn_interrupted_and_notes_it_next_time():
    async def main():
        c = Client(R_EN, R_EN, heard=["Tell me a story"] * 2 + ["Wait, stop"])
        await c.start()
        await c.talk(tone(640) + quiet(1200))
        await c.session.drain()
        tid = c.of("turn.begin")[0]["turn_id"]
        await c.say(type="playback.started", turn_id=tid, seq=0)
        await c.say(type="playback.finished", turn_id=tid, seq=0)
        await c.say(type="playback.started", turn_id=tid, seq=1)

        await c.talk(tone(320))                      # the user talks over her
        assert c.of("turn.end", turn_id=tid, status="interrupted") == []   # protected: not cancelled
        await c.say(type="playback.stopped", turn_id=tid, seq=1, last_words="Did you")
        assert c.of("turn.end", turn_id=tid)[-1]["status"] == "interrupted"
        await c.talk(quiet(1200))
        await c.session.drain()

        last = c.llm.requests[-1]
        assert last[-2] == {"role": "assistant", "content": '[happy]"Hey, good to see you!" [teasing]"Did you..."'}
        assert last[-1]["content"].startswith(interruption_prefix("Did you") + "Wait, stop")
        await c.session.close()
    run(main())


def test_going_on_after_the_commit_carries_the_first_words():
    async def main():
        c = Client(R_EN, R_EN, heard=["I went to the store"] * 2 + ["and they were out of milk"])
        await c.start()
        await c.talk(tone(640) + quiet(1200))       # committed; her reply is ready but unplayed
        await c.session.drain()
        first = c.of("turn.begin")[0]["turn_id"]
        await c.talk(tone(640) + quiet(1200))       # the user goes on
        await c.session.drain()

        assert c.of("turn.end", turn_id=first)[-1]["status"] == "cancelled"
        final = c.of("transcript.final")[-1]
        assert final["text"] == "I went to the store and they were out of milk"
        last = c.llm.requests[-1]
        assert [m["role"] for m in last] == ["system", "user"]
        assert last[-1]["content"].startswith("I went to the store and they were out of milk")

        # once her reply is protected, nothing is carried any more
        tid = final["turn_id"]
        await c.say(type="playback.started", turn_id=tid, seq=0)
        assert c.session._carry == ""
        await c.session.close()
    run(main())


def test_noise_that_says_nothing_makes_no_turn():
    async def main():
        c = Client(heard=[""])
        await c.start()
        await c.talk(tone(320) + quiet(1200))
        await c.session.drain()
        assert c.of("turn.begin") == [] and c.of("transcript.final") == []
        assert c.states() == ["idle", "listening", "idle"]
        await c.session.close()
    run(main())


def test_a_cancelled_turn_is_not_spoken_any_further():
    async def main():
        gate = threading.Event()
        c = Client(R_EN, R_ES, gate=gate)
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Tell me something")
        for _ in range(200):                         # until the first sentence is being spoken
            if c.tts.calls:
                break
            await asyncio.sleep(0.01)
        await c.say(type="user.text", turn_id="t2", text="Actually, hola")
        await asyncio.sleep(0.05)
        gate.set()
        await c.session.drain()
        assert c.of("turn.end", turn_id="t1")[-1]["status"] == "cancelled"
        assert c.of("audio.chunk", turn_id="t1") == []
        assert [(a["seq"], a["last"]) for a in c.of("audio.chunk", turn_id="t2")] == [
            (0, False), (0, True), (1, False), (1, True)]
        await c.session.close()
    run(main())


class StreamingTTS(FakeTTS):
    """Makes each sentence as three 100 ms chunks, like faster-qwen3-tts's stream."""

    def __init__(self, gate=None):
        super().__init__(gate)
        self.stopped = 0

    def stream(self, text, emotion, language, cancel=None):
        self.calls.append((text, emotion, language))
        for k in range(3):
            if cancel is not None and cancel.is_set():
                self.stopped += 1
                return
            if k == 1 and self.gate is not None:
                self.gate.wait(5)
            yield AudioClip(bytes([k + 1, 0]) * 2400, 24000)


def test_the_voice_streams_chunk_by_chunk():
    async def main():
        c = Client(R_EN)
        c.session.engines.tts = c.tts = StreamingTTS()
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Hi")
        await c.session.drain()
        chunks = c.of("audio.chunk", turn_id="t1")
        assert [(a["seq"], a["index"], a["last"]) for a in chunks] == [
            (0, 0, False), (0, 1, False), (0, 2, False), (0, 3, True),
            (1, 0, False), (1, 1, False), (1, 2, False), (1, 3, True)]
        assert [base64.b64decode(a["audio_b64"])[44] for a in chunks[:3]] == [1, 2, 3]   # in order
        await c.session.close()
    run(main())


def test_cancelling_stops_the_stream_mid_sentence():
    async def main():
        gate = threading.Event()
        c = Client(R_EN, R_ES)
        c.session.engines.tts = c.tts = StreamingTTS(gate)
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Tell me something")
        for _ in range(200):                         # until the first chunk is out
            if c.of("audio.chunk", turn_id="t1"):
                break
            await asyncio.sleep(0.01)
        await c.say(type="user.text", turn_id="t2", text="Actually, hola")
        await asyncio.sleep(0.05)
        gate.set()
        await c.session.drain()
        assert [a["index"] for a in c.of("audio.chunk", turn_id="t1")] == [0]   # no more, no last
        assert c.tts.stopped >= 1
        assert c.of("audio.chunk", turn_id="t2")[-1]["last"] is True
        await c.session.close()
    run(main())


def test_text_only_protects_on_the_first_segment():
    async def main():
        c = Client(R_EN, voice=False, hearing=False)
        await c.say(type="hello", client="main", contract="0.14")
        assert c.of("error")[0]["code"] == "voice_unavailable"
        await c.say(type="mic.set", on=True)
        assert c.of("error")[-1]["code"] == "voice_unavailable" and not c.session.mic_on
        await c.say(type="user.text", turn_id="t1", text="Hi")
        await c.session.drain()
        assert c.session.turns.find("t1").protected
        assert c.of("audio.chunk") == [] and c.of("turn.end")[0]["status"] == "done"
        assert c.states()[-1] == "idle"
        await c.session.close()
    run(main())


def test_bad_and_unknown_messages_get_errors():
    async def main():
        c = Client()
        await c.say(type="segment")
        await c.say(type="playback.started", turn_id="t1")
        await c.say(type="user.text", turn_id="t1", text="   ")
        await c.say(type="mode.set", mode="party")
        await c.say(type="hello", client="main", contract="0.2")
        assert [e["code"] for e in c.of("error")] == ["unknown_message", "bad_message", "bad_message",
                                                       "bad_message", "contract_mismatch"]
        await c.say(type="ping")
        assert c.got[-1] == {"type": "pong"}
        await c.session.close()
    run(main())


def test_asleep_she_hears_only_her_name():
    """v0.13 (Stage E, S0): asleep the mic stays on; a short sound that isn't her name is dropped unanswered,
    "Umi" wakes her, and nothing she heard asleep is shown."""
    async def main():
        c = Client(R_EN, heard=["What a day", "Umi"])
        await c.start()
        await c.say(type="mode.set", mode="sleep")
        assert c.states()[-1] == "sleeping" and c.session.mic_on
        assert c.of("mode.changed") == [{"type": "mode.changed", "mode": "sleep", "reason": "app"}]
        await c.talk(tone(640) + quiet(1200))
        await c.session.drain()
        assert len(c.stt.calls) == 1 and c.session.mode == "sleep" and c.session._ignored == 1
        await c.talk(tone(640) + quiet(1200))
        await c.session.drain()
        assert c.session.mode == "normal" and c.states()[-1] == "idle"
        assert c.of("mode.changed")[-1] == {"type": "mode.changed", "mode": "normal", "reason": "name, heard 'umi'"}
        assert c.of("transcript.partial") == c.of("transcript.final") == c.of("turn.begin") == []
        await c.session.close()
    run(main())


def test_her_name_and_a_question_wakes_her_and_gets_an_answer():
    async def main():
        c = Client(R_ES, heard=["Umi, ¿qué hora es?"], lang="es")
        await c.start()
        await c.say(type="mode.set", mode="sleep")
        await c.talk(tone(640) + quiet(1200))
        await c.session.drain()
        final, = c.of("transcript.final")
        assert final["text"] == "Umi, ¿qué hora es?" and c.session.mode == "normal"
        assert len(c.of("turn.begin")) == 1
        await c.session.close()
    run(main())


def test_asleep_whisper_hears_her_name_and_the_question_is_heard_again():
    """Parakeet hears words better but her name worse, so the ear for her name only wakes her (2026-12-31)."""
    async def main():
        c = Client(R_ES, heard=["¿Qué hora es?"], lang="es")
        c.session.engines.wake_stt = ears = FakeSTT("Umi, ke ora es?", lang="es")
        await c.start()
        await c.say(type="mode.set", mode="sleep")
        await c.talk(tone(640) + quiet(1200))
        await c.session.drain()
        assert c.of("transcript.final")[0]["text"] == "¿Qué hora es?" and c.session.mode == "normal"
        assert len(ears.calls) == len(c.stt.calls) == 1
        await c.session.close()
    run(main())


def test_asleep_a_long_sound_is_never_heard():
    async def main():
        c = Client(R_EN, heard=["Umi"])
        await c.start()
        await c.say(type="mode.set", mode="sleep")
        await c.talk(tone(3500) + quiet(1200))            # longer than sleep.wake_max_s: not sent to Whisper
        await c.session.drain()
        assert c.stt.calls == [] and c.session.mode == "sleep" and c.session._ignored == 1
        await c.session.close()
    run(main())


def test_typing_or_the_app_wakes_her():
    async def main():
        c = Client(R_EN)
        await c.start()
        await c.say(type="mode.set", mode="sleep")
        await c.say(type="user.text", turn_id="t1", text="Hello?")
        await c.session.drain()
        assert c.session.mode == "normal" and c.of("mode.changed")[-1]["reason"] == "typed"
        assert len(c.of("turn.begin")) == 1
        await c.say(type="mode.set", mode="sleep")
        await c.say(type="mode.set", mode="gaming")         # v0.13: gaming acts like normal
        assert c.session.mode == "gaming" and c.states()[-1] == "idle"
        assert c.of("mode.changed")[-1] == {"type": "mode.changed", "mode": "normal", "reason": "app"}
        await c.session.close()
    run(main())


def test_a_dormir_says_good_night_then_sleeps():
    async def main():
        c = Client('[affectionate]"Buenas noches, Gabox."', voice=False)
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Umi, a dormir")
        await c.session.drain()
        assert "(Done: you're going to sleep now." in c.llm.requests[0][-1]["content"]
        assert c.session.mode == "sleep" and c.of("mode.changed")[-1]["reason"] == "asked"
        await c.session.close()
    run(main())


class QuietClock:
    """The quiet watcher's clock: ``wait`` moves time on by what it was asked to wait."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    async def wait(self, seconds):
        self.now += seconds
        await asyncio.sleep(0)


def test_she_falls_asleep_after_a_quiet_spell():
    async def main():
        settings = plain_settings()
        settings.sleep.after_min = 1
        c = Client(R_EN, voice=False, settings=settings)
        clock = QuietClock()
        c.session._clock, c.session._quiet_wait = clock, clock.wait
        c.session._active_at = 0.0
        await c.start()
        for _ in range(20):
            await asyncio.sleep(0)
            if c.session.mode == "sleep":
                break
        assert c.session.mode == "sleep" and c.of("mode.changed")[-1]["reason"] == "quiet"
        assert 60 <= clock.now <= 90
        await c.session.close()
    run(main())


def test_no_quiet_watcher_when_after_min_is_0():
    async def main():
        settings = plain_settings()
        settings.sleep.after_min = 0
        c = Client(R_EN, voice=False, settings=settings)
        await c.start()
        assert c.session._quiet_task is None
        await c.session.close()
    run(main())


def test_mic_off_drops_the_utterance():
    async def main():
        c = Client()
        await c.start()
        await c.talk(tone(640))
        await c.say(type="mic.set", on=False)
        await c.talk(quiet(1200))
        await c.session.drain()
        assert c.stt.calls == [] and c.states()[-1] == "idle"
        await c.session.close()
    run(main())


# --------------------------------------------------------------------------- the app


def fake_loader(engines_box):
    async def load(settings):
        engines_box["llm"] = FakeLLM(R_EN)
        return Engines(engines_box["llm"], "You are Umi.", tts=FakeTTS(), stt=FakeSTT(), make_vad=make_vad)
    return load


def receive_until(ws, kind, limit=50):
    got = []
    for _ in range(limit):
        got.append(ws.receive_json())
        if got[-1]["type"] == kind:
            return got
    raise AssertionError(f"no {kind} in {got}")


def test_app_typed_turn_over_the_websocket():
    box = {}
    with TestClient(create_app(plain_settings(), loader=fake_loader(box))) as client:
        assert client.get("/health").json() == {"status": "ok", "contract": "0.14", "voice": True,
                                                "hearing": True, "memory": False}
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "hello", "client": "main", "contract": "0.14"})
            assert ws.receive_json() == {"type": "state", "state": "idle", "emotion": "neutral"}
            ws.send_json({"type": "user.text", "turn_id": "t1", "text": "Hi Umi"})
            got = receive_until(ws, "turn.end")
            kinds = [m["type"] for m in got]
            assert kinds[0] == "turn.begin" and kinds.count("reply.segment") == 2
            assert got[-1] == {"type": "turn.end", "turn_id": "t1", "status": "done"}
            audio = [m for m in got if m["type"] == "audio.chunk"]
            audio += [m for m in receive_until(ws, "audio.chunk") if m["type"] == "audio.chunk"] \
                if not audio else []
            assert (audio[0]["seq"], audio[0]["index"]) == (0, 0)
            ws.send_bytes(b"\0" * 640)              # mic frames are taken (mic is off: ignored)
            ws.send_text("not json")
            assert receive_until(ws, "error")[-1]["code"] == "bad_message"


def test_app_spoken_turn_over_the_websocket():
    box = {}
    with TestClient(create_app(plain_settings(), loader=fake_loader(box))) as client:
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "hello", "client": "main", "contract": "0.14"})
            ws.receive_json()
            ws.send_json({"type": "mic.set", "on": True})
            for frame in frames(tone(640) + quiet(1200)):
                ws.send_bytes(frame)
            got = []
            while not (any(m["type"] == "transcript.final" for m in got)
                       and sum(m["type"] == "audio.chunk" and m["last"] for m in got) == 2):
                got.append(ws.receive_json())
                assert len(got) < 80, got
            final = next(m for m in got if m["type"] == "transcript.final")
            assert final["text"] == "Hello Umi" and final["lang"] == "en"
            assert any(m["type"] == "turn.end" and m["status"] == "done" for m in got)


def test_app_runs_text_only_when_the_voice_fails(monkeypatch):
    import umi.app as app_module

    settings = plain_settings()
    settings.voice = False

    async def fake_llm_loader(s):
        engines = await app_module.load_engines(s)
        engines.llm = FakeLLM(R_EN)
        return engines

    with TestClient(create_app(settings, loader=fake_llm_loader)) as client:
        assert client.get("/health").json()["voice"] is False
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "hello", "client": "main", "contract": "0.14"})
            first = ws.receive_json()
            assert first["type"] == "error" and first["code"] == "voice_unavailable"
            assert "voice: false" in first["message"]


def test_the_llm_waits_until_the_first_sentence_is_voiced():
    """pause_for_voice_ms (B7): the reply's second request starts only after seq 0's last chunk."""
    async def main():
        settings = Settings()
        settings.turns.pause_for_voice_ms = 3000
        c = Client('[happy]"Hey, good to see you!" [sad]"never read"', ' [teasing]"Did you miss me?"',
                   settings=settings)
        c.session.engines.tts = c.tts = StreamingTTS()
        chunks_at_request = []
        inner = c.llm.stream_chat

        def stream_chat(messages, **kw):
            chunks_at_request.append([(m["seq"], m["last"]) for m in c.of("audio.chunk")])
            return inner(messages, **kw)

        c.llm.stream_chat = stream_chat
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Hi")
        await c.session.drain()
        assert [m["text"] for m in c.of("reply.segment")] == ["Hey, good to see you!", "Did you miss me?"]
        assert len(chunks_at_request) == 2
        assert chunks_at_request[0] == []
        assert (0, True) in chunks_at_request[1]            # seq 0 fully voiced before the LLM went on
        assert c.llm.requests[1][-1] == {"role": "assistant", "content": '[happy]"Hey, good to see you!"'}
        await c.session.close()
    run(main())


def test_the_timing_line_gives_words_to_first_audio_for_a_spoken_turn(caplog):
    async def main():
        c = Client(R_EN, heard=["Hello Umi"])
        await c.start()
        await c.talk(tone(640) + quiet(600))       # her speculative reply speaks before the commit
        await c.session.drain()
        await c.talk(quiet(600))
        await c.session.drain()
        await c.session.close()
    with caplog.at_level("INFO", logger="umi.session"):
        run(main())
    lines = [r.getMessage() for r in caplog.records if ": " in r.getMessage() and "LLM first sentence" in r.getMessage()]
    print(lines)
    assert lines and "words→first audio" in lines[0]


def test_a_memory_question_writes_no_memory():
    from umi.session import VoiceSession
    saved = []

    class Store:
        def add(self, fact, turn_id):
            saved.append(fact)

    async def main():
        s = VoiceSession.__new__(VoiceSession)
        s.engines = type("E", (), {"memory": Store(), "assistant_name": "Umi", "system_prompt": ""})()
        s.settings = plain_settings()
        await s._remember("t1", ["User has a cat named Toby"], said="¿Te acuerdas de cómo se llama mi gato?")
    run(main())
    assert saved == []
