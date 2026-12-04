import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Banks } from "./banks";
import { pickMotion, rollEmotes } from "./banks";
import { AvatarDirector, GAZE, type Rig } from "./director";
import { LipSync, vowelOf } from "./lipsync";

const entry = (...names: string[]) => names.map((name) => ({ name, likelihood: 100 }));
const bank = (moves: string[], emotes: string[] = []) => ({ emotes: entry(...emotes), movements: entry(...moves) });

const BANKS: Partial<Banks> = {
  neutral: bank(["neutral1"]),
  happy: bank(["happy1", "happy1.1"], ["Blush"]),
  sad: bank(["sad1"], ["Tears"]),
  __idle__: bank(["idle1", "idle2"]),
  __listening__: bank(["listen1"]),
  __thinking__: bank(["think1"]),
  __sleeping__: bank(["sleepy1"], ["Sleepy"]),
};

class FakeRig implements Rig {
  played: string[] = [];
  faces: string[][] = [];
  playing = false;
  looks: [number, number][] = [];
  eyes: (number | null)[] = [];
  look(x: number, y: number) { this.looks.push([x, y]); }
  setEyes(open: number | null) { this.eyes.push(open); }
  poses: string[] = [];
  nods = 0;
  pose(kind: string, feel: string | null) { this.poses.push(feel ? `${kind}:${feel}` : kind); }
  nod() { this.nods++; }
  playMotion(name: string) { this.played.push(name); this.playing = true; return true; }
  motionPlaying() { return this.playing; }
  setExpressions(names: string[]) { this.faces.push(names); }
}

describe("banks", () => {
  it("rolls each entry and never repeats the last motion when there is another", () => {
    expect(rollEmotes({ emotes: [{ name: "a", likelihood: 50 }, { name: "b", likelihood: 100 }], movements: [] },
                      () => 0.6)).toEqual(["b"]);
    expect(pickMotion(entry("a", "b"), "a", () => 0)).toBe("b");
    expect(pickMotion(entry("a"), "a", () => 0)).toBe("a");
    expect(pickMotion([{ name: "a", likelihood: 0 }], null, () => 0.5)).toBe("a");   // nothing won: still one
    expect(pickMotion([], null)).toBeNull();
  });
});

describe("AvatarDirector", () => {
  let rig: FakeRig, d: AvatarDirector;
  beforeEach(() => {
    vi.useFakeTimers();
    rig = new FakeRig();
    d = new AvatarDirector(rig, BANKS, { rng: () => 0, quietMs: 400 });
  });
  afterEach(() => { d.stop(); vi.useRealTimers(); });

  it("idles, and shows each sentence's emotion the moment it is spoken", () => {
    expect(rig.played).toEqual(["idle1"]);
    d.speak("happy");
    expect(rig.played.at(-1)).toBe("happy1");
    expect(rig.faces.at(-1)).toEqual(["Blush"]);
    d.speak("sad");
    expect(rig.played.at(-1)).toBe("sad1");
    expect(rig.faces.at(-1)).toEqual(["Tears"]);
  });

  it("chains motions while she talks, then goes back to the core's state when she is quiet", () => {
    d.speak("happy");
    rig.playing = false;
    vi.advanceTimersByTime(200);
    expect(rig.played.at(-1)).toBe("happy1.1");          // not the same one twice
    d.setState("thinking");                              // a new turn while she still talks: wait
    expect(rig.played.at(-1)).toBe("happy1.1");
    d.quiet();
    vi.advanceTimersByTime(399);
    expect(d.speaking).toBe("happy");
    vi.advanceTimersByTime(1);
    expect(d.speaking).toBeNull();
    expect(rig.played.at(-1)).toBe("think1");
    expect(rig.faces.at(-1)).toEqual([]);                // her default face again
  });

  it("a new sentence right after quiet keeps her talking", () => {
    d.speak("happy");
    d.quiet();
    vi.advanceTimersByTime(200);
    d.speak("sad");
    vi.advanceTimersByTime(1000);
    expect(d.speaking).toBe("sad");
  });

  it("shows listening, sleeping and idle; an unknown emotion is neutral", () => {
    d.setState("listening");
    expect(rig.played.at(-1)).toBe("listen1");
    d.setState("sleeping");
    expect(rig.played.at(-1)).toBe("sleepy1");
    expect(rig.faces.at(-1)).toEqual(["Sleepy"]);
    d.speak("worried");                                  // no bank for it here
    expect(rig.played.at(-1)).toBe("neutral1");
    d.setState("speaking");                              // ignored: speak() follows the audio
    expect(d.speaking).toBe("neutral");
  });
});

describe("AvatarDirector gaze (D4)", () => {
  let rig: FakeRig, d: AvatarDirector;
  beforeEach(() => {
    vi.useFakeTimers();
    rig = new FakeRig();
    d = new AvatarDirector(rig, BANKS, { rng: () => 0.9, wanderTicks: [5, 5], quietMs: 400 });
  });
  afterEach(() => { d.stop(); vi.useRealTimers(); });

  it("idle glances around, listening looks at you, thinking looks away, sleeping looks down with heavy eyes", () => {
    const first = rig.looks.length;
    vi.advanceTimersByTime(5 * 200);
    expect(rig.looks.length).toBeGreaterThan(first);   // a new glance while idle
    d.setState("listening");
    expect(rig.looks.at(-1)).toEqual(GAZE.listening);
    const held = rig.looks.length;
    vi.advanceTimersByTime(5000);
    expect(rig.looks.length).toBe(held);                 // no wandering while you talk
    d.setState("thinking");
    expect(rig.looks.at(-1)).toEqual(GAZE.thinking);
    d.setState("sleeping");
    expect(rig.looks.at(-1)).toEqual(GAZE.sleeping);
    expect(rig.eyes.at(-1)).toBeLessThan(0.5);
    d.speak("happy");                                    // she speaks: eyes her own, looking at you
    expect(rig.eyes.at(-1)).toBeNull();
    expect(rig.looks.at(-1)).toEqual(GAZE.speaking);
  });

  it("the thinking look waits until her voice is done", () => {
    d.speak("happy");
    d.setState("thinking");
    expect(rig.looks.at(-1)).toEqual(GAZE.speaking);
    d.quiet();
    vi.advanceTimersByTime(400);
    expect(rig.looks.at(-1)).toEqual(GAZE.thinking);
  });
});

describe("AvatarDirector body language", () => {
  let rig: FakeRig, d: AvatarDirector;
  beforeEach(() => {
    vi.useFakeTimers();
    rig = new FakeRig();
    d = new AvatarDirector(rig, BANKS, { rng: () => 0 });       // the app's default linger
  });
  afterEach(() => { d.stop(); vi.useRealTimers(); });

  it("her face lingers after she speaks, unless you start talking", () => {
    d.speak("happy");
    expect(rig.poses.at(-1)).toBe("speaking:happy");
    d.quiet();
    vi.advanceTimersByTime(1500);
    expect(d.speaking).toBe("happy");                   // still smiling a moment after her voice
    expect(rig.faces.at(-1)).toEqual(["Blush"]);
    d.setState("listening");                             // you talk: she switches to listening now
    expect(d.speaking).toBeNull();
    expect(rig.poses.at(-1)).toBe("listening");
  });

  it("goes back to idle after the linger, and nods at your words while listening", () => {
    d.speak("sad");
    d.quiet();
    vi.advanceTimersByTime(1800);
    expect(rig.poses.at(-1)).toBe("idle");
    expect(rig.faces.at(-1)).toEqual([]);
    d.heard();
    expect(rig.nods).toBe(0);                            // not listening: no nod
    d.setState("listening");
    d.heard();
    expect(rig.nods).toBe(1);
    d.setState("thinking");
    expect(rig.poses.at(-1)).toBe("thinking");
  });
});

describe("lip sync", () => {
  const RATE = 48000;
  const frame = (bands: [number, number, number][]) => {
    const bins = new Uint8Array(256);
    const hz = RATE / 512;
    for (const [lo, hi, v] of bands) for (let i = Math.floor(lo / hz); i < Math.ceil(hi / hz); i++) bins[i] = v;
    return bins;
  };

  it("silence closes the mouth", () => {
    const lips = new LipSync(RATE);
    expect(vowelOf(new Uint8Array(256), RATE).vowel).toBe("silence");
    expect(lips.update(new Uint8Array(256)).open).toBe(0);
  });

  it("loud open vowels open it wide, and it closes again when the audio stops", () => {
    const lips = new LipSync(RATE);
    const a = frame([[650, 900, 220], [1200, 2000, 200]]);
    expect(vowelOf(a, RATE).vowel).toBe("A");
    let open = 0;
    for (let i = 0; i < 6; i++) open = lips.update(a).open;
    expect(open).toBeGreaterThan(0.3);
    for (let i = 0; i < 12; i++) open = lips.update(new Uint8Array(256)).open;
    expect(open).toBe(0);
  });

  it("tells a closed vowel from an open one", () => {
    expect(vowelOf(frame([[200, 400, 200], [2000, 2800, 200]]), RATE).vowel).toBe("I");
    expect(vowelOf(frame([[200, 400, 200], [700, 1200, 200]]), RATE).vowel).toBe("U");
  });
});
