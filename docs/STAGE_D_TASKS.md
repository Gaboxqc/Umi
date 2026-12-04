# Stage D: Give her a face

> **DRAFT: written without docs/BUILD_SPEC.md; review against it once exported.** Everything here comes
> from CLAUDE.md ("reacts with a Live2D avatar"), docs/CONTRACTS.md (section 1: emotions, motion hints,
> the OpenAmika key column and the avatar states; the card's `avatar` map), docs/DECISIONS.md (the open
> avatar questions) and OpenAmika's `docs/AVATAR.md`. Items marked *(to decide)* are not settled by
> those documents; log the choice in `docs/DECISIONS.md`. Desktop life (a transparent always-on-top
> window, tray, sleep, wake word, start with Windows) is left for Stage E.

**Goal:** Umi has a Live2D face in the app. Each sentence's emotion changes her expression and motion on
the same frame her voice starts, her mouth moves with her actual audio, and she shows when she is
listening, thinking and idle. Talking to her stays as fast as Stage C, inside the same VRAM and RAM.

**Gate:** see the table at the end. When it passes, log the result in `docs/DECISIONS.md` and change
"Current stage" in `CLAUDE.md` to Stage E.

Do the tasks in order. Tick a box only when its "Done when" check passes.

---

## D0. The placeholder model and how it is installed

- [x] Pick the placeholder model *(decided 2026-12-04 by Gabox: OpenAmika's model, local only)*: OpenAmika's Amika model
      (personal-use license, its motions already match the contract's OpenAmika key column) or a Live2D
      free sample model (Free Material License, a few generic motions: banks written by hand). Either
      way it lives in `avatar/placeholder/` (gitignored, hard rule 6) and nothing of it is committed.
- [x] Pick how the Live2D runtime is bundled *(decided: plain scripts in `frontend/public/live2d/`, DECISIONS.md)*: PixiJS 6.5.8 (legacy) + pixi-live2d-display 0.4.0 (both
      MIT) as the renderer. The Cubism Core (`live2dcubismcore.min.js`) is Live2D's proprietary,
      redistributable code: keep it out of git and copy it in with a setup script, offline after that.
- [x] A setup script copies the placeholder model and the Cubism Core into place (from
      `reference/OpenAmika` or a folder Gabox points to) and checks the model's files.

**Done when:** the choices are in `docs/DECISIONS.md`, `THIRD_PARTY_NOTICES.md` lists the renderer and
the Cubism Core, and the setup script installs the model on the PC.

## D1. Show the model

- [x] Port the parts of OpenAmika's `ui/live2d-engine.js` that Umi needs into `frontend/` (TypeScript,
      OpenAmika header): load one model from the card's `avatar.model`, place and scale it from
      `banks.json` → `config`, idle motions while nothing happens. No CDN: everything is served by the app.
- [x] The window shows her in place of the emoji face; subtitles, typing, mic, memories panel stay.
- [x] Without a model (or with a broken one) the app falls back to the emoji face and says why.

**Done when:** `npm run tauri dev` on the PC shows her idling, and the app still works with the model
folder removed.

## D2. Emotions on her face

- [x] Map each of the ten emotions to motions and expressions through `banks.json` (contract section 1:
      the OpenAmika key column for the placeholder; Umi's own `banks.json` later). Unknown emotion →
      `neutral`, never a crash.
- [x] Apply the emotion when that sentence's audio starts playing (the same moment the app sends
      `playback.started`), not when the text arrives: face, motion and voice begin together.
- [x] Motions chain while she speaks; idle resumes shortly after the last sentence.

**Done when:** in a spoken exchange each sentence's face matches its `[emotion]` tag and changes when
its audio starts (checked on the PC, and with a unit test on the timing).

## D3. Lip sync

- [ ] Drive the mouth (`ParamMouthOpenY`, plus `ParamMouthForm` when the model has it; names from
      `banks.json` → `config`) from the audio the player is actually playing (volume and formants, as in
      OpenAmika), so it stays in sync after a stop or a barge-in.
- [ ] The mouth closes when her audio stops, is stopped, or is cut off by your voice.

**Done when:** her mouth moves with her words in both languages and is closed in silence (checked by
eye on the PC, and by a test that the mouth value follows the analyser).

## D4. Avatar states

- [ ] Show the core's states (contract section 1: `idle`, `listening`, `thinking`, `speaking`,
      `sleeping`): for example she looks at you while you talk, a thinking motion while she writes, a
      sleepy idle in sleep mode. Which motion each uses comes from `banks.json` *(decided: the keys `__idle__`, `__listening__`,
      `__thinking__`, `__sleeping__`, plus where she looks; DECISIONS.md)*.
- [ ] A short reaction before speech is allowed only while nothing is playing (never during her voice).

**Done when:** each state is visible in a spoken exchange on the PC.

## D5. Cost and speed

- [ ] Measure what the face costs with everything loaded: VRAM (all models within ~11 GB, hard rule 2),
      the app's RAM (WebView2), and frames per second while she speaks (target 30 or more).
- [ ] Recheck voice-to-voice with the face on: still 2.5 s or less, no gaps in her voice.
- [ ] If rendering hurts, cap the frame rate or the canvas size before anything else.

**Done when:** the numbers are in `docs/DECISIONS.md` and within the budget.

## D6. Gate review

- [ ] Compare against the gate below and log the decision in `docs/DECISIONS.md`.
- [ ] If it passed: set "Current stage" in `CLAUDE.md` to Stage E and draft `docs/STAGE_E_TASKS.md`.
- [ ] If it failed: write down which checks failed and what to try next. Don't start Stage E.

---

## Stage D gate (draft)

| Check | Pass when |
| --- | --- |
| Face | she shows on the app's window, idles, and the app still works without a model |
| Emotions | each sentence's face matches its tag and changes as its audio starts |
| Lip sync | the mouth follows her voice and closes in silence, after a stop and a barge-in too |
| States | listening, thinking, speaking and idle are visible |
| Speed | voice-to-voice median still 2.5 s or less, no gaps; 30 fps or more while she speaks |
| VRAM and RAM | all models within ~11 GB; the app's RAM measured and logged |
| Earlier gates | Stage A brain gates and the Stage C probes still pass |
| Your rating | she feels alive on screen: 4/5 or more |
