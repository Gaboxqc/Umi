# AGENTS.md: rules for anyone (human or AI) changing Umi

Umi is a fully offline anime AI companion for one Windows 11 PC (Gabox's). The current work is in
`docs/tasks.md` (spec: `docs/requirements.md`, `docs/design.md`). Formats: `docs/CONTRACTS.md`.
Decisions: `docs/DECISIONS.md`. Repo map, every command and known gotchas: `CLAUDE.md`.

## Commands (PowerShell, repo root, venv `backend\.venv` active)

```powershell
python -m pytest backend\tests -q      # backend tests
ruff check                             # lint
mypy                                   # type check (backend/umi)
cd frontend; npm test; npx tsc -b      # frontend tests and type check
```

CI runs all of these plus `pip-audit`, `npm audit` and gitleaks on every PR. GPU checks (persona test,
voice, hearing, memory, face, game pause) run only on the PC: write the script, Gabox runs it.

## Conventions

- One task from `docs/tasks.md` at a time, one PR each; tick it only when its "Done when" passes.
- Contracts first: a change to emotions, the reply format, WebSocket messages, tools or the character
  card updates `docs/CONTRACTS.md` in the same PR (bump the version).
- Log every real decision (model, threshold, dropped feature) as a row in `docs/DECISIONS.md`.
- Python 3.12 only (3.13 broke the voice stack). Pin exact versions in `backend/requirements*.txt`.
- Prompts use `{{placeholders}}` filled with `str.replace`, never `str.format()`.
- Windows paths and PowerShell in docs. Answer Gabox in the language he wrote (Spanish or English);
  show complete files, not fragments, when showing code in chat.
- New dependencies, features or abstractions need Gabox's approval first.
- Ported OpenAmika code starts with `# Adapted from OpenAmika <path> (MIT, (c) 2026 MekaHime Inc.)`,
  brings its tests, and is listed in `THIRD_PARTY_NOTICES.md`.

## Never

- Call a cloud model API, add an API key or send telemetry. Internet only to download models,
  and for the installed app to look for its own updates on GitHub (`frontend/src-tauri/src/update.rs`).
- Exceed ~11 GB of VRAM for all her models together, or move a model to the CPU without asking.
  The 8 GB version (`backend/presets/8gb.yaml`) has its own limit, ~7 GB with her window, and runs her memory's
  embedder on the CPU (Gabox's OK, 2026-12-30). Her hearing (Parakeet) runs on the CPU in both (Gabox's OK, 2026-12-31).
- Pass user words to a shell. PC actions go through APIs or fixed arguments only.
- Let a tool run from her own words or a proactive turn: only the user's words in that turn.
- Import from `reference/OpenAmika/`, or put Amika's or Hana's names, art or voice in Umi.
- Commit models, binaries, results, her memory or logs: `models/`, `tools/llama.cpp/`, `reference/`,
  `avatar/placeholder/`, `tools/stage_*/results/`, `data/`, `voice/`.
- Skip, disable or weaken a test to get CI green.
- Call `asyncio.run()` inside FastAPI.
