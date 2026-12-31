import { describe, expect, it } from "vitest";
import { DEFAULT_KEY, keyFrom, keyLabel, type KeyPress, loadMuteKey, micNote } from "./mutekey";

const press = (code: string, keyCode: number, mods = ""): KeyPress => ({
  code, keyCode, ctrlKey: mods.includes("c"), altKey: mods.includes("a"), shiftKey: mods.includes("s"), metaKey: mods.includes("w"),
});

describe("choosing the mute key", () => {
  it("takes Ctrl or Alt with a letter or number, and F keys, Pause and Scroll Lock alone", () => {
    expect(keyFrom(press("KeyM", 77, "ca"))).toEqual({ key: DEFAULT_KEY });
    expect(keyFrom(press("Digit3", 51, "as"))).toEqual({ key: "Alt+Shift+Digit3" });
    expect(keyFrom(press("F8", 119))).toEqual({ key: "F8" });
    expect(keyFrom(press("F24", 135, "c"))).toEqual({ key: "Control+F24" });
    expect(keyFrom(press("Pause", 19))).toEqual({ key: "Pause" });
  });

  it("goes by the letter, not by where it sits on the keyboard", () => {
    expect(keyFrom(press("KeyQ", 65, "c"))).toEqual({ key: "Control+KeyA" });       // a French keyboard's A
  });

  it("waits while only Ctrl, Alt or Shift are down", () => {
    expect(keyFrom(press("ControlLeft", 17, "c"))).toBeNull();
    expect(keyFrom(press("AltRight", 18, "ca"))).toBeNull();
  });

  it("refuses keys he needs for typing, and keys Windows keeps", () => {
    for (const p of [press("KeyM", 77), press("KeyM", 77, "s"), press("Space", 32, "c"), press("Semicolon", 192, "c"),
                     press("KeyM", 77, "cw"), press("F12", 123), press("F4", 115, "a"), press("Pause", 3, "c")]) {
      expect(keyFrom(p)).toHaveProperty("refused");
    }
  });

  it("shows the key the way keyboards write it", () => {
    expect(keyLabel(DEFAULT_KEY)).toBe("Ctrl+Alt+M");
    expect(keyLabel("Alt+Shift+Digit3")).toBe("Alt+Shift+3");
    expect(keyLabel("F8")).toBe("F8");
  });

  it("starts with the default, and remembers that he wants none", () => {
    expect(loadMuteKey({ getItem: () => null })).toBe(DEFAULT_KEY);
    expect(loadMuteKey({ getItem: () => "" })).toBe("");
  });
});

describe("her bubble after the key", () => {
  it("says whether she hears him", () => {
    expect(micNote(false, false, null)).toContain("can't hear you");
    expect(micNote(true, false, null)).toContain("is listening");
    expect(micNote(true, true, null)).toContain("for her name");
  });

  it("doesn't say she is listening while the mic is muted in Windows", () => {
    expect(micNote(true, false, new Date())).toContain("muted in Windows until");
  });
});
