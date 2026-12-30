// Her desktop window's rules (Stage E1) and the bus between her window and the chat window.
import { describe, expect, it } from "vitest";
import { LocalBus, type ToChat, type ToDesk } from "./bus";
import { ClickThrough, cornerPlace, isClick, onAScreen, parsePlace, resizeAnchored } from "./desk";

describe("her place", () => {
  it("reads a saved place and refuses junk or a minimized window", () => {
    expect(parsePlace('{"x":1500,"y":400,"w":340,"h":560}')).toEqual({ x: 1500, y: 400, w: 340, h: 560 });
    expect(parsePlace(null)).toBeNull();
    expect(parsePlace("not json")).toBeNull();
    expect(parsePlace('{"x":1,"y":2,"w":340}')).toBeNull();
    expect(parsePlace('{"x":-32000,"y":-32000,"w":340,"h":560}')).toBeNull();
    expect(parsePlace('{"x":0,"y":0,"w":10,"h":10}')).toBeNull();
  });

  it("keeps her only if her middle is on a screen", () => {
    const screens = [{ x: 0, y: 0, w: 1920, h: 1080 }, { x: 1920, y: 0, w: 2560, h: 1440 }];
    expect(onAScreen({ x: 1700, y: 500, w: 340, h: 560 }, screens)).toBe(true);    // across two screens
    expect(onAScreen({ x: 3000, y: 200, w: 340, h: 560 }, screens)).toBe(true);
    expect(onAScreen({ x: 4600, y: 200, w: 340, h: 560 }, screens.slice(0, 1))).toBe(false);  // unplugged
  });

  it("starts in the bottom-right corner above the taskbar", () => {
    expect(cornerPlace({ x: 0, y: 0, w: 1920, h: 1032 }, 340, 560, 24)).toEqual({ x: 1556, y: 472, w: 340, h: 560 });
  });

  it("grows and shrinks with her feet in place", () => {
    const p = { x: 1000, y: 400, w: 340, h: 560 };
    const big = resizeAnchored(p, 1.25, 300, 1032);
    expect(big.h).toBe(700);
    expect(big.y + big.h).toBe(p.y + p.h);                                    // feet stay
    expect(Math.abs(big.x + big.w / 2 - (p.x + p.w / 2))).toBeLessThanOrEqual(1);  // centred
    expect(big.w / big.h).toBeCloseTo(p.w / p.h, 2);
    expect(resizeAnchored(p, 0.1, 300, 1032).h).toBe(300);                   // never smaller than the minimum
    expect(resizeAnchored(p, 10, 300, 1032).h).toBe(1032);                   // never taller than the screen
  });
});

describe("click-through outside her figure", () => {
  it("takes the mouse over her at once and lets go after three misses", () => {
    const ct = new ClickThrough(3);
    expect(ct.ignoring).toBe(true);
    expect(ct.update(false)).toBeNull();          // already letting clicks through
    expect(ct.update(true)).toBe(false);          // over her: take the mouse
    expect(ct.update(true)).toBeNull();
    expect(ct.update(false)).toBeNull();
    expect(ct.update(false)).toBeNull();
    expect(ct.update(true)).toBeNull();           // back on her: the misses start over
    expect(ct.update(false)).toBeNull();
    expect(ct.update(false)).toBeNull();
    expect(ct.update(false)).toBe(true);          // third miss in a row: clicks go through again
    expect(ct.ignoring).toBe(true);
  });

  it("keeps things as they are when the check can't tell", () => {
    const ct = new ClickThrough(1);
    ct.update(true);
    expect(ct.update(null)).toBeNull();
    expect(ct.ignoring).toBe(false);
  });

  it("tells a click from a drag", () => {
    expect(isClick(2, -3)).toBe(true);
    expect(isClick(8, 0)).toBe(false);
  });
});

describe("the bus between her window and the chat window", () => {
  it("carries each side's messages to the other side only", async () => {
    const bus = new LocalBus();
    const atChat: ToChat[] = [];
    const atDesk: ToDesk[] = [];
    const offChat = bus.onChat((m) => atChat.push(m));
    bus.onDesk((m) => atDesk.push(m));
    bus.toDesk({ kind: "hello" });
    bus.toChat({ kind: "status", conn: "open", mic: false });
    await Promise.resolve();
    expect(atDesk).toEqual([{ kind: "hello" }]);
    expect(atChat).toEqual([{ kind: "status", conn: "open", mic: false }]);
    offChat();
    bus.toChat({ kind: "level", level: 0.2 });
    await Promise.resolve();
    expect(atChat).toHaveLength(1);
  });
});
