"""T4: actions that wait for a yes (design D2, requirements A4, A5).

Shutting down the PC, and closing Steam or Epic Games Launcher, don't run when she is asked: the session holds
them as one *pending action*. The user's next words decide: a yes word, and no "no" word, runs it; anything else
drops it. A pending action lasts 20 s. After a shutdown starts, a cancel word within its 30 s stops it.

The core decides from the user's words, never the LLM: a misheard or invented "yes" in her reply can't run anything.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

PENDING_S = 20.0                # a pending action is dropped after this long
SHUTDOWN_S = 30                 # the countdown before the PC turns off (A5)

# A yes, in either language, possibly after her name: "sí", "dale", "Umi, sí, apágala", "yes do it".
_YES = re.compile(r"\b(?:s[ií]|sip|claro|dale|hazlo|hacelo|h[aá]gale|adelante|de una|por supuesto|confirm[oa]\w*|correcto|"
                  r"ok|okay|okey|vale|yes|yeah|yep|yup|sure|do it|go ahead|confirm\w*)\b", re.I)
# A no, a cancel or a wait: any of these makes it not a yes, and during a countdown, stops the shutdown.
_NO = re.compile(r"\b(?:no|nop|nope|nah|cancel\w*|canc[eé]la\w*|detente|detenete|det[eé]nlo|p[aá]r[ae]l[oa]|par[aá]te|pará|alto|stop|esper[aá]|esp[eé]r[aá]te|"
                 r"wait|mejor no|don'?t|abort\w*|ab[oó]rt[aá]\w*)\b|^\W*para\W*$", re.I)


@dataclass
class Pending:
    action: str                 # "shutdown" | "close"
    app: str                    # close: the app's Start menu name
    expires: float              # loop time


def is_yes(words: str) -> bool:
    return bool(_YES.search(words or "")) and not _NO.search(words or "")


def maybe_noise(words: str) -> bool:
    """A lone "yeah": what Parakeet writes for a short noise (62 of 160 on the PC, 2026-12-31). Not enough to turn off
    the PC, so she asks once more."""
    return re.fullmatch(r"\W*yeah\W*", words or "", re.I) is not None


def is_cancel(words: str) -> bool:
    return bool(_NO.search(words or ""))


def what(action: str, app: str = "") -> str:
    return "turn off the PC" if action == "shutdown" else f'close "{app}"'


def ask_note(action: str, app: str, user_name: str) -> str:
    """When her reply didn't ask: she must, before anything happens."""
    return (f"(Nothing has happened yet: to {what(action, app)} you need a yes first. Ask {user_name} if they're sure "
            '(in Spanish "¿Seguro…?", never "¿Segura?"). Nothing happens until they say yes.)')


def unclear_note(user_name: str) -> str:
    return (f'(Nothing has happened yet: you only heard "yeah", and it could be a noise. Ask {user_name} to say "yes" or '
            '"sí" to turn off the PC.)')


def done_note(action: str, app: str, status: str) -> str:
    """Appended to the user's yes, so her answer says what happened."""
    if action == "shutdown":
        if status == "ok":
            return (f"(It worked: the PC is now turning off, in {SHUTDOWN_S} seconds. Tell them, and that they can "
                    f'still stop it by saying "Umi, cancela".)')
        return "(They said yes, but Windows didn't let you turn off the PC. Say it didn't work.)"
    if status == "closed":
        return f'(It worked: you closed "{app}". Say it\'s done.)'
    if status == "not_running":
        return f'(They said yes, but "{app}" was already closed. Say so.)'
    return f'(They said yes, but Windows didn\'t let you close "{app}". Say it didn\'t work.)'


def dropped_note(action: str, app: str) -> str:
    return f"(You won't {what(action, app)}: they didn't say yes. Go on with what they said.)"


def aborted_note(ok: bool) -> str:
    if ok:
        return "(They cancelled: the PC won't turn off. Say so.)"
    return "(They asked to cancel, but Windows didn't let you stop the shutdown. Say so right away.)"
