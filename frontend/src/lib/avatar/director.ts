// Adapted from OpenAmika ui/live2d-engine.js (handleEmotionChange, motion and idle loops) (MIT, (c) 2026 MekaHime Inc.)
//
// Decides what her face does (docs/CONTRACTS.md section 1): each sentence's emotion when its audio starts
// (speak), motions chained while she talks, and the core's state (listening, thinking, idle, sleeping)
// once she is quiet, with where she looks for each state (D4). The rig is the Live2D model in the app and a
// fake in tests.
import type { AvatarState, Emotion } from "../protocol";
import { type Banks, STATE_KEYS, bankFor, pickMotion, rollEmotes } from "./banks";

export interface Rig {
  playMotion(name: string): boolean;
  motionPlaying(): boolean;
  setExpressions(names: string[]): void;          // [] = back to her default face
  look(x: number, y: number): void;                // where she looks: -1..1, (0, 0) = at you, y up
  setEyes(open: number | null): void;              // hold her eyelids (0 shut .. 1 open); null = her own blinks
  pose(kind: PoseKind, feel: Emotion | null): void;  // her body language on top of the motions (live2d.ts)
  nod(): void;                                     // a small nod, while listening
}

export type PoseKind = "idle" | "listening" | "thinking" | "speaking" | "sleeping";

/** Where each state looks (D4). Idle wanders around the middle; listening and speaking look at you. */
export const GAZE: Record<"listening" | "thinking" | "sleeping" | "speaking", [number, number]> = {
  listening: [0, 0.05],
  speaking: [0, 0],
  thinking: [0.55, 0.6],                            // up and to the side, as if working it out
  sleeping: [0, -0.6],
};
const SLEEPY_EYES = 0.15;

export interface DirectorOptions {
  rng?: () => number;
  tickMs?: number;                                  // how often a finished motion is replaced
  quietMs?: number;                                 // her face lingers this long after her last sentence
  wanderTicks?: [number, number];                   // idle: a new glance every this many ticks (min, max)
}

export class AvatarDirector {
  private emotion: Emotion | null = null;          // set while she is speaking, and while her face lingers
  private audible = false;                          // her voice is playing right now
  private state: Exclude<AvatarState, "speaking"> = "idle";
  private last: string | null = null;
  private timer: ReturnType<typeof setInterval> | null = null;
  private quietTimer: ReturnType<typeof setTimeout> | null = null;
  private rng: () => number;
  private quietMs: number;
  private wander: [number, number];
  private untilGlance = 0;

  constructor(private rig: Rig, private banks: Partial<Banks>, opts: DirectorOptions = {}) {
    this.rng = opts.rng ?? Math.random;
    this.quietMs = opts.quietMs ?? 1800;
    this.wander = opts.wanderTicks ?? [15, 35];
    this.timer = setInterval(() => this.tick(), opts.tickMs ?? 200);
    this.enterState();
  }

  get speaking(): Emotion | null {
    return this.emotion;
  }

  /** A sentence's audio starts: its emotion on her face, now. */
  speak(emotion: Emotion): void {
    this.clearQuiet();
    const em: Emotion = this.banks[emotion] ? emotion : "neutral";      // unknown → neutral, never a crash
    this.emotion = em;
    this.audible = true;
    this.rig.setEyes(null);
    this.rig.look(...GAZE.speaking);
    this.rig.pose("speaking", em);
    const bank = bankFor(this.banks, em);
    this.rig.setExpressions(rollEmotes(bank, this.rng));
    this.last = null;
    this.next(bank.movements);
  }

  /** Her audio ended or was stopped: her face lingers a moment, then the state's loop. */
  quiet(): void {
    this.audible = false;
    if (this.emotion === null || this.quietTimer) return;
    this.quietTimer = setTimeout(() => this.endLinger(), this.quietMs);
  }

  /** The user's words arrived (a transcript): she nods if she is listening. */
  heard(): void {
    if (this.emotion === null && this.state === "listening") this.rig.nod();
  }

  /** The core's avatar state. "speaking" is ignored: speak() follows her audio itself. */
  setState(state: AvatarState): void {
    if (state === "speaking" || state === this.state) return;
    this.state = state;
    if (this.emotion === null) this.enterState();
    else if (!this.audible) this.endLinger();       // she was only lingering: the new state shows now
  }

  stop(): void {
    if (this.timer) clearInterval(this.timer);
    this.clearQuiet();
    this.timer = null;
  }

  private endLinger(): void {
    this.clearQuiet();
    this.emotion = null;
    this.enterState();
  }

  private enterState(): void {
    this.rig.pose(this.state, null);
    this.rig.setEyes(this.state === "sleeping" ? SLEEPY_EYES : null);
    if (this.state === "idle") this.glance();
    else this.rig.look(...GAZE[this.state]);
    const bank = bankFor(this.banks, STATE_KEYS[this.state]);
    this.rig.setExpressions(rollEmotes(bank, this.rng));
    this.last = null;
    this.next(bank.movements);
  }

  private tick(): void {
    if (this.emotion === null && this.state === "idle" && --this.untilGlance <= 0) this.glance();
    if (this.rig.motionPlaying()) return;
    const key = this.emotion ?? STATE_KEYS[this.state];
    this.next(bankFor(this.banks, key).movements);
  }

  private next(entries: Banks["neutral"]["movements"]): void {
    const name = pickMotion(entries, this.last, this.rng);
    if (name && this.rig.playMotion(name)) this.last = name;
  }

  /** Idle: a small look somewhere near you, then another a few seconds later. */
  private glance(): void {
    const r = () => this.rng() * 2 - 1;
    this.rig.look(0.35 * r(), 0.25 * r());
    const [lo, hi] = this.wander;
    this.untilGlance = lo + Math.floor(this.rng() * (hi - lo + 1));
  }

  private clearQuiet(): void {
    if (this.quietTimer) clearTimeout(this.quietTimer);
    this.quietTimer = null;
  }
}
