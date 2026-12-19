"""The core reads PC commands from the user's own words, before she answers (Gabox's choice, 2026-12-19).

    read("Umi, cierra Brave.", known)        # Command("close", "Brave")
    read("¿Me abres el Epic Games Launcher?", known)   # Command("open", "Epic Games Launcher")
    read("Steam está lentísimo hoy.", known)   # None: no command, she just talks

The session runs the command at once (or holds it for a yes) and adds a bracketed note to the user's message,
so her reply says what really happened. Her own ``#tool:`` lines stay as a backup for phrasings this misses.
``known(name)`` says whether a name is an app in the Start menu: "cierra la puerta" is not a command.
A plain "abre Photoshop" with no such app is still a command (``Command("open", "Photoshop", known=False)``):
the core tells her it isn't in the Start menu, so she can't claim she opened it.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Callable



@dataclass(frozen=True)
class Command:
    action: str                 # open | switch | close | minimize_all | close_all | shutdown
    app: str = ""               # open / switch / close: the app as the user named it
    known: bool = True          # False: a clear open/close of a name that isn't in the Start menu


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


# Verbs, on accent-free lowercase text. "Opened", "cerró", "closed" are not here: they tell, they don't ask.
_OPEN = r"(?:abre|abreme|abrelo|abrir|abres|open|launch|lanza|lanzame|inicia|iniciame|start|run|ejecuta|pon|ponme)"
_SWITCH = r"(?:cambia(?:me)?\s+a|cambiate\s+a|switch\s+to|switch|ve\s+a|vete\s+a|go\s+to|bring\s+up|llevame\s+a)"
_CLOSE = r"(?:cierra|cierrame|cierralo|cerrar|cierras|close|quit|exit)"
_OFF = r"(?:apaga|apagame|apagala|apagalo|apagar|apagas|turn\s+off|shut\s*down|power\s+off)"
_MIN = r"(?:minimiza|minimizame|minimizar|minimizas|minimize|minimise)"
_VERB = re.compile(rf"\b(?P<verb>{_SWITCH}|{_OPEN}|{_CLOSE}|{_OFF}|{_MIN})\b(?P<rest>.*)")
_PC = re.compile(r"^.{0,30}\b(?:pc|compu\w*|computadora|ordenador|equipo|maquina|computer|laptop)\b")
_ALL = re.compile(r"^.{0,40}\b(?:todo|todas|todos|all|everything|every)\b")
# What may come before the verb in its clause: her name, a greeting, "can you", "quiero", "please"...
# "I start work at 9" or "no abras Steam" or "¿cómo abro Steam?" are not commands.
_BEFORE = {"umi", "oye", "hey", "hi", "hola", "ok", "okay", "bueno", "va", "ya", "ahora", "now", "just", "si", "yes",
           "please", "porfa", "por", "favor", "can", "could", "would", "will", "you", "puedes", "podrias", "me", "quiero",
           "que", "necesito", "i", "want", "to", "need", "mejor", "and", "y", "also", "tambien", "pls", "plis"}
_CLAUSE = re.compile(r"[.,;:!?¿¡]")
_STOP = re.compile(r"[.,;:!?¿¡]|\b(?:y|and|porfa|por\s+favor|please|ahora|now|ya|rapido|quick(?:ly)?|plis|pls)\b")
_LEADING = {"el", "la", "los", "las", "lo", "un", "una", "the", "a", "an", "mi", "my", "me", "te", "to", "app", "programa",
            "aplicacion", "umi"}
_TRAILING = {"umi", "app", "programa", "aplicacion", "porfa", "please", "por", "favor"}
# An unknown name counts only after a verb that can only mean an app ("pon", "start", "run", "inicia sesión",
# "quit smoking" can mean other things), with no article or pronoun before it ("abre la puerta", "close your
# eyes", "open it") unless the user wrote it with a capital ("abre el Photoshop"), and at most three words.
_STRONG = re.compile(r"(?:abre|abreme|abrir|abres|open|launch|lanza|lanzame|cierra|cierrame|cerrar|cierras|close)")
_NOT_AN_APP = {"el", "la", "los", "las", "lo", "un", "una", "unos", "unas", "the", "a", "an", "mi", "mis", "my", "tu",
               "tus", "your", "su", "sus", "his", "her", "their", "our", "it", "this", "that", "these", "those", "eso",
               "esto", "ese", "esa", "este", "esta", "up", "sesion", "ojos", "puerta", "boca", "ventana", "ventanas",
               "eyes", "door", "mouth", "window", "windows", "tab", "pestana", "con", "with", "de", "of", "for", "para",
               "en", "in", "on", "off", "out", "down", "back"}


def read(text: str, known: Callable[[str], bool]) -> Command | None:
    """The PC command in the user's words, or None."""
    plain = _plain(text)
    for match in _VERB.finditer(plain):
        clause = _CLAUSE.split(plain[:match.start()])[-1].split()
        if any(word not in _BEFORE for word in clause):
            continue
        verb, rest = match.group("verb"), match.group("rest")
        if re.fullmatch(_OFF, verb):
            if _PC.search(rest):
                return Command("shutdown")
            continue
        if re.fullmatch(_MIN, verb):
            return Command("minimize_all")
        if re.fullmatch(_CLOSE, verb) and _ALL.search(rest) and not _app_name(rest, known):
            return Command("close_all")
        action = "close" if re.fullmatch(_CLOSE, verb) else "switch" if re.fullmatch(_SWITCH, verb) else "open"
        name = _app_name(rest, known)
        if name:
            return Command(action, name)
        if action != "switch" and re.fullmatch(_STRONG, verb):
            unknown = _unknown_name(rest, text)
            if unknown:
                return Command(action, unknown, known=False)
    return None


def _unknown_name(rest: str, text: str) -> str:
    """The name after a clear open/close verb when no app has it, as the user wrote it ("Photoshop"), or ""."""
    stop = _STOP.search(rest)
    words = (rest[:stop.start()] if stop else rest).split()
    while words and words[-1] in _TRAILING:
        words = words[:-1]
    if not words or len(words) > 3 + (words[0] in _LEADING):
        return ""
    original = {_plain(w): w for w in re.findall(r"[^\W_][\w'&+]*", text)}
    if words[0] in _NOT_AN_APP or words[0] in _LEADING:
        if words[0] not in ("el", "la", "the") or len(words) < 2 or not original.get(words[1], "a")[:1].isupper():
            return ""
        words = words[1:]
    if len(words) > 3 or any(w in _NOT_AN_APP for w in words) or words[0] in _BEFORE:
        return ""
    return " ".join(original.get(w, w) for w in words)


def _app_name(rest: str, known: Callable[[str], bool]) -> str:
    """The longest run of words after the verb that is an app: "el epic games launcher porfa" -> "epic games
    launcher"; "steam ahora mismo" -> "steam"."""
    stop = _STOP.search(rest)
    words = (rest[:stop.start()] if stop else rest).split()
    while words and words[0] in _LEADING:
        words = words[1:]
    while words and words[-1] in _TRAILING:
        words = words[:-1]
    words = words[:5]
    for n in range(len(words), 0, -1):
        name = " ".join(words[:n])
        if known(name):
            return name
    return ""
