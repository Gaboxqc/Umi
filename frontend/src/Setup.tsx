// The first start on another PC: checks it, asks two questions, then shows the downloads (lib/setup.ts has the logic,
// src-tauri/src/setup.rs runs tools/installer/setup/setup.ps1 hidden). At the end the app starts again as Umi.
import { useEffect, useReducer, useRef, useState } from "react";
import { next, progress, type SetupEvent, type SetupState, START, STEPS } from "./lib/setup";

const call = (command: string, args?: Record<string, unknown>) =>
  import("@tauri-apps/api/core").then(({ invoke }) => invoke(command, args));
const open = (what: "mao" | "drivers" | "log") => void call("setup_open", { what });
const BYE_MS = 6000;                                    // long enough to read the last page

const TITLE: Record<SetupState["phase"], string> = {
  checking: "Checking this PC…",
  asking: "Hi! Two questions first",
  working: "Getting Umi ready",
  stopped: "The setup stopped",
  done: "Umi is ready",
};

export function Setup() {
  const [state, send] = useReducer((s: SetupState, e: SetupEvent) => next(s, e, performance.now()), START);
  const [newer, setNewer] = useState<string | null>(null);              // a newer Umi is downloaded (src-tauri/src/update.rs)
  const started = useRef(false);
  const title = state.phase === "working" && state.update ? "Getting Umi’s new parts" : TITLE[state.phase];

  function start(answers: { name?: string; face?: boolean } = {}) {
    call("setup_start", answers).catch((err: unknown) => {
      send({ t: "stop", text: `The setup didn’t start: ${String(err)}` });
      send({ t: "end", code: null });
    });
  }

  useEffect(() => {
    if (started.current) return;                        // StrictMode runs effects twice in development
    started.current = true;
    void import("@tauri-apps/api/event").then(async ({ listen }) => {
      await listen<SetupEvent>("setup", (e) => send(e.payload));
      await listen<string | null>("update-ready", (e) => setNewer(e.payload));
      start();
      const waiting = await call("update_ready");
      if (typeof waiting === "string") setNewer(waiting);
    });
  }, []);

  useEffect(() => {
    if (state.phase !== "done") return;
    const timer = setTimeout(() => void call("setup_finish"), BYE_MS);
    return () => clearTimeout(timer);
  }, [state.phase]);

  return (
    <div className="flex h-screen flex-col bg-slate-950 text-slate-100">
      <header className="flex items-center gap-4 px-8 pt-8 pb-5">
        <Logo />
        <h1 className="text-2xl font-semibold">{title}</h1>
      </header>
      <main className="min-h-0 flex-1 overflow-y-auto px-8 pb-6">
        {state.phase === "asking" ? <Questions state={state} onStart={start} /> : null}
        {state.phase === "checking" || state.phase === "working" ? <Working state={state} /> : null}
        {state.phase === "stopped" ? <Stopped state={state} newer={newer} onRetry={() => start()} /> : null}
        {state.phase === "done" ? (
          <p className="text-slate-300">
            She is starting now, and appears on your desktop in a few seconds. She needs 1 to 4 minutes to wake up, every
            time you open her.
          </p>
        ) : null}
      </main>
    </div>
  );
}

function Questions({ state, onStart }: { state: SetupState; onStart: (a: { name: string; face: boolean }) => void }) {
  const [name, setName] = useState(state.name);
  const [face, setFace] = useState<boolean | null>(null);
  const ready = name.trim() !== "" && face !== null;
  return (
    <form
      className="space-y-6"
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim() !== "" && face !== null) onStart({ name: name.trim(), face });
      }}
    >
      <label className="block">
        <span className="font-medium">What’s your name?</span>
        <input
          autoFocus
          value={name}
          maxLength={40}
          onChange={(e) => setName(e.target.value)}
          placeholder="Umi will call you this"
          className="mt-2 block w-full rounded-lg border border-slate-700 bg-slate-900 px-4 py-2.5 outline-none placeholder:text-slate-500 focus:border-violet-400"
        />
      </label>
      <fieldset>
        <legend className="font-medium">Which face should she have?</legend>
        <p className="mt-1 text-sm text-slate-400">Her own face is still being drawn.</p>
        <div className="mt-3 space-y-2">
          <Choice checked={face === true} onChange={() => setFace(true)} title="Mao, an example character by Live2D Inc.">
            By choosing her you accept{" "}
            <button type="button" onClick={() => open("mao")} className="text-violet-300 underline underline-offset-2 hover:text-violet-200">
              Live2D’s terms
            </button>
            .
          </Choice>
          <Choice checked={face === false} onChange={() => setFace(false)} title="An emoji">
            Umi works the same.
          </Choice>
        </div>
      </fieldset>
      <Pc state={state} />
      <div>
        <button
          type="submit"
          disabled={!ready}
          className="rounded-lg bg-violet-500 px-6 py-2.5 font-medium text-white hover:bg-violet-400 disabled:bg-slate-800 disabled:text-slate-500"
        >
          Download and set up
        </button>
        <p className="mt-3 text-sm text-slate-400">
          It downloads 12 to 15 GB: from 20 minutes to a few hours, depending on your internet.
        </p>
      </div>
    </form>
  );
}

function Choice(props: { checked: boolean; onChange: () => void; title: string; children: React.ReactNode }) {
  return (
    <label className={`flex cursor-pointer gap-3 rounded-lg border px-4 py-3 ${props.checked ? "border-violet-400 bg-violet-500/10" : "border-slate-700 hover:border-slate-500"}`}>
      <input type="radio" name="face" checked={props.checked} onChange={props.onChange} className="mt-1 accent-violet-400" />
      <span>
        <span className="block">{props.title}</span>
        <span className="block text-sm text-slate-400">{props.children}</span>
      </span>
    </label>
  );
}

function Pc({ state }: { state: SetupState }) {
  if (!state.pc) return null;
  return (
    <div className="space-y-1 text-sm text-slate-400">
      <p>
        Your PC can run her: {state.pc.card}, {state.pc.ram} GB of memory, {Math.floor(state.pc.free)} GB free on {state.pc.drive}
      </p>
      {state.notes.map((note) => <p key={note} className="text-amber-200">{note}</p>)}
    </div>
  );
}

function Working({ state }: { state: SetupState }) {
  const part = state.bytes ? state.bytes.done / state.bytes.total : null;
  return (
    <div className="space-y-6">
      <ol className="space-y-3">
        {STEPS.map((step) => {
          const now = step.n === state.step;
          const over = step.n < state.step;
          return (
            <li key={step.n} aria-current={now ? "step" : undefined}>
              <div className={`flex items-center gap-3 ${now ? "font-medium" : over ? "text-slate-300" : "text-slate-500"}`}>
                <Mark over={over} now={now} />
                {step.text}
              </div>
              {now ? (
                <div className="mt-2 ml-9 space-y-2">
                  <div
                    role="progressbar"
                    aria-label={step.text}
                    aria-valuenow={part === null ? undefined : Math.round(part * 100)}
                    className="h-2 overflow-hidden rounded-full bg-slate-800"
                  >
                    {part === null ? (
                      <div className="setup-busy h-full w-1/3 rounded-full bg-violet-400" />
                    ) : (
                      <div className="h-full rounded-full bg-violet-400 transition-[width] duration-500" style={{ width: `${part * 100}%` }} />
                    )}
                  </div>
                  <p className="min-h-10 text-sm text-slate-400 tabular-nums">
                    {state.bytes ? <>{progress(state)}<br />Now: {state.bytes.what}</> : state.busy ? `${state.busy}…` : "Working…"}
                  </p>
                </div>
              ) : null}
            </li>
          );
        })}
      </ol>
      {state.phase === "working" ? (
        <p className="text-sm text-slate-400">
          You can leave it alone. If you close this window it stops, and opening Umi again goes on from there.
        </p>
      ) : null}
      <div className="space-y-1">
        {state.notes.map((note) => <p key={note} className="text-sm text-amber-200">{note}</p>)}
      </div>
      <Details log={state.log} />
    </div>
  );
}

function Stopped({ state, newer, onRetry }: { state: SetupState; newer: string | null; onRetry: () => void }) {
  return (
    <div className="space-y-6">
      <p className="rounded-lg border border-amber-400/40 bg-amber-400/10 px-4 py-3 text-amber-100">{state.why}</p>
      <div className="flex flex-wrap gap-3">
        <button onClick={onRetry} className="rounded-lg bg-violet-500 px-6 py-2.5 font-medium text-white hover:bg-violet-400">
          Try again
        </button>
        {state.why.includes("nvidia.com/drivers") ? (
          <button onClick={() => open("drivers")} className="rounded-lg bg-slate-800 px-4 py-2.5 hover:bg-slate-700">Get the NVIDIA driver</button>
        ) : null}
        <button onClick={() => open("log")} className="rounded-lg bg-slate-800 px-4 py-2.5 hover:bg-slate-700">Open the log</button>
      </div>
      {newer ? (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-700 px-4 py-3">
          <span className="min-w-0 flex-1 text-sm text-slate-300">Umi {newer} is out, and may fix this. She closes, installs it and opens again.</span>
          <button onClick={() => void call("update_now")} className="rounded-lg bg-slate-800 px-4 py-2 hover:bg-slate-700">Update Umi</button>
        </div>
      ) : null}
      <p className="text-sm text-slate-400">
        What is already downloaded is kept. If it stops at the same place, send the log to whoever gave you Umi.
      </p>
      <Details log={state.log} />
    </div>
  );
}

function Details({ log }: { log: string[] }) {
  const end = useRef<HTMLPreElement>(null);
  useEffect(() => {
    if (end.current) end.current.scrollTop = end.current.scrollHeight;
  }, [log]);
  if (log.length === 0) return null;
  return (
    <details className="text-sm text-slate-400">
      <summary className="cursor-pointer hover:text-slate-200">Details</summary>
      <pre ref={end} className="mt-2 max-h-40 overflow-auto rounded-lg bg-slate-900 p-3 text-xs whitespace-pre-wrap">{log.join("\n")}</pre>
    </details>
  );
}

function Mark({ over, now }: { over: boolean; now: boolean }) {
  if (over) {
    return (
      <svg viewBox="0 0 24 24" className="size-6 text-violet-400" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-label="done">
        <path d="M5 12.5l4.5 4.5L19 7.5" />
      </svg>
    );
  }
  return (
    <span className="flex size-6 items-center justify-center" aria-hidden>
      <span className={`size-2.5 rounded-full ${now ? "animate-pulse bg-violet-400" : "bg-slate-700"}`} />
    </span>
  );
}

/** Her logo, as in tools/installer/icon.svg. */
function Logo() {
  return (
    <svg viewBox="0 0 1024 1024" className="size-12 shrink-0" aria-hidden>
      <rect width="1024" height="1024" rx="220" fill="#15122B" />
      <g transform="translate(279 97) scale(0.697)">
        <path d="M309.378 234.678L576.72 35.0002L35.002 851.228L633.002 364.294L35.002 1156" fill="none" strokeWidth="84" strokeLinecap="round" strokeLinejoin="round" stroke="#A98BFF" />
      </g>
    </svg>
  );
}
