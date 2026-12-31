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

- [x] Contract v0.13: `mode.changed`, sleep keeps the mic, the `sleep` command, `gaming` acts like `normal`.
- [x] Asleep: VAD as usual; segments of 3 s or less go to Whisper; a wake word (list in `umi/wake.py`) wakes
      her, sends `mode.changed {reason: "name"}`, and the rest of the words become a normal turn. Nothing
      else is shown, saved or logged beyond a count (S1).
- [x] Falls asleep after `sleep.after_min` (30) with no user turn, no reply playing, no pending action and
      no mic mute; `mode.changed {reason: "quiet"}` (tests with a fake clock).
- [x] "Umi, a dormir" / "go to sleep" in `umi/commands.py`: one short line, then asleep.
- [x] The app: sends audio while asleep, shows `mode.changed`.

**Done when:** pytest covers wake, no wake, long segments dropped, auto-sleep and the command; a typed and a
spoken PC check: "a dormir", then "Umi" wakes her.
**Passed on the PC 2026-12-30 (PR 26): typed 3/3; a Windows voice's "Umi" woke her 4/4, other words didn't. His own voice: still to try.**

## S1. Her own transparent window

- [x] Tauri: frameless, transparent, always on top, no taskbar button, her size (about 320×480).
- [x] Only her figure and the speech bubble (D1, D5): the bubble shows her sentence, gone ~4 s after she stops.
- [x] Place and size saved in `localStorage`, restored on start, kept on a screen that exists (D3).
- [x] The game pause still draws nothing (D6).

**Done when (PC check):** she stands over other windows with no frame or background; after a restart she is
where she was.
**Passed on the PC 2026-12-30 (1ec1d90): topmost, no frame, no taskbar button, see-through; place kept across restarts.**

## S2. Click-through and dragging

- [ ] Rust timer (50 ms): cursor inside her box, the bubble or the chat → clicks reach her; outside → they
      pass through (D2). The frontend sends the boxes when they change.
- [ ] Drag her by her figure (`startDragging`).

**Done when (PC check):** a desktop icon right next to her opens with a double-click; dragging her works.
Built (de1843a). PC 2026-12-30: a click beside her reached the Notepad window behind. Dragging: Gabox, by hand.

## S3. The chat beside her

- [ ] A click on her shows the chat's own window (first beside her on the side with more room, then where he left
      it, his size); a click again or its × hides it. Today's chat (subtitles, typing, memories, timers, mic,
      unmute). Changed 2026-12-31 from one widening window (Gabox's bugs; design E1).
- [ ] The wheel over her zooms her toward the cursor; middle click shows her whole figure; kept across starts.
- [ ] The `/ws` session stays the same (D4).

**Done when (PC check):** open and close it 5 times while she talks: no reconnect in the core log.
Built with S1. PC 2026-12-30: opens on the side with more room (700 wide), ✕ closes it back to 320×480. Open/close
while she talks: still to check.

## S4. Tray

- [x] Tray icon: Show/Hide, Chat, Mic on/off, Sleep/Wake, Start with Windows (S6), Quit; `MouseButtonState::Up`
      only (T1, T2). Closing her window hides her to the tray.
- [x] The manual gaming mode is gone from the app (design E8).

**Done when (PC check):** every item works and none fires twice.
**Passed on the PC 2026-12-30: every item shows; Sleep/Wake logged both ways; Quit stops everything. The manual gaming mode was never in the app.**

## S5. The app starts umi-run

- [x] No answer from `/status` at start: the app starts `pythonw -m umi.run` (fixed command and folder from its
      settings), hidden, and keeps the handle (W2).
- [x] Quit stops it only if the app started it (T3).

**Done when (PC check):** with nothing running, the app alone brings her up; Quit leaves no pythonw,
llama-server or core behind; started by hand, umi-run survives Quit.
**Passed on the PC 2026-12-30: the app started umi-run (running in ~55 s), her face waits for the core (fixed in 1ec1d90), Quit left nothing running.**

## S6. Start with Windows

- [ ] `tauri-plugin-autostart` (pinned): the tray checkbox, off by default; started by Windows the app gets
      `--asleep` (W1).
- [ ] `npm run tauri build` installer installs and runs it.

**Done when (PC check):** with the option on, after a reboot she is on the desktop, asleep, with no terminal;
"Umi" wakes her.
Built (3d04485, tauri-plugin-autostart 2.7.0). PC 2026-12-30: the tray item shows, unchecked. Reboot: Gabox.

## S7. Wake check

- [ ] `tools/stage_e/wake_check.py`: his recording of "Umi" 10 times per language plus 10 sentences without it;
      `--log`: the wakes the core logged in an hour he leaves her asleep in the app (the real mic path, so no
      second mic reader).

**Done when (PC check):** 9 of 10 or better per language (S2), at most 2 false wakes in the hour (S3), wake
in 1.5 s or less (S4). Mishearings found go into the wake list.

## S8. Cost and speed

- [x] VRAM, app RAM, idle CPU, frame rate while she speaks, voice-to-voice, all on the desktop (R1-R3):
      `tools/stage_e/cost_check.py`.

**Done when:** the numbers are in `docs/DECISIONS.md` and within budget. Passed on the PC 2026-12-30: VRAM 10.6 GB
whole GPU, voice-to-voice median 1.97 s, 59 fps while she speaks.

## S9. Gate review

- [ ] A gate page for Stage E (`docs/stage_e/gate_review.md`, drafted; as `docs/gate_review.md`), with the earlier checks still passing (R4) and his
      rating (R6).
- [ ] If it passes: log it in `docs/DECISIONS.md`, update "Current stage" in `CLAUDE.md`, and move the
      app-control version's docs next to the earlier stages'.

**Done when:** every check has evidence and Gabox signs off.
