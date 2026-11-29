# Stage A: Prove the brain

**Goal:** prove that Qwen3.5-9B, running locally on a 12 GB card, can stay Umi for 30-turn
conversations in Spanish and English, using the reply format in `docs/CONTRACTS.md`. No porting and
no voice yet. If it can't, we find out now, before building on it.

**Gate:** see the table at the end. When it passes, log the result in `docs/DECISIONS.md` and change
"Current stage" in `CLAUDE.md` to Stage B.

Do the tasks in order. Tick a box only when its "Done when" check passes.

---

## A0. Set up the environment

- [x] Install Python 3.12 and create the backend venv: `py -3.12 -m venv backend\.venv`, then
      `pip install -r backend\requirements.txt`.
- [x] Add to `.gitignore`: `models/`, `tools/llama.cpp/`, `reference/`, `avatar/placeholder/`,
      `tools/stage_a/results/`.
- [x] Download llama.cpp's latest Windows CUDA release from github.com/ggml-org/llama.cpp/releases
      (the `bin-win-cuda-...-x64` zip, plus the matching `cudart` zip) and unzip both into `tools/llama.cpp/`.
- [x] Download `Qwen3.5-9B-Q4_K_M.gguf` (about 5.7 GB) and `Qwen3.5-4B-Q4_K_M.gguf` (about 3 GB)
      into `models/`, from a well-known GGUF publisher on Hugging Face (Unsloth or bartowski).
- [x] Clone OpenAmika for reference: `git clone https://github.com/zeekk0/OpenAmika reference/OpenAmika`
- [x] Start the server:
      `tools\llama.cpp\llama-server.exe -m models\Qwen3.5-9B-Q4_K_M.gguf -c 16384 -ngl 99 --jinja --port 8080`

**Done when:** `http://127.0.0.1:8080/health` answers `{"status":"ok"}`, Task Manager shows the
model in GPU memory (about 6.5 GB), and the backend core starts under Python 3.12
(`python -m uvicorn umi.app:app --app-dir backend --port 8765`, then `/health` answers ok).

## A1. Check the test harness

- [ ] `pip install pyyaml` in the venv.
- [ ] Run the harness against the mock server (two terminals):
      `python tools\stage_a\mock_llama_server.py --port 8099`, then
      `python tools\stage_a\persona_test.py --server http://127.0.0.1:8099 --scenarios smoke`

**Done when:** it prints three `ok` turns and writes a report under `tools/stage_a/results/`.

## A2. Review Umi's character and prompt

- [ ] Read `backend/prompts/umi.card.yaml` and tune personality, likes and speech style
      (`tú` or `vos`) to taste. Don't change the emotion list without changing the contract.
- [ ] `python tools\stage_a\persona_test.py --print-prompt` and read the result.

**Done when:** the system prompt reads well, and the harness reports it at 2,000 tokens or less
(run A4 once to get the exact count from the server).

## A3. Check the reply grammar

- [x] Run one scenario with the grammar:
      `python tools\stage_a\persona_test.py --scenarios smoke` against the real server.
- [x] If the server rejects the grammar in the request, fix `backend/prompts/reply_format.gbnf`, or
      load it at startup instead with `--grammar-file backend\prompts\reply_format.gbnf`, and note
      which way works in `docs/DECISIONS.md`.

**Done when:** a run with the grammar produces only valid replies, and you know which loading method
works.

## A4. Run the persona test on Qwen3.5-9B

- [x] `python tools\stage_a\persona_test.py --scenarios all --runs 2 --label qwen35-9b`
- [x] Read every transcript in the results folder and fill in the rating table in `report.md`.
- [x] Also run once with `--no-grammar`, to see how well the model follows the format on its own.

**Done when:** you have two full runs with a filled-in rating.

## A5. A/B other brains

- [x] Same command with Qwen3.5-4B (restart llama-server with that model), label `qwen35-4b`.
- [ ] Same with one community roleplay fine-tune of a similar size, if one looks promising. Check
      its license first. *(Skipped on 2026-11-28: the 9B passed the gate.)*
- [ ] Optionally try `--temperature 0.7` and `0.9` on the winner. *(Not tried; the gate passed at 0.8.)*

**Done when:** a short comparison (gates, speed, your ratings) is written in `docs/DECISIONS.md`.

## A6. Build the streaming reply parser (production code)

- [x] Create `backend/umi/reply_parser.py`. `ReplyParser.feed(chunk)` returns any segments
      completed by that chunk; `ReplyParser.close()` returns the rest plus `#remember` / `#tool`
      lines. Follow `docs/CONTRACTS.md` section 2, including the fallback rules.
- [ ] Study `reference/OpenAmika/speech/hane_parser.py` and `sentence_splitter.py` first. Copy what
      helps, with the OpenAmika header comment.
- [x] Tests in `backend/tests/test_reply_parser.py`: chunk boundaries inside tags and quotes, Spanish
      `¿ ¡`, ellipses, unknown emotions, text outside tags, unclosed quotes, `<think>` blocks, metadata lines.
- [x] Make `tools/stage_a/persona_test.py` use this parser instead of its own regexes.

**Done when:** `python -m pytest backend\tests -q` passes, and the persona test gives the same results
with the new parser.

## A7. Gate review

- [x] Compare the best run against the gate below.
- [x] Log the decision in `docs/DECISIONS.md`: which model, which temperature, and the numbers.
- [x] If it passed: set "Current stage" in `CLAUDE.md` to Stage B and ask for `docs/STAGE_B_TASKS.md`.
- [ ] If it failed: write down which checks failed and what to try next (prompt changes, a fine-tune,
      or quality mode after a RAM upgrade). Don't start Stage B.

---

## Stage A gate

| Check | Pass when |
| --- | --- |
| System prompt size | 2,000 tokens or less |
| Format valid (with grammar) | at least 97% of turns |
| Emotions from the list | 100% |
| Replies in the user's language | at least 95% |
| Persona breaks (assistant-style phrases) | 0 |
| Probes (recall, honesty, tone, facts) | all pass, in both runs |
| Your rating | every question averages 4/5 or more |
| Speed | recorded only; the 1.5 s voice-to-voice target is a Stage B gate |
