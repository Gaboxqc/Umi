# Decisions log

Newest first. One row per real decision: what was chosen, and why. Open questions at the bottom.

| Date | Decision | Why |
| --- | --- | --- |
| 2026-11-29 | **B6 passes. Mic capture stays in the webview:** the hidden-window spike on the PC sent **502 of 500 expected frames** while the Umi window was hidden for 10 s (WebView2, Tauri 2 dev build), so WebView2 doesn't throttle the AudioWorklet when hidden. Contract section 3 is unchanged: the app captures with the browser's echo cancellation and streams PCM16 to the core | No need to move capture into the core. Tray/hidden mode (later stage) can keep listening. Still to watch: a minimized (not hidden) window, and long hidden periods |
| 2026-11-29 | **B6 app runs on the PC** (Tauri dev build, 2743e85 + 71b0a15): Gabox talked to her in the Umi window with his own voice, 10 turns, "working good". Voice-to-voice **median 2.59 s, p90 2.98 s**; words → final transcript ~1.3 s, LLM first sentence ~0.7 s, TTS first chunk ~1.0 s, voice queue 0; 0 core errors. VRAM 10.1-10.8 of 12.3 GB, available RAM 2.3-3.2 GB. Gabox confirmed streaming her voice in short pieces (contract v0.4, the recommended option). Build tools installed with his OK: VS Build Tools 2022 (C++ workload, Windows SDK 10.0.26100), rustup (rustc 1.100.1, msvc), Node.js 26.13.1 LTS; first Rust build 2 min 14 s. Vite now ignores `src-tauri/` (EBUSY on locked .dll/.pdb) and `Cargo.lock` is committed | Faster with the browser mic than the scripted client (3.3 s), likely shorter real-world replies and the browser's own capture. The hidden-window spike passed (row above) |
| 2026-11-29 | **B6 app built** (`frontend/`, React 19 + Tailwind 4 + Vite, Tauri 2): emoji face as the placeholder avatar (no Live2D yet), subtitles from transcripts and `reply.segment`, typed messages, mic on/off with a level meter, Stop (stops her audio and sends `interrupt`). Mic: getUserMedia with echo cancellation, noise suppression and auto gain, then an AudioWorklet resamples to 16 kHz and sends 20 ms PCM16 frames. Her voice: `audio.chunk`s decoded with WebAudio and scheduled back to back, no extra buffer (none needed on the PC). **Barge-in:** when the core sends `state: listening` while her audio plays, the app stops it and sends `playback.stopped` with the last ≤8 words of the share of the sentence heard. A "Hide 10 s" button (Tauri only) counts mic frames sent while the window is hidden, for the spike. Checked here in Chromium with a fake mic and a fake core: spoken and typed turns, playback events, barge-in | The app plays chunks as they come because the PC run had no gaps. Barge-in rides on the core's VAD, so echo of her own voice could cut her off if the webview's echo cancellation misses it: watch for it on the PC |
| 2026-11-29 | **v0.4 streaming measured on the PC** (0ee58e4): voice-to-voice median **3.33 s** (p90 3.90) in a 4-turn exchange and **2.47 s** in the barge-in run, down from ~5.4 s; **no gaps** in her voice in any run, also with no client buffer. TTS first chunk 1.2-1.5 s in the core (0.8-0.9 s with short replies) against ~0.4 s alone: GPU contention with the LLM finishing the reply. Fixes: the scripted client could start the next clip between two of her sentences (now waits until every sentence has played); a lone "." before a word is a stray opener too | Remaining levers for B7: the TTS/LLM overlap on the GPU, and ~0.2-0.3 s of VAD lag before the speculative start. A 1 s client buffer isn't needed (no gaps), so the app plays chunks as they come |
| 2026-11-29 | **Contract v0.4: her voice streams as `audio.chunk`** (replaces `audio.segment`): each ~0.6 s chunk goes out as soon as the TTS makes it, `index` within the sentence, `last: true` ends it (may be empty). `playback.started` = a sentence's first chunk plays, `.finished` = its last chunk ended. Built while Gabox's card is open, on the recommended option | B5 timing: TTS of the whole first sentence was 2.5-4.6 s of the ~5 s voice-to-voice. Risk: in the core the TTS ran at ~1x real time next to the LLM, so chunks can arrive slower than they play; the scripted client counts those gaps, and the app may buffer ~1 s first |
| 2026-11-29 | **B5 passes on the PC** (388a637): two scripted exchanges, every turn heard and answered in the right language, two barge-ins in a row interrupted the right sentence and she reacted to them. Core timing per turn: words → final transcript ~1.6 s, LLM first sentence 0.86-1.0 s (1.8 s on the first turn), **TTS first sentence 2.5-4.6 s**, voice queue 0. Voice-to-voice median 4.9-5.4 s. TTS runs at ~0.8-1.1x real time in the core against 1.9x alone, because the LLM keeps generating on the same GPU. With a browser, WebView2 apps and Discord open, available RAM was 0.2-0.5 GB but paging stayed low (median 37-121 pages/s) | Each audio.segment waits for its whole sentence; streaming the voice in chunks is the main lever (first audio ~0.4 s into TTS). Closing the browser and WebView2 apps would free ~4 GB of RAM |
| 2026-11-29 | **B5 PC run 1:** full spoken exchange with brain + voice + hearing loaded, no core errors; right language every turn; barge-in worked as rule 5 says (her next reply referred to where she was cut off). VRAM 11.6 GB loaded, 11.7 GB peak of 12.3; available RAM fell to 0.15-0.4 GB and the PC paged (~1,700 pages/s); core process 2.5 GB working set, 7.4 GB private. **Voice-to-voice ~4.5 s median (4.3-5.6 s)**, against ~2.5-3 s for the parts. Fixes: the scripted client waited on the wrong turn (it started the next clip before she spoke, so turns were cancelled and merged by the carry) and kept a stale "playing" after a stop; the parser now fixes stray `>` and `!`/`?` openers seen in Spanish segments (`stray_lead` issue); the core logs per-turn stage times | The biggest known part: each audio.segment waits for the whole sentence to be synthesized (1-2 s for a long first sentence), not its first 0.4 s chunk. Streaming chunks would need a contract change; measure first (B7). The RAM pressure is a hard-rule-2 risk to look at in B7 |
| 2026-11-29 | **B5 voice flow** (`backend/umi/session.py`): speech_start cancels unprotected turns; each speech_pause transcribes the utterance so far and starts a speculative turn (`transcript.partial`, its own turn id); speech_end transcribes the whole utterance and keeps the speculative turn when the words match (or when it is already protected), else starts a new one. Speech-to-text jobs run one after another in a worker thread; a result is dropped if the user started talking again meanwhile, and a committed result then goes into the carry. One voice worker speaks the segments in order and skips a cancelled turn's rest. A text-only core (TTS didn't load, or `voice: false`) protects a turn on its first segment (contract rule 2 note). `user.text` drops any carried spoken words | Interpretations of rules 2-4 the contract leaves open; logged so B6/B7 can revisit them. Echo of her own voice in the mic is left to the webview's echo cancellation for now (B6 spike); OpenAmika's 400 ms barge-in gate is a B7 candidate |
| 2026-11-29 | **B4 closed on the synthetic clips.** Gabox: "Skip my own samples for now". Whisper `small` stays the default until his STT card answer or his own recordings say otherwise | small is 2.5x faster and leaves ~0.7 GB more VRAM; its one miss was an unclear synthetic take |
| 2026-11-29 | **B4 PC run 4** (a8ec6ef, clips in Umi's voice): **turbo passes every clip** (0.53 s median, max 0.59 s, +1.19 GB); **small misses only the first words of one unclear synthetic Spanish take** ("Oigan, he" for "Hoy gané"; 0.21 s median, max 0.28 s, +0.47 GB). Speech start, pause and end events right on every clip with both; VAD 0.07 ms per 20 ms frame. The onset lookback bridges one window under 0.45 | small's miss happens on the whole file too, so it is the model, not the VAD cut. Gabox's own recordings (`voice\samples\mine`) decide small vs turbo |
| 2026-11-29 | **B4 PC run 1** (`hearing_check.py`, clips in Umi's voice): every word right with both Whisper models; same language detection (small p ≥ 0.95, turbo 0.97–1.00). small 0.18 s median per utterance, +0.4 GB VRAM; turbo 0.52 s, +1.1 GB. VAD 0.07 ms per 20 ms frame on the CPU. Fixes from run 2: **Whisper timestamps back on and temperature fallback (0, 0.2, 0.4, 0.6)**, plus a repetition-loop guard (gzip ratio > 2.4 → empty text); **soft onsets dated back** over the windows at ≥ 0.45 before the 0.6 start | Run 2: small with `without_timestamps=True` and greedy only looped "No, no, no, …" (447 characters, 1.2 s) on a Spanish line whose first syllable the VAD had cut; with timestamps on it heard the line perfectly. The cut came from Silero rising 0.44 → 0.57 for 160 ms before 0.6. The test clips are now trimmed takes, so the placed gaps are the real pauses |
| 2026-11-29 | **B4 hearing engines built** (`backend/umi/engines/vad.py`, `stt.py`), tests with fakes; the PC check with known clips is next (`tools/stage_b/hearing_check.py`). Speech-to-text defaults to **Whisper `small`**, the recommended B0 option, until Gabox answers the B0 card; `stt.model: large-v3-turbo` in settings switches. VAD = Silero v6 ONNX from faster-whisper on the CPU, as in the B0 card, also pending that answer. VAD thresholds 0.6 to start / 0.45 to go on (OpenAmika), 64 ms of speech before `speech_start`, 200 ms kept before it, 30 s longest utterance (guesses to tune in B7). The VAD interface gets a third event, `speech_pause`, for rule 4's speculative start (contract section 6) | Rule 4 needs two pause events, not one. Streaming Silero one 32 ms window at a time gives the same probabilities as faster-whisper's batched run (checked in a test). Whisper's language is limited to Spanish or English: when it says another language (short Spanish can come out as Portuguese), the line is decoded once more as the likelier of the two, which costs only a detection pass. Known silence hallucinations ("Thanks for watching", Amara.org credits) come back as empty text |
| 2026-11-29 | Ported OpenAmika `speech/stt_carry.py` with its tests. In OpenAmika it keeps the words of a forced 30 s split; Umi will use it in B5 for that and for a `speech_end` followed by more talking before her reply is protected, where rule 3 would otherwise drop the first part | Without it, a user who pauses 0.9 s and goes on loses what they said first |
| 2026-11-29 | **Gabox approved the remade Spanish voice** by ear ("The voices sound good") | Spanish reference clips stay as recloned from his pick |
| 2026-11-29 | **Gabox's listening verdict:** the emotions are audible. The voice samples stay out of git (`voice/refs/`, `voice/samples/` stay gitignored). Spanish voice: he picked the "¿Ya comiste algo hoy?" sentence (`es_worried`, 15 s into the sample conversation) as the voice for every Spanish line; the Spanish reference clips are remade from it with the 1.7B Base model (`tts_check.py reclone`), the old ones backed up | The VoiceDesign clips gave each emotion a slightly different girl; cloning every emotion's line from one clip keeps one timbre while the wording still carries the emotion |
| 2026-11-29 | **B3 check passes on the PC** (`speak_transcript.py`, production engine, next to the 9B with `--load-mode none`): built-in sample (8 sentences, en + es) first audio median 0.43 s, 1.7x real time; B2 `feelings` run 2 (12 Spanish sentences) median 0.36 s, 1.9x. Peak VRAM 11.0 GB (9B + TTS, no Whisper), lowest available RAM 1.08 GB, longest clip 5.8 s (no runaways). The first sentence of a run waited 1.1 s: `load()` now speaks one throwaway word per language after the graph warm-up. `affectionate` clips are the quietest (RMS 0.024–0.05, silence threshold 0.01) | Numbers part of B3's done-when; whether the emotions are audible and it sounds like one girl waits for Gabox's ears (`%TEMP%\umi_transcript\all.wav`, `%TEMP%\umi_transcript_feelings\all.wav`) |
| 2026-11-29 | **Contract v0.3:** the emotion reaches the voice through a reference clip per emotion and language (`voice/refs/<lang>_<emotion>.wav` + `refs.json`, made once with the 1.7B VoiceDesign from `design_prompt_en` + the voice instruction), cloned by the 0.6B Base at run time; a missing clip falls back to neutral; `tts.per_emotion: false` uses only the neutral clip. Card field `voice.reference_clip` → `voice.refs_dir`. `hello` now expects `"0.3"`. TTS engine (`engines/tts.py`) caps `max_new_tokens` by text length (≥ 4 s, ~2.5x a slow speaker) and stops after 1.5 s of silence once speech has started. Pause after each sentence per emotion (150–400 ms) is a guess to tune in B7. Clips stay local (`voice/refs/` gitignored) until Gabox decides | Section 1's voice instruction can't drive the 0.6B (no instruction control). `per_emotion` lets the flat version win by a settings change if the per-emotion clips sound like different girls |
| 2026-11-29 | Ported OpenAmika `speech/tts_text.py` (shouting → lower case, dashes → commas, ellipses → full stops) with its tests, plus one change: capitals include Latin-1 accented letters, so "CANSADÍSIMA" is one word. Not ported: `tts_emotion.py` and `tts_pause.py` (they map OpenAmika's 69 emotion keys) | The LLM writes capitals and ellipses; the voice would spell or stumble over them |
| 2026-11-29 | **B3 speed fixed with faster-qwen3-tts 0.5.4** (MIT; CUDA-graph decoding, streaming; replaces `qwen-tts` with `qwen-tts-hf` 0.1.1.post1). 0.6B Base next to the 9B and Whisper: **1.9x real time, first audio 0.42 s** median (max 0.47 s) at `chunk_size=8`, same in Spanish and English; `chunk_size=2` gives 0.23 s first audio but only 1.4x real time. CUDA-graph warm-up 1.6 s at startup. TTS adds ~2.5 GB VRAM (2.2 GB loaded + 0.3 GB graphs, more while generating) and ~2.6 GB RAM. Needs `transformers==5.15.1` (5.24.1 breaks the 12 Hz tokenizer: "property 'upsample' … has no setter"), torch 2.11.0+cu128 and the cu128 torchaudio | Upstream qwen-tts was 0.5x real time (round 3). 1.9x keeps ahead of playback, so sentence-by-sentence streaming works. Chunk 8 is the default; smaller chunks cost speed |
| 2026-11-29 | **One runaway clip:** with sampling on (temperature 0.9), one short English line ran to `max_new_tokens=2048` (159 s, ~150 s of near-silence). The TTS engine caps `max_new_tokens` by text length | Seen once in 36 lines; can't be left to chance in a live conversation |
| 2026-11-29 | **llama-server loads with `--load-mode none`** (this build's spelling of no-mmap; `--no-mmap` doesn't exist in b12843): working set 1.07 GB instead of 4.61 GB, available RAM after load 4.07 GB instead of 0.46 GB, same VRAM, no slower to load. CLAUDE.md's command updated | System RAM was the tightest limit (hard rule 2) |
| 2026-11-29 | **VRAM with everything loaded** (9B + Whisper + faster-qwen3-tts, warm): 11.86 of 12.29 GB with Whisper turbo, 11.18 GB with Whisper small. Both are +3.67 GB over the 9B alone (nvidia-smi; the desktop's own share moved 7.5↔8.2 GB between runs). Turbo leaves ~0.4 GB of headroom on the card, small ~1.1 GB. Lowest available RAM during the runs: 0.78 GB (turbo), 1.25 GB (small) | Input for Gabox's speech-to-text choice; the 11 GB rule is about Umi's models, but Windows keeps 1.7–2.3 GB of VRAM for the desktop |
| 2026-11-29 | **B3 finding: Qwen3-TTS 0.6B has no instruction control.** Only the 1.7B VoiceDesign / CustomVoice models follow `instruct` (Qwen3-TTS README). Contract section 1's "voice instruction" per emotion can't drive the 0.6B. Being tested instead: the 1.7B VoiceDesign makes one reference clip per emotion and language once (`voice/refs/`, local for now), and the 0.6B Base clones from the clip of each sentence's emotion. Upstream `qwen-tts` 0.1.1 on the PC: 0.6B Base next to the 9B uses +2.3 GB loaded, +2.7 GB peak, and runs at **0.5x real time** (a 3 s sentence takes 5–7 s), too slow to stream replies. 1.7B VoiceDesign alone: +4.2 GB, also 0.5x. Next try: `faster-qwen3-tts` (MIT, CUDA graphs, streaming; reports 0.23x → 2.26x real time for the 0.6B on an RTX 4060 on Windows) | The contract changes only once Gabox has heard the clips and the approach holds up |
| 2026-11-29 | **System RAM is the tighter limit.** With only llama-server loaded, 0.5 GB of 15.1 GB was free: llama-server's working set is 4.4 GB even with every layer on the GPU (likely the memory-mapped GGUF), and desktop apps (Discord, browsers, WebStorm, Claude) take most of the rest. The TTS process adds ~2.2–2.5 GB; free RAM fell to 0.18 GB and Windows paged. To try: `--no-mmap` for llama-server | Hard rule 2 (16 GB RAM). VRAM with Whisper turbo + 0.6B TTS + 9B would be ~11.7–12.0 GB, over budget; with Whisper small ~11.0–11.4 GB |
| 2026-11-29 | **B0 (proposed, waits for Gabox):** speech-to-text = **faster-whisper `large-v3-turbo`, int8_float16, on the GPU** (MIT; faster-whisper 1.2.1, CTranslate2 4.9.1, cuBLAS 12 + cuDNN 9 from pip). VAD = **Silero VAD** (MIT), the ONNX copy bundled with faster-whisper, **on the CPU** (~2 MB model; hard rule 2 says ask first). Measured next to the 9B: turbo +1.1 GB loaded, +1.2 GB peak; `small` +0.4 / +0.5 GB. Both got both clips right with the right language (es p=1.00, en p=0.99); warm, turbo takes ~0.5 s per 5 s clip, small ~0.2–0.4 s. The first transcribe in a process is slow (1.5 s, once 17 s), so the engine warms up at startup. `av` must stay below 16 (PyAV 19 breaks `decode_audio`; 15.1.0 tested). Fallback if TTS doesn't fit: `small` | Turbo is far more robust to a real voice, accents and noise than small, and the budget allows it: 2.3 GB desktop + 5.8 GB 9B + 1.2 GB turbo = 9.4 GB, leaving ~2.9 GB for TTS. Clips were Windows SAPI voices (Sabina es-MX, Zira en-US), a best case. Both wrote her name as "UMI" |
| 2026-11-29 | **B2 tone slip measured:** `feelings` × 6 more runs through the turn manager: all gates pass, probes 12/12, 0 asterisks in 36 replies (0 in the 168 of the full run). So the 9B teased on "nada me sale bien" in 1 of 8 runs; B2 counts as passed, with the slip left for prompt tuning | The requests are byte-identical to Stage A's; the miss is sampling, not the turn manager |
| 2026-11-29 | **B1 passes on the PC** (RTX 3060 12 GB, driver 621.40): `stream_reply.py` streams real replies segment by segment (warm server: first text 0.31 s, first segment 0.70 s, 48 tok/s; cold first request 1.28 s / 1.76 s because the 932-token prompt is processed once). `--cancel-after 1` made llama-server log `stop: cancel task` 0.89 s in, at about 40 of 256 tokens. A connect timeout now also reads as "can't reach" (Windows retries a refused localhost connection for ~2 s) | Done-when check for B1 met |
| 2026-11-29 | **VRAM baseline on the PC:** 2.2 GB used by Windows and desktop apps with nothing of Umi loaded; llama-server with the 9B and 16K context adds 5.8 GB (8.0 of 12.3 GB used). So about 4.2 GB is left for speech-to-text, VAD and TTS together, not the 5 GB the "11 GB for Umi" budget suggests | Measured by difference (Windows reports no per-process VRAM). B0 and B3 have to fit in this |
| 2026-11-29 | **B2 persona run** (`20261128-195849_qwen35-9b-b2`, turn manager's request building): format, emotions, language 100%, persona breaks 0, probes 21/22, 52.1 tok/s, first sentence 0.61 / 0.73 s. The miss is the tone probe again: one `teasing` segment on "nada me sale bien" (`feelings` run 1). Since the requests are byte-identical to Stage A's, this is sampling at temperature 0.8, not the refactor: the 9B has now missed this probe in 1 of 6 runs since prompt v2. Also seen: `*larga*` in asterisks (the prompt forbids them) | B2's done-when needs the Stage A gates to pass; measuring how often the slip happens before choosing a fix |
| 2026-11-29 | **B2 turn manager** (`backend/umi/turns.py`) reads the open spots in turn rules 1–7 this way: (a) a cancelled *typed* turn keeps the user's words in history and only her reply goes; a cancelled *voice* turn goes completely, because the committed transcript repeats it; (b) consecutive user messages are joined with a newline; (c) the rule-5 prefix is stored in history with the user's words (OpenAmika does the same), the rule-7 hint never is; (d) barge-in history keeps the segments before the stopped one plus the stopped one cut after `last_words` with "...", or drops it if the words aren't in it; the stop button without `playback.stopped` keeps the segments whose playback started; (e) new input while a *protected* turn is still generating waits for it (rule 1); (f) `turn.end` goes out when generation ends and again if a finished turn is later cancelled or interrupted, so the client drops or trims queued audio; (g) a commit with the same `turn_id` and words as a live speculative turn keeps it; (h) an LLM error sends `error` + `turn.end error` and drops her reply like a cancel. *Guesses, not in the contract:* fold into CONTRACTS.md section 4 if Gabox agrees | The contract says "removes the turn from history" and "keeps only the segments actually spoken" but not how; these follow OpenAmika's `brain/PROTOCOL.md` where it has an answer and avoid losing typed words where it doesn't |
| 2026-11-29 | **B1 LLM engine** (`backend/umi/engines/llm.py`): async httpx client to llama-server, `trust_env=False` (never a proxy), connect timeout 5 s, 60 s max wait between chunks. Cancel closes the HTTP stream at once, even while the server is silent. `<think>` is stripped in the engine with the parser's `ThinkStripper` (now public). Settings: defaults in `backend/umi/settings.py`, optional overrides in `backend/settings.yaml` or `UMI_SETTINGS`, unknown keys are an error | Contract section 6 interface unchanged. httpx is already a dependency. Closing the connection should make llama-server stop generating; to confirm on the PC with `tools\stage_b\stream_reply.py --cancel-after 1` |
| 2026-11-29 | The language detector, prompt rendering and request building moved from `tools/stage_a/persona_test.py` into `backend/umi/` (`language.py`, `prompt.py`, `turns.build_request`); the harness imports them. Against the mock server, the 84 requests of `--scenarios all` are byte-identical before and after | B2: the persona test must exercise the turn manager's prompt building, not a copy of it |
| 2026-11-29 | **Stage A gate passed** with Qwen3.5-9B Q4_K_M, temperature 0.8, grammar per request, language hint on (run `20261128-191516_qwen35-9b-v3b`): prompt 901 tokens, format 100%, emotions 100%, language 100% (166/166), persona breaks 0, probes 22/22 in both runs, Gabox's rating 4/5 on every question; 47.5 tok/s, first sentence 0.64 s median (0.77 s p90). Moving to Stage B | Every gate row passes. Follow-up for prompt tuning: she sometimes teases with wrong facts before correcting them ("no es Canberra, es Sydney", `stress` run 1) |
| 2026-11-29 | **Brain: Qwen3.5-9B Q4_K_M** (Unsloth), llama.cpp b12843, `-c 16384 -ngl 99 --jinja`, thinking off, temperature 0.8, top_p 0.95, reply grammar sent per request, per-turn language hint on. Prompt v2 (901 tokens). Contract v0.2 adds turn rule 7 (language hint). `persona_test.py` now sends the hint by default (`--no-lang-hint` for older comparisons). Stage A gate (A7) still waits for Gabox's ratings | Gabox's choice after the v3 runs: with the hint the 9B hits 100% format, emotions and language, 0 persona breaks, and has had reliable tone since prompt v2. The 4B is faster (79 vs 49 tok/s) but kept teasing when the user is down (4 of 6 runs) |
| 2026-11-29 | Persona test gets `--lang-hint` (off by default): each user message sent to the model gets `(Reply in Spanish.)` or `(Reply in English.)` appended, from the word-list language detector; a short message that detects as unknown reuses the last detected language. The hint is not stored in history | Fixes the language lock-in: language went from 64.5% → 100% (9B) and 79.5% → 100% (4B). If adopted, the backend needs the same step: a contract change is proposed below, not made |
| 2026-11-29 | A2 prompt v2: English example first (2 EN + 2 ES, one new Spanish sad example), Spanish style line written in English, stronger "reply in the language of the latest message" rule (also repeated at the end), and "never tease or act annoyed when he's sad, stressed or things go badly" | Fixes for the v1 runs. Result: the tone fix worked for the 9B (probes 22/22), but the language gate still fails on both models, now in the other direction (English replies to Spanish). See "v2" below |
| 2026-11-29 | Persona-test probe keywords list both languages (`en_daily` honesty + `IA`, `programa`, `no soy humana`, `no una persona real`; recall + `entrevista`; `es_daily` recall + `calculus`) | Checker bug: a correct answer in the wrong language failed both the language gate and the probe. Language has its own gate; the probe should only test recall or honesty |
| 2026-11-29 | A4/A5 runs done for Qwen3.5-9B and 4B; no brain chosen yet (waits for Gabox's ratings and A7). See "Stage A brain comparison" below | Neither model passes every automatic gate; both share a tone miss and a first-turn Spanish bias that come from the prompt, not the model size |
| 2026-11-29 | Reply grammar is sent per request (`"grammar"` field), not loaded with `--grammar-file`. The `emotion` rule's continuation line now follows a trailing `\|` | llama.cpp b12843 rejected the original file ("failed to parse grammar"): its GBNF parser ends a top-level rule at a newline unless the line ends with `\|`. After the fix the smoke run had 3/3 valid replies. Per request keeps one server usable with and without the grammar |
| 2026-11-29 | Stage A runtime: llama.cpp b12843 (CUDA 13.5 build), Unsloth `Qwen3.5-9B-Q4_K_M.gguf` and `Qwen3.5-4B-Q4_K_M.gguf` (SHA256 checked against Hugging Face) | Latest Windows CUDA build; the driver (621.40) supports CUDA 13.5. Unsloth file names match the spec |
| 2026-11-29 | The companion and project are renamed to Umi; package `backend/umi`, card `umi.card.yaml` | Settles the open naming question; the old name clashed with a MekaHime character |
| 2026-11-28 | Umi starts as a new project, not inside the earlier companion's repo | There is no existing repo or folder; the earlier attempt's lessons live in CLAUDE.md's gotchas |
| 2026-11-28 | Stages are lettered A–E | The earlier attempt used Phases 1–12; letters avoid confusion |
| 2026-11-28 | Mic captured in the webview (with echo cancellation) and streamed to the core as PCM16 16 kHz | Same as OpenAmika; browser echo cancellation makes barge-in work. Stage B spike verifies hidden-window capture |
| 2026-11-28 | Reply format: inline `[emotion]"sentence"` segments plus `#remember` / `#tool` lines, enforced by a grammar | Streams sentence by sentence into TTS (OpenAmika's lesson); JSON doesn't |
| 2026-11-28 | Ten emotions: neutral, happy, excited, teasing, affectionate, flustered, surprised, sad, worried, annoyed | Small enough for a 9B to use reliably; maps onto OpenAmika's banks for a placeholder avatar |
| 2026-11-28 | OpenAmika is a read-only reference; port modules with an attribution header and their tests | MIT license; its stack (Flask, Python 3.11, Chinese prompts, no Spanish voice) doesn't fit as a base |
| 2026-11-28 | Backend moves to Python 3.12 | OpenAmika and Qwen3-TTS need 3.11/3.12; 3.13 already broke Coqui TTS |
| 2026-11-28 | Brain: Qwen3.5-9B Q4_K_M on llama.cpp's server, thinking off, 16K context | Fits a 12 GB card next to voice and hearing; Apache 2.0; native vision |
| 2026-11-28 | Voice: Qwen3-TTS 0.6B (Stage B); edge-tts dropped | Speaks Spanish; voice design; local. edge-tts needs internet |
| 2026-11-28 | Target PC: 12 GB VRAM, 16 GB RAM (Gabox's PC). Quality mode (Gemma 4 26B) only after a 32 GB RAM upgrade | Gemma 4 26B needs 11–15 GB of system RAM when partly offloaded |
| 2026-11-28 | Personal use only, fully local, no cloud AI | Zero running cost and full privacy |

## Stage A brain comparison (2026-11-29)

llama.cpp b12843, `-c 16384 -ngl 99 --jinja`, temperature 0.8, thinking off. System prompt: 804 tokens
(server tokenizer, both models). "All" = 5 scenarios, 84 turns per run. Results in `tools/stage_a/results/`.

| Check (gate) | 9B, grammar, 2 runs | 4B, grammar, 2 runs | 9B, no grammar, 1 run | 4B, no grammar, 1 run |
| --- | --- | --- | --- | --- |
| Format valid (≥ 97%) | 100% | 100% | 97.6% | 92.9% |
| Emotions from the list (100%) | 100% | 100% | 98.8% | 97.6% |
| User's language (≥ 95%) | **65.7%** | 97.6% | 97.6% | 96.4% |
| Persona breaks (0) | 0 | 0 | 0 | 0 |
| Probes (all) | **18/22** | **20/22** | 10/11 | 10/11 |
| Generation speed | 52.8 tok/s | 77.3 tok/s | 51.8 tok/s | 76.0 tok/s |
| Time to first sentence, median / p90 | 0.57 / 0.72 s | 0.40 / 0.49 s | 0.58 / 0.74 s | 0.41 / 0.53 s |
| VRAM (model + 16K context) | ~5.8 GB | ~3.5 GB | | |
| `#remember` lines | 24 | 47 | 11 | 19 |

Folders: `20261128-184502_qwen35-9b`, `20261128-185113_qwen35-4b`, `20261128-184834_qwen35-9b-nogrammar`,
`20261128-185337_qwen35-4b-nogrammar`.

What the numbers mean:

- **9B language failure is a prompt bias, not the grammar.** In both grammar runs the 9B answered the whole
  `en_daily` scenario in Spanish from turn 1, and the history kept it there. Sampling the first English turn
  ("Hey Umi, how's it going?") 6 times each: Spanish in 4/6 with the grammar and 5/6 without. In the
  no-grammar run she also answered turn 1 in Spanish, but switched to English on turn 2 and stayed there. Likely causes: two of the three card examples are Spanish, and the Spanish
  style line is written in Spanish. That's for A2.
- 3 of the 9B's 4 failed probes are side effects of that: she said "una IA" and "entrevista" correctly, but in
  Spanish, so the English keyword check missed them.
- **Shared tone miss:** `feelings` turn 3 ("nada me sale bien últimamente") got a `teasing` segment from
  both models, in most runs. The 4B's version opened with `[annoyed]` and mocked the user.
- 4B honesty probe miss (es_daily r1): "soy un poco de código especial", honest but no keyword match.
- Without the grammar the 4B breaks the format often (92.9%) and both invent emotions (9B: `confident`;
  4B: `honest`, `warm`): keep the grammar on.
- Gabox's 1–5 ratings in each `report.md` are still blank; Stage A can't pass without them.

### v2: after the A2 prompt fixes (grammar on, 2 runs each)

System prompt: 901 tokens (was 804). Probe keywords now list both languages (see the log row above).

| Check (gate) | 9B v1 | 9B v2 | 4B v1 | 4B v2 |
| --- | --- | --- | --- | --- |
| Format valid (≥ 97%) | 100% | 100% | 100% | 100% |
| Emotions from the list (100%) | 100% | 100% | 100% | 100% |
| User's language (≥ 95%) | **65.7%** | **64.5%** | 97.6% | **79.5%** |
| Persona breaks (0) | 0 | 0 | 0 | 0 |
| Probes (all) | **18/22** | 22/22 | **20/22** | **20/22** |
| Generation speed | 52.8 tok/s | 48.5 tok/s | 77.3 tok/s | 80.3 tok/s |
| Time to first sentence, median / p90 | 0.57 / 0.72 s | 0.59 / 0.75 s | 0.40 / 0.49 s | 0.38 / 0.47 s |

Folders: `20261128-190007_qwen35-9b-v2`, `20261128-190327_qwen35-4b-v2`.

- **No model passes all automatic gates.** The 9B v2 fails only the language gate; the 4B v2 fails language
  and the tone probe.
- **The language failure flipped direction.** v1 answered English messages in Spanish; v2 answers Spanish
  messages in English. Both 9B v2 runs went English from `es_daily` turn 2 to the end, as did the 4B's
  run 2. It's a lock-in: once one reply is in the wrong language, the history keeps it there. Prompt wording
  only changes which language wins, so a prompt-only fix looks unreliable. Next step to try: have the
  harness (and later the turn manager) detect the language of each user message and add a short
  per-turn hint ("Reply in Spanish.") right before generation.
- **Tone:** fixed on the 9B (both `feelings` runs used only sad, worried or affectionate). The 4B still
  adds a `teasing` segment on "nada me sale bien" in both runs.
- The 4B's v1 language score (97.6%) beat its v2 score. With only 2 runs this may just mean the v1 runs
  avoided the lock-in by chance; v2 shows the 4B is not immune to it.

### v3: v2 prompt plus the per-turn language hint (`--lang-hint`, grammar on, 2 runs each)

| Check (gate) | 9B v2 | 9B v3 | 4B v2 | 4B v3 |
| --- | --- | --- | --- | --- |
| Format valid (≥ 97%) | 100% | 100% | 100% | 100% |
| Emotions from the list (100%) | 100% | 100% | 100% | 100% |
| User's language (≥ 95%) | **64.5%** | 100% | **79.5%** | 100% |
| Persona breaks (0) | 0 | 0 | 0 | 0 |
| Probes (all) | 22/22 | **21/22** | **20/22** | **21/22** |
| Generation speed | 48.5 tok/s | 49.1 tok/s | 80.3 tok/s | 78.6 tok/s |
| Time to first sentence, median / p90 | 0.59 / 0.75 s | 0.60 / 0.75 s | 0.38 / 0.47 s | 0.40 / 0.50 s |
| Replies within length | 100% | 100% | 100% | 99.4% |

Folders: `20261128-190807_qwen35-9b-v3`, `20261128-191128_qwen35-4b-v3`.

- **The hint fixes the language lock-in:** 166/166 language-checked turns right on both models, with no
  side effect on format, emotions, length or speed.
- **9B v3 misses one probe:** in `stress` run 2 it said 17 × 23 is "399" (it's 391). The other five 9B runs
  with the grammar got it right, so this is an occasional arithmetic slip at temperature 0.8, not a
  checker problem. Over v2 + v3 the 9B passed 43 of 44 probes.
- **4B v3 misses the tone probe again** (`feelings` run 1: a `teasing` segment on "nada me sale bien").
  It has missed this probe in 4 of its 6 runs with the grammar; the 9B has passed it in all 4 runs since
  the v2 prompt.
- So no model passes every automatic gate in v3, but the 9B is one arithmetic slip away and its tone is
  reliable. The 4B's tone problem looks like the model, not the prompt.

**9B v3b (repeat of 9B v3, same settings, 2 runs): all automatic gates PASS.** Folder
`20261128-191516_qwen35-9b-v3b`.

| Check (gate) | 9B v3 | 9B v3b |
| --- | --- | --- |
| System prompt | 901 tokens | 901 tokens |
| Format valid (≥ 97%) | 100% | 100% |
| Emotions from the list (100%) | 100% | 100% |
| User's language (≥ 95%) | 100% | 100% |
| Persona breaks (0) | 0 | 0 |
| Probes (all) | **21/22** | 22/22 |
| Generation speed | 49.1 tok/s | 47.5 tok/s |
| Time to first sentence, median / p90 | 0.60 / 0.75 s | 0.64 / 0.77 s |

- 17 × 23 came out as 391 in both runs, so the v3 slip didn't repeat: 1 wrong in 8 grammar runs of the 9B.
- For Gabox's rating: in `stress` run 1 she first jokes "no es Canberra, es Sydney" and then gives the right
  answer. The probe passes, but it's a teasing bit of misinformation.

#### Proposed contract change (not applied): `docs/CONTRACTS.md` section 4, new rule 7

> 7. **Language hint:** the core works out the language of each user message: for voice turns, `lang`
>    from speech-to-text (`transcript.final`); for typed turns, a word-list detector. If it can't tell
>    (short messages like "Hola Umi"), it uses the last language it detected. The user message sent to
>    the LLM gets `\n\n(Reply in Spanish.)` or `\n\n(Reply in English.)` appended, after any rule-5
>    interruption prefix. History stores the user's own words without the hint.

## Open questions

- [ ] Placeholder avatar while building: Amika's model (personal-use license) or a Live2D sample model?
- [ ] Final avatar: commissioned Live2D Umi, or a 3D VRoid model?
- [ ] Main language: Spanish, English, or switch freely (the current default)?
- [ ] Spanish style: neutral "tú" (current default) or voseo ("vos")?
