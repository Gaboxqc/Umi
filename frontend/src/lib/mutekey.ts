// The mute key: a key that works while any window is in front and turns Umi's mic on or off, the same as the mic
// button. Other apps keep the microphone; the spoken "mute my mic" is the one that mutes it in Windows for all of them.
// The shell registers the key with Windows (set_mute_key in src-tauri/src/lib.rs). This file is plain logic so vitest
// can check it.

export const MUTE_KEY = "umi.muteKey";                  // in localStorage; "" = no key
export const DEFAULT_KEY = "Control+Alt+KeyM";          // not Ctrl+Shift+M: Discord and Teams mute with it

export type KeyPress = Pick<KeyboardEvent, "code" | "keyCode" | "ctrlKey" | "altKey" | "shiftKey" | "metaKey">;
export type Choice = { key: string } | { refused: string } | null;   // null: only Ctrl, Alt or Shift so far

const MODIFIERS = /^(Control|Alt|Shift)(Left|Right)$/;
const WORKS_ALONE = /^(F([1-9]|1[0-9]|2[0-4])|Pause|ScrollLock)$/;
const HELP = "Use Ctrl or Alt with a letter or number, or an F key";

/** What he pressed, as the shell's name for it ("Control+Alt+KeyM"), or why it can't be the key. */
export function keyFrom(e: KeyPress): Choice {
  if (MODIFIERS.test(e.code)) return null;
  // Letters and numbers by what the keyboard says they are, not by where they sit (keyCode is Windows' own key code)
  const typed = (e.keyCode >= 65 && e.keyCode <= 90 && `Key${String.fromCharCode(e.keyCode)}`)
    || (e.keyCode >= 48 && e.keyCode <= 57 && `Digit${e.keyCode - 48}`);
  const key = typed || e.code;
  if (e.metaKey || !(typed || WORKS_ALONE.test(key))) return { refused: HELP };
  if (typed && !e.ctrlKey && !e.altKey) return { refused: `${HELP}: alone, you couldn't type it anymore` };
  if (key === "F12") return { refused: "Windows keeps F12 for itself" };
  if (key === "F4" && e.altKey) return { refused: "Alt+F4 closes windows" };
  if ((key === "Pause" || key === "ScrollLock") && e.ctrlKey) return { refused: "Windows reads Ctrl with that key as Break" };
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
