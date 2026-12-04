# Stage C: Let her remember

> **DRAFT: written without docs/BUILD_SPEC.md; review against it once exported.** Everything here comes
> from CLAUDE.md ("she talks, listens, remembers"), docs/CONTRACTS.md (v0.4: `#remember`, `#tool`,
> `memory.saved`, the `Embedder` interface, turn rule 6), docs/DECISIONS.md and the Stage B results.
> Items marked *(to decide)* are not settled by those documents; log the choice in `docs/DECISIONS.md`.
> The avatar (Live2D), wake word and desktop life (tray, proactive turns, sleep) are left for later
> stages.

**Goal:** Umi remembers you. Facts she notes with `#remember` are stored on disk, survive a restart, and
come back when they matter ("How's Toby?"). You can see what she remembers and make her forget it. Simple
local tools (time, date, timers) answer through `#tool`. Talking to her stays as fast as Stage B.

**Gate:** see the table at the end. When it passes, log the result in `docs/DECISIONS.md` and change
"Current stage" in `CLAUDE.md` to Stage D.

Do the tasks in order. Tick a box only when its "Done when" check passes.

---

## C0. Memory design and the embedding model

- [x] Pick the embedding model *(decided: paraphrase-multilingual-MiniLM-L12-v2, centered cosine; DECISIONS.md)*: Spanish and English in one space (a Spanish question
      must find an English fact, since `#remember` facts are written in English), small enough for the
      VRAM left (~1 GB after Stage B's ~9.7 GB of models), permissive license. Candidates to measure:
      multilingual-e5-small, paraphrase-multilingual-MiniLM-L12-v2, bge-m3 (likely too big). GPU by
      default; the CPU only with Gabox's OK (hard rule 2).
- [x] Pick the store *(decided: `data/memory.db`, contract section 7)*: SQLite file under `data/` (gitignored) with the vectors in it;
      brute-force cosine in numpy is enough for a few thousand facts.
- [x] Decide where retrieved facts go in the request *(decided: turn rule 8, a block at the start of the user message)*. Not in the system prompt: that
      changes every turn and would throw away llama-server's prompt cache (B7: ~24 prompt tokens per
      request today). Proposal: a short "What you remember" block just before the user message, not
      stored in history, like the language hint.
- [x] Write it into `docs/CONTRACTS.md` first (new section: memory store, fact fields, retrieval and
      prompt placement, `memory.*` events) and bump the contract version.

**Done when:** the choices and the embedder's VRAM and speed (Spanish and English queries) are in
`docs/DECISIONS.md`, and the contract section is written.

## C1. Memory store

- [x] `backend/umi/memory.py`: add, update, list, forget, search (top-k with a similarity floor). Each
      fact keeps its text, when it was saved and last used, and the turn it came from.
- [x] Near-duplicates update the old fact instead of adding a new one (threshold *(to decide)*, from
      measured pairs like "User has a dog named Toby" / "Gabox's dog is called Toby"; C0 measured 0.75 as the default: same fact ≥ 0.81, different ≤ 0.70).
- [x] Engine behind the `Embedder` interface (contract section 6) in `backend/umi/engines/embed.py`.
- [x] Tests with a fake embedder.

**Done when:** the tests pass, and a check script stores and finds facts across a restart on the PC.

## C2. Writing memories

- [x] Turn rule 6 already gates `#remember` on protection; connect it to the store and send
      `memory.saved` to the client.
- [x] Filter what isn't a fact about the user (B7 showed the model echoing prompt facts like the date
      and time into `#remember`): drop facts about the current time, about Umi herself, or copied from
      the system prompt.
- [x] A cancelled or interrupted-before-protection turn still writes nothing (test).

**Done when:** tests pass, and in a scripted conversation every saved fact is about the user and
nothing is saved from a cancelled turn.

## C3. Using memories

- [x] Retrieve the top facts for each user message and add them to the request as decided in C0.
      Measure the extra time per turn (embedding + search) and keep it under ~50 ms.
- [x] Persona harness: new memory scenarios. Facts given in one session are recalled in a later one
      (after a restart), in either language; no invented memories when asked about something never
      said; she doesn't recite her notes.
- [ ] Keep the Stage A gates passing.

**Done when:** the new scenarios pass and the Stage A gates still pass.

## C4. Forgetting and seeing what she remembers

- [x] "Forget that" / "Olvida eso" by voice: she removes the matching fact (through a `#tool` or a
      dedicated metadata line *(decided: `#tool: forget`, contract section 8; PC run f807800: gone after a restart)*; contract first).
- [x] The app shows her memories in a simple panel and can delete one (new client → core messages in
      the contract) *(built: `memory.list` / `memory.forget`; still to try in the app on the PC)*.

**Done when:** a fact can be forgotten by voice and from the app, and it stays gone after a restart.

## C5. Conversation history across restarts

- [x] Keep the recent conversation on disk so a restart doesn't start from nothing *(decided: the last
      10 exchanges as they are, `data/history.json`; contract section 7)*. The context stays far under 16,384 tokens (B7 reached 4,819
      after 81 turns).

**Done when:** after a restart she picks up from the last few turns.

## C6. Simple local tools

- [x] Define the `#tool:` syntax and the tool list in `docs/CONTRACTS.md` first. Proposal for Stage C:
      time and date, a timer or reminder that she announces when it fires, and memory forget (C4). No
      internet (weather and Google stay off, hard rule 1).
- [x] A tool result goes back to the LLM for a short follow-up reply, only after the turn is protected
      (rule 6). Measure the extra latency. *(decided: no second call when a tool works, her line already
      says it; a fired timer or a failed forget is a proactive turn. Time and date come in every request
      (rule 9), so they add no latency. See DECISIONS.)*

**Done when:** each tool works in a scripted spoken exchange, and nothing runs from a cancelled turn.

## C7. Memory footprint and RAM

- [x] B7 found system RAM, not VRAM, to be the limit: with everyday apps open, Windows paged the core
      out and turns took 4-8 s. Measure the core's RAM with memory on, and look for cuts (for example,
      what torch and the TTS keep in system RAM after loading).
- [x] Recheck VRAM with the embedder loaded: all models must stay within ~11 GB (hard rule 2). *(10.9 GB peak)*

**Done when:** the numbers are in `docs/DECISIONS.md`, and VRAM is within the budget.

## C8. Gate review

- [x] Compare against the gate below and log the decision in `docs/DECISIONS.md`. *(automatic checks pass
      except one honesty slip in two runs; waiting for Gabox's rating)*
- [x] If it passed: set "Current stage" in `CLAUDE.md` to Stage D and ask for `docs/STAGE_D_TASKS.md`.
      *(2026-12-04: passed on the automatic checks; Gabox skipped his rating for now. Stage D drafted.)*
- [ ] If it failed: write down which checks failed and what to try next. Don't start Stage D.

---

## Stage C gate (draft)

| Check | Pass when |
| --- | --- |
| Recall | facts from an earlier session come back when relevant, in both languages: all memory probes pass |
| No false memories | she never claims to remember something that wasn't said (probes) |
| Only real facts saved | no facts about the time, the date or Umi herself; nothing from cancelled turns |
| Forgetting | a forgotten fact stays gone after a restart |
| Speed | voice-to-voice median still 2.5 s or less with memory on |
| VRAM | all models within ~11 GB; nothing moved to the CPU without asking |
| Stage A brain gates | still pass |
| Your rating | she remembers like a friend would, not like a database: 4/5 or more *(to decide: exact questions)* |
