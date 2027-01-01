// The setup's window on another PC's first start: what it knows, from the events of setup.ps1 and its Python steps
// (tools/installer/setup, through src-tauri/src/setup.rs). Plain logic, so vitest can check it.

export type SetupEvent =
  | { t: "hello"; update: boolean }                                        // it started; update: she was here before
  | { t: "step"; n: number }
  | { t: "pc"; card: string; version: string; free: number; drive: string; ram: number }
  | { t: "note"; text: string }                                            // worth knowing, not a problem
  | { t: "ask"; name: string }                                             // it ends here and waits for the answers
  | { t: "bytes"; done: number; total: number; what: string }
  | { t: "busy"; text: string }                                            // working, with no way to say how much is left
  | { t: "why"; text: string }                                             // a clearer reason than the "stop" after it
  | { t: "stop"; text: string }
  | { t: "done" }
  | { t: "log"; text: string }
  | { t: "end"; code: number | null };                                     // from setup.rs: the program is over

export interface SetupState {
  phase: "checking" | "asking" | "working" | "stopped" | "done";
  update: boolean;
  step: number;
  pc: { card: string; version: string; free: number; drive: string; ram: number } | null;
  notes: string[];
  name: string;
  busy: string;
  bytes: { done: number; total: number; what: string } | null;
  samples: { at: number; done: number }[];                                 // the last seconds, for the speed
  since: { at: number; done: number; total: number } | null;               // where this download began, for the time left
  asked: boolean;
  why: string;
  log: string[];
}

export const START: SetupState = {
  phase: "checking", update: false, step: 0, pc: null, notes: [], name: "", busy: "", bytes: null, samples: [],
  since: null, asked: false, why: "", log: [],
};

/** What the page lists. Step 2, the questions, is a page of its own. */
export const STEPS: { n: number; text: string }[] = [
  { n: 1, text: "Check this PC" },
  { n: 3, text: "Python and Windows libraries" },
  { n: 4, text: "Her libraries" },
  { n: 5, text: "Her brain, voice, hearing and memory" },
  { n: 6, text: "Try that it all works" },
];

const WINDOW_MS = 20_000;
const LOG_LINES = 200;

export function next(state: SetupState, e: SetupEvent, at: number): SetupState {
  switch (e.t) {
    case "hello":
      return { ...START, update: e.update, name: state.name, log: state.log };
    case "step":
      return { ...state, step: e.n, phase: e.n > 2 ? "working" : state.phase, busy: "", bytes: null, samples: [], since: null };
    case "pc":
      return { ...state, pc: { card: e.card, version: e.version, free: e.free, drive: e.drive, ram: e.ram } };
    case "note":
      return { ...state, notes: [...state.notes, e.text] };
    case "ask":
      return { ...state, asked: true, name: e.name || state.name };
    case "bytes": {
      const same = state.bytes?.total === e.total && e.done >= state.bytes.done;
      // A "busy" in between doesn't end the download: her libraries come from curl first, then from pip.
      const since = state.since?.total === e.total && e.done >= state.since.done ? state.since : { at, done: e.done, total: e.total };
      const samples = [...(same ? state.samples : []), { at, done: e.done }].filter((s) => at - s.at <= WINDOW_MS);
      return { ...state, bytes: { done: e.done, total: e.total, what: e.what }, samples, since, busy: "" };
    }
    case "busy":
      return { ...state, busy: e.text, bytes: null, samples: [] };
    case "why":
    case "stop":
      return { ...state, why: state.why || e.text };
    case "done":
      return { ...state, phase: "done" };
    case "log":
      return { ...state, log: [...state.log, e.text].slice(-LOG_LINES) };
    case "end":
      if (state.phase === "done") return state;
      if (state.asked && e.code === 0) return { ...state, phase: "asking" };
      return { ...state, phase: "stopped", why: state.why || "The setup closed before it was done." };
  }
}

type Sample = SetupState["samples"][number];

/** Bytes per second between two moments, or null when there is too little to tell. */
export function speed(first: Sample | null | undefined, last: Sample | undefined): number | null {
  if (!first || !last || last.at - first.at < 3000 || last.done <= first.done) return null;
  return ((last.done - first.done) * 1000) / (last.at - first.at);
}

export function size(bytes: number): string {
  return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.round(bytes / 1e6)} MB`;
}

export function timeLeft(seconds: number): string {
  if (seconds < 60) return "less than a minute left";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `about ${minutes} min left`;
  const hours = Math.floor(minutes / 60);
  return `about ${hours} h ${Math.round((minutes % 60) / 5) * 5} min left`.replace(" 0 min", "").replace(/(\d+) h 60 min/, (_, h) => `${Number(h) + 1} h`);
}

/** "2.3 of 6.4 GB · 18 MB/s · about 4 min left" */
export function progress(state: SetupState): string {
  if (!state.bytes) return "";
  const { done, total } = state.bytes;
  const last = state.samples[state.samples.length - 1];
  const now = speed(state.samples[0], last);
  // The time comes from the whole download. In a row of tiny files, much slower than the rest, nothing is said: either
  // speed would be wrong, by hours or by minutes.
  // And it waits for the first 2%: before that there is nothing to tell it from.
  const { since } = state;
  const average = since && done - since.done >= 0.02 * (total - since.done) ? speed(since, last) : null;
  const parts = [`${size(done)} of ${size(total)}`];
  if (now) parts.push(`${(now / 1e6).toFixed(now >= 1e7 ? 0 : now >= 1e6 ? 1 : 2)} MB/s`);
  if (now && average && now >= average / 3) parts.push(timeLeft((total - done) / average));
  return parts.join(" · ");
}
