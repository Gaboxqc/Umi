// Umi's desktop window (task B6): talk to her, see subtitles, hear her, stop her.
// Stage C: her memories in a panel (list, delete) and her timers (contract sections 7 and 8).
// Stage D: her Live2D face, its emotion set as each sentence's audio starts (contract section 1).
import { useEffect, useMemo, useRef, useState } from "react";
import { Avatar, type AvatarHandle } from "./Avatar";
import { CoreConnection, type ConnectionState } from "./lib/core";
import { Mic } from "./lib/mic";
import { VoicePlayer, WebAudioOut } from "./lib/player";
import type { AvatarState, CoreMessage, Emotion, MemoryItem, RunStatus } from "./lib/protocol";

const CORE_URL = (import.meta.env.VITE_CORE_URL as string | undefined) ?? "ws://127.0.0.1:8765/ws";
const IN_TAURI = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
const HTTP_BASE = CORE_URL.replace(/^ws/, "http").replace(/\/ws\/?$/, "");
const RUN_STATUS_URL = (import.meta.env.VITE_RUN_STATUS_URL as string | undefined) ?? "http://127.0.0.1:8766/status";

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

export default function App() {
  const [conn, setConn] = useState<ConnectionState>("connecting");
  const [avatar, setAvatar] = useState<{ state: AvatarState; emotion: Emotion }>({ state: "idle", emotion: "neutral" });
  const [lines, setLines] = useState<Line[]>([]);
  const [micOn, setMicOn] = useState(false);
  // Stage E (S0): asleep she hears only her name; the mic stays on (contract v0.13)
  const [asleep, setAsleep] = useState(false);
  const [level, setLevel] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [spike, setSpike] = useState<string | null>(null);
  const [memOpen, setMemOpen] = useState(false);
  const [memories, setMemories] = useState<MemoryItem[] | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [timers, setTimers] = useState<{ id: string; label: string; due: Date }[]>([]);
  const [mutedUntil, setMutedUntil] = useState<Date | null>(null);    // T5: Windows' mic is muted until then
  const [run, setRun] = useState<RunStatus | null>(null);             // T6: umi-run's state; null = not running under it

  useEffect(() => {
    let alive = true;
    const poll = async () => {
      try {
        const r = await fetch(RUN_STATUS_URL);
        if (alive) setRun(r.ok ? ((await r.json()) as RunStatus) : null);
      } catch {
        if (alive) setRun(null);
      }
    };
    void poll();
    const id = setInterval(poll, 3000);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, []);

  const texts = useRef(new Map<string, string>());       // `${turn}:${seq}` → sentence text
  const audio = useMemo(() => new WebAudioOut(), []);
  const core = useRef<CoreConnection | null>(null);
  const face = useRef<AvatarHandle>({ director: null, stage: null });
  const player = useMemo(
    () => new VoicePlayer(audio, (m) => core.current?.send(m), (t, s) => texts.current.get(`${t}:${s}`) ?? "", {
      onStart: (emotion) => {
        const { director, stage } = face.current;
        if (stage) stage.talking = true;
        director?.speak(emotion);
      },
      onQuiet: () => {
        const { director, stage } = face.current;
        if (stage) stage.talking = false;
        director?.quiet();
      },
    }),
    [audio],
  );
  const mic = useMemo(() => new Mic((frame) => core.current?.sendAudio(frame)), []);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onMessage = (m: CoreMessage) => {
      switch (m.type) {
        case "state":
          setAvatar({ state: m.state, emotion: m.emotion });
          face.current.director?.setState(m.state);
          // The core heard the user start talking while her audio plays: barge-in (rule 5).
          if (m.state === "listening" && player.current()) player.bargeIn();
          break;
        case "transcript.partial":
        case "transcript.final":
          face.current.director?.heard();               // she nods at your words
          setLines((ls) => upsert(ls, { who: "you", turnId: "you:" + m.turn_id, seq: 0, text: m.text,
                                        partial: m.type === "transcript.partial" }, true));
          break;
        case "reply.segment":
          texts.current.set(`${m.turn_id}:${m.seq}`, m.text);
          setLines((ls) => upsert(ls, { who: "umi", turnId: m.turn_id, seq: m.seq, text: m.text, emotion: m.emotion }));
          break;
        case "audio.chunk":
          player.push(m);
          break;
        case "turn.end":
          if (m.status === "cancelled") {
            player.stopTurn(m.turn_id);
            setLines((ls) => ls.filter((l) => l.turnId !== m.turn_id && l.turnId !== "you:" + m.turn_id));
          } else if (m.status === "interrupted") {
            player.stopTurn(m.turn_id);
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
        case "mic.muted":
          setMutedUntil(new Date(m.until));
          break;
        case "mic.unmuted":
          setMutedUntil(null);
          break;
        case "mode.changed":
          setAsleep(m.mode === "sleep");
          break;
        case "error":
          setNotice(`${m.code}: ${m.message}`);
          break;
      }
    };
    const c = new CoreConnection(CORE_URL, onMessage, setConn, () => {
      if (mic.on) c.send({ type: "mic.set", on: true });
    });
    core.current = c;
    c.connect();
    const meter = setInterval(() => setLevel(mic.on ? mic.level : 0), 100);
    return () => {
      clearInterval(meter);
      c.close();
      void mic.stop();
      player.stopAll();
    };
  }, [mic, player]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 5000);
    return () => clearTimeout(t);
  }, [toast]);

  function toggleMemories() {
    const open = !memOpen;
    setMemOpen(open);
    if (open) core.current?.send({ type: "memory.list" });
  }

  function forget(id: number) {
    core.current?.send({ type: "memory.forget", id });
  }

  useEffect(() => {
    void bottom.current?.scrollIntoView({ behavior: "smooth" });   // may return a Promise: not a cleanup
  }, [lines]);

  async function toggleMic() {
    await audio.resume();
    try {
      if (mic.on) {
        await mic.stop();
        core.current?.send({ type: "mic.set", on: false });
        setMicOn(false);
      } else {
        await mic.start();
        core.current?.send({ type: "mic.set", on: true });
        setMicOn(true);
      }
    } catch (err) {
      setNotice(`Microphone: ${(err as Error).message}`);
    }
  }

  function stop() {
    player.stopAll();
    core.current?.send({ type: "interrupt" });
  }

  async function sendText(e: React.FormEvent) {
    e.preventDefault();
    const text = draft.trim();
    if (!text) return;
    await audio.resume();
    const turnId = crypto.randomUUID();
    core.current?.send({ type: "user.text", turn_id: turnId, text });
    setLines((ls) => [...ls, { who: "you", turnId: "you:" + turnId, seq: 0, text }]);
    setDraft("");
  }

  // B6 spike: does the webview keep capturing while the window is hidden?
  async function hiddenSpike() {
    if (!mic.on) {
      setSpike("Turn the mic on first.");
      return;
    }
    const { getCurrentWindow } = await import("@tauri-apps/api/window");
    const win = getCurrentWindow();
    const before = mic.frames;
    setSpike("Hidden for 10 s…");
    await win.hide();
    await new Promise((r) => setTimeout(r, 10000));
    const sent = mic.frames - before;
    await win.show();
    await win.setFocus();
    setSpike(`While hidden for 10 s the mic sent ${sent} frames (500 expected).`);
  }

  const paused = run?.state === "paused";
  const dot = conn === "open" ? "bg-emerald-400" : conn === "connecting" ? "bg-amber-400" : "bg-rose-500";

  return (
    <div className="flex h-screen flex-col bg-slate-950 text-slate-100">
      <header className="flex items-center gap-3 border-b border-slate-800 px-4 py-3">
        <div className="flex-1">
          <div className="font-semibold">Umi</div>
          <div className="text-sm text-slate-400">
            {paused ? `asleep: ${run?.game ?? "a game"} is running` : STATE_LABEL[avatar.state]}
          </div>
        </div>
        {timers.map((t) => (
          <span key={t.id} className="rounded-full bg-slate-800 px-2 py-1 text-xs" title="timer">
            ⏰ {t.label} {t.due.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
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
        {mutedUntil ? (
          <span className="flex items-center gap-2 rounded-full bg-rose-900/60 px-2 py-1 text-xs" title="mic muted">
            🎙️ muted until {mutedUntil.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
            <button
              onClick={() => core.current?.send({ type: "mic.unmute" })}
              className="rounded-full bg-rose-700 px-2 py-0.5 font-medium"
            >
              Unmute
            </button>
          </span>
        ) : null}
        <button onClick={toggleMemories} className="rounded-full bg-slate-800 px-3 py-1 text-sm" aria-pressed={memOpen}>
          Memories
        </button>
        <span className={`h-2.5 w-2.5 rounded-full ${dot}`} title={`core: ${conn}`} />
      </header>

      <div className="flex min-h-0 flex-1">
      <aside className="w-2/5 min-w-[240px] max-w-[520px] border-r border-slate-800 bg-gradient-to-b from-slate-900 to-slate-950">
        {paused ? (
          // T7 (G3): while a game runs she is asleep, and her model isn't drawn (no GPU work at all).
          <div className="flex h-full flex-col items-center justify-center gap-2 text-slate-500">
            <div className="text-6xl">💤</div>
            <div className="text-sm">Paused while {run?.game ?? "a game"} runs</div>
          </div>
        ) : (
          <Avatar httpBase={HTTP_BASE} analyser={audio.analyser} emotion={avatar.emotion} handle={face} />
        )}
      </aside>
      <div className="relative flex min-w-0 flex-1 flex-col">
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

      <main className="flex-1 space-y-2 overflow-y-auto px-4 py-3">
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
      {/* Notices float over the chat so the row (and her face) never changes height. */}
      <div className="pointer-events-none absolute inset-x-0 bottom-0 space-y-2 px-4 pb-2">
        {notice ? (
          <div className="pointer-events-auto rounded bg-rose-900/90 px-3 py-2 text-sm shadow" onClick={() => setNotice(null)}>
            {notice}
          </div>
        ) : null}
        {toast ? <div className="rounded bg-slate-800/95 px-3 py-2 text-sm text-slate-300 shadow">{toast}</div> : null}
        {spike ? <div className="rounded bg-slate-800/95 px-3 py-2 text-sm shadow">{spike}</div> : null}
      </div>
      </div>
      </div>

      <footer className="flex items-center gap-2 border-t border-slate-800 px-4 py-3">
        <button
          onClick={toggleMic}
          className={`rounded-full px-4 py-2 font-medium ${micOn ? "bg-emerald-600" : "bg-slate-700"}`}
          aria-pressed={micOn}
        >
          {micOn ? "Mic on" : "Mic off"}
        </button>
        <button
          onClick={() => core.current?.send({ type: "mode.set", mode: asleep ? "normal" : "sleep" })}
          className="rounded-full bg-slate-700 px-3 py-2 text-sm"
          title={asleep ? "Wake her (or say “Umi”)" : "Put her to sleep: she listens only for her name"}
        >
          {asleep ? "☀️ Wake" : "🌙 Sleep"}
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
        <button onClick={stop} className="rounded-full bg-rose-600 px-4 py-2 font-medium">Stop</button>
        {IN_TAURI ? (
          <button onClick={hiddenSpike} className="rounded-full bg-slate-700 px-3 py-2 text-sm" title="B6 spike">
            Hide 10 s
          </button>
        ) : null}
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
