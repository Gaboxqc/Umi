import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type AudioOut, VoicePlayer } from "./player";
import type { AudioChunk, ClientMessage } from "./protocol";
import { lastWords } from "./protocol";

class FakeOut implements AudioOut {
  t = 0;
  played: { at: number; id: number }[] = [];
  stopped: number[] = [];
  now() { return this.t; }
  async decode(wav: Uint8Array) { return { duration: wav[0] / 10, handle: wav[1] }; }  // byte 0 = tenths of a second
  play(handle: unknown, at: number) {
    this.played.push({ at, id: handle as number });
    return () => this.stopped.push(handle as number);
  }
}

const b64 = (tenths: number, id: number) => btoa(String.fromCharCode(tenths, id));

function chunk(turn: string, seq: number, index: number, tenths: number, last = false, id = 0): AudioChunk {
  return { type: "audio.chunk", turn_id: turn, seq, index, emotion: "happy", mime: "audio/wav",
           audio_b64: tenths ? b64(tenths, id) : "", duration_ms: tenths * 100, last, pause_after_ms: 200 };
}

describe("VoicePlayer", () => {
  let out: FakeOut, sent: ClientMessage[], player: VoicePlayer;
  const flush = async () => { for (let i = 0; i < 10; i++) await Promise.resolve(); };
  const advance = async (s: number) => { out.t += s; await vi.advanceTimersByTimeAsync(s * 1000); await flush(); };

  beforeEach(() => {
    vi.useFakeTimers();
    out = new FakeOut();
    sent = [];
    player = new VoicePlayer(out, (m) => sent.push(m), () => "one two three four five six seven eight nine ten");
  });
  afterEach(() => vi.useRealTimers());

  it("plays chunks back to back and reports start and finish per sentence", async () => {
    player.push(chunk("t", 0, 0, 5, false, 1));
    player.push(chunk("t", 0, 1, 5, false, 2));
    player.push(chunk("t", 0, 2, 0, true));
    await flush();
    expect(out.played).toEqual([{ at: 0, id: 1 }, { at: 0.5, id: 2 }]);
    await advance(0);
    expect(sent).toEqual([{ type: "playback.started", turn_id: "t", seq: 0 }]);
    await advance(1.0);
    expect(sent[1]).toEqual({ type: "playback.finished", turn_id: "t", seq: 0 });
    // the next sentence waits for the pause after the first
    player.push(chunk("t", 1, 0, 3, true, 3));
    await flush();
    expect(out.played[2]).toEqual({ at: 1.2, id: 3 });
  });

  it("a late chunk plays when it arrives and counts as a gap", async () => {
    player.push(chunk("t", 0, 0, 2, false, 1));
    await flush();
    await advance(0.5);                     // the first chunk ran out at 0.2
    player.push(chunk("t", 0, 1, 2, true, 2));
    await flush();
    expect(out.played[1].at).toBeCloseTo(0.5);
    expect(player.gaps).toBe(1);
  });

  it("barge-in stops her and sends where she was", async () => {
    player.push(chunk("t", 0, 0, 10, true, 1));
    player.push(chunk("t", 1, 0, 10, true, 2));
    await flush();
    await advance(0.5);
    expect(player.bargeIn()).toBe(true);
    const stop = sent.find((m) => m.type === "playback.stopped");
    expect(stop).toEqual({ type: "playback.stopped", turn_id: "t", seq: 0, last_words: "one two three four five" });
    expect(out.stopped).toContain(1);
    await advance(3);
    expect(sent.some((m) => m.type === "playback.finished")).toBe(false);
    expect(player.busy).toBe(false);
  });

  it("drops a cancelled turn's audio, even chunks still on the way", async () => {
    player.push(chunk("a", 0, 0, 5, false, 1));
    await flush();
    player.stopTurn("a");
    player.push(chunk("a", 0, 1, 5, true, 2));
    player.push(chunk("b", 0, 0, 5, true, 3));
    await flush();
    expect(out.played.map((p) => p.id)).toEqual([1, 3]);
    expect(out.played[1].at).toBe(0);         // b doesn't wait for a's dropped audio
  });

  it("an empty sentence still reports start and finish", async () => {
    player.push(chunk("t", 0, 0, 0, true));
    await flush();
    await advance(0);
    expect(sent.map((m) => m.type)).toEqual(["playback.started", "playback.finished"]);
  });

  it("tells the face when each sentence starts and when she is quiet (Stage D)", async () => {
    const events: string[] = [];
    player.hooks = { onStart: (e, t, s) => events.push(`start ${t}:${s} ${e}`), onQuiet: () => events.push("quiet") };
    player.push(chunk("t", 0, 0, 5, true, 1));
    player.push({ ...chunk("t", 1, 0, 5, true, 2), emotion: "sad" });
    await flush();
    await advance(0);
    expect(events).toEqual(["start t:0 happy"]);
    await advance(0.5);
    expect(events).toEqual(["start t:0 happy"]);          // the next sentence is still waiting: not quiet
    await advance(0.2);
    expect(events).toEqual(["start t:0 happy", "start t:1 sad"]);
    await advance(0.5);
    expect(events.at(-1)).toBe("quiet");
  });

  it("a stopped turn makes her quiet at once", async () => {
    const events: string[] = [];
    player.hooks = { onQuiet: () => events.push("quiet") };
    player.push(chunk("t", 0, 0, 5, false, 1));
    await flush();
    player.stopTurn("t");
    expect(events).toEqual(["quiet"]);
  });
});

describe("lastWords", () => {
  it("takes up to 8 words up to the share heard", () => {
    const text = "one two three four five six seven eight nine ten";
    expect(lastWords(text, 1)).toBe("three four five six seven eight nine ten");
    expect(lastWords(text, 0.3)).toBe("one two three");
    expect(lastWords(text, 0)).toBe("one");
    expect(lastWords("", 0.5)).toBe("");
  });
});
