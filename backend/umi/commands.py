"""The core reads PC commands from the user's own words, before she answers (Gabox's choice, 2026-12-19).

    read("Umi, cierra Brave.", known)        # Command("close", "Brave")
    read("¿Me abres el Epic Games Launcher?", known)   # Command("open", "Epic Games Launcher")
    read("Steam está lentísimo hoy.", known)   # None: no command, she just talks
    read("sube el volumen", known)           # Command("volume", amount="up")       (T5)
    read("mute my mic for 20 minutes", known)  # Command("mute_mic", seconds=1200)  (T5)
    read("Umi, a dormir", known)             # Command("sleep")                     (Stage E, S0)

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
    action: str                 # open | switch | close | minimize_all | close_all | shutdown | volume | mute_mic
                                # | unmute_mic | sleep
    app: str = ""               # open / switch / close: the app as the user named it
    known: bool = True          # False: a clear open/close of a name that isn't in the Start menu
    amount: str = ""            # volume: "up", "down" or a level "0".."100"
    seconds: int = 0            # mute_mic: how long; 0 = they didn't say (she asks, A9)


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


# Both "tú" and "vos" ("abre" / "abrí", "ciérrame" / "cerrame", "¿puedes?" / "¿podés?"): Gabox speaks with voseo.
# Verbs, on accent-free lowercase text. "Opened", "cerró", "closed" are not here: they tell, they don't ask.
_OPEN = r"(?:abre|abreme|abrelo|abrir|abres|abri|abrime|aprime|abrilo|me\s+abris|abras|open|launch|lanza|lanzame|inicia|iniciame|start|run|ejecuta|pon|ponme|pone|poneme)"
_SWITCH = r"(?:cambia(?:me)?\s+a|cambiate\s+a|switch\s+to|switch|ve\s+a|vete\s+a|anda\s+a|andate\s+a|pasa(?:me|te)\s+a|go\s+to|bring\s+up|llevame\s+a)"
# "Sierra" sounds exactly like "cierra" in Latin America, and speech-to-text often writes it (PC test 2026-12-31).
_CLOSE = r"(?:cierra|cierrame|cierralo|cerrar|cierras|cerra|cerrame|cerralo|me\s+cerras|cerres|sierra|serra|serrame|close|quit|exit)"
_OFF = r"(?:apaga|apagame|apagala|apagalo|apagar|apagas|turn\s+off|shut\s*down|power\s+off)"
_MIN = r"(?:minimiza|minimizad|minimizame|minimizar|minimizas|minimize|minimise)"
_VERB = re.compile(rf"\b(?P<verb>{_SWITCH}|{_OPEN}|{_CLOSE}|{_OFF}|{_MIN})\b(?P<rest>.*)")
_PC = re.compile(r"^.{0,30}\b(?:pc|compu\w*|computadora|ordenador|equipo|maquina|computer|laptop)\b")
# How Whisper wrote "cierra todas las ventanas" on the friend's PC: "Cierratora Ventanas" (2026-12-30).
_CLOSE_ALL_SLURRED = re.compile(r"\b[cs]ierra\s?to[drl]\w*\s+(?:las\s+)?ventanas\b")
_ALL = re.compile(r"^.{0,40}\b(?:todo|todas|todos|all|everything|every)\b")
# What may come before the verb in its clause: her name, a greeting, "can you", "quiero", "please"...
# "I start work at 9" or "no abras Steam" or "¿cómo abro Steam?" are not commands.
_BEFORE = {"umi", "oye", "hey", "hi", "hola", "ok", "okay", "bueno", "va", "ya", "ahora", "now", "just", "si", "yes",
           "please", "porfa", "por", "favor", "can", "could", "would", "will", "you", "puedes", "podes", "vos", "podrias", "me", "quiero",
           "que", "necesito", "i", "want", "to", "need", "mejor", "and", "y", "also", "tambien", "pls", "plis"}
_CLAUSE = re.compile(r"[.,;:!?¿¡]")
_STOP = re.compile(r"[.,;:!?¿¡]|\b(?:y|and|porfa|por\s+favor|please|ahora|now|ya|rapido|quick(?:ly)?|plis|pls)\b")
_LEADING = {"el", "la", "los", "las", "lo", "un", "una", "the", "a", "an", "mi", "my", "me", "te", "to", "app", "programa",
            "aplicacion", "umi"}
_TRAILING = {"umi", "app", "programa", "aplicacion", "porfa", "please", "por", "favor"}
# An unknown name counts only after a verb that can only mean an app ("pon", "start", "run", "inicia sesión",
# "quit smoking" can mean other things), with no article or pronoun before it ("abre la puerta", "close your
# eyes", "open it") unless the user wrote it with a capital ("abre el Photoshop"), and at most three words.
_STRONG = re.compile(r"(?:abre|abreme|abrir|abres|abri|abrime|me\s+abris|open|launch|lanza|lanzame|cierra|cierrame|cerrar|cierras|cerra|cerrame|me\s+cerras|close)")
# "Abrí Steam" is an order to her with "vos", and also "I opened Steam"; so is "subí el volumen". These say it is a story.
_PAST_TOO = {"abri", "subi", "silencie"}
_STORY = re.compile(r"\b(?:ayer|anoche|antier|anteayer|antes|recien|hace|rato|pasad[oa]|(?:esta|en\s+la)\s+(?:manana|tarde|noche)|"
                    r"y\s+(?:se|no|casi|me\s+(?!abris|cerras|pones|subis|bajas))|pero\s+(?:se|no|me))\b")
_SENTENCE = re.compile(r"[.;!?]")
# What Parakeet wrote for "Umi, abrí Steam", "Umi, cerrá Brave" and "Cambiá a Steam" (PC test 2026-12-31): "Umi, abrís
# Team" or "Umi, abristim", "Umi, será Brave", "Cambia, Steam". The first two are orders only right after her name, and
# all of them only when the rest is exactly an app.
_STEAM_HEARD = re.compile(r"\babris\s*t(?:eam|im|iam)\b")
_HEARD = re.compile(r"\b(?P<verb>abris|sera|cambias?)\b\W*(?P<rest>[^.;:!?]*)")
_HEARD_AS = {"abris": "open", "sera": "close", "cambia": "switch", "cambias": "switch"}
_HER_NAME_LAST = re.compile(r"\bumi\W*$")
_NOT_AN_APP = {"el", "la", "los", "las", "lo", "un", "una", "unos", "unas", "the", "a", "an", "mi", "mis", "my", "tu",
               "tus", "your", "su", "sus", "his", "her", "their", "our", "it", "this", "that", "these", "those", "eso",
               "esto", "ese", "esa", "este", "esta", "up", "sesion", "ojos", "puerta", "boca", "ventana", "ventanas",
               "eyes", "door", "mouth", "window", "windows", "tab", "pestana", "con", "with", "de", "of", "for", "para",
               "en", "in", "on", "off", "out", "down", "back"}


# T5: the mic and the volume.
_MIC = re.compile(r"^.{0,25}?\b(?:mic|mics|micro|microfono|microphone|mike)\b")
_MUTE = re.compile(r"\b(?P<verb>silencia(?:me|lo|r|s)?|silencie?|mutea(?:me|lo|r|s)?|mute|apaga(?:me|lo|r|s)?|turn\s+off|"
                   r"desactiva(?:me|lo|r|s)?|(?P<on>desmutea(?:me|lo|r|s)?|unmute|activa(?:me|lo|r|s)?|"
                   r"prende(?:me|lo|r|s)?|enciende(?:me|lo|s)?|encende(?:me|lo|r|s)?|turn\s+on|"
                   r"vuelve\s+a\s+(?:activar|prender|encender)))\b(?P<rest>.*)")
_VOL = r"volum(?:e|en)"
_VOLUME_SET_DIGITS = rf"\b{_VOL}\b\D{{0,20}}?\b(?P<level>\d{{1,3}}|{{numbers}})\b(?!\s*(?:min|seg|sec|hora|hour))"
_VOLUME_UP = re.compile(rf"\b(?:(?:sub[ei](?:me|le|lo|s)?|subir|raise|turn\s+up|crank\s+up)\s+(?:\w+\s+){{0,2}}{_VOL}|turn\s+(?:\w+\s+)?"
                        rf"{_VOL}\s+up|{_VOL}\s+up|mas\s+volumen|more\s+volume|louder)\b")
_VOLUME_DOWN = re.compile(rf"\b(?:(?:baja(?:me|le|lo|s)?|bajar|lower|turn\s+down)\s+(?:\w+\s+){{0,2}}{_VOL}|turn\s+(?:\w+\s+)?"
                          rf"{_VOL}\s+down|{_VOL}\s+down|menos\s+volumen|less\s+volume|quieter)\b")
_VOLUME_BEFORE = {"pon", "ponme", "ponle", "pone", "poneme", "ponele", "set", "put", "change", "cambia", "cambiale", "el", "la", "the", "my", "mi",
                  "deja", "dejame", "leave"}


def read(text: str, known: Callable[[str], bool]) -> Command | None:
    """The PC command in the user's words, or None."""
    plain = _plain(text)
    return _sleep(plain) or _sound(plain) or _apps(plain, text, known)


# Stage E (S0): "Umi, a dormir" / "go to sleep" puts her to sleep. Only at a clause start, so "ya me voy a dormir"
# (the user going to bed) is not a command for her.
_SLEEP = re.compile(r"\b(?:(?:vete\s+|ve\s+|anda\s+|andate\s+|ir\s+|hora\s+de\s+)?a\s+dormir|duermete|dormite|a\s+mimir"
                    r"|(?:go|time)\s+to\s+sleep|go\s+sleep|sleep\s+now)\b")


_SLEEP_AROUND = {"umi", "oye", "hey", "ok", "okay", "bueno", "ya", "ahora", "now", "please", "porfa", "por", "favor",
                 "and", "y", "can", "could", "you", "puedes", "podes", "vos", "podrias", "just", "mejor", "pls", "plis"}


def _sleep(plain: str) -> Command | None:
    """Only her name, "ya", "please"... around it in its clause: "I need to go to sleep early" is about the user."""
    for match in _SLEEP.finditer(plain):
        after = _CLAUSE.split(plain[match.end():])[0].split()
        if _at_clause_start(plain, match.start(), _SLEEP_AROUND) and all(w in _SLEEP_AROUND for w in after):
            return Command("sleep")
    return None


def _at_clause_start(plain: str, start: int, allowed: set[str] = _BEFORE) -> bool:
    """Only her name, a greeting, "puedes", "please"... before ``start`` in its clause."""
    return all(word in allowed for word in _CLAUSE.split(plain[:start])[-1].split())


def _told(verb: str, plain: str, start: int) -> bool:
    """"Abrí Steam ayer", "ya subí el volumen": the user tells what they did, with a verb that is also a "vos" order."""
    return verb in _PAST_TOO and (_STORY.search(_SENTENCE.split(plain[start:])[0]) is not None
                                  or "ya" in _CLAUSE.split(plain[:start])[-1].split())


def _sound(plain: str) -> Command | None:
    """T5: mute or unmute the mic, or change the volume."""
    for match in _MUTE.finditer(plain):
        if _at_clause_start(plain, match.start()) and _MIC.search(match.group("rest")) \
                and not _told(match.group("verb"), plain, match.start()):
            if match.group("on"):
                return Command("unmute_mic")
            return Command("mute_mic", seconds=duration(match.group("rest")))
    allowed = _BEFORE | _VOLUME_BEFORE
    found = _VOLUME_SET.search(plain)
    level = found.group("level") if found else ""
    value = int(level) if level.isdigit() else _NUMBERS.get(level, 999)
    allowed_set = allowed | {"sube", "subele", "subi", "subile", "baja", "bajale"}
    told = re.search(r"\bsubi\b", plain)
    if told and _told("subi", plain, told.start()):
        return None                             # "Subí el volumen a 80 ayer"
    if found and _at_clause_start(plain, found.start(), allowed_set) and value <= 100:
        return Command("volume", amount=str(value))
    for pattern, how in ((_VOLUME_UP, "up"), (_VOLUME_DOWN, "down")):
        found = pattern.search(plain)
        if found and _at_clause_start(plain, found.start(), allowed):
            return Command("volume", amount=how)
    return None


_NUMBERS = {"un": 1, "una": 1, "uno": 1, "a": 1, "an": 1, "one": 1, "dos": 2, "two": 2, "tres": 3, "three": 3,
            "cuatro": 4, "four": 4, "cinco": 5, "five": 5, "seis": 6, "six": 6, "siete": 7, "seven": 7, "ocho": 8,
            "eight": 8, "nueve": 9, "nine": 9, "diez": 10, "ten": 10, "doce": 12, "twelve": 12, "quince": 15,
            "fifteen": 15, "veinte": 20, "twenty": 20, "veinticinco": 25, "treinta": 30, "thirty": 30,
            "cuarenta": 40, "forty": 40, "cuarenta y cinco": 45, "forty five": 45, "forty-five": 45,
            "cincuenta": 50, "fifty": 50, "sesenta": 60, "sixty": 60, "setenta": 70, "seventy": 70, "ochenta": 80,
            "eighty": 80, "noventa": 90, "ninety": 90, "cien": 100, "one hundred": 100, "a hundred": 100}
_NUMBER = "|".join(sorted((re.escape(n) for n in _NUMBERS), key=len, reverse=True))
# "volumen a treinta" / "volume to thirty" (Whisper writes small numbers as words); "a"/"an"/"un" aren't levels.
_LEVEL_WORDS = "|".join(sorted((re.escape(n) for n in _NUMBERS if _NUMBERS[n] >= 5), key=len, reverse=True))
_VOLUME_SET = re.compile(_VOLUME_SET_DIGITS.replace("{numbers}", _LEVEL_WORDS))
_UNITS = {"h": 3600, "m": 60, "s": 1}
_AMOUNT = re.compile(rf"\b(?P<n>\d+(?:[.,]\d+)?|{_NUMBER})\s*-?\s*(?P<unit>h|hrs?|horas?|hours?|m|mins?|minutos?|"
                     r"minutes?|s|segs?|segundos?|secs?|seconds?)\b")
_HALF_HOUR = re.compile(r"\b(?:media\s+hora|half\s+(?:an\s+)?hour)\b")
_QUARTER = re.compile(r"\b(?:(?:un\s+)?cuarto\s+de\s+hora|(?:a\s+)?quarter\s+(?:of\s+an\s+)?hour)\b")
_AND_A_HALF = re.compile(r"\b(?:horas?\s+y\s+media|hours?\s+and\s+a\s+half)\b")
_BARE = re.compile(r"^\D*?\b(\d{1,3})\b\D*$")


def duration(text: str, bare_minutes: bool = False) -> int:
    """Seconds said in ``text`` ("15 min", "veinte minutos", "media hora", "1 hora y 30 minutos", "an hour and a
    half"); 0 when none. ``bare_minutes``: a lone number is minutes (her "¿cuánto tiempo?" answered "15")."""
    plain = _plain(text)
    seconds = 0.0
    # "an hour and a half", "half an hour", "un cuarto de hora" first, and out of the text, so their "an hour"
    # / "hora" isn't counted again below ("for half an hour" was 1 h 30).
    for pattern, add in ((_AND_A_HALF, 1800), (_HALF_HOUR, 1800), (_QUARTER, 900)):
        if pattern.search(plain):
            seconds += add
            plain = pattern.sub(" " if pattern is not _AND_A_HALF else " hora ", plain)
    for match in _AMOUNT.finditer(plain):
        n = match.group("n").replace(",", ".")
        value = float(n) if n[0].isdigit() else _NUMBERS[n]
        seconds += value * _UNITS[match.group("unit")[0]]
    if not seconds and bare_minutes:
        bare = _BARE.match(plain)
        word = plain.strip(" .!?¡¿").removesuffix(" porfa").strip()
        if bare:
            seconds = int(bare.group(1)) * 60
        elif word in _NUMBERS:
            seconds = _NUMBERS[word] * 60
    return int(seconds)


def _apps(plain: str, text: str, known: Callable[[str], bool]) -> Command | None:
    if known("steam"):
        plain = _STEAM_HEARD.sub("abri steam", plain)
    slurred = _CLOSE_ALL_SLURRED.search(plain)
    if slurred and _at_clause_start(plain, slurred.start()):
        return Command("close_all")
    for match in _VERB.finditer(plain):
        if not _at_clause_start(plain, match.start()):
            continue
        verb, rest = match.group("verb"), match.group("rest")
        if _told(verb, plain, match.start()):
            continue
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
        # "Umi, Sierra Brey" is a misheard "cierra Brave"; "Sierra Nevada" without her name is just a place.
        strong = re.fullmatch(_STRONG, verb) or (verb == "sierra" and _HER_NAME_LAST.search(plain[:match.start()]))
        if action != "switch" and strong:
            unknown = _unknown_name(rest, text)
            if verb in _PAST_TOO and unknown[:1].islower() and not _HER_NAME_LAST.search(plain[:match.start()]):
                continue                        # "Abrí regalos toda la tarde"
            if unknown:
                return Command(action, unknown, known=False)
    return _misheard(plain, known)


def _misheard(plain: str, known: Callable[[str], bool]) -> Command | None:
    for match in _HEARD.finditer(plain):
        verb = match.group("verb")
        named = _HER_NAME_LAST.search(plain[:match.start()])
        if not (named or (verb.startswith("cambia") and _at_clause_start(plain, match.start()))):
            continue
        words = match.group("rest").replace(",", " ").split()
        while words and words[-1] in _TRAILING:
            words = words[:-1]
        name = " ".join(words)
        if name and _app_name(name, known) == name:
            return Command(_HEARD_AS[verb], name)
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
