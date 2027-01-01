// Stage E (S3, after Gabox's 2026-12-31 bugs): the chat is its own window, moved and sized apart from her.
// Her window keeps the core connection, the mic and her voice; it sends the chat what to show (ChatSnap) and the
// chat sends back what was pressed or typed (ChatAction), as Tauri events between the two windows. One /ws session.
import type { AvatarState, Emotion, MemoryItem, RunStatus } from "./protocol";
import type { ConnectionState } from "./core";

export interface Line {
  who: "you" | "umi";
  turnId: string;
  seq: number;
  text: string;
  partial?: boolean;
  emotion?: Emotion;
  stopped?: boolean;
}

export interface ChatSnap {
  conn: ConnectionState;
  state: AvatarState;
  lines: Line[];
  micOn: boolean;
  asleep: boolean;
  notice: string | null;
  toast: string | null;
  memories: MemoryItem[] | null;
  timers: { id: string; label: string; due: string }[];   // ISO 8601
  mutedUntil: string | null;                               // ISO 8601
  run: RunStatus | null;
  credit: string | null;
  muteKey: string | null;                  // the shell's name for it (lib/mutekey.ts), "" = none, null = not in the app
  update: string | null;                                   // the version that is downloaded and waiting
}

export type ChatAction =
  | { kind: "hello" }                       // the chat window (re)loaded: send it everything
  | { kind: "mic" }
  | { kind: "sleep" }
  | { kind: "stop" }
  | { kind: "text"; text: string }
  | { kind: "memories" }
  | { kind: "forget"; id: number }
  | { kind: "unmute" }
  | { kind: "muteKey"; key: string | null } // use this key ("" = none); null: let go of it while he chooses
  | { kind: "update" }                      // install the waiting version now
  | { kind: "dismiss" };                    // the notice was clicked away

export const SNAP_EVENT = "chat-snap";
export const LEVEL_EVENT = "chat-level";    // her voice or the mic, 0 to 1, 10 times a second, apart from the rest
export const ACTION_EVENT = "chat-action";
export const LINES_KEPT = 200;              // the chat shows her last 200 lines
