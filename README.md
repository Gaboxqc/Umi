# Umi

**A fully offline anime AI companion for a Windows PC.** Umi talks and listens in Spanish and English,
remembers what you tell her, shows her feelings on a Live2D face, runs your PC when you ask, and lives on your
desktop. Every model runs on your own GPU: no cloud APIs, no API keys, no telemetry.

**[Download the test version](https://github.com/Gaboxqc/Umi/releases)** ·
**[Quick start guide](docs/quick-start.md)**

![Umi beside her chat: asked to open Steam, she says it is opening](docs/images/umi-chat.png)

> Personal project, built on one PC (NVIDIA 12 GB VRAM, 16 GB RAM, Windows 11). It works end to end there. The
> installer for other PCs is a first test version.

## What she can do

- **Talk.** A local LLM (Qwen3.5-9B through llama.cpp) writes short, in-character replies. Each sentence
  carries one of ten emotions (`happy`, `teasing`, `flustered`, `worried`...), which drives both her
  voice and her face.
- **Speak.** Qwen3-TTS clones her voice from one reference clip per emotion and language, streamed
  sentence by sentence so she starts speaking before the reply is finished.
- **Listen.** Silero VAD finds when you speak, Parakeet turns it into text (Whisper listens for her name while she sleeps), and you can interrupt
  her mid-sentence (barge-in): she stops, and her history keeps only what she actually said.
- **Remember.** Facts about you go into a local SQLite store with multilingual embeddings. The few that
  matter to what you just said are brought back into the conversation. Recent conversation survives a
  restart, and you can make her forget anything, by voice or from the memories panel.
- **Run your PC.** Open, close and switch apps, minimize or close all windows, change the volume, mute your mic for
  a while, turn off the PC. Only your own words can trigger an action, and she asks first before turning off the PC or
  closing Steam or Epic Games Launcher.
- **Live on your desktop.** A see-through window you can drag anywhere and zoom with the mouse wheel, a speech
  bubble, a chat in its own window, and a tray icon. Clicks around her reach the desktop.
  A key you choose turns her mic on or off from any window, and other apps still hear you.
- **Sleep and wake.** Asleep, she listens only for her name. She can start with Windows, asleep.
- **Get out of the way of games.** While a Steam, Epic, Riot or Xbox game runs, her models are unloaded.
- **Keep time.** Timers ("remind me at 18:30"), only when you ask for them.
- **Show a face.** A Live2D avatar with an expression and motion per emotion, lip sync, and visible
  listening, thinking, speaking and idle states.
- **Stay in her language.** She answers in the language you used, Spanish or English.

Measured on the target PC: about **2 s from the end of your sentence to her first word**,
**59 fps** while she speaks, and **about 9.7 GB of VRAM** for all her models together.

## How it works

```
 mic ──► Tauri + React app ──WebSocket──► FastAPI core (Python 3.12)
 speakers ◄──  Live2D face  ◄───────────  VAD → Parakeet → turn manager → LLM → TTS
                                                   │                 │
                                            memory (SQLite +    llama-server
                                            MiniLM embeddings)  (Qwen3.5-9B GGUF)
```

The app starts `umi-run`, a small supervisor that runs the core and llama-server hidden, restarts them if one exits,
and stops both while a game runs.

- `backend/`: the core. FastAPI with one WebSocket session per connection, the model engines
  (`umi/engines/`), the turn manager, the reply parser, memory, PC commands, tools, the avatar server and `umi-run`.
- `backend/prompts/`: her character card (`umi.card.yaml`), system prompt template and the reply grammar
  that keeps the LLM in the tagged format.
- `frontend/`: the desktop app, React + Tailwind (Vite) packaged with Tauri 2: her window and tray icon, mic
  capture, audio playback, the chat, the memories panel and the Live2D stage.
- `tools/`: check scripts for each build stage (persona test, voice, hearing, memory, PC control, desktop),
  the avatar setup and the installer (`tools/installer/`).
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
| PC control | She runs your PC: open, close and switch apps, volume, mic mute, shutdown, pause while you game | Built, last checks by a tester pending |
| E | Let her live on the desktop (transparent window, tray, sleep, waking to her name, start with Windows) | Built, last checks by a tester pending |

Next: the results of the first test on another PC, then a phone app. See [`docs/tasks.md`](docs/tasks.md) and
[`docs/stage_e/tasks.md`](docs/stage_e/tasks.md) for the open checks, and [`docs/DECISIONS.md`](docs/DECISIONS.md) for
how each stage went.

## Installing her

Get the installer from [releases](https://github.com/Gaboxqc/Umi/releases) and follow the
[quick start guide](docs/quick-start.md). It needs Windows 11, an NVIDIA card with 8 GB or more and
30 GB free, and downloads 12 to 15 GB on the first start. The setup picks the version for the card: with 8 GB she keeps
her voice but gets a smaller brain (Qwen3.5-4B, [`backend/presets/8gb.yaml`](backend/presets/8gb.yaml)).
After that she downloads new releases by herself, and installs one when you click “Update now” in the chat.

## Running from source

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

# 3. The app. It starts umi-run, which starts llama-server and the core (starting can take a few minutes)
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
The Live2D models and the Cubism runtime are not part of this repository. Umi's name, personality and voice are her own.

The character in the pictures is Mao, the installer's example face until Umi has her own. This content uses sample data
owned and copyrighted by Live2D Inc.

## License

Umi's code is under the [MIT License](LICENSE). Models, voices and Live2D files downloaded by the setup
scripts keep their own licenses.
