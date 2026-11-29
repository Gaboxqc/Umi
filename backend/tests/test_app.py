from fastapi.testclient import TestClient

from sakura.app import app

client = TestClient(app)


def test_health():
    assert client.get("/health").json() == {"status": "ok", "contract": "0.1"}


def test_ping_pong():
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}


def test_hello_sends_state():
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "hello", "client": "main", "contract": "0.1"})
        assert ws.receive_json() == {"type": "state", "state": "idle", "emotion": "neutral"}
