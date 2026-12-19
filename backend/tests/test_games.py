"""T7: what counts as a game (umi/games.py), with fake launcher folders."""
from __future__ import annotations

import json

import pytest

from umi.games import Places, epic_installs, game_roots, is_game, running_game, steam_libraries

VDF = r'''
"libraryfolders"
{
	"0"
	{
		"path"		"C:\\Program Files (x86)\\Steam"
		"label"		""
	}
	"1"
	{
		"path"		"D:\\SteamLibrary"
	}
}
'''


def places(tmp_path):
    steam = tmp_path / "Steam"
    (steam / "steamapps").mkdir(parents=True)
    (steam / "steamapps" / "libraryfolders.vdf").write_text(VDF, encoding="utf-8")
    epic = tmp_path / "Manifests"
    epic.mkdir()
    (epic / "A1.item").write_text(json.dumps({"DisplayName": "Fortnite", "InstallLocation": "E:\\Epic Games\\Fortnite"}))
    (epic / "broken.item").write_text("{not json")
    drive = tmp_path / "drive"
    for folder in ("Riot Games/VALORANT", "Riot Games/Riot Client", "XboxGames/Halo Infinite/Content"):
        (drive / folder).mkdir(parents=True)
    return Places(steam=steam, epic_manifests=epic, drives=[drive])


def test_steam_libraries(tmp_path):
    libs = steam_libraries(places(tmp_path).steam)
    assert "c:\\program files (x86)\\steam\\steamapps\\common" in libs
    assert "d:\\steamlibrary\\steamapps\\common" in libs


def test_steam_without_its_list_still_has_its_own_library(tmp_path):
    assert steam_libraries(tmp_path) == [str(tmp_path).replace("/", "\\").lower() + "\\steamapps\\common"]


def test_epic_installs(tmp_path):
    assert epic_installs(places(tmp_path).epic_manifests) == ["e:\\epic games\\fortnite"]


def test_roots_from_all_four_launchers_and_settings(tmp_path):
    roots = game_roots(places(tmp_path), extra=["F:\\Games\\GOG"])
    drive = str(tmp_path / "drive").replace("/", "\\").lower()
    assert f"{drive}\\riot games\\valorant" in roots
    assert f"{drive}\\riot games\\riot client" not in roots           # the launcher isn't a game
    assert f"{drive}\\xboxgames\\halo infinite\\content" in roots
    assert "e:\\epic games\\fortnite" in roots and "f:\\games\\gog" in roots


ROOTS = ["d:\\steamlibrary\\steamapps\\common", "e:\\epic games\\fortnite", "c:\\riot games\\valorant",
         "c:\\xboxgames\\halo infinite\\content"]


@pytest.mark.parametrize("exe, game", [
    (r"D:\SteamLibrary\steamapps\common\ELDEN RING\Game\eldenring.exe", True),
    (r"E:\Epic Games\Fortnite\FortniteGame\Binaries\Win64\FortniteClient-Win64-Shipping.exe", True),
    (r"C:\Riot Games\VALORANT\live\VALORANT.exe", True),
    (r"C:\XboxGames\Halo Infinite\Content\HaloInfinite.exe", True),
    (r"C:\Program Files (x86)\Steam\steam.exe", False),                              # the launcher
    (r"C:\Riot Games\Riot Client\RiotClientServices.exe", False),
    (r"D:\SteamLibrary\steamapps\common\Steamworks Shared\_CommonRedist\vcredist\vc_redist.x64.exe", False),
    (r"D:\SteamLibrary\steamapps\common\ELDEN RING\Game\EasyAntiCheat\EasyAntiCheat.exe", False),
    (r"D:\SteamLibrary\steamapps\common\Some Game\UnityCrashHandler64.exe", False),
    (r"D:\SteamLibrary\steamapps\common\Some Game\_CommonRedist\DirectX\DXSETUP.exe", False),
    (r"D:\SteamLibrary\steamapps\commonX\fake.exe", False),                          # not inside the folder
    (r"C:\Windows\System32\notepad.exe", False),
    (r"D:\SteamLibrary\steamapps\common\wallpaper_engine\wallpaper64.exe", False),     # T7 PC check
])
def test_is_game(exe, game):
    assert is_game(exe, ROOTS) is game


def test_running_game():
    exes = [r"C:\Windows\explorer.exe", "", r"C:\Riot Games\VALORANT\live\VALORANT.exe"]
    assert running_game(exes, ROOTS) == "VALORANT.exe"
    assert running_game([r"C:\Windows\explorer.exe"], ROOTS) is None
