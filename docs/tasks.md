# Umi tasks: next version ("she runs your PC")

Status: approved by Gabox on 2026-12-18 (Phase 2, step 3).

Implements `docs/requirements.md` with `docs/design.md`. Do the tasks in order, one PR each unless noted.
Tick a box only when its "Done when" passes. Every task also needs CI green (pytest, ruff, mypy, tsc,
vitest, audits, gitleaks) and `docs/CONTRACTS.md` updated in the same PR when a message or tool changes.
"PC check" = Gabox runs it on his PC; Claude writes the script and reads the output.

---

## T0. Project setup and CI

- [x] CI: pytest, ruff, mypy, tsc, vitest, pip-audit, npm audit, gitleaks (PR 8).
- [x] Base Python dependencies pinned; `/ws` Origin check (PR 8).
- [ ] Merge or close the stale `imgbot` PR 4 (Gabox).

**Done when:** CI is green on `main` and no stale PRs are open.

## T1. Fix E0 (her personality slips)

- [x] Bring the E0 branch (`claude/project-thread-ou0qtw`) up to date with `main`; CI green (PR 11).
- [x] Find why she still invents memories (2 in the last run) and answers Spanish in English (4/297):
      read the persona transcripts, change the prompt or the memory block, one change per run (PRs 11, 12).
- [x] Decide and log the persona gate rule: over 3 runs, at most one miss per run, no probe failing twice.

**Done when (PC check):** a 3-run persona test shows no invented memory and no wrong-language reply, at
least 78/81 probes (Stage D's best); the wake-up line sets a timer only when asked (E1-E3).
**Passed 2026-12-18: 80/81, language 100% (run `20261218-191541_t1b`).**

## T2. First slice end to end: "Umi, open Steam"

- [ ] Contract v0.8: tool `open <app>` in section 8, its command words, log line format.
- [ ] `umi/apps.py`: Start menu index from `Get-StartApps` (cached), name matching (D3). Tests with a fake
      app list: exact, accent and "launcher" variants, two fit (asks), none fits.
- [ ] `umi/pc.py`: `open` launches by AppID; already running → switch (A7). Windows calls behind a small
      interface so tests use a fake.
- [ ] Session: run `open` after protection (rule 6) and the "user's words ask for it" gate; a bracketed
      note when she must ask which app or says it wasn't found; every action logged (A10, A11).
- [ ] Persona test: probes for "abre Steam", "open Brave", "¿me abres Epic?", and "Steam is so slow
      today" (must run no tool).
- [ ] App: nothing new to show; check the action appears in the subtitles flow as a normal reply.

**Done when:** tests pass; PC check: Steam, Brave and Epic Games Launcher open by voice and typed, in
both languages; an unknown name gets a spoken "not found"; probes pass in a 3-run persona test.

## T3. Close, switch, minimize all, close all

- [ ] Tools `close`, `switch`, `minimize_all`, `close_all` (contract, `pc.py` with `ctypes`, tests with a
      fake window list).
- [ ] Umi's own window and umi-run's processes are never touched (A8).

**Done when:** PC check: each command works by voice in both languages; close-all leaves her window.

## T4. Confirmations and shutdown

- [x] Pending action in the session (D2): one at a time, 20 s expiry, yes/no word lists in both
      languages. Tests: yes runs, no cancels, other words cancel, expiry cancels.
- [x] `close` of Steam or Epic Games Launcher asks first.
- [x] `shutdown`: asks, then `shutdown /s /t 30`; "cancela" within 30 s runs `shutdown /a` (A4, A5).

**Done when:** tests pass; PC check: a shutdown is confirmed then cancelled by voice, and a real one runs.
Done 2026-12-19 (PR 17): typed checks and persona `t4g` passed on the PC; Gabox waived the spoken and real
shutdown checks.

## T5. Volume and mic mute

- [ ] Add `pycaw` to `requirements.txt` (pinned); `volume` and `mute_mic` tools.
- [ ] Mute timer in the session; no duration → she asks how long (A9). Messages `mic.muted`,
      `mic.unmuted`, `mic.unmute` (contract section 3).
- [ ] App: "mic muted until hh:mm" and an Unmute button.

**Done when:** tests with a fake clock pass; PC check: "silencia mi micrófono por 2 minutos" mutes Windows'
mic and it comes back by itself; the button unmutes early; volume up/down/to 30 works.

## T6. umi-run: one start for her

- [ ] `umi/run.py`: starts llama-server and the core hidden (logs to `data/logs/`), waits for `/health`,
      restarts a crashed one (3 tries), `GET /status`, stops both on exit. Unmutes the mic on restart.
- [ ] App polls `/status`: shows "starting" and "failed (reason)".
- [ ] CLAUDE.md commands updated: one line replaces the two terminals.

**Done when:** PC check: `pythonw -m umi.run` brings her up with no terminal window; killing the core
brings it back.

## T7. Game pause

- [ ] Game watcher (D5): Steam, Epic, Riot and Xbox folders, exclusions, extra folders in settings.
      Tests with fake process lists and fake library files.
- [ ] Pause: stop both processes within 10 s of a game starting; resume 10 s after the last game ends.
- [ ] App: "paused" shows her asleep and stops drawing her.

**Done when:** PC check, one game from each launcher: Umi's VRAM under 0.5 GB while it runs (G2), she is
back within 60 s after it closes (G4).

## T8. Gate review

- [ ] Check every acceptance criterion in `docs/requirements.md`, plus R1-R3: voice-to-voice ≤ 2.5 s,
      VRAM within ~11 GB, persona gates by the T1 rule.
- [ ] Log the result in `docs/DECISIONS.md`; update "Current stage" in CLAUDE.md.

**Done when:** Gabox approves the gate.
