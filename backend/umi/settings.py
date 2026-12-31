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
    lang_retry: bool = True            # rule 7: start again once if her first sentence is in the other language
    split_sentences: bool = False      # speak a segment sentence by sentence (contract section 2, B7)
    pause_for_voice_ms: int = 4000     # stop the LLM after the first segment, at most this long (B7; 0 = off)
    pause_until: str = "sentence"      # ...until the voice has made: "first_chunk" or the whole "sentence"
    time_note: bool = True             # rule 9: the local time in every request
    max_timers: int = 10               # contract section 8
    comfort_note: bool = False         # rule 11: when the user feels bad, remind her to comfort (the 4B brain needs it)
    max_history_chars: int = 36000     # conversation sent with each request; longer drops the oldest half, so it
    #                                    always fits run.llama_command's -c 16384 (0 = no limit)


@dataclass
class SleepSettings:
    """Stage E (S0): asleep she only listens for her name; she falls asleep by herself after a quiet spell."""

    after_min: float = 30.0            # no user turn for this long: she falls asleep (0 = never)
    wake_max_s: float = 3.0            # asleep, only sounds this short go to Whisper (her name, maybe a few words)


@dataclass
class TTSSettings:
    """Umi's voice (Stage B decision: Qwen3-TTS 0.6B Base through faster-qwen3-tts)."""

    model: str = "Qwen/Qwen3-TTS-12Hz-0.6B-Base"
    refs_dir: str = "voice/refs"       # relative to the repo root; contract section 1
    per_emotion: bool = True           # False: every sentence clones from the neutral clip
    chunk_size: int = 8                # codec steps per streamed chunk (8 ≈ 0.67 s of audio)
    first_chunk_size: int = 0          # codec steps in a sentence's first chunk; 0 = chunk_size (B7)
    warmup: bool = True                # capture the CUDA graphs at startup (~1.6 s)


@dataclass
class VADSettings:
    """Silero VAD on the CPU (B0). Thresholds from OpenAmika's dialog loop; the rest are guesses to
    tune in B7. The pauses come from ``turns`` (rule 4)."""

    threshold: float = 0.6             # speech starts when a window's probability reaches this
    neg_threshold: float = 0.45        # and goes on while it stays at or above this
    min_speech_ms: int = 64            # speech needed before speech_start (a click doesn't cut her off)
    pre_speech_ms: int = 200           # audio kept from just before speech_start (word onsets)
    tail_ms: int = 200                 # silence kept after the last speech in the utterance audio
    max_utterance_s: float = 30.0      # forced speech_end after this long
    fresh_after_ms: int = 500          # quiet for this long: the model forgets it (0 = never). PC, 2026-12-31: of 24
    #                                    clips of "Umi" it caught 18 when fresh, 4 to 8 after 20 s of quiet


@dataclass
class STTSettings:
    """Parakeet on the CPU hears the user; faster-whisper on the GPU listens for her name while she sleeps, and hears
    what Parakeet can't (docs/DECISIONS.md, 2026-12-31). ``engine: whisper`` is how it was before: Whisper for all."""

    engine: str = "parakeet"           # "parakeet" | "whisper"
    parakeet_dir: str = "models/parakeet"   # relative to the repo root; downloaded there when missing
    parakeet_threads: int = 4          # 8 were no faster on the PC
    model: str = "small"               # Whisper's; the settings below are also Whisper's (``warmup`` is for both)
    device: str = "cuda"
    compute_type: str = "int8_float16"
    beam_size: int = 1                 # greedy: fastest, and both models got every B0 word with it
    hotwords: str = "Umi"              # B0 wrote her name "UMI"
    warmup: bool = True                # the first transcribe in a process is slow (1.5 s, once 17 s)


@dataclass
class MemorySettings:
    """Her memory (docs/CONTRACTS.md section 7; C0 decision: MiniLM-L12, centered cosine)."""

    enabled: bool = True
    path: str = "data/memory.db"       # relative to the repo root; data/ is gitignored
    embed_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    embed_path: str = "models/embed/minilm"   # model files, downloaded here once (gitignored)
    device: str = "cuda"               # the CPU only with Gabox's OK (hard rule 2)
    top_k: int = 3                     # facts in the block, at most
    floor: float = 0.28                # centered cosine a fact needs to go into the block
    duplicate_threshold: float = 0.75  # raw cosine at which a new fact rewrites the old one
    forget_threshold: float = 0.6      # raw cosine a stored fact needs to match "#tool: forget ..."
    history_path: str = "data/history.json"   # her recent conversation (C5)
    history_turns: int = 10            # exchanges kept across restarts; 0 = start fresh each time


def _llama_command() -> list[str]:
    return ["tools/llama.cpp/llama-server.exe", "-m", "models/Qwen3.5-9B-Q4_K_M.gguf", "-c", "16384", "-ngl", "99",
            "--jinja", "--port", "8080", "--load-mode", "none", "--cache-ram", "0"]


@dataclass
class RunSettings:
    """umi-run (T6): starts llama-server and the core with no terminal, keeps them up, stops them on exit."""

    llama_command: list[str] = field(default_factory=_llama_command)   # paths relative to the repo root
    core_port: int = 8765
    status_port: int = 8766            # GET /status for the app
    logs_dir: str = "data/logs"        # relative to the repo root; data/ is gitignored
    start_timeout_s: float = 240.0     # the core loads her voice and hearing in ~35 s; a cold disk is slower
    restarts: int = 3                  # failed starts in a row before /status says "failed"
    check_every_s: float = 2.0         # crash and game checks (G2: paused within 10 s of a game starting)
    pause_for_games: bool = True       # T7: stop both while a game runs
    resume_after_s: float = 10.0       # back once no game has run for this long
    game_folders: list[str] = field(default_factory=list)   # extra game folders, besides the 4 launchers'


@dataclass
class Settings:
    user_name: str = "Gabox"
    card: str = "umi"
    voice: bool = True                 # False: the core loads no TTS / STT and runs text only
    llm: LLMSettings = field(default_factory=LLMSettings)
    turns: TurnSettings = field(default_factory=TurnSettings)
    tts: TTSSettings = field(default_factory=TTSSettings)
    vad: VADSettings = field(default_factory=VADSettings)
    stt: STTSettings = field(default_factory=STTSettings)
    memory: MemorySettings = field(default_factory=MemorySettings)
    run: RunSettings = field(default_factory=RunSettings)
    sleep: SleepSettings = field(default_factory=SleepSettings)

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
