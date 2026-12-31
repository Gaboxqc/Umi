// Adapted from OpenAmika ui/live2d-engine.js (emotion banks, motion loops) (MIT, (c) 2026 MekaHime Inc.)
//
// What plays on her face for each emotion and state (docs/CONTRACTS.md section 1, "Banks"). The core's
// GET /avatar already filled the fallbacks, so every key is here; this file only rolls the dice.
import type { AvatarState, Emotion } from "../protocol";

export interface BankEntry {
  name: string;
  likelihood: number;                 // 0-100, an independent roll per entry
}
export interface Bank {
  emotes: BankEntry[];                // expressions (*.exp3.json)
  movements: BankEntry[];             // motions (*.motion3.json)
}
export type StateKey = "__idle__" | "__listening__" | "__thinking__" | "__sleeping__";
export type Banks = Record<Emotion | StateKey, Bank>;

/** GET /avatar (contract section 3). */
export type AvatarInfo =
  | {
      ok: true; name: string; model3_url: string; banks: Banks; motions: string[]; expressions: string[];
      config: {
        display_name?: string; scale?: number; mouth_open_param?: string; mouth_form_param?: string;
        credit?: string;                // the line the model's license asks for, shown under the chat (v0.14)
      };
    }
  | { ok: false; reason: string };

export const STATE_KEYS: Record<Exclude<AvatarState, "speaking">, StateKey> = {
  idle: "__idle__", listening: "__listening__", thinking: "__thinking__", sleeping: "__sleeping__",
};

const EMPTY: Bank = { emotes: [], movements: [] };

export function bankFor(banks: Partial<Banks>, key: string): Bank {
  return (banks as Record<string, Bank | undefined>)[key] ?? (key.startsWith("__") ? EMPTY : banks.neutral ?? EMPTY);
}

/** The expressions that win their roll this time (none: her face goes back to its default). */
export function rollEmotes(bank: Bank, rng: () => number = Math.random): string[] {
  return bank.emotes.filter((e) => rng() * 100 < e.likelihood).map((e) => e.name);
}

/** The next motion: each entry rolls; the one just played is skipped when there is another. When
 *  nothing wins its roll one is still picked, so she never freezes while talking. */
export function pickMotion(entries: BankEntry[], last: string | null, rng: () => number = Math.random): string | null {
  if (!entries.length) return null;
  const others = entries.filter((m) => m.name !== last || entries.length === 1);
  const won = others.filter((m) => rng() * 100 < m.likelihood);
  const from = won.length ? won : others;
  return from.length ? from[Math.floor(rng() * from.length)].name : null;
}
