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
export const CHAT_KEY = "umi.chatPlace";                // the chat's own window, once he moved or resized it
export const VIEW_KEY = "umi.view";                     // her zoom and framing inside her window
export const HER_SIZE = { width: 320, height: 480 };   // her window
export const CHAT_SIZE = { width: 380, height: 520 };  // the chat's window the first time it opens (S3)
const MIN = { width: 200, height: 300 };
const GAP = 8;                                          // between her and the chat

export function loadPlace(storage: Pick<Storage, "getItem">, key = PLACE_KEY): Place | null {
  try {
    const p = JSON.parse(storage.getItem(key) ?? "null") as Place | null;
    if (p && [p.x, p.y, p.width, p.height].every((n) => typeof n === "number" && Number.isFinite(n))) return p;
  } catch {
    /* a broken value: start where Windows puts her */
  }
  return null;
}

export function savePlace(storage: Pick<Storage, "setItem">, place: Place, key = PLACE_KEY): void {
  storage.setItem(key, JSON.stringify(place));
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

/** The chat's own window the first time it opens (S3): beside her on the side with more room, its bottom level
 *  with hers, kept on her screen. After that it stays where he puts it. */
export function chatBeside(her: Place, screen: Screen | null, size = CHAT_SIZE): Place {
  if (!screen) return { x: her.x + her.width + GAP, y: her.y, ...size };
  const left = her.x - screen.x;
  const right = screen.x + screen.width - (her.x + her.width);
  const x = left > right ? her.x - size.width - GAP : her.x + her.width + GAP;
  const y = her.y + her.height - size.height;
  return {
    x: clamp(x, screen.x, screen.x + screen.width - size.width),
    y: clamp(y, screen.y, screen.y + screen.height - size.height),
    ...size,
  };
}

/** Her zoom and framing inside her window, like a streamer's model: 1 = her whole figure fits the window;
 *  (dx, dy) moves her from the middle, in window pixels. */
export interface View {
  zoom: number;
  dx: number;
  dy: number;
}

export const HOME_VIEW: View = { zoom: 1, dx: 0, dy: 0 };
export const ZOOM_MIN = 0.5;
export const ZOOM_MAX = 4;
const SPARE = 0.08;                                     // a little room past the edge, as a part of the window

export function loadView(storage: Pick<Storage, "getItem">): View {
  try {
    const v = JSON.parse(storage.getItem(VIEW_KEY) ?? "null") as View | null;
    if (v && [v.zoom, v.dx, v.dy].every((n) => typeof n === "number" && Number.isFinite(n))) {
      return { ...v, zoom: clamp(v.zoom, ZOOM_MIN, ZOOM_MAX) };
    }
  } catch {
    /* a broken value: her whole figure */
  }
  return HOME_VIEW;
}

/** One wheel step at (x, y) in a window of ``size``: zoom in (up) or out (down) by 10%, keeping the point under the
 *  cursor where it is, the way a streamer zooms into the face. */
export function zoomAt(view: View, wheelDeltaY: number, x: number, y: number, size: { width: number; height: number }): View {
  const zoom = clamp(view.zoom * (wheelDeltaY < 0 ? 1.1 : 1 / 1.1), ZOOM_MIN, ZOOM_MAX);
  const k = zoom / view.zoom;
  // a point at (x, y) sits at middle + d + k*(x - middle - d) after the zoom; move d so it stays at x
  const mx = size.width / 2, my = size.height / 2;
  return keepInReach({ zoom, dx: (x - mx) - k * (x - mx - view.dx), dy: (y - my) - k * (y - my - view.dy) }, size);
}

/** She was dragged inside her window (right mouse button) by (moveX, moveY). */
export function panBy(view: View, moveX: number, moveY: number, size: { width: number; height: number }): View {
  return keepInReach({ ...view, dx: view.dx + moveX, dy: view.dy + moveY }, size);
}

/** Zoomed in, any part of her can be brought into the window, but she can't be moved out of it; zoomed out, all of her
 *  stays inside. Without this, zooming in at one point and out at another left her face outside (friend's test). */
function keepInReach(view: View, size: { width: number; height: number }): View {
  const reach = (side: number) => (Math.abs(view.zoom - 1) / 2 + SPARE) * side;
  const rx = reach(size.width), ry = reach(size.height);
  return { zoom: view.zoom, dx: clamp(view.dx, -rx, rx), dy: clamp(view.dy, -ry, ry) };
}

function overlap(a: Place, s: Screen): number {
  const w = Math.min(a.x + a.width, s.x + s.width) - Math.max(a.x, s.x);
  const h = Math.min(a.y + a.height, s.y + s.height) - Math.max(a.y, s.y);
  return w > 0 && h > 0 ? w * h : 0;
}

function clamp(n: number, lo: number, hi: number): number {
  return Math.min(Math.max(n, lo), Math.max(lo, hi));
}
