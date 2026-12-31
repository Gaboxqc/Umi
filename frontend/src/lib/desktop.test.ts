import { describe, expect, it } from "vitest";
import { CHAT_KEY, CHAT_SIZE, chatBeside, HOME_VIEW, loadPlace, loadView, onScreen, panBy, PLACE_KEY, savePlace, VIEW_KEY, zoomAt, ZOOM_MAX } from "./desktop";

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

describe("the chat's own window (S3)", () => {
  it("first opens beside her, on the side with more room, bottoms level", () => {
    expect(chatBeside({ x: 100, y: 500, width: 320, height: 480 }, screen)).toEqual(
      { x: 428, y: 460, ...CHAT_SIZE });
    expect(chatBeside({ x: 1500, y: 500, width: 320, height: 480 }, screen)).toEqual(
      { x: 1500 - CHAT_SIZE.width - 8, y: 460, ...CHAT_SIZE });
  });

  it("stays on her screen", () => {
    expect(chatBeside({ x: 0, y: 0, width: 1700, height: 300 }, screen)).toMatchObject({ x: 1540, y: 0 });
    expect(chatBeside({ x: 2000, y: 1000, width: 320, height: 400 }, right).x).toBe(2000 + 320 + 8);
  });

  it("keeps its own place, apart from hers", () => {
    const store = new Map<string, string>();
    const storage = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) };
    savePlace(storage, { x: 1, y: 2, width: 400, height: 600 }, CHAT_KEY);
    expect(loadPlace(storage)).toBeNull();
    expect(loadPlace(storage, CHAT_KEY)).toEqual({ x: 1, y: 2, width: 400, height: 600 });
  });
});

describe("zooming her like a streamer's model", () => {
  const size = { width: 320, height: 480 };

  it("keeps the point under the cursor in place", () => {
    const v = zoomAt(HOME_VIEW, -100, 160, 100, size);       // zoom in on her face
    expect(v.zoom).toBeCloseTo(1.1);
    // the face was 140 px above the middle; after the zoom it is still at y=100
    expect(240 + v.dy + v.zoom * (100 - 240)).toBeCloseTo(100);
    expect(v.dx).toBeCloseTo(0);
  });

  it("goes back out and stays within its limits", () => {
    const back = zoomAt(zoomAt(HOME_VIEW, -100, 50, 60, size), 100, 50, 60, size);
    expect(back.zoom).toBeCloseTo(1);
    expect(back.dx).toBeCloseTo(0);
    expect(back.dy).toBeCloseTo(0);
    let v = HOME_VIEW;
    for (let i = 0; i < 40; i++) v = zoomAt(v, -100, 160, 240, size);
    expect(v.zoom).toBe(ZOOM_MAX);
  });

  it("never leaves her face out of the window when zooming out somewhere else", () => {
    let v = HOME_VIEW;
    for (let i = 0; i < 12; i++) v = zoomAt(v, -100, 160, 470, size);     // in, at her feet
    for (let i = 0; i < 20; i++) v = zoomAt(v, 100, 160, 10, size);       // out, at the top
    expect(v.zoom).toBe(0.5);
    // her figure is at most 0.85 of the window's height at zoom 1 (live2d.ts place)
    expect(240 + v.dy - 0.425 * 480 * v.zoom).toBeGreaterThanOrEqual(0);
    expect(240 + v.dy + 0.425 * 480 * v.zoom).toBeLessThanOrEqual(480);
  });

  it("is moved up and down by dragging, as far as her head and her feet", () => {
    const zoomed = { zoom: 3, dx: 0, dy: 0 };
    expect(panBy(zoomed, 5, 40, size)).toEqual({ zoom: 3, dx: 5, dy: 40 });
    const down = panBy(zoomed, 0, 9999, size);
    expect(240 + down.dy - 0.425 * 480 * 3).toBeGreaterThanOrEqual(0);    // the top of her head is in the window
    expect(240 + down.dy - 0.425 * 480 * 3).toBeLessThan(240);
    expect(panBy(zoomed, 0, -9999, size).dy).toBeCloseTo(-down.dy);
  });

  it("is loaded back, or her whole figure", () => {
    const store = new Map<string, string>();
    const storage = { getItem: (k: string) => store.get(k) ?? null };
    expect(loadView(storage)).toEqual(HOME_VIEW);
    store.set(VIEW_KEY, JSON.stringify({ zoom: 99, dx: 5, dy: -3 }));
    expect(loadView(storage)).toEqual({ zoom: ZOOM_MAX, dx: 5, dy: -3 });
    store.set(VIEW_KEY, "{");
    expect(loadView(storage)).toEqual(HOME_VIEW);
  });
});
