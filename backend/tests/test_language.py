"""Turn rule 7: the language of typed PC commands (T3 PC check)."""
from __future__ import annotations

import pytest

from umi.language import detect_lang


@pytest.mark.parametrize("text, lang", [
    ("Open Brave, please.", "en"), ("Umi, cierra Brave.", "es"), ("Minimiza todo, porfa.", "es"),
    ("Hola Umi.", "es"), ("Umi, abre Steam.", "es"), ("Hey Umi", "en"), ("Pon Steam", "es"),
    ("Close all windows, please.", "en"), ("Switch to Steam.", "en"), ("Umi, apaga la compu.", "es"),
    ("Estoy aprendiendo a tocar la guitarra", "es"),
])
def test_pc_commands_have_a_language(text, lang):
    assert detect_lang(text) == lang
