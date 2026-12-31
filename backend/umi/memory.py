"""What Umi remembers about the user (docs/CONTRACTS.md section 7, task C1).

Facts come from ``#remember`` lines and live in one SQLite file with their vectors. Search is
brute-force cosine in numpy, which is plenty for a few thousand facts (0.15 ms for 5,000 on the PC).

    store = MemoryStore(settings.memory, embedder)    # embedder: the contract's Embedder
    store.open()                                       # creates or opens data/memory.db
    saved = store.add("User has a dog named Toby.", turn_id)
    saved.id, saved.updated                            # updated: it rewrote a near-duplicate
    hits = store.search("¿Cómo está Toby?")             # best first, at most top_k, above the floor
    store.forget(saved.id)

Scores: a near-duplicate is found by raw cosine (unit vectors). Search uses *centered* cosine:
each vector has a fixed centre subtracted (``ANCHOR_MESSAGES`` for the user's words,
``REFERENCE_FACTS`` for stored facts) and is normalized again. Raw cosine between short sentences
is squashed into a narrow band (every fact starts "User ..."), so no floor separates the right fact
from a message about something never said; centering spreads them out (C0, docs/DECISIONS.md).

Embedding is blocking (a model call): the core calls ``add`` and ``search`` from a worker thread.
A lock makes the store safe to use from more than one thread.
"""
from __future__ import annotations

import builtins
import datetime as dt
import re
import sqlite3
import threading
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

import numpy as np

from umi.settings import REPO_DIR, MemorySettings

# Everyday messages with no particular topic. Their mean embedding is the centre for the user's words.
ANCHOR_MESSAGES = (
    "Hola", "¿Qué haces?", "Buenos días", "Estoy aburrido", "¿Cómo estás?", "Ya volví",
    "Hoy fue un día normal", "¿Me cuentas algo?", "Tengo hambre", "Buenas noches",
    "Hi", "What are you up to?", "Good morning", "I'm back", "How was your day?",
    "Nothing much today", "Tell me something", "I'm tired", "Let's talk", "Good night",
)

# Facts of the kind #remember writes, on many topics. Their mean is the centre for stored facts, so
# the centre doesn't move as her memory grows. Invented; none of them is about the real user.
REFERENCE_FACTS = (
    "User has a dog.", "User's favorite food is pizza.", "User is learning to play an instrument.",
    "User works in an office.", "User has a brother.", "User is allergic to cats.",
    "User plays video games at night.", "User has a test next week.", "User drinks tea in the morning.",
    "User's birthday is in summer.", "User doesn't like scary movies.", "User goes running on weekends.",
    "User's best friend lives nearby.", "User is working on a programming project.",
    "User lost their keys yesterday.", "User wants to travel abroad.", "User's mother cooks on Sundays.",
    "User has been tired lately.", "User has a pet fish.", "User takes classes online.",
    "User likes sunny weather.", "User follows a football team.", "User changed jobs recently.",
    "User drives an old car.", "User doesn't eat meat.", "User listens to music while studying.",
    "User's grandparents live in another town.", "User likes to sleep late.",
    "User is saving up for a new computer.", "User reads books before bed.",
)


class Embedder(Protocol):
    """Contract section 6."""

    def embed(self, texts: list[str]) -> list[list[float]]: ...


@dataclass(frozen=True)
class Fact:
    id: int
    text: str
    saved_at: str
    updated_at: str
    last_used_at: str | None
    turn_id: str

    def item(self) -> dict:
        """As in the ``memory.items`` message."""
        return {"id": self.id, "fact": self.text, "saved_at": self.saved_at, "last_used_at": self.last_used_at}


@dataclass(frozen=True)
class Saved:
    fact: Fact
    updated: bool               # it rewrote a near-duplicate (same id)
    replaced: str | None = None # the old text, when updated
    similarity: float = 0.0     # raw cosine to the nearest fact before saving (0 with none)
    unchanged: bool = False     # the same text was already stored: nothing was written


@dataclass(frozen=True)
class Hit:
    fact: Fact
    score: float                # centered cosine


def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _unit(x: np.ndarray) -> np.ndarray:
    norm = np.linalg.norm(x, axis=-1, keepdims=True)
    return x / np.maximum(norm, 1e-12)


SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    vector BLOB NOT NULL,
    model TEXT NOT NULL,
    saved_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_used_at TEXT,
    turn_id TEXT NOT NULL DEFAULT ''
);
"""
COLUMNS = "id, text, saved_at, updated_at, last_used_at, turn_id"


class MemoryStore:
    def __init__(self, settings: MemorySettings | None = None, embedder: Embedder | None = None, *,
                 path: str | Path | None = None, clock: Callable[[], str] = now_iso):
        self.settings = settings or MemorySettings()
        self.embedder = embedder
        p = Path(path if path is not None else self.settings.path)
        self.path = p if p.is_absolute() or str(p) == ":memory:" else REPO_DIR / p
        self.model = self.settings.embed_model
        self.clock = clock
        self._db: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        self._ids: list[int] = []
        self._vecs = np.zeros((0, 0), dtype=np.float32)
        self._query_centre: np.ndarray | None = None
        self._fact_centre: np.ndarray | None = None

    # ------------------------------------------------------------------ setup

    def open(self) -> "MemoryStore":
        with self._lock:
            if self._db is not None:
                return self
            if str(self.path) != ":memory:":
                self.path.parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(str(self.path), check_same_thread=False)
            self._db.executescript(SCHEMA)
            self._db.commit()
            self._query_centre = self._embed(list(ANCHOR_MESSAGES)).mean(0)
            self._fact_centre = self._embed(list(REFERENCE_FACTS)).mean(0)
            self._reembed_stale()
            self._load_vectors()
        return self

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None

    def __enter__(self) -> "MemoryStore":
        return self.open()

    def __exit__(self, *exc) -> None:
        self.close()

    def _conn(self) -> sqlite3.Connection:
        if self._db is None:
            raise RuntimeError("MemoryStore.open() wasn't called")
        return self._db

    def _embed(self, texts: list[str]) -> np.ndarray:
        if self.embedder is None:
            raise RuntimeError("MemoryStore has no embedder")
        return _unit(np.asarray(self.embedder.embed(texts), dtype=np.float32))

    def _reembed_stale(self) -> None:
        """Facts embedded by another model get new vectors (the setting changed)."""
        db = self._conn()
        rows = db.execute("SELECT id, text FROM facts WHERE model != ?", (self.model,)).fetchall()
        if not rows:
            return
        vecs = self._embed([t for _, t in rows])
        db.executemany("UPDATE facts SET vector = ?, model = ? WHERE id = ?",
                       [(v.tobytes(), self.model, i) for (i, _), v in zip(rows, vecs, strict=True)])
        db.commit()

    def _load_vectors(self) -> None:
        rows = self._conn().execute("SELECT id, vector FROM facts ORDER BY id").fetchall()
        self._ids = [i for i, _ in rows]
        self._vecs = (np.stack([np.frombuffer(b, dtype=np.float32) for _, b in rows])
                      if rows else np.zeros((0, 0), dtype=np.float32))

    def _set_vector(self, fact_id: int, vec: np.ndarray) -> None:
        if fact_id in self._ids:
            self._vecs[self._ids.index(fact_id)] = vec
        else:
            self._ids.append(fact_id)
            self._vecs = vec[None, :].copy() if self._vecs.size == 0 else np.vstack([self._vecs, vec])

    # ------------------------------------------------------------------ reading

    def _row(self, row) -> Fact:
        return Fact(*row)

    def get(self, fact_id: int) -> Fact | None:
        with self._lock:
            row = self._conn().execute(f"SELECT {COLUMNS} FROM facts WHERE id = ?", (fact_id,)).fetchone()
        return self._row(row) if row else None

    def _fact(self, fact_id: int) -> Fact:
        """A fact this store just wrote (it is there: the lock is held)."""
        fact = self.get(fact_id)
        assert fact is not None
        return fact

    def list(self) -> list[Fact]:
        """Every fact, newest first (by when it was saved)."""
        with self._lock:
            rows = self._conn().execute(f"SELECT {COLUMNS} FROM facts ORDER BY saved_at DESC, id DESC").fetchall()
        return [self._row(r) for r in rows]

    def __len__(self) -> int:
        return len(self._ids)

    # ------------------------------------------------------------------ writing

    def add(self, text: str, turn_id: str = "") -> Saved:
        """Store a fact, or rewrite the nearest one if it says the same thing (contract section 7)."""
        text = " ".join(text.split())
        if not text:
            raise ValueError("empty fact")
        with self._lock:
            vec = self._embed([text])[0]
            nearest, sim = self._nearest(vec)
            now = self.clock()
            db = self._conn()
            if nearest is not None and sim >= self.settings.duplicate_threshold:
                old = self.get(nearest)
                if old is not None and old.text.casefold() == text.casefold():
                    return Saved(old, updated=False, similarity=sim, unchanged=True)
                db.execute("UPDATE facts SET text = ?, vector = ?, model = ?, updated_at = ?, turn_id = ? "
                           "WHERE id = ?", (text, vec.tobytes(), self.model, now, turn_id, nearest))
                db.commit()
                self._set_vector(nearest, vec)
                return Saved(self._fact(nearest), updated=True, replaced=old.text if old else None,
                             similarity=sim)
            cur = db.execute("INSERT INTO facts (text, vector, model, saved_at, updated_at, turn_id) "
                             "VALUES (?, ?, ?, ?, ?, ?)", (text, vec.tobytes(), self.model, now, now, turn_id))
            db.commit()
            new_id = cur.lastrowid
            assert new_id is not None              # an INSERT always sets it
            self._set_vector(new_id, vec)
            return Saved(self._fact(new_id), updated=False, similarity=sim)

    def update(self, fact_id: int, text: str, turn_id: str | None = None) -> Fact | None:
        """Rewrite one fact by id. None if there is no such fact."""
        text = " ".join(text.split())
        if not text:
            raise ValueError("empty fact")
        with self._lock:
            old = self.get(fact_id)
            if old is None:
                return None
            vec = self._embed([text])[0]
            self._conn().execute("UPDATE facts SET text = ?, vector = ?, model = ?, updated_at = ?, turn_id = ? "
                                 "WHERE id = ?", (text, vec.tobytes(), self.model, self.clock(),
                                                  old.turn_id if turn_id is None else turn_id, fact_id))
            self._conn().commit()
            self._set_vector(fact_id, vec)
            return self.get(fact_id)

    def forget(self, fact_id: int) -> Fact | None:
        """Delete one fact. Returns it, or None if there was no such fact."""
        with self._lock:
            fact = self.get(fact_id)
            if fact is None:
                return None
            self._conn().execute("DELETE FROM facts WHERE id = ?", (fact_id,))
            self._conn().commit()
            k = self._ids.index(fact_id)
            del self._ids[k]
            self._vecs = np.delete(self._vecs, k, axis=0)
            return fact

    # ------------------------------------------------------------------ searching

    def _nearest(self, vec: np.ndarray) -> tuple[int | None, float]:
        if not self._ids:
            return None, 0.0
        sims = self._vecs @ vec
        k = int(sims.argmax())
        return self._ids[k], float(sims[k])

    def closest(self, text: str) -> tuple[Fact | None, float]:
        """The stored fact nearest to ``text`` by raw cosine (for ``#tool: forget``), and the score."""
        with self._lock:
            if not self._ids or not text.strip():
                return None, 0.0
            fact_id, sim = self._nearest(self._embed([text])[0])
            return (self.get(fact_id) if fact_id is not None else None), sim

    def scores(self, text: str) -> builtins.list[tuple[int, float]]:
        """Centered cosine of ``text`` against every fact, best first (for checks and tuning)."""
        with self._lock:
            if not self._ids:
                return []
            assert self._fact_centre is not None and self._query_centre is not None   # set with the first fact
            q = _unit(self._embed([text])[0] - self._query_centre)
            facts = _unit(self._vecs - self._fact_centre)
            sims = facts @ q
            order = np.argsort(-sims, kind="stable")
            return [(self._ids[k], float(sims[k])) for k in order]

    def search(self, text: str, top_k: int | None = None, floor: float | None = None,
               touch: bool = True) -> builtins.list[Hit]:
        """The facts that fit the user's words: at most ``top_k``, scoring ``floor`` or more, best
        first. ``touch`` sets their ``last_used_at`` (they went into a request)."""
        top_k = self.settings.top_k if top_k is None else top_k
        floor = self.settings.floor if floor is None else floor
        if not text.strip() or top_k <= 0:
            return []
        with self._lock:
            best = [(i, s) for i, s in self.scores(text)[:top_k] if s >= floor]
            if touch and best:
                now = self.clock()
                self._conn().executemany("UPDATE facts SET last_used_at = ? WHERE id = ?",
                                         [(now, i) for i, _ in best])
                self._conn().commit()
            return [Hit(fact, s) for i, s in best if (fact := self.get(i)) is not None]


def memory_block(facts: list[str], user_name: str) -> str:
    """Turn rule 8: the block that starts the user message sent to the LLM ("" for no facts)."""
    if not facts:
        return ""
    lines = "\n".join(f"- {f}" for f in facts)
    return f"(What you remember about {user_name}; bring it up only if it fits:\n{lines})"


# --------------------------------------------------------------------------- what is worth keeping
# Task C2. The model echoes prompt facts into #remember (B7 saw "Today is Sunday, November 29, 2026.",
# "The time is 11:47.", "Gabox's name is Gabox.", "User's mood is energetic.", "User's warmth is ...")
# and notes small talk ("User said hello"). Only lasting facts about the user are kept.

_WEEKDAYS = "monday|tuesday|wednesday|thursday|friday|saturday|sunday"
_MONTHS = ("january|february|march|april|may|june|july|august|september|october|november|december"
           "|enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre")
_WEEKDAYS_ES = "lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo|weekend|fin de semana"
_TIME_OR_DATE = re.compile(
    r"\b\d{1,2}:\d{2}\b"                                        # 11:47
    r"|\b(?:the\s+)?(?:current\s+)?(?:time|date|day|year)\s+(?:is|was)\b"
    r"|\b(?:today|tonight|right now|now)\s+(?:is|was)\b"
    r"|^(?:it\s+is|it's|it\s+was)\b"
    rf"|\b(?:today|it)\s+is\s+(?:{_WEEKDAYS})\b", re.IGNORECASE)
_SMALL_TALK = re.compile(
    r"\b(?:said|says|greeted|greets)\b.*\b(?:hi|hello|hey|hola|good (?:morning|night|evening))\b"
    r"|\b(?:said|says)\s+(?:hi|hello|hey|hola|goodbye|bye)\b|\bgreeted\b", re.IGNORECASE)
_PROMPT_STATE = re.compile(r"\b(?:mood|energy|warmth)\b", re.IGNORECASE)
# What the user does with the PC right now, or a plan of a few seconds: "Memo decided to close Windows to rest", "User
# plans to test it for 15 seconds" (friend's test, 2026-12-30).
_PC_MOMENT = re.compile(
    r"\b(?:open|clos|minimi[sz]|mut|unmut)\w*\b.*\b(?:windows?|apps?|mic|microphone|volume)\b"
    r"|\b(?:turn(?:ed|s|ing)?\s+off|shut(?:s|ting)?\s*down)\b.*\b(?:pc|computer|laptop)\b"
    r"|\bfor\s+\w+\s+seconds?\b", re.IGNORECASE)
_WORD = re.compile(r"[\w']+", re.UNICODE)
_STOP = {
    "a", "an", "the", "is", "are", "was", "were", "be", "of", "to", "in", "on", "at", "and", "or", "for",
    "with", "their", "his", "her", "its", "has", "have", "had", "user", "user's", "s", "it", "that", "this",
    "likes", "like", "doesn't", "does", "not", "very", "really",
}


def _content_words(text: str, extra_stop: AbstractSet[str] = frozenset()) -> set[str]:
    words = {w.lower().strip("'") for w in _WORD.findall(text)}
    return {w for w in words if w and w not in _STOP and w not in extra_stop}


# Rule 8 (C6 rerun): a greeting or a goodbye gets no memory block, so she doesn't open with a recital
# of her notes ("¿Todo bien con tu perro Toby y tus clases de guitarra?"). Every word must be one of these.
_GREETING_WORDS = frozenset("""
hola hi hey hello holi buenas buenos buen dia dias días tardes noches good morning afternoon evening night
que qué tal como cómo estas estás esta está va vas te fue tu tú tus día y and how are you your is was it
going doing today hoy todo bien well fine ok okay bye adios adiós see later chao chau nos vemos hasta luego
mañana manana sweet dreams dulces sueños suenos ya me voy i'm im off back again de nuevo volví volvi volvió volvio regresé regrese aquí aqui estoy here
what's whats up sup yo ne oye mira so pues gracias thanks thank
""".split())


def is_greeting(text: str, names: tuple[str, ...] = ()) -> bool:
    """Only a hello, a how-are-you or a goodbye (rule 8: no memory block for it)."""
    words = [w.lower() for w in _WORD.findall(text)]
    skip = {n.lower() for n in names}
    words = [w for w in words if w not in skip]
    return bool(words) and len(words) <= 10 and all(w in _GREETING_WORDS for w in words)


def check_fact(text: str, *, user_name: str, assistant_name: str, system_prompt: str = "",
               said: str | None = None) -> str | None:
    """Why a ``#remember`` fact isn't kept, or None to keep it (contract section 7, task C2).
    ``said`` is the user's own words that turn, when known: a weekday they didn't say came from the time note."""
    fact = " ".join(text.split())
    words = _WORD.findall(fact)
    if len(words) < 3:
        return "too short"
    if len(fact) > 200:
        return "too long"
    low = fact.lower()
    user, umi = user_name.lower(), assistant_name.lower()
    if _TIME_OR_DATE.search(fact):
        return "about the time or date"
    if said is not None:
        heard = said.lower()
        if re.search(rf"\b(?:{_WEEKDAYS}|{_WEEKDAYS_ES})s?\b", low) \
                and not re.search(rf"\b(?:{_WEEKDAYS}|{_WEEKDAYS_ES})s?\b", heard):
            return "a day from the time note"    # D gate run: "User works on Fridays" on a Friday
        if re.search(rf"\b(?:{_MONTHS})\b|\b20\d\d\b", low) and not re.search(rf"\b(?:{_MONTHS})\b|\b20\d\d\b", heard):
            return "a date from the time note"   # "User asked what to do this weekend on Friday 4 December 2026"
    if _SMALL_TALK.search(fact):
        return "small talk"
    if _PC_MOMENT.search(fact):
        return "a moment at the PC"
    if _PROMPT_STATE.search(fact):
        return "mood from the prompt"            # her mood line, and passing moods aren't facts
    if re.search(rf"\b(?:{re.escape(user)}'s|user's|my)\s+name\s+is\b", low):
        return "the user's name"                 # it's in the prompt already
    names_user = re.search(rf"\b(?:user|{re.escape(user)})\b", low) is not None
    if len(re.findall(rf"\b(?:user|{re.escape(user)})\b", low)) >= 3:
        return "several facts in one"            # C6 run: "Good night" summed up six facts in one line
    about_her = re.match(rf"(?:{re.escape(umi)}\b|she\b|i\b|i'm\b|the (?:ai|assistant)\b)", low)
    if about_her or (re.search(rf"\b{re.escape(umi)}\b", low) and not names_user) \
            or re.search(r"\bthe (?:ai|assistant|bot)\b|\bassistant\b", low):
        return f"about {assistant_name}"
    if re.search(r"\b(?:forgot|forgotten|forget|remember|remembered|recall)\b", low):
        return "about her memory"                # C2 run: "User's cat name was forgotten by the AI"
    if re.search(r"\b(?:unknown|not known|isn't known|is not known|no idea|never (?:told|said|mentioned)"
                 r"|not (?:yet )?(?:mentioned|told|shared|said))\b", low):
        return "not known"                       # C2 run: "User's favorite band is unknown"
    if system_prompt:
        mine = _content_words(fact, {user, umi})
        if mine:
            for line in system_prompt.splitlines():
                theirs = _content_words(line, {user, umi})
                if len(mine & theirs) >= max(2, 0.75 * len(mine)):
                    return "copied from the system prompt"
    return None
