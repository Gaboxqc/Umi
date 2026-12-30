"""Stage E (S0, design E3): asleep, she listens only for her name. Whisper hears short sounds; this says whether
the words hold "Umi", and what was said after it.

The list holds the ways Whisper writes her name. It grows from Gabox's own recording (S7, tools/stage_e/wake_check.py);
the T8 spoken check already showed "Umi" and "UMI".
"""
from __future__ import annotations

import re
import unicodedata

WAKE_WORDS = ("umi", "humi", "umii", "umy", "umee", "oomi", "ummi", "yumi", "u mi")
_WORD = re.compile(r"[a-z]+")


def _words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return _WORD.findall(plain)


def _find(words: list[str]) -> tuple[int, int, str] | None:
    """(start, end, name) of the first wake word in ``words``."""
    for i in range(len(words)):
        for name in WAKE_WORDS:
            parts = name.split()
            if words[i:i + len(parts)] == parts:
                return i, i + len(parts), name
    return None


def heard_name(text: str) -> str | None:
    """The wake word found in what Whisper heard, or None."""
    found = _find(_words(text))
    return found[2] if found else None


def said_more(text: str) -> bool:
    """Something besides her name and a greeting was said ("Umi, ¿qué hora es?"): it becomes a normal turn."""
    words = _words(text)
    found = _find(words)
    if found is None:
        return False
    rest = [w for w in words[:found[0]] + words[found[1]:] if w not in _GREETING]
    return len(rest) >= 2


_GREETING = {"hola", "hey", "hi", "hello", "oye", "ey", "ok", "okay", "buenas", "despierta", "wake", "up", "ya"}
