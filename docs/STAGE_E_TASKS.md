# Stage E: Let her live on the desktop

> **DRAFT: written without docs/BUILD_SPEC.md; review against it once exported.** Everything here comes
> from CLAUDE.md ("lives on the desktop"; the tray gotcha), docs/CONTRACTS.md (v0.6: `mode.set` with
> `normal` / `gaming` / `sleep`, the `sleeping` avatar state, proactive turns, the hidden-window note in
> section 3), docs/DECISIONS.md (the B6 hidden-capture spike, the Stage D results and what they left open)
> and the Stage D task file, which left desktop life for this stage. Items marked *(to decide)* are not
> settled by those documents; log the choice in `docs/DECISIONS.md`.

**Goal:** Umi lives on the desktop instead of in a chat window. She sits on the screen in a transparent,
always-on-top window, hides to the tray, sleeps when you tell her to (or when you game), wakes when you
say her name, and starts with Windows. The chat stays one click away. Talking to her stays as fast as
Stage D, inside the same VRAM and RAM.

**Gate:** see the table at the end. When it passes, log the result in `docs/DECISIONS.md` and change
"Current stage" in `CLAUDE.md` (Stage E is the last lettered stage: write what comes next there).

Do the tasks in order. Tick a box only when its "Done when" check passes.

---

## E0. Carried over from Stage D

- [ ] She sometimes invents a memory when asked about something she was never told ("your job is in
      marketing"): make the honesty rule stronger, or check her claim against the memory block, and
      measure it with the persona test (3 runs).
- [ ] She sometimes answers Spanish in English (about 1 reply in 100-150): find the pattern in the
      persona transcripts (memory block in English? a tool line?) and fix it.
- [x] "I have to wake up at 6 tomorrow" gave `timer 6h wake up`, and the tool gate let it through: a
      clock time said as a bare hour ("a las 6", "at 6") should become `06:00`, and only a real request
      ("remind me", "despiértame", "pon una alarma") sets a timer.
- [x] The persona probe gate ("all 27") flakes at temperature 0.8 (25-27 per run all day on 2026-12-04):
      *(decided 2026-12-30 by Gabox: judged over 3 runs, at least 75/81; DECISIONS.md)*.

**Done when:** a 3-run persona test shows no invented memory and no wrong-language reply, the wake-up
line sets `06:00` only when asked, and the gate rule is written down.

## E1. A desktop window for her

- [ ] *(decided 2026-12-30 by Gabox: her alone, the chat in a second window)* The layout: her figure alone in a transparent, frameless, always-on-top window
      (Tauri `transparent`, `decorations: false`, `alwaysOnTop`), with the chat as a second window or a
      panel that opens on click; or one window that switches between "desktop" and "chat".
      Built 2026-12-30: her window ("main") holds the core connection, mic, voice and face; the chat window
      ("chat") starts hidden, opens and closes when you click her, and its close button only hides it.
- [ ] Drag her anywhere; remember where she was and her size across restarts.
- [ ] Clicks on the empty, transparent parts reach the desktop behind her (click-through outside her
      figure), so she never blocks what you're doing.
- [ ] Subtitles: her current sentence in a small bubble next to her, gone a few seconds after she stops.

**Done when:** on the PC she stands on the desktop over other windows, you can drag her and click
through around her, and the chat opens and closes without restarting anything.

## E2. Tray

- [ ] A tray icon with: show / hide her, open the chat, mic on/off, mode (normal, gaming, sleep), quit.
      Filter tray clicks for `MouseButtonState::Up` (CLAUDE.md gotcha: it fires on down and up).
- [ ] Closing her window hides her to the tray; "Quit" closes the app (and asks whether to stop the core
      too, if the app started it: see E5).

**Done when:** every tray item works on the PC and one click never fires twice.

## E3. Sleep and gaming modes

- [ ] Sleep (`mode.set: sleep`, contract section 3): mic off, the `sleeping` look from Stage D, no
      proactive turns; she wakes on the wake word (E4), a click, or the tray.
- [ ] Gaming *(to decide what it means)*: for example she hides or shrinks to a corner, keeps listening
      for her name only, and stays quiet unless spoken to; frees GPU time for the game (stop drawing her
      or cap her at a low frame rate).
- [ ] *(to decide)* Should she fall asleep by herself after a long quiet spell, and say good night?

**Done when:** each mode shows on the PC, and in gaming mode a game's frame rate is measured with her on
and off.

## E4. Wake word

- [ ] *(to decide)* The engine: a small always-on keyword spotter for "Umi" (Spanish and English
      pronunciations) on the CPU, or Whisper on short VAD segments only while asleep. It must fit the
      VRAM left (~1 GB) or run on the CPU with almost no RAM (hard rule 2: ask before moving a model to
      the CPU).
- [ ] The mic keeps capturing while her window is hidden (the B6 spike: 502/500 frames while hidden).
- [ ] False wakes: count them over an hour of normal room noise and talk.

**Done when:** "Umi" wakes her from sleep in both languages, misses are rare, and false wakes are counted
and logged.

## E5. Starting with Windows

- [ ] One start for everything: the app starts llama-server and the core (hidden, logs to files) if they
      aren't already running, waits for `/health`, and stops them on Quit.
- [ ] Start with Windows (a tray option, off by default), in sleep mode so she doesn't talk at login.
- [ ] The installer (`npm run tauri build`) installs and starts it on the PC.

**Done when:** after a reboot she is on the desktop, asleep, without opening a terminal, and wakes on
her name.

## E6. Cost and speed

- [ ] Measure with everything on the desktop: VRAM (~11 GB for her models, hard rule 2), the app's RAM,
      idle CPU, voice-to-voice (still 2.5 s or less, no gaps) and her frame rate.
- [ ] Free RAM was 0.5-2 GB with the usual desktop apps open (Stage D): check nothing pages while she
      runs all day.

**Done when:** the numbers are in `docs/DECISIONS.md` and within budget.

## E7. Gate review

- [ ] Compare against the gate below and log the decision in `docs/DECISIONS.md`.
- [ ] If it passed: update "Current stage" in `CLAUDE.md`.
- [ ] If it failed: write down which checks failed and what to try next.

---

## Stage E gate (draft)

| Check | Pass when |
| --- | --- |
| Desktop | she stands on the desktop over other windows, drags, clicks pass through around her |
| Tray | every item works; no double clicks |
| Modes | sleep and gaming show and behave as decided; a game's fps measured with her on |
| Wake word | wakes her in both languages; false wakes counted over an hour |
| Start | after a reboot she is there, asleep, with no terminal opened by hand |
| Speed | voice-to-voice median 2.5 s or less, no gaps |
| VRAM and RAM | her models within ~11 GB; RAM logged over a long session |
| Earlier gates | Stage A brain gates, the probes over 3 runs (at least 75/81, E0) and the Stage D face |
| Your rating | she feels like she lives on your desktop: 4/5 or more |
