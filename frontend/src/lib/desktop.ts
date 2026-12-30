// Stage E (S1): her own window on the desktop. Where she stands and how big she is are kept in localStorage and
// put back on start, on a screen that still exists (requirements D3). The Tauri calls live in App.tsx; this file is
// plain logic so vitest can check it.

export interface Place {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface Screen {
  x: number;
  y: number;
  width: number;
  height: number;
}

export const PLACE_KEY = "umi.place";
export const HER_SIZE = { width: 320, height: 480 };   // the window with the chat closed
export const CHAT_WIDTH = 380;                          // what the chat panel adds beside her (S3)
const MIN = { width: 200, height: 300 };

export function loadPlace(storage: Pick<Storage, "getItem">): Place | null {
  try {
    const p = JSON.parse(storage.getItem(PLACE_KEY) ?? "null") as Place | null;
    if (p && [p.x, p.y, p.width, p.height].every((n) => typeof n === "number" && Number.isFinite(n))) return p;
  } catch {
    /* a broken value: start where Windows puts her */
  }
  return null;
}

export function savePlace(storage: Pick<Storage, "setItem">, place: Place): void {
  storage.setItem(PLACE_KEY, JSON.stringify(place));
}

/** The saved place, kept on a screen that exists: at least half of her on it, else the first screen's
 *  bottom-right corner. Her size stays within that screen. */
export function onScreen(place: Place, screens: Screen[]): Place {
  if (screens.length === 0) return place;
  const width = Math.max(MIN.width, place.width);
  const height = Math.max(MIN.height, place.height);
  const home = screens.find((s) => overlap(place, s) >= 0.5 * width * height);
  const s = home ?? screens[0];
  const w = Math.min(width, s.width);
  const h = Math.min(height, s.height);
  if (!home) return { x: s.x + s.width - w - 24, y: s.y + s.height - h - 48, width: w, height: h };
  return {
    x: clamp(place.x, s.x, s.x + s.width - w),
    y: clamp(place.y, s.y, s.y + s.height - h),
    width: w,
    height: h,
  };
}

/** The window with the chat open (S3): wider by CHAT_WIDTH, on the side with more room. ``chatLeft`` says the
 *  chat sits to her left, so the window also moves left by CHAT_WIDTH. */
export function withChat(place: Place, screen: Screen | null): { place: Place; chatLeft: boolean } {
  const room = (s: Screen) => ({ left: place.x - s.x, right: s.x + s.width - (place.x + place.width) });
  const chatLeft = screen !== null && room(screen).left > room(screen).right;
  return {
    place: { ...place, x: chatLeft ? place.x - CHAT_WIDTH : place.x, width: place.width + CHAT_WIDTH },
    chatLeft,
  };
}

function overlap(a: Place, s: Screen): number {
  const w = Math.min(a.x + a.width, s.x + s.width) - Math.max(a.x, s.x);
  const h = Math.min(a.y + a.height, s.y + s.height) - Math.max(a.y, s.y);
  return w > 0 && h > 0 ? w * h : 0;
}

function clamp(n: number, lo: number, hi: number): number {
  return Math.min(Math.max(n, lo), Math.max(lo, hi));
}
