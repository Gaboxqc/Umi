from fastapi.testclient import TestClient
from test_session import fake_loader

from umi.app import create_app
from umi.settings import Settings


def client():
    return TestClient(create_app(Settings(), loader=fake_loader({})))


def test_health():
    with client() as c:
        assert c.get("/health").json() == {"status": "ok", "contract": "0.5", "voice": True, "hearing": True,
                                          "memory": False}


def test_ping_pong():
    with client() as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}


def test_hello_sends_state():
    with client() as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"type": "hello", "client": "main", "contract": "0.5"})
        assert ws.receive_json() == {"type": "state", "state": "idle", "emotion": "neutral"}
