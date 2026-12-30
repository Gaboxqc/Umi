# Umi requirements: Stage E ("she lives on your desktop")

Status: approved by Gabox on 2026-12-29 (PR 23); the 5 questions answered the same day (recommended answers). Replaces the draft in `docs/STAGE_E_TASKS.md`,
which was written before the app-control version and is kept only as history. Formats stay in
`docs/CONTRACTS.md`; decisions go in `docs/DECISIONS.md`. Design and tasks come after this file is approved.

## Problem

Umi lives in a 480×720 chat window that Gabox opens from a terminal-started app. To talk to her he has to find
that window, she can't stay out of the way while he works, and after a reboot nothing of her is there until he
starts it by hand. The app-control version already gave her umi-run (one hidden start for llama-server and the
core) and the game pause; Stage E makes her part of the desktop.

## User

One person: Gabox, on his own Windows 11 PC (12 GB VRAM, 16 GB RAM), Spanish or English, as before.

## Already done (not repeated here)

- E0 personality fixes: T1 and the T8 memory fix (persona `t8b` 135/138, no invented memories).
- Gaming: the automatic game pause (T7) frees the GPU while a Steam, Epic, Riot or Xbox game runs. The old
  draft's manual "gaming mode" is dropped (question 4).
- One hidden start for llama-server and the core: umi-run (T6).

## User stories

1. **On the desktop.** She stands on the desktop in her own see-through window, over other windows, at the
   size and place he left her.
2. **Out of the way.** Clicks on the empty parts around her reach whatever is behind; he can drag her
   anywhere.
3. **Chat on demand.** One click on her (or the tray) opens the chat: subtitles, typing, memories, timers, mic
   on/off, as the app has today. It closes again without restarting anything.
4. **Subtitles by her.** What she is saying shows in a small bubble next to her, and fades a few seconds after
   she stops.
5. **Tray.** A tray icon to show or hide her, open the chat, turn the mic on or off, put her to sleep or wake
   her, and quit.
6. **Sleep.** "Umi, a dormir" / "go to sleep", or the tray: she shows asleep, does nothing on her own and
   answers nothing but her name.
7. **Wake by name.** Saying "Umi" (Spanish or English pronunciation) wakes her from sleep; a click or the tray
   does too.
8. **Starts with Windows.** After a reboot she is on the desktop, asleep, with no terminal opened by hand.

## Acceptance criteria

Every check runs on the PC with the real models unless it says "test" (pytest or vitest in CI).

### Desktop (stories 1-4)

- D1. Her window has no frame and no background, stays above normal windows, and shows only her figure and
  the bubble.
- D2. Clicks outside her figure reach the window behind (checked on the PC by clicking a desktop icon next
  to her).
- D3. Dragging her moves her; her place and size are the same after the app restarts (test for the saved
  settings).
- D4. The chat opens and closes from a click on her without the core reconnecting (one `/ws` session).
- D5. The bubble shows her current sentence and is gone about 4 s after she stops speaking.
- D6. While a game runs (T7 pause) her figure is not drawn at all, as today.

### Tray (story 5)

- T1. Every tray item works on the PC: show/hide, chat, mic, sleep/wake, quit.
- T2. One click never fires twice (`MouseButtonState::Up` only, CLAUDE.md gotcha).
- T3. Closing her window hides her to the tray; Quit closes the app and stops umi-run if the app started it.

### Sleep and wake (stories 6-7)

- S1. Asleep: she shows the `sleeping` look, says nothing on her own (no proactive turns, timers still ring),
  and answers no words except her name (test).
- S2. "Umi" wakes her in both languages in at least 9 of 10 tries in a quiet room, from his own voice.
- S3. False wakes are counted over one hour of normal room noise and talk, and are at most 2.
- S4. Waking takes at most 1.5 s from the end of "Umi" to her showing awake.

### Start with Windows (story 8)

- W1. A tray option "Start with Windows" (off until he turns it on); when on, a reboot brings her up asleep.
- W2. The installer (`npm run tauri build`) installs the app, and the app starts umi-run itself when it isn't
  already running.

### Still true (no regressions)

- R1. Voice-to-voice median 2.5 s or less, no gaps.
- R2. All her models within about 11 GB of VRAM; Stage E adds no model unless he approves one (question 2).
- R3. Her frame rate stays at 30 fps or more while she speaks; idle CPU is logged.
- R4. App-control commands and the game pause still pass their checks (`tools/pc/*`, persona `pc` scenario).
- R5. CI passes.
- R6. His rating: she feels like she lives on the desktop, 4/5 or more.

## Out of scope

- The phone app (on hold, after Umi is finished).
- Her own Live2D model (after Stage E, once the model exists; the placeholder stays until then).
- New personality, voice or memory work; new PC commands.
- Proactive chatter beyond what she does today.
- Multiple monitors beyond remembering which one she was on.

## Questions for Gabox (answered 2026-12-29: the recommended answer to each, and 30 minutes for 3)

1. **Layout:** her alone on the desktop with the chat as a second small window that opens next to her
   (recommended), or one window that switches between "just her" and "chat"?
2. **Wake word:** while asleep, should her models stay loaded so Whisper can listen for "Umi" (no new model,
   VRAM stays used; recommended, since games already free the GPU through the pause), or should sleep also free
   VRAM, which needs a small new wake-word model on the CPU (needs your approval)?
3. **Falling asleep by herself:** after how long with nothing said, if at all (for example 30 minutes)?
4. **Manual gaming mode:** drop it, since the automatic game pause covers games (recommended)?
5. **Start with Windows:** off until you turn it on in the tray (recommended), or on from the install?
