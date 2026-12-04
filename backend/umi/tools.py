"""Her local tools (docs/CONTRACTS.md section 8, task C6): what a ``#tool:`` line asks for.

    call = parse_tool("timer 10m pasta")        # ToolCall("timer", "10m pasta")
    timer = parse_timer(call.argument, now)     # Timer(due, "pasta", seconds=600)

Running them is the session's job (turn rule 6: only for a protected, fully generated turn).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

TOOLS = ("timer", "forget")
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
    if name not in TOOLS:
        raise ToolError(f"unknown tool '{name}'")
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
_ASKS = {
    "timer": re.compile(
        r"\d|timer|temporizador|alarm|recu[eé]rd(a|ame)|av[ií]s(a|ame)|remind|wake me|despi[eé]rta|"
        r"minut|segund|second|hora|hour|cron[oó]metro|countdown|cuenta regresiva", re.I),
    "forget": re.compile(r"olvid|borr|elimin|forget|delete|erase|remove|no recuerdes|don'?t remember that", re.I),
}


def asked_for(name: str, user_words: str) -> bool:
    """Do the user's words in this turn ask for tool ``name``? (contract section 8)"""
    pattern = _ASKS.get(name)
    return bool(pattern and pattern.search(user_words or ""))


_SAID_CLOCK = re.compile(r"(?<![\d:])(\d{1,2}):(\d{2})(?![\d:])")


def keep_said_clock(argument: str, user_words: str) -> str:
    """C7 runs: "Remind me at 18:30" came out as ``timer 3h25m call mom``, a few minutes off. When the
    user's words hold one clock time and her argument is a duration, the user's time wins. Stage D run:
    "18:30" came out as ``timer 6:30 call mom``: a different clock time loses to the user's too."""
    said = {m.group(0) for m in _SAID_CLOCK.finditer(user_words or "")}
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


def forget_not_found_note(argument: str) -> str:
    return f'(You looked for "{argument}" to forget, but you have no such memory.)'
