"""Is a game running? (T7, design D5, requirements G1 and G5)

A game is a running process whose program file sits in a game install folder of one of Gabox's four
launchers. The launchers themselves are not games.

- Steam: ``steamapps\\common`` in every library listed in ``steamapps\\libraryfolders.vdf``.
- Epic: each game's ``InstallLocation`` in the launcher's manifests (``*.item``).
- Riot: every folder in ``<drive>:\\Riot Games`` except ``Riot Client``.
- Xbox app: ``<drive>:\\XboxGames\\<game>\\Content``.
- Plus any extra folders in settings (``run.game_folders``).

Crash reporters, anti-cheat services and redistributable installers in those folders are not games.

    roots = game_roots(WindowsPlaces.find(), extra=[])
    running_game(process_paths(), roots)        # "eldenring.exe", or None
"""
from __future__ import annotations

import json
import logging
import re
import string
import sys
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import Iterable

log = logging.getLogger("umi.games")

# Never games, even inside a game folder (D5: "a short list").
_NOT_GAMES = {
    "crashreportclient.exe", "unitycrashhandler64.exe", "unitycrashhandler32.exe", "crashpad_handler.exe",
    "easyanticheat.exe", "easyanticheat_eos.exe", "easyanticheat_setup.exe", "easyanticheat_eos_setup.exe",
    "beservice.exe", "beservice_x64.exe", "battleye.exe", "steamerrorreporter.exe", "steamerrorreporter64.exe",
    "ue4prereqsetup_x64.exe", "ueprereqsetup_x64.exe", "uninstall.exe", "unins000.exe", "vc_redist.x64.exe",
    "vc_redist.x86.exe", "dxsetup.exe",
}
_NOT_GAME_FOLDERS = {"steamworks shared", "_commonredist", "commonredist", "redist", "directx", "installers",
                     "wallpaper_engine"}         # a Steam app that runs all day; Umi must not sleep for it
_VDF_PATH = re.compile(r'"path"\s+"((?:[^"\\]|\\.)*)"')


@dataclass
class Places:
    """Where the launchers keep their lists (found on the PC; tests pass fake folders)."""

    steam: Path | None = None                       # Steam's own folder (has steamapps\\libraryfolders.vdf)
    epic_manifests: Path | None = None              # ...\\Epic\\EpicGamesLauncher\\Data\\Manifests
    drives: list[Path] = field(default_factory=list)  # C:\\, D:\\, ...


def _key(path: object) -> str:
    """A path to compare: Windows-style, lowercase, no trailing separator."""
    return str(PureWindowsPath(str(path).replace("/", "\\"))).rstrip("\\").lower()


def steam_libraries(steam: Path) -> list[str]:
    vdf = steam / "steamapps" / "libraryfolders.vdf"
    paths = [str(steam)]
    try:
        text = vdf.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [_key(PureWindowsPath(p) / "steamapps" / "common") for p in paths]
    paths += [m.group(1).replace("\\\\", "\\") for m in _VDF_PATH.finditer(text)]
    return sorted({_key(PureWindowsPath(p) / "steamapps" / "common") for p in paths})


def epic_installs(manifests: Path) -> list[str]:
    found = []
    try:
        items = sorted(manifests.glob("*.item"))
    except OSError:
        return []
    for item in items:
        try:
            where = json.loads(item.read_text(encoding="utf-8", errors="replace")).get("InstallLocation")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(where, str) and where.strip():
            found.append(_key(where))
    return found


def riot_games(drives: Iterable[Path]) -> list[str]:
    found = []
    for drive in drives:
        try:
            folders = [p for p in (drive / "Riot Games").iterdir() if p.is_dir()]
        except OSError:
            continue
        found += [_key(p) for p in folders if p.name.lower() != "riot client"]
    return found


def xbox_games(drives: Iterable[Path]) -> list[str]:
    found = []
    for drive in drives:
        try:
            folders = [p for p in (drive / "XboxGames").iterdir() if p.is_dir()]
        except OSError:
            continue
        found += [_key(p / "Content") for p in folders]
    return found


def game_roots(places: Places, extra: Iterable[str] = ()) -> list[str]:
    roots = []
    if places.steam is not None:
        roots += steam_libraries(places.steam)
    if places.epic_manifests is not None:
        roots += epic_installs(places.epic_manifests)
    roots += riot_games(places.drives) + xbox_games(places.drives)
    roots += [_key(p) for p in extra if str(p).strip()]
    return sorted(set(roots))


def is_game(exe: str, roots: Iterable[str]) -> bool:
    path = _key(exe)
    name = path.rsplit("\\", 1)[-1]
    if not name.endswith(".exe") or name in _NOT_GAMES:
        return False
    for root in roots:
        if path.startswith(root + "\\"):
            inside = path[len(root) + 1:].split("\\")[:-1]
            return not any(part in _NOT_GAME_FOLDERS for part in inside)
    return False


def running_game(exes: Iterable[str], roots: Iterable[str]) -> str | None:
    """The program name of a running game, or None."""
    roots = list(roots)
    for exe in exes:
        if exe and is_game(exe, roots):
            return PureWindowsPath(exe).name
    return None


# --------------------------------------------------------------------------- the real PC


def find_places() -> Places:
    """Steam from the registry (or its default folder), Epic's manifests, and every drive."""
    places = Places()
    if sys.platform != "win32":
        return places
    import os
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            places.steam = Path(winreg.QueryValueEx(key, "SteamPath")[0])
    except OSError:
        default = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam"
        places.steam = default if default.exists() else None
    program_data = Path(os.environ.get("ProgramData", r"C:\ProgramData"))
    manifests = program_data / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"
    places.epic_manifests = manifests if manifests.exists() else None
    places.drives = [Path(f"{letter}:\\") for letter in string.ascii_uppercase if Path(f"{letter}:\\").exists()]
    return places


def process_paths() -> list[str]:
    """Program files of the running processes (the ones Windows lets us read)."""
    import psutil

    paths = []
    for proc in psutil.process_iter(["exe"]):
        exe = proc.info.get("exe")
        if exe:
            paths.append(exe)
    return paths


class GameWatch:
    """What umi-run asks every few seconds. The folders are looked up again each minute (a new library or
    a new game shows up without a restart)."""

    def __init__(self, extra: Iterable[str] = (), refresh_s: float = 60.0):
        import time

        self._time = time.monotonic
        self.extra = list(extra)
        self.refresh_s = refresh_s
        self._roots: list[str] = []
        self._at = float("-inf")

    def roots(self) -> list[str]:
        if self._time() - self._at >= self.refresh_s:
            self._roots = game_roots(find_places(), self.extra)
            self._at = self._time()
            log.info("games: watching %d folders", len(self._roots))
        return self._roots

    def __call__(self) -> str | None:
        return running_game(process_paths(), self.roots())
