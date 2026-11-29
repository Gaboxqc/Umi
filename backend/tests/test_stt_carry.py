# Adapted from OpenAmika tests/test_stt_carry.py (MIT, (c) 2026 MekaHime Inc.)
from umi import stt_carry


def test_force_commit_before_protect_is_carried():
    carry = stt_carry.note_force_commit("", "those batteries are like $4000 and I couldn't sell them", protected=False)
    assert carry == "those batteries are like $4000 and I couldn't sell them"
    assert stt_carry.with_carry(carry, "are for agriculture drones") == \
        "those batteries are like $4000 and I couldn't sell them are for agriculture drones"


def test_protected_turn_is_not_carried():
    assert stt_carry.note_force_commit("", "already spoken", protected=True) == ""
    assert stt_carry.note_force_commit("earlier", "already spoken", protected=True) == "earlier"


def test_repeated_force_commits_accumulate_and_are_bounded():
    carry = stt_carry.note_force_commit("", "first thirty seconds", protected=False)
    carry = stt_carry.note_force_commit(carry, "second thirty seconds", protected=False)
    assert carry == "first thirty seconds second thirty seconds"
    assert len(stt_carry.note_force_commit("", "x" * 5000, protected=False, max_chars=100)) == 100


def test_empty_inputs():
    assert stt_carry.note_force_commit("", "", protected=False) == ""
    assert stt_carry.note_force_commit("", "   ", protected=False) == ""
    assert stt_carry.with_carry("", "hello") == "hello"
    assert stt_carry.with_carry("kept", "") == "kept"
    assert stt_carry.with_carry(None, "hello") == "hello"


def test_spanish_words_are_carried():  # Umi
    carry = stt_carry.note_force_commit("", "oye Umi, ¿sabes qué?", protected=False)
    assert stt_carry.with_carry(carry, "hoy gané la partida") == "oye Umi, ¿sabes qué? hoy gané la partida"
