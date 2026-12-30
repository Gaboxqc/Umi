# Umi tasks: Stage E ("she lives on your desktop")

Status: **draft, waiting for Gabox's approval** (2026-12-29). Implements `docs/stage_e/requirements.md` with
`docs/stage_e/design.md` (approved 2026-12-29, with `tauri-plugin-autostart`).

Do the tasks in order, one PR each. Tick a box only when its "Done when" passes. Every task also needs CI
green and `docs/CONTRACTS.md` updated in the same PR when a message or command changes. "PC check" = Gabox
runs it on his PC (or a Remote Control session does, when nothing needs his voice or eyes); Claude writes the
script and reads the output. Code that touches the PC is tested there before Gabox is asked to merge.

Before S0: close T8 of the app-control version (his 4 checks, `docs/gate_review.md`) and tick its tasks.

---

## S0. Sleep and wake in the core (no GPU needed to build)

- [ ] Contract v0.13: `mode.changed`, sleep keeps the mic, the `sleep` command, `gaming` acts like `normal`.
- [ ] Asleep: VAD as usual; segments of 3 s or less go to Whisper; a wake word (list in `umi/wake.py`) wakes
      her, sends `mode.changed {reason: "name"}`, and the rest of the words become a normal turn. Nothing
      else is shown, saved or logged beyond a count (S1).
- [ ] Falls asleep after `sleep.after_min` (30) with no user turn, no reply playing, no pending action and
      no mic mute; `mode.changed {reason: "quiet"}` (tests with a fake clock).
- [ ] "Umi, a dormir" / "go to sleep" in `umi/commands.py`: one short line, then asleep.
- [ ] The app: sends audio while asleep, shows `mode.changed`.

**Done when:** pytest covers wake, no wake, long segments dropped, auto-sleep and the command; a typed and a
spoken PC check: "a dormir", then "Umi" wakes her.

## S1. Her own transparent window

- [ ] Tauri: frameless, transparent, always on top, no taskbar button, her size (about 320×480).
- [ ] Only her figure and the speech bubble (D1, D5): the bubble shows her sentence, gone ~4 s after she stops.
- [ ] Place and size saved in `localStorage`, restored on start, kept on a screen that exists (D3).
- [ ] The game pause still draws nothing (D6).

**Done when (PC check):** she stands over other windows with no frame or background; after a restart she is
where she was.

## S2. Click-through and dragging

- [ ] Rust timer (50 ms): cursor inside her box, the bubble or the chat → clicks reach her; outside → they
      pass through (D2). The frontend sends the boxes when they change.
- [ ] Drag her by her figure (`startDragging`).

**Done when (PC check):** a desktop icon right next to her opens with a double-click; dragging her works.

## S3. The chat beside her

- [ ] A click on her opens the chat panel on the side with more room (the window widens); a click again or ×
      closes it. The panel is today's chat (subtitles, typing, memories, timers, mic, unmute).
- [ ] The `/ws` session stays the same (D4).

**Done when (PC check):** open and close it 5 times while she talks: no reconnect in the core log.

## S4. Tray

- [ ] Tray icon: Show/Hide, Chat, Mic on/off, Sleep/Wake, Start with Windows (S6), Quit; `MouseButtonState::Up`
      only (T1, T2). Closing her window hides her to the tray.
- [ ] The manual gaming mode is gone from the app (design E8).

**Done when (PC check):** every item works and none fires twice.

## S5. The app starts umi-run

- [ ] No answer from `/status` at start: the app starts `pythonw -m umi.run` (fixed command and folder from its
      settings), hidden, and keeps the handle (W2).
- [ ] Quit stops it only if the app started it (T3).

**Done when (PC check):** with nothing running, the app alone brings her up; Quit leaves no pythonw,
llama-server or core behind; started by hand, umi-run survives Quit.

## S6. Start with Windows

- [ ] `tauri-plugin-autostart` (pinned): the tray checkbox, off by default; started by Windows the app gets
      `--asleep` (W1).
- [ ] `npm run tauri build` installer installs and runs it.

**Done when (PC check):** with the option on, after a reboot she is on the desktop, asleep, with no terminal;
"Umi" wakes her.

## S7. Wake check

- [ ] `tools/stage_e/wake_check.py`: his recording of "Umi" 10 times per language plus 10 sentences without it;
      `--listen 60`: an hour of the room, counting wakes.

**Done when (PC check):** 9 of 10 or better per language (S2), at most 2 false wakes in the hour (S3), wake
in 1.5 s or less (S4). Mishearings found go into the wake list.

## S8. Cost and speed

- [ ] VRAM, app RAM, idle CPU, frame rate while she speaks, voice-to-voice, all on the desktop (R1-R3).

**Done when:** the numbers are in `docs/DECISIONS.md` and within budget.

## S9. Gate review

- [ ] A gate page for Stage E (as `docs/gate_review.md`), with the earlier checks still passing (R4) and his
      rating (R6).
- [ ] If it passes: log it in `docs/DECISIONS.md`, update "Current stage" in `CLAUDE.md`, and move the
      app-control version's docs next to the earlier stages'.

**Done when:** every check has evidence and Gabox signs off.
