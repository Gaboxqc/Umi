# Adapted from OpenAmika speech/stt_carry.py (MIT, (c) 2026 MekaHime Inc.)
"""Carry the user's words across a cut utterance (task B4, for the B5 voice flow).

When an utterance is committed before the user is done (the VAD's ``max_utterance_s``, or a
speech_end followed by more talking before her reply is protected), turn rule 3 cancels that
unprotected voice turn and removes it from history, so the words said before the cut would be lost.
These pure helpers keep that text and prefix it to the next message until a turn is protected (its
text is then in history). In OpenAmika they cover the forced split only; Umi uses them for both.
"""

CARRY_MAX_CHARS = 2000


def note_force_commit(carry: str, committed_text: str, protected: bool, max_chars: int = CARRY_MAX_CHARS) -> str:
    """Return the new carry after a force commit of ``committed_text``.

    ``protected`` is whether the committed turn already received protect (its
    audio started), in which case its text is safe in history and nothing is
    carried. Repeated force commits accumulate, bounded to the last ``max_chars``.
    """
    text = (committed_text or "").strip()
    carry = (carry or "").strip()
    if not text or protected:
        return carry
    merged = (carry + " " + text).strip() if carry else text
    if len(merged) > max_chars:
        merged = merged[-max_chars:]
    return merged


def with_carry(carry: str, text: str) -> str:
    """Prefix the carried text to ``text`` for the message sent to the brain."""
    carry = (carry or "").strip()
    if not carry:
        return text
    if not (text or "").strip():
        return carry
    return carry + " " + text
