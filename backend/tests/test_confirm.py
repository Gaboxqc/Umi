"""T4: a yes first (design D2): shutdown and closing Steam / Epic wait for the user's next words."""
from __future__ import annotations

import pytest
from test_pc import FakeDesktop, client_with_pc
from test_pc_windows import ALL, STEAM
from test_turns import run

from umi.confirm import aborted_note, done_note, dropped_note, is_cancel, is_yes
from umi.tools import ToolCall, asked_for, parse_tool


class Desk(FakeDesktop):
    def __init__(self, windows=ALL, refuse=False):
        super().__init__(windows)
        self.shutdowns: list[int] = []
        self.aborts = 0
        self.refuse = refuse

    def shutdown(self, seconds):
        if self.refuse:
            raise OSError("access denied")
        self.shutdowns.append(seconds)

    def abort_shutdown(self):
        self.aborts += 1


def talk(replies, *said, desktop=None, before=None):
    """Each user message in turn; ``before(session, i)`` runs before message i."""
    async def main():
        c, d = client_with_pc(*replies, desktop=desktop or Desk())
        await c.start()
        for i, words in enumerate(said):
            if before:
                before(c.session, i)
            await c.say(type="user.text", turn_id=f"t{i}", text=words)
            await c.session.drain()
        await c.session.close()
        return c, d
    return run(main())


ASKS = '[worried]"¿Seguro que la apago?"\n#tool: shutdown'


def last_user(c):
    return c.llm.requests[-1][-1]["content"]


# --------------------------------------------------------------------------- words


@pytest.mark.parametrize("words_", ["sí", "Sí, apágala", "dale", "claro que sí", "Umi, hazlo", "yes", "yeah do it",
                                    "ok", "go ahead"])
def test_yes(words_):
    assert is_yes(words_)


@pytest.mark.parametrize("words_", ["no", "mejor no", "sí... no, espera", "no sé", "cancel", "wait", "qué hora es",
                                    "", "yes, no wait"])
def test_not_yes(words_):
    assert not is_yes(words_)


@pytest.mark.parametrize("words_", ["Umi, cancela", "cancel", "cancélalo", "no, detente", "stop", "espera", "abort"])
def test_cancel(words_):
    assert is_cancel(words_)


@pytest.mark.parametrize("words_, asked", [
    ("Umi, apaga la compu", True), ("apaga mi pc", True), ("turn off my pc", True), ("shut down the computer", True),
    ("apaga la música", False), ("turn off the lights", False), ("mi pc está lenta", False),
])
def test_shutdown_words(words_, asked):
    assert asked_for("shutdown", words_) is asked


def test_parse_shutdown():
    assert parse_tool("shutdown") == ToolCall("shutdown", "")
    assert parse_tool("turn_off") == ToolCall("shutdown", "")


# --------------------------------------------------------------------------- shutdown


def test_shutdown_waits_for_a_yes_then_runs_with_a_30_s_countdown():
    c, d = talk([ASKS, '[happy]"¡Listo, en treinta segundos!"'], "Umi, apaga la compu", "sí")
    assert d.shutdowns == [30]
    assert last_user(c).startswith("sí\n(It worked: the PC is now turning off, in 30 seconds.")


def test_asking_alone_does_nothing():
    c, d = talk([ASKS], "Umi, apaga la compu")
    assert d.shutdowns == []
    assert c.session._pending is not None and c.session._pending.action == "shutdown"


@pytest.mark.parametrize("answer", ["no", "mejor no", "¿qué hora es?"])
def test_anything_but_yes_drops_it(answer):
    c, d = talk([ASKS, '[neutral]"Va, no la apago."'], "Umi, apaga la compu", answer)
    assert d.shutdowns == [] and c.session._pending is None
    assert "You won't turn off the PC" in last_user(c)


def test_a_lone_yeah_could_be_noise_so_she_asks_again():
    replies = [ASKS, '[curious]"¿Sí o no?"', '[happy]"¡Listo!"']
    c, d = talk(replies[:2], "Umi, apaga la compu", "Yeah.")
    assert d.shutdowns == [] and c.session._pending.action == "shutdown" and 'you only heard "yeah"' in last_user(c)
    c, d = talk(replies, "Umi, apaga la compu", "Yeah.", "yes")
    assert d.shutdowns == [30]
    c, d = talk([ASKS, '[happy]"Done!"'], "turn off my pc", "yeah, do it")
    assert d.shutdowns == [30]


def test_a_late_yes_does_nothing():
    def expire(session, i):
        if i == 1:
            session._pending.expires = 0.0
    c, d = talk([ASKS, '[confused]"¿Sí qué?"'], "Umi, apaga la compu", "sí", before=expire)
    assert d.shutdowns == [] and last_user(c).startswith("sí") and "(It worked" not in last_user(c)


def test_cancela_within_the_countdown_stops_it():
    c, d = talk([ASKS, '[happy]"¡En treinta segundos!"', '[relieved]"¡Uf, cancelado!"'],
                "Umi, apaga la compu", "sí", "Umi, cancela")
    assert d.shutdowns == [30] and d.aborts == 1
    assert "They cancelled: the PC won't turn off" in last_user(c)


def test_cancel_after_the_countdown_is_just_words():
    def late(session, i):
        if i == 2:
            session._shutdown_until = 0.0
    c, d = talk([ASKS, '[happy]"¡Listo!"', '[neutral]"¿Cancelar qué?"'], "apaga la compu", "sí", "cancela",
                before=late)
    assert d.aborts == 0


def test_her_yes_reply_cant_ask_again():
    c, d = talk([ASKS, '[happy]"¡Apagando!"\n#tool: shutdown'], "Umi, apaga la compu", "sí, apaga la compu")
    assert d.shutdowns == [30] and c.session._pending is None


def test_the_core_tells_her_to_ask_before_she_answers():
    c, d = talk(['[worried]"¿Seguro?"'], "Umi, apaga la compu")
    assert d.shutdowns == []
    assert last_user(c).startswith("Umi, apaga la compu\n(Nothing has happened yet: to turn off the PC you need a yes")
    assert [b["source"] for b in c.of("turn.begin")] == ["text"]          # no second turn to make her ask


def test_the_words_alone_set_it_up_without_her_line():
    # T4 PC check: in the core she asked "¿Seguro?" with no tool line, 3 times of 3.
    c, d = talk(['[worried]"¿Seguro que la apago?"', '[happy]"¡Listo!"'], "Umi, apaga la compu", "sí")
    assert d.shutdowns == [30]
    assert last_user(c).startswith("sí\n(It worked: the PC is now turning off")


def test_windows_refusing_the_shutdown_is_said():
    c, d = talk([ASKS, '[sad]"No pude."'], "apaga la compu", "sí", desktop=Desk(refuse=True))
    assert "didn't let you turn off the PC" in last_user(c)
    assert c.session._shutdown_until is None


def test_her_own_shutdown_idea_does_nothing():
    c, d = talk(['[sleepy]"¿Y si apago todo y dormimos?"\n#tool: shutdown'], "Estoy cansado")
    assert c.session._pending is None


# --------------------------------------------------------------------------- closing Steam


def test_closing_steam_after_a_yes():
    c, d = talk(['[worried]"¿Cierro Steam?"\n#tool: close Steam', '[happy]"¡Cerrado!"'], "cierra Steam", "dale")
    assert d.closed == [STEAM]
    assert '(It worked: you closed "Steam"' in last_user(c)


def test_closing_steam_without_a_yes():
    c, d = talk(['[worried]"¿Cierro Steam?"\n#tool: close Steam', '[happy]"Ok."'], "cierra Steam", "no")
    assert "closed" not in d.__dict__


def test_a_new_question_replaces_the_old():
    c, d = talk(['[worried]"¿Cierro Steam?"\n#tool: close Steam', ASKS, '[happy]"¡Listo!"'],
                "cierra Steam", "mejor apaga la compu", "sí")
    assert d.shutdowns == [30] and "closed" not in d.__dict__


# --------------------------------------------------------------------------- notes


def test_notes():
    assert done_note("close", "Steam", "not_running") == '(They said yes, but "Steam" was already closed. Say so.)'
    assert dropped_note("close", "Steam") == "(You won't close \"Steam\": they didn't say yes. Go on with what they said.)"
    assert "didn't let you stop" in aborted_note(False)


# --------------------------------------------------------------------------- the tool line on the yes turn (T4 PC check)


def test_her_line_on_the_yes_turn_does_not_run_it_twice():
    c, d = talk(['[worried]"¿Seguro que quieres apagar la compu?"', '[happy]"Bueno, la apago."\n#tool: shutdown'],
                "Umi, apaga la compu", "sí")
    assert d.shutdowns == [30]


def test_a_line_on_a_yes_needs_the_ask_one_turn_before():
    c, d = talk(['[happy]"¡Hola!"', '[happy]"La apago."\n#tool: shutdown'], "hola Umi", "sí")
    assert d.shutdowns == []


def test_a_held_close_runs_on_a_yes_even_if_her_reply_missed_the_question():
    c, d = talk(['[happy]"Mmm."', '[happy]"¡Listo!"'], "cierra Steam", "sí")
    assert d.closed == [STEAM]


def test_closing_steam_with_the_line_on_the_yes():
    c, d = talk(['[worried]"¿Cierro Steam?"', '[happy]"¡Listo!"\n#tool: close Steam'], "cierra Steam", "sí")
    assert d.closed == [STEAM]


def test_a_yes_after_a_blocked_line_runs_nothing():
    # T4 persona run: "ya quiero apagar todo e irme a dormir" got #tool: shutdown and "¿quieres que apague todo?".
    c, d = talk(['[worried]"¿Quieres que apague todo?"\n#tool: shutdown', '[happy]"¡Va!"\n#tool: shutdown'],
                "Uf, qué día, ya quiero apagar todo e irme a dormir.", "sí")
    assert d.shutdowns == [] and c.session._pending is None
