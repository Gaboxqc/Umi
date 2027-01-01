"""Umi core: FastAPI app with the WebSocket from docs/CONTRACTS.md section 3 (task B5).

Run from the repo root:  python -m uvicorn umi.app:app --app-dir backend --port 8765

At startup the core loads her engines (``load_engines``): the llama-server client, the voice
(Qwen3-TTS, ~25 s), the hearing (Whisper + Silero VAD) and her memory (the embedder and
``data/memory.db``, contract section 7; a memory that fails to load is reported as
``memory_unavailable`` and she talks without it). A voice or hearing that fails to load is
reported to each client in ``error`` messages (code ``voice_unavailable``) and the core runs text
only; ``voice: false`` in settings skips them on purpose. Each WebSocket connection gets its own
``VoiceSession``. Tests build the app with ``create_app(loader=...)`` and fake engines.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from contextlib import asynccontextmanager
from typing import Awaitable, Callable

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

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
APP_ORIGINS = ("http://localhost:1420", "http://127.0.0.1:1420", "http://tauri.localhost",
               "https://tauri.localhost", "tauri://localhost")


async def load_engines(settings: Settings) -> Engines:
    """The real engines. The model loads are blocking, so they run in a worker thread."""
    from umi.engines.llm import LlamaServerLLM
    from umi.prompt import card_path, load_card, load_grammar, system_prompt

    engines = Engines(llm=LlamaServerLLM(settings.llm),
                      system_prompt=system_prompt(settings.card, settings.user_name),
                      grammar=load_grammar(),
                      assistant_name=load_card(card_path(settings.card))["name"])
    if not settings.voice:
        engines.problems.append("voice is off in settings (voice: false): text only")
    else:
        await _load_voice(settings, engines)
    await _load_memory(settings, engines)
    _load_pc(engines)
    return engines


def _load_pc(engines: Engines) -> None:
    """Her hands on the PC (T2). Off Windows, or if Windows refuses, she just can't open apps."""
    from umi.pc import load_pc

    try:
        engines.pc = load_pc()
    except Exception:  # noqa: BLE001 - she talks without it
        log.exception("pc: couldn't set up app control")
    if engines.pc is None:
        log.info("pc: app control is off (not on Windows)")
    else:
        # Read the Start menu now: the first command waited over a second for it while nothing else could run.
        threading.Thread(target=engines.pc.known, args=("umi",), daemon=True).start()
    from umi.audio import load_audio

    try:
        engines.audio = load_audio()
    except Exception:  # noqa: BLE001 - she talks without it (pycaw missing, or Windows refused)
        log.exception("audio: couldn't set up the volume and mic control")


async def _load_memory(settings: Settings, engines: Engines) -> None:
    if not settings.memory.enabled:
        engines.memory_problem = "memory is off in settings (memory.enabled: false)"
        return
    try:
        from umi.engines.embed import HFEmbedder
        from umi.memory import MemoryStore

        embedder = HFEmbedder(settings.memory)
        await asyncio.to_thread(embedder.load)
        engines.memory = await asyncio.to_thread(MemoryStore(settings.memory, embedder).open)
        log.info("memory: %d facts in %s", len(engines.memory), engines.memory.path)
    except Exception as err:  # noqa: BLE001 - she still talks, without memory
        log.exception("memory didn't load")
        engines.memory_problem = f"Umi's memory didn't load: {err}"


async def _load_voice(settings: Settings, engines: Engines) -> None:
    try:
        from umi.engines.tts import QwenTTS

        tts = QwenTTS(settings.tts)
        await asyncio.to_thread(tts.load)
        engines.tts = tts
    except Exception as err:  # noqa: BLE001 - the core still works as text
        log.exception("voice didn't load")
        engines.problems.append(f"Umi's voice didn't load: {err}")
    try:
        from umi.engines.parakeet import load_hearing
        from umi.engines.vad import SileroVAD, SileroModel

        stt, wake_stt = await asyncio.to_thread(load_hearing, settings.stt)
        SileroModel()                                   # fail here, not on the first connection
        turns = settings.turns

        def make_vad():
            vad = SileroVAD(settings.vad, speculative_pause_ms=turns.speculative_pause_ms,
                            commit_pause_ms=turns.commit_pause_ms)
            vad.load()
            return vad

        engines.stt, engines.wake_stt, engines.make_vad = stt, wake_stt, make_vad
    except Exception as err:  # noqa: BLE001
        log.exception("hearing didn't load")
        engines.problems.append(f"Umi's hearing didn't load: {err}")


def create_app(settings: Settings | None = None, loader: Loader = load_engines) -> FastAPI:
    settings = settings or Settings.load()
    ready = asyncio.Event()
    holder: dict[str, Engines] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        holder["engines"] = await loader(settings)
        ready.set()
        yield
        if holder["engines"].memory is not None:
            holder["engines"].memory.close()
        llm = holder["engines"].llm
        if hasattr(llm, "aclose"):
            await llm.aclose()

    app = FastAPI(title="Umi core", lifespan=lifespan)
    app.state.settings = settings
    # Contract section 3 (HTTP): the app's own origins may read the avatar; the core listens on 127.0.0.1.
    app.add_middleware(CORSMiddleware, allow_origins=list(APP_ORIGINS), allow_methods=["GET", "HEAD"],
                       allow_headers=["*"])

    def avatar_model():
        from umi.avatar import AvatarModel
        from umi.prompt import card_path, load_card

        return AvatarModel.from_card(load_card(card_path(settings.card)))

    @app.get("/avatar")
    async def avatar() -> dict:
        """Her Live2D model and banks (Stage D), looked up on each request so a model installed while the
        core runs shows up on the app's next load."""
        from umi.avatar import AvatarError

        try:
            return (await asyncio.to_thread(avatar_model)).summary()
        except (AvatarError, OSError, ValueError) as err:
            return {"ok": False, "reason": str(err)}

    @app.api_route("/avatar/files/{rel:path}", methods=["GET", "HEAD"])
    async def avatar_file(rel: str):
        from umi.avatar import AvatarError

        try:
            model = await asyncio.to_thread(avatar_model)
            target, doc = await asyncio.to_thread(model.file, rel)
        except PermissionError:
            raise HTTPException(status_code=403, detail="outside the model folder") from None
        except (AvatarError, FileNotFoundError) as err:
            raise HTTPException(status_code=404, detail=str(err) or "not found") from None
        if doc is not None:
            return JSONResponse(doc)
        return FileResponse(target)

    @app.get("/health")
    async def health() -> dict:
        engines = holder.get("engines")
        return {"status": "ok" if engines else "loading", "contract": CONTRACT_VERSION,
                "voice": bool(engines and engines.tts), "hearing": bool(engines and engines.stt),
                "memory": bool(engines and engines.memory is not None)}

    @app.websocket("/ws")
    async def ws(socket: WebSocket) -> None:
        # Contract section 3: a browser always sends Origin, so a page on any other site is refused
        # here (CORS doesn't cover WebSockets). Scripts send none and may connect.
        origin = socket.headers.get("origin")
        if origin is not None and origin not in APP_ORIGINS:
            log.warning("ws: refused a connection from origin %r", origin)
            await socket.close(code=1008)
            return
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
