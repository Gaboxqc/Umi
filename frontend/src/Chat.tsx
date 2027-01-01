// The chat (Stage E S3): status, subtitles, typing, mic, sleep, stop, memories, timers. Shown in its own window
// (ChatWindow below), or beside her in a plain browser. It only shows what her window sends and asks it to act.
import { useEffect, useRef, useState } from "react";
import { ACTION_EVENT, type ChatAction, type ChatSnap, LEVEL_EVENT, SNAP_EVENT } from "./lib/chatlink";
import { keyFrom, keyLabel } from "./lib/mutekey";
import type { AvatarState, Emotion } from "./lib/protocol";

const FACES: Record<Emotion, string> = {
  neutral: "🙂", happy: "😊", excited: "🤩", teasing: "😏", affectionate: "🥰",
  flustered: "😳", surprised: "😮", sad: "😢", worried: "😟", annoyed: "😤",
};
const STATE_LABEL: Record<AvatarState, string> = {
  idle: "here", listening: "listening…", thinking: "thinking…", speaking: "speaking", sleeping: "asleep",
};
const time = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

export function Chat(props: { snap: ChatSnap; level: number; act: (a: ChatAction) => void }) {
  const { snap, level, act } = props;
  const [draft, setDraft] = useState("");
  const [memOpen, setMemOpen] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);
  const lastLine = snap.lines[snap.lines.length - 1];

  useEffect(() => {
    void bottom.current?.scrollIntoView({ behavior: "smooth" });   // may return a Promise: not a cleanup
  }, [snap.lines.length, lastLine?.text]);

  function toggleMemories() {
    const open = !memOpen;
    setMemOpen(open);
    if (open) act({ kind: "memories" });
  }

  function send(e: React.FormEvent) {
    e.preventDefault();
    const text = draft.trim();
    if (!text) return;
    act({ kind: "text", text });
    setDraft("");
  }

  const run = snap.run;
  const paused = run?.state === "paused";
  const dot = snap.conn === "open" ? "bg-emerald-400" : snap.conn === "connecting" ? "bg-amber-400" : "bg-rose-500";

  return (
    <div className="relative flex h-full w-full flex-col overflow-hidden bg-slate-950 text-slate-100">
      <header className="flex flex-wrap items-center gap-2 border-b border-slate-800 px-3 py-2">
        <div className="flex-1">
          <div className="font-semibold">Umi</div>
          <div className="text-sm text-slate-400">
            {paused ? `asleep: ${run?.game ?? "a game"} is running` : STATE_LABEL[snap.state]}
          </div>
        </div>
        {snap.timers.map((t) => (
          <span key={t.id} className="rounded-full bg-slate-800 px-2 py-1 text-xs" title="timer">
            ⏰ {t.label} {time(t.due)}
          </span>
        ))}
        {run && run.state === "starting" ? (
          <span className="rounded-full bg-amber-900/60 px-2 py-1 text-xs" title={run.reason ?? "umi-run"}>
            starting…{run.reason ? ` (${run.reason})` : ""}
          </span>
        ) : null}
        {run && run.state === "failed" ? (
          <span className="max-w-xs truncate rounded-full bg-rose-900/60 px-2 py-1 text-xs" title={run.reason ?? ""}>
            failed: {run.reason}
          </span>
        ) : null}
        {snap.mutedUntil ? (
          <span className="flex items-center gap-2 rounded-full bg-rose-900/60 px-2 py-1 text-xs" title="mic muted">
            🎙️ muted until {time(snap.mutedUntil)}
            <button onClick={() => act({ kind: "unmute" })} className="rounded-full bg-rose-700 px-2 py-0.5 font-medium">
              Unmute
            </button>
          </span>
        ) : null}
        {snap.update ? (
          <span className="flex items-center gap-2 rounded-full bg-sky-900/60 px-2 py-1 text-xs" title="Umi closes, installs it and opens again">
            Umi {snap.update} is ready
            <button onClick={() => act({ kind: "update" })} className="rounded-full bg-sky-700 px-2 py-0.5 font-medium">
              Update now
            </button>
          </span>
        ) : null}
        <button onClick={toggleMemories} className="rounded-full bg-slate-800 px-3 py-1 text-sm" aria-pressed={memOpen}>
          Memories
        </button>
        <span className={`h-2.5 w-2.5 rounded-full ${dot}`} title={`core: ${snap.conn}`} />
      </header>
      <div className="relative flex min-h-0 flex-1 flex-col">
        {memOpen ? (
          <section className="max-h-64 overflow-y-auto border-b border-slate-800 bg-slate-900 px-4 py-3 text-sm">
            <div className="mb-2 text-slate-400">What Umi remembers about you</div>
            {snap.memories === null ? (
              <div className="text-slate-500">Loading…</div>
            ) : snap.memories.length === 0 ? (
              <div className="text-slate-500">Nothing yet.</div>
            ) : (
              <ul className="space-y-1">
                {snap.memories.map((m) => (
                  <li key={m.id} className="flex items-start gap-2">
                    <span className="flex-1">{m.fact}</span>
                    <span className="shrink-0 text-xs text-slate-500" title={`saved ${m.saved_at}`}>
                      {new Date(m.saved_at).toLocaleDateString()}
                    </span>
                    <button
                      onClick={() => act({ kind: "forget", id: m.id })}
                      className="shrink-0 rounded bg-slate-800 px-2 text-xs text-rose-300 hover:bg-rose-900/60"
                      title="Forget this"
                    >
                      Forget
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        ) : null}

        <main className="flex-1 space-y-2 overflow-y-auto px-4 py-3">
          {snap.lines.map((l) => (
            <div key={`${l.turnId}:${l.seq}`} className={l.who === "you" ? "text-right" : ""}>
              <span
                className={`inline-block max-w-[85%] rounded-2xl px-3 py-2 ${
                  l.who === "you" ? "bg-sky-700/60" : "bg-slate-800"
                } ${l.partial ? "italic opacity-70" : ""} ${l.stopped ? "opacity-50" : ""}`}
              >
                {l.who === "umi" && l.emotion ? <span className="mr-1">{FACES[l.emotion]}</span> : null}
                {l.text}
              </span>
            </div>
          ))}
          <div ref={bottom} />
        </main>
        {/* Notices float over the chat so the row never changes height. */}
        <div className="pointer-events-none absolute inset-x-0 bottom-0 space-y-2 px-4 pb-2">
          {snap.notice ? (
            <div className="pointer-events-auto rounded bg-rose-900/90 px-3 py-2 text-sm shadow" onClick={() => act({ kind: "dismiss" })}>
              {snap.notice}
            </div>
          ) : null}
          {snap.toast ? <div className="rounded bg-slate-800/95 px-3 py-2 text-sm text-slate-300 shadow">{snap.toast}</div> : null}
        </div>
      </div>
      <footer className="flex flex-wrap items-center gap-2 border-t border-slate-800 px-3 py-2">
        <button
          onClick={() => act({ kind: "mic" })}
          className={`rounded-full px-4 py-2 font-medium ${snap.micOn ? "bg-emerald-600" : "bg-slate-700"}`}
          aria-pressed={snap.micOn}
        >
          {snap.micOn ? "Mic on" : "Mic off"}
        </button>
        <button
          onClick={() => act({ kind: "sleep" })}
          className="rounded-full bg-slate-700 px-3 py-2 text-sm"
          title={snap.asleep ? "Wake her (or say “Umi”)" : "Put her to sleep: she listens only for her name"}
        >
          {snap.asleep ? "☀️ Wake" : "🌙 Sleep"}
        </button>
        <div className="h-2 w-16 overflow-hidden rounded bg-slate-800" title="mic level">
          <div className="h-full bg-emerald-400" style={{ width: `${Math.min(100, level * 400)}%` }} />
        </div>
        <form onSubmit={send} className="flex min-w-[8rem] flex-1 gap-2">
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Type to Umi…"
            className="min-w-0 flex-1 rounded-full bg-slate-800 px-4 py-2 outline-none focus:ring-2 focus:ring-sky-600"
          />
        </form>
        <button onClick={() => act({ kind: "stop" })} className="rounded-full bg-rose-600 px-4 py-2 font-medium">Stop</button>
        {snap.muteKey !== null ? <MuteKey muteKey={snap.muteKey} act={act} /> : null}
        {snap.credit ? <div className="w-full text-[10px] leading-tight text-slate-500">{snap.credit}</div> : null}
      </footer>
    </div>
  );
}

/** The key that turns her mic on or off from any window: click it, then press the new one. */
function MuteKey(props: { muteKey: string; act: (a: ChatAction) => void }) {
  const { muteKey, act } = props;
  const [choosing, setChoosing] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);

  function choose() {
    setChoosing(true);
    setRefused(null);
    act({ kind: "muteKey", key: null });            // or pressing the same key again would only switch her mic
  }
  function done(key: string) {
    setChoosing(false);
    act({ kind: "muteKey", key });
  }
  function pressed(e: React.KeyboardEvent) {
    if (!choosing) return;
    e.preventDefault();
    if (e.key === "Escape") return done(muteKey);
    if (e.key === "Delete" || e.key === "Backspace") return done("");
    const choice = keyFrom(e.nativeEvent);
    if (!choice) return;
    if ("refused" in choice) setRefused(choice.refused);
    else done(choice.key);
  }

  return (
    <div className="w-full text-xs text-slate-400">
      Mute key:{" "}
      <button onClick={choose} onKeyDown={pressed} onBlur={() => choosing && done(muteKey)}
              className={`rounded px-2 py-0.5 text-slate-200 ${choosing ? "bg-sky-700" : "bg-slate-800 hover:bg-slate-700"}`}
              title="Turns Umi's mic on or off from any window. Other apps still hear you. Click to change it.">
        {choosing ? "Press the new key…" : muteKey ? keyLabel(muteKey) : "none"}
      </button>
      {choosing ? <span className="ml-2">{refused ?? "Esc: keep it. Delete: no key. Nothing happens? Another app uses that key."}</span> : null}
    </div>
  );
}

/** The chat's own window: shows what her window sends, sends back what is pressed. Its place and size are its own,
 *  kept across starts. */
export function ChatWindow() {
  const [snap, setSnap] = useState<ChatSnap | null>(null);
  const [level, setLevel] = useState(0);

  useEffect(() => {
    let gone = false;
    const stops: (() => void)[] = [];
    let saveTimer: ReturnType<typeof setTimeout> | null = null;
    void (async () => {
      const { listen, emitTo } = await import("@tauri-apps/api/event");
      const { getCurrentWindow } = await import("@tauri-apps/api/window");
      const { CHAT_KEY, savePlace } = await import("./lib/desktop");
      const win = getCurrentWindow();
      stops.push(await listen<ChatSnap>(SNAP_EVENT, (e) => setSnap(e.payload)));
      stops.push(await listen<number>(LEVEL_EVENT, (e) => setLevel(e.payload)));
      const save = async () => {
        const scale = await win.scaleFactor();
        const pos = (await win.outerPosition()).toLogical(scale);
        const size = (await win.innerSize()).toLogical(scale);
        if (size.width > 0 && size.height > 0) savePlace(localStorage, { x: pos.x, y: pos.y, width: size.width, height: size.height }, CHAT_KEY);
      };
      const later = () => {
        if (saveTimer) clearTimeout(saveTimer);
        saveTimer = setTimeout(() => void save(), 500);
      };
      stops.push(await win.onMoved(later), await win.onResized(later));
      if (gone) stops.forEach((s) => s());
      else await emitTo("main", ACTION_EVENT, { kind: "hello" } satisfies ChatAction);
    })();
    return () => {
      gone = true;
      stops.forEach((s) => s());
      if (saveTimer) clearTimeout(saveTimer);
    };
  }, []);

  const act = (a: ChatAction) => void import("@tauri-apps/api/event").then(({ emitTo }) => emitTo("main", ACTION_EVENT, a));
  if (!snap) return <div className="flex h-screen items-center justify-center bg-slate-950 text-slate-500">Connecting to Umi…</div>;
  return (
    <div className="h-screen">
      <Chat snap={snap} level={level} act={act} />
    </div>
  );
}
