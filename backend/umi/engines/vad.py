"""VAD engine: when the user starts and stops talking (docs/CONTRACTS.md sections 3, 4 and 6, task B4).

Silero VAD, the ONNX copy that ships with faster-whisper, on the CPU (B0). Microphone audio comes in
as the contract's 20 ms PCM16 frames; Silero scores 512-sample (32 ms) windows, so frames are
buffered into windows here.

    vad = SileroVAD(settings.vad, speculative_pause_ms=500, commit_pause_ms=900)
    vad.load()
    for frame in mic_frames:                # 640 bytes each
        event = vad.process(frame)          # contract interface: VadEvent or None
        if event and event.kind == SPEECH_END:
            stt.transcribe(event.audio)

Events, in the order they come (turn rules 3 and 4):

- ``speech_start``: the user started talking (rule 3 cancels every unprotected turn). It fires
  again with ``resumed=True`` when they go on after a ``speech_pause``.
- ``speech_pause``: a short pause (``speculative_pause_ms``); the core may start a speculative turn
  from ``audio``, the utterance so far.
- ``speech_end``: a long pause (``commit_pause_ms``) or ``max_utterance_s``; ``audio`` is the whole
  utterance, including the parts before any pause.

Speech starts at ``threshold`` and goes on while the probability stays at ``neg_threshold`` or above
(hysteresis, as in OpenAmika's dialog loop), so a word ending near 0.5 doesn't flicker. A soft onset
is dated back the same way: the utterance starts at the first of the windows at ``neg_threshold`` or
above that led up to the start, across at most one window that dips under it (on the PC, one Spanish
line sat at 0.44-0.57 for 160 ms before reaching 0.6).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from umi.settings import VADSettings

SAMPLE_RATE = 16000
FRAME_BYTES = 640               # contract section 3: 20 ms of 16 kHz PCM16
WINDOW = 512                    # Silero at 16 kHz scores fixed 512-sample windows
WINDOW_BYTES = WINDOW * 2
WINDOW_MS = WINDOW * 1000 / SAMPLE_RATE   # 32 ms
CONTEXT = 64                    # samples of the previous window Silero v5+ wants in front
QUIET = 0.15                    # a window under this is no part of a word
ONSET_LOOKBACK = 16             # windows (~0.5 s) a soft onset can be dated back over

SPEECH_START, SPEECH_PAUSE, SPEECH_END = "speech_start", "speech_pause", "speech_end"


@dataclass(frozen=True)
class VadEvent:
    kind: str                   # SPEECH_START | SPEECH_PAUSE | SPEECH_END
    at_ms: int                  # stream time of the event (audio fed so far)
    start_ms: int               # stream time the utterance's speech began
    audio: bytes = b""          # PCM16 of the utterance (pause and end), pre-speech audio included
    resumed: bool = False       # speech_start after a speech_pause: the same utterance goes on
    forced: bool = False        # speech_end because the utterance hit max_utterance_s

    @property
    def audio_ms(self) -> int:
        return round(1000 * len(self.audio) / 2 / SAMPLE_RATE)


class SileroModel:
    """Silero VAD v6 through onnxruntime on the CPU: one 32 ms window in, speech probability out.
    Streaming one window at a time with the carried state matches faster-whisper's batched run."""

    def __init__(self, path: str | Path | None = None):
        import numpy as np
        import onnxruntime

        if path is None:
            import faster_whisper

            path = Path(faster_whisper.__file__).parent / "assets" / "silero_vad_v6.onnx"
        opts = onnxruntime.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        opts.enable_cpu_mem_arena = False
        opts.log_severity_level = 4
        self._np = np
        self._session = onnxruntime.InferenceSession(str(path), providers=["CPUExecutionProvider"],
                                                     sess_options=opts)
        self.reset()

    def reset(self) -> None:
        np = self._np
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._context = np.zeros(CONTEXT, dtype=np.float32)

    def __call__(self, window) -> float:
        np = self._np
        x = np.concatenate([self._context, window]).astype(np.float32)[None, :]
        out, self._h, self._c = self._session.run(None, {"input": x, "h": self._h, "c": self._c})
        self._context = window[-CONTEXT:]
        return float(np.asarray(out).reshape(-1)[0])


class SileroVAD:
    """The ``VAD`` interface (contract section 6). ``model`` scores one float32 window of
    ``WINDOW`` samples; tests pass a fake, ``load()`` makes the Silero one."""

    def __init__(self, settings: VADSettings | None = None, *, speculative_pause_ms: int = 500,
                 commit_pause_ms: int = 900, model: Callable | None = None):
        self.settings = settings or VADSettings()
        self.speculative_pause_ms = speculative_pause_ms
        self.commit_pause_ms = commit_pause_ms
        self._model = model
        s = self.settings
        self._min_windows = max(1, round(s.min_speech_ms / WINDOW_MS))
        self._pre_windows = max(0, round(s.pre_speech_ms / WINDOW_MS))
        self._tail_windows = max(0, round(s.tail_ms / WINDOW_MS))
        self.reset()

    def load(self) -> None:
        if self._model is None:
            self._model = SileroModel()

    def reset(self) -> None:
        """Forget the current utterance (mic turned off, or a new connection)."""
        self._leftover = bytearray()
        self._windows = 0                          # windows scored so far (stream clock)
        # (window, probability) pairs while idle: pre-speech audio and the onset lookback
        self._idle: deque[tuple[bytes, float]] = deque(
            maxlen=self._pre_windows + self._min_windows + ONSET_LOOKBACK)
        self._run = 0                              # consecutive speech windows while idle
        self._quiet = 0                            # consecutive quiet windows while idle, since the model was last reset
        self._utterance: list[bytes] | None = None
        self._start_ms = 0
        self._last_speech = 0                      # index in _utterance of the last speech window
        self._silence = 0                          # silent windows since the last speech
        self._paused = False
        self._pending: deque[VadEvent] = deque()
        self._forget()

    def _forget(self) -> None:
        """The model starts afresh: after a long quiet it misses short words such as "Umi"."""
        if self._model is not None and hasattr(self._model, "reset"):
            self._model.reset()

    @property
    def speaking(self) -> bool:
        """True from speech_start until speech_end."""
        return self._utterance is not None

    def process(self, frame: bytes) -> VadEvent | None:
        """One mic frame in, at most one event out. Contract frames (20 ms) never make more than one
        event; if a bigger chunk does, the rest come out on the next calls."""
        self._pending.extend(self.feed(frame))
        return self._pending.popleft() if self._pending else None

    def feed(self, pcm16: bytes) -> list[VadEvent]:
        """Any amount of PCM16 in, every event it makes out."""
        if self._model is None:
            raise RuntimeError("SileroVAD.load() wasn't called")
        import numpy as np

        self._leftover.extend(pcm16)
        events = []
        while len(self._leftover) >= WINDOW_BYTES:
            raw = bytes(self._leftover[:WINDOW_BYTES])
            del self._leftover[:WINDOW_BYTES]
            window = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
            event = self._window(raw, self._model(window))
            if event is not None:
                events.append(event)
        return events

    # ------------------------------------------------------------------ state machine

    def _ms(self, windows: int) -> int:
        return round(windows * WINDOW_MS)

    def _window(self, raw: bytes, prob: float) -> VadEvent | None:
        self._windows += 1
        s = self.settings
        if self._utterance is None:
            self._idle.append((raw, prob))
            if prob < s.threshold:
                self._run = 0
                self._quiet = self._quiet + 1 if prob < QUIET else 0
                if s.fresh_after_ms and self._ms(self._quiet) >= s.fresh_after_ms:
                    self._quiet = 0
                    self._forget()
                return None
            self._quiet = 0
            self._run += 1
            if self._run < self._min_windows:
                return None
            # Speech. Date the onset back over the soft windows that led up to the run, then keep
            # pre_speech_ms of audio before it.
            # One window may dip under neg_threshold (PC: 0.50 0.57 0.56 0.47 0.44 then 0.63).
            onset = i = len(self._idle) - self._run
            dipped = False
            while i > 0:
                if self._idle[i - 1][1] >= s.neg_threshold:
                    i -= 1
                    onset = i
                elif not dipped and i > 1 and self._idle[i - 2][1] >= s.neg_threshold:
                    dipped = True
                    i -= 1
                else:
                    break
            self._utterance = [w for w, _ in list(self._idle)[max(0, onset - self._pre_windows):]]
            self._start_ms = self._ms(self._windows - (len(self._idle) - onset))
            self._idle.clear()
            self._last_speech = len(self._utterance) - 1
            self._silence, self._paused, self._run = 0, False, 0
            return VadEvent(SPEECH_START, self._ms(self._windows), self._start_ms)

        self._utterance.append(raw)
        if prob >= s.neg_threshold:
            self._last_speech = len(self._utterance) - 1
            self._silence = 0
            if self._paused:
                self._paused = False
                event = VadEvent(SPEECH_START, self._ms(self._windows), self._start_ms, resumed=True)
            else:
                event = None
        else:
            self._silence += 1
            silence_ms = self._ms(self._silence)
            if silence_ms >= self.commit_pause_ms:
                return self._end(forced=False)
            event = None
            if not self._paused and silence_ms >= self.speculative_pause_ms:
                self._paused = True
                event = VadEvent(SPEECH_PAUSE, self._ms(self._windows), self._start_ms, self._audio())
        if self._ms(len(self._utterance)) >= s.max_utterance_s * 1000:
            return self._end(forced=True)
        return event

    def _audio(self) -> bytes:
        """The utterance up to its last speech plus ``tail_ms`` of what followed."""
        assert self._utterance is not None    # only called while an utterance is open
        return b"".join(self._utterance[: self._last_speech + 1 + self._tail_windows])

    def _end(self, *, forced: bool) -> VadEvent:
        event = VadEvent(SPEECH_END, self._ms(self._windows), self._start_ms, self._audio(), forced=forced)
        self._utterance = None
        self._silence, self._paused, self._run = 0, False, 0
        return event
