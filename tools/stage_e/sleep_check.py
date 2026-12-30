"""Stage E S0 check: sleep and wake with the running core (contract v0.13). Nothing on the PC is touched.

    python tools\\stage_e\\sleep_check.py                       # typed: "a dormir", then a typed message wakes her
    python tools\\stage_e\\sleep_check.py --clip umi.m4a        # also: asleep, a clip of "Umi" wakes her
    python tools\\stage_e\\sleep_check.py --clip other.m4a --expect-asleep   # a clip without her name: she stays asleep

The core must be running (umi-run, or uvicorn by hand). The clip is any recording (.m4a or .wav); it is played into the
core as the mic, in real time, as the app would. Each step prints PASS or FAIL; the exit code is 0 only if all pass.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(REPO / "tools" / "stage_b"))

from umi import CONTRACT_VERSION  # noqa: E402
from umi.engines.vad import FRAME_BYTES  # noqa: E402


class Core:
    def __init__(self, ws):
        self.ws = ws
        self.got: list[dict] = []
        self.event = asyncio.Event()

    async def send(self, **msg):
        await self.ws.send(json.dumps(msg))

    async def receive(self):
        async for raw in self.ws:
            if isinstance(raw, bytes):
                continue
            msg = json.loads(raw)
            self.got.append(msg)
            if msg["type"] in ("reply.segment", "audio.chunk") and msg.get("index", 0) == 0:
                await self.send(type="playback.started", turn_id=msg["turn_id"], seq=msg["seq"])
                await self.send(type="playback.finished", turn_id=msg["turn_id"], seq=msg["seq"])
            if msg["type"] == "reply.segment":
                print(f"   she says: {msg['text']}")
            self.event.set()

    async def wait_for(self, kind: str, timeout: float, after: int = 0) -> dict | None:
        end = asyncio.get_running_loop().time() + timeout
        while True:
            found = [m for m in self.got[after:] if m["type"] == kind]
            if found:
                return found[-1]
            left = end - asyncio.get_running_loop().time()
            if left <= 0:
                return None
            self.event.clear()
            try:
                await asyncio.wait_for(self.event.wait(), left)
            except TimeoutError:
                return None


def report(ok: bool, what: str, got) -> bool:
    print(f"{'PASS' if ok else 'FAIL'}  {what}: {got}")
    return ok


async def main_async(args) -> int:
    import websockets

    results = []
    async with websockets.connect(args.url, max_size=None) as ws:
        core = Core(ws)
        receiver = asyncio.create_task(core.receive())
        await core.send(type="hello", client="main", contract=CONTRACT_VERSION)
        await core.send(type="mic.set", on=True)
        await asyncio.sleep(1)

        print("> typed: Umi, a dormir")
        n = len(core.got)
        await core.send(type="user.text", turn_id=str(uuid.uuid4()), text="Umi, a dormir")
        changed = await core.wait_for("mode.changed", args.timeout, n)
        results.append(report(changed is not None and changed["mode"] == "sleep" and changed["reason"] == "asked",
                              "she says good night, then sleeps", changed))

        if args.clip:
            from hearing_check import read_wav
            pcm = read_wav(Path(args.clip)) + b"\0" * 32000 * 2        # 2 s of silence after it
            print(f"> asleep, the clip {Path(args.clip).name} as the mic")
            n = len(core.got)
            for i in range(0, len(pcm) - FRAME_BYTES + 1, FRAME_BYTES):
                await ws.send(pcm[i:i + FRAME_BYTES])
                await asyncio.sleep(0.02)
            changed = await core.wait_for("mode.changed", 8.0, n)
            if args.expect_asleep:
                results.append(report(changed is None, "she stays asleep", changed or "no mode.changed"))
            else:
                results.append(report(changed is not None and changed["mode"] == "normal"
                                      and changed["reason"].startswith("name"), "her name wakes her", changed))
                await core.wait_for("turn.end", 30.0, n)
                await asyncio.sleep(1)
                await core.send(type="mode.set", mode="sleep")
                await asyncio.sleep(1)

        print("> asleep, typed: Hola, ¿sigues ahí?")
        n = len(core.got)
        await core.send(type="user.text", turn_id=str(uuid.uuid4()), text="Hola, ¿sigues ahí?")
        changed = await core.wait_for("mode.changed", 10.0, n)
        results.append(report(changed is not None and changed["mode"] == "normal" and changed["reason"] == "typed",
                              "typing wakes her", changed))
        end = await core.wait_for("turn.end", args.timeout, n)
        results.append(report(end is not None and end["status"] == "done", "and she answers", end))
        receiver.cancel()
    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="ws://127.0.0.1:8765/ws")
    ap.add_argument("--clip", help="a recording to play as the mic while she sleeps")
    ap.add_argument("--expect-asleep", action="store_true", help="the clip has no 'Umi': she must stay asleep")
    ap.add_argument("--timeout", type=float, default=60.0)
    return asyncio.run(main_async(ap.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
