"""Sakura core: FastAPI app with the WebSocket from docs/CONTRACTS.md section 3.

Stage A only needs the skeleton. Turn handling arrives in later stages.
Run from the repo root:  python -m uvicorn sakura.app:app --app-dir backend --port 8765
"""
from __future__ import annotations

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from sakura import CONTRACT_VERSION

app = FastAPI(title="Sakura core")


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "contract": CONTRACT_VERSION}


@app.websocket("/ws")
async def ws(socket: WebSocket) -> None:
    await socket.accept()
    try:
        while True:
            msg = await socket.receive_json()
            kind = msg.get("type")
            if kind == "ping":
                await socket.send_json({"type": "pong"})
            elif kind == "hello":
                if msg.get("contract") != CONTRACT_VERSION:
                    await socket.send_json({
                        "type": "error",
                        "code": "contract_mismatch",
                        "message": f"core speaks contract {CONTRACT_VERSION}",
                    })
                await socket.send_json({"type": "state", "state": "idle", "emotion": "neutral"})
            else:
                await socket.send_json({
                    "type": "error",
                    "code": "not_implemented",
                    "message": f"'{kind}' is not handled yet",
                })
    except WebSocketDisconnect:
        pass
