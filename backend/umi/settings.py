"""Umi core settings.

Defaults live here. To override any of them, create ``backend/settings.yaml`` (or point the
``UMI_SETTINGS`` environment variable at another YAML file) with only the keys you want to change:

    llm:
      url: http://127.0.0.1:8080
      temperature: 0.8
    turns:
      commit_pause_ms: 900

Unknown keys are an error, so a typo doesn't silently fall back to the default.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path

import yaml

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = BACKEND_DIR.parent
DEFAULT_SETTINGS_FILE = BACKEND_DIR / "settings.yaml"


@dataclass
class LLMSettings:
    """The llama.cpp server (Stage A decision: Qwen3.5-9B, temperature 0.8, top_p 0.95)."""

    url: str = "http://127.0.0.1:8080"
    temperature: float = 0.8
    top_p: float = 0.95
    max_tokens: int = 256
    connect_timeout_s: float = 5.0
    # Longest wait for the next streamed chunk. A long prompt on a cold server can take a while.
    read_timeout_s: float = 60.0


@dataclass
class TurnSettings:
    """Turn rules 4 and 7 (docs/CONTRACTS.md section 4)."""

    speculative_pause_ms: int = 500
    commit_pause_ms: int = 900
    lang_hint: bool = True


@dataclass
class TTSSettings:
    """Umi's voice (Stage B decision: Qwen3-TTS 0.6B Base through faster-qwen3-tts)."""

    model: str = "Qwen/Qwen3-TTS-12Hz-0.6B-Base"
    refs_dir: str = "voice/refs"       # relative to the repo root; contract section 1
    per_emotion: bool = True           # False: every sentence clones from the neutral clip
    chunk_size: int = 8                # codec steps per streamed chunk (8 ≈ 0.67 s of audio)
    warmup: bool = True                # capture the CUDA graphs at startup (~1.6 s)


@dataclass
class Settings:
    user_name: str = "Gabox"
    card: str = "umi"
    llm: LLMSettings = field(default_factory=LLMSettings)
    turns: TurnSettings = field(default_factory=TurnSettings)
    tts: TTSSettings = field(default_factory=TTSSettings)

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Settings":
        """Defaults, overridden by the YAML file if it exists."""
        if path is None:
            path = os.environ.get("UMI_SETTINGS") or DEFAULT_SETTINGS_FILE
        path = Path(path)
        settings = cls()
        if path.exists():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            _apply(settings, data, path.name)
        return settings


def _apply(obj, data: dict, where: str) -> None:
    if not isinstance(data, dict):
        raise ValueError(f"{where}: expected a mapping, got {type(data).__name__}")
    known = {f.name: f for f in fields(obj)}
    for key, value in data.items():
        if key not in known:
            raise ValueError(f"{where}: unknown setting '{key}' (known: {sorted(known)})")
        current = getattr(obj, key)
        if is_dataclass(current):
            _apply(current, value, f"{where}:{key}")
        else:
            setattr(obj, key, type(current)(value) if current is not None else value)
