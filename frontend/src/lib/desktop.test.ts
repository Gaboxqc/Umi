import { describe, expect, it } from "vitest";
import { CHAT_WIDTH, loadPlace, onScreen, PLACE_KEY, savePlace, withChat } from "./desktop";

const screen = { x: 0, y: 0, width: 1920, height: 1040 };
const right = { x: 1920, y: 0, width: 2560, height: 1400 };

describe("her place on the desktop (S1, D3)", () => {
  it("is saved and loaded", () => {
    const store = new Map<string, string>();
    const storage = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) };
    expect(loadPlace(storage)).toBeNull();
    savePlace(storage, { x: 100, y: 200, width: 320, height: 480 });
    expect(loadPlace(storage)).toEqual({ x: 100, y: 200, width: 320, height: 480 });
    store.set(PLACE_KEY, "{broken");
    expect(loadPlace(storage)).toBeNull();
  });

  it("stays where it was on a screen that exists", () => {
    expect(onScreen({ x: 1500, y: 500, width: 320, height: 480 }, [screen])).toEqual(
      { x: 1500, y: 500, width: 320, height: 480 });
    expect(onScreen({ x: 2000, y: 100, width: 320, height: 480 }, [screen, right]).x).toBe(2000);
  });

  it("is pulled back in when half off the edge", () => {
    expect(onScreen({ x: 1700, y: 500, width: 320, height: 480 }, [screen])).toEqual(
      { x: 1600, y: 500, width: 320, height: 480 });
  });

  it("goes to the first screen's corner when its screen is gone", () => {
    expect(onScreen({ x: 3000, y: 100, width: 320, height: 480 }, [screen])).toEqual(
      { x: 1576, y: 512, width: 320, height: 480 });
  });

  it("never gets smaller than usable or bigger than the screen", () => {
    expect(onScreen({ x: 0, y: 0, width: 50, height: 50 }, [screen])).toMatchObject({ width: 200, height: 300 });
    expect(onScreen({ x: 0, y: 0, width: 5000, height: 480 }, [screen]).width).toBe(1920);
  });
});

describe("the chat beside her (S3)", () => {
  it("opens on the side with more room", () => {
    expect(withChat({ x: 100, y: 0, width: 320, height: 480 }, screen)).toEqual(
      { place: { x: 100, y: 0, width: 320 + CHAT_WIDTH, height: 480 }, chatLeft: false });
    expect(withChat({ x: 1500, y: 0, width: 320, height: 480 }, screen)).toEqual(
      { place: { x: 1500 - CHAT_WIDTH, y: 0, width: 320 + CHAT_WIDTH, height: 480 }, chatLeft: true });
  });
});
