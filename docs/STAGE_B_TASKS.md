# Stage B: Give her a voice

> **DRAFT: written without docs/BUILD_SPEC.md; review against it once exported.** Everything here comes
> from CLAUDE.md, docs/CONTRACTS.md (v0.2), docs/DECISIONS.md and the Stage A notes. Items marked
> *(to decide)* are not settled by those documents; log the choice in `docs/DECISIONS.md`.

**Goal:** talk to Umi out loud. She hears you (speech-to-text), answers with the Stage A brain
(Qwen3.5-9B, grammar, language hint), and speaks each sentence as it's generated (Qwen3-TTS 0.6B),
with her emotion in her voice. You can talk over her and she stops. All of it local, on the 12 GB card.

**Gate:** see the table at the end. When it passes, log the result in `docs/DECISIONS.md` and change
"Current stage" in `CLAUDE.md` to Stage C.

Do the tasks in order. Tick a box only when its "Done when" check passes.

---

## B0. Choose the hearing models

- [x] Pick the speech-to-text model: **Whisper small** (MIT) through faster-whisper on the GPU, int8_float16.
      Gabox confirmed on 2026-11-29 after B4-B7 ran on it.
- [x] Pick the voice-activity detector: **Silero VAD v6** (ONNX, MIT) on the CPU, about 2 MB. Gabox OK'd
      the CPU on 2026-11-29 (hard rule 2).
- [x] Measure the VRAM of each with the 9B loaded.

**Done when:** both choices and their VRAM are in `docs/DECISIONS.md`, and the 9B, STT, VAD and a
reserve for TTS fit the ~11 GB budget on paper.

> Measured 2026-11-29 (`tools\stage_b\stt_check.py`): proposal in `docs/DECISIONS.md` (Whisper
> large-v3-turbo on the GPU, Silero VAD on the CPU). Waits for Gabox's OK, mainly for the VAD on the CPU.

## B1. LLM engine (production code)

- [x] `backend/umi/engines/llm.py`: the `LLM` interface from contract section 6, as a streaming client
      to llama-server. Sends `chat_template_kwargs: {"enable_thinking": false}` and the grammar per
      request, strips `<think>` defensively, and stops when `cancel` is set.
- [x] Settings for the server URL, temperature (0.8), top_p (0.95) and max tokens.
- [x] Tests against `tools/stage_a/mock_llama_server.py` (streaming, cancel, server error).

**Done when:** `python -m pytest backend\tests -q` passes, and a script streams a real reply through
`ReplyParser` segment by segment.

> Done 2026-11-29: passed on the PC (real replies stream segment by segment; cancel stops llama-server
> at ~40 tokens). Numbers in `docs/DECISIONS.md`.

## B2. Turn manager

- [x] `backend/umi/turns.py`: turn rules 1–7 from contract section 4. One generating turn at a time;
      unprotected turns are cancelled by new user speech or text; barge-in keeps only the spoken
      segments; `#remember` / `#tool` are acted on only once the turn is protected.
- [x] Rule 7: language hint on every user message sent to the LLM (STT `lang` for voice, the word-list
      detector for text, last language when unknown), after any interruption prefix, never stored in
      history. Move the detector out of `tools/stage_a/persona_test.py` into `backend/umi/` and have
      the harness import it.
- [x] Before writing it, read `reference/OpenAmika/brain/PROTOCOL.md`; port what helps, with the header.
- [x] Tests for every rule, including cancel during the first segment and barge-in history.

**Done when:** the tests pass, and the persona test still passes its Stage A gates when run through
the turn manager's prompt building.

> Status 2026-11-29: `backend/umi/turns.py`, `language.py`, `prompt.py` and `backend/tests/test_turns.py`
> done; the persona test now builds its requests with `umi.turns.build_request` (byte-identical requests
> on the mock). OpenAmika's `PROTOCOL.md` was read; its design was followed, no code copied. Left: on the
> PC, `python tools\stage_a\persona_test.py --scenarios all --runs 2 --label qwen35-9b-b2`.
> Done 2026-11-29 on the PC: full run passes every gate but one probe (21/22, a `teasing` on "nada me sale
> bien"); 6 more `feelings` runs pass 12/12. The slip happens in ~1 of 8 runs: sampling, left for prompt
> tuning. See `docs/DECISIONS.md`.

## B3. Voice (Qwen3-TTS 0.6B)

- [x] `backend/umi/engines/tts.py`: the `TTS` interface. `emotion` maps to the voice instruction in
      contract section 1; `language` is `es` or `en`.
- [x] Design Umi's voice from `voice.design_prompt_en` in the card and save the reference clip to
      `voice/umi_ref.wav` *(to decide: commit it or keep it local)*.
- [x] Study `reference/OpenAmika/speech/tts_emotion.py`, `tts_pause.py` and `tts_text.py`; port what
      helps, with the OpenAmika header and their tests.
- [x] Measure time to first audio per sentence and VRAM, in Spanish and English.

**Done when:** a script speaks a Stage A transcript sentence by sentence with the right emotion, and
the numbers are in `docs/DECISIONS.md`.

> Status 2026-11-29: the 0.6B can't follow instructions, so contract v0.3 uses one reference clip per
> emotion (made once with the 1.7B VoiceDesign, `tools\stage_b\tts_check.py design`, kept local in
> `voice/refs/`). Engine `backend/umi/engines/tts.py` on faster-qwen3-tts (1.9x real time, first audio
> 0.42 s next to the 9B + Whisper), `tts_text.py` ported with its tests. `tts_emotion.py` and
> `tts_pause.py` were studied but not ported: they map OpenAmika's 69 emotion keys; Umi keeps a small
> pause table in `tts.py`. `speak_transcript.py` passed on the PC (numbers in `docs/DECISIONS.md`).
> Gabox (2026-11-29): emotions audible; clips stay local. Spanish clips remade from his pick
> ("¿Ya comiste algo hoy?") so every Spanish line has one voice; waiting for his ear check of that.

## B4. Hearing (VAD + STT)

- [x] `backend/umi/engines/vad.py` and `stt.py`: the `VAD` and `STT` interfaces with the B0 choices.
      (Whisper `small` until the B0 card is answered; VAD on the CPU pending the same card.)
- [x] Speculative start and commit pauses from turn rule 4 (500 ms / 900 ms, in settings).
- [x] Study `reference/OpenAmika/speech/stt_carry.py`; port what helps. (Ported as `backend/umi/stt_carry.py`, used in B5.)
- [x] Tests with recorded Spanish and English clips (keep the clips out of git if they contain your voice).
      Unit tests with fakes pass; the clip check is `tools/stage_b/hearing_check.py make` then `run`.
      Passed on 2026-11-29 on clips in Umi's voice (turbo: every clip; small: all but the first words of
      one unclear take). Gabox's own recordings skipped for now at his request; `run --wav` is ready for them.

**Done when:** recorded clips come back with the right text and language, and speech start/end
events fire on the right frames.

## B5. WebSocket voice flow

- [x] Implement contract section 3 in `backend/umi/app.py`: binary mic frames in; `state`,
      `transcript.partial` / `.final`, `turn.begin`, `reply.segment`, `audio.segment`, `turn.end` out;
      `playback.started` / `.finished` / `.stopped`, `interrupt`, `mic.set` handled.
      (The flow lives in `backend/umi/session.py`; `app.py` loads the engines and runs one session per socket.)
- [x] Client is checked against `hello` with contract `"0.3"`.
- [x] Tests with a fake client for a full turn, a cancelled turn and a barge-in (`backend/tests/test_session.py`).
- [x] Scripted spoken exchange on the PC: `tools/stage_b/voice_client.py`. Passed 2026-11-29: right
      words and language, barge-in twice in a row, no core errors. Voice-to-voice 4.4-6.4 s (B7).

**Done when:** the tests pass, and a scripted client can hold a short spoken exchange.

## B6. Minimal desktop shell

- [x] Create `frontend/` (React + Tailwind, packaged with Tauri): mic on/off, subtitles from
      `reply.segment`, audio playback from `audio.chunk` (contract v0.4) with `playback.*` events, a stop button.
      Placeholder avatar optional.
- [x] Mic capture in the webview with `echoCancellation`, `noiseSuppression`, `autoGainControl`.
      (Checked in Chromium with a fake mic against a fake core, then on the PC in the Tauri window, 2026-11-29.)
- [x] **Spike:** does the webview keep capturing while the window is hidden? If not, move capture into
      the core with echo cancellation and update contract section 3 first. **Yes:** 502 of 500 frames
      while hidden for 10 s (2026-11-29); capture stays in the webview.
- [x] Add the Tauri command to "Commands" in `CLAUDE.md` and the folder to the repo map.

**Done when:** you can talk to her from the app, and the spike's answer is in `docs/DECISIONS.md`.

## B7. Measure and tune

- [x] Log voice-to-voice latency per turn: end of your speech → first audio playing. Report median and p90.
      (The core logs every turn. Scripted clips: median 2.28 s, p90 2.77 s with the LLM yielding to the
      first sentence; 2.6 s median in 10 turns of Gabox's own voice in the app before that.)
- [x] Check VRAM with every model loaded during a long conversation. (81-clip session: flat, peak 11.85 GB
      incl. ~2.1 GB desktop; system RAM is the tight part, see DECISIONS.)
- [x] Rerun `python tools\stage_a\persona_test.py --scenarios all --runs 2` to confirm the brain still
      passes after any prompt or settings change. (Twice on 2026-11-29, the second with the B7 grammar: all pass.)
- [ ] Talk with her for at least 15 minutes in each language, including talking over her. *(Deferred by
      Gabox on 2026-11-29; the 81-clip scripted session stands in for now.)*

**Done when:** the numbers are in `docs/DECISIONS.md` and you've rated the voice.

## B8. Gate review

- [x] Compare against the gate below and log the decision in `docs/DECISIONS.md`. (Passed 2026-11-29.)
- [x] If it passed: set "Current stage" in `CLAUDE.md` to Stage C and ask for `docs/STAGE_C_TASKS.md`.
- [ ] If it failed: write down which checks failed and what to try next. Don't start Stage C.

---

## Stage B gate (draft)

| Check | Pass when |
| --- | --- |
| Voice-to-voice latency | median 2.5 s or less (end of your speech → first audio). Was 1.5 s from the Stage A notes; Gabox moved it to 2.5 s on 2026-11-29 after B7 reached 2.3 s |
| VRAM, all models loaded | about 11 GB or less (CLAUDE.md hard rule 2); nothing moved to the CPU without asking |
| Stage A brain gates | still pass with the turn manager (format, emotions, language, persona, probes) |
| Barge-in | she stops within one sentence, and history keeps only what she actually said |
| Cancelled turns | never write memory or run a tool |
| Your rating | voice sounds like Umi, emotions are audible, Spanish and English both natural: each 4/5 or more |
