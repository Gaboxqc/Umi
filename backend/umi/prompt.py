"""System prompt: the character card rendered into the template (docs/CONTRACTS.md section 5).

Moved here from the Stage A persona test so the harness and the core build the same prompt.
Placeholders are ``{{name}}`` filled with ``str.replace``, never ``str.format()``: the prompt holds
JSON-like braces (CLAUDE.md rule 7).
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import yaml

from umi.reply_parser import EMOTIONS

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"
TEMPLATE_FILE = PROMPTS_DIR / "system_prompt.md"
GRAMMAR_FILE = PROMPTS_DIR / "reply_format.gbnf"


def card_path(card_id: str) -> Path:
    return PROMPTS_DIR / f"{card_id}.card.yaml"


def load_card(path: str | Path) -> dict:
    card = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if tuple(card.get("emotions", ())) != EMOTIONS:
        raise ValueError(f"Card emotions differ from the contract: {card.get('emotions')}")
    return card


def load_grammar(path: str | Path = GRAMMAR_FILE) -> str:
    return Path(path).read_text(encoding="utf-8")


def render_prompt(card: dict, template: str, user_name: str, now: dt.datetime | None = None) -> str:
    """Fill the template's {{placeholders}} from the card. Raises if any is left unfilled."""
    def bullets(items):
        return "\n".join(f"- {x}" for x in items)

    examples = [f"User: {ex['user']}\n{ex['reply'].strip()}" for ex in card.get("examples", [])]
    mood = card.get("mood_baseline", {})
    now = now or dt.datetime.now()
    values = {
        "name": card["name"],
        "identity": card["identity"].strip(),
        "user_name": user_name,
        "personality": bullets(card["personality"]),
        "likes": ", ".join(card.get("likes", [])) or "nothing in particular",
        "dislikes": ", ".join(card.get("dislikes", [])) or "nothing in particular",
        "speech_style_es": card["speech_style"]["es"],
        "speech_style_en": card["speech_style"]["en"],
        "emotions": ", ".join(card["emotions"]),
        "examples": "\n\n".join(examples),
        "boundaries": bullets(card["boundaries"]),
        "now": now.strftime("%A %d %B %Y, %H:%M"),
        "mood": f"energy {mood.get('energy', 0.7)}, warmth {mood.get('warmth', 0.8)} (0 to 1)",
    }
    out = template
    for key, val in values.items():
        out = out.replace("{{" + key + "}}", str(val))
    left = re.findall(r"\{\{(\w+)\}\}", out)
    if left:
        raise ValueError(f"Unfilled placeholders in the system prompt: {sorted(set(left))}")
    return out


def system_prompt(card_id: str = "umi", user_name: str = "Gabox", now: dt.datetime | None = None) -> str:
    """The production system prompt for a card in backend/prompts/."""
    return render_prompt(load_card(card_path(card_id)), TEMPLATE_FILE.read_text(encoding="utf-8"),
                         user_name, now)
