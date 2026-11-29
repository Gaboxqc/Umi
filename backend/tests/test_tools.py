"""Her local tools (task C6, contract section 8)."""
from __future__ import annotations

import asyncio
import datetime as dt

import pytest
from test_memory import FakeEmbedder
from test_session import Client
from test_turns import run

from umi.memory import MemoryStore
from umi.settings import MemorySettings
from umi.tools import ToolCall, ToolError, parse_timer, parse_tool

NOW = dt.datetime(2026, 11, 29, 14, 3, 0)


@pytest.mark.parametrize("line, call", [
    ("timer 10m pasta", ToolCall("timer", "10m pasta")),
    ("  Timer   5  tea ", ToolCall("timer", "5 tea")),
    ("forget User's sister is called Ana", ToolCall("forget", "User's sister is called Ana")),
    ("none", None), ("", None),
])
def test_parse_tool(line, call):
    assert parse_tool(line) == call


@pytest.mark.parametrize("line", ["weather Guatemala", "search cats", "timer", "forget  "])
def test_unknown_tools_and_missing_arguments_are_errors(line):
    with pytest.raises(ToolError):
        parse_tool(line)


@pytest.mark.parametrize("arg, seconds, label", [
    ("10m pasta", 600, "pasta"), ("90s", 90, "timer"), ("1h30m nap", 5400, "nap"), ("5 tea", 300, "tea"),
    ("2min eggs", 120, "eggs"), ('1h "call mom"', 3600, "call mom"), ("0.5s test", 0.5, "test"),
])
def test_timer_durations(arg, seconds, label):
    t = parse_timer(arg, NOW)
    assert (t.seconds, t.label) == (seconds, label)
    assert t.due == NOW + dt.timedelta(seconds=seconds)


def test_timer_at_a_clock_time_is_the_next_one():
    assert parse_timer("18:30 call mom", NOW).due == dt.datetime(2026, 11, 29, 18, 30)
    assert parse_timer("08:00 wake up", NOW).due == dt.datetime(2026, 11, 30, 8, 0)


@pytest.mark.parametrize("arg", ["soon pasta", "25:00", "0m", "48h", "-5m"])
def test_bad_timers(arg):
    with pytest.raises(ToolError):
        parse_timer(arg, NOW)


TIMER_REPLY = '[happy]"¡Listo, te aviso!"\n#tool: timer 0.2s pasta'
FIRED_REPLY = '[excited]"¡La pasta está lista!"'


def test_a_timer_goes_off_as_a_proactive_turn():
    async def main():
        c = Client(TIMER_REPLY, FIRED_REPLY, voice=False, hearing=False)
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Ponme un temporizador para la pasta")
        await c.session.drain()
        timer, = c.of("timer.set")
        assert timer["label"] == "pasta" and timer["due_at"]
        await asyncio.sleep(0.4)
        await c.session.drain()
        assert c.of("timer.fired") == [{"type": "timer.fired", "id": timer["id"], "label": "pasta"}]
        begin = c.of("turn.begin")[-1]
        assert begin["source"] == "proactive"
        note = c.llm.requests[-1][-1]["content"]
        assert note.startswith('(Your timer for "pasta" just went off. Tell Gabox.)')
        assert [m["text"] for m in c.of("reply.segment")][-1] == "¡La pasta está lista!"
        await c.session.close()
    run(main())


def test_a_cancelled_turn_sets_no_timer():
    async def main():
        c = Client(TIMER_REPLY, '[happy]"Okay!"')          # voice on: protected only on playback
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Set a timer for the pasta please")
        await c.session.drain()
        await c.say(type="user.text", turn_id="t2", text="Actually no, never mind that")   # rule 3
        await c.session.drain()
        await c.say(type="playback.started", turn_id="t1", seq=0)
        await c.session.drain()
        assert c.of("timer.set") == []
        await c.session.close()
    run(main())


def test_closing_the_session_drops_its_timers():
    async def main():
        c = Client('[happy]"Okay!"\n#tool: timer 10m pasta', voice=False, hearing=False)
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Set a timer for the pasta please")
        await c.session.drain()
        assert len(c.session._timers) == 1
        await c.session.close()
        await asyncio.sleep(0)
        assert c.session._timers == {}
    run(main())


def test_bad_tool_lines_are_ignored():
    async def main():
        c = Client('[happy]"Sure!"\n#tool: weather tomorrow', '[happy]"Okay"\n#tool: timer soon',
                   voice=False, hearing=False)
        await c.start()
        for tid in ("t1", "t2"):
            await c.say(type="user.text", turn_id=tid, text="What about the weather tomorrow?")
            await c.session.drain()
        assert c.of("timer.set") == [] and [e for e in c.of("error")] == [
            e for e in c.of("error") if e["code"] == "voice_unavailable"]
        await c.session.close()
    run(main())


def store_with(tmp_path, *facts) -> MemoryStore:
    s = MemoryStore(MemorySettings(), FakeEmbedder(), path=tmp_path / "memory.db").open()
    for f in facts:
        s.add(f)
    return s


def test_forget_by_voice(tmp_path):
    async def main():
        c = Client('[happy]"Okay, olvidado."\n#tool: forget User\'s sister is called Ana', voice=False, hearing=False)
        store = store_with(tmp_path, "User's sister is called Ana.", "User has a dog named Toby.")
        c.session.engines.memory = store
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Olvida lo de mi hermana, porfa")
        await c.session.drain()
        gone, = c.of("memory.forgotten")
        assert gone["fact"] == "User's sister is called Ana."
        assert [f.text for f in store.list()] == ["User has a dog named Toby."]
        store.close()
        again = MemoryStore(MemorySettings(), FakeEmbedder(), path=tmp_path / "memory.db").open()
        assert [f.text for f in again.list()] == ["User has a dog named Toby."]     # gone after a restart
        await c.session.close()
    run(main())


def test_forgetting_something_she_doesnt_have_says_so(tmp_path):
    async def main():
        c = Client('[happy]"Okay."\n#tool: forget User likes jazz music', '[neutral]"Hmm, no tenía eso."',
                   voice=False, hearing=False)
        store = store_with(tmp_path, "User has a dog named Toby.")
        c.session.engines.memory = store
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Forget that I like jazz music")
        await c.session.drain()
        assert c.of("memory.forgotten") == [] and len(store.list()) == 1
        assert c.of("turn.begin")[-1]["source"] == "proactive"
        assert c.llm.requests[-1][-1]["content"].startswith(
            '(You looked for "User likes jazz music" to forget, but you have no such memory.)')
        await c.session.close()
    run(main())
