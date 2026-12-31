# Umi design: next version ("she runs your PC")

Status: approved by Gabox on 2026-12-18 (Phase 2, step 2). Implements `docs/requirements.md` (A = commands,
G = game pause, E = E0 fix). Message formats land in `docs/CONTRACTS.md` (v0.7) with the code that uses them.

## Architecture

```
            ┌──────────────── umi-run (new, Python, no window) ─────────────────┐
            │  starts / stops ──► llama-server (hidden)                          │
            │  starts / stops ──► core: FastAPI /ws (hidden)                     │
            │  game watcher: polls processes every 3 s                           │
            │  GET 127.0.0.1:8764/status  {"state": "starting|running|paused"}   │
            └────────────────────────────────────────────────────────────────────┘
Tauri app ──/ws──► core: session → turns → LLM → #tool: lines → umi/pc.py (Windows APIs)
          ──/status (every 2 s)──► umi-run: "paused" shows her asleep, stops drawing her
```

- **Core** (existing) gains `umi/pc.py`: the PC actions behind the new tools, and `umi/apps.py`: the
  Start menu index and name matching. The session gains one pending confirmation and one mute timer.
- **umi-run** (new, `backend/umi/run.py`, started once with `pythonw -m umi.run`): the only owner of
  llama-server and the core. It replaces the two terminals and frees the GPU during games.
- **Tauri app** (existing) shows the pause, the mic-mute countdown and an "unmute" button.
- Nothing new on the GPU (R2). New dependency: `pycaw` (Windows Core Audio; brings `comtypes`). `psutil`
  moves from `requirements-voice.txt` to `requirements.txt`. Everything else is stdlib and `ctypes`.

## Decisions (2 options each, pick in bold)

### D1. How a spoken command becomes an action

| | A. The LLM writes `#tool:` lines (as `timer` / `forget`) | B. A rule-based parser reads the transcript before the LLM |
| --- | --- | --- |
| + | Any phrasing in both languages; her reply and the action stay in step; reuses rule 6 (only protected, finished turns run tools) and the "user's words ask for it" gate | Exact and instant; no LLM mistakes |
| − | The 9B can pick the wrong tool or argument; needs persona probes | Rigid phrasing ("abre" works, "¿me abres...?" may not); a second language layer to keep up |

**Update 2026-12-19 (Gabox's choice after the T4 PC runs):** B, with A as the fallback. The core reads the command in the user's words before she answers (`umi/commands.py`), acts, and tells her in a note. Her tool lines only run when the words hold no command the reader knows. See DECISIONS.

**Pick A**, guarded the same way as today's tools: a tool runs only if the user's words in that turn hold
a matching command word (open/abre, close/cierra, cambia/switch, minimiza, volumen, silencia/mute,
apaga/turn off). The persona test gains probes for each command and for "talks about an app but asks for
nothing" (must run no tool).

New tools (contract section 8): `open <app>`, `close <app>`, `switch <app>`, `minimize_all`,
`close_all`, `volume <0-100 | up | down>`, `mute_mic <duration>`, `shutdown`.

### D2. Asking before risky actions

| | A. The core holds the action and decides yes/no from his next words | B. The LLM handles the whole dialogue |
| --- | --- | --- |
| + | Deterministic, testable; a misheard "yes" can't invent an action | Natural |
| − | Word lists for yes/no in two languages | The 9B could run the action without a yes |

**Pick A.** `shutdown`, and `close` of Steam or Epic Games Launcher, become a *pending action* (one at a
time, expires after 20 s). She says her own line asking. His next turn: a yes word (sí, dale, claro, yes,
do it) runs it; anything else cancels it and the turn goes on as normal. Shutdown runs
`shutdown /s /t 30` and she announces it; "cancela / cancel / no" within 30 s runs `shutdown /a`.
A `mute_mic` with no duration runs nothing; a bracketed note makes her ask how long (A9).

### D3. Finding apps by name

| | A. `Get-StartApps` (PowerShell): every Start menu app with its AppID | B. Read the Start menu `.lnk` files |
| --- | --- | --- |
| + | Includes Store apps (the Xbox app); one launch path: `explorer shell:AppsFolder\<AppID>` | No PowerShell; fast |
| − | ~1 s to run: cache it | Misses Store apps; `.lnk` parsing |

**Pick A**, cached at start and refreshed when a name isn't found. Matching: lowercase, accents and
"launcher"/"app" removed, then `difflib` ratio; best ≥ 0.75 and ahead of the second by 0.1, else she
asks which (two fit) or says she didn't find it (none). Already running (a visible window whose process
matches) → switch to it instead (A7). The AppID is passed as one argument to `explorer.exe`, never through
a shell string.

### D4. Windows actions

| Action | How |
| --- | --- |
| close `<app>` | `WM_CLOSE` to the app's top-level windows (like clicking X; apps may ask to save) |
| switch | `SetForegroundWindow`, with the usual Alt-key workaround for Windows' focus lock |
| minimize all / close all | Enumerate visible top-level windows; skip Umi's window and anything owned by umi-run's processes (A8); minimize or `WM_CLOSE` |
| volume | `pycaw` on the default output endpoint (master volume) |
| mute mic | `pycaw` `SetMute` on the default capture endpoint; the core's timer unmutes; app button `mic.unmute` |

| | A. `pycaw` + `ctypes` | B. `pywin32` + `pycaw` |
| --- | --- | --- |
| + | One small dependency | Friendlier window APIs |
| − | A few `ctypes` signatures by hand | ~10 MB extra; post-install quirks in venvs |

**Pick A.**

### D5. Freeing the GPU during games

| | A. umi-run stops llama-server and the core (processes exit) | B. The core unloads its models in place; llama-server router mode `/models/unload` |
| --- | --- | --- |
| + | Every byte of VRAM back for sure (G2 < 0.5 GB); simple | Faster resume |
| − | ~40 s to come back (G4 allows 60 s) | CUDA contexts keep ~0.3-0.5 GB each; router mode still changing between builds |

**Pick A.** A game = a running process whose exe is under: Steam library `steamapps\common` folders
(from `libraryfolders.vdf`), Epic install folders (from its manifests), `Riot Games\<game>` (not
`Riot Client`), and `XboxGames\*\Content` on any drive; extra folders in settings. Excluded:
`Steamworks Shared`, crash reporters and anti-cheat helpers by a short list. Paused within 10 s of a game
starting (polling every 3 s, then stop); resumed when no game has run for 10 s.

## Data model

No database change. In memory only: the app index (name, AppID), the pending action (tool, argument,
expires at), the mute timer (ends at), umi-run's state. Settings gain `pc:` (confirm list, yes/no words
override, extra game folders, poll interval) and `run:` (llama-server command line, ports).

## API contracts (draft; final text goes in CONTRACTS.md v0.7)

- Section 8 tools as in D1; each logs `pc: <tool> <arg> → ok | refused | failed (<why>)` with the words (A10).
- New core → app messages: `mic.muted` `{until}` and `mic.unmuted`; app → core: `mic.unmute`.
- umi-run `GET /status` → `{"state": "starting" | "running" | "paused", "game": "<exe name>" | null}`.
  Same Origin rule as `/ws`; 127.0.0.1 only.

## Auth

None, by design: one user on one PC. The guard is the network edge: everything listens on 127.0.0.1, and
`/ws` and `/status` refuse other sites' pages (the Origin check from PR 8).

## Error cases

| Case | What happens |
| --- | --- |
| App not found / two fit | She says so / asks which (A6) |
| Windows refuses focus or close | She says it didn't work; logged (A11) |
| Pending action expires or he says something else | Cancelled silently, logged |
| Mute and the core crashes | umi-run unmutes the mic when it restarts the core, if she had muted it (`data/mic_muted`); a mute made in Windows stays |
| Game starts mid-reply | Reply cut, core stopped; history already on disk (C5) |
| llama-server or core won't start | umi-run retries 3 times, then `/status` = `failed` with the reason; the app shows it |
| Game detection misses a game | Pause doesn't happen; extra folder in settings |

## Security risks

1. **Misheard or injected commands.** Only his words in that turn can trigger a tool; proactive turns and
   her own words can't; shutdown and closing launchers need a yes. TV audio saying "close all windows" can
   still close windows: accepted by Gabox (close-all runs without asking).
2. **Command injection.** No user text ever reaches a shell: apps launch by AppID from the index only,
   window actions go through APIs, `shutdown` has fixed arguments.
3. **Local web pages.** Origin checks on `/ws` and `/status`; no CORS write routes.
4. **umi-run kills processes.** It only stops the two processes it started (by PID), never by name.
5. **Logs** hold his commands: they stay in `data/` (gitignored), like her memory.
