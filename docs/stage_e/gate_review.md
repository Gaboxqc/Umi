# Gate review: Stage E "she lives on the desktop" (S9)

Every acceptance criterion in `docs/stage_e/requirements.md`, with what shows it. PC checks ran on Gabox's PC
through a Remote Control session before merging (his rule: no untested code on `main`).
Status: **PASS**, **WAIVED** (Gabox's choice), or **OPEN** (still to check). Stage E passes when every row
has evidence and Gabox approves this page.

## Desktop (stories 1-4)

| # | Criterion | Evidence | Status |
| --- | --- | --- | --- |
| D1 | No frame, no background, above normal windows, only her figure and the bubble | PC (S1, 2026-12-30): the window is topmost, layered and see-through, has no frame and is not in the taskbar | PASS |
| D2 | Clicks outside her figure reach the window behind | PC (S2): a click next to her reached the window behind (Notepad, opened by the check, not his) | PASS (scripted); OPEN: his click on a desktop icon |
| D3 | Dragging moves her; place and size kept after a restart | Tests (`desktop.test.ts`, 6); PC: her place was the same after the app restarted | PASS (restart); OPEN: his drag |
| D4 | The chat opens and closes from a click on her, one `/ws` session | PC (S3): the chat widens the window to the side with more room, ✕ closes it, no reconnect | PASS; OPEN: open and close while she talks |
| D5 | The bubble shows her sentence, gone about 4 s after she stops | Code: cleared 4 s after the player goes quiet | OPEN: seen while she speaks |
| D6 | While a game runs her figure is not drawn | Unchanged from T7 (the core is stopped, the app shows 💤) | PASS (code); OPEN with the T8 real-game run |

## Tray (story 5)

| # | Criterion | Evidence | Status |
| --- | --- | --- | --- |
| T1 | Every tray item works: show/hide, chat, mic, sleep/wake, quit | PC (S4): each item; Sleep/Wake logged "asleep (app)" and "awake (app…)" | PASS |
| T2 | One click never fires twice | Code acts on `MouseButtonState::Up` only; PC: one click, one action | PASS |
| T3 | Closing hides her; Quit stops umi-run if the app started it | PC (S5): Quit left no python, pythonw or llama-server running | PASS |

## Sleep and wake (stories 6-7)

| # | Criterion | Evidence | Status |
| --- | --- | --- | --- |
| S1 | Asleep: sleeping look, nothing on her own, timers ring, answers only her name | Tests (`test_session.py`, S0); PC `sleep_check.py`: typed 3/3; a sentence without her name left her asleep 4/4 | PASS |
| S2 | "Umi" wakes her 9 of 10 per language, his own voice | A Windows voice saying "Umi" woke her 4/4 (S0). His voice: `wake_check.py --names` | OPEN |
| S3 | At most 2 false wakes in an hour of the room | `wake_check.py --log` after an hour asleep in the app | OPEN |
| S4 | Wake in 1.5 s or less | `wake_check.py`: 0.9 s of silence + Whisper's median time | OPEN |

## Start with Windows (story 8)

| # | Criterion | Evidence | Status |
| --- | --- | --- | --- |
| W1 | Tray "Start with Windows", off until turned on; a reboot brings her up asleep | PC (S6): the item shows, unchecked; the `--asleep` start puts her to sleep on connect | PASS (item); OPEN: turn it on and reboot |
| W2 | The installer installs the app; the app starts umi-run when needed | PC (S5): the app started umi-run (running in about 55 s) and her face loaded after the `/avatar` retry fix | PASS (dev build); OPEN: `npm run tauri build` installer |

## Still true (no regressions)

| # | Criterion | Evidence | Status |
| --- | --- | --- | --- |
| R1 | Voice-to-voice median 2.5 s or less | `cost_check.py` (2026-12-30), 4 spoken turns in her own voice clips through `voice_client.py`: median **1.97 s**, worst 3.56 s (the first turn after start), no gaps. Whisper final 1.3-1.6 s after the words end, LLM first sentence 0.6-0.7 s, TTS first chunk 0.4 s | PASS; OPEN: his voice through the app mic |
| R2 | Her models within about 11 GB of VRAM; no new model | `cost_check.py`, idle on the desktop with everything running (2026-12-30): whole-GPU peak **10,440 MB**; while she speaks **10,586 MB** (about 0.8 GB of it Windows and his apps). No model added | PASS |
| R3 | 30 fps or more while she speaks; idle CPU logged | **59 fps**, lowest 59 while she spoke. Idle: app (umi.exe + WebView2) 664 MB RAM, 3.9% CPU; core 3.1 GB, llama-server 1.1 GB RAM, both 0% CPU. During the talking run: app 699 MB, core 3.4 GB, llama-server 1.6 GB peak | PASS |
| R4 | App-control commands and the game pause still pass | No change to `umi/pc.py`, `apps.py`, `audio.py`, `games.py`, `run.py` in Stage E; pytest passes | PASS (tests); the T8 open items still stand |
| R5 | CI passes | PR 26 and PR 27 green | PASS |
| R6 | His rating: she lives on the desktop, 4/5 or more | | OPEN |
