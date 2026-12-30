// Messages of docs/CONTRACTS.md section 3 (contract v0.14). Keep in step with the contract.

export const CONTRACT = "0.14";
export const MIC_RATE = 16000;            // mic frames: PCM16 mono 16 kHz
export const FRAME_SAMPLES = 320;         // 20 ms = 640 bytes

export type Emotion =
  | "neutral" | "happy" | "excited" | "teasing" | "affectionate"
  | "flustered" | "surprised" | "sad" | "worried" | "annoyed";
export type AvatarState = "idle" | "listening" | "thinking" | "speaking" | "sleeping";
export type TurnStatus = "done" | "cancelled" | "interrupted" | "error";

export interface MemoryItem {
  id: number;
  fact: string;
  saved_at: string;                     // ISO 8601
  last_used_at: string | null;
}

export type CoreMessage =
  | { type: "state"; state: AvatarState; emotion: Emotion }
  | { type: "transcript.partial"; turn_id: string; text: string }
  | { type: "transcript.final"; turn_id: string; text: string; lang: string }
  | { type: "turn.begin"; turn_id: string; source: "voice" | "text" | "proactive" }
  | { type: "reply.segment"; turn_id: string; seq: number; emotion: Emotion; text: string }
  | {
      type: "audio.chunk"; turn_id: string; seq: number; index: number; emotion: Emotion; mime: string;
      audio_b64: string; duration_ms: number; last: boolean; pause_after_ms: number;
    }
  | { type: "turn.end"; turn_id: string; status: TurnStatus }
  | { type: "memory.saved"; id: number; fact: string; updated: boolean }
  | { type: "memory.items"; facts: MemoryItem[] }
  | { type: "memory.forgotten"; id: number; fact: string }
  | { type: "timer.set"; id: string; label: string; due_at: string }
  | { type: "timer.fired"; id: string; label: string }
  | { type: "mic.muted"; until: string }
  | { type: "mic.unmuted" }
  | { type: "mode.changed"; mode: "normal" | "sleep"; reason: string }
  | { type: "error"; code: string; message: string; turn_id?: string }
  | { type: "pong" };

export type ClientMessage =
  | { type: "hello"; client: "main" | "pet"; contract: string }
  | { type: "mic.set"; on: boolean }
  | { type: "user.text"; turn_id: string; text: string }
  | { type: "playback.started"; turn_id: string; seq: number }
  | { type: "playback.finished"; turn_id: string; seq: number }
  | { type: "playback.stopped"; turn_id: string; seq: number; last_words: string }
  | { type: "interrupt" }
  | { type: "mode.set"; mode: "normal" | "gaming" | "sleep" }
  | { type: "memory.list" }
  | { type: "memory.forget"; id: number }
  | { type: "mic.unmute" }
  | { type: "ping" };

/** umi-run's GET /status (T6). */
export interface RunStatus {
  state: "starting" | "running" | "paused" | "failed";
  reason: string | null;
  game: string | null;
}

export type AudioChunk = Extract<CoreMessage, { type: "audio.chunk" }>;

/** The last 4-10 words she was saying, from the share of the sentence that was heard (rule 5). */
export function lastWords(text: string, heardFraction: number): string {
  const words = text.split(/\s+/).filter(Boolean);
  if (!words.length) return "";
  const upTo = Math.max(1, Math.min(words.length, Math.round(words.length * heardFraction)));
  return words.slice(Math.max(0, upTo - 8), upTo).join(" ");
}
