import pytest
from starlette.websockets import WebSocketDisconnect
from fastapi.testclient import TestClient
from test_session import fake_loader

from umi.app import create_app
from umi.settings import Settings


def client():
    return TestClient(create_app(Settings(), loader=fake_loader({})))


def test_health():
    with client() as c:
        assert c.get("/health").json() == {"status": "ok", "contract": "0.10", "voice": True, "hearing": True,
                                          "memory": False}


def test_ping_pong():
    with client() as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}


def test_hello_sends_state():
    with client() as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"type": "hello", "client": "main", "contract": "0.10"})
        assert ws.receive_json() == {"type": "state", "state": "idle", "emotion": "neutral"}


def test_ws_accepts_the_apps_origins_and_scripts():
    for headers in ({"origin": "http://tauri.localhost"}, {"origin": "http://localhost:1420"}, {}):
        with client() as c, c.websocket_connect("/ws", headers=headers) as ws:
            ws.send_json({"type": "ping"})
            assert ws.receive_json() == {"type": "pong"}


def test_ws_refuses_other_origins():
    for origin in ("https://evil.example", "null", "http://localhost:3000"):
        with client() as c:
            with pytest.raises(WebSocketDisconnect) as info:
                with c.websocket_connect("/ws", headers={"origin": origin}):
                    pass
            assert info.value.code == 1008
