"""T2: opening apps by name (backend/umi/apps.py, backend/umi/pc.py, the session's #tool: open)."""
from __future__ import annotations

import pytest
from test_session import Client
from test_turns import run

from umi.apps import App, AppIndex, find, parse_start_apps, score, words
from umi.pc import FAILED, NOT_FOUND, OPENED, PC, SEVERAL, SWITCHED, Result, Window, window_of
from umi.tools import asked_for, open_note, parse_tool, ToolCall

START_MENU = [
    App("Steam", "{7C5A40EF-A0FB-4BFC-874A-C0F2E0B9FA8E}\\Steam\\steam.exe"),
    App("Brave", "Brave"),
    App("Epic Games Launcher", "{7C5A40EF-A0FB-4BFC-874A-C0F2E0B9FA8E}\\Epic Games\\Launcher\\EpicGamesLauncher.exe"),
    App("Xbox", "Microsoft.GamingApp_8wekyb3d8bbwe!Microsoft.Xbox.App"),
    App("Riot Client", "C:\\Riot Games\\Riot Client\\RiotClientServices.exe"),
    App("Microsoft Edge", "MSEdge"),
    App("Microsoft Excel", "Microsoft.Office.EXCEL.EXE.15"),
]


# --------------------------------------------------------------------------- finding apps


def test_words_drop_accents_and_noise():
    assert words("Epic Games Launcher") == ["epic", "games"]
    assert words("the Xbox app") == ["xbox"]
    assert words("Música") == ["musica"]


@pytest.mark.parametrize("said, app", [
    ("Steam", "Steam"), ("steam", "Steam"), ("Brave", "Brave"), ("el brave", "Brave"),
    ("Epic Games Launcher", "Epic Games Launcher"), ("epic games", "Epic Games Launcher"),
    ("Epic", "Epic Games Launcher"), ("the Xbox app", "Xbox"), ("Riot", "Riot Client"),
    ("Stean", "Steam"),                                              # a misheard letter
])
def test_finds_one_app(said, app):
    found = find(said, START_MENU)
    assert found.kind == "one" and found.apps[0].name == app


def test_two_close_names_ask_which():
    found = find("Microsoft", START_MENU)
    assert found.kind == "several"
    assert {a.name for a in found.apps} == {"Microsoft Edge", "Microsoft Excel"}


@pytest.mark.parametrize("said", ["Photoshop", "", "la", "Spotify"])
def test_nothing_fits(said):
    assert find(said, START_MENU).kind == "none"


def test_the_same_name_twice_is_not_a_question():
    found = find("Steam", START_MENU + [App("Steam", "another-id")])
    assert found.kind == "one"


def test_exact_name_beats_a_longer_one():
    found = find("Steam", START_MENU + [App("Steam VR", "vr")])
    assert found.kind == "one" and found.apps[0].name == "Steam"


def test_score_is_between_0_and_1():
    assert score("Steam", "Steam") == 1.0 and score("", "Steam") == 0.0
    assert 0 <= score("Brave", "Epic Games Launcher") < 0.75


def test_parse_start_apps():
    one = parse_start_apps('{"Name": "Steam", "AppID": "steam-id"}')
    assert one == [App("Steam", "steam-id")]
    many = parse_start_apps('[{"Name": "Brave", "AppID": "Brave"}, {"Name": "Uninstall Brave", "AppID": "u"},'
                            ' {"Name": "", "AppID": "x"}, {"Name": "No id", "AppID": null}]')
    assert many == [App("Brave", "Brave")]
    assert parse_start_apps("") == []


def test_the_index_loads_once_and_reloads_on_a_miss():
    calls = []

    def loader():
        calls.append(1)
        return START_MENU if len(calls) == 1 else START_MENU + [App("Spotify", "spotify")]

    index = AppIndex(loader)
    assert index.find("Steam").kind == "one" and index.find("Brave").kind == "one"
    assert len(calls) == 1
    assert index.find("Spotify").apps[0].name == "Spotify"            # installed since: a reload finds it
    assert len(calls) == 2


# --------------------------------------------------------------------------- opening them


class FakeDesktop:
    def __init__(self, windows=(), fail=False, focus_ok=True):
        self._windows = list(windows)
        self.launched: list[str] = []
        self.focused: list[Window] = []
        self.fail = fail
        self.focus_ok = focus_ok

    def windows(self):
        return list(self._windows)

    def launch(self, app_id):
        if self.fail:
            raise OSError("access denied")
        self.launched.append(app_id)

    def focus(self, window):
        self.focused.append(window)
        return self.focus_ok

    # T3
    closed: list[Window]
    minimized: list[Window]
    own: set[int] = set()

    def close(self, window):
        self.__dict__.setdefault("closed", []).append(window)
        return not self.fail

    def minimize(self, window):
        self.__dict__.setdefault("minimized", []).append(window)
        return not self.fail

    def own_pids(self):
        return self.own


STEAM_WINDOW = Window(11, "Steam", "C:\\Program Files (x86)\\Steam\\bin\\cef\\cef.win7x64\\steamwebhelper.exe")
BRAVE_WINDOW = Window(22, "Umi docs - Brave", "C:\\Program Files\\BraveSoftware\\Brave-Browser\\Application\\brave.exe")
EPIC_WINDOW = Window(33, "Epic Games Launcher", "C:\\Program Files\\Epic Games\\Launcher\\EpicGamesLauncher.exe")
NOTEPAD = Window(44, "steam notes.txt - Notepad", "C:\\Windows\\notepad.exe")


def pc(desktop, wait_s=0.0):
    return PC(AppIndex(lambda: START_MENU), desktop, wait_s=wait_s, sleep=lambda _s: None)


def test_opens_an_app_by_its_start_menu_id():
    desk = FakeDesktop()
    assert pc(desk).open("steam") == Result(OPENED, "Steam")
    assert desk.launched == [START_MENU[0].app_id]


def test_an_app_already_running_comes_to_the_front_instead():
    desk = FakeDesktop([NOTEPAD, BRAVE_WINDOW, STEAM_WINDOW])
    result = pc(desk).open("Brave")
    assert result.status == SWITCHED and desk.focused == [BRAVE_WINDOW] and desk.launched == []


def test_if_focus_is_refused_it_opens_the_app():
    desk = FakeDesktop([STEAM_WINDOW], focus_ok=False)
    assert pc(desk).open("Steam").status == OPENED and desk.launched


def test_several_and_none_open_nothing():
    desk = FakeDesktop()
    several = pc(desk).open("Microsoft")
    assert several.status == SEVERAL and set(several.choices) == {"Microsoft Edge", "Microsoft Excel"}
    assert pc(desk).open("Photoshop").status == NOT_FOUND
    assert desk.launched == []


def test_windows_saying_no_is_a_failure_not_a_crash():
    result = pc(FakeDesktop(fail=True)).open("Epic Games")
    assert result.status == FAILED and result.app == "Epic Games Launcher" and "denied" in result.why


@pytest.mark.parametrize("app, window", [
    (START_MENU[0], STEAM_WINDOW), (START_MENU[1], BRAVE_WINDOW), (START_MENU[2], EPIC_WINDOW),
])
def test_window_of(app, window):
    assert window_of(app, [NOTEPAD, STEAM_WINDOW, BRAVE_WINDOW, EPIC_WINDOW]) == window


def test_a_title_that_only_mentions_the_app_is_not_its_window():
    assert window_of(START_MENU[0], [NOTEPAD]) is None


# --------------------------------------------------------------------------- the tool in a conversation


@pytest.mark.parametrize("words_, asked", [
    ("Umi, abre Steam", True), ("¿Me abres el Epic Games Launcher?", True), ("Open Brave please", True),
    ("ábreme Brave", True), ("cambia a Brave", True), ("Can you start Steam?", True),
    ("Steam está lentísimo hoy.", False), ("I opened Brave earlier and it crashed", False),
    ("Thanks! How was your day?", False),
])
def test_open_needs_an_open_word(words_, asked):
    assert asked_for("open", words_) is asked


def test_parse_open():
    assert parse_tool("open Epic Games Launcher") == ToolCall("open", "Epic Games Launcher")


def test_open_notes():
    assert open_note(OPENED, "Steam") is None and open_note(SWITCHED, "Steam") is None
    assert open_note(SEVERAL, "Microsoft", ["Microsoft Edge", "Microsoft Excel"]) == \
        '(You looked for "Microsoft" and found several apps: Microsoft Edge, Microsoft Excel. Ask which one.)'
    assert "isn't in the Start menu" in open_note(NOT_FOUND, "Photoshop")
    assert "didn't let you" in open_note(FAILED, "Steam")


def client_with_pc(*scripts, desktop=None):
    c = Client(*scripts, voice=False, hearing=False)
    desk = desktop or FakeDesktop()
    c.session.engines.pc = pc(desk)
    return c, desk


def test_abre_steam_opens_steam():
    async def main():
        c, desk = client_with_pc('[happy]"¡Abriendo Steam!"\n#tool: open Steam')
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Umi, abre Steam")
        await c.session.drain()
        await c.session.close()
        return c, desk
    c, desk = run(main())
    assert desk.launched == [START_MENU[0].app_id]
    assert [b["source"] for b in c.of("turn.begin")] == ["text"]          # it worked: nothing more to say


def test_an_open_nobody_asked_for_does_nothing():
    async def main():
        c, desk = client_with_pc('[annoyed]"¡Qué lento!"\n#tool: open Steam')
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Steam está lentísimo hoy.")
        await c.session.drain()
        await c.session.close()
        return desk
    assert run(main()).launched == []


def test_an_app_that_isnt_there_gets_a_spoken_answer():
    """Her tool line (the fallback, for words the core doesn't read) for an app that isn't there."""
    async def main():
        c, desk = client_with_pc('[happy]"¡Voy!"\n#tool: open Photoshop', '[sad]"No lo encuentro."')
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Quiero usar Photoshop, ¿me lo abres?")
        await c.session.drain()
        await c.session.close()
        return c, desk
    c, desk = run(main())
    assert desk.launched == []
    assert c.of("turn.begin")[-1]["source"] == "proactive"
    assert c.llm.requests[-1][-1]["content"].startswith('(You looked for an app called "Photoshop"')


def test_two_fitting_apps_make_her_ask_which():
    async def main():
        c, desk = client_with_pc('[happy]"¡Claro!"\n#tool: open Microsoft', '[neutral]"¿Cuál?"')
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Abre Microsoft")
        await c.session.drain()
        await c.session.close()
        return c, desk
    c, desk = run(main())
    assert desk.launched == []
    assert "Ask which one" in c.llm.requests[-1][-1]["content"]


def test_without_pc_control_she_says_it_didnt_work():
    async def main():
        c = Client('[happy]"¡Abriendo!"\n#tool: open Steam', '[sad]"No pude."', voice=False, hearing=False)
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Abre Steam")
        await c.session.drain()
        await c.session.close()
        return c
    c = run(main())
    assert c.of("turn.begin")[-1]["source"] == "proactive"


# --------------------------------------------------------------------------- T2 PC check fixes


def test_powershell_output_is_read_as_utf8_with_or_without_a_bom():
    from umi.apps import GET_START_APPS, decode_output

    assert "OutputEncoding" in GET_START_APPS[-1] and "UTF8" in GET_START_APPS[-1]
    text = '[{"Name": "Música", "AppID": "m"}]'
    assert parse_start_apps(decode_output(text.encode("utf-8"))) == [App("Música", "m")]
    assert parse_start_apps(decode_output(b"\xef\xbb\xbf" + text.encode("utf-8"))) == [App("Música", "m")]
    assert "Steam" in decode_output(b'[{"Name": "Steam", "AppID": "s"}, {"Name": "\xff", "AppID": "x"}]')


def test_a_start_menu_that_cannot_be_read_is_a_failure_not_a_missing_app():
    def broken() -> list[App]:
        raise RuntimeError("Get-StartApps returned no apps")

    result = PC(AppIndex(broken), FakeDesktop()).open("Steam")
    assert result.status == FAILED and "no apps" in result.why


def test_a_longer_missing_app_does_not_open_a_shorter_one():
    menu = START_MENU + [App("Photos", "Microsoft.Windows.Photos_8wekyb3d8bbwe!App")]
    assert find("Photoshop", menu).kind == "none"
    assert find("Photos", menu).apps[0].name == "Photos"
    assert find("Stean", menu).apps[0].name == "Steam"


class SlowDesktop(FakeDesktop):
    """The app's window appears only after the n-th launch."""

    def __init__(self, window, appears_after):
        super().__init__()
        self.window, self.appears_after = window, appears_after

    def windows(self):
        return [self.window] if len(self.launched) >= self.appears_after else []


def test_open_waits_for_the_window():
    d = SlowDesktop(STEAM_WINDOW, 1)
    assert pc(d, wait_s=2).open("Steam") == Result(OPENED, "Steam") and len(d.launched) == 1


def test_open_launches_again_when_nothing_shows_up():
    d = SlowDesktop(STEAM_WINDOW, 2)
    assert pc(d, wait_s=2).open("Steam") == Result(OPENED, "Steam") and len(d.launched) == 2


def test_open_says_in_the_log_when_it_never_showed_up():
    d = SlowDesktop(STEAM_WINDOW, 99)
    result = pc(d, wait_s=2).open("Steam")
    assert result.status == OPENED and "no window" in result.why and len(d.launched) == 2
