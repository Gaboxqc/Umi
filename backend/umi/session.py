"""One WebSocket connection's conversation: contract section 3 on top of the engines (task B5).

    mic frames ─► VAD ─► speech-to-text ─► TurnManager ─► LLM ─► reply.segment ─► TTS ─► audio.chunk

``VoiceSession`` gets every client message (``handle_message``) and mic frame (``handle_audio``) and
sends core messages through ``send``. It owns:

- the VAD for this connection, and what to do with its events (turn rules 3 and 4):
  ``speech_start`` cancels every unprotected turn; ``speech_pause`` transcribes the utterance so far
  and starts a speculative turn (``transcript.partial``); ``speech_end`` transcribes the whole
  utterance (``transcript.final``) and commits it, keeping the speculative turn when the words match.
- the voice: one worker speaks the segments in order, ``audio.chunk`` by ``audio.chunk`` as the TTS
  makes them (contract v0.4), and drops
  the rest of a turn once it is cancelled or interrupted.
- her memory (contract section 7): ``#remember`` facts of a protected turn pass the filter
  (``memory.check_fact``), go into the store and out as ``memory.saved``; ``memory.list`` and
  ``memory.forget`` from the app. A session without a store (``Engines.memory`` None) remembers nothing.
- the avatar ``state``: listening while the user talks, thinking until her first audio, speaking
  until the client has played the last segment, then idle.
- the carry (``stt_carry``): when the user goes on talking after a ``speech_end`` and her reply was
  not protected yet, rule 3 cancels that reply and its voice turn; the words are kept and sent in
  front of the next transcript, so nothing the user said is lost.

Speech-to-text and TTS are blocking; they run in worker threads. Engines without a voice or hearing
(``Engines.tts`` / ``stt`` None) leave a text-only session: then a turn is protected when its first
``reply.segment`` is sent (contract section 4, rule 2).
"""
from __future__ import annotations

import asyncio
import base64
import logging
import threading
import time
import uuid
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from umi import CONTRACT_VERSION, stt_carry
from umi.engines.tts import AudioClip, pause_after_ms
from umi.engines.vad import SPEECH_END, SPEECH_PAUSE, SPEECH_START, VadEvent
from umi import history as saved_history
from umi.audio import MAX_MUTE_S
from umi.commands import Command, duration, read as read_command
from umi.confirm import (PENDING_S, SHUTDOWN_S, Pending, aborted_note, ask_note, done_note, dropped_note, is_cancel,
                         is_yes, maybe_noise, unclear_note)
from umi.language import detect_lang
from umi.memory import check_fact, is_greeting
from umi.tools import (ToolError, asked_for, forget_not_found_note, keep_said_clock, PC_TOOLS, SOUND_TOOLS, did_note, pc_note,
                       parse_timer, parse_tool, sound_note, timer_note)
from umi.reply_parser import DEFAULT_EMOTION, Segment
from umi.settings import Settings
from umi.wake import heard_name, said_more
from umi.turns import (CANCELLED, DONE, ENDED, ERROR, GENERATING, INTERRUPTED, QUEUED, Turn, TurnManager,
                       asks_to_recall)

log = logging.getLogger("umi.session")

Send = Callable[[dict], Awaitable[None]]
MODES = ("normal", "gaming", "sleep")
SLEEP_NOTE = "(Done: you're going to sleep now. Say good night in a few words.)"


@dataclass
class Engines:
    """What a session talks with. ``tts`` / ``stt`` are None when they didn't load (``problems``
    says why); ``make_vad`` makes one VAD per connection."""

    llm: Any
    system_prompt: str
    grammar: str | None = None
    tts: Any | None = None
    stt: Any | None = None
    wake_stt: Any | None = None         # listens for her name while she sleeps; None: ``stt`` does
    make_vad: Callable[[], Any] | None = None
    problems: list[str] = field(default_factory=list)
    memory: Any | None = None           # MemoryStore, opened; None: she remembers nothing
    memory_problem: str | None = None   # why there is no store (sent as memory_unavailable)
    assistant_name: str = "Umi"
    pc: Any | None = None               # umi.pc.PC: her hands on the PC (T2); None off Windows
    audio: Any | None = None            # umi.audio.Audio: the volume and the mic (T5); None off Windows


@dataclass
class _Utterance:
    """One stretch of user speech, from speech_start to speech_end."""

    version: int
    spec_id: str | None = None          # the latest speculative turn
    spec_text: str | None = None
    committed: bool = False


@dataclass
class _Committed:
    turn: Turn
    text: str                           # what was sent, carry included


class VoiceSession:
    def __init__(self, engines: Engines, settings: Settings, send: Send):
        self.engines = engines
        self.settings = settings
        self._send = send
        mem = settings.memory
        self._history_turns = mem.history_turns if mem.enabled else 0
        past = saved_history.load(mem.history_path, self._history_turns)
        self.turns = TurnManager(engines.llm, engines.system_prompt, grammar=engines.grammar,
                                 max_tokens=settings.llm.max_tokens, emit=self._turn_event,
                                 on_segment=self._on_segment, on_metadata=self._on_metadata,
                                 lang_hint=settings.turns.lang_hint, lang_retry=settings.turns.lang_retry,
                                 split_sentences=settings.turns.split_sentences,
                                 recall=self._recall, user_name=settings.user_name, past=past,
                                 max_history_chars=settings.turns.max_history_chars, comfort=settings.turns.comfort_note,
                                 clock=datetime.now if settings.turns.time_note else None,
                                 pause_for_voice_ms=settings.turns.pause_for_voice_ms if engines.tts else 0)
        self.vad = engines.make_vad() if (engines.stt is not None and engines.make_vad) else None
        self.mic_on = False
        self.mode = "normal"
        self.client: str | None = None
        self._state: tuple[str, str] | None = None
        self._version = 0                       # bumped on every speech_start: stale STT is dropped
        self._utt: _Utterance | None = None
        self._committed: _Committed | None = None
        self._carry = ""
        self._stt_chain: asyncio.Task | None = None   # STT jobs run one after another, in order
        self._tasks: set[asyncio.Task] = set()
        self._speech: asyncio.Queue[tuple[Turn, Segment]] = asyncio.Queue()
        self._voice_task: asyncio.Task | None = None
        self._audio_sent: dict[str, int] = {}   # turn_id → sentences with audio sent
        self._times: dict[str, dict[str, float]] = {}   # turn_id → stage times, for the timing log
        self._speech_end_at: float | None = None
        self._hearing_s = 0.0               # how long the last speech-to-text took, for the timing log
        self._closed = False
        self._timers: dict[str, tuple[asyncio.Task, str, datetime]] = {}   # id → task, label, due
        self._pending: Pending | None = None    # T4 (D2): the one action waiting for the user's yes
        self._shutdown_until: float | None = None   # T4: a shutdown's countdown ends (loop time)
        self._answered: dict[str, str] = {}     # turn_id → the action its yes ran (her reply can't ask again)
        self._muted: asyncio.Task | None = None     # T5: the mic is muted; this task unmutes it when time is up
        self._sleep = asyncio.sleep                 # the mute timer's clock (tests use a fake one)
        # Stage E (S0): asleep she only listens for her name; quiet for sleep.after_min, she falls asleep
        self._clock: Callable[[], float] = time.monotonic   # the quiet clock (tests use a fake one)
        self._active_at = self._clock()
        self._quiet_task: asyncio.Task | None = None   # not in _tasks: it runs as long as the session does
        self._quiet_wait = asyncio.sleep        # the quiet watcher's own wait (tests use a fake one)
        self._ignored = 0                       # sounds heard while asleep that weren't her name
        self._handlers = {
            "hello": self._on_hello, "ping": self._on_ping, "mic.set": self._on_mic_set,
            "user.text": self._on_user_text, "playback.started": self._on_playback_started,
            "playback.finished": self._on_playback_finished, "playback.stopped": self._on_playback_stopped,
            "interrupt": self._on_interrupt, "mode.set": self._on_mode_set,
            "memory.list": self._on_memory_list, "memory.forget": self._on_memory_forget,
            "mic.unmute": self._on_mic_unmute,
        }

    # ------------------------------------------------------------------ client messages

    async def handle_message(self, msg: dict) -> None:
        kind = msg.get("type")
        try:
            handler = self._handlers.get(kind) if isinstance(kind, str) else None
            if handler is None:
                await self._error("unknown_message", f"'{kind}' is not a contract message")
                return
            await handler(msg)
        except _BadMessage as err:
            await self._error("bad_message", f"{kind}: {err}")

    async def _on_hello(self, msg: dict) -> None:
        self.client = msg.get("client")
        if msg.get("contract") != CONTRACT_VERSION:
            await self._error("contract_mismatch", f"core speaks contract {CONTRACT_VERSION}")
        for problem in self.engines.problems:
            await self._error("voice_unavailable", problem)
        if self.engines.memory_problem:
            await self._error("memory_unavailable", self.engines.memory_problem)
        self._state = None
        await self._set_state("sleeping" if self.mode == "sleep" else "idle")
        if self._quiet_task is None and self.settings.sleep.after_min > 0:
            self._quiet_task = asyncio.create_task(self._fall_asleep_when_quiet(), name="quiet")
            self._quiet_task.add_done_callback(_log_failure)

    async def _on_ping(self, msg: dict) -> None:
        await self._send({"type": "pong"})

    async def _on_mic_set(self, msg: dict) -> None:
        on = _field(msg, "on", bool)
        if on and self.vad is None:
            await self._error("voice_unavailable", "speech-to-text isn't loaded, so the mic can't be used")
        self.mic_on = on and self.vad is not None
        if not self.mic_on and self.vad is not None:
            self.vad.reset()
            self._version += 1                  # drop any transcription still running
            self._utt = None
            if self._state and self._state[0] == "listening":
                await self._set_state("idle")

    async def _on_user_text(self, msg: dict) -> None:
        text = _field(msg, "text", str).strip()
        turn_id = msg.get("turn_id") or None
        if not text:
            raise _BadMessage("empty text")
        self._carry, self._committed = "", None     # typed: what was said aloud before is dropped
        self._spawn(self._typed(text, turn_id or str(uuid.uuid4())))

    async def _typed(self, text: str, turn_id: str) -> None:
        self._active_at = self._clock()
        if self.mode == "sleep":                # S0: typing to her wakes her
            await self._wake("typed")
        if self._muted is not None:             # A9: typing to her turns the mic back on
            await self._unmute("typed")
        await self.turns.user_text(text, turn_id, note=await self._before_reply(text, turn_id))

    async def _on_mic_unmute(self, msg: dict) -> None:
        """The app's Unmute button (T5)."""
        if self._muted is not None:
            await self._unmute("the app's button")

    async def _before_reply(self, text: str, turn_id: str) -> str | None:
        """Before she answers: the user's answer to her question (T4), then a PC command in their words. What
        happened goes to her as a note after their words."""
        notes = [await self._answer(text, turn_id)]
        if turn_id not in self._answered:
            notes.append(await self._command(text, turn_id))
        return "\n".join(n for n in notes if n) or None

    async def _on_playback_started(self, msg: dict) -> None:
        turn_id, seq = _field(msg, "turn_id", str), _field(msg, "seq", int)
        await self.turns.playback_started(turn_id, seq)
        turn = self.turns.find(turn_id)
        if turn is not None and turn.protected:
            if self._committed is not None and self._committed.turn is turn:
                self._carry = ""                # her reply is protected: the words are in history
            if turn.status not in (CANCELLED, INTERRUPTED, ERROR):
                seg = next((s for s in turn.segments if s.seq == seq), None)
                await self._set_state("speaking", seg.emotion if seg else DEFAULT_EMOTION)

    async def _on_playback_finished(self, msg: dict) -> None:
        turn_id, seq = _field(msg, "turn_id", str), _field(msg, "seq", int)
        await self.turns.playback_finished(turn_id, seq)
        turn = self.turns.find(turn_id)
        if turn is not None and turn.status == DONE and seq + 1 >= self._audio_sent.get(turn_id, 0) \
                and self._speaking_turn() is None:
            await self._set_state("idle")

    async def _on_playback_stopped(self, msg: dict) -> None:
        turn_id, seq = _field(msg, "turn_id", str), _field(msg, "seq", int)
        await self.turns.playback_stopped(turn_id, seq, str(msg.get("last_words") or ""))

    async def _on_interrupt(self, msg: dict) -> None:
        await self.turns.interrupt()

    async def _on_mode_set(self, msg: dict) -> None:
        mode = _field(msg, "mode", str)
        if mode not in MODES:
            raise _BadMessage(f"mode must be one of {', '.join(MODES)}")
        if mode == "sleep":
            await self._go_to_sleep("app")
        elif self.mode == "sleep":
            await self._wake("app", mode)
        else:
            self.mode = mode                    # "gaming" acts like "normal" (v0.13): the T7 pause covers games

    # ------------------------------------------------------------------ sleep and wake (Stage E, S0)

    async def _go_to_sleep(self, why: str) -> None:
        """Asleep (v0.13): the mic stays on, but she only listens for her name; nothing she half-heard goes on."""
        if self.mode == "sleep":
            return
        self.mode = "sleep"
        if self.vad is not None:
            self.vad.reset()
        self._version += 1
        self._utt, self._carry, self._committed = None, "", None
        self._ignored = 0
        log.info("asleep (%s)", why)
        await self._send({"type": "mode.changed", "mode": "sleep", "reason": why})
        await self._set_state("sleeping")

    async def _wake(self, why: str, mode: str = "normal") -> None:
        if self.mode != "sleep":
            return
        self.mode = mode
        self._active_at = self._clock()
        if self.vad is not None:
            self.vad.reset()
        log.info("awake (%s; %d other sounds ignored while asleep)", why, self._ignored)
        await self._send({"type": "mode.changed", "mode": "normal", "reason": why})
        self._state = None
        await self._set_state("idle")

    async def _fall_asleep_when_quiet(self, check_s: float = 30.0) -> None:
        """No user turn for sleep.after_min, nothing playing, nothing waiting: she falls asleep (v0.13)."""
        after_s = self.settings.sleep.after_min * 60
        while not self._closed:
            await self._quiet_wait(min(check_s, after_s))
            if self.mode == "sleep" or self._clock() - self._active_at < after_s:
                continue
            if self._idle() and self._pending is None and self._muted is None and self._shutdown_until is None:
                await self._go_to_sleep("quiet")

    async def _sleep_after_reply(self, turn_id: str, wait_s: float = 60.0) -> None:
        """"A dormir": her short good-night plays first, then she sleeps."""
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline and not self._closed:
            await asyncio.sleep(0.25)
            turn = self.turns.find(turn_id)
            if turn is not None and turn.status in ENDED and self._idle():
                break
        if not self._closed:
            await self._go_to_sleep("asked")

    async def _on_vad_asleep(self, event: VadEvent) -> None:
        """Asleep: a short sound goes to Whisper to hear whether it's her name; anything longer is dropped unheard."""
        if event.kind != SPEECH_END:
            return
        if event.audio_ms > self.settings.sleep.wake_max_s * 1000:
            self._ignored += 1
            return
        self._queue_stt(self._wake_check(event.audio, self._version))

    async def _wake_check(self, audio: bytes, version: int) -> None:
        wake_stt = self.engines.wake_stt
        heard = await self._transcribe(audio, wake_stt)
        if self.mode != "sleep" or version != self._version:
            return
        name = heard_name(heard.text) if heard is not None else None
        if heard is None or name is None:
            self._ignored += 1
            return
        await self._wake(f"name, heard {name!r}")
        if said_more(heard.text):             # "Umi, ¿qué hora es?": answered as a normal turn
            if wake_stt is not None and wake_stt is not self.engines.stt:     # the ear for her name isn't the best one
                better = await self._transcribe(audio)
                heard = better if better is not None and better.text else heard
            turn_id = str(uuid.uuid4())
            lang = heard.lang if heard.lang in ("es", "en") else (self.turns.languages.last or "?")
            await self._send({"type": "transcript.final", "turn_id": turn_id, "text": heard.text, "lang": lang})
            note = await self._before_reply(heard.text, turn_id)
            turn = await self.turns.voice_turn(heard.text, heard.lang, turn_id=turn_id, note=note)
            self._committed = _Committed(turn, heard.text)

    # ------------------------------------------------------------------ microphone

    async def handle_audio(self, frame: bytes) -> None:
        if not self.mic_on or self.vad is None:
            return
        event = self.vad.process(frame)
        if event is None:
            return
        if self.mode == "sleep":
            await self._on_vad_asleep(event)
        else:
            await self._on_vad(event)

    async def _on_vad(self, event: VadEvent) -> None:
        if event.kind == SPEECH_START:
            self._version += 1
            if event.resumed and self._utt is not None:
                self._utt.version = self._version
            else:
                self._utt = _Utterance(self._version)
            c = self._committed
            if c is not None and not c.turn.protected and c.turn.status in (QUEUED, GENERATING, DONE):
                # rule 3 is about to cancel her unprotected reply: keep what the user said
                self._carry = stt_carry.note_force_commit("", c.text, protected=False)
            self._committed = None
            await self._set_state("listening")
            await self.turns.speech_started()
        elif event.kind == SPEECH_PAUSE and self._utt is not None:
            self._speech_end_at = time.perf_counter() - self.settings.turns.speculative_pause_ms / 1000
            self._queue_stt(self._speculate(self._utt, self._utt.version, event.audio))
        elif event.kind == SPEECH_END and self._utt is not None:
            self._speech_end_at = time.perf_counter() - self.settings.turns.commit_pause_ms / 1000
            utt, self._utt = self._utt, None
            self._queue_stt(self._commit(utt, utt.version, event.audio))

    def _queue_stt(self, coro) -> None:
        previous = self._stt_chain

        async def job():
            if previous is not None:
                await asyncio.gather(previous, return_exceptions=True)
            await coro

        self._stt_chain = self._spawn(job())

    async def _transcribe(self, audio: bytes, stt: Any | None = None):
        try:
            stt = stt or self.engines.stt
            assert stt is not None                # audio only reaches here when hearing loaded
            started = time.perf_counter()
            heard = await asyncio.to_thread(stt.transcribe, audio)
            self._hearing_s = time.perf_counter() - started
            return heard
        except Exception as err:  # noqa: BLE001 - a bad clip must not end the session
            log.exception("speech-to-text failed")
            await self._error("stt_error", str(err))
            return None

    async def _speculate(self, utt: _Utterance, version: int, audio: bytes) -> None:
        """Rule 4, short pause: start her reply early; the user may still go on."""
        if self._awaiting_answer():
            return              # T4: a yes or a cancel is decided on the final words, not a guess at them
        heard = await self._transcribe(audio)
        if heard is None or not heard.text or version != self._version or utt.committed:
            return
        text = stt_carry.with_carry(self._carry, heard.text)
        if self.engines.pc is not None and read_command(text, self.engines.pc.known) is not None:
            return              # a PC command runs on the final words only
        utt.spec_id, utt.spec_text = str(uuid.uuid4()), text
        await self._send({"type": "transcript.partial", "turn_id": utt.spec_id, "text": text})
        await self.turns.voice_turn(text, heard.lang, turn_id=utt.spec_id)

    async def _commit(self, utt: _Utterance, version: int, audio: bytes) -> None:
        """Rule 4, long pause: the user's turn is final."""
        heard = await self._transcribe(audio)
        utt.committed = True
        if heard is None or not heard.text:
            if self._utt is None and self._state and self._state[0] == "listening":
                await self._set_state("idle")   # noise, a cough: nothing was said
            return
        text = stt_carry.with_carry(self._carry, heard.text)
        if version != self._version:
            # The user started talking again while this was being transcribed: keep the words
            # for the next utterance instead of answering over them.
            self._carry = stt_carry.note_force_commit("", text, protected=False)
            return
        spec = self.turns.find(utt.spec_id) if utt.spec_id else None
        alive = spec is not None and spec.status in (QUEUED, GENERATING, DONE)
        lang = heard.lang if heard.lang in ("es", "en") else (self.turns.languages.last or "?")
        if alive and spec is not None and (spec.protected or utt.spec_text == text):
            turn_id = spec.turn_id                # the speculative turn stands
        else:
            turn_id = str(uuid.uuid4())
        self._mark(turn_id, "final")
        log.info("turn %s: hearing %.2f s for %.1f s of audio", turn_id[:8], self._hearing_s, len(audio) / 32000)
        self._active_at = self._clock()
        await self._send({"type": "transcript.final", "turn_id": turn_id, "text": text, "lang": lang})
        if alive and spec is not None and spec.protected and turn_id == spec.turn_id:
            turn = spec
        else:
            note = await self._before_reply(text, turn_id)
            turn = await self.turns.voice_turn(text, heard.lang, turn_id=turn_id, note=note)
        self._committed = _Committed(turn, text)
        if self._state and self._state[0] == "listening" and self._utt is None:
            await self._set_state("thinking")

    # ------------------------------------------------------------------ turns and voice

    async def _turn_event(self, msg: dict) -> None:
        await self._send(msg)
        kind = msg["type"]
        if kind == "turn.begin":
            self._mark(msg["turn_id"], "begin")
            if not self._listening():
                await self._set_state("thinking")
        elif kind == "turn.end":
            status = msg["status"]
            self._save_history()
            if status in (CANCELLED, INTERRUPTED, ERROR) or self.engines.tts is None:
                if not self._listening() and self._speaking_turn() is None and not self._busy():
                    await self._set_state("idle")

    async def _on_segment(self, turn: Turn, seg: Segment) -> None:
        self._mark(turn.turn_id, "segment")
        if self.engines.tts is None:
            if seg.seq == 0:
                await self.turns.playback_started(turn.turn_id, 0)   # text only: protect now
            return
        if self._voice_task is None:
            self._voice_task = asyncio.create_task(self._voice_worker(), name="voice")
        self._speech.put_nowait((turn, seg))

    async def _voice_worker(self) -> None:
        while True:
            turn, seg = await self._speech.get()
            try:
                if not turn.cancel.is_set():
                    await self._speak(turn, seg)
            except Exception as err:  # noqa: BLE001
                log.exception("TTS failed")
                await self._error("tts_error", str(err), turn.turn_id)
            finally:
                self._speech.task_done()

    async def _speak(self, turn: Turn, seg: Segment) -> None:
        """One sentence: audio.chunks as the TTS makes them, then the ``last`` one (contract v0.4)."""
        lang = detect_lang(seg.text)
        if lang not in ("es", "en"):
            lang = turn.lang or self.turns.languages.last or "en"
        if seg.seq == 0:
            self._mark(turn.turn_id, "tts")
        stop = threading.Event()
        watcher = asyncio.create_task(_set_when(turn.cancel, stop))
        loop = asyncio.get_running_loop()
        made: asyncio.Queue = asyncio.Queue()

        def produce() -> None:          # in a worker thread
            try:
                for clip in _clips(self.engines.tts, seg, lang, stop):
                    loop.call_soon_threadsafe(made.put_nowait, clip)
            except BaseException as err:  # noqa: BLE001 - handed to the event loop
                loop.call_soon_threadsafe(made.put_nowait, err)
            finally:
                loop.call_soon_threadsafe(made.put_nowait, _END)

        producer = asyncio.ensure_future(asyncio.to_thread(produce))
        index = 0
        try:
            while (item := await made.get()) is not _END:
                if isinstance(item, BaseException):
                    raise item
                if turn.cancel.is_set() or not item.pcm16:
                    continue                # cancelled: the thread stops at its next chunk
                await self._send_chunk(turn, seg, index, item, last=False)
                index += 1
        finally:
            watcher.cancel()
            await asyncio.gather(producer, return_exceptions=True)
        if not turn.cancel.is_set():
            # Ends the sentence. A sentence with nothing to say aloud is just this empty chunk,
            # so the client's playback.started for it can still protect the turn.
            await self._send_chunk(turn, seg, index, AudioClip(b"", 24000), last=True)

    async def _send_chunk(self, turn: Turn, seg: Segment, index: int, clip: AudioClip, *, last: bool) -> None:
        if index == 0:
            self._audio_sent[turn.turn_id] = self._audio_sent.get(turn.turn_id, 0) + 1
            if seg.seq == 0:
                self._mark(turn.turn_id, "audio")
                self._log_timing(turn.turn_id)
        if seg.seq == 0 and (last if self.settings.turns.pause_until == "sentence" else index == 0):
            # The LLM was paused after the first segment so the voice had the GPU (B7): let it go on.
            self.turns.voice_started(turn.turn_id)
        await self._send({
            "type": "audio.chunk", "turn_id": turn.turn_id, "seq": seg.seq, "index": index,
            "emotion": seg.emotion, "mime": "audio/wav",
            "audio_b64": base64.b64encode(clip.wav_bytes()).decode("ascii") if clip.pcm16 else "",
            "duration_ms": clip.duration_ms, "last": last, "pause_after_ms": pause_after_ms(seg.emotion)})

    # ------------------------------------------------------------------ timing log

    def _mark(self, turn_id: str, what: str) -> None:
        self._times.setdefault(turn_id, {}).setdefault(what, time.perf_counter())

    def _log_timing(self, turn_id: str) -> None:
        """One line per turn: where the time from the end of the user's words went (B7)."""
        t = self._times.get(turn_id, {})
        end = self._speech_end_at
        parts = []
        if end is not None and "final" in t:
            parts.append(f"words→final {t['final'] - end:.2f} s")
        elif "begin" in t:
            parts.append("speculative start")
        if "begin" in t and "segment" in t:
            parts.append(f"LLM first sentence {t['segment'] - t['begin']:.2f} s")
        if "tts" in t and "audio" in t:
            parts.append(f"TTS first chunk {t['audio'] - t['tts']:.2f} s")
        if "segment" in t and "tts" in t:
            parts.append(f"voice queue {t['tts'] - t['segment']:.2f} s")
        if end is not None and t["audio"] > end:
            parts.append(f"words→first audio {t['audio'] - end:.2f} s")
        else:                                   # say why there is no voice-to-voice figure
            parts.append("no end of speech yet" if end is None else f"audio {end - t['audio']:.2f} s before the end of speech")
        log.info("turn %s: %s", turn_id[:8], " · ".join(parts))
        if len(self._times) > 50:
            for old in list(self._times)[:-20]:
                del self._times[old]

    # ------------------------------------------------------------------ state

    def _listening(self) -> bool:
        return self._utt is not None

    def _busy(self) -> bool:
        return any(t.status in (QUEUED, GENERATING) for t in self.turns.turns)

    def _speaking_turn(self) -> Turn | None:
        """A turn whose audio the client has started and not finished."""
        for turn in reversed(self.turns.turns):
            if turn.status in (DONE, GENERATING) and turn.protected and self.engines.tts is not None:
                sent = self._audio_sent.get(turn.turn_id, 0)
                if len(turn.finished) < max(sent, len(turn.segments)):
                    return turn
        return None

    async def _set_state(self, state: str, emotion: str = DEFAULT_EMOTION) -> None:
        if self.mode == "sleep" and state != "sleeping":
            return
        if self._state == (state, emotion):
            return
        self._state = (state, emotion)
        await self._send({"type": "state", "state": state, "emotion": emotion})

    # ------------------------------------------------------------------ memory (contract section 7)

    async def _on_metadata(self, turn: Turn, remember: list[str], tools: list[str]) -> None:
        """Turn rule 6: called once, only for a protected, fully generated turn."""
        if remember and self.engines.memory is not None:
            self._spawn(self._remember(turn.turn_id, remember, turn.text if turn.source != "proactive" else None))
        for line in tools[:1]:                       # contract section 8: zero or one per reply
            await self._run_tool(turn, line)

    # ------------------------------------------------------------------ tools (contract section 8)

    async def _run_tool(self, turn: Turn, line: str) -> None:
        turn_id = turn.turn_id
        try:
            call = parse_tool(line)
        except ToolError as err:
            log.warning("turn %s: tool line ignored (%s): %r", turn_id[:8], err, line)
            return
        if call is None:
            return
        if (call.name in PC_TOOLS or call.name in SOUND_TOOLS or call.name == "shutdown") and turn_id in self._answered:
            log.info("turn %s: tool %s %r ignored: the core already read this turn's command", turn_id[:8],
                     call.name, call.argument)
            return
        if (call.name in ("shutdown", "close") and turn.source != "proactive" and turn_id not in self._answered
                and not asked_for(call.name, turn.text) and self._yes_to_her_question(turn, call.name)):
            # T4 PC check: she asked "¿Seguro?" without the tool line, then wrote it on the reply to "sí".
            # The user asked for it one turn before and has now said yes, so it runs, as a confirmed action.
            log.info("turn %s: tool %s %r confirmed by this yes", turn_id[:8], call.name, call.argument)
            self._answered[turn_id] = call.name
            self._spawn(self._run_confirmed(call.name, call.argument, turn.text))
            return
        if turn.source == "proactive" or not asked_for(call.name, turn.text):
            log.info("turn %s: tool %s %r ignored: not asked for in %r", turn_id[:8], call.name,
                     call.argument, turn.text)
            return
        if call.name in ("shutdown", "close") and self._answered.get(turn_id) in ("shutdown", "close"):
            log.info("turn %s: tool %s ignored: this turn's yes already ran it", turn_id[:8], call.name)
            return
        log.info("turn %s: tool %s %r", turn_id[:8], call.name, call.argument)
        if call.name == "timer":
            await self._set_timer(turn_id, keep_said_clock(call.argument, turn.text))
        elif call.name == "forget":
            self._spawn(self._forget(turn_id, call.argument))
        elif call.name in PC_TOOLS:
            self._spawn(self._pc(turn, call.name, call.argument))
        elif call.name in SOUND_TOOLS:
            self._spawn(self._sound_line(turn, call.name, call.argument))
        elif call.name == "shutdown":
            if self.engines.pc is None:
                log.warning("pc: shutdown → unavailable (not on Windows) · words %r", turn.text)
                self._spawn(self._say_proactively(pc_note("shutdown", "failed") or ""))
            else:
                self._spawn(self._ask_first(turn, "shutdown", ""))

    async def _pc(self, turn: Turn, action: str, said: str) -> None:
        """T2/T3 (contract section 8): open, switch, close, minimize_all, close_all. Every outcome is logged
        (A10); one that didn't simply work becomes a bracketed note she says in her own words (A11)."""
        if self.engines.pc is None:
            log.warning("pc: %s %r → unavailable (not on Windows) · words %r", action, said, turn.text)
            await self._say_proactively(pc_note(action, "failed", said) or "")
            return
        method = getattr(self.engines.pc, action)
        result = await asyncio.to_thread(method, said) if said else await asyncio.to_thread(method)
        detail = result.app or ", ".join(result.choices)
        if result.count:
            detail = f"{detail}, {result.count} windows" if detail else f"{result.count} windows"
        if result.why:
            detail = f"{detail}: {result.why}" if detail else result.why
        log.info("pc: %s %r → %s %s· words %r", action, said, result.status,
                 f"({detail}) " if detail else "", turn.text)
        if result.status == "ask_first":
            await self._ask_first(turn, action, result.app)
            return
        note = pc_note(action, result.status, result.app or said, result.choices)
        if note:
            await self._say_proactively(note)

    # ------------------------------------------------------------------ T4: a yes first (design D2)

    def _awaiting_answer(self) -> bool:
        now = asyncio.get_running_loop().time()
        return ((self._pending is not None and now < self._pending.expires)
                or (self._shutdown_until is not None and now < self._shutdown_until))

    async def _ask_first(self, turn: Turn, action: str, app: str) -> None:
        """Hold the action until the user's next words (one at a time: a new one replaces the old)."""
        self._hold(action, app, turn.text)
        if "?" not in turn.assistant_text():          # her line didn't ask: she must, before anything happens
            await self._say_proactively(ask_note(action, app, self.settings.user_name))

    async def _command(self, text: str, turn_id: str) -> str | None:
        """A PC command in the user's own words (Gabox's choice, 2026-12-19): run it now, or hold it for a yes,
        and return what she is told. None when the words hold no command."""
        pc = self.engines.pc
        command = await asyncio.to_thread(read_command, text, pc.known if pc is not None else _no_app)
        if command is None:
            return None
        if command.action == "sleep":           # Stage E (S0): she says good night, then sleeps
            self._answered[turn_id] = "sleep"
            log.info("sleep · words %r (read by the core)", text)
            self._spawn(self._sleep_after_reply(turn_id))
            return SLEEP_NOTE
        if command.action in ("volume", "mute_mic", "unmute_mic"):
            if self.engines.audio is None:
                return None
            self._answered[turn_id] = command.action
            return await self._sound(command, text)
        if pc is None:
            return None
        self._answered[turn_id] = command.action
        action, app = command.action, command.app
        if action == "shutdown":
            self._hold("shutdown", "", text)
            return ask_note("shutdown", "", self.settings.user_name)
        if action in ("open", "switch"):
            result = await asyncio.to_thread(pc.open, app, False)
            if result.status == "opened":
                self._spawn(self._watch(result.app))
        elif action == "close":
            result = await asyncio.to_thread(pc.close, app)
            if result.status == "ask_first":
                self._hold("close", result.app, text)
                return ask_note("close", result.app, self.settings.user_name)
        else:
            result = await asyncio.to_thread(getattr(pc, action))
        detail = result.app or ", ".join(result.choices) or (f"{result.count} windows" if result.count else "")
        log.info("pc: %s %r → %s %s· words %r (read by the core)", action, app, result.status,
                 f"({detail}) " if detail else "", text)
        return (did_note(action, result.status, result.app, result.count)
                or pc_note(action, result.status, result.app or app, result.choices))

    def _hold(self, action: str, app: str, words: str, wait_s: float = PENDING_S) -> None:
        if self._pending is not None:
            log.info("pc: %s %r dropped: %s asked for instead", self._pending.action, self._pending.app, action)
        self._pending = Pending(action, app, asyncio.get_running_loop().time() + wait_s)
        log.info("pc: %s %r → waiting for a yes · words %r", action, app, words)

    async def _watch(self, name: str) -> None:
        pc = self.engines.pc
        if pc is None:
            return
        result = await asyncio.to_thread(pc.watch, name)
        if result.why:
            log.warning("pc: open %r → %s: %s", name, result.status, result.why)
        if result.status == "failed":
            await self._say_proactively(pc_note("open", "failed", name) or "")

    def _yes_to_her_question(self, turn: Turn, action: str) -> bool:
        """This turn's words are a yes, and the user turn before it asked for ``action`` and got a question."""
        if not is_yes(turn.text) or (action == "shutdown" and maybe_noise(turn.text)):
            return False
        before = [t for t in self.turns.turns if t.source in ("text", "voice") and t is not turn
                  and t.status not in (CANCELLED, ERROR) and self.turns.turns.index(t) < self.turns.turns.index(turn)]
        if not before:
            return False
        last = before[-1]
        return asked_for(action, last.text) and "?" in last.assistant_text()

    async def _run_confirmed(self, action: str, argument: str, words: str) -> None:
        """Run a confirmed action found on the yes turn, then tell her what happened (her reply came first)."""
        pc = self.engines.pc
        if action == "shutdown":
            ok = pc is not None and await asyncio.to_thread(pc.shutdown, SHUTDOWN_S)
            if ok:
                self._shutdown_until = asyncio.get_running_loop().time() + SHUTDOWN_S
            log.info("pc: shutdown → %s (in %d s) · words %r", "started" if ok else "failed", SHUTDOWN_S, words)
            await self._say_proactively(done_note("shutdown", "", "ok" if ok else "failed"))
            return
        result = await asyncio.to_thread(pc.close, argument, True) if pc is not None else None
        status = result.status if result is not None else "failed"
        log.info("pc: close %r → %s (after a yes) · words %r", argument, status, words)
        if status in ("several", "not_found"):
            await self._say_proactively(pc_note("close", status, argument, result.choices if result else []) or "")
        elif status != "closed":
            await self._say_proactively(done_note("close", argument, status))

    async def _answer(self, text: str, turn_id: str) -> str | None:
        """The user's words after she asked: run the pending action on a yes, drop it otherwise, and stop a
        running shutdown on a cancel word. Returns the note for her reply, or None."""
        now = asyncio.get_running_loop().time()
        pc = self.engines.pc
        if self._shutdown_until is not None and now < self._shutdown_until and is_cancel(text):
            self._shutdown_until = None
            ok = pc is not None and await asyncio.to_thread(pc.abort_shutdown)
            log.info("pc: shutdown cancelled → %s · words %r", "ok" if ok else "failed", text)
            return aborted_note(ok)
        pending, self._pending = self._pending, None
        if pending is None:
            return None
        if now >= pending.expires:
            log.info("pc: %s %r expired: no answer in %.0f s", pending.action, pending.app, PENDING_S)
            return None
        if pending.action == "mute_mic":           # she asked how long (A9): the answer is the duration
            seconds = duration(text, bare_minutes=True)
            if not seconds or is_cancel(text):
                log.info("pc: mute_mic → dropped: no duration in %r", text)
                return None
            self._answered[turn_id] = "mute_mic"
            return await self._sound(Command("mute_mic", seconds=seconds), text)
        if not is_yes(text):
            log.info("pc: %s %r → cancelled (no yes) · words %r", pending.action, pending.app, text)
            return dropped_note(pending.action, pending.app)
        self._answered[turn_id] = pending.action
        if pending.action == "shutdown" and maybe_noise(text):
            self._hold("shutdown", "", text)
            return unclear_note(self.settings.user_name)
        if pending.action == "shutdown":
            ok = pc is not None and await asyncio.to_thread(pc.shutdown, SHUTDOWN_S)
            if ok:
                self._shutdown_until = now + SHUTDOWN_S
            log.info("pc: shutdown → %s (in %d s) · words %r", "started" if ok else "failed", SHUTDOWN_S, text)
            return done_note("shutdown", "", "ok" if ok else "failed")
        status = "failed"
        if pc is not None:
            status = (await asyncio.to_thread(pc.close, pending.app, True)).status
        log.info("pc: close %r → %s (after a yes) · words %r", pending.app, status, text)
        return done_note("close", pending.app, status)

    # ------------------------------------------------------------------ T5: the volume and the mic

    async def _sound(self, command: Command, words: str) -> str:
        """Change the volume, or mute or unmute the mic; the note she gets. A mute with no time asks how long."""
        audio, action = self.engines.audio, command.action
        if action == "volume":
            level = await asyncio.to_thread(audio.volume, command.amount) if audio is not None else None
            log.info("pc: volume %s → %s · words %r", command.amount,
                     f"{level.now}% (was {level.before}%)" if level else "failed", words)
            return sound_note("volume", level is not None, now=level.now if level else 0,
                              before=level.before if level else 0)
        if action == "unmute_mic":
            ok = await self._unmute("asked", words)
            return sound_note("unmute_mic", ok)
        if not command.seconds:
            self._hold("mute_mic", "", words, wait_s=60)
            return sound_note("mute_mic", True, user_name=self.settings.user_name)
        seconds = min(command.seconds, MAX_MUTE_S)
        ok = audio is not None and await asyncio.to_thread(audio.mute_mic, True)
        until = datetime.now() + timedelta(seconds=seconds)
        log.info("pc: mute_mic %d s → %s · words %r", seconds, f"muted until {until:%H:%M}" if ok else "failed",
                 words)
        if not ok:
            return sound_note("mute_mic", False)
        if self._muted is not None:
            self._muted.cancel()
        self._muted = asyncio.create_task(self._unmute_later(seconds), name="unmute")
        await self._send({"type": "mic.muted", "until": until.astimezone().isoformat(timespec="seconds")})
        return sound_note("mute_mic", True, seconds=seconds, until=f"{until:%H:%M}")

    async def _unmute_later(self, seconds: float) -> None:
        await self._sleep(seconds)
        self._muted = None                      # this task is ending: _unmute must not cancel it
        await self._unmute("time is up")

    async def _unmute(self, why: str, words: str = "", tell_app: bool = True) -> bool:
        if self._muted is not None and self._muted is not asyncio.current_task():
            self._muted.cancel()
        self._muted = None
        audio = self.engines.audio
        ok = audio is not None and await asyncio.to_thread(audio.mute_mic, False)
        log.info("pc: unmute_mic (%s) → %s%s", why, "ok" if ok else "failed", f" · words {words!r}" if words else "")
        if tell_app and not self._closed:
            await self._send({"type": "mic.unmuted"})
        return ok

    async def _sound_line(self, turn: Turn, action: str, argument: str) -> None:
        """Her ``#tool: volume`` / ``mute_mic`` line, for words the core didn't read (the fallback)."""
        if action == "volume":
            how = argument.lower().strip().rstrip("%")
            if how not in ("up", "down") and not (how.isdigit() and int(how) <= 100):
                log.warning("turn %s: volume ignored: bad level %r", turn.turn_id[:8], argument)
                return
            command = Command("volume", amount=str(int(how)) if how.isdigit() else how)
        else:
            command = Command("mute_mic", seconds=duration(argument, bare_minutes=True))
        note = await self._sound(command, turn.text)
        if "Done:" not in note:
            await self._say_proactively(note)

    async def _set_timer(self, turn_id: str, argument: str) -> None:
        try:
            timer = parse_timer(argument, datetime.now().astimezone())
        except ToolError as err:
            log.warning("turn %s: timer ignored (%s): %r", turn_id[:8], err, argument)
            return
        if any(label.casefold() == timer.label.casefold() for _, label, _ in self._timers.values()):
            log.info("turn %s: timer ignored: %r is already set", turn_id[:8], timer.label)
            return
        if len(self._timers) >= self.settings.turns.max_timers:
            log.warning("turn %s: timer ignored: already %d timers", turn_id[:8], len(self._timers))
            return
        timer_id = str(uuid.uuid4())
        task = asyncio.create_task(self._timer(timer_id, timer.label, timer.seconds), name=f"timer-{timer.label}")
        self._timers[timer_id] = (task, timer.label, timer.due)
        await self._send({"type": "timer.set", "id": timer_id, "label": timer.label,
                          "due_at": timer.due.isoformat(timespec="seconds")})

    async def _timer(self, timer_id: str, label: str, seconds: float) -> None:
        try:
            await asyncio.sleep(seconds)
            self._timers.pop(timer_id, None)
            log.info("timer %r went off", label)
            await self._send({"type": "timer.fired", "id": timer_id, "label": label})
            await self._wake("timer")           # a timer still rings while she sleeps (v0.13)
            await self._say_proactively(timer_note(label, self.settings.user_name))
        except asyncio.CancelledError:
            self._timers.pop(timer_id, None)
            raise

    async def _forget(self, turn_id: str, argument: str) -> None:
        store = self.engines.memory
        if store is None:
            return
        fact, sim = await asyncio.to_thread(store.closest, argument)
        if fact is None or sim < self.settings.memory.forget_threshold:
            log.info("turn %s: nothing to forget for %r (closest %.2f: %r)", turn_id[:8], argument, sim,
                     fact.text if fact else None)
            await self._say_proactively(forget_not_found_note(argument))
            return
        await asyncio.to_thread(store.forget, fact.id)
        log.info("turn %s: memory %d forgotten by voice (%.2f): %r", turn_id[:8], fact.id, sim, fact.text)
        await self._send({"type": "memory.forgotten", "id": fact.id, "fact": fact.text})

    def _not_idle(self) -> str | None:
        """Why she can't speak up now (None: nobody is talking, nothing is being said or waiting to be heard)."""
        if self._listening():
            return "the user is talking"
        if self._busy():
            return "a reply is being written"
        speaking = self._speaking_turn()
        if speaking is not None:
            return f"turn {speaking.turn_id[:8]} is still being played ({len(speaking.finished)} of " \
                   f"{max(self._audio_sent.get(speaking.turn_id, 0), len(speaking.segments))} sentences finished)"
        unheard = next((t for t in self.turns.turns if t.status == DONE and not t.protected), None)
        if unheard is not None:
            return f"turn {unheard.turn_id[:8]} hasn't been heard yet"
        return None

    def _idle(self) -> bool:
        return self._not_idle() is None

    async def _say_proactively(self, note: str, wait_s: float = 120.0) -> None:
        """Start a proactive turn once the conversation is idle (gives up after ``wait_s``)."""
        deadline = time.monotonic() + wait_s
        why = self._not_idle()
        if why:
            log.info("proactive turn waits: %s", why)
        while why:
            if self._closed:
                return
            if time.monotonic() > deadline:
                log.warning("proactive turn dropped after %.0f s (%s): %r", wait_s, why, note)
                return
            await asyncio.sleep(0.25)
            why = self._not_idle()
        if not self._closed:
            turn = await self.turns.proactive(note)
            log.info("turn %s: proactive turn: %r", turn.turn_id[:8], note)

    async def _remember(self, turn_id: str, facts: list[str], said: str | None = None) -> None:
        if said and asks_to_recall(said):
            # A question about what she remembers tells her nothing new (Stage E0: "¿Te acuerdas de cómo se
            # llama mi gato?" → "#remember: User has a cat named Toby", from the dog in her notes).
            log.info("turn %s: not remembered (a memory question): %r", turn_id[:8], facts)
            return
        for fact in facts:
            reason = check_fact(fact, user_name=self.settings.user_name,
                                assistant_name=self.engines.assistant_name,
                                system_prompt=self.engines.system_prompt, said=said)
            if reason:
                log.info("turn %s: not remembered (%s): %r", turn_id[:8], reason, fact)
                continue
            if self.engines.memory is None:
                return
            try:
                saved = await asyncio.to_thread(self.engines.memory.add, fact, turn_id)
            except Exception:  # noqa: BLE001 - a failed save must not end the conversation
                log.exception("turn %s: couldn't save %r", turn_id[:8], fact)
                continue
            if saved.unchanged:
                log.info("turn %s: memory %d already says %r", turn_id[:8], saved.fact.id, saved.fact.text)
                continue
            if saved.updated:
                log.info("turn %s: memory %d rewritten: %r → %r", turn_id[:8], saved.fact.id,
                         saved.replaced, saved.fact.text)
            else:
                log.info("turn %s: memory %d saved: %r", turn_id[:8], saved.fact.id, saved.fact.text)
            await self._send({"type": "memory.saved", "id": saved.fact.id, "fact": saved.fact.text,
                              "updated": saved.updated})

    def _save_history(self) -> None:
        """C5: the recent conversation survives a restart."""
        if self._history_turns <= 0:
            return
        try:
            saved_history.save(self.settings.memory.history_path, self.turns.history(), self._history_turns)
        except OSError:
            log.exception("couldn't save the conversation history")

    async def _recall(self, text: str) -> list[str]:
        """Rule 8: the facts that fit the user's words, for the memory block (none without a store)."""
        store = self.engines.memory
        if store is None:
            return []
        if is_greeting(text, (self.engines.assistant_name, self.settings.user_name)):
            return []
        t = time.perf_counter()
        hits = await asyncio.to_thread(store.search, text)
        if hits:
            log.info("memory: %d fact(s) in %.0f ms: %s", len(hits), (time.perf_counter() - t) * 1000,
                     "; ".join(f"{h.fact.text} ({h.score:.2f})" for h in hits))
        return [h.fact.text for h in hits]

    async def _on_memory_list(self, msg: dict) -> None:
        store = self.engines.memory
        if store is None:
            await self._error("memory_unavailable", self.engines.memory_problem or "memory is off")
            return
        facts = await asyncio.to_thread(store.list)
        await self._send({"type": "memory.items", "facts": [f.item() for f in facts]})

    async def _on_memory_forget(self, msg: dict) -> None:
        fact_id = _field(msg, "id", int)
        store = self.engines.memory
        if store is None:
            await self._error("memory_unavailable", self.engines.memory_problem or "memory is off")
            return
        fact = await asyncio.to_thread(store.forget, fact_id)
        if fact is None:
            await self._error("memory_not_found", f"no memory with id {fact_id}")
            return
        log.info("memory %d forgotten: %r", fact.id, fact.text)
        await self._send({"type": "memory.forgotten", "id": fact.id, "fact": fact.text})

    async def _error(self, code: str, message: str, turn_id: str | None = None) -> None:
        msg = {"type": "error", "code": code, "message": message}
        if turn_id:
            msg["turn_id"] = turn_id
        await self._send(msg)

    # ------------------------------------------------------------------ lifecycle

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        task.add_done_callback(_log_failure)
        return task

    async def drain(self) -> None:
        """Wait until nothing is running: transcriptions, generations and queued speech."""
        while True:
            if self._tasks:
                await asyncio.gather(*list(self._tasks), return_exceptions=True)
                continue
            await self.turns.wait_idle()
            if self._voice_task is not None:
                await self._speech.join()
            if not self._tasks and not self.turns._tasks:
                return

    async def close(self) -> None:
        self._save_history()
        if self._muted is not None:             # never leave the mic muted when the app goes away
            await self._unmute("the app disconnected", tell_app=False)
        self._closed = True
        if self._quiet_task is not None:
            self._quiet_task.cancel()
            await asyncio.gather(self._quiet_task, return_exceptions=True)
        for task, _, _ in list(self._timers.values()):
            task.cancel()
        self._version += 1
        await self.turns.close()
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._voice_task is not None:
            self._voice_task.cancel()
            await asyncio.gather(self._voice_task, return_exceptions=True)


def _no_app(name: str) -> bool:
    return False


class _BadMessage(ValueError):
    pass


def _field(msg: dict, name: str, kind: type):
    value = msg.get(name)
    if kind is int and isinstance(value, bool) or not isinstance(value, kind):
        raise _BadMessage(f"'{name}' must be {kind.__name__}")
    return value


async def _set_when(event: asyncio.Event, flag: threading.Event) -> None:
    await event.wait()
    flag.set()


_END = object()


def _clips(tts, seg: Segment, lang: str, stop: threading.Event):
    """The sentence's audio as it is made: streamed chunks when the engine can, else one clip."""
    if hasattr(tts, "stream"):
        yield from tts.stream(seg.text, seg.emotion, lang, cancel=stop)
    else:
        yield tts.synthesize(seg.text, seg.emotion, lang)


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("session task failed", exc_info=task.exception())


__all__ = ["Engines", "VoiceSession", "ENDED"]
