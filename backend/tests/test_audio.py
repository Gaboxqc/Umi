"""T5: the volume and the mic (umi/audio.py), read from the user's words and run by the session."""
from __future__ import annotations

import asyncio

import pytest

from umi.audio import MAX_MUTE_S, Audio, Level
from umi.commands import Command, duration, read
from umi.tools import asked_for, parse_tool, spoken_time


class FakeEndpoints:
    def __init__(self, volume: float = 30.0, mics: int = 1, fail: bool = False):
        self.level = volume
        self.mics = mics
        self.fail = fail
        self.muted: list[bool] = []

    def get_volume(self) -> float:
        if self.fail:
            raise OSError("no speakers")
        return self.level

    def set_volume(self, percent: float) -> None:
        self.level = percent

    def set_mic_mute(self, muted: bool) -> int:
        if self.fail:
            raise OSError("no mic")
        self.muted.append(muted)
        return self.mics


def nothing(name: str) -> bool:
    return False


# --------------------------------------------------------------------------- Audio


@pytest.mark.parametrize("start, how, level", [
    (30, "up", Level(40, 30)), (30, "down", Level(20, 30)), (95, "up", Level(100, 95)), (5, "down", Level(0, 5)),
    (40, "30", Level(30, 40)), (100, "up", Level(100, 100)), (29.6, "30", Level(30, 30)),
])
def test_volume(start, how, level):
    ends = FakeEndpoints(start)
    assert Audio(ends).volume(how) == level


def test_volume_failure_is_none():
    assert Audio(FakeEndpoints(fail=True)).volume("up") is None


def test_mute_mic():
    ends = FakeEndpoints()
    assert Audio(ends).mute_mic(True) and Audio(ends).mute_mic(False)
    assert ends.muted == [True, False]
    assert not Audio(FakeEndpoints(mics=0)).mute_mic(True)          # no mic at all
    assert not Audio(FakeEndpoints(fail=True)).mute_mic(True)


def test_only_her_own_mute_is_undone_after_the_core_stops(tmp_path):
    ends, marker = FakeEndpoints(), tmp_path / "data" / "mic_muted"
    assert Audio(ends, marker).undo_her_mute() is None and ends.muted == []    # the user muted it in Windows: it stays
    Audio(ends, marker).mute_mic(True)
    assert Audio(ends, marker).undo_her_mute() is True and ends.muted == [True, False]    # another process: umi-run
    assert Audio(ends, marker).undo_her_mute() is None and ends.muted == [True, False]


def test_a_mute_windows_would_not_undo_is_tried_again(tmp_path):
    marker = tmp_path / "mic_muted"
    Audio(FakeEndpoints(), marker).mute_mic(True)
    assert Audio(FakeEndpoints(fail=True), marker).undo_her_mute() is False
    assert marker.exists()


# --------------------------------------------------------------------------- reading the words


@pytest.mark.parametrize("text, command", [
    ("sube el volumen", Command("volume", amount="up")),
    ("Umi, baja el volumen porfa", Command("volume", amount="down")),
    ("Bájale al volumen", Command("volume", amount="down")),
    ("volumen a 30", Command("volume", amount="30")),
    ("Umi, volume to 30", Command("volume", amount="30")),
    ("pon el volumen al 30%", Command("volume", amount="30")),
    ("Set the volume to 30, please.", Command("volume", amount="30")),
    ("sube el volumen a 50", Command("volume", amount="50")),
    ("Pon el volumen a treinta.", Command("volume", amount="30")),           # T8: Whisper writes words
    ("Set the volume to thirty.", Command("volume", amount="30")),
    ("el volumen al cien", Command("volume", amount="100")),
    ("Umi, mute my microphone for half an hour.", Command("mute_mic", seconds=1800)),
    ("Umi, silenci el micro por media hora", Command("mute_mic", seconds=1800)),   # T8: as Whisper heard it
    ("Can you turn up the volume?", Command("volume", amount="up")),
    ("Turn the volume down", Command("volume", amount="down")),
    ("Umi, mute my mic for 20 minutes", Command("mute_mic", seconds=1200)),
    ("silencia mi micrófono por media hora", Command("mute_mic", seconds=1800)),
    ("silencia mi micrófono por 2 minutos", Command("mute_mic", seconds=120)),
    ("Silencia mi micro", Command("mute_mic")),
    ("Mute my mic", Command("mute_mic")),
    ("silencia el micro por quince minutos", Command("mute_mic", seconds=900)),
    ("mute my mic for an hour and a half", Command("mute_mic", seconds=5400)),
    ("Umi, desmutea mi micro", Command("unmute_mic")),
    ("unmute my mic", Command("unmute_mic")),
    ("activa el micrófono", Command("unmute_mic")),
])
def test_sound_commands(text, command):
    assert read(text, nothing) == command


@pytest.mark.parametrize("text", [
    "¿por qué bajaste el volumen?", "el volumen está muy alto", "no silencies mi micro", "¿por qué silenciaste mi micro?",
    "my mic is broken", "This song is so loud", "volumen 300", "I muted my mic yesterday", "volumen a un lado",
])
def test_not_sound_commands(text):
    assert read(text, nothing) is None


@pytest.mark.parametrize("text, bare, seconds", [
    ("15 min", False, 900), ("veinte minutos", False, 1200), ("media hora", False, 1800),
    ("un cuarto de hora", False, 900), ("1 hora y 30 minutos", False, 5400), ("una hora y media", False, 5400),
    ("2 hours", False, 7200), ("for half an hour", False, 1800), ("an hour and a half", False, 5400), ("90 segundos", False, 90), ("15", False, 0), ("15", True, 900),
    ("quince", True, 900), ("15 minutos, porfa", True, 900), ("no sé", True, 0), ("mañana", True, 0),
])
def test_duration(text, bare, seconds):
    assert duration(text, bare_minutes=bare) == seconds


def test_spoken_time():
    assert [spoken_time(s) for s in (60, 1200, 3600, 5400, 7260)] == [
        "1 minute", "20 minutes", "1 hour", "1 hour 30 minutes", "2 hours 1 minute"]


def test_tool_lines_and_gates():
    assert parse_tool("volume up").name == "volume"
    assert parse_tool("mute 15m").name == "mute_mic" and parse_tool("mute_mic").argument == ""
    assert asked_for("volume", "sube el volumen") and not asked_for("volume", "qué día")
    assert asked_for("mute_mic", "silencia mi micro") and not asked_for("mute_mic", "mi micro está roto")


# --------------------------------------------------------------------------- in a conversation


from test_session import Client  # noqa: E402
from test_turns import run  # noqa: E402


def client(*scripts, ends=None):
    c = Client(*scripts, voice=False, hearing=False)
    ends = ends or FakeEndpoints()
    c.session.engines.audio = Audio(ends)
    return c, ends


class FakeClock:
    """The mute timer's sleep: it waits until the test lets time pass."""

    def __init__(self):
        self.asked: list[float] = []
        self.go = asyncio.Event()

    async def sleep(self, seconds):
        self.asked.append(seconds)
        await self.go.wait()


def first_user(c, i=0):
    return c.llm.requests[i][-1]["content"]


def test_volume_up_by_words():
    async def main():
        c, ends = client('[happy]"¡Listo!"')
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Umi, sube el volumen")
        await c.session.drain()
        await c.session.close()
        return c, ends
    c, ends = run(main())
    assert ends.level == 40 and "(Done: the volume is now 40% (it was 30%)." in first_user(c)


def test_mute_for_two_minutes_comes_back_by_itself():
    clock = FakeClock()

    async def main():
        c, ends = client('[happy]"¡Listo!"')
        c.session._sleep = clock.sleep
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="silencia mi micrófono por 2 minutos")
        await c.session.drain()
        muted = (list(ends.muted), list(c.of("mic.muted")), list(c.of("mic.unmuted")))
        timer = c.session._muted
        clock.go.set()                                      # two minutes pass
        await timer
        await c.session.close()
        return c, ends, muted
    c, ends, (muted, muted_msgs, unmuted_before) = run(main())
    assert muted == [True] and len(muted_msgs) == 1 and unmuted_before == []
    assert clock.asked == [120]
    assert ends.muted == [True, False] and len(c.of("mic.unmuted")) == 1
    assert "(Done: you muted the mic for 2 minutes, until" in first_user(c)


def test_the_unmute_button_unmutes_early():
    clock = FakeClock()

    async def main():
        c, ends = client('[happy]"¡Listo!"')
        c.session._sleep = clock.sleep
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="mute my mic for 20 minutes")
        await c.session.drain()
        await c.say(type="mic.unmute")
        await c.session.close()
        return c, ends
    c, ends = run(main())
    assert ends.muted == [True, False] and len(c.of("mic.unmuted")) == 1


def test_typing_unmutes_early():
    clock = FakeClock()

    async def main():
        c, ends = client('[happy]"¡Listo!"', '[happy]"¡Hola!"')
        c.session._sleep = clock.sleep
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="mute my mic for 20 minutes")
        await c.session.drain()
        await c.say(type="user.text", turn_id="t2", text="I'm back!")
        await c.session.drain()
        await c.session.close()
        return c, ends
    c, ends = run(main())
    assert ends.muted == [True, False]


def test_closing_the_app_never_leaves_the_mic_muted():
    clock = FakeClock()

    async def main():
        c, ends = client('[happy]"¡Listo!"')
        c.session._sleep = clock.sleep
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="mute my mic for 20 minutes")
        await c.session.drain()
        await c.session.close()
        return ends
    assert run(main()).muted == [True, False]


def test_no_time_she_asks_how_long_then_mutes():
    clock = FakeClock()

    async def main():
        c, ends = client('[neutral]"¿Por cuánto tiempo?"', '[happy]"¡Listo!"')
        c.session._sleep = clock.sleep
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Silencia mi micro")
        await c.session.drain()
        before = list(ends.muted)
        await c.say(type="user.text", turn_id="t2", text="15 minutos")
        await c.session.drain()
        await c.session.close()
        return c, ends, before
    c, ends, before = run(main())
    assert before == [] and "ask Gabox how long to mute the mic for" in first_user(c)
    assert ends.muted == [True, False] and clock.asked == [900]
    assert "(Done: you muted the mic for 15 minutes" in first_user(c, 1)


def test_no_time_and_no_answer_mutes_nothing():
    async def main():
        c, ends = client('[neutral]"¿Por cuánto tiempo?"', '[happy]"¡Vale!"')
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Mute my mic")
        await c.session.drain()
        await c.say(type="user.text", turn_id="t2", text="never mind, how was your day?")
        await c.session.drain()
        await c.session.close()
        return ends
    assert run(main()).muted == []


def test_a_long_mute_is_cut_to_the_maximum():
    clock = FakeClock()

    async def main():
        c, ends = client('[happy]"¡Listo!"')
        c.session._sleep = clock.sleep
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="mute my mic for 10 hours")
        await c.session.drain()
        await c.session.close()
    run(main())
    assert clock.asked == [MAX_MUTE_S]


def test_windows_refuses_she_says_so():
    async def main():
        c, ends = client('[sad]"No pude."', ends=FakeEndpoints(fail=True))
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="volumen a 30")
        await c.session.drain()
        await c.session.close()
        return c
    assert "(You tried to change the volume, but Windows didn't let you." in first_user(run(main()))


def test_her_volume_line_is_the_fallback():
    async def main():
        c, ends = client('[happy]"¡Más fuerte!"\n#tool: volume up')
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="No oigo nada, ¿le das más al volumen?")
        await c.session.drain()
        await c.session.close()
        return ends
    assert run(main()).level == 40


def test_her_volume_line_does_not_run_twice():
    async def main():
        c, ends = client('[happy]"¡Listo!"\n#tool: volume up')
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="sube el volumen")
        await c.session.drain()
        await c.session.close()
        return ends
    assert run(main()).level == 40
