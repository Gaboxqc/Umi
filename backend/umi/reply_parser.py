"""Streaming parser for Umi's reply format (docs/CONTRACTS.md v0.4, section 2).

The LLM writes one spoken line of tagged segments, then optional metadata lines:

    [happy]"¡Por fin volviste!" [teasing]"¿Me trajiste algo de comer?"
    #remember: User has a dog named Toby

Feed the token stream in as it arrives. ``feed()`` returns every segment completed by that chunk,
so TTS can start on the first sentence while the rest is still generating. ``close()`` returns the
remaining segments plus the ``#remember`` / ``#tool`` lines.

    parser = ReplyParser()
    async for chunk in llm.stream_chat(...):
        for seg in parser.feed(chunk):
            speak(seg.emotion, seg.text)
    end = parser.close()
    for seg in end.segments:
        speak(seg.emotion, seg.text)
    remember(end.remember)          # only once the turn is protected (turn rule 6)

The parser never raises on bad model output. It follows the contract's fallback rules and records
every deviation in ``issues``, so the persona test can still measure format adherence:

- text outside tags becomes a ``neutral`` segment (split into sentences, so it still streams);
- an unknown or missing emotion becomes ``neutral``;
- an unclosed final quote is closed at end of stream;
- ``<think>...</think>`` blocks are stripped, even when the tags are split across chunks.

Pure standard library, no I/O. Python 3.10+.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

EMOTIONS: tuple[str, ...] = ("neutral", "happy", "excited", "teasing", "affectionate",
                             "flustered", "surprised", "sad", "worried", "annoyed")
DEFAULT_EMOTION = "neutral"
MAX_SEGMENTS = 4
META_KEYS = ("remember", "tool")

# A "[" that hasn't closed after this many characters isn't an emotion tag. The longest emotion is
# 12 characters; the slack allows for stray spaces or a made-up emotion. (Guess, not in the contract.)
MAX_TAG_LEN = 24

# Issue codes. Every one except INFO_CODES means the reply broke the contract.
THINK_BLOCK = "think_block"                # a <think> block was stripped (allowed by the contract)
STRAY_THINK_CLOSE = "stray_think_close"    # a </think> with no opening tag was dropped
UNCLOSED_THINK = "unclosed_think"          # the stream ended inside a <think> block
TEXT_OUTSIDE_TAGS = "text_outside_tags"    # untagged text, spoken as neutral
UNKNOWN_EMOTION = "unknown_emotion"        # [tag] not in EMOTIONS, spoken as neutral
BAD_TAG = "bad_tag"                        # "[" that never became a tag, kept as text
UNQUOTED_TEXT = "unquoted_text"            # [emotion] followed by text without quotes
SPACE_AFTER_TAG = "space_after_tag"        # [emotion] "text"
CURLY_QUOTES = "curly_quotes"              # [emotion]“text”
UNCLOSED_QUOTE = "unclosed_quote"          # a quote closed by newline, "[" or end of stream
FORBIDDEN_CHAR = "forbidden_char"          # "]" inside a quote (dropped)
EMPTY_SEGMENT = "empty_segment"            # [emotion]"" or a tag with no text (skipped)
BAD_SEPARATOR = "bad_separator"            # segments not separated by exactly one space
EXTRA_SPEECH_LINE = "extra_speech_line"    # spoken text on a second line
META_BEFORE_SPEECH = "meta_before_speech"  # a # line before the spoken line
BAD_META = "bad_meta"                      # malformed #remember / #tool line
UNKNOWN_META = "unknown_meta"              # a # line with another key (dropped)
TOO_MANY_SEGMENTS = "too_many_segments"    # more than MAX_SEGMENTS segments (all still spoken)
NO_SEGMENTS = "no_segments"                # nothing to say at all
STRAY_LEAD = "stray_lead"                  # ">", ":", "'", "." or "," in front of the text, or "!"/"?" for "¡"/"¿" (fixed)

INFO_CODES = frozenset({THINK_BLOCK})

_OPEN_QUOTES = {'"': '"', "“": "”"}           # " and “
_SENTENCE_END = re.compile(r"[.!?]+[\"'”»)]*$")  # . ! ? runs, maybe a closing quote
_ELLIPSIS_END = re.compile(r"(\.\.\.|…)[\"'”»)]*$")
_ABBREVIATIONS = {"sr.", "sra.", "srta.", "dr.", "dra.", "mr.", "mrs.", "ms.", "st.", "ud.", "uds."}
_FORBIDDEN = re.compile(r'["\[\]\n]')
_BRACES = re.compile(r"[{}]")     # B7: "{Hola, Gabox! ¿Qué tal estás hoy?}"
# Seen on the PC (B5) with the grammar on: [affectionate]">¡Estaba segura...", [excited]"!Eso es..."
# and [affectionate]".Te vi brillar...". A lone "." or "," before a word goes; "..." stays.
# B7 in the core: ":¡Wow...", "'¡Eso es..." and a reply that was only ":".
_STRAY_LEAD = re.compile(r"^(?:[>|*:;'`´/\\—–+~=_]+\s*|[.,](?=[^\W\d_]))")
# B7: the model sometimes writes "\n" as two characters, or its #remember lines inside the quote.
_LITERAL_ESCAPE = re.compile(r"\\[ntr]")
_INLINE_META = re.compile(r"\s*#\s*(?:remember|tool)\s*:", re.IGNORECASE)
_WRONG_OPENER = re.compile(r"^([!?])(?=\w)")
_META_STRICT = re.compile(r"^#(remember|tool): (.+)$")
_META_LOOSE = re.compile(r"^#\s*([A-Za-z_]+)\s*:\s*(.*)$")


@dataclass(frozen=True)
class Segment:
    """One spoken sentence. ``seq`` counts from 0 within the reply (WebSocket ``seq``)."""

    seq: int
    emotion: str          # always one of EMOTIONS
    text: str
    tag: str | None       # what the model wrote inside [ ], or None for untagged text

    @property
    def tagged(self) -> str:
        """The segment in canonical reply format, for history."""
        return f'[{self.emotion}]"{self.text}"'


@dataclass(frozen=True)
class Issue:
    code: str
    detail: str = ""


@dataclass
class ParseResult:
    """What ``close()`` returns."""

    segments: list[Segment]                 # segments completed by close() itself
    all_segments: list[Segment]             # every segment of the reply, in order
    remember: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        """True when the reply followed the contract exactly (stripped <think> blocks are fine)."""
        return not any(i.code not in INFO_CODES for i in self.issues)

    @property
    def issue_codes(self) -> set[str]:
        return {i.code for i in self.issues}

    def history_text(self, spoken: int | None = None) -> str:
        """Assistant text for history: the first ``spoken`` segments (all by default), tagged,
        without metadata lines (contract section 2 and turn rule 5)."""
        segs = self.all_segments if spoken is None else self.all_segments[:spoken]
        return " ".join(s.tagged for s in segs)


class ThinkStripper:
    """Removes <think>...</think> from a stream, holding back partial tags at chunk ends.

    Also used by the LLM engine (``umi.engines.llm``), which strips thinking defensively before the
    parser sees the text. ``issues`` collects THINK_BLOCK / STRAY_THINK_CLOSE / UNCLOSED_THINK.
    """

    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self, issues: list[Issue] | None = None):
        self._buf = ""
        self._inside = False
        self.issues = issues if issues is not None else []

    def feed(self, chunk: str) -> str:
        self._buf += chunk
        out = []
        while True:
            if self._inside:
                i = self._buf.find(self.CLOSE)
                if i < 0:
                    keep = self._held(self._buf, (self.CLOSE,))
                    self._buf = self._buf[len(self._buf) - keep:]
                    break
                self._buf = self._buf[i + len(self.CLOSE):]
                self._inside = False
                continue
            i_open = self._buf.find(self.OPEN)
            i_close = self._buf.find(self.CLOSE)
            if i_open < 0 and i_close < 0:
                keep = self._held(self._buf, (self.OPEN, self.CLOSE))
                out.append(self._buf[:len(self._buf) - keep])
                self._buf = self._buf[len(self._buf) - keep:]
                break
            if i_close >= 0 and (i_open < 0 or i_close < i_open):
                out.append(self._buf[:i_close])
                self._buf = self._buf[i_close + len(self.CLOSE):]
                self.issues.append(Issue(STRAY_THINK_CLOSE))
                continue
            out.append(self._buf[:i_open])
            self._buf = self._buf[i_open + len(self.OPEN):]
            self._inside = True
            self.issues.append(Issue(THINK_BLOCK))
        return "".join(out)

    def close(self) -> str:
        rest, self._buf = self._buf, ""
        if self._inside:
            self.issues.append(Issue(UNCLOSED_THINK))
            return ""
        return rest

    @staticmethod
    def _held(buf: str, tags: tuple[str, ...]) -> int:
        """Length of the longest suffix of buf that could be the start of one of tags."""
        best = 0
        for tag in tags:
            for n in range(min(len(tag) - 1, len(buf)), 0, -1):
                if buf.endswith(tag[:n]):
                    best = max(best, n)
                    break
        return best


# Parser states
_LINE_START, _SPEECH, _TAG, _AFTER_TAG, _QUOTE, _META = range(6)


class ReplyParser:
    """Incremental parser. One instance per reply; not thread-safe.

    ``split_sentences=True`` (the core, task B7): a segment holding more than one sentence is
    emitted sentence by sentence as consecutive segments with the same emotion, so the voice can
    start on the first sentence before the model has written the rest of the segment (contract
    section 2). A piece needs at least two words, and ellipses and short abbreviations ("Sr.", "Dr.")
    don't end one. Split pieces don't count toward ``MAX_SEGMENTS``."""

    def __init__(self, split_sentences: bool = False) -> None:
        self.split_sentences = split_sentences
        self._splits = 0               # extra segments made by split_sentences
        self._quote_meta = False       # this quote turned into #remember notes: drop the rest
        self.segment_closed = False    # the last character fed closed a quoted segment
        self.issues: list[Issue] = []
        self.segments: list[Segment] = []
        self.remember: list[str] = []
        self.tools: list[str] = []
        self._think = ThinkStripper(self.issues)
        self._state = _LINE_START
        self._buf = ""                 # loose text, tag text, quote text or meta line
        self._loose_emotion: str | None = None   # tag that applies to unquoted loose text
        self._loose_tag: str | None = None
        self._tag_emotion = DEFAULT_EMOTION
        self._tag_raw: str | None = None
        self._close_quote = '"'
        self._speech_line_done = False  # a newline came after the spoken line
        self._line_has_segment = False  # a segment was emitted on the current line
        self._out: list[Segment] = []
        self._closed = False

    # ------------------------------------------------------------------ public

    def feed(self, chunk: str) -> list[Segment]:
        """Add streamed text. Returns the segments this chunk completed (often none)."""
        if self._closed:
            raise RuntimeError("ReplyParser.feed() called after close()")
        self._out = []
        for ch in self._think.feed(chunk):
            self._char(ch)
        return self._out

    def close(self) -> ParseResult:
        """End of stream. Returns the remaining segments, metadata lines and all issues."""
        if self._closed:
            raise RuntimeError("ReplyParser.close() called twice")
        self._out = []
        for ch in self._think.close():
            self._char(ch)
        self._end_of_input()
        self._closed = True
        if not self.segments:
            self._issue(NO_SEGMENTS)
        return ParseResult(segments=self._out, all_segments=list(self.segments),
                           remember=list(self.remember), tools=list(self.tools),
                           issues=list(self.issues))

    # ------------------------------------------------------------------ state machine

    def _char(self, ch: str) -> None:
        self.segment_closed = False
        st = self._state
        if st == _LINE_START:
            if ch in " \t\r\n":
                return
            if ch == "#":
                if not self._speech_line_done:
                    if self.segments:          # "#" right after segments, no newline
                        self._issue(BAD_META, "metadata not on its own line")
                    else:
                        self._issue(META_BEFORE_SPEECH)
                self._state, self._buf = _META, "#"
                return
            if self._speech_line_done:
                self._issue(EXTRA_SPEECH_LINE)
            self._state = _SPEECH
            self._line_has_segment = False
            self._speech(ch)
        elif st == _SPEECH:
            self._speech(ch)
        elif st == _TAG:
            self._tag(ch)
        elif st == _AFTER_TAG:
            self._after_tag(ch)
        elif st == _QUOTE:
            self._quote(ch)
        else:  # _META
            if ch == "\n":
                self._finish_meta()
                self._state = _LINE_START
            else:
                self._buf += ch

    def _speech(self, ch: str) -> None:
        if ch == "[":
            self._flush_loose(before_segment=True)
            self._state, self._buf = _TAG, ""
        elif ch in _OPEN_QUOTES and not self._buf.strip() and self._loose_emotion is None:
            # A quote with no tag in front of it: speak it as neutral.
            self._flush_loose(before_segment=True)
            self._issue(TEXT_OUTSIDE_TAGS, "quoted text without an emotion tag")
            self._open_quote(ch, DEFAULT_EMOTION, None)
        elif ch == "\n":
            self._flush_loose()
            self._end_line()
        elif ch == "#" and not self._buf.strip() and self._line_has_segment:
            # Metadata glued onto the spoken line: [happy]"Hi" #remember: ...
            self._flush_loose()
            self._issue(BAD_META, "metadata not on its own line")
            self._speech_line_done = True
            self._state, self._buf = _META, "#"
        else:
            self._buf += ch
            if ch.isspace():
                self._maybe_split_loose()

    def _tag(self, ch: str) -> None:
        if ch == "]":
            raw = self._buf
            name = raw.strip().lower()
            if name in EMOTIONS:
                self._tag_emotion = name
            else:
                self._issue(UNKNOWN_EMOTION, raw)
                self._tag_emotion = DEFAULT_EMOTION
            self._tag_raw = raw
            self._state, self._buf = _AFTER_TAG, ""
        elif ch in '"\n[' or ch in _OPEN_QUOTES or len(self._buf) >= MAX_TAG_LEN:
            # Not a tag after all: keep "[..." as plain text and look at ch again.
            self._issue(BAD_TAG, "[" + self._buf)
            self._buf = "[" + self._buf
            self._loose_emotion = self._loose_tag = None
            self._state = _SPEECH
            self._speech(ch)
        else:
            self._buf += ch

    def _after_tag(self, ch: str) -> None:
        if ch in _OPEN_QUOTES:
            if self._buf:
                self._issue(SPACE_AFTER_TAG)
            self._open_quote(ch, self._tag_emotion, self._tag_raw)
        elif ch in " \t":
            self._buf += ch
        elif ch == "\n" or ch == "[":
            self._issue(EMPTY_SEGMENT, f"[{self._tag_raw}] with no text")
            self._buf = ""
            self._state = _SPEECH
            self._speech(ch)
        else:
            # [happy]Hello there. -> speak the unquoted text with the tag's emotion.
            self._issue(UNQUOTED_TEXT, f"[{self._tag_raw}]")
            self._loose_emotion, self._loose_tag = self._tag_emotion, self._tag_raw
            self._buf = ""
            self._state = _SPEECH
            self._speech(ch)

    def _open_quote(self, ch: str, emotion: str, tag: str | None) -> None:
        if ch != '"':
            self._issue(CURLY_QUOTES)
        self._close_quote = _OPEN_QUOTES[ch]
        self._quote_meta = False
        self._tag_emotion, self._tag_raw = emotion, tag
        self._state, self._buf = _QUOTE, ""

    def _quote(self, ch: str) -> None:
        if ch == self._close_quote or ch == '"':
            self._emit(self._buf, self._tag_emotion, self._tag_raw)
            self._state, self._buf = _SPEECH, ""
            self.segment_closed = True
        elif ch == "\n":
            self._issue(UNCLOSED_QUOTE, "closed by a newline")
            self._emit(self._buf, self._tag_emotion, self._tag_raw)
            self._buf = ""
            self._end_line()
        elif ch == "[":
            # [happy]"Hi [sad]"bye" -> the model forgot a closing quote.
            self._issue(UNCLOSED_QUOTE, "closed by the next tag")
            self._emit(self._buf, self._tag_emotion, self._tag_raw)
            self._state, self._buf = _TAG, ""
        elif ch == "]":
            self._issue(FORBIDDEN_CHAR, "]")
        else:
            if self.split_sentences and ch.isspace() and self._sentence_done(self._buf):
                if self._emit(self._buf, self._tag_emotion, self._tag_raw):
                    self._splits += 1
                self._buf = ""
                return
            self._buf += ch

    @staticmethod
    def _sentence_done(buf: str) -> bool:
        body = buf.strip()
        if not _SENTENCE_END.search(body) or _ELLIPSIS_END.search(body):
            return False
        words = body.split()
        return len(words) >= 2 and words[-1].lower() not in _ABBREVIATIONS

    def _end_line(self) -> None:
        if self.segments:
            self._speech_line_done = True
        self._loose_emotion = self._loose_tag = None
        self._state = _LINE_START

    def _end_of_input(self) -> None:
        st = self._state
        if st == _TAG:
            self._issue(BAD_TAG, "[" + self._buf)
            self._buf = "[" + self._buf
            self._flush_loose()
        elif st == _AFTER_TAG:
            self._issue(EMPTY_SEGMENT, f"[{self._tag_raw}] with no text")
        elif st == _QUOTE:
            self._issue(UNCLOSED_QUOTE, "closed at end of stream")
            self._emit(self._buf, self._tag_emotion, self._tag_raw)
        elif st == _SPEECH:
            self._flush_loose()
        elif st == _META:
            self._finish_meta()
        self._buf = ""
        self._state = _LINE_START

    # ------------------------------------------------------------------ loose text

    def _maybe_split_loose(self) -> None:
        """Emit loose text sentence by sentence, so an untagged reply still streams."""
        body = self._buf.rstrip()
        if not body.strip() or not _SENTENCE_END.search(body) or _ELLIPSIS_END.search(body):
            return
        self._buf = body
        self._flush_loose()

    def _flush_loose(self, before_segment: bool = False) -> None:
        text, self._buf = self._buf, ""
        if not text.strip():
            if before_segment and self._line_has_segment and text != " ":
                self._issue(BAD_SEPARATOR, repr(text))
            return
        if self._loose_emotion is None:
            self._issue(TEXT_OUTSIDE_TAGS, text.strip()[:60])
            self._emit(text, DEFAULT_EMOTION, None)
        else:
            self._emit(text, self._loose_emotion, self._loose_tag)

    # ------------------------------------------------------------------ output

    def _emit(self, text: str, emotion: str, tag: str | None) -> bool:
        # Loose fallback text can hold characters a segment may not ('"', '[', ']'). Drop them so
        # every segment can be written back into history in valid reply format.
        text = _FORBIDDEN.sub("", text).strip()
        if _BRACES.search(text):
            self._issue(FORBIDDEN_CHAR, "{}")
            text = _BRACES.sub("", text).strip()
        if _LITERAL_ESCAPE.search(text):
            self._issue(FORBIDDEN_CHAR, "literal \\n")
            text = re.sub(r"\s+", " ", _LITERAL_ESCAPE.sub(" ", text)).strip()
        if self._quote_meta and self._state == _QUOTE:
            return False   # the rest of a quote that turned into #remember notes
        if (meta := _INLINE_META.search(text)):
            # Never speak memory notes. They aren't stored either: only proper # lines are.
            self._issue(BAD_META, "metadata inside a segment: " + text[meta.start():][:40])
            text = text[:meta.start()].strip()
            self._quote_meta = self._state == _QUOTE
        fixed = text
        while (stripped := _STRAY_LEAD.sub("", fixed)) != fixed:    # ">." in a row, too
            fixed = stripped
        fixed = _WRONG_OPENER.sub(lambda m: "¡" if m.group(1) == "!" else "¿", fixed)
        if fixed != text:
            self._issue(STRAY_LEAD, text[:20])
            text = fixed
        if not text:
            self._issue(EMPTY_SEGMENT, f"[{tag}]" if tag is not None else "")
            return False
        seg = Segment(seq=len(self.segments), emotion=emotion, text=text, tag=tag)
        self.segments.append(seg)
        self._out.append(seg)
        self._line_has_segment = True
        if len(self.segments) - self._splits == MAX_SEGMENTS + 1:
            self._issue(TOO_MANY_SEGMENTS)
        return True

    def _finish_meta(self) -> None:
        line, self._buf = self._buf.strip(), ""
        m = _META_STRICT.match(line)
        if m:
            key, value = m.group(1), m.group(2).strip()
        else:
            loose = _META_LOOSE.match(line)
            if not loose:
                self._issue(BAD_META, line[:60])
                return
            key, value = loose.group(1).lower(), loose.group(2).strip()
            if key not in META_KEYS:
                self._issue(UNKNOWN_META, line[:60])
                return
            if not value:
                self._issue(BAD_META, line[:60])
                return
            self._issue(BAD_META, line[:60])
        (self.remember if key == "remember" else self.tools).append(value)

    def _issue(self, code: str, detail: str = "") -> None:
        self.issues.append(Issue(code, detail))


def parse_reply(text: str) -> ParseResult:
    """Parse a complete reply in one go (tests, the persona harness, logs)."""
    parser = ReplyParser()
    parser.feed(text)
    return parser.close()
