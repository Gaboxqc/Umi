"""Stage B check (task B5): a scripted client holds a spoken exchange with the core over the WebSocket.

It plays WAV files into the core as the microphone (20 ms frames, in real time), acts as the app
would (plays her audio.segments by waiting their length, sends playback.started / .finished), and
prints what she heard, what she said and how long she took:

    voice-to-voice = end of the user's words → her first audio.segment arrives

Usage (PowerShell, venv active). Start llama-server and the core first:
    tools\\llama.cpp\\llama-server.exe -m models\\Qwen3.5-9B-Q4_K_M.gguf -c 16384 -ngl 99 --jinja --port 8080 --load-mode none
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
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from hearing_check import read_wav, speech_span  # noqa: E402
from umi.engines.stt import SAMPLE_RATE, pcm16_to_float  # noqa: E402
from umi.engines.vad import FRAME_BYTES  # noqa: E402


class Client:
    def __init__(self, ws, out: Path):
        self.ws = ws
        self.out = out
        self.queue: asyncio.Queue[dict] = asyncio.Queue()   # audio.segments to play
        self.speech_end_at: float | None = None
        self.first_audio: dict[str, float] = {}
        self.latencies: list[float] = []
        self.playing: tuple[str, int, str] | None = None     # turn_id, seq, text
        self.texts: dict[tuple[str, int], str] = {}
        self.stop_playback = asyncio.Event()
        self.ended: dict[str, str] = {}
        self.done_turns = asyncio.Event()

    async def send(self, **msg):
        await self.ws.send(json.dumps(msg))

    async def receive(self):
        async for raw in self.ws:
            msg = json.loads(raw)
            kind = msg["type"]
            if kind == "audio.segment":
                tid = msg["turn_id"]
                if tid not in self.first_audio and self.speech_end_at is not None:
                    self.first_audio[tid] = time.perf_counter()
                    took = self.first_audio[tid] - self.speech_end_at
                    self.latencies.append(took)
                    print(f"    (first audio {took:.2f} s after your words ended)")
                if self.ended.get(tid) not in ("cancelled", "interrupted"):
                    await self.queue.put(msg)
                name = self.out / f"{tid[:8]}_{msg['seq']}_{msg['emotion']}.wav"
                if msg["audio_b64"]:
                    name.write_bytes(base64.b64decode(msg["audio_b64"]))
            elif kind == "reply.segment":
                self.texts[(msg["turn_id"], msg["seq"])] = msg["text"]
                print(f"  Umi [{msg['emotion']}] {msg['text']}")
            elif kind == "transcript.partial":
                print(f"  (heard so far: {msg['text']})")
            elif kind == "transcript.final":
                print(f"  You [{msg['lang']}]: {msg['text']}")
            elif kind == "turn.end":
                self.ended[msg["turn_id"]] = msg["status"]
                if msg["status"] != "done":
                    print(f"  (turn {msg['status']})")
                    if self.playing and self.playing[0] == msg["turn_id"]:
                        self.stop_playback.set()
                self.done_turns.set()
            elif kind == "error":
                print(f"  ERROR {msg['code']}: {msg['message']}")
            elif kind == "state":
                pass

    async def player(self):
        """Plays segments in order: waits their length, then the pause after them."""
        while True:
            msg = await self.queue.get()
            tid, seq = msg["turn_id"], msg["seq"]
            if self.ended.get(tid) in ("cancelled", "interrupted"):
                continue
            self.playing = (tid, seq, self.texts.get((tid, seq), ""))
            self.stop_playback.clear()
            await self.send(type="playback.started", turn_id=tid, seq=seq)
            try:
                await asyncio.wait_for(self.stop_playback.wait(), msg["duration_ms"] / 1000)
                continue                                   # stopped: no playback.finished
            except asyncio.TimeoutError:
                pass
            await self.send(type="playback.finished", turn_id=tid, seq=seq)
            self.playing = None
            await asyncio.sleep(msg["pause_after_ms"] / 1000)

    async def speak(self, pcm: bytes, barge_in: bool):
        """Plays a clip as the mic in real time."""
        audio = pcm16_to_float(pcm)
        _, end = speech_span(audio)
        end_byte = end * 2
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

    async def wait_quiet(self, timeout: float):
        """Until she has finished speaking (queue empty, nothing playing) or the timeout."""
        deadline = time.perf_counter() + timeout
        await asyncio.sleep(1.0)
        while time.perf_counter() < deadline:
            if self.queue.empty() and self.playing is None and self.first_audio:
                await asyncio.sleep(1.0)
                if self.queue.empty() and self.playing is None:
                    return
            await asyncio.sleep(0.2)


async def main_async(args) -> int:
    import websockets

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    async with websockets.connect(args.url, max_size=None) as ws:
        c = Client(ws, out)
        receiver = asyncio.create_task(c.receive())
        player = asyncio.create_task(c.player())
        await c.send(type="hello", client="main", contract="0.3")
        await c.send(type="mic.set", on=True)
        for n, wav in enumerate(args.wavs):
            print(f"\n> {Path(wav).name}")
            await c.speak(read_wav(Path(wav)), barge_in=args.barge_in and n > 0)
            if not (args.barge_in and n + 1 < len(args.wavs)):
                await c.wait_quiet(args.timeout)
            else:
                # barge-in: start the next clip about a second after her first audio
                for _ in range(int(args.timeout * 10)):
                    if c.playing:
                        break
                    await asyncio.sleep(0.1)
                await asyncio.sleep(1.0)
        await c.wait_quiet(args.timeout)
        receiver.cancel(), player.cancel()
    if c.latencies:
        lat = sorted(c.latencies)
        p90 = lat[min(len(lat) - 1, int(0.9 * len(lat)))]
        print(f"\nVoice-to-voice: median {statistics.median(lat):.2f} s, p90 {p90:.2f} s over {len(lat)} turns")
    print(f"Her audio is in {out}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("wavs", nargs="+", help="clips to say, in order")
    ap.add_argument("--url", default="ws://127.0.0.1:8765/ws")
    ap.add_argument("--out", default=str(REPO / "voice" / "samples" / "exchange"))
    ap.add_argument("--barge-in", action="store_true", help="talk over her with each next clip")
    ap.add_argument("--timeout", type=float, default=30.0, help="longest wait for her to finish")
    return asyncio.run(main_async(ap.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
