import { describe, expect, it } from "vitest";
import { next, progress, type SetupEvent, type SetupState, speed, START, timeLeft } from "./setup";

const play = (events: SetupEvent[], from: SetupState = START, everyMs = 1000) =>
  events.reduce((s, e, i) => next(s, e, i * everyMs), from);
const pc: SetupEvent = { t: "pc", card: "NVIDIA GeForce RTX 5060", version: "8", free: 120, drive: "C:\\", ram: 16 };

describe("the setup's window", () => {
  it("asks on a new PC, once the first run is over", () => {
    const asked = play([{ t: "hello", update: false }, { t: "step", n: 1 }, pc, { t: "step", n: 2 }, { t: "ask", name: "" }]);
    expect(asked.phase).toBe("checking");               // setup.rs can't start it again before "end"
    expect(next(asked, { t: "end", code: 0 }, 0)).toMatchObject({ phase: "asking", pc: { version: "8" } });
  });

  it("asks nothing when the answers are saved, and says it is an update", () => {
    const s = play([{ t: "hello", update: true }, { t: "step", n: 1 }, pc, { t: "step", n: 2 }, { t: "step", n: 3 }]);
    expect(s).toMatchObject({ phase: "working", update: true, step: 3 });
  });

  it("stops with the clearest reason, and starts clean on the next try", () => {
    const s = play([{ t: "step", n: 5 }, { t: "why", text: "No internet." }, { t: "stop", text: "failed (code 1)." }, { t: "end", code: 1 }]);
    expect(s).toMatchObject({ phase: "stopped", why: "No internet." });
    expect(next(s, { t: "hello", update: false }, 0)).toMatchObject({ phase: "checking", why: "", step: 0 });
  });

  it("says so when the setup ends without a word", () => {
    expect(play([{ t: "step", n: 4 }, { t: "end", code: null }]).phase).toBe("stopped");
    expect(play([{ t: "done" }, { t: "end", code: 0 }]).phase).toBe("done");
  });

  it("tells the size, speed and time left", () => {
    const bytes = (gb: number): SetupEvent => ({ t: "bytes", done: gb * 1e9, total: 6e9, what: "her brain" });
    expect(progress(play([bytes(1)]))).toBe("1.0 GB of 6.0 GB");
    const s = play([1, 1.02, 1.04, 1.06, 1.08, 1.1, 1.12].map(bytes));
    expect(speed(s.samples[0], s.samples[6])).toBeCloseTo(20e6);
    expect(progress(s)).toBe("1.1 GB of 6.0 GB · 20 MB/s · about 4 min left");
  });

  it("says no time in a row of tiny files", () => {
    const fast = play(Array.from({ length: 101 }, (_, i): SetupEvent => ({ t: "bytes", done: i * 20e6, total: 4e9, what: "torch" })));
    const slow = Array.from({ length: 30 }, (_, i): SetupEvent => ({ t: "bytes", done: 2e9 + i * 1e4, total: 4e9, what: "six" }));
    const s = slow.reduce((st, e, i) => next(st, e, (101 + i) * 1000), fast);
    expect(progress(s)).toBe("2.0 GB of 4.0 GB · 0.01 MB/s");
  });

  it("keeps the time left when pip takes over from curl, and waits when there is nothing to tell it from", () => {
    const at = (done: number): SetupEvent => ({ t: "bytes", done, total: 6e9, what: "torch" });
    const row = (from: number, n: number) => Array.from({ length: n }, (_, i) => at(from + i * 20e6));
    const pip: SetupEvent = { t: "busy", text: "Reading the list of libraries" };
    expect(progress(play([...row(0, 101), pip, ...row(2.02e9, 5)]))).toContain("about 3 min left");
    expect(progress(play(row(2.02e9, 4)))).not.toContain("left");   // the first 2% haven't come
  });

  it("forgets the speed when another download starts", () => {
    const s = play([
      { t: "bytes", done: 6e8, total: 6.6e8, what: "a" }, { t: "bytes", done: 0, total: 6e9, what: "b" },
    ]);
    expect(s.samples).toHaveLength(1);
  });

  it("writes the time in words", () => {
    expect([20, 240, 3600, 7100, 5400].map(timeLeft)).toEqual(
      ["less than a minute left", "about 4 min left", "about 1 h left", "about 2 h left", "about 1 h 30 min left"]);
  });
});
