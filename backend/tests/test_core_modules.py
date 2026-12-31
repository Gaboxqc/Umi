"""Tests for the small shared modules: settings, prompt rendering and language detection."""
from __future__ import annotations

import datetime as dt

import pytest

from umi.language import LanguageTracker, detect_lang
from umi.prompt import card_path, load_card, load_grammar, render_prompt, system_prompt
from umi.reply_parser import EMOTIONS
from umi.settings import BACKEND_DIR, Settings

# --------------------------------------------------------------------------- settings


def test_settings_defaults_without_a_file(tmp_path):
    s = Settings.load(tmp_path / "missing.yaml")
    assert s.llm.temperature == 0.8 and s.turns.speculative_pause_ms == 500
    assert s.turns.commit_pause_ms == 900 and s.turns.lang_hint is True


def test_settings_file_overrides_only_given_keys(tmp_path):
    f = tmp_path / "settings.yaml"
    f.write_text("llm:\n  url: http://127.0.0.1:9000\n  max_tokens: 128\nturns:\n  commit_pause_ms: 1000\n",
                 encoding="utf-8")
    s = Settings.load(f)
    assert (s.llm.url, s.llm.max_tokens, s.llm.top_p) == ("http://127.0.0.1:9000", 128, 0.95)
    assert s.turns.commit_pause_ms == 1000


def test_settings_env_var(tmp_path, monkeypatch):
    f = tmp_path / "other.yaml"
    f.write_text("user_name: Tester\n", encoding="utf-8")
    monkeypatch.setenv("UMI_SETTINGS", str(f))
    assert Settings.load().user_name == "Tester"


def test_settings_unknown_key_is_an_error(tmp_path):
    f = tmp_path / "settings.yaml"
    f.write_text("llm:\n  temprature: 0.5\n", encoding="utf-8")
    with pytest.raises(ValueError, match="temprature"):
        Settings.load(f)


# --------------------------------------------------------------------------- prompt


def test_card_matches_the_contract_emotions():
    assert tuple(load_card(card_path("umi"))["emotions"]) == EMOTIONS


def test_system_prompt_renders_every_placeholder():
    text = system_prompt("umi", "Gabox", now=dt.datetime(2026, 11, 29, 20, 30))
    assert "{{" not in text and "Gabox" in text and "Umi" in text
    assert "2026" not in text            # rule 9: the time is in each request, not the system prompt


def test_render_prompt_keeps_braces_and_reports_leftovers():
    card = load_card(card_path("umi"))
    out = render_prompt(card, '{"name": "{{name}}"} {not a placeholder}', "Gabox")
    assert out == '{"name": "Umi"} {not a placeholder}'
    with pytest.raises(ValueError, match="mystery"):
        render_prompt(card, "{{mystery}}", "Gabox")


def test_load_card_rejects_other_emotions(tmp_path):
    f = tmp_path / "x.card.yaml"
    f.write_text("emotions: [happy, sad]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="emotions"):
        load_card(f)


def test_grammar_loads():
    assert "root" in load_grammar()


# --------------------------------------------------------------------------- language


@pytest.mark.parametrize("text,lang", [
    ("¿Qué tal tu día?", "es"),
    ("Hoy estoy muy cansado", "es"),
    ("What are you doing today?", "en"),
    ("I'm so tired, my boss is annoying", "en"),
    ("Hola Umi", "es"), ("Mmm, Umi", "?"),            # T3: "hola" counts as Spanish now
    ("ok", "?"),
    # C2 PC run: these got no hint and a reply in the other language
    ("Estoy aprendiendo a tocar la guitarra, llevo dos semanas.", "es"),
    ("Good night Umi!", "en"),
])
def test_detect_lang(text, lang):
    assert detect_lang(text) == lang


def test_tracker_reuses_the_last_language():
    t = LanguageTracker()
    assert t.resolve("Mmm, Umi") is None
    assert t.resolve("¿Cómo estás?") == "es"
    assert t.resolve("ok") == "es"
    assert t.resolve("hmm", "en", voice=True) == "en"
    assert t.resolve("whatever", None, voice=True) == "en"
    assert t.resolve("x", "pt", voice=True) == "en"   # only es / en count
    assert t.resolve("x", "es-ES", voice=True) == "es"


def test_the_8gb_preset_loads_and_only_shrinks_the_brain():
    preset = Settings.load(BACKEND_DIR / "presets" / "8gb.yaml")
    command = preset.run.llama_command
    usual = Settings().run.llama_command
    assert command[command.index("-c") + 1] == "8192" and "Qwen3.5-4B" in command[2]
    assert [f for f in usual if f.startswith("--")] == [f for f in command if f.startswith("--")]
    assert preset.voice and preset.memory.device == "cpu" and preset.stt.device == "cuda"
    assert preset.turns.max_history_chars < Settings().turns.max_history_chars
