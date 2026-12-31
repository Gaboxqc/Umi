# Umi design: Stage E ("she lives on your desktop")

Status: approved by Gabox on 2026-12-29 ("Ok", with `tauri-plugin-autostart`). Implements `docs/stage_e/requirements.md`
(D = desktop, T = tray, S = sleep and wake, W = start with Windows, R = still true). It assumes the recommended
answers to the requirements' 5 questions; if he picks otherwise, the sections marked with that question change.
Message changes land in `docs/CONTRACTS.md` (v0.13) with the code that uses them.

## Architecture

```
 Tauri app: ONE transparent, frameless, always-on-top window
   ├─ her figure (Live2D, as today) + the speech bubble
   ├─ the chat: its own window, opens beside her the first time, then where he left it (Q1, changed 2026-12-31)
   ├─ /ws to the core (one session, as today), mic capture, audio player
   ├─ Rust: tray icon, click-through timer, start/stop umi-run, autostart
   └─ polls umi-run /status (as today: starting / running / paused / failed)
 umi-run (T6/T7, unchanged but for one start flag)
   └─ llama-server + core, game pause
 core: + sleep listens for her name (Whisper on short VAD segments), + falls asleep after 30 min quiet,
       + "a dormir" / "go to sleep" command, + `mode.changed` message
```

Nothing new on the GPU (R2). One new dependency for approval: `tauri-plugin-autostart` (official Tauri
plugin, Rust crate + npm package, MIT/Apache-2.0), see E5. Tauri's built-in `tray-icon` feature is turned on
(no new crate).

## Decisions (2 options each, pick in bold)

### E1. One window or two (Q1: chat beside her)

| | A. One window that widens to show the chat panel next to her | B. Two Tauri windows: her, and a chat window |
| --- | --- | --- |
| + | One `/ws`, one mic, one player, as today (D4 for free); the chat sits right next to her | The chat can be moved on its own |
| − | The window grows and shrinks; the chat moves when she moves | Only one window can own `/ws` and the mic; the other needs every message relayed through Tauri events |

**Picked A, changed to B on 2026-12-31** (Gabox's bugs with A: the chat opened on the far side, she jumped on
quick clicks, resizing the chat resized her; and he asked to move the chat on its own). Now her window only ever
holds her and keeps `/ws`, the mic and her voice; the chat window (`Chat.tsx`) shows what hers sends and sends
back what is pressed, as Tauri events (`lib/chatlink.ts`), so there is still one `/ws` session (D4). A click on her
shows or hides it. The first time it opens beside her on the side with more room; after that it keeps its own
place and size. The mouse wheel over her zooms her in and out toward the cursor (middle click: her whole figure
again), kept across starts. Dragging with the right button moves her inside her window; no zoom or drag can
take her out of it (2026-12-31, the friend's test).

### E2. Clicking through around her (D2)

| | A. A Rust timer reads the cursor every 50 ms and turns click-through off only over her box | B. A third-party plugin (`tauri-plugin-polygon`) |
| --- | --- | --- |
| + | Built-in APIs only (`cursor_position`, `set_ignore_cursor_events`); simple | Polygon shapes |
| − | A box, not her exact outline; a 50 ms delay | New, small, third-party dependency |

**Pick A.** (Since 2026-12-31 the figure is sent as thin rows that follow her outline, `lib/avatar/figure.ts`: the
model's own box is its whole canvas, and on another PC it blocked the icons next to her. The hover buttons count
only while they show.) The frontend sends her figure's box (and the bubble's and chat panel's when shown) to Rust
whenever they change. Outside every box the window ignores the mouse; inside, it takes clicks and drags.
Dragging her uses Tauri's `startDragging`. Her place and size go in `localStorage` and are restored on start
(D3), clamped to a screen that still exists.

### E3. Hearing her name while asleep (Q2: models stay loaded)

| | A. Whisper on short VAD segments; wake if the words hold "Umi" | B. A new keyword-spotting model on the CPU |
| --- | --- | --- |
| + | No new model; Whisper already hears "Umi" in his voice | Lower idle cost |
| − | Whisper runs on every short sound while asleep | A new model to approve, train or tune for "Umi" in two languages |

**Pick A.** Asleep, the app keeps sending the mic (today sleep turns it off). The core runs VAD as usual. A
segment of at most 3 s goes to Whisper; longer ones are dropped unheard. If its words hold "Umi" or one of
the ways Whisper writes it (`umi`, `humi`, `u mi`, `oomi`, `umy`: the list is filled from his own recording,
S2), she wakes: mode `normal`, state `idle`, `mode.changed`. Nothing else is shown, saved or logged except
"woke on <word>" and a count of non-wake segments. "Umi, ¿qué hora es?" said while asleep wakes her and is
then answered as a normal turn. A click on her or the tray wakes her too.

### E4. Falling asleep (Q3: after 30 min)

The core already knows when the user last spoke or typed. After `sleep.after_min` (30, in `settings.yaml`;
0 = never) with no user turn, no reply playing and no pending action or mute, she goes to sleep and sends
`mode.changed`. No goodbye line (a proactive line would be new personality work). "Umi, a dormir" / "Umi, go to
sleep" is a new command in `umi/commands.py` (`sleep`): she says one short line, then sleeps.

### E5. Start with Windows (W1, Q5: off until turned on)

| | A. **`tauri-plugin-autostart`** (official) | B. The app writes the `HKCU\...\Run` key itself |
| --- | --- | --- |
| + | Two calls (`enable`, `isEnabled`); maintained by Tauri | No new dependency |
| − | New dependency (needs your approval) | Registry code to write and test by hand |

**Pick A** if approved, else B. Started by Windows, the app gets `--asleep` and opens in sleep mode.

### E6. Who starts umi-run (W2, T3)

On start, the app asks umi-run's `/status`. No answer: it starts `pythonw -m umi.run` itself (fixed command
and folder from the app's settings, no user words), hidden, and keeps the handle. Quit: if the app started it,
it stops that process; umi-run's job object then stops the core and llama-server. If umi-run was already
running (started by hand), Quit leaves it alone.

### E7. Tray (T1-T3)

Tauri's tray: Show/Hide her, Chat, Mic on/off, Sleep/Wake, Start with Windows (checkbox), Quit. Clicks act on
`MouseButtonState::Up` only. A left click on the icon shows her. Closing her window hides it to the tray.

### E8. Gaming (Q4)

The manual `gaming` mode is dropped from the tray and the app. `mode.set: gaming` stays in the contract as
"same as normal" so nothing breaks; the T7 pause covers games.

## Contract changes (v0.13)

- `mode.set: sleep` no longer turns the mic off: asleep, the app keeps sending audio, and the core only listens
  for her name (E3).
- New core → app message `mode.changed` `{mode: "normal" | "sleep", reason: "name" | "quiet" | "asked" | "app"}`.
- New command `sleep` (section 8), read from the user's words.
- `gaming` is kept but acts like `normal`.

## Measuring

- S2/S3: `tools/stage_e/wake_check.py`: (a) his recording of "Umi" said 10 times per language plus 10
  sentences without it; (b) `--listen 60`: an hour of the room, counting wakes. Prints what Whisper heard.
- R3: frame rate from the app's existing fps counter, idle CPU from Task Manager.
- D2, T1-T3, W1: by hand on the PC, listed in the gate page.

## Order

S0 contract + core sleep/wake + auto-sleep + sleep command (pytest, no GPU) → S1 one transparent window with
her figure and the bubble → S2 click-through and dragging → S3 chat panel beside her → S4 tray → S5 app starts
umi-run → S6 start with Windows → S7 wake check on the PC → S8 cost and speed → S9 gate review.
Tasks with "Done when" checks follow in `docs/stage_e/tasks.md` once this design is approved.
