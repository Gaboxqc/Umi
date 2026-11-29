"""Umi core: FastAPI app with the WebSocket from docs/CONTRACTS.md section 3 (task B5).

Run from the repo root:  python -m uvicorn umi.app:app --app-dir backend --port 8765

At startup the core loads her engines (``load_engines``): the llama-server client, the voice
(Qwen3-TTS, ~25 s) and the hearing (Whisper + Silero VAD). A voice or hearing that fails to load is
reported to each client in ``error`` messages (code ``voice_unavailable``) and the core runs text
only; ``voice: false`` in settings skips them on purpose. Each WebSocket connection gets its own
``VoiceSession``. Tests build the app with ``create_app(loader=...)`` and fake engines.
"""
from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from typing import Awaitable, Callable

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from umi import CONTRACT_VERSION
from umi.session import Engines, VoiceSession
from umi.settings import Settings

log = logging.getLogger("umi.app")
_umi_log = logging.getLogger("umi")
if not _umi_log.handlers:                 # uvicorn configures its own loggers, not the app's
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    _umi_log.addHandler(_handler)
    _umi_log.setLevel(logging.INFO)

Loader = Callable[[Settings], Awaitable[Engines]]


async def load_engines(settings: Settings) -> Engines:
    """The real engines. The model loads are blocking, so they run in a worker thread."""
    from umi.engines.llm import LlamaServerLLM
    from umi.prompt import load_grammar, system_prompt

    engines = Engines(llm=LlamaServerLLM(settings.llm),
                      system_prompt=system_prompt(settings.card, settings.user_name),
                      grammar=load_grammar())
    if not settings.voice:
        engines.problems.append("voice is off in settings (voice: false): text only")
        return engines
    try:
        from umi.engines.tts import QwenTTS

        tts = QwenTTS(settings.tts)
        await asyncio.to_thread(tts.load)
        engines.tts = tts
    except Exception as err:  # noqa: BLE001 - the core still works as text
        log.exception("voice didn't load")
        engines.problems.append(f"Umi's voice didn't load: {err}")
    try:
        from umi.engines.stt import WhisperSTT
        from umi.engines.vad import SileroVAD, SileroModel

        stt = WhisperSTT(settings.stt)
        await asyncio.to_thread(stt.load)
        SileroModel()                                   # fail here, not on the first connection
        turns = settings.turns

        def make_vad():
            vad = SileroVAD(settings.vad, speculative_pause_ms=turns.speculative_pause_ms,
                            commit_pause_ms=turns.commit_pause_ms)
            vad.load()
            return vad

        engines.stt, engines.make_vad = stt, make_vad
    except Exception as err:  # noqa: BLE001
        log.exception("hearing didn't load")
        engines.problems.append(f"Umi's hearing didn't load: {err}")
    return engines


def create_app(settings: Settings | None = None, loader: Loader = load_engines) -> FastAPI:
    settings = settings or Settings.load()
    ready = asyncio.Event()
    holder: dict[str, Engines] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        holder["engines"] = await loader(settings)
        ready.set()
        yield
        llm = holder["engines"].llm
        if hasattr(llm, "aclose"):
            await llm.aclose()

    app = FastAPI(title="Umi core", lifespan=lifespan)
    app.state.settings = settings

    @app.get("/health")
    async def health() -> dict:
        engines = holder.get("engines")
        return {"status": "ok" if engines else "loading", "contract": CONTRACT_VERSION,
                "voice": bool(engines and engines.tts), "hearing": bool(engines and engines.stt)}

    @app.websocket("/ws")
    async def ws(socket: WebSocket) -> None:
        await socket.accept()
        await ready.wait()
        lock = asyncio.Lock()

        async def send(msg: dict) -> None:
            async with lock:
                await socket.send_json(msg)

        session = VoiceSession(holder["engines"], settings, send)
        try:
            while True:
                message = await socket.receive()
                if message["type"] == "websocket.disconnect":
                    break
                if message.get("bytes") is not None:
                    await session.handle_audio(message["bytes"])
                elif message.get("text") is not None:
                    try:
                        data = json.loads(message["text"])
                    except json.JSONDecodeError:
                        data = None
                    if not isinstance(data, dict):
                        await send({"type": "error", "code": "bad_message", "message": "not a JSON object"})
                        continue
                    await session.handle_message(data)
        except (WebSocketDisconnect, RuntimeError):
            pass                                        # the client went away mid-send
        finally:
            await session.close()

    return app


app = create_app()
