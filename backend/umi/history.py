"""Her recent conversation on disk, so a restart doesn't start from nothing (contract section 7, task C5).

The last ``memory.history_turns`` exchanges (user message + her spoken reply, as the turn manager
keeps them: no memory block, no hints) are written to ``data/history.json`` whenever a turn ends,
and a new session starts with them as its history. Facts live in her memory store; this is only the
thread of the talk, so it stays short (B7: 81 turns reached 4,819 tokens of 16,384).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
from pathlib import Path

from umi.settings import REPO_DIR

log = logging.getLogger("umi")


def history_path(path: str | Path) -> Path:
    p = Path(path)
    return p if p.is_absolute() else REPO_DIR / p


def trim(messages: list[dict], turns: int) -> list[dict]:
    """The last ``turns`` exchanges, starting on a user message."""
    if turns <= 0:
        return []
    out = [dict(role=m["role"], content=m["content"]) for m in messages
           if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)]
    users = [i for i, m in enumerate(out) if m["role"] == "user"]
    if len(users) > turns:
        out = out[users[-turns]:]
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def load(path: str | Path, turns: int) -> list[dict]:
    p = history_path(path)
    if turns <= 0 or not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return trim(data.get("messages", []), turns)
    except (OSError, ValueError, AttributeError, TypeError):
        log.exception("couldn't read the conversation history in %s: starting fresh", p)
        return []


def save(path: str | Path, messages: list[dict], turns: int) -> None:
    """Write atomically (a crash mid-write keeps the old file)."""
    if turns <= 0:
        return
    p = history_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = {"saved_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "messages": trim(messages, turns)}
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)
