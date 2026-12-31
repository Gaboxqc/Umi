"""T3: close, switch, minimize all, close all (backend/umi/pc.py, the session's PC tools)."""
from __future__ import annotations

import pytest
from test_pc import START_MENU, FakeDesktop, client_with_pc, pc
from test_turns import run

from umi.apps import App
from umi.pc import (ASK_FIRST, CLOSED, FAILED, MINIMIZED, NOT_FOUND, NOT_RUNNING, OPENED, SWITCHED, Result,
                    Window, ancestors, hers, kept_by_all)
from umi.tools import ToolCall, ToolError, asked_for, parse_tool, pc_note

BRAVE_1 = Window(21, "Umi docs - Brave", "C:\\Program Files\\BraveSoftware\\Brave-Browser\\Application\\brave.exe", 210)
BRAVE_2 = Window(22, "Gmail - Brave", "C:\\Program Files\\BraveSoftware\\Brave-Browser\\Application\\brave.exe", 210)
STEAM = Window(11, "Steam", "C:\\Program Files (x86)\\Steam\\steamwebhelper.exe", 110)
EXPLORER = Window(31, "Downloads", "C:\\Windows\\explorer.exe", 310, "CabinetWClass")
DESKTOP = Window(32, "Program Manager", "C:\\Windows\\explorer.exe", 310, "Progman")
UMI_APP = Window(41, "Umi", "C:\\Program Files\\Umi\\umi.exe", 410)
TERMINAL = Window(51, "llama-server", "C:\\Program Files\\WindowsApps\\Microsoft.WindowsTerminal\\WindowsTerminal.exe", 510)
PYCHARM = Window(61, "Umi – app.py", "C:\\Program Files\\JetBrains\\PyCharm\\bin\\pycharm64.exe", 610)
ALL = [BRAVE_1, BRAVE_2, STEAM, EXPLORER, DESKTOP, UMI_APP, TERMINAL, PYCHARM]


def desk(windows=ALL, own=(), fail=False):
    d = FakeDesktop(windows, fail=fail)
    d.own = set(own)
    return d


# --------------------------------------------------------------------------- close


def test_close_sends_close_to_every_window_of_the_app():
    d = desk()
    assert pc(d).close("brave") == Result(CLOSED, "Brave", count=2)
    assert d.closed == [BRAVE_1, BRAVE_2]


def test_closing_steam_or_epic_waits_for_a_yes():
    d = desk()
    assert pc(d).close("Steam").status == ASK_FIRST
    assert pc(d).close("Epic Games Launcher").status == ASK_FIRST
    assert "closed" not in d.__dict__


def test_closing_an_app_that_isnt_open():
    assert pc(desk([STEAM])).close("Brave") == Result(NOT_RUNNING, "Brave")


def test_close_unknown_or_refused():
    assert pc(desk()).close("Photoshop").status == NOT_FOUND
    assert pc(desk(fail=True)).close("Brave").status == FAILED


def test_close_never_touches_her_own_processes():
    d = desk(own={210})                      # say Brave were the process she runs in
    assert pc(d).close("Brave").status == NOT_RUNNING


# --------------------------------------------------------------------------- switch


def test_switch_brings_a_running_app_forward_or_opens_it():
    d = desk()
    assert pc(d).switch("Brave").status == SWITCHED and d.focused == [BRAVE_1]
    d = desk([STEAM])
    assert pc(d).switch("Brave").status == OPENED and d.launched == ["Brave"]


# --------------------------------------------------------------------------- minimize all, close all


def test_minimize_all_leaves_her_the_desktop_and_terminals():
    d = desk(own={610})                      # the core was started from PyCharm
    assert pc(d).minimize_all() == Result(MINIMIZED, count=4)
    assert d.minimized == [BRAVE_1, BRAVE_2, STEAM, EXPLORER]


def test_close_all_closes_every_app_window_but_hers():
    d = desk(own={610})
    assert pc(d).close_all() == Result(CLOSED, count=4)
    assert UMI_APP not in d.closed and DESKTOP not in d.closed and TERMINAL not in d.closed
    assert PYCHARM not in d.closed


def test_close_all_with_nothing_open_is_fine():
    assert pc(desk([DESKTOP, UMI_APP])).close_all() == Result(CLOSED, count=0)


def test_close_all_refused_everywhere_is_a_failure():
    assert pc(desk(fail=True)).close_all().status == FAILED


def test_kept_by_all():
    assert kept_by_all(DESKTOP, set()) and kept_by_all(UMI_APP, set()) and kept_by_all(TERMINAL, set())
    assert not kept_by_all(BRAVE_1, set()) and kept_by_all(BRAVE_1, {210})


def test_the_terminal_that_runs_llama_server_is_hers():
    # T3 PC check: llama-server (28928) in pwsh (19340) in Warp (10560); the core (100) in another window.
    parents = {28928: 19340, 19340: 10560, 10560: 4, 100: 50, 50: 4, 777: 4}
    names = {28928: "llama-server.exe", 19340: "pwsh.exe", 10560: "warp.exe", 100: "python.exe", 777: "warp.exe"}
    assert hers(100, parents, names) == {100, 50, 4, 28928, 19340, 10560}
    warp = Window(71, "~\\PycharmProjects\\Umi", "C:\\Program Files\\Warp\\warp.exe", 10560)
    other_warp = Window(72, "notes", "C:\\Program Files\\Warp\\warp.exe", 777)
    d = desk([warp, other_warp, BRAVE_1], own=hers(100, parents, names))
    assert pc(d).close_all() == Result(CLOSED, count=2) and warp not in d.closed


def test_ancestors_walks_up_and_stops():
    assert ancestors(5, {5: 4, 4: 3, 3: 0}) == {5, 4, 3}
    assert ancestors(5, {5: 4, 4: 5}) == {5, 4}                  # a loop
    assert ancestors(5, {}) == {5}


# --------------------------------------------------------------------------- tool lines and words


@pytest.mark.parametrize("line, call", [
    ("close Brave", ToolCall("close", "Brave")),
    ("switch Steam", ToolCall("switch", "Steam")),
    ("minimize_all", ToolCall("minimize_all", "")),
    ("minimize everything", ToolCall("minimize_all", "")),
    ("close_all", ToolCall("close_all", "")),
    ("close all", ToolCall("close_all", "")),
    ("close todas las ventanas", ToolCall("close_all", "")),
])
def test_parse_pc_tools(line, call):
    assert parse_tool(line) == call


def test_close_needs_an_app():
    with pytest.raises(ToolError):
        parse_tool("close")


@pytest.mark.parametrize("tool, words_, asked", [
    ("close", "Umi, cierra Brave", True), ("close", "ciérrame el Steam", True), ("close", "Close Brave please", True),
    ("close", "quit Steam", True), ("close", "Brave se cerró solo otra vez", False),
    ("close", "I closed it already", False),
    ("switch", "cambia a Brave", True), ("switch", "switch to Steam", True), ("switch", "abre Brave", True),
    ("minimize_all", "minimiza todo", True), ("minimize_all", "Umi, minimize everything", True),
    ("minimize_all", "Steam está lentísimo", False),
    ("close_all", "cierra todas las ventanas", True), ("close_all", "Close all windows", True),
    ("close_all", "cierra todo", True), ("close_all", "cierra Brave", False),
    ("close_all", "todo bien, gracias", False),
])
def test_pc_tools_need_their_words(tool, words_, asked):
    assert asked_for(tool, words_) is asked


def test_pc_notes():
    assert pc_note("close", CLOSED, "Brave") is None and pc_note("minimize_all", MINIMIZED) is None
    assert "nothing to close" in pc_note("close", NOT_RUNNING, "Brave")
    assert pc_note("close_all", FAILED) == "(You tried to close the windows, but Windows didn't let you. Say it didn't work.)"
    assert pc_note("close", FAILED, "Brave") == \
        '(You tried to close "Brave", but Windows didn\'t let you. Say it didn\'t work.)'


# --------------------------------------------------------------------------- in a conversation


def say_once(reply, words_, *more, desktop=None):
    async def main():
        c, d = client_with_pc(reply, *more, desktop=desktop or desk())
        await c.start()
        await c.say(type="user.text", turn_id="t1", text=words_)
        await c.session.drain()
        await c.session.close()
        return c, d
    return run(main())


def test_cierra_brave_closes_brave():
    c, d = say_once('[happy]"¡Listo, cerrando Brave!"\n#tool: close Brave', "Umi, cierra Brave")
    assert d.closed == [BRAVE_1, BRAVE_2]
    assert [b["source"] for b in c.of("turn.begin")] == ["text"]


def test_close_all_windows_runs_without_asking():
    c, d = say_once('[happy]"¡Cerrando todo!"\n#tool: close_all', "Umi, cierra todas las ventanas")
    assert UMI_APP not in d.closed and len(d.closed) == 5          # PyCharm is not hers in this test
    assert [b["source"] for b in c.of("turn.begin")] == ["text"]


def test_minimize_from_her_own_idea_does_nothing():
    c, d = say_once('[teasing]"Uy, cuánta ventana."\n#tool: minimize_all', "Tengo mil ventanas abiertas")
    assert "minimized" not in d.__dict__


def test_closing_steam_waits_and_she_is_told_to_ask():
    c, d = say_once('[worried]"¿Seguro?"', "cierra Steam")
    assert "closed" not in d.__dict__
    assert c.llm.requests[0][-1]["content"].startswith(
        'cierra Steam\n(Nothing has happened yet: to close "Steam" you need a yes first.')


def test_switch_runs_open_when_the_app_isnt_running():
    c, d = say_once('[happy]"¡Voy!"\n#tool: switch Brave', "cambia a Brave", desktop=desk([STEAM]))
    assert d.launched == ["Brave"]


def test_start_menu_fixture_has_brave():
    assert App("Brave", "Brave") in START_MENU


# --------------------------------------------------------------------------- a misheard name (friend's test, 2026-12-30)


EXCEL = Window(71, "Book1 - Excel", "C:\\Program Files\\Microsoft Office\\root\\Office16\\EXCEL.EXE", 710)


def with_excel(windows):
    from umi.apps import AppIndex
    from umi.pc import PC
    d = desk(windows)
    return PC(AppIndex(lambda: START_MENU + [App("Excel", "excel-id")]), d, wait_s=0.0, sleep=lambda _s: None), d


def test_a_misheard_name_of_an_open_app_is_asked_about_first():
    p, d = with_excel([EXCEL, STEAM])
    assert p.close("Ezel") == Result(ASK_FIRST, "Excel")
    assert "closed" not in d.__dict__


def test_no_guess_when_it_isnt_open_or_not_close_enough():
    assert with_excel([STEAM])[0].close("Ezel").status == NOT_FOUND
    p, _ = with_excel([EXCEL, STEAM, *ALL])
    for said in ("Photoshop", "Spotify", "la", "cosas"):
        assert p.close(said).status == NOT_FOUND, said


def test_a_yes_never_turns_into_a_guess():
    assert with_excel([EXCEL])[0].close("Ezel", confirmed=True).status == NOT_FOUND
