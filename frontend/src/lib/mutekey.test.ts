import { describe, expect, it } from "vitest";
import { DEFAULT_KEY, keyFrom, keyLabel, type KeyPress, loadMuteKey, micNote } from "./mutekey";

const press = (keyCode: number, mods = ""): KeyPress => ({
  keyCode, ctrlKey: mods.includes("c"), altKey: mods.includes("a"), shiftKey: mods.includes("s"), metaKey: mods.includes("w"),
});

describe("choosing the mute key", () => {
  it("takes Ctrl or Alt with a letter or number, and F keys, Pause and Scroll Lock alone", () => {
    expect(keyFrom(press(77, "ca"))).toEqual({ key: DEFAULT_KEY });
    expect(keyFrom(press(51, "as"))).toEqual({ key: "Alt+Shift+Digit3" });
    expect(keyFrom(press(119))).toEqual({ key: "F8" });
    expect(keyFrom(press(135, "c"))).toEqual({ key: "Control+F24" });
    expect(keyFrom(press(19))).toEqual({ key: "Pause" });
    expect(keyFrom(press(145))).toEqual({ key: "ScrollLock" });
  });

  it("waits while only Ctrl, Alt or Shift are down", () => {
    expect(keyFrom(press(17, "c"))).toBeNull();
    expect(keyFrom(press(18, "ca"))).toBeNull();
  });

  it("refuses keys he needs for typing, and keys Windows keeps", () => {
    // the last one is Ctrl+Pause: Windows makes it Break
    for (const p of [press(77), press(77, "s"), press(32, "c"), press(192, "c"),
                     press(77, "cw"), press(123), press(115, "a"), press(3, "c")]) {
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
