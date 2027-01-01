// Plays her voice from audio.chunk messages (contract v0.6) and reports playback to the core.
//
// Chunks of a sentence are scheduled back to back on the audio clock as they arrive. A sentence
// starts when the previous one ended plus its pause_after_ms. playback.started goes out when a
// sentence's first chunk starts playing (for seq 0 this protects the turn, rule 2), and
// playback.finished when its last chunk ends. A chunk that arrives late plays as soon as it is in:
// a short gap, never a skip.
import type { AudioChunk, ClientMessage, Emotion } from "./protocol";
import { lastWords } from "./protocol";

/** Stage D: the face follows her audio. onStart fires as a sentence's first chunk starts playing (with
 *  playback.started), onQuiet once nothing of hers is playing or waiting any more. */
export interface PlayerHooks {
  onStart?(emotion: Emotion, turnId: string, seq: number): void;
  onQuiet?(): void;
}

/** What the player needs from the audio system; WebAudio in the app, a fake in tests. */
export interface AudioOut {
  now(): number;                                         // seconds, audio clock
  decode(wav: Uint8Array): Promise<{ duration: number; handle: unknown }>;
  play(handle: unknown, at: number): () => void;         // returns a stop function
}

interface Sentence {
  turnId: string;
  seq: number;
  startAt: number;
  endAt: number;
  stops: (() => void)[];
  timers: ReturnType<typeof setTimeout>[];
  finished: boolean;
}

export class VoicePlayer {
  private chain: Promise<void> = Promise.resolve();
  private playhead = 0;
  private sentences: Sentence[] = [];
  private dropped = new Set<string>();
  gaps = 0;                                              // chunks that came in after the audio ran out

  constructor(
    private out: AudioOut,
    private send: (msg: ClientMessage) => void,
    private textOf: (turnId: string, seq: number) => string,
    public hooks: PlayerHooks = {},
  ) {}

  push(chunk: AudioChunk): void {
    this.chain = this.chain.then(() => this.schedule(chunk)).catch((err) => console.error("playback", err));
  }

  /** The sentence playing right now, if any. */
  current(): Sentence | undefined {
    const now = this.out.now();
    return this.sentences.find((s) => !s.finished && s.startAt <= now && now < s.endAt + 0.05);
  }

  /** True while any of her audio is playing or waiting to play. */
  get busy(): boolean {
    return this.sentences.some((s) => !s.finished);
  }

  /** The user talked over her (rule 5): stop her turn and tell the core where she was. */
  bargeIn(): boolean {
    const s = this.current();
    if (!s) return false;
    const span = Math.max(0.001, s.endAt - s.startAt);
    const heard = Math.min(1, Math.max(0, (this.out.now() - s.startAt) / span));
    this.send({ type: "playback.stopped", turn_id: s.turnId, seq: s.seq,
                last_words: lastWords(this.textOf(s.turnId, s.seq), heard) });
    this.stopTurn(s.turnId);
    return true;
  }

  /** Drop a turn's audio: cancelled, interrupted, or the stop button. */
  stopTurn(turnId: string): void {
    this.dropped.add(turnId);
    for (const s of this.sentences.filter((x) => x.turnId === turnId)) this.silence(s);
    this.sentences = this.sentences.filter((x) => x.turnId !== turnId);
    this.playhead = Math.min(this.playhead, this.out.now());
    if (!this.busy) this.hooks.onQuiet?.();
  }

  stopAll(): void {
    for (const s of this.sentences) {
      this.dropped.add(s.turnId);
      this.silence(s);
    }
    this.sentences = [];
    this.playhead = this.out.now();
    this.hooks.onQuiet?.();
  }

  private silence(s: Sentence): void {
    s.stops.forEach((stop) => stop());
    s.timers.forEach(clearTimeout);
    s.finished = true;
  }

  private at(time: number, fn: () => void, s: Sentence): void {
    s.timers.push(setTimeout(fn, Math.max(0, (time - this.out.now()) * 1000)));
  }

  private async schedule(c: AudioChunk): Promise<void> {
    if (this.dropped.has(c.turn_id)) return;
    const decoded = c.audio_b64 ? await this.out.decode(fromBase64(c.audio_b64)) : null;
    if (this.dropped.has(c.turn_id)) return;
    const now = this.out.now();
    let s = this.sentences.find((x) => x.turnId === c.turn_id && x.seq === c.seq);
    if (!s) {
      const start = Math.max(now, this.playhead);
      s = { turnId: c.turn_id, seq: c.seq, startAt: start, endAt: start, stops: [], timers: [], finished: false };
      this.sentences.push(s);
      const started = s;
      const emotion = c.emotion;
      this.at(start, () => {
        this.send({ type: "playback.started", turn_id: started.turnId, seq: started.seq });
        this.hooks.onStart?.(emotion, started.turnId, started.seq);
      }, s);
    }
    if (decoded) {
      if (c.index > 0 && s.endAt < now) this.gaps++;     // the previous chunk already ran out
      const at = Math.max(s.endAt, now);
      s.stops.push(this.out.play(decoded.handle, at));
      s.endAt = at + decoded.duration;
    }
    this.playhead = s.endAt;
    if (c.last) {
      const done = s;
      this.playhead = s.endAt + c.pause_after_ms / 1000;
      this.at(s.endAt, () => {
        done.finished = true;
        this.send({ type: "playback.finished", turn_id: done.turnId, seq: done.seq });
        this.sentences = this.sentences.filter((x) => x !== done);
        if (!this.busy) this.hooks.onQuiet?.();
      }, s);
    }
  }
}

export function fromBase64(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

/** WebAudio output for the app. Call resume() from a click: browsers start audio suspended. */
export class WebAudioOut implements AudioOut {
  readonly ctx = new AudioContext();
  /** Everything she says passes through it: the avatar's lip sync reads it (Stage D). */
  readonly analyser: AnalyserNode;

  constructor() {
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 512;
    this.analyser.smoothingTimeConstant = 0.3;
    this.analyser.connect(this.ctx.destination);
  }

  now(): number {
    return this.ctx.currentTime;
  }

  /** How loud she is right now: RMS, 0 to 1, like the mic's level. */
  loudness(): number {
    const wave = new Float32Array(this.analyser.fftSize);
    this.analyser.getFloatTimeDomainData(wave);
    return Math.sqrt(wave.reduce((sum, v) => sum + v * v, 0) / wave.length);
  }

  async resume(): Promise<void> {
    if (this.ctx.state !== "running") await this.ctx.resume();
  }

  async decode(wav: Uint8Array) {
    const buffer = await this.ctx.decodeAudioData(wav.slice().buffer);
    return { duration: buffer.duration, handle: buffer };
  }

  play(handle: unknown, at: number): () => void {
    const src = this.ctx.createBufferSource();
    src.buffer = handle as AudioBuffer;
    src.connect(this.analyser);
    src.start(at);
    return () => {
      try {
        src.stop();
      } catch {
        /* already stopped */
      }
    };
  }
}
