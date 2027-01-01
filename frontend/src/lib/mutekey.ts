// The mute key: a key that works while any window is in front and turns Umi's mic on or off, the same as the mic
// button. Other apps keep the microphone; the spoken "mute my mic" is the one that mutes it in Windows for all of them.
// The shell registers the key with Windows (set_mute_key in src-tauri/src/lib.rs). This file is plain logic so vitest
// can check it.

export const MUTE_KEY = "umi.muteKey";                  // in localStorage; "" = no key
export const DEFAULT_KEY = "Control+Alt+KeyM";          // not Ctrl+Shift+M: Discord and Teams mute with it

export type KeyPress = Pick<KeyboardEvent, "keyCode" | "ctrlKey" | "altKey" | "shiftKey" | "metaKey">;
export type Choice = { key: string } | { refused: string } | null;   // null: only Ctrl, Alt or Shift so far

export const ALLOW_MIC = "🎙️ Umi needs your microphone: click Allow";     // the first time, before Windows' answer
const HELP = "Use Ctrl or Alt with a letter or number, or an F key";

/** What he pressed, as the shell's name for it ("Control+Alt+KeyM"), or why it can't be the key. */
export function keyFrom(e: KeyPress): Choice {
  // keyCode is Windows' own key code, the one it registers: a letter by what it types, not by where it sits, and
  // there also for keys sent by a program (a macro pad), which can come without a code.
  const n = e.keyCode;
  if (n >= 16 && n <= 18) return null;                  // Shift, Ctrl, Alt
  const typed = (n >= 65 && n <= 90 && `Key${String.fromCharCode(n)}`) || (n >= 48 && n <= 57 && `Digit${n - 48}`);
  const key = typed || (n >= 112 && n <= 135 && `F${n - 111}`) || (n === 19 && "Pause") || (n === 145 && "ScrollLock");
  if (e.metaKey || !key) return { refused: HELP };
  if (typed && !e.ctrlKey && !e.altKey) return { refused: `${HELP}: alone, you couldn't type it anymore` };
  if (key === "F12") return { refused: "Windows keeps F12 for itself" };
  if (key === "F4" && e.altKey) return { refused: "Alt+F4 closes windows" };
  return { key: [e.ctrlKey && "Control", e.altKey && "Alt", e.shiftKey && "Shift", key].filter(Boolean).join("+") };
}

/** "Control+Alt+KeyM" → "Ctrl+Alt+M" */
export function keyLabel(key: string): string {
  return key.replace("Control", "Ctrl").replace(/(Key|Digit)(?=.$)/, "").replace("ScrollLock", "Scroll Lock");
}

export function loadMuteKey(storage: Pick<Storage, "getItem">): string {
  return storage.getItem(MUTE_KEY) ?? DEFAULT_KEY;
}

/** What her bubble says after the key, since the window in front is another one. */
export function micNote(on: boolean, asleep: boolean, mutedUntil: Date | null): string {
  if (!on) return "🔇 Umi can't hear you";
  if (mutedUntil) {
    const at = mutedUntil.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    return `🎙️ Umi's mic is on, but your mic is muted in Windows until ${at}`;
  }
  return asleep ? "🎙️ Umi is asleep, listening for her name" : "🎙️ Umi is listening";
}
