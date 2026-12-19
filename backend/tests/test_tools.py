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
from umi.tools import ToolCall, ToolError, asked_for, parse_timer, parse_tool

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


@pytest.mark.parametrize("name, words, asked", [
    ("timer", "Ponme un temporizador de 20 segundos para el té.", True),
    ("timer", "Set a timer for the pasta please", True),
    ("timer", "Avísame en 10 para sacar la ropa", True),
    ("timer", "Remind me at 18:30 to call mom", True),
    ("timer", "I have a big exam on Friday and I'm kind of nervous.", False),
    ("timer", "Me voy a tomar un café con mi hermana", False),
    ("forget", "Olvida que mi hermana se llama Ana, ¿sí?", True),
    ("forget", "Please forget what I said about my boss", True),
    ("forget", "Do you remember my favorite band?", False),
    ("weather", "What about the weather?", False),
])
def test_asked_for(name, words, asked):
    assert asked_for(name, words) is asked


def test_a_timer_nobody_asked_for_is_not_set():
    async def main():
        c = Client('[worried]"Respira conmigo."\n#tool: timer 15m breathing exercise', voice=False, hearing=False)
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="I have a big exam on Friday and I'm kind of nervous.")
        await c.session.drain()
        assert c.of("timer.set") == [] and c.session._timers == {}
        await c.session.close()
    run(main())


def test_the_same_timer_twice_is_set_once():
    async def main():
        c = Client('[happy]"¡Listo!"\n#tool: timer 10m pasta', '[happy]"¡Ya está!"\n#tool: timer 10m Pasta',
                   voice=False, hearing=False)
        await c.start()
        for tid in ("t1", "t2"):
            await c.say(type="user.text", turn_id=tid, text="Ponme un temporizador de 10 minutos para la pasta")
            await c.session.drain()
        assert len(c.of("timer.set")) == 1
        await c.session.close()
    run(main())


def test_a_forget_nobody_asked_for_does_nothing(tmp_path):
    async def main():
        c = Client('[neutral]"Hmm, no me lo dijiste."\n#tool: forget Band: <unknown>', voice=False, hearing=False)
        store = store_with(tmp_path, "User has a dog named Toby.")
        c.session.engines.memory = store
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Do you remember my favorite band?")
        await c.session.drain()
        assert c.of("memory.forgotten") == [] and len(store.list()) == 1
        assert [b["source"] for b in c.of("turn.begin")] == ["text"]          # no proactive "not found"
        await c.session.close()
    run(main())


def test_a_proactive_turn_runs_no_tool():
    async def main():
        c = Client(TIMER_REPLY, '[excited]"¡La pasta!"\n#tool: timer 0.2s pasta 2', voice=False, hearing=False)
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Ponme un temporizador para la pasta")
        await c.session.drain()
        await asyncio.sleep(0.4)
        await c.session.drain()
        assert c.of("turn.begin")[-1]["source"] == "proactive"
        assert len(c.of("timer.set")) == 1
        await c.session.close()
    run(main())


def test_the_announcement_waits_until_her_last_sentence_is_played():
    """Her voice runs behind the text: audio for later sentences comes after turn.end. The timer's turn
    starts only once the client has played all of it (the talk check used to stop listening at turn.end)."""
    async def main():
        c = Client('[happy]"¡Listo!" [teasing]"Veinte segundos, ni uno más."\n#tool: timer 0.3s té',
                   '[excited]"¡El té!"')
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Ponme un temporizador de 20 segundos para el té")
        await c.session.drain()
        await c.say(type="playback.started", turn_id="t1", seq=0)
        await c.session.drain()
        assert len(c.of("timer.set")) == 1
        await c.say(type="playback.finished", turn_id="t1", seq=0)
        await asyncio.sleep(0.6)                           # the timer went off; seq 1 is still unplayed
        assert c.of("timer.fired") and [b["source"] for b in c.of("turn.begin")] == ["text"]
        await c.say(type="playback.started", turn_id="t1", seq=1)
        await c.say(type="playback.finished", turn_id="t1", seq=1)
        await asyncio.sleep(0.5)
        await c.session.drain()
        assert [b["source"] for b in c.of("turn.begin")] == ["text", "proactive"]
        await c.session.close()
    run(main())


@pytest.mark.parametrize("arg, words, out", [
    ("3h25m call mom at 18:30", "Can you remind me at 18:30 to call my mom?", "18:30 call mom at 18:30"),
    ("3h23m call mom", "Can you remind me at 18:30 to call my mom?", "18:30 call mom"),
    ("18:30 call mom", "Can you remind me at 18:30 to call my mom?", "18:30 call mom"),
    ("6:30 call mom", "Can you remind me at 18:30 to call my mom?", "18:30 call mom"),      # 12-hour slip
    ("10m pasta", "Ponme un temporizador de 10 minutos para la pasta", "10m pasta"),
    ("2h movie", "Between 18:30 and 20:00 I'm free", "2h movie"),          # two times: hers stands
])
def test_the_users_clock_time_wins(arg, words, out):
    from umi.tools import keep_said_clock
    assert keep_said_clock(arg, words) == out


@pytest.mark.parametrize("words, asked", [
    ("I have to wake up at 6 tomorrow, ugh.", False),        # Stage D run: became `timer 6h wake up`
    ("Wake me up at 6 tomorrow", True),
    ("Despiértame a las 6", True),
    ("Ponme 10 minutos para la pasta", True),
    ("Set 5 minutes for the tea", True),
    ("Can you help me practice later?", False),
    ("¿Recuerdas mi banda favorita?", False),
    ("Tengo 3 exámenes esta semana", False),
])
def test_only_a_real_request_sets_a_timer(words, asked):
    from umi.tools import asked_for
    assert asked_for("timer", words) is asked


@pytest.mark.parametrize("arg, words, out", [
    ("6h wake up", "Wake me up at 6 tomorrow", "06:00 wake up"),
    ("7h call mom", "Recuérdame llamar a mamá a las 7 de la tarde", "19:00 call mom"),
    ("19:00 call mom", "Recuérdame llamar a mamá a las 7 de la tarde", "19:00 call mom"),
    ("30m tea", "Remind me about the tea in 30 minutes", "30m tea"),     # no clock said: hers stands
])
def test_a_bare_hour_the_user_said_wins(arg, words, out):
    from umi.tools import keep_said_clock
    assert keep_said_clock(arg, words) == out
