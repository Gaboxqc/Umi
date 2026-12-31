"""The core reads PC commands from the user's words (umi/commands.py)."""
from __future__ import annotations

import pytest
from test_pc import START_MENU

from umi.apps import find
from umi.commands import Command, read


def known(name: str) -> bool:
    return find(name, START_MENU).kind != "none"


@pytest.mark.parametrize("text, command", [
    ("Umi, abre Steam.", Command("open", "steam")),
    ("Open Brave, please.", Command("open", "brave")),
    ("¿Me abres el Epic Games Launcher?", Command("open", "epic games launcher")),
    ("ábreme el Steam porfa", Command("open", "steam")),
    ("Can you start Steam?", Command("open", "steam")),
    ("pon Brave", Command("open", "brave")),
    ("Umi, cierra Brave.", Command("close", "brave")),
    ("ciérrame el Steam", Command("close", "steam")),
    ("Close Steam, please.", Command("close", "steam")),
    ("quit Brave now", Command("close", "brave")),
    ("Switch to Steam.", Command("switch", "steam")),
    ("cambia a Brave", Command("switch", "brave")),
    ("Minimiza todo, porfa.", Command("minimize_all")),
    ("Umi, minimize everything", Command("minimize_all")),
    ("Close all windows, please.", Command("close_all")),
    ("cierra todas las ventanas", Command("close_all")),
    ("Umi Cierratora Ventanas", Command("close_all")),               # how Whisper heard it on the friend's PC
    ("Umi Sierra Steam.", Command("close", "steam")),                       # "sierra" sounds like "cierra"
    ("Sierra todas las ventanas", Command("close_all")),
    ("UMI Sierra Word", Command("close", "Word", known=False)),
    ("Umi, apaga la compu.", Command("shutdown")),
    ("turn off my pc", Command("shutdown")),
    ("oye Umi, puedes abrir el Xbox", Command("open", "xbox")),
    ("Hola Umi. Abre Steam", Command("open", "steam")),
])
def test_commands(text, command):
    assert read(text, known) == command


@pytest.mark.parametrize("text", [
    "Sierra Nevada está preciosa en invierno.", "Fui a la sierra con Steam abierto.",
    "Steam está lentísimo hoy.", "I opened Brave earlier and it crashed on me.", "Brave se cerró solo otra vez, qué raro.",
    "Uf, qué día, ya quiero apagar todo e irme a dormir.", "no abras Steam", "don't close Brave", "¿cómo abro Steam?",
    "how do I open Brave?", "I start work at 9", "cierra la puerta", "apaga la luz", "Thanks! How was your day?",
    "Ponme un temporizador de 10 minutos para la pasta", "my brother runs a shop", "abre la puerta",
    "close your eyes", "open it", "ábrelo", "inicia sesión", "pon música", "start the timer", "open the door, please",
    "cierra los ojos un rato", "switch to Photoshop", "quit smoking", "Umi, open up to me",
    "Mañana es el gran día, qué nervios.",
])
def test_not_commands(text):
    assert read(text, known) is None


@pytest.mark.parametrize("text, command", [
    ("abre Photoshop", Command("open", "Photoshop", known=False)),
    ("Umi, open Photoshop, please.", Command("open", "Photoshop", known=False)),
    ("ábreme el Photoshop porfa", Command("open", "Photoshop", known=False)),
    ("cierra Spotify", Command("close", "Spotify", known=False)),
    ("Launch Visual Studio Code", Command("open", "Visual Studio Code", known=False)),
])
def test_a_clear_command_for_an_unknown_app(text, command):
    assert read(text, known) == command


# --------------------------------------------------------------------------- in a conversation


from test_pc import FakeDesktop, client_with_pc  # noqa: E402
from test_pc_windows import ALL, BRAVE_1, BRAVE_2, STEAM, desk  # noqa: E402
from test_turns import run  # noqa: E402


def say(reply, words_, desktop=None):
    async def main():
        c, d = client_with_pc(reply, desktop=desktop if desktop is not None else desk())
        await c.start()
        await c.say(type="user.text", turn_id="t1", text=words_)
        await c.session.drain()
        await c.session.close()
        return c, d
    return run(main())


def first_user(c):
    return c.llm.requests[0][-1]["content"]


def test_she_says_what_the_core_did_without_any_tool_line():
    c, d = say('[happy]"¡Abriendo Steam!"', "Umi, abre Steam", desktop=FakeDesktop())
    assert d.launched == [START_MENU[0].app_id]
    assert first_user(c).startswith('Umi, abre Steam\n(Done: you are opening "Steam" now.')


def test_her_tool_line_does_not_run_it_twice():
    c, d = say('[happy]"¡Abriendo Steam!"\n#tool: open Steam', "Umi, abre Steam", desktop=FakeDesktop())
    assert d.launched == [START_MENU[0].app_id]


def test_already_open_comes_to_the_front():
    c, d = say('[happy]"¡Ahí está!"', "cambia a Brave")
    assert d.focused == [BRAVE_1] and "already open" in first_user(c)


def test_close_by_words():
    c, d = say('[happy]"¡Listo!"', "Umi, cierra Brave.")
    assert d.closed == [BRAVE_1, BRAVE_2] and '(Done: you closed "Brave".' in first_user(c)


def test_close_all_by_words():
    c, d = say('[happy]"¡Todo cerrado!"', "cierra todas las ventanas")
    assert STEAM in d.closed and "(Done: you closed" in first_user(c)


def test_minimize_all_by_words():
    c, d = say('[happy]"¡Listo!"', "Minimiza todo, porfa.")
    assert len(d.minimized) == 5 and "(Done: you minimized 5 windows." in first_user(c)


def test_a_mention_runs_nothing_and_gets_no_note():
    c, d = say('[annoyed]"Uf."', "Steam está lentísimo hoy.")
    assert "closed" not in d.__dict__ and d.launched == [] and first_user(c).startswith("Steam está lentísimo hoy.")
    assert "(Done" not in first_user(c)


def test_an_unknown_app_gets_a_not_found_note_before_she_answers():
    c, d = say('[sad]"No lo tengo."', "abre Photoshop", desktop=FakeDesktop(ALL))
    assert d.launched == [] and "(Done" not in first_user(c)
    assert '(You looked for an app called "Photoshop", but it isn\'t in the Start menu.' in first_user(c)


def test_her_line_for_an_unknown_app_does_not_run_after_the_note():
    c, d = say('[happy]"¡Voy!"\n#tool: open Photoshop', "abre Photoshop", desktop=FakeDesktop(ALL))
    assert d.launched == [] and len(c.llm.requests) == 1


def test_the_note_names_the_reply_language():
    c, _ = say('[happy]"Opening Steam!"', "Umi, open Steam, please.", desktop=FakeDesktop())
    assert 'now. Say so in a few words. Reply in English.)' in first_user(c)
    c, _ = say('[happy]"¡Abriendo Steam!"', "Umi, abre Steam", desktop=FakeDesktop())
    assert 'now. Say so in a few words. Reply in Spanish.)' in first_user(c)


@pytest.mark.parametrize("text", ["Umi, a dormir.", "Vete a dormir", "Duérmete ya", "Go to sleep, Umi.",
                                  "Okay Umi, go to sleep now please", "Umi, time to sleep"])
def test_go_to_sleep(text):
    assert read(text, lambda name: False) == Command("sleep")


@pytest.mark.parametrize("text", ["Ya me voy a dormir.", "I need to go to sleep early today",
                                  "No pude dormir anoche", "My dog won't go to sleep"])
def test_talking_about_sleep_is_not_a_command(text):
    assert read(text, lambda name: False) is None


def test_wake_words():
    from umi.wake import heard_name, said_more
    assert heard_name("Umi.") == "umi" and heard_name("¿UMI?") == "umi" and heard_name("Hola, Humi") == "humi"
    assert heard_name("U mi, despierta") == "u mi"
    assert heard_name("You me") is None and heard_name("Mi mamá") is None and heard_name("") is None
    assert not said_more("Hola Umi") and not said_more("Umi, despierta")
    assert said_more("Umi, ¿qué hora es?") and said_more("Umi open Steam please")
