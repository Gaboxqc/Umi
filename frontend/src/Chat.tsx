// The chat window (Stage E1): the conversation as subtitles, typing, mic on/off, stop, her memories
// (Stage C) and her timers. It opens when you click her and hides when closed; the core connection,
// the mic and her voice live in her window, and everything goes through it (lib/bus.ts).
import { useEffect, useRef, useState } from "react";
import type { Bus } from "./lib/bus";
import type { ConnectionState } from "./lib/core";
import { hideOnClose } from "./lib/deskWindow";
import { IN_TAURI } from "./lib/env";
import type { AvatarState, CoreMessage, Emotion, MemoryItem } from "./lib/protocol";

const FACES: Record<Emotion, string> = {
  neutral: "🙂", happy: "😊", excited: "🤩", teasing: "😏", affectionate: "🥰",
  flustered: "😳", surprised: "😮", sad: "😢", worried: "😟", annoyed: "😤",
};
const STATE_LABEL: Record<AvatarState, string> = {
  idle: "here", listening: "listening…", thinking: "thinking…", speaking: "speaking", sleeping: "asleep",
};

interface Line {
  who: "you" | "umi";
  turnId: string;
  seq: number;
  text: string;
  partial?: boolean;
  emotion?: Emotion;
  stopped?: boolean;
}

/** ``window``: the chat is its own Tauri window (its close button hides it). */
export function Chat(props: { bus: Bus; window: boolean }) {
  const { bus } = props;
  const [conn, setConn] = useState<ConnectionState>("connecting");
  const [herState, setHerState] = useState<AvatarState>("idle");
  const [lines, setLines] = useState<Line[]>([]);
  const [micOn, setMicOn] = useState(false);
  const [level, setLevel] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [memOpen, setMemOpen] = useState(false);
  const [memories, setMemories] = useState<MemoryItem[] | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [timers, setTimers] = useState<{ id: string; label: string; due: Date }[]>([]);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onCore = (m: CoreMessage) => {
      switch (m.type) {
        case "state":
          setHerState(m.state);
          break;
        case "transcript.partial":
        case "transcript.final":
          setLines((ls) => upsert(ls, { who: "you", turnId: "you:" + m.turn_id, seq: 0, text: m.text,
                                        partial: m.type === "transcript.partial" }, true));
          break;
        case "reply.segment":
          setLines((ls) => upsert(ls, { who: "umi", turnId: m.turn_id, seq: m.seq, text: m.text, emotion: m.emotion }));
          break;
        case "turn.end":
          if (m.status === "cancelled") {
            setLines((ls) => ls.filter((l) => l.turnId !== m.turn_id && l.turnId !== "you:" + m.turn_id));
          } else if (m.status === "interrupted") {
            setLines((ls) => ls.map((l) => (l.turnId === m.turn_id ? { ...l, stopped: true } : l)));
          }
          break;
        case "memory.items":
          setMemories(m.facts);
          break;
        case "memory.saved":
          setToast(`${m.updated ? "Updated" : "Remembered"}: ${m.fact}`);
          setMemories((ms) => {
            if (!ms) return ms;
            const item = { id: m.id, fact: m.fact, saved_at: new Date().toISOString(), last_used_at: null };
            const old = ms.find((x) => x.id === m.id);
            return old ? ms.map((x) => (x.id === m.id ? { ...x, fact: m.fact } : x)) : [item, ...ms];
          });
          break;
        case "memory.forgotten":
          setToast(`Forgotten: ${m.fact}`);
          setMemories((ms) => ms && ms.filter((x) => x.id !== m.id));
          break;
        case "timer.set":
          setTimers((ts) => [...ts, { id: m.id, label: m.label, due: new Date(m.due_at) }]);
          break;
        case "timer.fired":
          setTimers((ts) => ts.filter((t) => t.id !== m.id));
          setToast(`⏰ ${m.label}`);
          break;
        case "error":
          setNotice(`${m.code}: ${m.message}`);
          break;
      }
    };
    const off = bus.onChat((m) => {
      switch (m.kind) {
        case "core":
          onCore(m.msg);
          break;
        case "status":
          setConn(m.conn);
          setMicOn(m.mic);
          break;
        case "level":
          setLevel(m.level);
          break;
        case "notice":
          setNotice(m.text);
          break;
      }
    });
    bus.toDesk({ kind: "hello" });
    return off;
  }, [bus]);

  useEffect(() => (props.window && IN_TAURI ? hideOnClose() : undefined), [props.window]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 5000);
    return () => clearTimeout(t);
  }, [toast]);

  useEffect(() => {
    void bottom.current?.scrollIntoView({ behavior: "smooth" });   // may return a Promise: not a cleanup
  }, [lines]);

  function toggleMemories() {
    const open = !memOpen;
    setMemOpen(open);
    if (open) bus.toDesk({ kind: "send", msg: { type: "memory.list" } });
  }

  function forget(id: number) {
    bus.toDesk({ kind: "send", msg: { type: "memory.forget", id } });
  }

  function sendText(e: React.FormEvent) {
    e.preventDefault();
    const text = draft.trim();
    if (!text) return;
    const turnId = crypto.randomUUID();
    bus.toDesk({ kind: "send", msg: { type: "user.text", turn_id: turnId, text } });
    setLines((ls) => [...ls, { who: "you", turnId: "you:" + turnId, seq: 0, text }]);
    setDraft("");
  }

  const dot = conn === "open" ? "bg-emerald-400" : conn === "connecting" ? "bg-amber-400" : "bg-rose-500";

  return (
    <div className="relative flex h-full min-w-0 flex-1 flex-col bg-slate-950 text-slate-100">
      <header className="flex items-center gap-3 border-b border-slate-800 px-4 py-3">
        <div className="flex-1">
          <div className="font-semibold">Umi</div>
          <div className="text-sm text-slate-400">{STATE_LABEL[herState]}</div>
        </div>
        {timers.map((t) => (
          <span key={t.id} className="rounded-full bg-slate-800 px-2 py-1 text-xs" title="timer">
            ⏰ {t.label} {t.due.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
          </span>
        ))}
        <button onClick={toggleMemories} className="rounded-full bg-slate-800 px-3 py-1 text-sm" aria-pressed={memOpen}>
          Memories
        </button>
        <span className={`h-2.5 w-2.5 rounded-full ${dot}`} title={`core: ${conn}`} />
      </header>

      {memOpen ? (
        <section className="max-h-64 overflow-y-auto border-b border-slate-800 bg-slate-900 px-4 py-3 text-sm">
          <div className="mb-2 text-slate-400">What Umi remembers about you</div>
          {memories === null ? (
            <div className="text-slate-500">Loading…</div>
          ) : memories.length === 0 ? (
            <div className="text-slate-500">Nothing yet.</div>
          ) : (
            <ul className="space-y-1">
              {memories.map((m) => (
                <li key={m.id} className="flex items-start gap-2">
                  <span className="flex-1">{m.fact}</span>
                  <span className="shrink-0 text-xs text-slate-500" title={`saved ${m.saved_at}`}>
                    {new Date(m.saved_at).toLocaleDateString()}
                  </span>
                  <button
                    onClick={() => forget(m.id)}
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

      <main className="min-h-0 flex-1 space-y-2 overflow-y-auto px-4 py-3">
        {lines.map((l) => (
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

      {/* Notices float over the conversation so nothing changes height. */}
      <div className="pointer-events-none absolute inset-x-0 bottom-16 space-y-2 px-4 pb-2">
        {notice ? (
          <div className="pointer-events-auto rounded bg-rose-900/90 px-3 py-2 text-sm shadow" onClick={() => setNotice(null)}>
            {notice}
          </div>
        ) : null}
        {toast ? <div className="rounded bg-slate-800/95 px-3 py-2 text-sm text-slate-300 shadow">{toast}</div> : null}
      </div>

      <footer className="flex items-center gap-2 border-t border-slate-800 px-4 py-3">
        <button
          onClick={() => bus.toDesk({ kind: "mic", on: !micOn })}
          className={`rounded-full px-4 py-2 font-medium ${micOn ? "bg-emerald-600" : "bg-slate-700"}`}
          aria-pressed={micOn}
        >
          {micOn ? "Mic on" : "Mic off"}
        </button>
        <div className="h-2 w-16 overflow-hidden rounded bg-slate-800" title="mic level">
          <div className="h-full bg-emerald-400" style={{ width: `${Math.min(100, level * 400)}%` }} />
        </div>
        <form onSubmit={sendText} className="flex flex-1 gap-2">
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Type to Umi…"
            className="min-w-0 flex-1 rounded-full bg-slate-800 px-4 py-2 outline-none focus:ring-2 focus:ring-sky-600"
          />
        </form>
        <button onClick={() => bus.toDesk({ kind: "stop" })} className="rounded-full bg-rose-600 px-4 py-2 font-medium">
          Stop
        </button>
      </footer>
    </div>
  );
}

function upsert(lines: Line[], line: Line, replaceAll = false): Line[] {
  const i = lines.findIndex((l) => l.turnId === line.turnId && (replaceAll || l.seq === line.seq));
  if (i < 0) return [...lines, line];
  const next = lines.slice();
  next[i] = line;
  return next;
}
