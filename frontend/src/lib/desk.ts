// Her desktop window's rules (Stage E1), kept free of Tauri so they can be tested:
// where she stands, how she grows, and when clicks go through her window to the desktop.
// All sizes and positions are physical screen pixels, like Tauri's outerPosition / outerSize.

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Her window's place on the screen, saved across restarts. */
export type Place = Rect;

/** A saved place, or null when it is missing or not a sane rectangle (a minimized window is at -32000). */
export function parsePlace(raw: string | null): Place | null {
  if (!raw) return null;
  try {
    const p = JSON.parse(raw) as Partial<Place>;
    const nums = [p.x, p.y, p.w, p.h].every((n) => typeof n === "number" && Number.isFinite(n));
    if (!nums || p.w! < 100 || p.h! < 100 || p.x! < -10000 || p.y! < -10000) return null;
    return { x: Math.round(p.x!), y: Math.round(p.y!), w: Math.round(p.w!), h: Math.round(p.h!) };
  } catch {
    return null;
  }
}

/** True when her middle is on one of the screens: a monitor unplugged since must not hide her. */
export function onAScreen(p: Place, screens: Rect[]): boolean {
  const cx = p.x + p.w / 2;
  const cy = p.y + p.h / 2;
  return screens.some((s) => cx >= s.x && cx < s.x + s.w && cy >= s.y && cy < s.y + s.h);
}

/** Her first place: the bottom-right corner of the work area (above the taskbar). */
export function cornerPlace(work: Rect, w: number, h: number, margin: number): Place {
  return { x: work.x + work.w - w - margin, y: work.y + work.h - h, w, h };
}

/** Grow or shrink her by ``factor``, keeping her feet where they are (bottom centre stays put). */
export function resizeAnchored(p: Place, factor: number, minH: number, maxH: number): Place {
  const h = Math.round(Math.min(maxH, Math.max(minH, p.h * factor)));
  const w = Math.round((p.w * h) / p.h);
  return { x: Math.round(p.x + (p.w - w) / 2), y: p.y + p.h - h, w, h };
}

/**
 * Click-through outside her figure. The window ignores the mouse (clicks reach the desktop) until the
 * cursor is over her, then takes it; it lets go again after ``release`` checks in a row away from her,
 * so her outline doesn't flicker. ``update`` gets one check (true: over her, false: not, null: unknown,
 * keep as is) and returns the new ignore flag when it changes, else null.
 */
export class ClickThrough {
  ignoring = true;
  private misses = 0;

  constructor(private release = 3) {}

  update(over: boolean | null): boolean | null {
    if (over === null) return null;
    if (over) {
      this.misses = 0;
      if (!this.ignoring) return null;
      this.ignoring = false;
      return false;
    }
    if (this.ignoring) return null;
    if (++this.misses < this.release) return null;
    this.misses = 0;
    this.ignoring = true;
    return true;
  }
}

/** A click on her (no drag): the pointer went down and up within ``slop`` pixels. */
export function isClick(dx: number, dy: number, slop = 5): boolean {
  return Math.hypot(dx, dy) <= slop;
}
