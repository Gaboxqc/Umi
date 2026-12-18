# Umi: local AI companion (personal use)

Umi is a fully offline anime AI companion for one Windows PC. She talks, listens, remembers,
reacts with a Live2D avatar, and lives on the desktop. It is a new project started on 2026-11-28
(FastAPI + WebSockets backend, React + Tauri frontend later) and ports selected parts of
OpenAmika (MIT). Lessons from the earlier companion attempt are kept under "Known gotchas".

- Full spec: `docs/BUILD_SPEC.md` (read the section you need; don't load all of it every time)
- Contracts (source of truth for formats and messages): `docs/CONTRACTS.md`
- Decisions log: `docs/DECISIONS.md`

## Current stage

**Stage E** (task list `docs/STAGE_E_TASKS.md`, a draft written without `docs/BUILD_SPEC.md`: review it against
the spec once exported). Stage D (give her a face) passed on 2026-12-04: Live2D face with emotions, lip sync and
states, 2.31 s voice-to-voice, 59 fps, her models 9.7 GB VRAM; Gabox rated it 4-5/5. Stage C (let her remember)
passed on 2026-12-04, Stage B (give her a voice) on 2026-11-29 (voice 4/5), Stage A (prove the brain) on
2026-11-28 with Qwen3.5-9B. See `docs/DECISIONS.md`.
Update this line when a stage gate passes (A → B → C → D → E).

Stages are lettered A–E. The earlier attempt's "Phases 1–12" are history; never mix the two.

## Hard rules

1. **Fully local.** No cloud model APIs, no API keys, no telemetry. Internet is allowed only to
   download models, plus optional extras (weather, Google) that stay off by default.
2. **Target PC:** NVIDIA 12 GB VRAM, 16 GB system RAM, Windows 11. All models loaded together must
   fit in about 11 GB of VRAM. Don't move a model to the CPU without asking: system RAM is tight.
3. **Python 3.12** for the backend. Not 3.13 (it broke Coqui TTS and pipwin before).
4. **Contracts first.** If a change touches the emotion list, reply format, WebSocket events or the
   character card, update `docs/CONTRACTS.md` first, then the code, in the same change.
5. **OpenAmika is reference only.** It lives in `reference/OpenAmika/` (gitignored). Never import
   from it. When porting, copy into `backend/` and start the file with:
   `# Adapted from OpenAmika <original path> (MIT, (c) 2026 MekaHime Inc.)`
   Bring the matching tests from `reference/OpenAmika/tests/` and keep `THIRD_PARTY_NOTICES.md` current.
6. **No borrowed identities.** Never put Amika's or Hana's names, art or voice into Umi's code,
   prompts or committed assets. A placeholder avatar may live in `avatar/placeholder/` (gitignored).
7. **Prompts use `{{placeholders}}` filled with `str.replace`**, never `str.format()`: prompts
   contain JSON-like braces.
8. Models, binaries and results never go into git: `models/`, `tools/llama.cpp/`, `reference/`,
   `avatar/placeholder/`, `tools/stage_a/results/`, `tools/stage_c/results/`. Her memory in `data/` stays local too.

## Repo map

```
backend/                 FastAPI core (Python 3.12, venv in backend/.venv)
  requirements.txt       fastapi, uvicorn, pyyaml, pytest, httpx, numpy (exact versions, as on the PC)
  requirements-dev.txt   ruff, mypy, pip-audit (settings in the root pyproject.toml)
  requirements-voice.txt GPU voice/hearing libraries with their pins (torch cu128 first)
  prompts/               Character card, system prompt template, reply grammar
  umi/app.py          FastAPI app: loads the engines, GET /health, the /ws socket (one session each)
  umi/session.py      One connection's voice flow: mic → VAD → STT → turns → TTS → client (contract section 3)
  umi/reply_parser.py Streaming parser for the reply format
  umi/turns.py        Turn manager (turn rules 1-8) and LLM request building
  umi/engines/        Model engines: llm.py (llama-server client), tts.py (Qwen3-TTS voice; qwen_stream.py
                         streams it with a short first chunk),
                         vad.py (Silero, CPU), stt.py (faster-whisper), embed.py (MiniLM-L12 for memory)
  umi/stt_carry.py    Keeps the user's words across a cut utterance (ported from OpenAmika)
  umi/tts_text.py     Text clean-up before speaking (ported from OpenAmika)
  umi/language.py     Spanish/English word-list detector (turn rule 7)
  umi/memory.py       Her memory: SQLite facts + vectors, near-duplicate rewrite, centered search (contract section 7)
  umi/history.py      Her recent conversation on disk (data/history.json), picked up after a restart (C5)
  umi/tools.py        Her local tools: #tool: timer / forget (contract section 8)
  umi/avatar.py       Her Live2D model for the app: GET /avatar, model files, banks with fallbacks (Stage D)
  umi/prompt.py       Card + template -> system prompt
  umi/settings.py     Settings defaults; overrides in backend/settings.yaml (optional)
  tests/                 pytest (conftest.py puts backend/ on the import path)
frontend/                Desktop app: React + Tailwind (Vite), packaged with Tauri 2 (B6)
  src/App.tsx            The window: status, subtitles, mic on/off, typing, stop, memories panel, timers,
                         the hidden-capture spike
  src/Avatar.tsx         Her face: the Live2D model, or the emoji face and why there is none
  src/lib/               core.ts (WebSocket), mic.ts (capture), player.ts (audio.chunk playback), protocol.ts
  src/lib/avatar/        Live2D (ported from OpenAmika): banks.ts, director.ts (emotion/state → motions),
                         lipsync.ts, live2d.ts (PixiJS + pixi-live2d-display stage)
  public/live2d/         Live2D runtime scripts, copied by tools/stage_d/setup_avatar.py (gitignored)
  public/pcm-frames.js   AudioWorklet: mic → 16 kHz PCM16 20 ms frames
  src-tauri/             Tauri shell (Rust); window, icons, permissions
docs/                    BUILD_SPEC, CONTRACTS, DECISIONS, STAGE_*_TASKS
tools/stage_a/           Persona test harness, scenarios, mock server
tools/stage_b/           Stage B check scripts (stream_reply, stt_check, tts_check, speak_transcript, hearing_check,
                         voice_client)
tools/stage_c/           Stage C check scripts (embed_check: embedding models; memory_check: store and find
                         facts across a restart; memory_talk: typed conversation with the core: tell, ask, tools, list)
tools/stage_d/           Stage D: setup_avatar.py (placeholder Live2D model + runtime, textures scaled to 4096)
avatar/placeholder/      Her placeholder Live2D model (OpenAmika's, personal use, gitignored)
data/                    Her memory (memory.db) and conversation, local only (gitignored)
reference/OpenAmika/     Read-only clone of github.com/zeekk0/OpenAmika
models/                  GGUF and other model files
.github/workflows/ci.yml CI on every push to main and PR: ruff, mypy, pytest, tsc, vitest, pip/npm audit, gitleaks
pyproject.toml           Lint and type-check settings only (Umi is not a package)
voice/refs/              Umi's reference clips, one per emotion and language (local, gitignored)
voice/samples/           Listening samples from the check scripts (local, gitignored)
```

Keep this map current when you add a top-level module or entry point.

## Commands (PowerShell)

```powershell
# Backend venv (3.12)
py -3.12 -m venv backend\.venv
backend\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt

# Local LLM server (llama.cpp, CUDA build)
# --load-mode none = no mmap (this build has no --no-mmap): saves ~3.5 GB of system RAM
# --cache-ram 0 = no host-RAM prompt cache (default 8 GB: it grew llama-server by ~4 GB in C7)
tools\llama.cpp\llama-server.exe -m models\Qwen3.5-9B-Q4_K_M.gguf -c 16384 -ngl 99 --jinja --port 8080 --load-mode none --cache-ram 0

# Stage A persona test
python tools\stage_a\persona_test.py --scenarios all

# Harness self-check without a model
python tools\stage_a\mock_llama_server.py --port 8099
python tools\stage_a\persona_test.py --server http://127.0.0.1:8099 --scenarios smoke

# Backend core (from the repo root, venv active; loads her voice and hearing, ~35 s)
python -m uvicorn umi.app:app --app-dir backend --port 8765
# check: http://127.0.0.1:8765/health   (voice: false in backend\settings.yaml = text only)

# Spoken exchange with the running core (clips from hearing_check make)
python tools\stage_b\voice_client.py voice\samples\hearing\es_single.wav voice\samples\hearing\en_single.wav

# Stream one reply through the LLM engine and parser (B1 check; works with the mock server too)
python tools\stage_b\stream_reply.py "Hola Umi, ¿cómo estás?"

# Voice (GPU libraries, then her reference clips once, then a spoken transcript)
pip install torch==2.11.0 torchaudio==2.11.0 --index-url https://download.pytorch.org/whl/cu128
pip install -r backend\requirements-voice.txt
python tools\stage_b\tts_check.py design --out voice\refs        # 1.7B, alone on the GPU, once
python tools\stage_b\speak_transcript.py --out $env:TEMP\umi_transcript

# Hearing (VAD + speech-to-text) on clips in her voice with known words and gaps
python tools\stage_b\hearing_check.py make --out voice\samples\hearing
python tools\stage_b\hearing_check.py run --clips voice\samples\hearing

# Embedding models for her memory (C0; llama-server running, downloads into models\embed\ once)
python tools\stage_c\embed_check.py
# Her memory across a restart (C1): two processes, then clean up the check's own file
python tools\stage_c\memory_check.py save
python tools\stage_c\memory_check.py find
python tools\stage_c\memory_check.py clean

# Her face (Stage D): the placeholder Live2D model and the Live2D runtime, once
python tools\stage_d\setup_avatar.py --accept-license
python tools\stage_d\setup_avatar.py --check

# Tests
python -m pytest backend\tests -q

# Lint, type check, dependency audit (CI runs these too: .github/workflows/ci.yml)
pip install -r backend\requirements-dev.txt
ruff check
mypy
pip-audit -r backend\requirements.txt
```

```powershell
# Desktop app (needs Node.js LTS, Rust with the MSVC build tools; WebView2 ships with Windows 11)
cd frontend
npm install
npm run tauri dev          # opens the Umi window; start llama-server and the core first
npm test                   # player and avatar unit tests (vitest)
npm run tauri build        # installer in src-tauri\target\release\bundle\nsis
```

## Working style

- Start each session by stating the current stage and the next unchecked task in its task file.
- Do one task at a time. When a task's "done when" check passes, tick it in the task file.
- Before changing code, read the relevant part of `docs/CONTRACTS.md` and the existing module.
- When showing code in chat, show complete files rather than fragments.
- Gabox writes in Spanish or English; answer in the language he used.
- Windows paths and PowerShell commands.
- Log any real decision (a model choice, a changed threshold, a dropped feature) in `docs/DECISIONS.md`.

## Known gotchas (from the earlier companion attempt)

- `str.format()` breaks on JSON braces inside prompts: use `{{name}}` + `str.replace`.
- A stale `__pycache__` can hide your edits: clear it when behavior doesn't match the code.
- Never call `asyncio.run()` inside FastAPI: use `asyncio.create_task()` or lifespan handlers.
- After writing a WAV into a `BytesIO`, call `seek(0)` before reading it.
- Piper's `synthesize()` yields `AudioChunk` objects with float32 audio: convert to int16 yourself.
- The Tauri tray icon fires on both mouse down and up: filter for `MouseButtonState::Up`.
- kokoro-onnx hit Windows permission errors: keep model files inside the app folder.
- faster-whisper 1.2.1 breaks with PyAV 19 (`metadata_errors`): keep `av==15.1.0`.
- faster-qwen3-tts / qwen-tts-hf break with transformers 5.24 (`upsample` has no setter): keep
  `transformers==5.15.1`. Don't install upstream `qwen-tts` next to it. torchaudio must be the cu128 build.
- Qwen3-TTS samples, so a short line can occasionally run to `max_new_tokens`: always cap it by text length.
- Qwen3.5 has a thinking mode: always send `chat_template_kwargs: {"enable_thinking": false}`
  for chat turns, and strip any `<think>...</think>` defensively.

## Definition of done (any task)

- Its "done when" check in the stage task file passes.
- `python -m pytest backend\tests -q` passes, and so do `ruff check` and `mypy` (CI checks all three).
- Contracts are unchanged, or `docs/CONTRACTS.md` was updated in the same change.
- Ported code carries the OpenAmika header and its tests.
