# Umi

**A fully offline anime AI companion for a Windows PC.** Umi talks and listens in Spanish and English,
remembers what you tell her, shows her feelings on a Live2D face, and (soon) lives on your desktop.
Every model runs on your own GPU: no cloud APIs, no API keys, no telemetry.

> Personal project, built for one PC (NVIDIA 12 GB VRAM, 16 GB RAM, Windows 11). It works end to end,
> and there is a test installer for other PCs with an NVIDIA card of 12 GB or more
> ([releases](https://github.com/Gaboxqc/Umi/releases)).

## What she can do

- **Talk.** A local LLM (Qwen3.5-9B through llama.cpp) writes short, in-character replies. Each sentence
  carries one of ten emotions (`happy`, `teasing`, `flustered`, `worried`...), which drives both her
  voice and her face.
- **Speak.** Qwen3-TTS clones her voice from one reference clip per emotion and language, streamed
  sentence by sentence so she starts speaking before the reply is finished.
- **Listen.** Silero VAD finds when you speak, faster-whisper turns it into text, and you can interrupt
  her mid-sentence (barge-in): she stops, and her history keeps only what she actually said.
- **Remember.** Facts about you go into a local SQLite store with multilingual embeddings. The few that
  matter to what you just said are brought back into the conversation. Recent conversation survives a
  restart, and you can make her forget anything, by voice or from the memories panel.
- **Use small tools.** Timers ("remind me at 18:30") and forgetting, only when you ask for them.
- **Show a face.** A Live2D avatar with an expression and motion per emotion, lip sync, and visible
  listening, thinking, speaking and idle states.
- **Stay in her language.** She answers in the language you used, Spanish or English.

Measured on the target PC: about **2.3 s from the end of your sentence to her first word**,
**59 fps** while she speaks, and **about 9.7 GB of VRAM** for all her models together.

## How it works

```
 mic ──► Tauri + React app ──WebSocket──► FastAPI core (Python 3.12)
 speakers ◄──  Live2D face  ◄───────────  VAD → Whisper → turn manager → LLM → TTS
                                                   │                 │
                                            memory (SQLite +    llama-server
                                            MiniLM embeddings)  (Qwen3.5-9B GGUF)
```

- `backend/`: the core. FastAPI with one WebSocket session per connection, the model engines
  (`umi/engines/`), the turn manager, the reply parser, memory, tools and the avatar server.
- `backend/prompts/`: her character card (`umi.card.yaml`), system prompt template and the reply grammar
  that keeps the LLM in the tagged format.
- `frontend/`: the desktop app, React + Tailwind (Vite) packaged with Tauri 2: mic capture, audio
  playback, subtitles, typing, the memories panel and the Live2D stage.
- `tools/`: check scripts for each build stage (persona test, voice and hearing checks, memory checks,
  avatar setup).
- `docs/`: the contracts every part follows (`CONTRACTS.md`), the decisions log with every measurement
  (`DECISIONS.md`), and one task file per stage.

## Status

Umi is built in lettered stages, each with a gate that has to pass on the real PC:

| Stage | Goal | Status |
| --- | --- | --- |
| A | Prove the brain (persona, reply format, languages) | Passed 2026-11-28 |
| B | Give her a voice (speech in and out, barge-in) | Passed 2026-11-29 |
| C | Let her remember (memory, history, timers, forgetting) | Passed 2026-12-04 |
| D | Give her a face (Live2D, emotions, lip sync) | Passed 2026-12-04 |
| E | Let her live on the desktop (transparent window, tray, sleep and gaming modes, wake word, start with Windows) | Next, after the PC control version |
| Next version | She runs your PC: open, close and switch apps, volume, mic mute, shutdown, pause while you game | In progress |

See [`docs/tasks.md`](docs/tasks.md) for the current work ([requirements](docs/requirements.md), [design](docs/design.md)) and
[`docs/DECISIONS.md`](docs/DECISIONS.md) for how each stage went.

## Running it

To try her on another PC, use the installer from [releases](https://github.com/Gaboxqc/Umi/releases): it needs Windows 11, an
NVIDIA card with 12 GB, 30 GB free, and downloads about 13 GB on the first start. The rest of this section is for
developers.

You need Windows 11, an NVIDIA GPU with 12 GB of VRAM, Python 3.12 (not 3.13), Node.js LTS, Rust with the
MSVC build tools, and a CUDA build of llama.cpp in `tools\llama.cpp\`. Models are downloaded into
`models\` and never committed. All commands run from the repo root in PowerShell.

```powershell
# 1. Backend
py -3.12 -m venv backend\.venv
backend\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
pip install torch==2.11.0 torchaudio==2.11.0 --index-url https://download.pytorch.org/whl/cu128
pip install -r backend\requirements-voice.txt

# 2. Her voice reference clips (once) and her placeholder face (once)
python tools\stage_b\tts_check.py design --out voice\refs
python tools\stage_d\setup_avatar.py --accept-license

# 3. The LLM server
tools\llama.cpp\llama-server.exe -m models\Qwen3.5-9B-Q4_K_M.gguf -c 16384 -ngl 99 --jinja --port 8080 --load-mode none --cache-ram 0

# 4. The core (loads voice and hearing, ~35 s); check http://127.0.0.1:8765/health
python -m uvicorn umi.app:app --app-dir backend --port 8765

# 5. The app
cd frontend
npm install
npm run tauri dev
```

To skip her voice and hearing, set `voice: false` in `backend\settings.yaml` and type to her instead.
`CLAUDE.md` has the full command list, including every stage's check scripts.

## Development

```powershell
pip install -r backend\requirements-dev.txt
python -m pytest backend\tests -q
ruff check
mypy
cd frontend; npm test
```

CI (GitHub Actions, Windows runners) runs ruff, mypy, pytest, the TypeScript build, vitest, `pip-audit`,
`npm audit` and gitleaks on every push to `main` and every pull request. GPU checks stay manual on the PC.

Ground rules for changes live in [`AGENTS.md`](AGENTS.md): everything stays local, all models must fit in
about 11 GB of VRAM together, and any change to emotions, the reply format, WebSocket messages or the
character card updates [`docs/CONTRACTS.md`](docs/CONTRACTS.md) first.

## Credits

Parts of Umi are adapted from [OpenAmika](https://github.com/zeekk0/OpenAmika) (MIT, (c) 2026 MekaHime
Inc.); every adapted file names its source. See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
The Live2D placeholder model and the Cubism runtime are downloaded locally by the setup script and are not
part of this repository. Umi's name, personality and voice are her own.

## License

Umi's code is under the [MIT License](LICENSE). Models, voices and Live2D files downloaded by the setup
scripts keep their own licenses.
