"""Her recent conversation across restarts (task C5)."""
from __future__ import annotations

import json

from test_session import Client, plain_settings
from test_turns import R_EN, run

from umi import history


def exchange(n: int) -> list[dict]:
    out = []
    for i in range(n):
        out += [{"role": "user", "content": f"u{i}"}, {"role": "assistant", "content": f"a{i}"}]
    return out


def test_trim_keeps_the_last_exchanges_from_a_user_message():
    assert history.trim(exchange(5), 2) == exchange(5)[6:]
    assert history.trim(exchange(2), 10) == exchange(2)
    assert history.trim(exchange(2), 0) == []
    assert history.trim([{"role": "assistant", "content": "x"}] + exchange(1), 5) == exchange(1)
    assert history.trim([{"role": "system", "content": "s"}, {"role": "user"}] + exchange(1), 5) == exchange(1)


def test_save_and_load(tmp_path):
    path = tmp_path / "h.json"
    history.save(path, exchange(12), 10)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data["messages"]) == 20 and data["saved_at"]
    assert history.load(path, 10) == exchange(12)[4:]
    assert history.load(path, 3) == exchange(12)[18:]
    assert history.load(tmp_path / "missing.json", 10) == []
    assert not (tmp_path / "h.json.tmp").exists()


def test_a_broken_file_starts_fresh(tmp_path):
    path = tmp_path / "h.json"
    path.write_text("{not json", encoding="utf-8")
    assert history.load(path, 10) == []


def settings_with_history(tmp_path, turns=10):
    s = plain_settings()
    s.memory.enabled = True                 # the store itself stays out: Engines.memory is None
    s.memory.history_path = str(tmp_path / "history.json")
    s.memory.history_turns = turns
    return s


def test_a_new_session_picks_up_the_last_turns(tmp_path):
    async def main():
        settings = settings_with_history(tmp_path)
        c = Client(R_EN, settings=settings)
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="My dog Toby ate my homework")
        await c.session.drain()
        await c.say(type="playback.started", turn_id="t1", seq=0)
        await c.session.close()

        again = Client(R_EN, settings=settings)               # the core restarted
        await again.start()
        await again.say(type="user.text", turn_id="t2", text="Guess what he did today")
        await again.session.drain()
        request = again.llm.requests[0]
        assert request[1:3] == [{"role": "user", "content": "My dog Toby ate my homework"},
                                {"role": "assistant", "content": R_EN}]
        assert request[3]["content"].startswith("Guess what he did today")
        await again.session.close()
        saved = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))["messages"]
        assert [m["content"] for m in saved][::2] == ["My dog Toby ate my homework", "Guess what he did today"]
    run(main())


def test_a_cancelled_turn_is_not_kept(tmp_path):
    async def main():
        settings = settings_with_history(tmp_path)
        c = Client(R_EN, R_EN, settings=settings, hearing=True)
        await c.start()
        await c.session.turns.voice_turn("never mind", "en", "v1")
        await c.session.drain()
        await c.session.turns.speech_started()                # rule 3: the voice turn goes
        await c.session.close()
        saved = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))["messages"]
        assert saved == []
    run(main())


def test_no_history_when_turned_off(tmp_path):
    async def main():
        c = Client(R_EN, settings=settings_with_history(tmp_path, turns=0))
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Hi there, how are you?")
        await c.session.drain()
        await c.session.close()
        assert not (tmp_path / "history.json").exists()
    run(main())
