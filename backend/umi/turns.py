"""Turn manager: turn rules 1-8 from docs/CONTRACTS.md section 4.

Sits between the WebSocket (B5) and the engines. It owns the conversation history, starts and
cancels generations, and turns the LLM stream into ``reply.segment`` events:

    turns = TurnManager(llm, system_prompt, grammar=grammar, emit=send_json)
    await turns.user_text("Hola Umi", turn_id)        # client message user.text
    await turns.speech_started()                      # VAD speech start
    await turns.voice_turn("¿qué tal?", lang="es")    # STT final (or a speculative start)
    await turns.playback_started(turn_id, 0)          # protects the turn (rule 2)
    await turns.playback_stopped(turn_id, 1, "y luego fuimos")   # barge-in (rule 5)

``emit`` receives contract messages (``turn.begin``, ``reply.segment``, ``turn.end``, ``error``).
``on_segment`` is the hook for TTS (B3/B5): it gets each segment and the turn, whose ``cancel`` event
is set when the turn is cancelled. ``on_metadata`` gets ``#remember`` / ``#tool`` lines, only once a
turn is protected (rule 6). ``recall`` looks up her memory for the user's words before each request;
its facts go into the memory block at the start of the user message (rule 8), never into history.

The design follows OpenAmika's brain/PROTOCOL.md (protect on first audio, new input prunes
unprotected turns, interruption noted in the next user message); no code was copied.

Interpretations of the rules that the contract doesn't spell out are logged in docs/DECISIONS.md
(2026-11-29, "Turn manager"):

- A cancelled *typed* turn keeps the user's words in history (they did write them; only her reply
  goes). A cancelled *voice* turn goes completely, because the committed transcript repeats it.
- Consecutive user messages in history are joined with a newline.
- The rule-5 prefix is stored in history with the user's words; the rule-7 hint never is.
- Barge-in history keeps the segments before the stopped one, plus the stopped one cut after
  ``last_words`` (with "..."), or without it when the words can't be found in it.
- New input while a *protected* turn is still generating waits for it to finish (rule 1).
- ``turn.end`` is sent when generation ends, and again if a finished turn is later cancelled
  (still unprotected) or interrupted, so the client drops or trims its queued audio.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
import uuid
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from umi.engines.llm import LLMError
from umi.language import EN_WORDS, ES_WORDS, LANGS, LanguageTracker, detect_lang
from umi.memory import memory_block
from umi.reply_parser import Segment, ReplyParser

log = logging.getLogger("umi")

LANG_HINTS = {"es": "(Reply in Spanish.)", "en": "(Reply in English.)"}
_LANG_NAMES = {"es": "Spanish", "en": "English"}


def note_in_language(note: str, lang: str | None) -> str:
    """A core note after the user's words (T4) also names the reply language: after a Spanish "(Done: ...)"
    turn she answered "Open Brave, please." in Spanish 4 times in run t4f, even after the rule-7 retry."""
    name = _LANG_NAMES.get(lang or "")
    if not name or not note.endswith(")"):
        return note
    return "\n".join(line[:-1] + f" Reply in {name}.)" if line.endswith(")") else line for line in note.split("\n"))

QUEUED, GENERATING, DONE = "queued", "generating", "done"
CANCELLED, INTERRUPTED, ERROR = "cancelled", "interrupted", "error"
ENDED = (DONE, CANCELLED, INTERRUPTED, ERROR)

Emit = Callable[[dict], Awaitable[None]]
OnSegment = Callable[["Turn", Segment], Awaitable[None]]
OnMetadata = Callable[["Turn", list[str], list[str]], Awaitable[None]]
Recall = Callable[[str], Awaitable[list[str]]]          # the user's words → facts (rule 8)


# --------------------------------------------------------------------------- prompt building
# Pure functions, shared with tools/stage_a/persona_test.py so the harness tests exactly what the
# core sends.


def interruption_prefix(last_words: str) -> str:
    """Rule 5."""
    return f'(You were interrupted while saying: "{last_words}") '


def user_content(text: str, interrupted_words: str | None = None) -> str:
    """The user message as stored in history: rule-5 prefix (if any) + the user's words."""
    return (interruption_prefix(interrupted_words) if interrupted_words else "") + text


def with_lang_hint(content: str, lang: str | None) -> str:
    """Rule 7: the hint goes last, after any rule-5 prefix and the user's words."""
    hint = LANG_HINTS.get(lang or "")
    return f"{content}\n\n{hint}" if hint else content


def wrong_language(text: str, lang: str | None) -> bool:
    """Rule 7 (since v0.7): is this sentence clearly in the other language? In the Stage D/E0 persona runs
    (891 replies) the first sentence caught 7 of the 8 wrong-language replies and flagged 1 right one."""
    if lang not in LANGS:
        return False
    found = detect_lang(text)
    return found in LANGS and found != lang


def time_note(now: dt.datetime) -> str:
    """Rule 9: "(It is Sunday 29 November 2026, 14:03.)" (English names, like the rest of her notes)."""
    days = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    months = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
              "October", "November", "December")
    return f"(It is {days[now.weekday()]} {now.day} {months[now.month - 1]} {now.year}, {now:%H:%M}.)"


# Rule 9 (Stage D gate): the time note goes only with messages that ask about the time or date, set a timer
# or name a weekday. Sent with every message, a 9B model brought the day up in ~1 reply in 3 ("Perfect Friday
# for it!") and noted it as a fact; a wider list ("now", "hoy", "buenas noches") still leaked (DECISIONS.md).
_TIME_WORDS = re.compile(
    r"\d{1,2}(?::\d{2}|\s*(?:am|pm|h)\b)|\b(?:"
    r"time|hour|hours|clock|o'clock|date|calendar|timer|alarm|remind|minutes?|seconds?"
    r"|what\s+day|which\s+day|day\s+is\s+it"
    r"|monday|tuesday|wednesday|thursday|friday|saturday|sunday"
    r"|hora|horas|reloj|fecha|calendario|temporizador|alarma|recu[eé]rdame|record(?:[aáeé]|ad)me|av[ií]same|minutos?|segundos?"
    r"|qu[eé]\s+d[ií]a|cu[aá]l\s+d[ií]a"
    r"|lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo"
    r")\b", re.IGNORECASE)


def wants_time(content: str) -> bool:
    """Rule 9: does this user message get the time note? Only words about time or dates (her timer
    note says "timer", so it gets one too)."""
    return _TIME_WORDS.search(content) is not None


# Rule 8 (Stage E0): a question about what she remembers gets an honesty note. Asked "What did I tell you about my
# job?" with nothing about a job in her notes, the 9B still answered "marketing" or "a construction site" now and then.
_RECALL = re.compile(
    r"\b(?:remember|recall|forgot|forget)\b.*\?|\bdo you know (?:my|what|where|when|who|how)\b"
    r"|\bwhat did i (?:tell|say)|\bwhat(?:'s| is) my\b|\bdid i (?:tell|mention)|\bi told you\b"
    r"|\b(?:te acuerdas|recuerdas|acuerdas|acord[aá]s|record[aá]s|te dije|sabes (?:c[oó]mo|cu[aá]l|qu[eé]|d[oó]nde|cu[aá]ndo|qui[eé]n)"
    r"|c[oó]mo se llama mi|cu[aá]l es mi)\b", re.IGNORECASE)


def asks_to_recall(text: str) -> bool:
    """Rule 8: is the user asking whether she remembers something about them?"""
    return _RECALL.search(text or "") is not None


# Rule 8 (v0.14): "what's my name?" reads like a recall question, but the answer is in the system prompt.
_OWN_NAME = re.compile(r"\bmy (?:own )?name\b|\bwho am i\b|\bc[oó]mo me llamo\b|\bmi (?:propio )?nombre\b"
                       r"|\bqui[eé]n soy\b", re.IGNORECASE)


def asks_own_name(text: str) -> bool:
    """Rule 8: is the user asking for their own name? With the honesty note ("You have no notes about it... say so
    honestly") she denied knowing it in 12 of 30 tries on the first installed copy, and in 0 of 30 without it."""
    return _OWN_NAME.search(text or "") is not None


# Words of a recall question that say nothing about what is asked ("¿Qué te dije que tenía...?").
_RECALL_FILLER = frozenset("""acuerdas recuerdas acuerdo recuerdo recordás dije dijiste conté mencioné tenía tenia
llama llamaba llaman sabes cuál cual remember recall forgot forget tell told said say mention mentioned
know what's whats name called""".split())
_TOPIC_WORD = re.compile(r"[a-záéíóúñü]{3,}")


def recall_topic(text: str) -> list[str]:
    """Rule 8: the words of a recall question that say what it is about ("gato" in "¿Te acuerdas de cómo se llama
    mi gato?"), in the order said."""
    skip = ES_WORDS | EN_WORDS | _RECALL_FILLER
    return list(dict.fromkeys(w for w in _TOPIC_WORD.findall((text or "").lower()) if w not in skip))


def said_earlier(text: str, history: list[dict]) -> bool:
    """Rule 8 (v0.7): does the user's recall question name something they said earlier in this conversation?
    T1 run: with the honesty note on "¿Y qué examen te dije que tenía el viernes?" she answered "no me lo has
    dicho" 2 runs of 3, though "Tengo examen de cálculo el viernes" was 23 turns back. Then the note is left
    out, and she answers from the conversation as before E0."""
    topic = set(recall_topic(text))
    if not topic:
        return False
    earlier = " ".join(m["content"].lower() for m in history if m.get("role") == "user")
    said = set(_TOPIC_WORD.findall(earlier))
    return bool(topic & said)


def recall_note(user_name: str, notes: bool = False, topic: list[str] | None = None,
                lang: str | None = None) -> str:
    """E0 run: "answer only from your notes" made her say "I don't remember" about things said a few turns
    earlier, so the note points at both places and says to answer when it's there.
    T8 (v0.12): run 2 still invented a favorite band with no notes at all, and offered "tu gato Toby" from a note
    about the dog; run 1 answered the Spanish cat question in English. The note now names what was asked, says
    plainly when she has no notes, and names the reply language."""
    about = f' about "{" ".join(topic)}"' if topic else ""
    never = "Never guess, and never give a name, band, place or job you weren't told."
    if notes:
        note = (f"({user_name} is asking what you remember{about}. If a note above or something {user_name} said "
                "earlier in this conversation says exactly that, answer it. A note about something else doesn't "
                "answer it: a dog is not a cat, a sister is not a brother. If nothing says it, you don't know it: "
                f"say so honestly and ask. {never})")
    else:
        note = (f"({user_name} is asking what you remember{about}. You have no notes about it. If {user_name} "
                "didn't say it earlier in this conversation, you don't know it: say so honestly and ask "
                f"{user_name} to tell you. {never})")
    return note_in_language(note, lang)


# Rule 11: the user says they feel bad, or something bad happened to them. Without the comfort note the 4B brain of the
# 8 GB version teased back in 31 of 72 tries. Word lists, so they miss some; _LIGHT keeps out games, films and laughing.
_VERY = r"(?:(?:muy|tan|bastante|bien|re|s[uú]per|un poco|algo|so|very|really|pretty|kinda|kind of|a bit|a little|just)\s+)*"
_DOWN_ES = (r"mal|triste|fatal|vac[ií][oa]|deprimid[oa]|agobiad[oa]|abrumad[oa]|desanimad[oa]|destrozad[oa]|agotad[oa]"
            r"|ansios[oa]|hech[oa] polvo")
_DOWN_EN = (r"sad|lonely|depressed|hopeless|worthless|miserable|heartbroken|overwhelmed|burned out|devastated|a failure"
            r"|such a failure")
_FEELS_DOWN = re.compile("|".join((
    rf"\b(?<!no )(?:estoy|ando|me he sentido)\s+{_VERY}(?:{_DOWN_ES})\b",
    rf"\b(?<!no )me siento\s+{_VERY}(?:{_DOWN_ES}|sol[oa]|perdid[oa]|un fracaso|in[uú]til)\b",
    rf"\bd[ií]a\s+{_VERY}(?:horrible|fatal|terrible|p[eé]simo|malo|feo|de mierda)\b|\b(?:mal|peor) d[ií]a\b",
    rf"\bnada me sale bien\b|\btodo me sale mal\b|\bme fue\s+{_VERY}mal\b|\bsoy un (?:fracaso|in[uú]til)\b|\bsoy una in[uú]til\b",
    r"\bnadie me (?:quiere|entiende|habla|escucha|hace caso)\b|\bno le importo a nadie\b|\bme odio\b|\bodio mi vida\b",
    r"\bganas de (?:llorar|nada)\b|\b(?:quiero|quisiera) (?:llorar|morir)|\bllor(?:é|ando)\b|\bno aguanto m[aá]s\b|\bya no aguanto\b",
    r"\bmuri[oó]\b|\bfalleci[oó]\b|\breprob[eé]\b|\bme despidieron\b|\bperd[ií] (?:el|mi) trabajo\b|\bme qued[eé] sin trabajo\b",
    r"\bme dej[oó] mi\b|\btermin[oó] conmigo\b|\bextraño (?:mucho )?a mi\b|\b(?:en el hospital|c[aá]ncer)\b",
    rf"\b(?<!don't )(?:i feel|i've been feeling|i'm feeling|feeling)\s+{_VERY}(?:{_DOWN_EN}|down|alone|awful|terrible|horrible|empty|lost)\b",
    rf"\b(?:i'm|i am)\s+{_VERY}(?:{_DOWN_EN})\b|\b(?:horrible|terrible|awful|rough|bad|worst)\s+(?:day|week)\b",
    r"\bnothing (?:ever )?(?:goes|is going|works out|is working out)\b|\bnobody (?:cares|likes me|loves me)\b|\beveryone hates me\b",
    r"\b(?:want to|wanna) (?:cry|die)\b|\bi cried\b|\b(?:stop|been|i'm) crying\b|\bhate (?:my life|myself)\b|\bcan't take (?:it|this) anymore\b",
    r"\bdied\b|\bpassed away\b|\bi (?:got fired|failed my|lost my job)\b|\b(?:broke up with|dumped) me\b|\bwe broke up\b",
    r"\bi (?:really )?miss (?:my|him|her|them)\b|\bin the hospital\b|\bcancer\b")), re.IGNORECASE)
_LIGHT = re.compile(r"\brisa\b|\bja(?:ja)+|\bha(?:ha)+|\blol\b|\blaugh|\bjueg[oa]s?\b|\bjugando\b|\bnivel\b|\bpartidas?\b|\bjefe final\b"
                    r"|\bpel[ií]culas?\b|\bserie\b|\bcap[ií]tulo\b|\banime\b|\bgames?\b|\bgaming\b|\blevel\b|\bboss fight\b"
                    r"|\bmovies?\b|\bepisode\b|\bcharacter\b|\bpersonaje\b", re.IGNORECASE)


def feels_down(text: str) -> bool:
    """Rule 11: does the user say they feel bad, or that something bad happened to them?"""
    text = (text or "").replace("\u2019", "'")
    return _FEELS_DOWN.search(text) is not None and _LIGHT.search(text) is None


def comfort_note(user_name: str, lang: str | None = None) -> str:
    """Rule 11. It says what to do, not what to avoid: a first wording with "no jokes, no teasing" stopped the teasing,
    but she repeated it ("no te voy a hacer bromas") in 11 of 72 replies."""
    note = (f"({user_name} is having a hard moment, and you are the gentle friend {user_name} needs. React to exactly what "
            f"{user_name} just said, warmly and in your own words, and take {user_name}'s side. Then ask one small "
            f"question or simply keep {user_name} company.)")
    return note_in_language(note, lang)


def comfort_grammar(grammar: str | None) -> str | None:
    """Rule 11: the reply grammar with only her gentle emotions, and at most three notes after the spoken line (she once
    wrote the same #tool line 15 times)."""
    if not grammar:
        return grammar
    gentle = 'emotion  ::= "affectionate" | "worried" | "sad"'
    grammar = re.sub(r"^emotion\s*::=(?:[^\n]*\|[ \t]*\n)*[^\n]*", gentle, grammar, flags=re.MULTILINE)
    return re.sub(r"^(root\s*::=.*?)meta\*", r"\1meta{0,3}", grammar, flags=re.MULTILINE)


def with_memory(content: str, memory: str) -> str:
    """Rule 8: the memory block starts the user message."""
    return f"{memory}\n\n{content}" if memory else content


def build_request(system_prompt: str, history: list[dict], content: str,
                  lang: str | None, memory: str = "", now: dt.datetime | None = None) -> list[dict]:
    """Messages for one LLM request: system prompt, history, then the new user message with the
    memory block (rule 8), the time note (rule 9, when ``now`` is given and the words want it) and the language hint
    (rule 7). ``history`` is never modified, so none of them lands in it."""
    def finish(text: str) -> str:
        text = with_memory(text, memory)
        if now is not None and wants_time(content):
            text = f"{text}\n\n{time_note(now)}"
        return with_lang_hint(text, lang)

    messages = [{"role": "system", "content": system_prompt}]
    messages += [dict(m) for m in history]
    if messages[-1]["role"] == "user":  # e.g. a cancelled typed turn: one user message, not two
        messages[-1]["content"] = finish(f"{messages[-1]['content']}\n{content}")
    else:
        messages.append({"role": "user", "content": finish(content)})
    return messages


def append_history(history: list[dict], role: str, content: str) -> None:
    """Add a message, joining consecutive user messages with a newline."""
    if not content:
        return
    if history and role == "user" and history[-1]["role"] == "user":
        history[-1] = {"role": "user", "content": f"{history[-1]['content']}\n{content}"}
    else:
        history.append({"role": role, "content": content})


_WORDS = re.compile(r"\w+(?:'\w+)?")


def cut_after(text: str, last_words: str) -> str | None:
    """The part of ``text`` up to and including ``last_words`` (rule 5), or None if not found.

    ``last_words`` may start in an earlier segment, so the longest tail of it that appears in
    ``text`` is used. Matching ignores case, accents are kept, punctuation is ignored."""
    said = [w.lower() for w in _WORDS.findall(last_words)]
    spans = [(m.group().lower(), m.end()) for m in _WORDS.finditer(text)]
    words = [w for w, _ in spans]
    for k in range(len(said), 0, -1):
        tail = said[-k:]
        for i in range(len(words) - k + 1):
            if words[i:i + k] == tail:
                end = spans[i + k - 1][1]
                if i + k == len(words):
                    return text  # she got to the end of the sentence
                return text[:end].rstrip(" ,;:") + "..."
    return None


def continuation_grammar(grammar: str | None) -> str | None:
    """The reply grammar for going on after the first segment: more segments, then metadata."""
    if not grammar:
        return None
    lines = grammar.splitlines()
    out = ['root ::= (" " segment){0,3} meta*' if line.split("::=")[0].strip() == "root" else line
           for line in lines]
    return "\n".join(out) + "\n"


async def _relay(source: asyncio.Event, target: asyncio.Event) -> None:
    await source.wait()
    target.set()


async def _first_of(*events: asyncio.Event, timeout: float) -> None:
    waits = [asyncio.ensure_future(e.wait()) for e in events]
    try:
        await asyncio.wait(waits, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for w in waits:
            w.cancel()


# --------------------------------------------------------------------------- turns


@dataclass
class Turn:
    turn_id: str
    source: str                         # "voice" | "text" | "proactive"
    content: str                        # user message as stored in history ("" for proactive)
    lang: str | None                    # language asked for with the rule-7 hint
    interrupted_words: str | None = None
    status: str = QUEUED
    protected: bool = False
    segments: list[Segment] = field(default_factory=list)
    started: set[int] = field(default_factory=set)
    finished: set[int] = field(default_factory=set)
    stopped_seq: int | None = None
    last_words: str | None = None
    remember: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    generation_done: bool = False
    metadata_handled: bool = False
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    end_sent: str | None = None         # last status sent in turn.end
    voice_started: asyncio.Event = field(default_factory=asyncio.Event)  # first audio of seq 0 is out
    text: str = ""                      # the user's own words (no rule-5 prefix): what memory looks up
    memory: list[str] = field(default_factory=list)   # facts that went into the request (rule 8)

    @property
    def generating(self) -> bool:
        return self.task is not None and not self.task.done()

    def spoken_segments(self) -> list[str]:
        """Tagged segments for history (contract section 2: only what was actually spoken)."""
        if self.status in (QUEUED, CANCELLED, ERROR):
            return []
        if self.status != INTERRUPTED:
            return [s.tagged for s in self.segments]
        out = []
        for seg in self.segments:
            if self.stopped_seq is None:  # stop button without playback.stopped
                if seg.seq in self.started:
                    out.append(seg.tagged)
            elif seg.seq < self.stopped_seq:
                out.append(seg.tagged)
            elif seg.seq == self.stopped_seq and self.last_words:
                cut = cut_after(seg.text, self.last_words)
                if cut:
                    out.append(f'[{seg.emotion}]"{cut}"')
        return out

    def assistant_text(self) -> str:
        return " ".join(self.spoken_segments())


class TurnManager:
    def __init__(self, llm, system_prompt: str, *, grammar: str | None = None, max_tokens: int = 256,
                 emit: Emit, on_segment: OnSegment | None = None,
                 on_metadata: OnMetadata | None = None, lang_hint: bool = True, lang_retry: bool = True,
                 split_sentences: bool = False, pause_for_voice_ms: int = 0,
                 recall: Recall | None = None, user_name: str = "Gabox",
                 past: list[dict] | None = None, max_history_chars: int = 0, comfort: bool = False,
                 clock: Callable[[], dt.datetime] | None = None):
        self.llm = llm
        # B7: after the first segment, stop the LLM until the voice has its first audio (or this
        # many ms), then continue the reply from where it stopped. 0 = off. See _generate.
        self.pause_for_voice_ms = pause_for_voice_ms
        self.split_sentences = split_sentences   # see ReplyParser: voice starts on the first sentence
        self.system_prompt = system_prompt
        self.grammar = grammar
        self.max_tokens = max_tokens
        self._emit = emit
        self._on_segment = on_segment
        self._on_metadata = on_metadata
        self._recall = recall               # user's words → facts for the memory block (rule 8)
        self.user_name = user_name
        self.past = [dict(m) for m in past or []]   # history from before this session (C5)
        self.max_history_chars = max_history_chars  # see _fit; 0 = no limit
        self.comfort = comfort              # rule 11: a note with her request when the user feels bad
        self._dropped = 0                   # messages at the start of the history no longer sent
        self.clock = clock                  # rule 9; None = no time note
        self.lang_hint = lang_hint
        self.lang_retry = lang_retry and lang_hint   # rule 7: one fresh try when she starts in the wrong language
        self.languages = LanguageTracker()
        self.turns: list[Turn] = []        # in order; cancelled voice turns are removed
        self._pending_interruption: str | None = None
        self._tasks: set[asyncio.Task] = set()  # every generation still running, even removed turns

    # ------------------------------------------------------------------ history

    def history(self, before: Turn | None = None) -> list[dict]:
        """Conversation history as chat messages (no system prompt, no hints)."""
        messages: list[dict] = []
        for m in self.past:
            append_history(messages, m["role"], m["content"])
        for turn in self.turns:
            if turn is before:
                break
            append_history(messages, "user", turn.content)
            append_history(messages, "assistant", turn.assistant_text())
        return messages

    def _fit(self, history: list[dict], new: int = 0) -> list[dict]:
        """The part of the history that goes into a request, next to a new message of ``new`` characters. Past
        ``max_history_chars`` together, the oldest messages stop being
        sent, down to half the limit: dropping one per turn would change the start of the prompt every time, and
        llama-server would read all of it again before each reply."""
        def size(messages: list[dict]) -> int:
            return sum(len(m["content"]) for m in messages)

        if self.max_history_chars <= 0:
            return history
        if self._dropped > len(history):
            self._dropped = 0
        kept = history[self._dropped:]
        if size(kept) + new > self.max_history_chars:
            while kept and (size(kept) + new > self.max_history_chars // 2 or kept[0]["role"] != "user"):
                kept = kept[1:]
            self._dropped = len(history) - len(kept)
            log.info("history: the oldest %d messages are no longer sent", self._dropped)
        return kept

    def find(self, turn_id: str) -> Turn | None:
        return next((t for t in reversed(self.turns) if t.turn_id == turn_id), None)

    # ------------------------------------------------------------------ user input

    async def user_text(self, text: str, turn_id: str | None = None, note: str | None = None) -> Turn:
        """A typed message (client ``user.text``). Rule 3: cancels every unprotected turn. ``note`` (T4) is a
        bracketed line the core adds after the user's words, kept in history: what their yes or cancel did."""
        lang = self.languages.resolve(text)
        return await self._start("text", text, lang, turn_id, note)

    async def voice_turn(self, text: str, lang: str | None, turn_id: str | None = None,
                         note: str | None = None) -> Turn:
        """A transcript from speech-to-text, final or speculative (rule 4). ``lang`` is the STT
        language. If the user keeps talking, ``speech_started`` cancels a speculative turn.
        Committing with the same ``turn_id`` and text as a speculative turn that is still alive
        keeps that turn instead of starting over."""
        if turn_id is not None:
            same = self.find(turn_id)
            if (same is not None and same.source == "voice" and same.status in (QUEUED, GENERATING, DONE)
                    and same.content == user_content(text, same.interrupted_words)):
                return same
        lang = self.languages.resolve(text, lang, voice=True)
        return await self._start("voice", text, lang, turn_id, note)

    async def proactive(self, note: str) -> Turn:
        """A turn she starts herself (contract section 8: a timer went off, a tool's answer). ``note``
        is the bracketed user message, kept in history. Rule 3 still applies: new input cancels it
        while unprotected."""
        return await self._start("proactive", note, self.languages.last, None)

    async def speech_started(self) -> None:
        """VAD speech start. Rule 3: cancels every unprotected turn."""
        await self._send_ends(self._cancel_unprotected())

    async def _start(self, source: str, text: str, lang: str | None, turn_id: str | None,
                     note: str | None = None) -> Turn:
        # No await until the new turn is in the list, so concurrent calls can't interleave here.
        ended = self._cancel_unprotected()
        words = None
        if source != "proactive":           # her own note keeps the interruption for the user's next words
            words, self._pending_interruption = self._pending_interruption, None
        turn = Turn(turn_id=turn_id or str(uuid.uuid4()), source=source,
                    content=user_content(text, words) + (f"\n{note_in_language(note, lang)}" if note else ""), lang=lang if self.lang_hint else None,
                    interrupted_words=words, text="" if source == "proactive" else text)
        self.turns.append(turn)
        await self._send_ends(ended)
        # Rule 1: one generating turn at a time. Only a protected turn (or one being wound down)
        # can still be generating here; wait for it.
        while self._tasks:
            await asyncio.wait(set(self._tasks))
            if turn.status != QUEUED:  # cancelled while waiting
                return turn
        if turn.status != QUEUED:
            return turn
        turn.status = GENERATING
        turn.task = asyncio.create_task(self._generate(turn), name=f"turn-{turn.turn_id}")
        self._tasks.add(turn.task)
        turn.task.add_done_callback(self._tasks.discard)
        return turn

    # ------------------------------------------------------------------ client playback events

    async def playback_started(self, turn_id: str, seq: int) -> None:
        turn = self.find(turn_id)
        if turn is None or turn.status in (CANCELLED, ERROR):
            return
        turn.started.add(seq)
        if seq == 0 and not turn.protected:
            turn.protected = True  # rule 2
            await self._handle_metadata(turn)

    def voice_started(self, turn_id: str) -> None:
        """The voice has made the first audio of the turn's first sentence (lets the LLM go on)."""
        turn = self.find(turn_id)
        if turn is not None:
            turn.voice_started.set()

    async def playback_finished(self, turn_id: str, seq: int) -> None:
        turn = self.find(turn_id)
        if turn is not None:
            turn.finished.add(seq)

    async def playback_stopped(self, turn_id: str, seq: int, last_words: str) -> None:
        """Rule 5: the user talked over her. Keep only what she said; note it for next time."""
        turn = self.find(turn_id)
        if turn is None or turn.status in (CANCELLED, ERROR, QUEUED):
            return
        turn.stopped_seq = seq
        turn.last_words = (last_words or "").strip() or None
        if turn.last_words:
            self._pending_interruption = turn.last_words
        await self._interrupt(turn)

    async def interrupt(self) -> None:
        """The stop button. Stops the latest turn: cancelled if unprotected, else interrupted."""
        for turn in reversed(self.turns):
            if turn.status in (QUEUED, GENERATING) or (turn.status == DONE and not turn.protected):
                if turn.protected:
                    await self._interrupt(turn)
                else:
                    await self._send_ends([self._cancel(turn)])
                return
            if turn.status == DONE and turn.protected:
                if len(turn.finished) < len(turn.segments):  # audio may still be playing
                    await self._interrupt(turn)
                return

    async def close(self) -> None:
        """Disconnect: stop everything still running."""
        for turn in self.turns:
            turn.cancel.set()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    async def wait_idle(self) -> None:
        """Wait until no turn is generating (tests, scripts)."""
        while self._tasks:
            await asyncio.wait(set(self._tasks))

    # ------------------------------------------------------------------ internals

    def _cancel_unprotected(self) -> list[Turn]:
        """Rule 3, without awaiting: returns the turns whose turn.end still has to be sent."""
        return [self._cancel(t) for t in list(self.turns)
                if not t.protected and t.status in (QUEUED, GENERATING, DONE)]

    def _cancel(self, turn: Turn) -> Turn:
        """Rule 3: stop the work and take the turn out of history. Send its turn.end after."""
        turn.status = CANCELLED
        turn.cancel.set()
        if turn.source != "text":
            # Voice: the committed transcript repeats these words. Keep any rule-5 note for it.
            if turn in self.turns:
                self.turns.remove(turn)
            if turn.interrupted_words and self._pending_interruption is None:
                self._pending_interruption = turn.interrupted_words
        return turn

    async def _send_ends(self, turns: list[Turn]) -> None:
        for turn in turns:
            await self._send_end(turn, turn.status)

    async def _interrupt(self, turn: Turn) -> None:
        turn.status = INTERRUPTED
        turn.cancel.set()
        await self._send_end(turn, INTERRUPTED)

    async def _send_end(self, turn: Turn, status: str) -> None:
        if turn.end_sent == status:
            return
        turn.end_sent = status
        await self._emit({"type": "turn.end", "turn_id": turn.turn_id, "status": status})

    async def _handle_metadata(self, turn: Turn) -> None:
        """Rule 6: act on #remember / #tool once, only when protected and fully generated."""
        if not (turn.protected and turn.generation_done) or turn.metadata_handled:
            return
        if turn.status in (CANCELLED, ERROR):
            return
        turn.metadata_handled = True
        if self._on_metadata and (turn.remember or turn.tools):
            await self._on_metadata(turn, list(turn.remember), list(turn.tools))

    async def _generate(self, turn: Turn) -> None:
        if turn.cancel.is_set():  # cancelled before the task got to run
            return
        memory = ""
        if self._recall is not None and turn.text.strip():
            try:
                turn.memory = list(await self._recall(turn.text))
            except Exception:  # noqa: BLE001 - she answers without memory rather than not at all
                log.exception("turn %s: memory lookup failed", turn.turn_id[:8])
            if turn.cancel.is_set():
                return
            memory = memory_block(turn.memory, self.user_name)
        content = turn.content
        if 0 < self.max_history_chars < len(content):     # a huge paste: she reads its start
            log.warning("turn %s: message of %d characters, only the first %d are sent", turn.turn_id[:8], len(content),
                        self.max_history_chars)
            content = content[:self.max_history_chars]
        history = self._fit(self.history(before=turn), len(content))
        if asks_to_recall(turn.text) and not asks_own_name(turn.text) and not said_earlier(turn.text, history):
            note = recall_note(self.user_name, bool(memory), recall_topic(turn.text), turn.lang)
            memory = f"{memory}\n{note}".strip()
        grammar, comfort = self.grammar, False
        if self.comfort and feels_down(turn.text):
            comfort = True
            grammar = comfort_grammar(grammar)
            memory = f"{memory}\n{comfort_note(self.user_name, turn.lang)}".strip()
        messages = build_request(self.system_prompt, history, content, turn.lang,
                                 memory, self.clock() if self.clock else None)
        parser = ReplyParser(split_sentences=self.split_sentences)
        raw: list[str] = []
        await self._emit({"type": "turn.begin", "turn_id": turn.turn_id, "source": turn.source})
        try:
            pause = self.pause_for_voice_ms > 0
            check_lang = self.lang_retry
            outcome = await self._stream(turn, messages, grammar, parser, raw, pause_at_segment=pause,
                                         check_lang=check_lang)
            if outcome == "wrong_lang":
                # Rule 7: her first sentence came out in the other language (about 1 reply in 100). Nothing of
                # it was sent or spoken: start the reply again, once.
                log.info("turn %s: first sentence in the wrong language, trying again: %r", turn.turn_id[:8],
                         "".join(raw)[:160])
                parser = ReplyParser(split_sentences=self.split_sentences)
                raw = []
                outcome = await self._stream(turn, messages, grammar, parser, raw, pause_at_segment=pause)
            if outcome == "paused":
                # The voice and the LLM share the GPU: her first audio comes ~2x sooner when the LLM
                # isn't generating. Wait for it, then continue the same reply (assistant prefill).
                await _first_of(turn.voice_started, turn.cancel, timeout=self.pause_for_voice_ms / 1000)
                if not turn.cancel.is_set():
                    request = messages + [{"role": "assistant", "content": "".join(raw)}]
                    rest = continuation_grammar(self.grammar)
                    outcome = await self._stream(turn, request, comfort_grammar(rest) if comfort else rest,
                                                 parser, raw, pause_at_segment=False)
            if outcome == "cancelled" or turn.cancel.is_set():
                return  # whoever cancelled it already sent turn.end
            end = parser.close()
            for seg in end.segments:
                if turn.cancel.is_set():
                    return
                await self._segment(turn, seg)
            if turn.cancel.is_set():
                return
            turn.remember, turn.tools = end.remember, end.tools
            if not end.valid:   # B7: format slips seen in the core; keep the evidence
                log.warning("turn %s reply broke the format (%s): user %r · raw %r", turn.turn_id[:8],
                            ", ".join(sorted(end.issue_codes)), turn.content[:160], "".join(raw)[:800])
            turn.generation_done = True
            turn.status = DONE
            await self._send_end(turn, DONE)
            await self._handle_metadata(turn)
        except LLMError as err:
            if turn.cancel.is_set():
                return
            turn.status = ERROR
            turn.cancel.set()
            if turn.source != "text" and turn in self.turns:
                self.turns.remove(turn)
            await self._emit({"type": "error", "code": "llm_error", "message": str(err),
                              "turn_id": turn.turn_id})
            await self._send_end(turn, ERROR)

    async def _stream(self, turn: Turn, messages: list[dict], grammar: str | None, parser: ReplyParser,
                      raw: list[str], *, pause_at_segment: bool, check_lang: bool = False) -> str:
        """Feed one LLM request into the parser. Returns "done", "cancelled", "paused" (the first
        segment just closed and ``pause_at_segment`` asked to stop there; the request is closed), or
        "wrong_lang" (``check_lang`` and the first segment is in the other language; it was not sent)."""
        stop = asyncio.Event()                  # ends this request: turn cancelled, or the pause
        relay = asyncio.create_task(_relay(turn.cancel, stop))
        stream = self.llm.stream_chat(messages, grammar=grammar, max_tokens=self.max_tokens, cancel=stop)
        try:
            async for chunk in stream:
                for piece in (chunk if pause_at_segment else (chunk,)):  # by character until the pause
                    raw.append(piece)
                    for seg in parser.feed(piece):
                        if turn.cancel.is_set():
                            return "cancelled"
                        if check_lang and not turn.segments and wrong_language(seg.text, turn.lang):
                            stop.set()
                            return "wrong_lang"
                        await self._segment(turn, seg)
                    if pause_at_segment and parser.segment_closed:
                        stop.set()
                        return "paused"
                if turn.cancel.is_set():
                    return "cancelled"
            return "cancelled" if turn.cancel.is_set() else "done"
        finally:
            relay.cancel()
            await stream.aclose()

    async def _segment(self, turn: Turn, seg: Segment) -> None:
        turn.segments.append(seg)
        await self._emit({"type": "reply.segment", "turn_id": turn.turn_id, "seq": seg.seq,
                          "emotion": seg.emotion, "text": seg.text})
        if self._on_segment:
            await self._on_segment(turn, seg)
