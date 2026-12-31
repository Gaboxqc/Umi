# Umi requirements: next version ("she runs your PC")

Status: approved by Gabox on 2026-12-18 (Phase 2, step 1). Replaces the missing `docs/BUILD_SPEC.md` for this
version. Formats and messages stay in `docs/CONTRACTS.md`; decisions in `docs/DECISIONS.md`.

## Problem

Umi already talks, listens, remembers and shows a face (Stages A-D), but she can't do anything on the PC.
Gabox still opens launchers, juggles windows, changes the volume, mutes his mic and shuts down by hand.
And because her models hold about 10 of the 12 GB of VRAM, he has to close her by hand before playing a game.

## User

One person: Gabox, on his own Windows 11 PC (12 GB VRAM, 16 GB RAM). He speaks or types in Spanish or
English. No other users, no accounts, no network access beyond today's (hard rule 1).

## User stories

1. **Open an app.** "Umi, open Steam" / "Umi, abre Brave": she opens any app in his Start menu, by name.
2. **Close an app.** "Umi, close Brave" / "cierra Brave": she closes that app.
3. **Switch to an app.** "Umi, switch to Brave" / "cambia a Brave": its window comes to the front.
4. **Minimize all.** "Umi, minimize everything" / "minimiza todo": every window is minimized.
5. **Close all.** "Umi, close all windows" / "cierra todas las ventanas": every app window is closed.
6. **Volume.** "Umi, volume to 30" / "sube el volumen" / "baja el volumen": the PC's main volume changes.
7. **Mute the mic for a while.** "Umi, mute my mic for 20 minutes" / "silencia mi micrófono por media
   hora": the mic is muted in Windows for that long, so nothing hears the room while he steps away.
8. **Turn off the PC.** "Umi, turn off my PC" / "apaga la PC": after he confirms, the PC shuts down.
9. **Game pause.** When he starts a game, she frees the GPU; when he closes it, she comes back.
10. **E0 fix.** She stops inventing memories and stops answering Spanish in English (carried over from Stage D).

## Acceptance criteria

Every check runs on the PC with the real models unless it says "test" (a pytest or vitest test in CI).

### Commands (stories 1-8)

- A1. Each command in stories 1-8 works spoken and typed, in Spanish and English: at least 2 phrasings per
  language per command succeed in a scripted run on the PC.
- A2. Only the user's own words in that turn trigger an action; a proactive turn never does (test), as for
  today's tools (contract section 8).
- A3. She acts at once, without asking, on: open, close (except Steam and Epic Games Launcher), switch,
  minimize all, close all, volume, mute.
- A4. She asks first ("¿Seguro?") before turning off the PC and before closing Steam or Epic Games
  Launcher. A yes runs it; a no, or anything else, cancels it (test).
- A5. Turning off starts a 30-second countdown that she announces; "Umi, cancela" / "cancel" within it
  stops the shutdown (checked on the PC with the countdown cancelled).
- A6. "Open X" finds X among the Start menu's apps by name. When two apps fit about equally, she asks which
  one; when none fits, she says so and opens nothing (test with a fake app list).
- A7. Opening an app that is already running brings its window to the front instead of starting a second copy.
- A8. "Close all windows" never closes Umi's own window or the processes she runs in.
- A9. "Mute my mic" without a time: she asks how long before muting. With a time: muted for that long, then
  unmuted by itself (test with a fake clock); clicking her window or typing to her unmutes early.
- A10. Every action she takes, and every one she refuses or cancels, is written to the core's log with the
  words that asked for it.
- A11. A command that fails (app not found, Windows refuses) gets a short spoken answer saying so; the
  conversation goes on.

### Game pause (story 9)

- G1. A game is a process started from a Steam, Epic Games, Riot Games or Xbox app install folder (the
  launchers themselves are not games). Detection checked on the PC with one game from each launcher.
- G2. Within 10 s of a game starting, her models are unloaded: Umi's VRAM falls below 0.5 GB (measured).
- G3. While paused, her window is hidden and she neither listens nor talks (changed 2026-12-31: the 💤 stayed over
  the game and took its clicks). Shown from the tray, it says she is paused.
- G4. Within 60 s of the last game closing, she is back: `/health` is `ok`, she hears and answers.
- G5. A game started by any means (her "open Steam", a desktop shortcut, the launcher) is detected.
- G6. Umi starts and stops llama-server and her core herself, hidden; no terminal window is needed.

### E0 fix (story 10)

- E1. A 3-run persona test shows no invented memory and no reply in the wrong language.
- E2. "I have to wake up at 6 tomorrow" sets no timer; "despiértame a las 6" sets `06:00`.
- E3. The persona gate rule (per run or over 3 runs) is written in `docs/DECISIONS.md`.

### Still true (no regressions)

- R1. Voice-to-voice median stays at 2.5 s or less, no gaps (Stage B-D gate).
- R2. All her models together stay within about 11 GB of VRAM (hard rule 2); the new features add no model.
- R3. CI passes: pytest, ruff, mypy, tsc, vitest, audits, gitleaks.

## Out of scope for this version

- The phone app (next version).
- Stage E desktop life: transparent window, tray, wake word, start with Windows, sleep mode.
- New personality, voice, face or memory work (frozen except the E0 fix).
- Typing text into apps, clicking buttons inside apps, sending messages, reading the screen.
- Muting the mic for only some apps; per-app volume.
- Sleep, restart or log off (only turning off).
- Games from launchers other than Steam, Epic, Riot and Xbox; any cloud service or API.
