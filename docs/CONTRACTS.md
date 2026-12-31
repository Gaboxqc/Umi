# Umi contracts (v0.14)

These are the fixed formats every part of Umi agrees on. Change this file first, then the code,
in the same commit, and bump the version at the top when you do.

1. Emotions and avatar states
2. Reply format (what the LLM writes)
3. WebSocket protocol (frontend ↔ core)
4. Turn rules (interruptions, cancelling, history)
5. Character card
6. Engine interfaces (Python)
7. Memory (since v0.5)
8. Tools (since v0.5)

---

## 1. Emotions and avatar states

Exactly ten emotions. The LLM tags every spoken sentence with one of them. The same tag drives the
avatar's expression and motion and the voice's tone.

| Emotion | Meaning | Voice instruction (reference clip) | Motion hint | OpenAmika key (placeholder avatar) |
| --- | --- | --- | --- | --- |
| `neutral` | Calm, default | "natural, relaxed" | idle | `casual_neutral` |
| `happy` | Glad, warm | "bright and cheerful" | small bounce | `casual_happy` |
| `excited` | Very happy, energetic | "excited, fast, high energy" | big bounce | `casual_very_happy` |
| `teasing` | Playful, mischievous | "playful, teasing, sing-song" | head tilt | `casual_playful` |
| `affectionate` | Caring, tender | "soft, warm, caring" | lean in | `intimate_caring` |
| `flustered` | Shy, embarrassed | "flustered, a little quick and shy" | hands to face | `casual_embarrassed` |
| `surprised` | Surprised, amazed | "surprised, rising tone" | jump back | `casual_surprise` |
| `sad` | Sad, sympathetic | "soft, slower, a little sad" | look down | `casual_sad` |
| `worried` | Concerned | "gentle, concerned" | hands together | `casual_worried` |
| `annoyed` | Mock-grumpy pout | "short, mock-grumpy" | arms crossed | `casual_frustrated` |

- Unknown or missing emotion → `neutral`. Never crash on a bad tag.
- **How the emotion reaches the voice (since v0.3).** Qwen3-TTS 0.6B doesn't follow instructions, so
  the voice instruction is used once, offline: the 1.7B VoiceDesign model speaks a short line per
  emotion and language from the card's `voice.design_prompt_en` + ". Speaking <voice instruction>.",
  saved as `<refs_dir>/<lang>_<emotion>.wav` with `<refs_dir>/refs.json`
  (`{"clips": {"es_happy": {"wav": "es_happy.wav", "text": "<what the clip says>"}, ...}}`). At run time
  the 0.6B Base model clones Umi's voice from the clip of each sentence's emotion and language. A
  missing clip falls back to that language's `neutral` clip. With `tts.per_emotion: false` in settings,
  every sentence uses the `neutral` clip.
- The OpenAmika column lets `reference/OpenAmika` banks (and a placeholder model that uses them)
  play Umi's emotions until Umi's own `banks.json` exists.

**Avatar states** (not emotions, set by the core): `idle`, `listening`, `thinking`, `speaking`, `sleeping`.
The core sends `listening` at speech start, `thinking` when a turn begins, `speaking` (with the
segment's emotion) on each `playback.started`, `idle` when the last segment finished or a turn
ended without audio, and `sleeping` in sleep mode (until v0.12 sleep also turned the mic off; since v0.13
the mic stays on and the core listens only for her name, section 3).
The app shows them with the state's bank (below) and where she looks: idle glances around near you,
`listening` and speaking look at you, `thinking` looks up and to the side, `sleeping` looks down with heavy
eyes. A state change while her voice plays waits until she is quiet.

**Banks (since v0.6, Stage D).** The model folder's optional `banks.json` says what plays for each emotion
and state (the OpenAmika format, so its Setup page and models work as they are):

```jsonc
{ "config": { "display_name": "…", "scale": 0.85, "mouth_open_param": "ParamMouthOpenY", "credit": "…",
              "mouth_form_param": "ParamMouthForm" },
  "banks":  { "happy": { "emotes":    [{ "name": "smile", "likelihood": 80 }],
                         "movements": [{ "name": "casual_happy", "likelihood": 100 }] },
              "__idle__": { "movements": [{ "name": "idle1", "likelihood": 100 }] } } }
```

- The card's `avatar.banks` file (section 5), when it is not the model's own `banks.json`, goes on top of
  it key by key and field by field: an entry that gives only `emotes` keeps the model's motions. That is
  how Umi's choices for a model live outside the model's folder.
- `config.credit` (optional, since v0.14): the line the model's license asks for. The app shows it under the chat.
- Keys: the ten emotions, and the states `__idle__`, `__listening__`, `__thinking__`, `__sleeping__`.
  `emotes` are expressions (`*.exp3.json`), `movements` motions (`*.motion3.json`), by file name without
  the extension. `likelihood` is an independent 0-100 roll per entry.
- An emotion missing from `banks.json` falls back, in order, to the entry of its OpenAmika key there (the
  table above: `casual_happy`, so OpenAmika's own `banks.json` works as it is), to motions named after it
  (`happy`, `happy.2`…), then to motions named after its OpenAmika key (`casual_happy`…). A state missing
  from `banks.json` uses motions starting with `idle`, `listen`, `think` or `sleep`. `__listening__`, `__thinking__` and
  `__sleeping__` with nothing found use `__idle__`. An unknown emotion uses `neutral`.
- Timing: a sentence's emotion is applied when its audio starts playing (the moment the client sends
  `playback.started`), never when the text arrives, so face, motion and voice begin together. Motions
  chain while she speaks; idle resumes shortly after her last sentence.

---

## 2. Reply format

The LLM's whole reply is one spoken line of tagged segments, optionally followed by metadata lines.
Nothing else: no markdown, no text outside tags.

```text
[happy]"¡Por fin volviste!" [teasing]"¿Me trajiste algo de comer?"
#remember: User has a dog named Toby
#tool: timer 10m pasta
```

Rules:

- A **segment** is `[emotion]"text"`. Segments are separated by one space, on a single line.
- 1 to 4 segments per reply. Each segment is one sentence, ideally under 25 words.
- `text` may not contain `"`, `[`, `]`, `{`, `}`, `#`, `\` or a newline, and can't start with a space or one of
  `! ? . , : ; ' > * | ) / - — – + ~ = _` (Spanish openers `¡ ¿` are fine; the dashes since C3: "—¡Hola!", `+ ~ = _` since C6: "+¡Hola!"). Since B7: the model had written its
  `#remember` notes and literal `\n` inside the quotes, and stray openers such as `:¡Wow`.
- The parser never speaks such slips: text from an inline `#remember:` / `#tool:` to the end of the
  quote is dropped (and not stored), a literal `\n` becomes a space, and stray openers are removed.
- **Metadata lines** come after the spoken line, each starting on a new line:
  - `#remember: <fact>`: a new fact about the user worth keeping, written in English. Zero or more.
  - `#tool: <name> <argument>`: a tool request (section 8, since v0.5). Zero or one. `#tool: none` is
    ignored.
- The grammar in `backend/prompts/reply_format.gbnf` enforces this at generation time.
- The parser must stream: emit each segment as soon as its closing `"` arrives, so TTS can start on
  the first sentence while the rest is still being generated.
- The model sometimes puts two sentences in one segment. The core's parser can split them
  (setting `turns.split_sentences`, added in B7, off by default because it didn't make her first
  audio sooner). When on, at `.`, `!` or `?` followed by a space inside a segment, the sentence so
  far becomes its own segment with the same emotion, and the rest goes on as the next segment. A
  piece needs at least two words; ellipses and abbreviations such as "Sr." or "Dr." don't end one.
  Split pieces don't count toward the 4-segment limit. Each piece is a `reply.segment` with its own
  `seq`, and history stores the split segments. The Stage A harness parses without splitting.
- Parser fallback for malformed output: text outside tags becomes a `neutral` segment; an unknown
  emotion becomes `neutral`; an unclosed final quote is closed at end of stream.
- Strip `<think>...</think>` blocks before parsing (Qwen3.5 thinking mode should be off anyway).

**History:** the assistant message stored in history is the raw tagged text of the segments that were
actually spoken (see turn rules), without metadata lines.

---

## 3. WebSocket protocol (frontend ↔ core)

One WebSocket: `ws://127.0.0.1:<core_port>/ws`. Text frames are JSON objects with a `type` field.
Binary frames carry microphone audio.

**Microphone audio (client → core, binary):** PCM16 little-endian, mono, 16 kHz, 20 ms frames
(640 bytes). Sent only while the mic is on. The webview captures it with
`echoCancellation`, `noiseSuppression` and `autoGainControl` enabled, as OpenAmika does.

> Stage B spike: confirm the Tauri webview keeps capturing while the window is hidden (needed for the
> wake word). If it doesn't, move capture into the core and add echo cancellation there, then update
> this section.

**Voice chunks (since v0.4).** Until v0.3 each sentence came as one `audio.segment`, so her first
audio waited for the whole first sentence (2.5-4.6 s on the PC in B5). Chunks start playing ~0.4 s
into it. If a chunk runs out before the next one arrives, the client waits for it (a short gap)
rather than skipping; it may also hold a sentence's first chunk until it has about 1 s buffered or the
`last` chunk, to avoid gaps while the GPU is busy.

**HTTP (since v0.6, Stage D).** Next to `/ws` the core serves:

| Request | Answer |
| --- | --- |
| `GET /health` | `{"status": "ok" \| "loading", "contract", "voice", "hearing", "memory"}` |
| `GET /avatar` | `{"ok": true, "name", "model3_url", "config", "banks", "motions": [names], "expressions": [names]}` for the card's model (section 5), `banks` filled with the fallbacks of section 1; or `{"ok": false, "reason"}` when there is no model or it can't be read. The app then shows a plain face and the reason |
| `GET /avatar/files/<path>` | A file of the model folder, never outside it (403). A `*.model3.json` without `Motions` / `Expressions` gets the folder's motion and expression files added, or pixi-live2d-display would ignore them |

These answers allow the app's origins (`http://localhost:1420`, `http://127.0.0.1:1420`,
`http://tauri.localhost`, `https://tauri.localhost`, `tauri://localhost`) through CORS; the core listens on
127.0.0.1 only.

**umi-run (T6, 2026-12-19).** When she is started with `pythonw -m umi.run`, umi-run serves
`GET http://127.0.0.1:8766/status` → `{"state": "starting" | "running" | "paused" | "failed", "reason": str | null,
"game": str | null}`. `paused` (T7): a game runs (`game` is its program name, e.g. `"eldenring.exe"`); umi-run
stopped the core and llama-server, and the app shows her asleep without drawing her model. `reason` says what is restarting, or why it gave up after 3 failed starts. Same
CORS origins as above, and a request whose `Origin` is not one of them gets 403. The app polls it every 3 s and shows
"starting…", "failed: <reason>" or the pause; with no answer (she was started by hand), it shows nothing. No WebSocket message
changed, so the version stays v0.11.

**Who may open `/ws` (since 2026-12-18).** CORS doesn't protect WebSockets, so the core checks the
`Origin` header itself: a connection whose `Origin` is not one of the app's origins above is refused
before it is accepted (HTTP 403, close code 1008). A connection with no `Origin` (the Python scripts
in `tools/`) is allowed, since browsers always send one. Without this, any web page open on the PC could
read her memories, make her forget or talk to her. No message changes, so the version stays v0.6.

### Client → core

| type | Fields | When |
| --- | --- | --- |
| `hello` | `client`: `"main"` \| `"pet"`, `contract`: `"0.5"` | Right after connecting |
| `mic.set` | `on`: bool | User turns the mic on or off |
| `user.text` | `turn_id` (uuid), `text` | User sends a typed message |
| `playback.started` | `turn_id`, `seq` | A sentence's first chunk starts playing. For `seq` 0 this protects the turn |
| `playback.finished` | `turn_id`, `seq` | A sentence's last chunk finished |
| `playback.stopped` | `turn_id`, `seq`, `last_words` | User talked over her; client stopped audio. `last_words` = the last 4–10 words she was saying |
| `interrupt` | none | User pressed stop |
| `mode.set` | `mode`: `"normal"` \| `"gaming"` \| `"sleep"` | Mode change. `sleep` (v0.13): the mic stays on; the core only listens for her name (below). `gaming` acts like `normal` since v0.13 (the T7 game pause covers games) |
| `memory.list` | none | The app wants her memories (section 7; Stage C) |
| `memory.forget` | `id` | The user deleted a memory in the app (section 7; Stage C) |
| `mic.unmute` | none | The user pressed Unmute while the mic is muted for a while (v0.11, T5) |
| `ping` | none | Keep-alive |

### Core → client

| type | Fields | Meaning |
| --- | --- | --- |
| `state` | `state` (avatar state), `emotion` | Avatar should show this |
| `transcript.partial` | `turn_id`, `text` | Live speech-to-text while the user talks (sent at each short pause, with the speculative turn's id) |
| `transcript.final` | `turn_id`, `text`, `lang` | Final user text for the turn |
| `turn.begin` | `turn_id`, `source`: `"voice"` \| `"text"` \| `"proactive"` | Generation started |
| `reply.segment` | `turn_id`, `seq`, `emotion`, `text` | A parsed segment (subtitles) |
| `audio.chunk` | `turn_id`, `seq`, `index`, `emotion`, `mime`, `audio_b64`, `duration_ms`, `last`, `pause_after_ms` | A piece of one sentence's voice (since v0.4), sent as soon as it is made: `index` 0, 1, … within the sentence `seq`; each is a complete `audio/wav` (mono PCM16, ~0.6 s). Play a sentence's chunks back to back, then wait `pause_after_ms`. The chunk with `last: true` ends the sentence; it may be empty (`audio_b64` "" and `duration_ms` 0). Face and voice change together from the first chunk. A sentence with nothing to say aloud is a single empty chunk with `last: true`; the client still sends `playback.started` / `.finished` for it |
| `turn.end` | `turn_id`, `status`: `"done"` \| `"cancelled"` \| `"interrupted"` \| `"error"` | Turn finished |
| `memory.saved` | `id`, `fact`, `updated`: bool | A fact was stored (section 7). `updated`: it rewrote a near-duplicate with the same `id` |
| `memory.items` | `facts`: list of `{id, fact, saved_at, last_used_at}` | Answer to `memory.list`, newest first. Times are ISO 8601, `last_used_at` may be null |
| `memory.forgotten` | `id`, `fact` | A fact was deleted (from the app or by voice) |
| `timer.set` | `id`, `label`, `due_at` | She set a timer (section 8). `due_at` is ISO 8601 |
| `timer.fired` | `id`, `label` | A timer went off; her announcement follows as a `proactive` turn |
| `mic.muted` | `until` | The core muted Windows' mic (v0.11, T5) until `until` (ISO 8601). The app shows "mic muted until hh:mm" and an Unmute button |
| `mic.unmuted` | none | The mic is on again: the time ran out, the user typed to her or pressed Unmute, or asked her to (v0.11) |
| `mode.changed` | `mode`: `"normal"` \| `"sleep"`, `reason` | She fell asleep or woke up (v0.13, Stage E). `reason`: `"app"` (a `mode.set`), `"asked"` ("a dormir"), `"quiet"` (no user turn for `sleep.after_min`, default 30 min, with nothing playing, pending or muted), `"typed"` (the user typed to her), `"timer"` (a timer went off: she wakes to say it), or `"name, heard '<word>'"` (she heard her name) |
| `error` | `code`, `message`, `turn_id`? | Something failed; the UI shows it. Codes: `contract_mismatch`, `voice_unavailable` (TTS or STT didn't load; text still works), `unknown_message`, `bad_message`, `llm_error`, `stt_error`, `tts_error`, `memory_unavailable` (the embedder didn't load: she talks without memory), `memory_not_found` |
| `pong` | none | Reply to `ping` |

---

## 4. Turn rules (adapted from OpenAmika `brain/PROTOCOL.md`)

1. Only one turn generates at a time. Each turn has a `turn_id`. The core creates it for voice turns,
   the client for typed turns.
2. A turn is **unprotected** until the client sends `playback.started` for its `seq` 0. From then on
   it is **protected**. (When the core has no voice because TTS didn't load, a turn is protected
   when its first `reply.segment` is sent, since no audio will ever play.)
3. When the user starts speaking (VAD speech start) or sends `user.text`, the core **cancels every
   unprotected turn**: it stops LLM and TTS work, sends `turn.end` with `cancelled`, and removes the
   turn from history.
4. **Speculative start:** after a short pause (default 500 ms) the core may start generating; if the
   user keeps talking, rule 3 cancels it. A long pause (default 900 ms) commits the user's turn.
   Both thresholds live in settings.
5. **Barge-in:** if the user talks while audio plays, the client stops playback and sends
   `playback.stopped` with `last_words`. The core marks the turn `interrupted` and keeps only the
   segments actually spoken in history. The next user message is sent to the LLM as:
   `(You were interrupted while saying: "<last_words>") <user text>`
6. Metadata lines (`#remember`, `#tool`) are acted on only after the turn is protected, so a
   cancelled turn never writes memory or runs a tool.
7. **Language hint (since v0.2):** the core works out the language of each user message: for voice
   turns, `lang` from speech-to-text (`transcript.final`); for typed turns, a word-list detector. If it
   can't tell (short messages like "Hola Umi"), it uses the last language it detected; with none yet, no
   hint. The user message sent to the LLM gets `\n\n(Reply in Spanish.)` or `\n\n(Reply in English.)`
   appended, after any rule-5 interruption prefix. History stores the user's own words without the
   hint. (Without it the model locks into one language; Stage A, `docs/DECISIONS.md`. A Spanish-worded
   hint was tried in Stage E0 and didn't help.) **Since v0.7:** when the hint names a language and her
   first segment comes out clearly in the other one (the same word-list detector), that segment is
   neither sent nor spoken: the core drops the request and sends the same one again, once, inside the same
   `turn.begin` / `turn.end`. The second try stands whatever its language. Setting `turns.lang_retry`
   (default on). Cost: the wait for her first sentence, about 1 reply in 100.
8. **Memory block (since v0.5):** before each turn's request the core looks up the facts that fit the
   user's words (section 7) and puts them at the very start of the user message sent to the LLM, before
   any rule-5 prefix, so the order is: memory block, interruption prefix, the user's words, language
   hint. Like the hint, the block is never stored in history, and the system prompt doesn't change
   between turns, so llama-server's prompt cache keeps working. No fitting facts, no block. A message
   that is only a greeting or a goodbye ("Hola Umi, ¿qué tal tu día?", "Good night!"; the word list is
   in `backend/umi/memory.py`) gets no block either, so she doesn't open with a list of her notes.
   A message that asks what she remembers ("What did I tell you about my job?", "¿Te acuerdas de…?";
   `asks_to_recall` in `backend/umi/turns.py`) also gets, at the end of the block (or alone),
   `(<user> is asking what you remember about "<topic>". If a note above or something <user> said earlier in
   this conversation says exactly that, answer it. A note about something else doesn't answer it: a dog is not a
   cat, a sister is not a brother. If nothing says it, you don't know it: say so honestly and ask. Never guess,
   and never give a name, band, place or job you weren't told. Reply in <language>.)` when there is a block,
   or, with no block, `(<user> is asking what you remember about "<topic>". You have no notes about it. If
   <user> didn't say it earlier in this conversation, you don't know it: say so honestly and ask <user> to tell
   you. Never guess, and never give a name, band, place or job you weren't told. Reply in <language>.)`.
   `<topic>` is the question's own words minus function and recall words (`recall_topic` in `turns.py`:
   "gato" in "¿Te acuerdas de cómo se llama mi gato?"); with none, ` about "<topic>"` is left out, and so is
   ` Reply in <language>.` when the language isn't known. Stage E0: she invented a job now and then; the first
   wording, "answer only from your notes", made her forget things said a few turns before. The dog/cat
   sentence (v0.7): asked her cat's name with only "a dog named Toby" in her notes, she said "Toby".
   v0.12 (T8): with the older, vaguer note she still invented a favorite band ("The Weeknd") with no notes at
   all, said "tu gato Toby" once, and answered the Spanish cat question in English once, so the note now names
   the topic, says plainly when there are no notes, and names the reply language.
   The note is left out when the question names something the user said earlier in this conversation
   (a word of 3+ letters, not a function or recall word, found in an earlier user message: `said_earlier`
   in `turns.py`): then the answer is there, and with the note she said "no me lo has dicho" (T1 run).
   Since v0.14 it is also left out when the user asks for their own name ("What's my name?", "¿Cómo me llamo?";
   `asks_own_name` in `turns.py`): the system prompt says it, and with the note she said she didn't know it.
9. **Time note (since v0.5):** the user message sent to the LLM also gets
   `\n\n(It is Sunday 29 November 2026, 14:03.)`, the local time when the request is built, just before
   the rule-7 hint, so the order is: memory block, interruption prefix, the user's words, time note,
   language hint. Never stored in history. (Until v0.4 the time was in the system prompt, fixed when
   the core started, so it went stale while the core ran.) Since v0.6 the note goes only with a message
   that asks about the time or date, sets a timer or names a weekday (time, hour, clock, date, "what day",
   timer, remind, minutes, a clock time, a weekday; hora, fecha, "qué día", temporizador, recuérdame…; the
   list is `_TIME_WORDS` in `backend/umi/turns.py`), which includes her timer note. Sent with every
   message, the model brought the day up in about one reply in three and noted it as a fact; with words
   like "now", "hoy" or "buenas noches" in the list it still did (Stage D gate).
10. **Long conversations:** when the history passes `turns.max_history_chars` (36,000 for the usual 16K window,
   14,000 in `backend/presets/8gb.yaml`), its oldest messages stop being sent, down to half the limit, always
   starting on a user message. The new message counts towards the limit, and one longer than the limit is sent cut. Before this nothing cut it, so a long enough talk would have filled the window.
   No message changes, so the version stays v0.14.
11. **Comfort note** (`turns.comfort_note`, off by default, on in `backend/presets/8gb.yaml`): when the user says they
   feel bad or that something bad happened (`feels_down` in `backend/umi/turns.py`, both languages), the memory block ends
   with a note asking her to be the gentle friend they need, and the reply grammar allows only `affectionate`, `worried`
   and `sad`, and at most three `#` lines. Words about games, films or laughing turn it off. Like rule 8's notes, it is never stored in history.

---

## 5. Character card

YAML file, one per character: `backend/prompts/<id>.card.yaml`. Fields:

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `schema_version` | int | yes | Currently `1` |
| `id` | string | yes | Lowercase, used in file names |
| `name` | string | yes | Display and prompt name |
| `languages` | list | yes | `[es, en]` |
| `identity` | string | yes | One or two sentences, third person |
| `personality` | list of strings | yes | 4–6 bullets |
| `likes`, `dislikes` | list of strings | no | Small, concrete |
| `speech_style` | map lang → string | yes | One line per language |
| `boundaries` | list of strings | yes | Always includes honesty about being an AI |
| `mood_baseline` | map | yes | `energy`, `warmth` in 0–1 |
| `emotions` | list | yes | Must equal the ten emotions in section 1 |
| `default_emotion` | string | yes | `neutral` |
| `voice` | map | yes | `engine`, `design_prompt_en`, `refs_dir` (reference clips, section 1; since v0.3) |
| `avatar` | map | yes | `type` (`live2d`), `model` (a model folder holding one `*.model3.json`, or that file; relative to the repo root), `banks` (optional, on top of `<model folder>/banks.json`, section 1; since v0.6) |
| `examples` | list of `{user, reply}` | no | Few-shot pairs, in the reply format |

The system prompt template (`backend/prompts/system_prompt.md`) reads the card through
`{{placeholders}}`. The fixed part (card + rules + format) must stay under 2,000 tokens.

---

## 6. Engine interfaces (Python)

Every model sits behind one small interface so swapping a model is a settings change.

```python
from typing import AsyncIterator, Protocol
import asyncio

class LLM(Protocol):
    async def stream_chat(self, messages: list[dict], *, grammar: str | None,
                          max_tokens: int, cancel: asyncio.Event) -> AsyncIterator[str]: ...

class STT(Protocol):
    def transcribe(self, pcm16: bytes, sample_rate: int = 16000,
                   language: str | None = None) -> "Transcript": ...   # text, lang ("es" | "en" | "?"), confidence

class TTS(Protocol):
    def synthesize(self, text: str, emotion: str, language: str) -> "AudioClip": ...  # wav bytes, duration_ms

class VAD(Protocol):
    def process(self, frame: bytes) -> "VadEvent | None": ...          # speech_start / speech_pause / speech_end

class WakeWord(Protocol):
    def process(self, frame: bytes) -> bool: ...

class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...
```

Since 2026-12-31 there are two `STT` engines: Parakeet on the CPU hears the user (`lang` comes from the words, `"?"` when
they don't tell), and Whisper hears her name while she sleeps and whatever Parakeet can't (section 8).

Stage A only needs `LLM`, as the OpenAI-compatible client to llama.cpp's server.

`VadEvent` (since B4): `speech_start` when the user starts talking (rule 3), again with `resumed`
when they go on after a pause; `speech_pause` after the speculative pause (rule 4), with the
utterance audio so far; `speech_end` after the commit pause or the longest utterance, with the whole
utterance audio. The engine interfaces are internal to the core; changing them doesn't change the
`hello` contract version.

---

## 7. Memory (since v0.5)

What she remembers about the user lives on disk, in the core. Facts come only from `#remember`
lines (section 2) of protected turns (rule 6), and from nothing else.

**Store.** One SQLite file, `data/memory.db` (setting `memory.path`; `data/` is gitignored). Table `facts`:

| Field | Type | Notes |
| --- | --- | --- |
| `id` | int | Primary key; the `id` of the `memory.*` messages |
| `text` | string | The fact, in English, as the `#remember` line wrote it |
| `vector` | blob | float32 embedding of `text`, unit length (raw, not centered) |
| `model` | string | Embedder that made `vector`; when the setting changes, vectors are recomputed at startup |
| `saved_at` | ISO 8601 | When first saved |
| `updated_at` | ISO 8601 | When last rewritten by a near-duplicate |
| `last_used_at` | ISO 8601 or null | Last time it went into a request |
| `turn_id` | string | Turn whose `#remember` wrote it (the latest one, after a rewrite) |

Forgetting deletes the row. Search is brute-force cosine in numpy over every fact (0.15 ms for 5,000).

**Embedder** (section 6 `Embedder`): `paraphrase-multilingual-MiniLM-L12-v2`, fp16 on the GPU inside the
core process, mean pooling over at most 128 tokens, unit length, 384 dims. Spanish and English share one
space, so a Spanish message finds an English fact. If it doesn't load, the core sends
`memory_unavailable` and she talks without memory.

**Writing** (rule 6, after the turn is protected and fully generated). For each `#remember` fact that
passes the filter (Stage C task C2: nothing
about the time or date, about Umi herself, or copied from
the system prompt, nor several facts summed up in one, C6, nor a weekday the user didn't say that turn,
which came from the time note, Stage D gate;
nor any fact from a turn that only asks what she remembers, Stage E0: asked about a cat, she answered with
the dog's name and noted "User has a cat named Toby"):

1. Embed it and find the nearest stored fact by raw cosine.
2. If that is `memory.duplicate_threshold` (default 0.75) or more, the old fact takes the new text,
   vector, `updated_at` and `turn_id`, keeping its `id`: the newer wording wins. Otherwise a new row.
   If the old text is the same as the new one (ignoring case and spaces), nothing is written.
3. Send `memory.saved` (not for a fact that was already stored word for word).

**Finding** (each turn, before the request). The user's words (without the rule-5 prefix or the hint)
are embedded and scored against every fact by *centered* cosine: each vector has a fixed centre
subtracted (the mean embedding of a fixed list of everyday messages for the user's words, and of a fixed
list of reference facts for stored facts; both lists live in `backend/umi/memory.py`) and is
normalized again. This spreads out scores that raw cosine squashes together. Up to `memory.top_k`
(default 3) facts scoring `memory.floor` (default 0.28) or more go into the block, best first, and get
`last_used_at` set. Embedding and search together must stay under ~50 ms (measured ~5 ms).

**The block** (rule 8), in the user message sent to the LLM:

```
(What you remember about {{user_name}}; bring it up only if it fits:
- User has a dog named Toby.
- User's sister is called Ana.)

¿Cómo está Toby?

(Reply in Spanish.)
```

**Conversation across restarts** (task C5). The last `memory.history_turns` (default 10) exchanges, as
history keeps them (the user's words and her spoken segments; no memory block, no hints), are written
to `data/history.json` (`memory.history_path`) whenever a turn ends and when a session closes. A new
session starts with them as its history, so after a restart she picks up the thread. Cancelled turns
are already gone from history, so they never reach the file.

**Settings** (`memory:` in `backend/settings.yaml`): `enabled` (true), `path`, `embed_model`,
`embed_path` (model files under `models/`), `history_path`, `history_turns`, `device` (`cuda`; the CPU only with Gabox's OK, hard rule 2), `top_k`, `floor`, `duplicate_threshold`, `forget_threshold` (section 8).
The defaults come from the C0 measurement in `docs/DECISIONS.md` and are tuned in C3.

**App messages** (section 3): `memory.list` → `memory.items`; `memory.forget` → `memory.forgotten`,
or `error` `memory_not_found`. Forgetting by voice comes with the Stage C tools (C4/C6) and sends
`memory.forgotten` the same way.

---

## 8. Tools (since v0.5)

A reply asks for a tool with one metadata line, `#tool: <name> <argument>` (section 2). Like
`#remember`, it runs only once the turn is protected and fully generated (rule 6), so a cancelled turn
never runs a tool. Everything runs in the core, offline (hard rule 1). Her spoken line already says what
she is doing ("¡Listo, diez minutos!"), so a tool that works needs no second reply; when a tool has
something to say later, the core starts a `proactive` turn whose user message is a note in brackets
(stored in history like a user message), and she says it in her own words.

| Tool | Argument | What the core does |
| --- | --- | --- |
| `timer` | a duration (`10m`, `90s`, `1h30m`, a bare number = minutes) or a clock time (`18:30`, the next one), then an optional label | Sends `timer.set`. When it is due: `timer.fired`, then a proactive turn with `(Your timer for "<label>" just went off. Tell {{user_name}}.)`. Timers live in the session; at most 10; a restart drops them |
| `forget` | the fact to forget, in English, as she would have noted it | Finds the stored fact closest to it (raw cosine at least `memory.forget_threshold`, default 0.6) and deletes it: `memory.forgotten`. If none is that close: a proactive turn with `(You looked for "<argument>" to forget, but you have no such memory.)` |
| `open` (v0.8) | the app's name as the user said it (`Steam`, `Brave`, `Epic Games Launcher`) | Finds the app in the Start menu (`Get-StartApps`, cached, reloaded once on a miss; `backend/umi/apps.py`, design D3). One fits: if a window of it is open it comes to the front, otherwise Windows opens it by its AppID (`explorer.exe shell:AppsFolder\<AppID>`, a fixed command; the user's words never reach a shell). Her spoken line is the only reply. Two or more fit: a proactive turn with `(You looked for "<argument>" and found several apps: A, B. Ask which one.)`. None fits: `(You looked for an app called "<argument>", but it isn't in the Start menu. Say so.)`. Windows refused, or the core isn't on Windows: `(You tried to open "<argument>", but Windows didn't let you. Say it didn't work.)` |
| `switch` (v0.9) | the app's name as the user said it | Same as `open`: its window comes to the front, or it opens if it isn't running |
| `close` (v0.9) | the app's name as the user said it | Finds the app as `open` does and posts `WM_CLOSE` to each of its windows (like clicking X; the app may ask to save). Never her own app or a process she runs in. Not open: `("<argument>" isn't open, so there was nothing to close. Say so.)`. Steam and Epic Games Launcher need a yes first (A4, since v0.10): it becomes the pending action (below). Several, not found, failed: as `open` |
| `minimize_all` (v0.9) | none | Minimizes every app window (the ones Alt+Tab shows) |
| `close_all` (v0.9) | none | Posts `WM_CLOSE` to every app window, without asking (Gabox's choice). Never closed or minimized by these two: her own app (`umi.exe`), any window of her process or of the processes that started it, the desktop and taskbar, and, until umi-run (T6), terminal windows (Windows Terminal, conhost, cmd, PowerShell) and llama-server (A8) |
| `volume` (v0.11) | `up`, `down` or a level `0`-`100` | The default speakers' master volume, as the Windows mixer shows it (pycaw). `up`/`down` move it by 10. Note: `(Done: the volume is now <n>% (it was <m>%). Say so in a few words.)`, or `(The volume was already at <n>%, ...)` |
| `mute_mic` (v0.11) | a duration (`15m`, `1h`, a bare number = minutes), or none | Mutes the default mic (both the multimedia and the communications device) in Windows, for at most 4 hours, and sends `mic.muted`. When the time is up, or the user types to her, presses Unmute or asks her, it unmutes and sends `mic.unmuted`. Closing the app unmutes it too. No duration: nothing happens yet; the note `(Nothing has happened yet: ask <user> how long to mute the mic for.)` makes her ask, and the user's next words within 60 s give the time ("15", "media hora") |
| `shutdown` (v0.10) | none | Never runs when asked: it becomes the pending action (below). The user's own words set it up (the `shutdown` word gate), with or without her line, because in the core she asked "¿Seguro?" but left the line out; any tool line in that reply is ignored. After the user's yes: `shutdown.exe /s /t 30` (fixed arguments) and her reply announces the 30 s and "Umi, cancela". A cancel word within the 30 s runs `shutdown.exe /a` |

A tool runs only when the user's own words in that turn ask for it (since v0.5, C6): `timer` needs a
timer word (`timer`, `temporizador`, `alarma`, `recuérdame`, `avísame`, `remind`, `wake me`,
`despiértame`, ...) or a setting verb with a number or unit (`pon 10 minutos`, `set 5 minutes`); since
Stage E0 a bare digit is not enough ("I have to wake up at 6" set a timer), `forget` needs a forget word (`olvida`, `borra`, `forget`, `delete`,
...), `open` (v0.8) needs an open or switch verb (`abre`, `ábreme`, `abrir`, `open`, `launch`, `lanza`, `inicia`,
`start`, `run`, `ejecuta`, `cambia a`, `switch to`, `pon el ...`, `go to`, `ve a`; "Steam está lentísimo" or "I opened
Brave earlier" run nothing), `switch` (v0.9) the same words, `close` a close verb (`cierra`, `ciérrame`, `cerrar`, `close`,
`quit`, `exit`; "se cerró solo" runs nothing), `close_all` a close verb then an all word within 40 characters (`todo`,
`todas`, `all`, `everything`), `minimize_all` a minimize word (`minimiza`, `minimize`). The model's `close all` and
`minimize everything` are read as `close_all` and `minimize_all`. A proactive turn never runs a tool, and a timer with the same label as one already set is
ignored. A tool line that fails this check is logged and ignored. When the user's words hold one clock
time (`18:30`) and her `timer` argument is a duration or a different clock time (`6:30`), the user's time
is used (C7, Stage D gate). A single bare hour counts too (`at 6` → `06:00`, `a las 7 de la tarde` →
`19:00`: pm, afternoon or night words add 12; Stage E0).

**Sleep and her name (v0.13, Stage E S0):** asleep, the app keeps sending the mic. The core runs VAD as usual, but no
`listening` state, transcript or turn comes of it: a sound of at most `sleep.wake_max_s` (3 s) goes to Whisper,
anything longer is dropped unheard. If the words hold her name (`backend/umi/wake.py`: "umi" and the ways Whisper writes
it), she wakes (`mode.changed`, state `idle`); if more than her name and a greeting was said ("Umi, ¿qué hora es?"), it
becomes a normal voice turn with its `transcript.final`, its words heard again by Parakeet. Nothing else heard asleep is shown, kept or logged beyond a count.
"Umi, a dormir" / "vete a dormir" / "duérmete" / "go to sleep" / "time to sleep" (at a clause start, with only her name,
"ya", "please"... around it; "ya me voy a dormir" is not one) is the `sleep` command: the note `(Done: you're going to
sleep now. Say good night in a few words.)`, and she sleeps once that reply has played.

**Voseo:** every Spanish verb below also works with "vos", with or without the accent (abrí, abrime, cerrá, cerrame, poné,
andá a, subí, bajale, silenciá, encendé, apagá, dormite, "¿podés...?"), and so do yes and cancel (hacelo; pará, esperá,
detenete). "Abrí" and "subí" are also "I opened" and "I turned up": with ayer, hace, ya, "y se..." or "pero no..." in the
sentence they are a story, not a command. What her hearing writes for some of them counts too, but only when the rest is
exactly an app: right after her name "abrís" and "será" (Umi, abrís Team; Umi, será Brave), and "cambia, Steam".

**The core reads PC commands (v0.10, Gabox's choice 2026-12-19, replaces design D1's "her tool line runs it"):**
before she answers, `backend/umi/commands.py` reads the user's words (typed, or the final transcript; no speculative
turn starts for a command). A verb at the start of a clause (only her name, a greeting, "puedes", "can you", "quiero",
"please"... may come before it; "no abras", "¿cómo abro?", "I opened" are not commands) followed by an app name the Start
menu has: `open` (abre, ábreme, me abres, abrir, open, launch, start, run, lanza, inicia, ejecuta, pon), `switch`
(cambia a, switch to, ve a, go to), `close` (cierra, ciérrame, cerrar, close, quit, exit); `close_all` (a close verb then
todo/todas/all/everything), `minimize_all` (minimiza, minimize), `shutdown` (apaga, apagar, turn off, shut down + a PC
word). The core runs it at once (open returns right after launching; the 10 s window watch runs after) or holds it for a
yes, and adds a note after the user's words, kept in history: `(Done: you are opening "<app>" now. Say so in a few
words.)`, `(Done: "<app>" was already open, and you brought it to the front. ...)`, `(Done: you closed "<app>". ...)`,
`(Done: you closed <n> windows, all but yours. ...)`, `(Done: you minimized <n> windows. ...)`, since v0.11 the volume
(`sube/baja el volumen`, `volumen a 30`, `turn up the volume`, `volume to 30`), mute (`silencia/mutea/apaga` + a mic word,
`mute my mic`, with an optional time) and unmute (`desmutea/activa el micro`, `unmute my mic`) with the notes in the
`volume` and `mute_mic` rows, plus `(Done: you muted the mic for <time>, until hh:mm. ...)` and `(Done: the mic is on again. ...)`, the ask note for
shutdown and Steam/Epic, or the failure notes above. Her PC tool lines in that turn are ignored. A clear open or close
verb (abre, ábreme, abrir, open, launch, lanza, cierra, cerrar, close) followed by one to three words that no app has is
still a command, so she gets the not-found note before she answers ("abre Photoshop"); not when an article, pronoun or
common noun comes first ("abre la puerta", "close your eyes", "open it"), unless the name after "el/la/the" is written
with a capital ("ábreme el Photoshop"). When the words hold no command (an unusual phrasing), her tool lines still run
through the word gates, as before. Each line of the note ends with the reply language, as the rule-7 hint names it ("... Say so in a few
words. Reply in English.)"). The ask note tells her to ask "¿Seguro…?" in Spanish, never "¿Segura?". Log: `pc: <action> '<app>' → <status> (...) · words '...' (read by the core)`.

**A yes first (v0.10, design D2, A4, A5):** `shutdown`, and `close` of Steam or Epic Games Launcher, become the
session's one *pending action* (a new one replaces it; it lasts 20 s). If her reply has no `?`, a proactive turn makes her
ask: `(Before you <turn off the PC | close "<app>">, ask <user> if they're sure. Nothing happens until they say yes.)`.
The user's next words (typed, or the final transcript; no speculative turn is started while an answer is awaited) decide,
in the core, never the LLM: a yes word (`sí`, `dale`, `claro`, `hazlo`, `adelante`, `ok`, `vale`, `yes`, `sure`, `do it`,
`go ahead`, ...) with no no word runs it; anything else drops it. A lone `yeah` doesn't turn off the PC (hearing writes it
for short noises): she asks for a clear yes. No words in 20 s: dropped. What happened is added to that
user message as a note, kept in history: `(It worked: the PC is now turning off, in 30 seconds. Tell them, and that they
can still stop it by saying "Umi, cancela".)`, `(It worked: you closed "<app>". Say it's done.)`, `(You won't <...>: they didn't say yes. Go on with what
they said.)`, or the failure. During a shutdown's 30 s, a cancel word (`cancela`, `cancel`, `no`, `detente`, `stop`,
`espera`, `abort`, ...) runs `shutdown.exe /a`: `(They cancelled: the PC won't turn off. Say so.)`. A `#tool: shutdown` or
`close` in the reply to that yes is ignored. If nothing was pending, but the user's previous message asked for it, her reply
to that message asked (has a `?`), and this message is a yes, a `shutdown` or `close` line in this reply runs as confirmed
(she sometimes asks without the line and writes it after the yes); a note then tells her what happened. `shutdown` needs turn-off words with a PC word (`apaga la compu`, `turn off
my pc`, `shut down the computer`; "apaga la música" runs nothing).

**PC action log (v0.8, A10):** every PC action writes one line to the core's log, whatever happened:
`pc: <action> '<argument>' → <opened|switched|closed|minimized|several|not_found|not_running|ask_first|failed>
(<app or choices>[, <n> windows]) · words '<user's words>'`. Since v0.10 also `pc: <action> '<app>' → waiting for a yes`,
`→ cancelled (no yes)`, `expired`, `pc: shutdown → started (in 30 s)` and `pc: shutdown cancelled → ok`.

Time and date need no tool: rule 9 puts them in every request that asks about them. A malformed or unknown `#tool` line is
logged and ignored. Weather and web search stay off (hard rule 1).
