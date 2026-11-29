# Decisions log

Newest first. One row per real decision: what was chosen, and why. Open questions at the bottom.

| Date | Decision | Why |
| --- | --- | --- |
| 2026-11-29 | The companion and project are named Umi (was Sakura); package `backend/umi`, card `umi.card.yaml` | Settles the open naming question; MekaHime also has a character named Sakura |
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

## Open questions

- [ ] Placeholder avatar while building: Amika's model (personal-use license) or a Live2D sample model?
- [ ] Final avatar: commissioned Live2D Umi, or a 3D VRoid model?
- [ ] Main language: Spanish, English, or switch freely (the current default)?
- [ ] Spanish style: neutral "tú" (current default) or voseo ("vos")?
