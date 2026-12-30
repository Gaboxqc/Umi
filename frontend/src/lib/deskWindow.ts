// Her desktop window in the Tauri app (Stage E1): where she stands, click-through around her, dragging,
// resizing and the chat window. The rules themselves are in desk.ts; this file only talks to Tauri.
import {
  availableMonitors, currentMonitor, cursorPosition, getCurrentWindow, PhysicalPosition, PhysicalSize, Window,
} from "@tauri-apps/api/window";
import { ClickThrough, cornerPlace, onAScreen, parsePlace, resizeAnchored, type Place, type Rect } from "./desk";

const PLACE_KEY = "umi.desk.place";
const CHECK_MS = 50;                       // click-through check: 20 times a second
const MIN_HEIGHT = 300;                    // logical pixels
const MARGIN = 24;

/** Put her where she was last time (if that is still on a screen), else in the bottom-right corner; then show her. */
export async function restorePlace(): Promise<void> {
  const win = getCurrentWindow();
  try {
    const screens = (await availableMonitors()).map((m) => rect(m.position, m.size));
    const saved = parsePlace(localStorage.getItem(PLACE_KEY));
    if (saved && onAScreen(saved, screens)) {
      await win.setSize(new PhysicalSize(saved.w, saved.h));
      await win.setPosition(new PhysicalPosition(saved.x, saved.y));
    } else {
      const mon = await currentMonitor();
      if (mon) {
        const size = await win.outerSize();
        const work = mon.workArea ? rect(mon.workArea.position, mon.workArea.size) : rect(mon.position, mon.size);
        const p = cornerPlace(work, size.width, size.height, Math.round(MARGIN * mon.scaleFactor));
        await win.setPosition(new PhysicalPosition(p.x, p.y));
      }
    }
  } catch (err) {
    console.warn("her place", err);
  } finally {
    await win.show();
  }
}

/** Save her place whenever she is moved or resized (debounced). Returns a function that stops it. */
export function rememberPlace(): () => void {
  const win = getCurrentWindow();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const save = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const [p, s] = await Promise.all([win.outerPosition(), win.outerSize()]);
      const place: Place = { x: p.x, y: p.y, w: s.width, h: s.height };
      if (parsePlace(JSON.stringify(place))) localStorage.setItem(PLACE_KEY, JSON.stringify(place));
    }, 500);
  };
  const offs = [win.onMoved(save), win.onResized(save)];
  return () => {
    clearTimeout(timer);
    for (const off of offs) void off.then((u) => u());
  };
}

/**
 * Clicks around her reach the desktop: the window ignores the mouse except over her figure.
 * ``over(x, y)`` answers whether she is drawn at that point (CSS pixels of the window); ``held()`` keeps
 * the mouse while a button is down on her (a drag starting). Returns a function that stops it.
 */
export function clickThroughAroundHer(over: (x: number, y: number) => Promise<boolean>, held: () => boolean): () => void {
  const win = getCurrentWindow();
  const state = new ClickThrough();
  let frame: Rect = { x: 0, y: 0, w: 0, h: 0 };
  let scale = 1;
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const measure = async () => {
    const [p, s, f] = await Promise.all([win.outerPosition(), win.outerSize(), win.scaleFactor()]);
    frame = rect(p, s);
    scale = f;
  };
  const offs = [win.onMoved(measure), win.onResized(measure), win.onScaleChanged(measure)];

  const check = async () => {
    if (stopped) return;
    try {
      const c = await cursorPosition();
      const x = c.x - frame.x, y = c.y - frame.y;
      const inside = x >= 0 && y >= 0 && x < frame.w && y < frame.h;
      const hit = !inside ? false : held() ? true : await within(over(x / scale, y / scale), 250);
      const ignore = state.update(hit);
      if (ignore !== null) await win.setIgnoreCursorEvents(ignore);
    } catch (err) {
      console.warn("click-through", err);
    }
    if (!stopped) timer = setTimeout(check, CHECK_MS);
  };

  void (async () => {
    await measure();
    await win.setIgnoreCursorEvents(true);           // never block the desktop before her first frame
    void check();
  })();

  return () => {
    stopped = true;
    clearTimeout(timer);
    for (const off of offs) void off.then((u) => u());
    void win.setIgnoreCursorEvents(false);
  };
}

/** Move her: the OS drags the window while the button stays down. */
export function dragHer(): void {
  void getCurrentWindow().startDragging();
}

let resizing = false;

/** Grow (factor > 1) or shrink her, feet in place, between MIN_HEIGHT and her screen's height. */
export async function resizeHer(factor: number): Promise<void> {
  if (resizing) return;
  resizing = true;
  try {
    const win = getCurrentWindow();
    const [p, s, f, mon] = await Promise.all([win.outerPosition(), win.outerSize(), win.scaleFactor(), currentMonitor()]);
    const maxH = mon ? (mon.workArea?.size.height ?? mon.size.height) : s.height * 2;
    const next = resizeAnchored(rect(p, s), factor, Math.round(MIN_HEIGHT * f), maxH);
    if (next.h === s.height) return;
    await win.setSize(new PhysicalSize(next.w, next.h));
    await win.setPosition(new PhysicalPosition(next.x, next.y));
  } finally {
    resizing = false;
  }
}

/** Click on her: open the chat window, or hide it when it is open. */
export async function toggleChat(): Promise<void> {
  const chat = await Window.getByLabel("chat");
  if (!chat) return;
  if ((await chat.isVisible()) && !(await chat.isMinimized())) {
    await chat.hide();
  } else {
    await chat.unminimize();
    await chat.show();
    await chat.setFocus();
  }
}

/** The chat window's close button hides it: the conversation stays and her window keeps running. */
export function hideOnClose(): () => void {
  const win = getCurrentWindow();
  const off = win.onCloseRequested((e) => {
    e.preventDefault();
    void win.hide();
  });
  return () => void off.then((u) => u());
}

function rect(p: { x: number; y: number }, s: { width: number; height: number }): Rect {
  return { x: p.x, y: p.y, w: s.width, h: s.height };
}

/** The answer, or null (unknown) when it takes longer than ``ms``. */
function within<T>(p: Promise<T>, ms: number): Promise<T | null> {
  return Promise.race([p, new Promise<null>((r) => setTimeout(() => r(null), ms))]);
}
