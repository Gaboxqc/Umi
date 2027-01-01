# Umi: local AI companion (personal use)

@AGENTS.md

The rules, conventions and "never" list are in `AGENTS.md` (imported above). This file adds the repo map,
every command and the known gotchas.

## Current stage

**Next version: she runs your PC** (app control and a game pause). Tasks in `docs/tasks.md`, spec in
`docs/requirements.md` and `docs/design.md` (approved 2026-12-18; they replace the never-exported
BUILD_SPEC.md). Earlier stages: A (brain) 2026-11-28, B (voice) 2026-11-29, C (memory) and D (face)
2026-12-04; Stage E (desktop life) comes after this version, then the phone app. See `docs/DECISIONS.md`.
Start each session by stating the next unchecked task in `docs/tasks.md`.

## Repo map

```
backend/                 FastAPI core (Python 3.12, venv in backend/.venv)
  requirements.txt       fastapi, uvicorn, pyyaml, pytest, httpx, numpy, psutil, pycaw (Windows) (exact versions, as on the PC)
  requirements-dev.txt   ruff, mypy, pip-audit (settings in the root pyproject.toml)
  requirements-voice.txt GPU voice/hearing libraries with their pins (torch cu128 first)
  requirements-lock.txt  Every library at the PC's versions, for the installer (tools/installer)
  prompts/               Character card, system prompt template, reply grammar
  presets/8gb.yaml       Settings for an 8 GB card: the 4B brain, a shorter window, memory's embedder on the CPU
  umi/app.py          FastAPI app: loads the engines, GET /health, the /ws socket (one session each)
  umi/session.py      One connection's voice flow: mic → VAD → STT → turns → TTS → client (contract section 3)
  umi/reply_parser.py Streaming parser for the reply format
  umi/turns.py        Turn manager (turn rules 1-11) and LLM request building
  umi/engines/        Model engines: llm.py (llama-server client), tts.py (Qwen3-TTS voice; qwen_stream.py
                         streams it with a short first chunk),
                         vad.py (Silero, CPU), parakeet.py (hearing, CPU), stt.py (faster-whisper:
                         her name while she sleeps, and what Parakeet can't hear), embed.py (MiniLM-L12 for memory)
  umi/stt_carry.py    Keeps the user's words across a cut utterance (ported from OpenAmika)
  umi/tts_text.py     Text clean-up before speaking (ported from OpenAmika)
  umi/language.py     Spanish/English word-list detector (turn rule 7)
  umi/memory.py       Her memory: SQLite facts + vectors, near-duplicate rewrite, centered search (contract section 7)
  umi/history.py      Her recent conversation on disk (data/history.json), picked up after a restart (C5)
  umi/tools.py        Her local tools: #tool: timer / forget / open / close / switch / minimize_all / close_all / shutdown /
                         volume / mute_mic (section 8)
  umi/apps.py         The Start menu's apps (Get-StartApps, cached) and finding one by the name said (T2, D3)
  umi/pc.py           Her hands on the PC: open, switch, close apps; minimize all, close all, shutdown (ctypes; T2-T4)
  umi/audio.py        The PC's sound: main volume and the mic's mute (pycaw; T5)
  umi/run.py          umi-run: starts llama-server and the core hidden, restarts them, GET /status on 8766 (T6),
                         stops both while a game runs (T7)
  umi/games.py        Is a game running? Steam, Epic, Riot and Xbox app game folders; psutil process list (T7)
  umi/commands.py     Reads PC commands from the user's words before she answers (open, close, switch, all, shutdown,
                         volume, mute/unmute the mic)
  umi/wake.py         Asleep she listens only for her name: the ways Whisper writes "Umi" (Stage E, S0)
  umi/confirm.py      Actions that wait for a yes (shutdown, closing Steam/Epic): yes/cancel words, notes (T4, D2)
  umi/avatar.py       Her Live2D model for the app: GET /avatar, model files, banks with fallbacks (Stage D)
  umi/prompt.py       Card + template -> system prompt
  umi/settings.py     Settings defaults; overrides in backend/settings.yaml (optional)
  tests/                 pytest (conftest.py puts backend/ on the import path)
frontend/                Desktop app: React + Tailwind (Vite), packaged with Tauri 2 (B6)
  src/App.tsx            Her see-through window (Stage E S1): her figure, speech bubble, zoom; holds the core
                         connection, mic and voice, and feeds the chat window
  src/Chat.tsx           The chat in its own window (S3): status, subtitles, mic on/off, typing, stop, memories, timers
  src/Setup.tsx          The first start on another PC, in a window: questions, downloads, problems (lib/setup.ts)
  src/ui.tsx             What the windows share: her logo, the voice line, the icons (colors and fonts: src/index.css)
  src/Avatar.tsx         Her face: the Live2D model, or the emoji face and why there is none
  src/lib/               core.ts (WebSocket), mic.ts (capture), player.ts (audio.chunk playback), protocol.ts,
                         desktop.ts (Stage E: her place, the chat's place, her zoom), chatlink.ts (her window ↔ chat),
                         mutekey.ts (the key that turns her mic on or off from any window)
  src/lib/avatar/        Live2D (ported from OpenAmika): banks.ts, director.ts (emotion/state → motions),
                         lipsync.ts, live2d.ts (PixiJS + pixi-live2d-display stage)
  public/live2d/         Live2D runtime scripts, copied by tools/stage_d/setup_avatar.py (gitignored)
  public/fonts/          Her two typefaces, self-hosted (OFL.md)
  public/pcm-frames.js   AudioWorklet: mic → 16 kHz PCM16 20 ms frames
  src-tauri/             Tauri shell (Rust): her window, click-through timer, tray, starting umi-run, autostart
                         (Stage E S2-S6), the mute key; src/setup.rs: shows the setup's window and runs setup.ps1 hidden;
                         src/update.rs: installed copies update themselves from GitHub releases; icons, permissions
docs/quick-start.md      Guide for new users (its PDF is on the release page), pictures in docs/images/
docs/                    requirements, design, tasks, gate_review (current work); CONTRACTS, DECISIONS, STAGE_*_TASKS (history)
tools/stage_a/           Persona test harness, scenarios, mock server
tools/stage_b/           Stage B check scripts (stream_reply, stt_check, tts_check, speak_transcript, hearing_check,
                         voice_client)
tools/stage_c/           Stage C check scripts (embed_check: embedding models; memory_check: store and find
                         facts across a restart; memory_talk: typed conversation with the core: tell, ask, tools, list)
tools/pc/                PC checks for app control (open_check: find and open Start menu apps; windows_check:
                         close, switch, minimize all, close all; shutdown_check: countdown and cancel; audio_check: volume, mic mute;
                         games_check: game folders and the running game; spoken_commands_check: every command said
                         in her voice, heard by her own hearing and read by the core, nothing run;
                         mute_key_check: the mute key turns only her mic off, with another window in front)
tools/stage_e/           Stage E checks (sleep_check: sleep and wake with the running core; wake_check: his "Umi"
                         and false wakes; cost_check: VRAM, RAM, CPU, voice-to-voice on the desktop)
tools/installer/         The installer for other PCs: build.ps1 (stage.py collects the core, setup scripts and voice clips, then
                         Tauri builds the NSIS .exe), hooks.nsh, setup/ (runs on the first start there: setup.ps1 and
                         get_models.py download Python, libraries, llama.cpp, models and Mao, pinned in downloads.json, and tell the app's
                         setup window how it goes, "@umi {json}" lines; a card under 12 GB gets presets/8gb.yaml)
tools/stage_d/           Stage D: setup_avatar.py (placeholder Live2D model + runtime, textures scaled to 4096)
avatar/placeholder/      Her placeholder Live2D model (OpenAmika's, personal use, gitignored)
data/                    Her memory (memory.db) and conversation, local only (gitignored)
reference/OpenAmika/     Read-only clone of github.com/zeekk0/OpenAmika
models/                  GGUF and other model files
.github/workflows/ci.yml CI on every push to main and PR: ruff, mypy, pytest, tsc, vitest, pip/npm audit, gitleaks
pyproject.toml           Lint and type-check settings only (Umi is not a package)
AGENTS.md                Rules, conventions, never list (CLAUDE.md imports it)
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

# Everything at once, no terminal window (T6): llama-server + the core, restarted if one exits.
# Logs in data\logs\ (umi-run.log, llama-server.log, core.log); status at http://127.0.0.1:8766/status.
# Stop it from Task Manager (pythonw.exe): both children stop with it. The command line is run.llama_command
# in backend\settings.yaml. The two commands below still work by hand, for debugging.
cd backend; .venv\Scripts\pythonw.exe -m umi.run; cd ..

# The 8 GB version on this PC (Qwen3.5-4B-Q4_K_M.gguf in models\): same command, other settings
$env:UMI_SETTINGS = "$PWD\backend\presets\8gb.yaml"

# Local LLM server (llama.cpp, CUDA build)
# --load-mode none = no mmap (this build has no --no-mmap): saves ~3.5 GB of system RAM
# --cache-ram 0 = no host-RAM prompt cache (default 8 GB: it grew llama-server by ~4 GB in C7)
tools\llama.cpp\llama-server.exe -m models\Qwen3.5-9B-Q4_K_M.gguf -c 16384 -ngl 99 --jinja --port 8080 --load-mode none --cache-ram 0

# Stage A persona test
python tools\stage_a\persona_test.py --scenarios all
# The 8 GB version's 4B brain (its llama-server flags are in backend\presets\8gb.yaml), then ten more sad messages
python tools\stage_a\persona_test.py --scenarios all --runs 6 --comfort-note
python tools\stage_a\persona_test.py --scenarios comfort --runs 3 --comfort-note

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

# App control (T2): what names find in the Start menu, then open one for real
python tools\pc\open_check.py
python tools\pc\open_check.py --launch Steam
# T3: list windows and what "all" would touch (changes nothing), then each action
python tools\pc\windows_check.py
python tools\pc\windows_check.py --close Brave
# T4: start the 30 s shutdown countdown and cancel it after 5 s (--real: let it turn the PC off)
python tools\pc\shutdown_check.py
# T5: volume up, down, to 30 and back; then mute the mic for 10 s
python tools\pc\audio_check.py
python tools\pc\audio_check.py --mute 10
# T7: the game folders found, then watch for a game (start one from each launcher)
python tools\pc\games_check.py
python tools\pc\games_check.py --watch
# T8 (A1): 32 command phrasings said in her voice, heard by her own hearing, read by the core (runs nothing)
python tools\pc\spoken_commands_check.py

# N1: the mute key with another window in front (no models; the app built against the check's stand-in core, see the file)
python tools\pc\mute_key_check.py

# Stage E S0: sleep and wake with the running core ("a dormir", typing wakes her; --clip: a recording of "Umi")
python tools\stage_e\sleep_check.py
python tools\stage_e\sleep_check.py --clip "$HOME\Documents\Sound recordings\umi.m4a"
# S7: his "Umi" 20 times (10 Spanish, 10 English) and 10 sentences without it; then an hour asleep in the app
python tools\stage_e\wake_check.py --names umi20.m4a --others frases.m4a
python tools\stage_e\wake_check.py --log "2026-12-30 14:00" --minutes 60
# S8: with the app and umi-run running; leave her alone, then talk to her
python tools\stage_e\cost_check.py --minutes 5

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
npm run tauri dev          # opens her window; starts umi-run itself if nothing answers on 8766 (Stage E S5;
                           # the repo is the build folder, or set UMI_HOME). Quit (tray) stops what it started.
cd src-tauri; cargo test --lib; cd ..   # the shell's tests (click-through boxes)
npm test                   # player and avatar unit tests (vitest)
npm run tauri build        # her window only, for this PC (it runs the core from this repo)
cd ..
# The installer for another PC (its first start downloads 12-15 GB): src-tauri\target\release\bundle\nsis\Umi_*_x64-setup.exe
# It signs the update with ~\.umi\updater.key and writes latest.json; how to publish: top of build.ps1.
powershell -ExecutionPolicy Bypass -File tools\installer\build.ps1
# When the libraries or downloads change: bump tools\installer\setup\version.txt, so installed copies run the setup again.
```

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
