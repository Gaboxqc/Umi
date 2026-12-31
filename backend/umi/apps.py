"""The apps she can open: the Start menu's list, and finding one by the name the user said (design D3).

    index = AppIndex(load_start_apps)            # Get-StartApps, read once and cached
    found = index.find("epic games")             # Found("one", [App("Epic Games Launcher", "...")])

``find`` never guesses between two close names: it says which ones fit, and the session asks the user.
"""
from __future__ import annotations

import difflib
import json
import logging
import re
import subprocess
import threading
import unicodedata
from dataclasses import dataclass, field
from typing import Callable

log = logging.getLogger("umi.apps")

MIN_SCORE = 0.75          # below this nothing fits
LENGTH_RATIO = 0.8        # a fuzzy match needs names of about the same length (PC check: Photoshop opened Photos)
GUESS_SCORE = 0.6         # a misheard name of an app that is open now ("Ezel", Excel): enough to ask about, never to act on
MARGIN = 0.1              # the best must beat the second by this much, or she asks which one
# Words that don't tell apps apart ("Epic Games Launcher" = "epic games"; "the Xbox app" = "xbox").
_NOISE = {"launcher", "app", "aplicacion", "the", "el", "la", "los", "las", "de", "del", "mi", "my", "x64", "x86"}
# Start menu entries that are never what "open X" means.
_SKIP = re.compile(r"\b(uninstall|desinstalar|readme|release notes|help|ayuda|manual|website)\b", re.I)
_WORD = re.compile(r"[a-z0-9]+")
# Fixed command: no user text ever reaches it (AGENTS.md: never pass user words to a shell).
# UTF-8 output: Windows PowerShell otherwise writes in the console's code page, and a name like "Música" broke
# the read on Gabox's PC (T2 PC check: 0 apps).
GET_START_APPS = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                  "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"]


@dataclass(frozen=True)
class App:
    name: str
    app_id: str


@dataclass(frozen=True)
class Found:
    kind: str                           # "one" | "several" | "none"
    apps: list[App] = field(default_factory=list)


def words(name: str) -> list[str]:
    """Lowercase words without accents or noise: "Epic Games Launcher" -> ["epic", "games"]."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return [w for w in _WORD.findall(plain) if w not in _NOISE]


def score(said: str, app_name: str) -> float:
    """How well what the user said fits an app's name, 0 to 1."""
    a, b = words(said), words(app_name)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if b[:len(a)] == a or a[:len(b)] == b:          # "epic" for "Epic Games", "steam app" for "Steam"
        return 0.9
    x, y = " ".join(a), " ".join(b)
    if min(len(x), len(y)) / max(len(x), len(y)) < LENGTH_RATIO:   # "photoshop" is not a typo of "photos"
        return 0.0
    return difflib.SequenceMatcher(None, x, y).ratio()


def find(said: str, apps: list[App]) -> Found:
    ranked = sorted(((score(said, app.name), app) for app in apps), key=lambda pair: -pair[0])
    good = [(s, app) for s, app in ranked if s >= MIN_SCORE]
    if not good:
        return Found("none")
    best = good[0][0]
    if best == 1.0:                                 # the exact name wins: "Steam" over "Steam VR"
        close = [app for s, app in good if s == 1.0]
    else:
        close = [app for s, app in good if best - s < MARGIN]
    names = {tuple(words(app.name)) for app in close}
    if len(close) > 1 and len(names) > 1:
        return Found("several", close[:3])
    return Found("one", [close[0]])


def guess(said: str, apps: list[App]) -> App | None:
    """The one app whose name, or one word of it, sounds closest to a misheard ``said``, or None. Only to ask about."""
    heard = " ".join(words(said))
    if len(heard) < 4:
        return None

    def likeness(app: App) -> float:
        parts = words(app.name)
        return max((difflib.SequenceMatcher(None, heard, p).ratio() for p in [*parts, " ".join(parts)] if len(p) >= 4),
                   default=0.0)

    ranked = sorted(((likeness(app), app) for app in apps), key=lambda pair: -pair[0])
    if not ranked or ranked[0][0] < GUESS_SCORE:
        return None
    if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < MARGIN:
        return None
    return ranked[0][1]


def parse_start_apps(text: str) -> list[App]:
    """``Get-StartApps | ConvertTo-Json`` output: one object, or a list of ``{"Name", "AppID"}``."""
    data = json.loads(text or "[]")
    if isinstance(data, dict):
        data = [data]
    apps = []
    for item in data:
        name, app_id = str(item.get("Name") or "").strip(), str(item.get("AppID") or "").strip()
        if name and app_id and not _SKIP.search(name):
            apps.append(App(name, app_id))
    return apps


def load_start_apps() -> list[App]:
    """The Start menu's apps (Windows only; about 1 s)."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    done = subprocess.run(GET_START_APPS, capture_output=True, timeout=20, creationflags=flags, check=True)
    apps = parse_start_apps(decode_output(done.stdout))
    if not apps:                        # the Start menu is never empty: say so instead of "not found"
        raise RuntimeError("Get-StartApps returned no apps")
    return apps


def decode_output(raw: bytes) -> str:
    """PowerShell's output as text: UTF-8, its byte-order mark dropped, any bad byte replaced (never raises)."""
    return raw.decode("utf-8-sig", errors="replace")


class AppIndex:
    """The Start menu list, cached. A name that finds nothing reloads the list once (a new install)."""

    def __init__(self, loader: Callable[[], list[App]]):
        self._loader = loader
        self._apps: list[App] | None = None
        self._lock = threading.Lock()

    def apps(self, reload: bool = False) -> list[App]:
        with self._lock:
            if self._apps is None or reload:
                self._apps = self._loader()
                log.info("apps: %d in the Start menu", len(self._apps))
            return self._apps

    def find(self, said: str) -> Found:
        found = find(said, self.apps())
        if found.kind == "none":
            found = find(said, self.apps(reload=True))
        return found
