"""Tests for backend/umi/reply_parser.py (docs/CONTRACTS.md section 2)."""
from __future__ import annotations

import random

import pytest

from umi.reply_parser import (  # backend/ is on sys.path via conftest.py
    BAD_META, BAD_SEPARATOR, BAD_TAG, CURLY_QUOTES, EMOTIONS, EMPTY_SEGMENT, EXTRA_SPEECH_LINE,
    FORBIDDEN_CHAR, META_BEFORE_SPEECH, NO_SEGMENTS, SPACE_AFTER_TAG, STRAY_THINK_CLOSE,
    TEXT_OUTSIDE_TAGS, THINK_BLOCK, TOO_MANY_SEGMENTS, UNCLOSED_QUOTE, UNCLOSED_THINK,
    STRAY_LEAD, UNKNOWN_EMOTION, UNKNOWN_META, UNQUOTED_TEXT, ReplyParser, parse_reply,
)

CONTRACT_EXAMPLE = ('[happy]"¡Por fin volviste!" [teasing]"¿Me trajiste algo de comer?"\n'
                    "#remember: User has a dog named Toby\n"
                    "#tool: none")


def pairs(result):
    return [(s.emotion, s.text) for s in result.all_segments]


def stream(text, sizes):
    """Feed text in chunks of the given sizes (cycled). Returns (per-feed outputs, result)."""
    parser, outputs, i, k = ReplyParser(), [], 0, 0
    while i < len(text):
        n = sizes[k % len(sizes)]
        outputs.append(parser.feed(text[i:i + n]))
        i, k = i + n, k + 1
    return outputs, parser.close()


# --------------------------------------------------------------------------- valid replies


def test_contract_example():
    r = parse_reply(CONTRACT_EXAMPLE)
    assert pairs(r) == [("happy", "¡Por fin volviste!"), ("teasing", "¿Me trajiste algo de comer?")]
    assert r.remember == ["User has a dog named Toby"]
    assert r.tools == ["none"]
    assert r.valid and r.issues == []


@pytest.mark.parametrize("emotion", EMOTIONS)
def test_every_emotion(emotion):
    r = parse_reply(f'[{emotion}]"Hola."')
    assert pairs(r) == [(emotion, "Hola.")]
    assert r.valid


def test_seq_numbers_and_raw_tag():
    r = parse_reply('[happy]"a" [sad]"b" [worried]"c"')
    assert [s.seq for s in r.all_segments] == [0, 1, 2]
    assert [s.tag for s in r.all_segments] == ["happy", "sad", "worried"]


def test_spanish_punctuation_and_accents():
    text = '[surprised]"¿¡En serio!?" [excited]"¡Qué emoción, señor Muñoz!"'
    r = parse_reply(text)
    assert pairs(r) == [("surprised", "¿¡En serio!?"), ("excited", "¡Qué emoción, señor Muñoz!")]
    assert r.valid


@pytest.mark.parametrize("ellipsis", ["...", "…"])
def test_ellipses_stay_in_one_segment(ellipsis):
    r = parse_reply(f'[sad]"Bueno{ellipsis} supongo que sí{ellipsis}" [neutral]"Ok."')
    assert pairs(r) == [("sad", f"Bueno{ellipsis} supongo que sí{ellipsis}"), ("neutral", "Ok.")]
    assert r.valid


def test_other_punctuation_inside_quotes():
    r = parse_reply("[teasing]\"Don't tell me you forgot... again? (ne~) <3 50% #1\"")
    assert pairs(r) == [("teasing", "Don't tell me you forgot... again? (ne~) <3 50% #1")]
    assert r.valid


def test_trailing_whitespace_and_blank_lines_are_fine():
    r = parse_reply('\n  [happy]"Hi!"  \n\n#remember: Likes tea \n\n')
    assert pairs(r) == [("happy", "Hi!")]
    assert r.remember == ["Likes tea"]
    assert r.valid


def test_several_remember_lines():
    r = parse_reply('[happy]"Ok."\n#remember: A\n#remember: B')
    assert r.remember == ["A", "B"] and r.valid


def test_history_text():
    r = parse_reply('[happy]"Hola." [sad]"Adiós."\n#remember: X')
    assert r.history_text() == '[happy]"Hola." [sad]"Adiós."'
    assert r.history_text(spoken=1) == '[happy]"Hola."'
    assert r.history_text(spoken=0) == ""


# --------------------------------------------------------------------------- streaming


def test_segment_emitted_as_soon_as_quote_closes():
    p = ReplyParser()
    assert p.feed('[happy]"Hola') == []
    first = p.feed('." [sa')
    assert [(s.emotion, s.text) for s in first] == [("happy", "Hola.")]
    assert p.feed('d]"Adiós') == []
    second = p.feed('."')
    assert [(s.emotion, s.text) for s in second] == [("sad", "Adiós.")]
    end = p.close()
    assert end.segments == [] and len(end.all_segments) == 2 and end.valid


def test_close_returns_the_rest():
    p = ReplyParser()
    p.feed('[happy]"Hi" [sad]"unfinished')
    end = p.close()
    assert [(s.emotion, s.text) for s in end.segments] == [("sad", "unfinished")]
    assert UNCLOSED_QUOTE in end.issue_codes


def test_metadata_only_arrives_on_close():
    p = ReplyParser()
    out = p.feed('[happy]"Hi"\n#remember: Has a cat\n')
    assert [s.text for s in out] == ["Hi"]
    assert p.close().remember == ["Has a cat"]


SAMPLES = [
    CONTRACT_EXAMPLE,
    '[surprised]"¿¡En serio!?" [sad]"Bueno… supongo." [annoyed]"Hmph."',
    '<think>\nLet me think about [happy] and "quotes"...\n</think>\n[happy]"Hola."\n#remember: X',
    'Sure! Here is my answer without any tags. Okay?',
    '[joy]"hi" [happy]"unclosed',
    '[happy]Hello there. How are you? [sad]"Bye"',
    '[happy]"one" [happy]"two" [happy]"three" [happy]"four" [happy]"five"',
    '[happy]"x"\n#mood: good\n#remember:no space\nloose line',
]


@pytest.mark.parametrize("text", SAMPLES)
def test_every_chunk_split_gives_the_same_result(text):
    whole = parse_reply(text)
    # One character at a time.
    _, one = stream(text, [1])
    assert pairs(one) == pairs(whole) and one.remember == whole.remember
    assert one.tools == whole.tools and one.issue_codes == whole.issue_codes
    # Every two-way split.
    for cut in range(1, len(text)):
        _, r = stream(text, [cut, len(text)])
        assert pairs(r) == pairs(whole), cut
        assert r.remember == whole.remember and r.issue_codes == whole.issue_codes, cut
    # Random token-like chunk sizes.
    rng = random.Random(text)
    for _ in range(20):
        _, r = stream(text, [rng.randint(1, 7) for _ in range(30)])
        assert pairs(r) == pairs(whole) and r.issue_codes == whole.issue_codes


@pytest.mark.parametrize("text", SAMPLES)
def test_streamed_segments_equal_all_segments(text):
    outputs, end = stream(text, [3])
    streamed = [s for out in outputs for s in out] + end.segments
    assert streamed == end.all_segments


def test_split_inside_tag_and_quote():
    _, r = stream('[affectionate]"Te extrañé mucho."', [3, 5, 2])
    assert pairs(r) == [("affectionate", "Te extrañé mucho.")]


# --------------------------------------------------------------------------- <think> blocks


def test_think_block_stripped():
    r = parse_reply('<think>The user said hi. [happy]"fake"</think>[happy]"Hola."')
    assert pairs(r) == [("happy", "Hola.")]
    assert THINK_BLOCK in r.issue_codes and r.valid


def test_think_tags_split_across_chunks():
    p = ReplyParser()
    out = []
    for chunk in ["<thi", "nk>secret [sad]\"no\"</th", "ink>", '[happy]"Hi"']:
        out += p.feed(chunk)
    end = p.close()
    assert [(s.emotion, s.text) for s in out] == [("happy", "Hi")]
    assert end.valid


def test_unclosed_think_drops_the_rest():
    r = parse_reply('<think>still thinking [happy]"x"')
    assert r.all_segments == []
    assert {UNCLOSED_THINK, NO_SEGMENTS} <= r.issue_codes and not r.valid


def test_stray_think_close_dropped():
    r = parse_reply('</think>[happy]"Hi"')
    assert pairs(r) == [("happy", "Hi")]
    assert STRAY_THINK_CLOSE in r.issue_codes


def test_angle_bracket_that_is_not_think():
    r = parse_reply('[affectionate]"<3 <thinking of you>"')
    assert pairs(r) == [("affectionate", "<3 <thinking of you>")]
    assert r.valid


# --------------------------------------------------------------------------- fallbacks


def test_text_outside_tags_becomes_neutral_sentences():
    p = ReplyParser()
    first = p.feed("Sure! Here is my ")
    assert [(s.emotion, s.text) for s in first] == [("neutral", "Sure!")]  # streams per sentence
    p.feed("answer without any tags.")
    end = p.close()
    assert [(s.emotion, s.text) for s in end.all_segments] == [
        ("neutral", "Sure!"), ("neutral", "Here is my answer without any tags.")]
    assert TEXT_OUTSIDE_TAGS in end.issue_codes and not end.valid
    assert all(s.tag is None for s in end.all_segments)


def test_loose_text_does_not_split_on_ellipsis():
    r = parse_reply("Hmm... no sé. Bueno… vale.")
    assert [t for _, t in pairs(r)] == ["Hmm... no sé.", "Bueno… vale."]


def test_text_between_and_after_segments():
    r = parse_reply('Oh. [happy]"Hi!" well [sad]"Bye." ok')
    assert pairs(r) == [("neutral", "Oh."), ("happy", "Hi!"), ("neutral", "well"),
                        ("sad", "Bye."), ("neutral", "ok")]
    assert TEXT_OUTSIDE_TAGS in r.issue_codes


def test_quote_without_tag():
    r = parse_reply('"Hola." [happy]"Hi"')
    assert pairs(r) == [("neutral", "Hola."), ("happy", "Hi")]
    assert TEXT_OUTSIDE_TAGS in r.issue_codes


@pytest.mark.parametrize("tag", ["joy", "Happy_ish", "very-happy", ""])
def test_unknown_emotion_becomes_neutral(tag):
    r = parse_reply(f'[{tag}]"Hola."')
    assert pairs(r) == [("neutral", "Hola.")]
    assert r.all_segments[0].tag == tag
    assert UNKNOWN_EMOTION in r.issue_codes


def test_emotion_case_and_spaces_are_forgiven():
    r = parse_reply('[ Happy ]"Hola."')
    assert pairs(r) == [("happy", "Hola.")]


def test_unclosed_final_quote_closed_at_end():
    r = parse_reply('[happy]"Hola." [teasing]"¿Me extrañaste')
    assert pairs(r) == [("happy", "Hola."), ("teasing", "¿Me extrañaste")]
    assert UNCLOSED_QUOTE in r.issue_codes


def test_unclosed_quote_closed_by_next_tag():
    r = parse_reply('[happy]"Hola [sad]"Adiós"')
    assert pairs(r) == [("happy", "Hola"), ("sad", "Adiós")]
    assert UNCLOSED_QUOTE in r.issue_codes


def test_unclosed_quote_closed_by_newline():
    r = parse_reply('[happy]"Hola\n#remember: X')
    assert pairs(r) == [("happy", "Hola")]
    assert r.remember == ["X"]
    assert UNCLOSED_QUOTE in r.issue_codes


def test_unquoted_text_keeps_the_tag_emotion():
    r = parse_reply('[happy]Hello there. How are you? [sad]"Bye"')
    assert pairs(r) == [("happy", "Hello there."), ("happy", "How are you?"), ("sad", "Bye")]
    assert UNQUOTED_TEXT in r.issue_codes


def test_space_after_tag():
    r = parse_reply('[happy] "Hola."')
    assert pairs(r) == [("happy", "Hola.")]
    assert SPACE_AFTER_TAG in r.issue_codes


def test_curly_quotes():
    r = parse_reply("[happy]“Hola.” [sad]“Adiós.\"")
    assert pairs(r) == [("happy", "Hola."), ("sad", "Adiós.")]
    assert CURLY_QUOTES in r.issue_codes


def test_bracket_inside_quote():
    r = parse_reply('[happy]"Hola] amigo"')
    assert pairs(r) == [("happy", "Hola amigo")]
    assert FORBIDDEN_CHAR in r.issue_codes


def test_bracket_that_is_not_a_tag():
    r = parse_reply("[this is a very long bracketed aside, not a tag] okay.")
    assert [t for _, t in pairs(r)] == ["this is a very long bracketed aside, not a tag okay."]
    assert BAD_TAG in r.issue_codes


def test_unfinished_tag_at_end():
    r = parse_reply('[happy]"Hi" [hap')
    assert pairs(r) == [("happy", "Hi"), ("neutral", "hap")]
    assert BAD_TAG in r.issue_codes


def test_empty_segments_are_skipped():
    r = parse_reply('[happy]"" [sad]"  " [worried]"ok" [neutral]')
    assert pairs(r) == [("worried", "ok")]
    assert EMPTY_SEGMENT in r.issue_codes


@pytest.mark.parametrize("sep", ["", "  ", "\t"])
def test_bad_separator(sep):
    r = parse_reply(f'[happy]"a"{sep}[sad]"b"')
    assert pairs(r) == [("happy", "a"), ("sad", "b")]
    assert BAD_SEPARATOR in r.issue_codes


def test_too_many_segments_still_spoken():
    r = parse_reply(" ".join(f'[happy]"{i}"' for i in range(6)))
    assert len(r.all_segments) == 6
    assert TOO_MANY_SEGMENTS in r.issue_codes


def test_second_spoken_line_is_still_spoken():
    r = parse_reply('[happy]"Hola."\n[sad]"Otra línea."')
    assert pairs(r) == [("happy", "Hola."), ("sad", "Otra línea.")]
    assert EXTRA_SPEECH_LINE in r.issue_codes


def test_metadata_before_speech():
    r = parse_reply('#remember: X\n[happy]"Hola."')
    assert pairs(r) == [("happy", "Hola.")] and r.remember == ["X"]
    assert META_BEFORE_SPEECH in r.issue_codes


def test_metadata_on_the_spoken_line():
    r = parse_reply('[happy]"Hola." #remember: X')
    assert pairs(r) == [("happy", "Hola.")] and r.remember == ["X"]
    assert BAD_META in r.issue_codes


def test_sloppy_metadata_is_kept_but_flagged():
    r = parse_reply('[happy]"Hi"\n#remember:no space\n# Remember : spaced')
    assert r.remember == ["no space", "spaced"]
    assert BAD_META in r.issue_codes


def test_unknown_and_empty_metadata_dropped():
    r = parse_reply('[happy]"Hi"\n#mood: good\n#remember:\n#nonsense')
    assert r.remember == [] and r.tools == []
    assert {UNKNOWN_META, BAD_META} <= r.issue_codes


def test_empty_reply():
    r = parse_reply("")
    assert r.all_segments == [] and NO_SEGMENTS in r.issue_codes and not r.valid


def test_never_raises_on_garbage():
    rng = random.Random(0)
    alphabet = '[]"“”#\n <>/thinkremb:happyneutral¿¡….'
    for _ in range(500):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 60)))
        r = parse_reply(text)
        for s in r.all_segments:
            assert s.emotion in EMOTIONS and s.text == s.text.strip() and s.text
            assert not set(s.text) & set('"[]\n')
        # History text re-parses to the same segments.
        history = r.history_text()
        if "think>" not in history:
            assert pairs(parse_reply(history)) == pairs(r)


def test_feed_after_close_raises():
    p = ReplyParser()
    p.close()
    with pytest.raises(RuntimeError):
        p.feed("x")


def test_stray_lead_characters_are_fixed():  # seen on the PC in B5
    r = parse_reply('[excited]"!Eso es increíble, Gabox!" [affectionate]">¡Estaba segura!" [happy]">¿Y tú?" '
                    '[affectionate]".Te vi brillar."')
    assert [t for _, t in pairs(r)] == ["¡Eso es increíble, Gabox!", "¡Estaba segura!", "¿Y tú?", "Te vi brillar."]
    assert [i.code for i in r.issues].count("stray_lead") == 4
    clean = parse_reply('[happy]"Wow! 3 > 2, right?" [teasing]"...okay?" [neutral]".5 points, really."')
    assert [t for _, t in pairs(clean)] == ["Wow! 3 > 2, right?", "...okay?", ".5 points, really."]
    assert all(i.code != "stray_lead" for i in clean.issues)


def test_dash_openers_are_dropped():  # C3 persona run: "—¡Hola! Mi día es increíble..."
    r = parse_reply('[happy]"—¡Hola! Mi día es increíble." [teasing]"– ¿Y tú?"')
    assert [t for _, t in pairs(r)] == ["¡Hola! Mi día es increíble.", "¿Y tú?"]
    plus = parse_reply('[happy]"+¡Hola! Mi día es mejor ahora."')         # C6 persona run
    assert [t for _, t in pairs(plus)] == ["¡Hola! Mi día es mejor ahora."]
    inside = parse_reply('[happy]"Toby — my dog — is great."')
    assert [t for _, t in pairs(inside)] == ["Toby — my dog — is great."]


# --------------------------------------------------------------------------- split_sentences (B7)

def _split(text: str, step: int = 1):
    p = ReplyParser(split_sentences=True)
    early = []
    for i in range(0, len(text), step):
        early.append([s.text for s in p.feed(text[i:i + step])])
    return p, early, p.close()


def test_split_sentences_emits_the_first_sentence_before_the_segment_closes():
    text = '[excited]"¡Tres seguidas! Eres un verdadero ganador, ne~" [happy]"Bien."'
    p, early, end = _split(text)
    segs = p.segments
    assert [(s.emotion, s.text) for s in segs] == [
        ("excited", "¡Tres seguidas!"), ("excited", "Eres un verdadero ganador, ne~"), ("happy", "Bien.")]
    assert [s.seq for s in segs] == [0, 1, 2]
    # the first sentence came out as soon as the space after it arrived, mid-segment
    first_at = next(i for i, out in enumerate(early) if out)
    assert early[first_at] == ["¡Tres seguidas!"]
    assert text[first_at] == " " and first_at < text.index('"', text.index("!"))
    assert end.valid
    assert end.history_text() == ('[excited]"¡Tres seguidas!" [excited]"Eres un verdadero ganador, ne~" '
                                  '[happy]"Bien."')


def test_split_sentences_keeps_short_pieces_ellipses_and_abbreviations_together():
    for text, want in [
        ('[surprised]"¡Wow! ¿En serio?"', ["¡Wow! ¿En serio?"]),
        ('[neutral]"Bueno... no sé, la verdad."', ["Bueno... no sé, la verdad."]),
        ('[neutral]"Hablé con el Dr. García ayer."', ["Hablé con el Dr. García ayer."]),
        ('[happy]"That is great. I knew you could do it!"', ["That is great.", "I knew you could do it!"]),
    ]:
        p, _, _ = _split(text)
        assert [s.text for s in p.segments] == want, text


def test_split_pieces_dont_count_toward_the_segment_limit():
    text = " ".join(f'[happy]"Uno dos. Tres cuatro {i}."' for i in range(4))
    _, _, end = _split(text, step=7)
    assert len(end.all_segments) == 8
    assert TOO_MANY_SEGMENTS not in end.issue_codes
    assert end.valid


def test_split_is_off_by_default():
    p = ReplyParser()
    p.feed('[happy]"That is great. I knew it!"')
    p.close()
    assert [s.text for s in p.segments] == ["That is great. I knew it!"]


# --------------------------------------------------------------------------- B7 slips seen in the core

def test_colon_and_apostrophe_openers_are_stray():
    r = parse_reply('[excited]":¡Wow, tres partidas!" [happy]"\'¿Vas a celebrarlo?"')
    assert [s.text for s in r.all_segments] == ["¡Wow, tres partidas!", "¿Vas a celebrarlo?"]
    assert STRAY_LEAD in r.issue_codes


def test_a_lone_colon_says_nothing():
    r = parse_reply('[excited]":"')
    assert r.all_segments == [] and NO_SEGMENTS in r.issue_codes


def test_literal_backslash_n_is_not_spoken():
    r = parse_reply('[happy]"\\n\\n¡Ya quiero ver tus caras felices!"')
    assert [s.text for s in r.all_segments] == ["¡Ya quiero ver tus caras felices!"]
    assert not r.valid


@pytest.mark.parametrize("split", [False, True])
def test_remember_notes_inside_a_segment_are_never_spoken(split):
    text = ('[happy]"¿Qué juego es ese? ¡Cuéntame todo! #remember: Gabox won three games. '
            '#remember: Today is Sunday. The time is 11:47." [sad]"Bueno."')
    p = ReplyParser(split_sentences=split)
    for i in range(0, len(text), 3):
        p.feed(text[i:i + 3])
    r = p.close()
    spoken = " ".join(s.text for s in p.segments)
    assert "remember" not in spoken and "Sunday" not in spoken and "11:47" not in spoken
    assert spoken.startswith("¿Qué juego es ese?") and spoken.endswith("Bueno.")
    assert r.remember == []          # only proper # lines are stored
    assert BAD_META in r.issue_codes


def test_grammar_bans_hash_backslash_and_stray_openers():
    from umi.prompt import load_grammar

    g = load_grammar()
    text_rule = next(line for line in g.splitlines() if line.startswith("text "))
    first_rule = next(line for line in g.splitlines() if line.startswith("first "))
    assert "\\\\#{}]" in text_rule
    for ch in ":'>!?#":
        assert ch in first_rule.split("[^", 1)[1]


def test_curly_braces_are_dropped():
    r = parse_reply('[happy]"{Hola, Gabox! ¿Qué tal estás hoy?}"')
    assert [s.text for s in r.all_segments] == ["Hola, Gabox! ¿Qué tal estás hoy?"]
    assert FORBIDDEN_CHAR in r.issue_codes
