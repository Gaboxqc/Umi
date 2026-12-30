// Her window and the chat window talk through this bus (Stage E1).
//
// Her window ("main") holds the one connection to the core, the mic and her voice, so typed and spoken
// turns share one session and her face follows her audio. The chat window shows the conversation and
// sends what you type through her window. In the Tauri app the bus is app events between the two
// windows; in a browser (`npm run dev`) both halves live on one page and share a LocalBus.
import { emit, listen, type UnlistenFn } from "@tauri-apps/api/event";
import type { ConnectionState } from "./core";
import type { ClientMessage, CoreMessage } from "./protocol";

/** Her window → the chat window. */
export type ToChat =
  | { kind: "core"; msg: CoreMessage }                       // every core message but audio.chunk and pong
  | { kind: "status"; conn: ConnectionState; mic: boolean }
  | { kind: "level"; level: number }                         // mic level 0-1, ten times a second while on
  | { kind: "notice"; text: string };                        // something failed in her window (the mic)

/** The chat window → her window. */
export type ToDesk =
  | { kind: "send"; msg: ClientMessage }                     // user.text, memory.list, memory.forget
  | { kind: "mic"; on: boolean }
  | { kind: "stop" }                                         // stop her: drop her audio and interrupt
  | { kind: "hello" };                                       // the chat window loaded: send the status

export interface Bus {
  toChat(m: ToChat): void;
  toDesk(m: ToDesk): void;
  /** The chat window listens. Returns a function that stops listening. */
  onChat(fn: (m: ToChat) => void): () => void;
  /** Her window listens. */
  onDesk(fn: (m: ToDesk) => void): () => void;
}

/** Both windows on one page (browser dev, tests). Delivers after the current task, like events do. */
export class LocalBus implements Bus {
  private chat = new Set<(m: ToChat) => void>();
  private desk = new Set<(m: ToDesk) => void>();

  toChat(m: ToChat): void {
    for (const fn of [...this.chat]) queueMicrotask(() => fn(m));
  }
  toDesk(m: ToDesk): void {
    for (const fn of [...this.desk]) queueMicrotask(() => fn(m));
  }
  onChat(fn: (m: ToChat) => void): () => void {
    this.chat.add(fn);
    return () => void this.chat.delete(fn);
  }
  onDesk(fn: (m: ToDesk) => void): () => void {
    this.desk.add(fn);
    return () => void this.desk.delete(fn);
  }
}

const TO_CHAT = "umi:to-chat";
const TO_DESK = "umi:to-desk";

/** The two Tauri windows. Each event name has one listening window, so a broadcast is enough. */
export class TauriBus implements Bus {
  toChat(m: ToChat): void {
    void emit(TO_CHAT, m);
  }
  toDesk(m: ToDesk): void {
    void emit(TO_DESK, m);
  }
  onChat(fn: (m: ToChat) => void): () => void {
    return unlistenLater(listen<ToChat>(TO_CHAT, (e) => fn(e.payload)));
  }
  onDesk(fn: (m: ToDesk) => void): () => void {
    return unlistenLater(listen<ToDesk>(TO_DESK, (e) => fn(e.payload)));
  }
}

/** listen() resolves later; stopping before then must still stop it (React's StrictMode does that). */
function unlistenLater(pending: Promise<UnlistenFn>): () => void {
  let off: UnlistenFn | null = null;
  let stopped = false;
  void pending.then((u) => (stopped ? u() : (off = u)));
  return () => {
    stopped = true;
    off?.();
  };
}
