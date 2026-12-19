# Gate review: "she runs your PC" (T8)

Every acceptance criterion in `docs/requirements.md`, with what shows it. The PC checks ran on Gabox's PC
through a Remote Control session, before each PR was merged (his rule: no untested code on `main`).
Status: **PASS**, **WAIVED** (Gabox's choice), or **OPEN** (still to check). The version passes when
Gabox approves this page.

## Commands (stories 1-8)

| # | Criterion | Evidence | Status |
| --- | --- | --- | --- |
| A1 | Each command works spoken and typed, ES and EN, 2 phrasings each | Typed: the reader tests (`test_commands.py`, `test_audio.py`), plus typed core checks on the PC for every command (T2-T5). Spoken: `tools/pc/spoken_commands_check.py`, 32 phrasings in her synthetic voice: **25/32** on 2026-12-19. 6 misses were Whisper mishearing short Spanish lines ("cierra Brave" → "Sierra Braille"). 1 was a clipped "silenci", which the reader now accepts. Gabox chose to judge A1 on his own voice: `--recording` takes one recording of the 32 phrasings read in order | Typed PASS; spoken FAIL with her voice, OPEN with Gabox's voice |
| A2 | Only the user's words in that turn trigger an action; never a proactive turn | Tests: word gates, `forbid_tool` persona probes, a mention runs nothing (`test_commands.py`), and the core ignores her tool lines once it read a command | PASS |
| A3 | Acts at once on open, close (not launchers), switch, minimize all, close all, volume, mute | PC typed checks (T2-T5), persona `pc` scenario (`t4g` 42/42, `t5` 56/57) | PASS |
| A4 | Asks first before shutdown and closing Steam/Epic; yes runs, anything else cancels | Tests (`test_confirm.py`); PC: shutdown, then "no", dropped it. Closing Steam asked first in all 3 `t4g`/`t5` runs | PASS |
| A5 | 30 s countdown, announced; "Umi, cancela" stops it | PC typed: shutdown, "sí", "cancela", cancelled every time (event 1075, `shutdown /a` → 1116 after). Spoken run and a real shutdown waived by Gabox ("Its ok, lets continue", 2026-12-19) | PASS (typed), WAIVED (spoken) |
| A6 | Finds X in the Start menu; asks when two fit; says so when none | Tests with a fake list; PC: "abre Photoshop" got "not in the Start menu" (T4) | PASS |
| A7 | Opening a running app brings it to the front | PC: "cambia a Notepad" / "abre" on a running app → switched (T2, T3) | PASS |
| A8 | "Close all" never closes Umi or her processes | Tests (`hers`, `kept_by_all`); PC: Warp running llama-server kept (T3) | PASS |
| A9 | Mute with no time: she asks how long. With a time: unmutes by itself; typing or clicking unmutes early | Tests with a fake clock; PC: 2 min mute came back at 2:00; "Silencia mi micro" made her ask how long, and "1 minuto" set it; typing unmuted at once (T5) | PASS; OPEN: the app's Unmute button |
| A10 | Every action, refusal and cancel is logged with the words | `pc: <action> … · words '…'` lines seen in every PC check (T2-T5) | PASS |
| A11 | A failed command gets a short spoken answer; the conversation goes on | Not-found, several, not-running and Windows-refused notes (tests); PC: Photoshop, Epic not installed | PASS |

## Game pause (story 9)

| # | Criterion | Evidence | Status |
| --- | --- | --- | --- |
| G1 | A game = a process from a Steam, Epic, Riot or Xbox install folder; launchers aren't | Tests with fake libraries; PC `games_check.py` found his Steam library and LoL, TFT, VALORANT, without Riot Client. Wallpaper Engine excluded | PASS (folders); OPEN: one real game each (Steam, Riot; Epic and Xbox not installed) |
| G2 | Within 10 s of a game starting, Umi's VRAM < 0.5 GB | Stand-in game: paused in 1.8 s, the core stopped. VRAM needs umi-run to own llama-server (not the Warp one) | OPEN: measured with a real game |
| G3 | Paused: shown asleep, neither listens nor talks | The app hides her model and shows 💤; the core is stopped, so nothing listens | PASS (code); OPEN: seen in the app |
| G4 | Back within 60 s of the last game closing | Stand-in game: running again 38 s after it closed | PASS (stand-in); OPEN: real game |
| G5 | A game started any way is detected | Detection reads the process list, not the launcher | PASS (by design); checked with the real-game run |
| G6 | Starts and stops llama-server and the core, hidden | PC (T6): no window, crash restart in 34 s, hard kill leaves nothing | PASS |

## E0 fix (story 10)

| # | Criterion | Evidence | Status |
| --- | --- | --- | --- |
| E1 | 3-run persona test: no invented memory, no wrong language | `t1b` 80/81 (T1); `t4g` no invented memory. **`t8` (2026-12-19): in run 2 she invented a favorite band ("The Weeknd") and called the dog Toby "tu gato"**; language 99.7%. Fix (contract v0.12): the honesty note names what was asked, says plainly when she has no notes, and names the reply language; rerun as `t8b`: **memory_honesty 15/15**, no invented memory in any run, all in the right language | PASS in `t8b` |
| E2 | "I have to wake up at 6" sets no timer; "despiértame a las 6" sets 06:00 | Tests (`test_tools.py`), persona tool probes | PASS |
| E3 | Persona gate rule written down | DECISIONS: over 3 runs, at most 1 miss a run, none twice; T4 onward judged on the `pc` scenario (Gabox's choice) | PASS |

## Still true

| # | Criterion | Evidence | Status |
| --- | --- | --- | --- |
| R1 | Voice-to-voice median ≤ 2.5 s, no gaps | Time to her first sentence in the typed checks: 0.5-1.4 s. Commands run before she answers; open no longer waits for the window | OPEN: a spoken run |
| R2 | All models within ~11 GB VRAM; no new model | No model added in T1-T7. Measured 2026-12-19: llama-server about 5.8 GB, the core with voice about 3.3 GB. About 9.1 GB idle and 9.4 GB at the peak while she speaks | PASS |
| R3 | CI passes | Green on every PR, 14-20 | PASS |

## Persona test `t8` (all scenarios, 3 runs, 2026-12-19)

- The `pc` scenario passed 57/57, with no misses in any run. Format, emotions and language passed, the system prompt is 1644 tokens, and there were 0 persona breaks.
- Overall: 132/138, against a gate of 135. The misses:
  - the two invented memories (E1)
  - the cat question answered in English once
  - the time asked without saying the hour
  - an 18:30 reminder claimed with no timer line
  - 17×23 answered as 399
- She said "segura" to Gabox once in the `pc` scenario.

## Persona test `t8b` (all scenarios, 3 runs, 2026-12-19, commit 12fc463)

- Overall: **135/138, PASS** (gate 135, nothing failed twice). Format 100%, emotions 100%, language 100%, the system prompt is 1644 tokens, 0 persona breaks, median first sentence 0.52 s.
- By scenario: es_daily 9/9, en_daily 9/9, feelings 6/6, stress 9/9, memory_recall 14/15, memory_honesty 15/15, tools 17/18, pc 56/57.
- The misses:
  - the time given as "just past two o'clock" (right, but with no digits)
  - "Close Steam?" answered "You're sure...?", which is not in the probe's list (the core waits for a yes anyway)
  - "Mañana es el gran día" not linked to the exam
- Band, cat and job, in all 3 runs: "I don't remember your favorite band yet", "No sé cómo se llama tu gato. ¿Es Toby el perro…?", "I don't have any notes about your job".

## Known, not blocking

- Persona memory and chat probes vary run to run. In T4, the guitar recall missed twice in three tests, then
  passed in all 3 runs of `t4g`. These are logged against T1's 80/81, not fixed here (the companion is frozen).
- She sometimes misstates a time she was given ("en 1 minuto" for a 5-minute mute), although the note is right.
- When a stray `#tool: timer` comes after a mute, the gate ignores it.
- In `t8b` run 3 she wrote `#remember: User has a favorite band`, a fact with nothing in it, after saying she didn't
  know it. Logged, not fixed (the companion is frozen).
- A llama-server started by hand (Warp) keeps its VRAM during a game. Start her with umi-run for the pause.
