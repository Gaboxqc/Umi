"""Her local tools (docs/CONTRACTS.md section 8, task C6): what a ``#tool:`` line asks for.

    call = parse_tool("timer 10m pasta")        # ToolCall("timer", "10m pasta")
    timer = parse_timer(call.argument, now)     # Timer(due, "pasta", seconds=600)

Running them is the session's job (turn rule 6: only for a protected, fully generated turn).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

TOOLS = ("timer", "forget", "open", "close", "switch", "minimize_all", "close_all", "shutdown", "volume", "mute_mic")
NO_ARGUMENT = ("minimize_all", "close_all", "shutdown")
PC_TOOLS = ("open", "switch", "close", "minimize_all", "close_all")    # run by umi/pc.py (T2, T3)
SOUND_TOOLS = ("volume", "mute_mic")                                     # run by umi/audio.py (T5)
_ALL = re.compile(r"^(?:all|everything|all windows|every window|tod[oa]s?|todas las ventanas)$", re.I)
MAX_TIMER_S = 24 * 3600


@dataclass(frozen=True)
class ToolCall:
    name: str
    argument: str


@dataclass(frozen=True)
class Timer:
    due: dt.datetime
    label: str
    seconds: float


class ToolError(ValueError):
    pass


def parse_tool(line: str) -> ToolCall | None:
    """A ``#tool:`` line's value. None for ``none``; ToolError for an unknown tool or no argument."""
    text = " ".join(line.split())
    if not text or text.lower() in ("none", "null", "-"):
        return None
    name, _, arg = text.partition(" ")
    name = name.lower().rstrip(":")
    # T3: "close all" / "minimize everything" are the no-argument tools, however the model spells them.
    if name in ("turn_off", "turn-off", "power_off", "apagar"):
        name = "shutdown"
    if name in ("mute", "mute-mic", "mute_microphone", "silence"):
        name = "mute_mic"
    if name in ("minimize", "minimise", "minimize-all"):
        name = "minimize_all"
    elif name == "close-all" or (name == "close" and _ALL.match(arg.strip())):
        name = "close_all"
    if name not in TOOLS:
        raise ToolError(f"unknown tool '{name}'")
    if name in NO_ARGUMENT:
        return ToolCall(name, "")
    if name == "mute_mic":                      # no duration: the core asks how long (A9)
        return ToolCall(name, arg.strip())
    if not arg.strip():
        raise ToolError(f"'{name}' needs an argument")
    return ToolCall(name, arg.strip())


_DURATION = re.compile(r"^(?:(\d+(?:\.\d+)?)\s*h)?\s*(?:(\d+(?:\.\d+)?)\s*m(?:in)?)?\s*(?:(\d+(?:\.\d+)?)\s*s)?$", re.I)
_CLOCK = re.compile(r"^(\d{1,2}):(\d{2})$")


def parse_timer(argument: str, now: dt.datetime) -> Timer:
    """``10m pasta``, ``90s``, ``1h30m nap``, ``5 tea`` (minutes), ``18:30 call mom`` (the next 18:30)."""
    first, _, label = argument.strip().partition(" ")
    label = label.strip().strip('"').strip() or "timer"
    when = _CLOCK.match(first)
    if when:
        hour, minute = int(when.group(1)), int(when.group(2))
        if hour > 23 or minute > 59:
            raise ToolError(f"bad time '{first}'")
        due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if due <= now:
            due += dt.timedelta(days=1)
        return Timer(due, label, (due - now).total_seconds())
    if re.fullmatch(r"\d+(?:\.\d+)?", first):
        seconds = float(first) * 60
    else:
        m = _DURATION.match(first)
        if not m or not any(m.groups()):
            raise ToolError(f"bad duration '{first}'")
        h, mins, secs = (float(g) if g else 0.0 for g in m.groups())
        seconds = h * 3600 + mins * 60 + secs
    if not 0 < seconds <= MAX_TIMER_S:
        raise ToolError(f"a timer must be under 24 hours, not {first}")
    return Timer(now + dt.timedelta(seconds=seconds), label, seconds)


# C6: a tool runs only when the user's own words ask for it (the model set timers nobody asked for,
# and once "forgot" a band the user had only asked about).
# T2 (contract v0.8): an open/switch verb in the user's words ("abre Steam", "¿me abres Brave?", "open Epic").
_OPEN = re.compile(r"\b(?:abr[eií]\w*|[aá]bre\w*|open(?:ing)?|launch(?:ing)?|lanza\w*|inici[ao]\w*|start|run|ejecuta\w*|"
                   r"cambi[aá]\w*|switch\w*|and[aá](?:te)?\s+a|pas[aá](?:me|te)\s+a|pon[eé]?(?:me)?\s+(?:el|la)?\s*\w+|go to|ve a)\b", re.I)
# T3: a close verb ("cierra Brave", "ciérrame Steam", "close Brave", "quit Steam"); "se cerró solo" is not one.
_CLOSE = re.compile(r"\b(?:ci[eé]rra\w*|cerrar\w*|cerr[aá](?:me|lo|la|s)?|close|quit|exit)\b", re.I)

_ASKS = {
    # Stage E0: no bare digit or "hour" any more: "I have to wake up at 6 tomorrow" set `timer 6h wake up`.
    "timer": re.compile(
        r"timer|temporizador|alarm|recu[eé]rd(?:a|e)me|record(?:[aáeé]|ad)me|recu[eé]rdale|recordatorio|av[ií]s(?:a|e)me|remind|wake me|"
        r"despi[eé]rta(?:me)?|despert[aá]me|cron[oó]metro|countdown|cuenta regresiva|"
        r"\b(?:set|start|put|pon|ponme|pon[eé]|pon[eé]me|p[oó]n|inici[aá]|empieza|cuenta|count)\b.{0,40}"
        r"(?:\d|minut|segund|second|hour|hora)", re.I),
    "forget": re.compile(r"olvid|borr|elimin|forget|delete|erase|remove|no recuerdes|don'?t remember that", re.I),
    "open": _OPEN,
    # T3 (contract v0.9): switch is open (it brings the app to the front, or opens it), so the same words.
    "switch": _OPEN,
    "close": _CLOSE,
    "close_all": re.compile(_CLOSE.pattern + r".{0,40}\b(?:tod[oa]s?|all|everything|every)\b", re.I),
    "minimize_all": re.compile(r"\bminimi[zs]\w*", re.I),
    # T4: turn off + a word for the PC ("apaga la compu", "turn off my pc"); "apaga la música" is not one.
    # T5: the volume word ("sube el volumen", "volume to 30"); mute + a mic word ("silencia mi micro").
    "volume": re.compile(r"\bvol[uú]m(?:e|en)\b|\blouder\b|\bquieter\b", re.I),
    "mute_mic": re.compile(r"\b(?:silenci\w*|mute\w*|apag\w*|turn\s+off|desactiv\w*)\b.{0,25}"
                           r"\b(?:mic|micro|micr[oó]fono|microphone|mike)\b", re.I),
    "shutdown": re.compile(r"\b(?:ap[aá]g[aá]\w*|turn\s+off|shut\s*down|power\s+off)\b.{0,30}"
                           r"\b(?:pc|compu\w*|computadora|ordenador|equipo|m[aá]quina|computer|laptop)\b", re.I),
}


def asked_for(name: str, user_words: str) -> bool:
    """Do the user's words in this turn ask for tool ``name``? (contract section 8)"""
    pattern = _ASKS.get(name)
    return bool(pattern and pattern.search(user_words or ""))


_SAID_CLOCK = re.compile(r"(?<![\d:])(\d{1,2}):(\d{2})(?![\d:])")


_SAID_HOUR = re.compile(r"\b(?:at|by|a\s+las|a\s+la|para\s+las)\s+(\d{1,2})(?![\d:])\s*(a\.?m\.?|p\.?m\.?)?", re.I)
_LATER_IN_DAY = re.compile(r"\b(?:pm|p\.m\.|evening|tonight|night|afternoon|tarde|noche)\b", re.I)


def _said_hour(words: str) -> set[str]:
    """Stage E0: "at 6", "a las 7 de la tarde" as HH:00, when it's the only one (afternoon words add 12)."""
    hits = list(_SAID_HOUR.finditer(words))
    if len(hits) != 1 or not 1 <= int(hits[0].group(1)) <= 23:
        return set()
    hour = int(hits[0].group(1))
    if hour < 12 and ((hits[0].group(2) or "").lower().startswith("p") or
                      (not hits[0].group(2) and _LATER_IN_DAY.search(words))):
        hour += 12
    return {f"{hour:02d}:00"}


def keep_said_clock(argument: str, user_words: str) -> str:
    """C7 runs: "Remind me at 18:30" came out as ``timer 3h25m call mom``, a few minutes off. When the
    user's words hold one clock time and her argument is a duration, the user's time wins. Stage D run:
    "18:30" came out as ``timer 6:30 call mom``: a different clock time loses to the user's too."""
    said = {m.group(0) for m in _SAID_CLOCK.finditer(user_words or "")} or _said_hour(user_words or "")
    first, _, rest = argument.strip().partition(" ")
    if len(said) != 1:
        return argument
    clock = said.pop()
    if _CLOCK.match(first) and first.zfill(5) == clock.zfill(5):
        return argument
    return f"{clock} {rest}".strip()


def timer_note(label: str, user_name: str) -> str:
    """The proactive turn's message when a timer goes off (contract section 8)."""
    return f'(Your timer for "{label}" just went off. Tell {user_name}.)'


_DOING = {"open": "open", "switch": "switch to", "close": "close", "minimize_all": "minimize the windows",
          "close_all": "close the windows", "shutdown": "turn off the PC", "volume": "change the volume",
          "mute_mic": "mute the mic", "unmute_mic": "turn the mic back on"}


def pc_note(action: str, status: str, said: str = "", choices: list[str] | None = None) -> str | None:
    """T2/T3: what she is told when a PC action didn't simply work (A6, A11); None when it did."""
    if status == "several":
        return f'(You looked for "{said}" and found several apps: {", ".join(choices or [])}. Ask which one.)'
    if status == "not_found":
        return f'(You looked for an app called "{said}", but it isn\'t in the Start menu. Say so.)'
    if status == "not_running":
        return f'("{said}" isn\'t open, so there was nothing to close. Say so.)'
    if status == "failed":
        what = _DOING.get(action, action)
        target = f' "{said}"' if action in ("open", "switch", "close") else ""
        return f"(You tried to {what}{target}, but Windows didn't let you. Say it didn't work.)"
    return None


def did_note(action: str, status: str, app: str = "", count: int = 0) -> str | None:
    """The core read a command and ran it before she answers: what she is told it did (None: use ``pc_note``)."""
    if status == "opened":
        return f'(Done: you are opening "{app}" now. Say so in a few words.)'
    if status == "switched":
        return f'(Done: "{app}" was already open, and you brought it to the front. Say so in a few words.)'
    if status == "closed" and action == "close":
        return f'(Done: you closed "{app}". Say so in a few words.)'
    if status == "closed":
        return f"(Done: you closed {count} windows, all but yours. Say so in a few words.)"
    if status == "minimized":
        return f"(Done: you minimized {count} windows. Say so in a few words.)"
    return None


def spoken_time(seconds: int) -> str:
    """1200 -> "20 minutes"; 5400 -> "1 hour 30 minutes" (how she is told a mute's length)."""
    hours, minutes = divmod(round(seconds / 60), 60)
    parts = ([f"{hours} hour" + ("s" if hours != 1 else "")] if hours else []) + \
            ([f"{minutes} minute" + ("s" if minutes != 1 else "")] if minutes or not hours else [])
    return " ".join(parts)


def sound_note(action: str, ok: bool, *, now: int = 0, before: int = 0, seconds: int = 0, until: str = "",
               user_name: str = "") -> str:
    """T5: what she is told after the core changed the volume or the mic (or couldn't)."""
    if not ok:
        return f"(You tried to {_DOING[action]}, but Windows didn't let you. Say it didn't work.)"
    if action == "volume" and now == before:
        return f"(The volume was already at {now}%, so nothing changed. Say so in a few words.)"
    if action == "volume":
        return f"(Done: the volume is now {now}% (it was {before}%). Say so in a few words.)"
    if action == "mute_mic" and not seconds:
        return f"(Nothing has happened yet: ask {user_name} how long to mute the mic for.)"
    if action == "mute_mic":
        return f"(Done: you muted the mic for {spoken_time(seconds)}, until {until}. Say so in a few words.)"
    return "(Done: the mic is on again. Say so in a few words.)"


def open_note(status: str, said: str, choices: list[str] | None = None) -> str | None:
    return pc_note("open", status, said, choices)


def forget_not_found_note(argument: str) -> str:
    return f'(You looked for "{argument}" to forget, but you have no such memory.)'
