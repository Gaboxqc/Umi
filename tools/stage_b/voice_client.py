"""Stage B check (task B5): a scripted client holds a spoken exchange with the core over the WebSocket.

It plays WAV files into the core as the microphone (20 ms frames, in real time), acts as the app
would (plays her audio.chunks back to back by waiting their length, sends playback.started /
.finished), and prints what she heard, what she said and how long she took:

    voice-to-voice = end of the user's words → her first audio.chunk arrives

It also counts gaps: a chunk that ran out before the next one arrived (the TTS fell behind).
``--buffer-ms`` holds each sentence until that much audio is in, as the app may do.

Usage (PowerShell, venv active). Start llama-server and the core first:
    tools\\llama.cpp\\llama-server.exe -m models\\Qwen3.5-9B-Q4_K_M.gguf -c 16384 -ngl 99 --jinja --port 8080 --load-mode none --cache-ram 0
    python -m uvicorn umi.app:app --app-dir backend --port 8765
then:
    python tools\\stage_b\\voice_client.py voice\\samples\\hearing\\es_single.wav voice\\samples\\hearing\\en_single.wav
    python tools\\stage_b\\voice_client.py --barge-in voice\\samples\\hearing\\en_single.wav voice\\samples\\hearing\\en_short.wav

``--barge-in`` plays each next clip while she is still speaking: the client stops her audio and sends
playback.stopped with her last words (rule 5). Her audio is saved in ``--out`` to listen to.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import statistics
import sys
import time
import wave
from io import BytesIO
from pathlib import Path


REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from hearing_check import read_wav, speech_span  # noqa: E402
from umi import CONTRACT_VERSION  # noqa: E402
from umi.engines.stt import SAMPLE_RATE, pcm16_to_float  # noqa: E402
from umi.engines.vad import FRAME_BYTES  # noqa: E402

CANCEL_GRACE_S = 4.0   # after a cancelled turn, wait this long for the merged turn of the same clip


class Client:
    def __init__(self, ws, out: Path):
        self.ws = ws
        self.out = out
        self.queue: asyncio.Queue[dict] = asyncio.Queue()   # audio.chunks to play, in order
        self.buffer_ms = 0
        self.buffered: dict[tuple[str, int], list] = {}     # (turn, seq) → [ms in, last seen]
        self.pcm: dict[tuple[str, int], bytearray] = {}
        self.gaps: list[float] = []
        self.sentences: dict[str, int] = {}                 # turn id → reply.segments
        self.played: dict[str, int] = {}                    # turn id → sentences played to the end
        self.speech_end_at: float | None = None             # when the current clip's words ended
        self.reply_to: str | None = None                    # turn id of the current clip's final transcript
        self.at: dict[str, dict[str, float]] = {}           # turn id → first segment / audio / final times
        self.playing: tuple[str, int, str] | None = None    # turn_id, seq, text
        self.texts: dict[tuple[str, int], str] = {}
        self.stop_playback = asyncio.Event()
        self.ended: dict[str, str] = {}
        self.timings: list[dict[str, float]] = []

    async def send(self, **msg):
        await self.ws.send(json.dumps(msg))

    def _mark(self, tid: str, what: str) -> None:
        self.at.setdefault(tid, {}).setdefault(what, time.perf_counter())

    async def receive(self):
        async for raw in self.ws:
            msg = json.loads(raw)
            kind = msg["type"]
            if kind == "audio.chunk":
                tid, key = msg["turn_id"], (msg["turn_id"], msg["seq"])
                if msg["audio_b64"]:
                    self._mark(tid, "audio")
                    with wave.open(BytesIO(base64.b64decode(msg["audio_b64"]))) as w:
                        self.pcm.setdefault(key, bytearray()).extend(w.readframes(w.getnframes()))
                        rate = w.getframerate()
                b = self.buffered.setdefault(key, [0, False])
                b[0] += msg["duration_ms"]
                b[1] = b[1] or msg["last"]
                if msg["last"] and key in self.pcm:
                    with wave.open(str(self.out / f"{tid[:8]}_{msg['seq']}_{msg['emotion']}.wav"), "wb") as w:
                        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
                        w.writeframes(bytes(self.pcm.pop(key)))
                if self.ended.get(tid) not in ("cancelled", "interrupted"):
                    await self.queue.put(msg)
            elif kind == "reply.segment":
                self._mark(msg["turn_id"], "segment")
                self.sentences[msg["turn_id"]] = self.sentences.get(msg["turn_id"], 0) + 1
                self.texts[(msg["turn_id"], msg["seq"])] = msg["text"]
                print(f"  Umi [{msg['emotion']}] {msg['text']}")
            elif kind == "transcript.partial":
                print(f"  (heard so far: {msg['text']})")
            elif kind == "transcript.final":
                self._mark(msg["turn_id"], "final")
                self.reply_to = msg["turn_id"]
                print(f"  You [{msg['lang']}]: {msg['text']}")
            elif kind == "turn.end":
                self.ended[msg["turn_id"]] = msg["status"]
                if msg["status"] != "done":
                    print(f"  (turn {msg['status']})")
                    if self.playing and self.playing[0] == msg["turn_id"]:
                        self.stop_playback.set()
            elif kind == "error":
                print(f"  ERROR {msg['code']}: {msg['message']}")

    async def player(self):
        """Plays chunks back to back; a sentence's pause comes after its last chunk."""
        waiting_since: float | None = None      # when the playing chunk ran out (gap timing)
        while True:
            msg = await self.queue.get()
            tid, seq, key = msg["turn_id"], msg["seq"], (msg["turn_id"], msg["seq"])
            if waiting_since is not None and msg["index"] > 0:
                gap = time.perf_counter() - waiting_since
                if gap > 0.02:
                    self.gaps.append(gap)
            waiting_since = None
            if self.ended.get(tid) in ("cancelled", "interrupted"):
                self.playing = None
                continue
            if msg["index"] == 0:
                while self.buffer_ms and self.buffered[key][0] < self.buffer_ms and not self.buffered[key][1]:
                    await asyncio.sleep(0.01)
                self.playing = (tid, seq, self.texts.get(key, ""))
                self.stop_playback.clear()
                await self.send(type="playback.started", turn_id=tid, seq=seq)
            if self.playing is None or self.playing[:2] != (tid, seq):
                continue                                   # the rest of a stopped sentence
            try:
                await asyncio.wait_for(self.stop_playback.wait(), msg["duration_ms"] / 1000)
                self.playing = None                        # stopped: no playback.finished
                continue
            except asyncio.TimeoutError:
                pass
            if not msg["last"]:
                waiting_since = time.perf_counter()
                continue
            await self.send(type="playback.finished", turn_id=tid, seq=seq)
            self.played[tid] = self.played.get(tid, 0) + 1
            self.playing = None
            await asyncio.sleep(msg["pause_after_ms"] / 1000)

    async def speak(self, pcm: bytes, barge_in: bool):
        """Plays a clip as the mic in real time."""
        audio = pcm16_to_float(pcm)
        _, end = speech_span(audio)
        end_byte = end * 2
        self.reply_to, self.speech_end_at = None, None
        start = time.perf_counter()
        sent_barge = False
        for k, i in enumerate(range(0, len(pcm), FRAME_BYTES)):
            await asyncio.sleep(max(0.0, start + k * 0.02 - time.perf_counter()))
            talking = SAMPLE_RATE * 2 * 0.3 < i < end_byte     # 0.3 s into your words
            if barge_in and not sent_barge and self.playing and talking:
                tid, seq, text = self.playing             # the app hears you over her: stop her
                words = " ".join(text.split()[: max(1, len(text.split()) // 2)])
                self.stop_playback.set()
                await self.send(type="playback.stopped", turn_id=tid, seq=seq, last_words=words)
                print(f"  (you talked over her at: \"{words}\")")
                sent_barge = True
            await self.ws.send(pcm[i:i + FRAME_BYTES])
            if i <= end_byte < i + FRAME_BYTES:
                self.speech_end_at = time.perf_counter()

    async def wait_reply(self, timeout: float, *, until_playing: bool = False) -> None:
        """Until her reply to the clip just played has finished playing (or, with ``until_playing``,
        has started), it ended without audio, or the timeout."""
        deadline = time.perf_counter() + timeout
        cancelled_at: tuple[str, float] | None = None
        while time.perf_counter() < deadline:
            tid = self.reply_to
            if tid is not None:
                status = self.ended.get(tid)
                if until_playing and self.playing and self.playing[0] == tid:
                    break
                if status in ("interrupted", "error"):
                    break
                if status == "cancelled":
                    # A clip with two utterances: the first one's turn is cancelled when the second
                    # starts, and the merged turn's final transcript comes later. Give up only if
                    # no newer turn shows up (commit pause + speech-to-text, with room to spare).
                    if cancelled_at is None or cancelled_at[0] != tid:
                        cancelled_at = (tid, time.perf_counter())
                    elif time.perf_counter() - cancelled_at[1] > CANCEL_GRACE_S:
                        break
                # every sentence played to the end (the queue can be empty between two sentences
                # while the TTS is still making the next one)
                if status == "done" and self.played.get(tid, 0) >= self.sentences.get(tid, 0):
                    break
            await asyncio.sleep(0.05)
        tid, end = self.reply_to, self.speech_end_at
        if tid and end and tid in self.at:
            t = {k: v - end for k, v in self.at[tid].items()}
            self.timings.append(t)
            parts = [f"{name} {t[key]:.2f} s" for key, name in
                     (("final", "transcript"), ("segment", "first text"), ("audio", "first audio"))
                     if key in t]
            print(f"    (after your words: {' · '.join(parts)})")


def stats(values: list[float]) -> str:
    v = sorted(values)
    return f"median {statistics.median(v):.2f} s, p90 {v[min(len(v) - 1, int(0.9 * len(v)))]:.2f} s"


async def main_async(args) -> int:
    import websockets

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    async with websockets.connect(args.url, max_size=None) as ws:
        c = Client(ws, out)
        c.buffer_ms = args.buffer_ms
        receiver = asyncio.create_task(c.receive())
        player = asyncio.create_task(c.player())
        await c.send(type="hello", client="main", contract=CONTRACT_VERSION)
        await c.send(type="mic.set", on=True)
        for n, wav in enumerate(args.wavs):
            print(f"\n> {Path(wav).name}")
            await c.speak(read_wav(Path(wav)), barge_in=args.barge_in and n > 0)
            if args.barge_in and n + 1 < len(args.wavs):
                await c.wait_reply(args.timeout, until_playing=True)
                await asyncio.sleep(1.0)                  # talk over her a second in
            else:
                await c.wait_reply(args.timeout)
        receiver.cancel(), player.cancel()
    audio = [t["audio"] for t in c.timings if "audio" in t]
    if audio:
        print(f"\nVoice-to-voice (end of your words → her first audio): {stats(audio)} over {len(audio)} turns")
        for key, name in (("final", "transcript.final"), ("segment", "first reply.segment")):
            vals = [t[key] for t in c.timings if key in t]
            if vals:
                print(f"  {name}: {stats(vals)}")
    if c.gaps:
        print(f"Gaps in her voice (the TTS fell behind): {len(c.gaps)}, total {sum(c.gaps):.2f} s, "
              f"longest {max(c.gaps):.2f} s")
    else:
        print("Gaps in her voice: none")
    print(f"Her audio is in {out}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("wavs", nargs="+", help="clips to say, in order")
    ap.add_argument("--url", default="ws://127.0.0.1:8765/ws")
    ap.add_argument("--out", default=str(REPO / "voice" / "samples" / "exchange"))
    ap.add_argument("--barge-in", action="store_true", help="talk over her with each next clip")
    ap.add_argument("--timeout", type=float, default=30.0, help="longest wait for her to finish")
    ap.add_argument("--buffer-ms", type=int, default=0, help="audio to hold before a sentence starts")
    return asyncio.run(main_async(ap.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
