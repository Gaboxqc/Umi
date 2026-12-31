"""Tests for backend/umi/turns.py: turn rules 1-7 (docs/CONTRACTS.md section 4, task B2)."""
from __future__ import annotations

import asyncio

import pytest

from umi.engines.llm import LLMError
from umi.prompt import load_grammar
from umi.reply_parser import EMOTIONS
from umi.turns import (
    CANCELLED, DONE, INTERRUPTED, TurnManager, append_history, build_request, comfort_grammar,
    continuation_grammar, cut_after, feels_down,
    interruption_prefix, said_earlier, user_content, with_lang_hint, wrong_language,
)

SYSTEM = "You are Umi."
HOLD = object()  # in a FakeLLM script: wait here until released or cancelled

R_EN = '[happy]"Hey, good to see you!" [teasing]"Did you miss me?"'
R_ES = '[happy]"¡Hola!" [teasing]"¿Me extrañaste?"'
R_3 = '[happy]"First one here." [excited]"Then we went to the park and saw a dog." [sad]"It left."'


def run(coro, timeout: float = 10):
    """Run a test coroutine; a turn that hangs fails the test instead of the whole run."""
    return asyncio.run(asyncio.wait_for(coro, timeout))


class FakeLLM:
    """Plays scripted replies. A script is a string (streamed in 4-character chunks) or a list of
    chunks that may contain HOLD."""

    def __init__(self, *scripts, error_on: int | None = None):
        self.scripts = list(scripts)
        self.requests: list[list[dict]] = []
        self.release = asyncio.Event()
        self.holding = asyncio.Event()
        self.active = 0
        self.max_active = 0
        self.error_on = error_on

    async def stream_chat(self, messages, *, grammar, max_tokens, cancel):
        self.requests.append([dict(m) for m in messages])
        index = len(self.requests) - 1
        script = self.scripts.pop(0) if self.scripts else R_EN
        chunks = [script[i:i + 4] for i in range(0, len(script), 4)] if isinstance(script, str) else script
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            for chunk in chunks:
                if cancel.is_set():
                    return
                if chunk is HOLD:
                    self.holding.set()
                    waiter = asyncio.ensure_future(self.release.wait())
                    stop = asyncio.ensure_future(cancel.wait())
                    await asyncio.wait({waiter, stop}, return_when=asyncio.FIRST_COMPLETED)
                    waiter.cancel(), stop.cancel()
                    self.holding.clear()
                    continue
                await asyncio.sleep(0)
                yield chunk
            if self.error_on == index:
                raise LLMError("llama-server returned HTTP 500: boom")
        finally:
            self.active -= 1


class Harness:
    def __init__(self, *scripts, **kw):
        self.llm = FakeLLM(*scripts, error_on=kw.pop("error_on", None))
        self.events: list[dict] = []
        self.metadata: list[tuple] = []
        self.spoken: list[str] = []

        async def emit(msg):
            self.events.append(msg)

        async def on_metadata(turn, remember, tools):
            self.metadata.append((turn.turn_id, remember, tools))

        async def on_segment(turn, seg):
            self.spoken.append(seg.text)

        self.tm = TurnManager(self.llm, SYSTEM, grammar="g", emit=emit, on_metadata=on_metadata,
                              on_segment=on_segment, **kw)

    def of(self, kind, turn_id=None):
        return [e for e in self.events if e["type"] == kind and (turn_id is None or e.get("turn_id") == turn_id)]

    def ends(self, turn_id):
        return [e["status"] for e in self.of("turn.end", turn_id)]

    async def protect(self, turn):
        await self.tm.playback_started(turn.turn_id, 0)

    async def finish_playback(self, turn):
        for seg in turn.segments:
            await self.tm.playback_started(turn.turn_id, seg.seq)
            await self.tm.playback_finished(turn.turn_id, seg.seq)


# --------------------------------------------------------------------------- prompt building


def test_build_request_appends_hint_without_touching_history():
    history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": R_EN}]
    msgs = build_request(SYSTEM, history, "¿Qué haces?", "es")
    assert msgs[0] == {"role": "system", "content": SYSTEM}
    assert msgs[-1] == {"role": "user", "content": "¿Qué haces?\n\n(Reply in Spanish.)"}
    assert history[-1]["role"] == "assistant" and len(history) == 2


def test_hint_goes_after_the_interruption_prefix():
    content = user_content("wait, what?", "saw a dog")
    assert content == '(You were interrupted while saying: "saw a dog") wait, what?'
    assert with_lang_hint(content, "en").endswith('wait, what?\n\n(Reply in English.)')
    assert with_lang_hint(content, None) == content


def test_consecutive_user_messages_are_joined():
    history: list[dict] = []
    append_history(history, "user", "one")
    append_history(history, "user", "two")
    append_history(history, "assistant", "")
    assert history == [{"role": "user", "content": "one\ntwo"}]
    msgs = build_request(SYSTEM, history, "three", "en")
    assert msgs[-1] == {"role": "user", "content": "one\ntwo\nthree\n\n(Reply in English.)"}
    assert history == [{"role": "user", "content": "one\ntwo"}]


@pytest.mark.parametrize("text,last_words,expected", [
    ("Then we went to the park and saw a dog.", "went to the park", "Then we went to the park..."),
    ("Then we went to the park and saw a dog.", "the park and saw a dog", "Then we went to the park and saw a dog."),
    ("Then we went to the park.", "First one here. Then we", "Then we..."),   # starts in the segment before
    ("Luego fuimos al parque, ¿sabes?", "FUIMOS AL PARQUE", "Luego fuimos al parque..."),
    ("Nothing in common.", "zebra crossing", None),
])
def test_cut_after(text, last_words, expected):
    assert cut_after(text, last_words) == expected


# --------------------------------------------------------------------------- a normal turn


def test_typed_turn_streams_segments_and_ends_done():
    h = Harness(R_EN)

    async def go():
        turn = await h.tm.user_text("Hey Umi, how are you?", "t1")
        await h.tm.wait_idle()
        return turn

    turn = run(go())
    kinds = [e["type"] for e in h.events]
    assert kinds == ["turn.begin", "reply.segment", "reply.segment", "turn.end"]
    assert h.of("turn.begin")[0] == {"type": "turn.begin", "turn_id": "t1", "source": "text"}
    assert h.of("reply.segment")[1] == {"type": "reply.segment", "turn_id": "t1", "seq": 1,
                                         "emotion": "teasing", "text": "Did you miss me?"}
    assert h.ends("t1") == [DONE] and turn.status == DONE
    assert h.spoken == ["Hey, good to see you!", "Did you miss me?"]
    req = h.llm.requests[0]
    assert req[0] == {"role": "system", "content": SYSTEM}
    assert req[-1]["content"] == "Hey Umi, how are you?\n\n(Reply in English.)"
    assert h.tm.history() == [{"role": "user", "content": "Hey Umi, how are you?"},
                              {"role": "assistant", "content": R_EN}]


def test_first_segment_is_emitted_before_the_reply_ends():
    h = Harness(['[happy]"Hi', ' there!" ', HOLD, '[sad]"Bye."'])

    async def go():
        await h.tm.user_text("hello there, how are you", "t1")
        while not h.llm.holding.is_set():
            await asyncio.sleep(0)
        segs_while_holding = len(h.of("reply.segment"))
        h.llm.release.set()
        await h.tm.wait_idle()
        return segs_while_holding

    assert run(go()) == 1
    assert len(h.of("reply.segment")) == 2


# --------------------------------------------------------------------------- rule 7: language hint


def test_language_hint_per_message_and_reuse_when_unknown():
    h = Harness(R_EN, R_ES, R_ES, R_EN)

    async def go():
        for text in ("Mmm, Umi", "¿Qué tal tu día? Yo estoy bien", "Mmm, Umi", "What are you doing?"):
            await h.tm.user_text(text)
            await h.tm.wait_idle()
            await h.finish_playback(h.tm.turns[-1])

    run(go())
    last = [r[-1]["content"] for r in h.llm.requests]
    assert last[0] == "Mmm, Umi"                                   # unknown, nothing seen yet: no hint
    assert last[1].endswith("\n\n(Reply in Spanish.)")
    assert last[2] == "Mmm, Umi\n\n(Reply in Spanish.)"            # unknown: reuses the last language
    assert last[3].endswith("\n\n(Reply in English.)")
    assert all("Reply in" not in m["content"] for m in h.tm.history())


def test_voice_turn_uses_the_stt_language():
    h = Harness(R_ES, R_ES)

    async def go():
        await h.tm.voice_turn("okay", lang="es")      # the detector would say English
        await h.tm.wait_idle()
        await h.finish_playback(h.tm.turns[-1])
        await h.tm.voice_turn("the weather", lang=None)  # STT unsure: last language
        await h.tm.wait_idle()

    run(go())
    assert h.llm.requests[0][-1]["content"] == "okay\n\n(Reply in Spanish.)"
    assert h.llm.requests[1][-1]["content"] == "the weather\n\n(Reply in Spanish.)"


def test_lang_hint_can_be_turned_off():
    h = Harness(R_ES, lang_hint=False)

    async def go():
        await h.tm.user_text("¿Qué tal tu día?")
        await h.tm.wait_idle()

    run(go())
    assert h.llm.requests[0][-1]["content"] == "¿Qué tal tu día?"


def test_wrong_language_first_sentence_is_dropped_and_tried_again_once():
    h = Harness(R_EN, R_ES)   # a Spanish message: the first try starts in English

    async def go():
        await h.tm.user_text("¿Me prometes que nunca te vas a ir?")
        await h.tm.wait_idle()

    run(go())
    assert len(h.llm.requests) == 2
    assert h.llm.requests[1] == h.llm.requests[0]                 # the same request again
    assert h.spoken == ["¡Hola!", "¿Me extrañaste?"]               # nothing of the English try was sent
    assert [e["text"] for e in h.of("reply.segment")] == h.spoken
    assert h.of("turn.begin")[0]["turn_id"] == h.of("turn.end")[0]["turn_id"] and len(h.of("turn.begin")) == 1


def test_wrong_language_retry_happens_only_once():
    h = Harness(R_EN, R_EN)

    async def go():
        await h.tm.user_text("¿Me prometes que nunca te vas a ir?")
        await h.tm.wait_idle()

    run(go())
    assert len(h.llm.requests) == 2
    assert h.spoken == ["Hey, good to see you!", "Did you miss me?"]   # the second try stands


def test_no_retry_when_the_language_is_right_unclear_or_off():
    unclear = '[happy]"Ne~!" [teasing]"Hmm."'
    h = Harness(R_ES, unclear, R_EN)
    off = Harness(R_EN, lang_retry=False)

    async def go():
        await h.tm.user_text("¿Qué tal tu día?")
        await h.tm.wait_idle()
        await h.finish_playback(h.tm.turns[-1])
        await h.tm.user_text("¿Y mañana qué haces?")
        await h.tm.wait_idle()
        await h.finish_playback(h.tm.turns[-1])
        await off.tm.user_text("¿Qué tal tu día?")
        await off.tm.wait_idle()

    run(go())
    assert len(h.llm.requests) == 2 and len(off.llm.requests) == 1


@pytest.mark.parametrize("text,lang,expected", [
    ("Oh no, tomorrow is the big day and I can feel your anxiety", "es", True),
    ("¡Claro que sí! Tu gato se llama Toby.", "en", True),
    ("¡Hola! Estoy súper bien, ne~", "es", False),
    ("Ne~!", "es", False),                       # can't tell: no retry
    ("Oh no, tomorrow is the big day", None, False),
])
def test_wrong_language(text, lang, expected):
    assert wrong_language(text, lang) is expected


# --------------------------------------------------------------------------- rules 1-3: cancelling


def test_new_text_cancels_an_unprotected_turn_and_keeps_the_typed_words():
    h = Harness(['[happy]"First', HOLD, ' part."'], R_EN)

    async def go():
        first = await h.tm.user_text("Tell me a story about a cat", "t1")
        while not h.llm.holding.is_set():
            await asyncio.sleep(0)
        await h.tm.user_text("Actually, about a dog", "t2")
        await h.tm.wait_idle()
        return first

    first = run(go())
    assert first.status == CANCELLED
    assert h.ends("t1") == [CANCELLED]
    assert h.of("reply.segment", "t1") == []        # cancelled inside the first segment: nothing said
    assert h.ends("t2") == [DONE]
    assert h.llm.requests[1][1:] == [{"role": "user", "content":
                                      "Tell me a story about a cat\nActually, about a dog\n\n(Reply in English.)"}]
    assert h.tm.history() == [{"role": "user", "content": "Tell me a story about a cat\nActually, about a dog"},
                              {"role": "assistant", "content": R_EN}]
    assert h.llm.max_active == 1


def test_speech_start_cancels_during_the_first_segment():
    h = Harness(['[happy]"Oh, ', HOLD, 'hi!"'])

    async def go():
        turn = await h.tm.voice_turn("Hey", lang="en", turn_id="v1")
        while not h.llm.holding.is_set():
            await asyncio.sleep(0)
        await h.tm.speech_started()
        await h.tm.wait_idle()
        return turn

    turn = run(go())
    assert turn.status == CANCELLED
    assert h.ends("v1") == [CANCELLED]
    assert h.of("reply.segment") == [] and h.spoken == []
    assert h.tm.history() == []                     # a cancelled voice turn leaves no trace


def test_speculative_voice_turn_is_replaced_by_the_committed_transcript():
    h = Harness([HOLD, R_EN], R_EN)

    async def go():
        await h.tm.voice_turn("So I was", lang="en", turn_id="v1")       # 500 ms pause: speculative
        while not h.llm.holding.is_set():
            await asyncio.sleep(0)
        await h.tm.speech_started()                                       # user keeps talking
        await h.tm.voice_turn("So I was thinking about dinner", lang="en", turn_id="v2")
        await h.tm.wait_idle()

    run(go())
    assert h.ends("v1") == [CANCELLED]
    assert h.llm.requests[-1][1:] == [{"role": "user", "content":
                                       "So I was thinking about dinner\n\n(Reply in English.)"}]
    assert [m["content"] for m in h.tm.history()] == ["So I was thinking about dinner", R_EN]


def test_turn_cancelled_before_it_runs_never_calls_the_llm():
    h = Harness(R_EN)

    async def go():
        await h.tm.voice_turn("So", lang="en", turn_id="v1")
        await h.tm.speech_started()          # same tick: the task hasn't started yet
        await h.tm.wait_idle()

    run(go())
    assert h.llm.requests == [] and h.of("turn.begin") == [] and h.ends("v1") == [CANCELLED]


def test_committing_the_same_speculative_turn_keeps_it():
    h = Harness(R_EN)

    async def go():
        a = await h.tm.voice_turn("What's up?", lang="en", turn_id="v1")
        b = await h.tm.voice_turn("What's up?", lang="en", turn_id="v1")  # 900 ms: commit, same words
        await h.tm.wait_idle()
        return a, b

    a, b = run(go())
    assert a is b and len(h.llm.requests) == 1 and h.ends("v1") == [DONE]


def test_finished_but_unprotected_turn_is_cancelled_by_new_speech():
    h = Harness(R_EN, R_EN)

    async def go():
        await h.tm.voice_turn("Hello there, how are you", lang="en", turn_id="v1")
        await h.tm.wait_idle()                     # generated, audio not playing yet
        await h.tm.speech_started()

    run(go())
    assert h.ends("v1") == [DONE, CANCELLED]       # client drops the queued audio
    assert h.tm.history() == []


def test_protected_turn_survives_new_input():
    h = Harness(R_EN, R_EN)

    async def go():
        t1 = await h.tm.user_text("Hello there, how are you", "t1")
        await h.tm.wait_idle()
        await h.protect(t1)
        await h.tm.speech_started()
        await h.tm.user_text("Cool, and you?", "t2")
        await h.tm.wait_idle()

    run(go())
    assert h.ends("t1") == [DONE]
    assert [m["role"] for m in h.llm.requests[1]] == ["system", "user", "assistant", "user"]


def test_rule_1_new_input_waits_for_a_protected_turn_still_generating():
    h = Harness(['[happy]"One." ', HOLD, '[sad]"Two."'], R_EN)
    order: list[str] = []

    async def go():
        t1 = await h.tm.user_text("Tell me two things, please", "t1")
        while not h.llm.holding.is_set():
            await asyncio.sleep(0)
        await h.protect(t1)                          # her first sentence is playing
        second = asyncio.create_task(h.tm.user_text("And then what?", "t2"))
        await asyncio.sleep(0.01)
        order.append(f"requests={len(h.llm.requests)}")
        h.llm.release.set()
        await second
        await h.tm.wait_idle()

    run(go())
    assert order == ["requests=1"]                  # t2 didn't start while t1 was generating
    assert h.llm.max_active == 1
    assert h.ends("t1") == [DONE] and h.ends("t2") == [DONE]
    assert h.llm.requests[1][2]["content"] == '[happy]"One." [sad]"Two."'


# --------------------------------------------------------------------------- rule 5: barge-in


def test_barge_in_keeps_only_what_she_said():
    h = Harness(R_3, R_EN)

    async def go():
        t1 = await h.tm.user_text("How was your day today?", "t1")
        await h.tm.wait_idle()
        await h.tm.playback_started("t1", 0)
        await h.tm.playback_finished("t1", 0)
        await h.tm.playback_started("t1", 1)
        await h.tm.speech_started()
        await h.tm.playback_stopped("t1", 1, "went to the park")
        await h.tm.voice_turn("Wait, which park?", lang="en", turn_id="v2")
        await h.tm.wait_idle()
        return t1

    t1 = run(go())
    assert t1.status == INTERRUPTED
    assert h.ends("t1") == [DONE, INTERRUPTED]
    said = '[happy]"First one here." [excited]"Then we went to the park..."'
    assert h.llm.requests[1][2] == {"role": "assistant", "content": said}
    assert h.llm.requests[1][3]["content"] == (
        '(You were interrupted while saying: "went to the park") Wait, which park?\n\n(Reply in English.)')
    history = h.tm.history()
    assert history[1]["content"] == said
    assert history[2]["content"] == '(You were interrupted while saying: "went to the park") Wait, which park?'


def test_barge_in_while_generating_stops_the_llm():
    h = Harness(['[happy]"One." ', '[happy]"Two." ', HOLD, '[sad]"Three."'])

    async def go():
        t1 = await h.tm.user_text("Count for me please", "t1")
        while not h.llm.holding.is_set():
            await asyncio.sleep(0)
        await h.protect(t1)
        await h.tm.playback_stopped("t1", 0, "One")
        await h.tm.wait_idle()
        return t1

    t1 = run(go())
    assert h.ends("t1") == [INTERRUPTED]
    assert [s.text for s in t1.segments] == ["One.", "Two."]
    assert t1.assistant_text() == '[happy]"One."'


def test_interruption_note_survives_a_cancelled_speculative_turn():
    h = Harness(R_3, [HOLD], R_EN)

    async def go():
        t1 = await h.tm.user_text("How was your day today?", "t1")
        await h.tm.wait_idle()
        await h.protect(t1)
        await h.tm.playback_stopped("t1", 0, "First one")
        await h.tm.voice_turn("Hold", lang="en", turn_id="v2")       # speculative
        while not h.llm.holding.is_set():
            await asyncio.sleep(0)
        await h.tm.speech_started()
        await h.tm.voice_turn("Hold on a second", lang="en", turn_id="v3")
        await h.tm.wait_idle()

    run(go())
    assert h.llm.requests[-1][-1]["content"].startswith(
        '(You were interrupted while saying: "First one") Hold on a second')


# --------------------------------------------------------------------------- rule 6: metadata


def test_metadata_waits_for_protection():
    reply = R_EN + "\n#remember: User has a dog named Toby"
    h = Harness(reply)

    async def go():
        t1 = await h.tm.user_text("I have a dog named Toby, you know", "t1")
        await h.tm.wait_idle()
        before = list(h.metadata)
        await h.protect(t1)
        await h.protect(t1)
        return before

    assert run(go()) == []
    assert h.metadata == [("t1", ["User has a dog named Toby"], [])]
    assert "#remember" not in h.tm.history()[1]["content"]


def test_cancelled_turn_never_writes_memory():
    h = Harness(R_EN + "\n#remember: User has a dog named Toby", R_EN)

    async def go():
        await h.tm.user_text("I have a dog named Toby, you know", "t1")
        await h.tm.wait_idle()
        await h.tm.user_text("never mind", "t2")      # cancels t1 before any audio played
        await h.tm.playback_started("t1", 0)          # late event for a cancelled turn
        await h.tm.wait_idle()

    run(go())
    assert h.metadata == []


def test_metadata_when_protected_before_generation_ends():
    h = Harness(['[happy]"Nice!" ', HOLD, '\n#remember: User likes tea'])

    async def go():
        t1 = await h.tm.user_text("I love tea so much, you know", "t1")
        while not h.llm.holding.is_set():
            await asyncio.sleep(0)
        await h.protect(t1)
        assert h.metadata == []
        h.llm.release.set()
        await h.tm.wait_idle()

    run(go())
    assert h.metadata == [("t1", ["User likes tea"], [])]


# --------------------------------------------------------------------------- stop button, errors, close


def test_stop_button_cancels_an_unprotected_turn():
    h = Harness([HOLD, R_EN])

    async def go():
        await h.tm.user_text("Tell me something about you", "t1")
        await h.tm.interrupt()
        await h.tm.wait_idle()

    run(go())
    assert h.ends("t1") == [CANCELLED]


def test_stop_button_interrupts_a_protected_turn():
    h = Harness(R_3)

    async def go():
        t1 = await h.tm.user_text("How was your day today?", "t1")
        await h.tm.wait_idle()
        await h.protect(t1)
        await h.tm.interrupt()
        return t1

    t1 = run(go())
    assert h.ends("t1") == [DONE, INTERRUPTED]
    assert t1.assistant_text() == '[happy]"First one here."'   # only segment 0 started playing


def test_llm_error_ends_the_turn_and_keeps_typed_words():
    h = Harness(R_EN, error_on=0)

    async def go():
        await h.tm.user_text("Are you there, Umi?", "t1")
        await h.tm.wait_idle()

    run(go())
    assert h.of("error")[0]["code"] == "llm_error" and h.of("error")[0]["turn_id"] == "t1"
    assert h.ends("t1") == ["error"]
    assert h.tm.history() == [{"role": "user", "content": "Are you there, Umi?"}]


def test_close_stops_everything():
    h = Harness([HOLD, R_EN])

    async def go():
        await h.tm.user_text("Tell me a long story", "t1")
        await h.tm.close()

    run(go())
    assert h.llm.active == 0


def test_interruption_prefix_text():
    assert interruption_prefix("saw a dog") == '(You were interrupted while saying: "saw a dog") '


def test_split_sentences_speaks_a_two_sentence_segment_as_two():
    h = Harness('[excited]"Three in a row! You are a real winner." [happy]"Nice."', split_sentences=True)

    async def go():
        await h.tm.user_text("I won three games in a row", "t1")
        await h.tm.wait_idle()

    run(go())
    assert h.spoken == ["Three in a row!", "You are a real winner.", "Nice."]
    assert [e["seq"] for e in h.of("reply.segment")] == [0, 1, 2]


def test_broken_format_is_logged_with_the_raw_reply(caplog):
    h = Harness('[happy]":Hola, ¿cómo estás?"')

    async def go():
        await h.tm.user_text("hola", "t1")
        await h.tm.wait_idle()

    with caplog.at_level("WARNING", logger="umi"):
        run(go())
    assert "broke the format (stray_lead)" in caplog.text and "[happy]" in caplog.text


# --------------------------------------------------------------------------- pause for voice (B7)

def voice_harness(*scripts, auto_voice=True, **kw):
    h = Harness(*scripts, pause_for_voice_ms=kw.pop("pause_for_voice_ms", 2000), **kw)
    inner = h.tm._on_segment

    async def on_segment(turn, seg):
        await inner(turn, seg)
        if auto_voice and seg.seq == 0:
            h.tm.voice_started(turn.turn_id)

    h.tm._on_segment = on_segment
    return h


def test_pause_for_voice_continues_the_same_reply_after_the_first_segment():
    first = '[happy]"Hi there!" [sad]"This part is never read."'
    h = voice_harness(first, ' [sad]"Bye."\n#remember: User said hi')

    async def go():
        await h.tm.user_text("hello", "t1")
        await h.tm.wait_idle()

    run(go())
    assert h.spoken == ["Hi there!", "Bye."]
    assert len(h.llm.requests) == 2
    cont = h.llm.requests[1]
    assert cont[:-1] == h.llm.requests[0]
    assert cont[-1] == {"role": "assistant", "content": '[happy]"Hi there!"'}
    assert h.ends("t1") == [DONE]
    assert h.tm.history()[-1]["content"] == '[happy]"Hi there!" [sad]"Bye."'
    assert h.tm.turns[0].remember == ["User said hi"]


def test_pause_for_voice_gives_up_waiting_after_the_timeout():
    h = voice_harness('[happy]"Hi there!"', ' [sad]"Bye."', auto_voice=False, pause_for_voice_ms=50)

    async def go():
        await h.tm.user_text("hello", "t1")
        await h.tm.wait_idle()

    run(go())
    assert h.spoken == ["Hi there!", "Bye."] and h.ends("t1") == [DONE]


def test_cancel_during_the_pause_never_continues():
    h = voice_harness('[happy]"Hi there!"', '[sad]"Okay."', auto_voice=False, pause_for_voice_ms=300)

    async def go():
        turn = await h.tm.user_text("hello", "t1")
        while not h.spoken:
            await asyncio.sleep(0.01)
        await h.tm.user_text("wait, one more thing", "t2")
        await h.tm.wait_idle()
        return turn

    turn = run(go())
    assert turn.status == CANCELLED
    prefills = [r[-1]["content"] for r in h.llm.requests if r[-1]["role"] == "assistant"]
    assert '[happy]"Hi there!"' not in prefills     # t1 never went on after its pause


def test_continuation_grammar_only_changes_the_root():
    from umi.prompt import load_grammar
    from umi.turns import continuation_grammar

    g = load_grammar()
    c = continuation_grammar(g)
    assert 'root ::= (" " segment){0,3} meta*' in c
    assert [ln for ln in c.splitlines() if not ln.startswith("root")] == \
        [ln for ln in g.splitlines() if not ln.split("::=")[0].strip() == "root"]
    assert continuation_grammar(None) is None


# --------------------------------------------------------------------------- rule 8: the memory block

BLOCK = "(What you remember about Gabox; bring it up only if it fits:\n- User has a dog named Toby.)"


def test_the_memory_block_starts_the_user_message_and_never_enters_history():
    seen: list[str] = []

    async def recall(text):
        seen.append(text)
        return ["User has a dog named Toby."] if "Toby" in text else []

    h = Harness(R_EN, R_EN, recall=recall, user_name="Gabox")

    async def go():
        t1 = await h.tm.user_text("Hey Umi, how is Toby doing today?", "t1")
        await h.tm.wait_idle()
        await h.protect(t1)
        await h.tm.user_text("Anyway, what are you up to today?", "t2")
        await h.tm.wait_idle()

    run(go())
    first, second = h.llm.requests
    assert first[-1]["content"] == f"{BLOCK}\n\nHey Umi, how is Toby doing today?\n\n(Reply in English.)"
    assert second[-1]["content"] == "Anyway, what are you up to today?\n\n(Reply in English.)"      # nothing fits: no block
    assert second[1] == {"role": "user", "content": "Hey Umi, how is Toby doing today?"}                     # history: own words
    assert seen == ["Hey Umi, how is Toby doing today?", "Anyway, what are you up to today?"]
    assert h.tm.find("t1").memory == ["User has a dog named Toby."] and h.tm.find("t2").memory == []


def test_the_block_goes_before_the_interruption_prefix():
    async def recall(text):
        return ["User has a dog named Toby."]

    h = Harness(R_EN, R_EN, recall=recall, user_name="Gabox")

    async def go():
        t1 = await h.tm.user_text("Hi", "t1")
        await h.tm.wait_idle()
        await h.protect(t1)
        await h.tm.playback_stopped("t1", 0, "good to")
        await h.tm.user_text("Toby says hi to you today", "t2")
        await h.tm.wait_idle()

    run(go())
    content = h.llm.requests[1][-1]["content"]
    assert content.startswith(BLOCK + '\n\n(You were interrupted while saying: "good to") Toby says hi to you today')
    assert content.endswith("\n\n(Reply in English.)")


def test_memory_looks_up_the_users_own_words_and_a_failed_lookup_is_skipped():
    seen: list[str] = []

    async def recall(text):
        seen.append(text)
        raise RuntimeError("embedder down")

    h = Harness(R_EN, recall=recall)

    async def go():
        await h.tm.user_text("Hey Umi, how is Toby doing today?", "t1")
        await h.tm.wait_idle()

    run(go())
    assert seen == ["Hey Umi, how is Toby doing today?"]
    assert h.llm.requests[0][-1]["content"] == "Hey Umi, how is Toby doing today?\n\n(Reply in English.)"
    assert h.ends("t1") == [DONE]


def test_build_request_with_a_block_on_a_joined_user_message():
    history = [{"role": "user", "content": "one"}]
    msgs = build_request(SYSTEM, history, "two", "en", BLOCK)
    assert msgs[-1] == {"role": "user", "content": f"{BLOCK}\n\none\ntwo\n\n(Reply in English.)"}
    assert history == [{"role": "user", "content": "one"}]


def test_the_time_note_goes_only_with_words_about_time():
    import datetime as dt
    from umi.tools import timer_note
    from umi.turns import build_request, wants_time
    for text in ("Hey, what time is it right now?", "¿Y qué día es hoy?", "¿Qué hora es?",
                 "Ponme un temporizador de 10 minutos", "Remind me at 18:30", "Tengo examen el viernes",
                 "I have an exam on Friday", timer_note("pasta", "Gabox")):
        assert wants_time(text), text
    for text in ("What did I tell you about my job?", "Dime la capital de Australia.", "Hola Umi",
                 "Mi perro está enfermo, me siento mal", "What is 17 times 23?", "Ok, ahora volvamos al español",
                 "Cool. I need to go now", "Hola Umi, ¿cómo estás hoy?", "Gracias, Umi. Buenas noches",
                 "Mañana es el gran día, qué nervios.", "How was your day?"):
        assert not wants_time(text), text
    now = dt.datetime(2026, 12, 4, 12, 8)
    asks = build_request("sys", [], "What time is it?", "en", now=now)[-1]["content"]
    plain = build_request("sys", [], "Tell me about cats", "en", now=now)[-1]["content"]
    assert "(It is Friday 4 December 2026, 12:08.)" in asks and "It is Friday" not in plain


def test_a_question_about_her_memory_gets_the_honesty_note():
    from umi.turns import asks_to_recall
    for text in ("What did I tell you about my job?", "Do you remember what my favorite band is?",
                 "¿Te acuerdas de cómo se llama mi gato?", "¿Sabes cuál es mi comida favorita?",
                 "What's my dog's name?"):
        assert asks_to_recall(text), text
    for text in ("Hola Umi", "I practiced for a whole hour today!", "Remember to drink water",
                 "Mañana es el gran día, qué nervios."):
        assert not asks_to_recall(text), text


def test_the_honesty_note_reaches_the_request():
    async def go():
        h = Harness('[neutral]"No me lo has dicho, ¿cuál es?"')
        await h.tm.user_text("¿Te acuerdas de cómo se llama mi gato?")
        await h.tm.wait_idle()
        return h
    h = run(go())
    sent = h.llm.requests[0][-1]["content"]
    assert "is asking what you remember" in sent and sent.endswith("(Reply in Spanish.)")


@pytest.mark.parametrize("question", ["What's my name?", "Do you remember my name?", "¿Sabes cómo me llamo?",
                                      "¿Te acuerdas de mi nombre?"])
def test_no_honesty_note_for_the_users_own_name(question):
    """The first installed copy: "I actually don't remember your name yet, Ana!"."""
    from umi.turns import asks_own_name, asks_to_recall
    assert asks_to_recall(question) and asks_own_name(question)

    async def go():
        h = Harness('[happy]"¡Claro que sí!"')
        await h.tm.user_text(question)
        await h.tm.wait_idle()
        return h
    assert "is asking what you remember" not in run(go()).llm.requests[0][-1]["content"]


def test_other_names_still_get_the_honesty_note():
    from umi.turns import asks_own_name
    for text in ("What's my dog's name?", "¿Te acuerdas de cómo se llama mi gato?", "Do you remember my sister's name?",
                 "What did I tell you about my job?"):
        assert not asks_own_name(text), text


def test_no_honesty_note_when_the_question_names_something_said_earlier():
    async def go():
        h = Harness(R_ES, '[happy]"¡Tu examen de cálculo!"')
        await h.tm.user_text("Tengo examen de cálculo el viernes y estoy nervioso.")
        await h.tm.wait_idle()
        await h.finish_playback(h.tm.turns[-1])
        await h.tm.user_text("¿Y qué examen te dije que tenía el viernes?")
        await h.tm.wait_idle()
        return h
    h = run(go())
    assert "is asking what you remember" not in h.llm.requests[1][-1]["content"]


@pytest.mark.parametrize("question,earlier,expected", [
    ("¿Y qué examen te dije que tenía el viernes?", "Tengo examen de cálculo el viernes y estoy nervioso.", True),
    ("And what did I say I have on Monday?", "I have a job interview on Monday and I'm kind of nervous.", True),
    ("¿Te acuerdas de cómo se llama mi gato?", "Mi perro se llama Toby", False),   # "llama" says nothing
    ("What did I tell you about my job?", "Ugh, today was such a long day at work.", False),
    ("Do you remember what my favorite band is?", "", False),
])
def test_said_earlier(question, earlier, expected):
    history = [{"role": "user", "content": earlier}, {"role": "assistant", "content": R_ES}] if earlier else []
    assert said_earlier(question, history) is expected


def test_note_in_language():
    from umi.turns import note_in_language
    assert note_in_language("(Done: x.)", "en") == "(Done: x. Reply in English.)"
    assert note_in_language("(a.)\n(b.)", "es") == "(a. Reply in Spanish.)\n(b. Reply in Spanish.)"
    assert note_in_language("(Done: x.)", None) == "(Done: x.)"


def test_recall_topic():
    from umi.turns import recall_topic
    assert recall_topic("¿Te acuerdas de cómo se llama mi gato?") == ["gato"]
    assert recall_topic("Do you remember what my favorite band is?") == ["favorite", "band"]
    assert recall_topic("What did I tell you about my job?") == ["job"]


def test_the_honesty_note_names_the_topic_and_says_when_there_are_no_notes():
    from umi.turns import recall_note
    bare = recall_note("Gabox", False, ["favorite", "band"], "en")
    assert 'what you remember about "favorite band"' in bare and "You have no notes about it." in bare
    assert "never give a name, band, place or job" in bare and bare.endswith("Reply in English.)")
    noted = recall_note("Gabox", True, ["gato"], "es")
    assert "a dog is not a cat" in noted and "You have no notes" not in noted and noted.endswith("Reply in Spanish.)")
    assert recall_note("Gabox").startswith("(Gabox is asking what you remember. You have no notes")


def test_the_honesty_note_reaches_the_request_with_the_topic_and_language():
    async def go():
        h = Harness('[neutral]"No me lo has dicho, ¿cuál es?"')
        await h.tm.user_text("¿Te acuerdas de cómo se llama mi gato?")
        await h.tm.wait_idle()
        return h
    h = run(go())
    sent = h.llm.requests[0][-1]["content"]
    assert 'what you remember about "gato"' in sent and "Reply in Spanish.)\n" in sent


# --------------------------------------------------------------------------- long conversations


def exchanges(n, size=100):
    out = []
    for i in range(n):
        out += [{"role": "user", "content": f"{i:03}".ljust(size, "u")}, {"role": "assistant", "content": "a" * size}]
    return out


def test_a_long_history_drops_its_oldest_half_and_then_holds_still():
    tm = Harness(max_history_chars=1000).tm
    history = exchanges(5)
    assert tm._fit(history) == history                    # exactly at the limit
    history = exchanges(6)
    kept = tm._fit(history)
    assert kept == history[-4:] and kept[0]["role"] == "user"
    longer = exchanges(8)
    assert tm._fit(longer)[0] == kept[0]                  # same start: llama-server keeps what it already read
    assert sum(len(m["content"]) for m in tm._fit(exchanges(40))) <= 1000


def test_no_history_limit_by_default_in_the_turn_manager():
    history = exchanges(500)
    assert Harness().tm._fit(history) == history


def test_a_request_carries_only_the_history_that_fits():
    h = Harness(R_EN, past=exchanges(20), max_history_chars=1000)

    async def go():
        await h.tm.user_text("hello")
        await h.tm.wait_idle()

    run(go())
    sent = h.llm.requests[0]
    assert sent[0]["content"] == SYSTEM and sent[-1]["content"].startswith("hello")
    assert len(sent) == 2 + 4
    assert len(h.tm.history()) > 40                       # nothing is lost from the conversation itself


def test_a_long_new_message_counts_and_a_huge_one_is_cut():
    h = Harness(R_EN, R_EN, past=exchanges(4), max_history_chars=1000)

    async def go():
        await h.tm.user_text("x" * 600)
        await h.tm.wait_idle()
        await h.tm.user_text("y" * 5000)
        await h.tm.wait_idle()

    run(go())
    for request in h.llm.requests:
        assert sum(len(m["content"]) for m in request[1:]) <= 1000 + 60      # + the language hint
    assert h.llm.requests[1][-1]["content"].startswith("y" * 1000)


# --------------------------------------------------------------------------- rule 11: comfort


@pytest.mark.parametrize("text", [
    "Hoy fue un día horrible. Me fue mal en el trabajo y me siento muy solo.",
    "No sé, siento que nada me sale bien últimamente.", "Estoy muy triste", "Mi perrito murió anoche.",
    "I feel so lonely lately", "I\u2019m really sad", "I had an awful day", "Nothing goes right for me", "I got fired today.",
    "My dog died", "I can't stop crying", "Nadie me quiere", "Me siento un fracaso", "Mi abuela está en el hospital",
    "I miss my mom", "I hate my life", "Extraño mucho a mi papá", "We broke up last night"])
def test_feels_down(text):
    assert feels_down(text)


@pytest.mark.parametrize("text", [
    "Steam está fatal hoy", "No estoy triste, tranquila", "I'm not sad", "nada mal, ¿y tú?", "JAJAJA NO PUEDO MÁS CON ESTO",
    "Me muero de hambre", "I'm dying of laughter", "Estoy muy bien", "My mic keeps crackling today, so annoying.",
    "Yo bien, un poco cansado.", "Ya me siento mejor, gracias.",
    "I'm down for a game tonight", "Lloré de risa", "I'm alone at home, finally some peace", "Estoy solo en casa",
    "Ando perdido en este nivel del juego", "En la película el perro murió"])
def test_does_not_feel_down(text):
    assert not feels_down(text)


@pytest.mark.parametrize("comfort", [True, False])
def test_the_comfort_note_goes_with_the_request_only(comfort):
    h = Harness(R_EN, comfort=comfort)

    async def go():
        await h.tm.user_text("I feel so sad today")
        await h.tm.wait_idle()

    run(go())
    assert ("the gentle friend Gabox needs" in h.llm.requests[0][-1]["content"]) is comfort
    assert h.tm.history()[0]["content"] == "I feel so sad today"


def test_the_comfort_grammar_leaves_only_gentle_emotions():
    grammar = load_grammar()
    gentle = comfort_grammar(grammar)
    assert [e for e in EMOTIONS if f'"{e}"' in gentle] == ["affectionate", "sad", "worried"]
    assert "speech meta{0,3}" in gentle and "speech meta*" in grammar
    assert gentle.count("::=") == grammar.count("::=")            # every rule is still there
    assert "meta{0,3}" in comfort_grammar(continuation_grammar(grammar))
    assert comfort_grammar(None) is None
