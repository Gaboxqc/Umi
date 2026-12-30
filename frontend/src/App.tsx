// Umi's desktop window (task B6): talk to her, see subtitles, hear her, stop her.
// Stage C: her memories in a panel (list, delete) and her timers (contract sections 7 and 8).
// Stage D: her Live2D face, its emotion set as each sentence's audio starts (contract section 1).
// Stage E (S1): she stands alone in a see-through, always-on-top window with her sentence in a bubble; the chat
// opens beside her (the window widens). Her place and size are kept across starts.
import { useEffect, useMemo, useRef, useState } from "react";
import { Avatar, type AvatarHandle } from "./Avatar";
import { CoreConnection, type ConnectionState } from "./lib/core";
import { Mic } from "./lib/mic";
import { VoicePlayer, WebAudioOut } from "./lib/player";
import type { AvatarState, CoreMessage, Emotion, MemoryItem, RunStatus } from "./lib/protocol";
import { CHAT_WIDTH, HER_SIZE, loadPlace, onScreen, type Place, savePlace, type Screen, withChat } from "./lib/desktop";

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
  // Stage E (S1): the chat panel beside her (outside Tauri, in a browser, it is always shown)
  const [chatOpen, setChatOpen] = useState(!IN_TAURI);
  const [chatLeft, setChatLeft] = useState(false);
  const [bubble, setBubble] = useState<string | null>(null);
  const bubbleTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const herPlace = useRef<Place | null>(null);       // her own window (chat closed), in logical pixels
  const chatOpenRef = useRef(chatOpen);              // read by the move/resize listener
  const herColumn = useRef<HTMLDivElement>(null);
  const clickable = useRef<(HTMLDivElement | null)[]>([]);    // S2: the bubble, the hover buttons, the chat
  const press = useRef<{ x: number; y: number } | null>(null);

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

  // S1 (D3): put her back where she was, on a screen that still exists, then show the window (it starts hidden
  // so she doesn't jump). Her place is saved whenever she is moved or resized with the chat closed.
  useEffect(() => {
    if (!IN_TAURI) return;
    let unlisten: (() => void)[] = [];
    let saveTimer: ReturnType<typeof setTimeout> | null = null;
    void (async () => {
      const { getCurrentWindow, availableMonitors, LogicalPosition, LogicalSize } = await import("@tauri-apps/api/window");
      const win = getCurrentWindow();
      const screens: Screen[] = (await availableMonitors()).map((m) => ({
        x: m.position.x / m.scaleFactor, y: m.position.y / m.scaleFactor,
        width: m.size.width / m.scaleFactor, height: m.size.height / m.scaleFactor,
      }));
      const saved = loadPlace(localStorage);
      const start = onScreen(saved ?? { x: Number.MAX_SAFE_INTEGER, y: 0, ...HER_SIZE }, screens);
      await win.setSize(new LogicalSize(start.width, start.height));
      await win.setPosition(new LogicalPosition(start.x, start.y));
      herPlace.current = start;
      await win.show();
      const save = async () => {
        if (chatOpenRef.current) return;
        const scale = await win.scaleFactor();
        const pos = (await win.outerPosition()).toLogical(scale);
        const size = (await win.innerSize()).toLogical(scale);
        herPlace.current = { x: pos.x, y: pos.y, width: size.width, height: size.height };
        savePlace(localStorage, herPlace.current);
      };
      const later = () => {
        if (saveTimer) clearTimeout(saveTimer);
        saveTimer = setTimeout(() => void save(), 500);
      };
      unlisten = [await win.onMoved(later), await win.onResized(later)];
    })();
    return () => {
      unlisten.forEach((u) => u());
      if (saveTimer) clearTimeout(saveTimer);
    };
  }, []);

  // S2 (D2): tell the shell where clicks should reach her; everywhere else they pass through to the desktop.
  useEffect(() => {
    if (!IN_TAURI) return;
    let last = "";
    const id = setInterval(() => {
      const boxes: { x: number; y: number; width: number; height: number }[] = [];
      const col = herColumn.current?.getBoundingClientRect();
      const fig = face.current.stage?.figureBox();
      if (col) {
        // her figure, or the middle of her column while the emoji face shows
        boxes.push(fig ? { x: col.x + fig.x, y: col.y + fig.y, width: fig.width, height: fig.height }
                       : { x: col.x + col.width * 0.2, y: col.y + col.height * 0.15, width: col.width * 0.6, height: col.height * 0.75 });
      }
      for (const el of clickable.current) {
        const r = el?.getBoundingClientRect();
        if (r && r.width > 0) boxes.push({ x: r.x, y: r.y, width: r.width, height: r.height });
      }
      const key = JSON.stringify(boxes.map((b) => [b.x, b.y, b.width, b.height].map(Math.round)));
      if (key === last) return;
      last = key;
      void import("@tauri-apps/api/core").then(({ invoke }) => invoke("set_hit_boxes", { boxes }));
    }, 300);
    return () => clearInterval(id);
  }, []);

  // S4: the tray's Chat, Mic and Sleep/Wake items (Show/Hide and Quit are handled in the shell)
  const trayActions = useRef<Record<string, () => void>>({});
  trayActions.current = {
    chat: () => void toggleChat(),
    mic: () => void toggleMic(),
    sleep: () => core.current?.send({ type: "mode.set", mode: asleep ? "normal" : "sleep" }),
  };
  useEffect(() => {
    if (!IN_TAURI) return;
    let unlisten: (() => void) | null = null;
    let gone = false;
    void import("@tauri-apps/api/event").then(async ({ listen }) => {
      const u = await listen<string>("tray", (e) => trayActions.current[e.payload]?.());
      if (gone) u();
      else unlisten = u;
    });
    return () => {
      gone = true;
      unlisten?.();
    };
  }, []);

  // S2: drag her by her figure; a press without a move is a click (opens or closes the chat).
  function herDown(e: React.MouseEvent) {
    if (e.button === 0) press.current = { x: e.screenX, y: e.screenY };
  }
  function herMove(e: React.MouseEvent) {
    const p = press.current;
    if (!p || !IN_TAURI || Math.hypot(e.screenX - p.x, e.screenY - p.y) < 4) return;
    press.current = null;
    void import("@tauri-apps/api/window").then(({ getCurrentWindow }) => getCurrentWindow().startDragging());
  }
  function herUp() {
    if (press.current) void toggleChat();
    press.current = null;
  }

  async function toggleChat() {
    const open = !chatOpen;
    if (IN_TAURI && herPlace.current) {
      const { getCurrentWindow, currentMonitor, LogicalPosition, LogicalSize } = await import("@tauri-apps/api/window");
      const win = getCurrentWindow();
      let her = herPlace.current;
      if (!open) {                                    // she may have been moved with the chat open
        const scale = await win.scaleFactor();
        const pos = (await win.outerPosition()).toLogical(scale);
        her = { ...her, x: pos.x + (chatLeft ? CHAT_WIDTH : 0), y: pos.y };
        herPlace.current = her;
        savePlace(localStorage, her);
      }
      const m = await currentMonitor();
      const screen = m && { x: m.position.x / m.scaleFactor, y: m.position.y / m.scaleFactor,
                            width: m.size.width / m.scaleFactor, height: m.size.height / m.scaleFactor };
      chatOpenRef.current = true;                     // the resize below is not her new size
      const next = open ? withChat(her, screen) : { place: her, chatLeft: false };
      setChatLeft(next.chatLeft);
      await win.setSize(new LogicalSize(next.place.width, next.place.height));
      await win.setPosition(new LogicalPosition(next.place.x, next.place.y));
      setTimeout(() => (chatOpenRef.current = open), 800);
    }
    setChatOpen(open);
  }

  const texts = useRef(new Map<string, string>());       // `${turn}:${seq}` → sentence text
  const audio = useMemo(() => new WebAudioOut(), []);
  const core = useRef<CoreConnection | null>(null);
  const face = useRef<AvatarHandle>({ director: null, stage: null });
  const player = useMemo(
    () => new VoicePlayer(audio, (m) => core.current?.send(m), (t, s) => texts.current.get(`${t}:${s}`) ?? "", {
      onStart: (emotion, turnId, seq) => {
        const { director, stage } = face.current;
        if (stage) stage.talking = true;
        director?.speak(emotion);
        if (bubbleTimer.current) clearTimeout(bubbleTimer.current);
        setBubble(texts.current.get(`${turnId}:${seq}`) || null);     // S1 (D5): the sentence she is saying
      },
      onQuiet: () => {
        const { director, stage } = face.current;
        if (stage) stage.talking = false;
        director?.quiet();
        if (bubbleTimer.current) clearTimeout(bubbleTimer.current);
        bubbleTimer.current = setTimeout(() => setBubble(null), 4000);  // gone ~4 s after she stops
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
    let firstOpen = true;
    const c = new CoreConnection(CORE_URL, onMessage, setConn, () => {
      if (mic.on) c.send({ type: "mic.set", on: true });
      if (firstOpen && IN_TAURI) {
        // S6 (W1): started by Windows at login, she starts asleep (and listening for her name)
        firstOpen = false;
        void import("@tauri-apps/api/core").then(async ({ invoke }) => {
          if (await invoke<boolean>("started_asleep")) c.send({ type: "mode.set", mode: "sleep" });
        });
      }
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

  // S1/S3: the chat panel beside her (the window widens for it); her own column stays see-through.
  const chatPanel = (
    <div
      ref={(el) => void (clickable.current[2] = el)}
      className="relative flex h-full shrink-0 flex-col overflow-hidden rounded-xl bg-slate-950/95 text-slate-100"
      style={{ width: IN_TAURI ? CHAT_WIDTH : "60%" }}
    >
      <header className="flex flex-wrap items-center gap-2 border-b border-slate-800 px-3 py-2">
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
        {IN_TAURI ? (
          <button onClick={() => void toggleChat()} className="rounded-full bg-slate-800 px-2 py-1 text-sm" title="Close the chat">
            ✕
          </button>
        ) : null}
      </header>
      <div className="relative flex min-h-0 flex-1 flex-col">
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
      <footer className="flex flex-wrap items-center gap-2 border-t border-slate-800 px-3 py-2">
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

  return (
    <div className="flex h-screen text-slate-100">
      {chatOpen && chatLeft ? chatPanel : null}
      <div ref={herColumn} className="group relative h-full min-w-0 flex-1 select-none">
        <div className="h-full w-full cursor-grab" onMouseDown={herDown} onMouseMove={herMove} onMouseUp={herUp}
             onMouseLeave={() => (press.current = null)} title={chatOpen ? undefined : "Click to talk, drag to move"}>

        {paused ? (
          // T7 (G3): while a game runs she is asleep, and her model isn't drawn (no GPU work at all).
          <div className="flex h-full flex-col items-center justify-center gap-2 text-slate-500">
            <div className="text-6xl">💤</div>
            <div className="text-sm">Paused while {run?.game ?? "a game"} runs</div>
          </div>
        ) : (
          <Avatar httpBase={HTTP_BASE} analyser={audio.analyser} emotion={avatar.emotion} handle={face} />
        )}
      
        </div>
        {bubble && !chatOpen ? (
          // S1 (D5): her sentence in a bubble next to her, gone a few seconds after she stops
          <div ref={(el) => void (clickable.current[0] = el)}
               className="pointer-events-none absolute inset-x-3 top-3 rounded-2xl bg-white/90 px-3 py-2 text-sm text-slate-900 shadow-lg">
            {bubble}
          </div>
        ) : null}
        {!chatOpen ? (
          // Until the tray (S4): mic, sleep and the chat on hover
          <div ref={(el) => void (clickable.current[1] = el)}
               className="absolute bottom-2 right-2 flex gap-1 opacity-0 transition-opacity group-hover:opacity-100">
            <button onClick={toggleMic} className={`rounded-full px-2 py-1 text-xs ${micOn ? "bg-emerald-600" : "bg-slate-700/90"}`}
                    title={micOn ? "Mic on" : "Mic off"}>🎙️</button>
            <button onClick={() => core.current?.send({ type: "mode.set", mode: asleep ? "normal" : "sleep" })}
                    className="rounded-full bg-slate-700/90 px-2 py-1 text-xs" title={asleep ? "Wake her" : "Sleep"}>
              {asleep ? "☀️" : "🌙"}
            </button>
            <button onClick={() => void toggleChat()} className="rounded-full bg-slate-700/90 px-2 py-1 text-xs" title="Chat">💬</button>
          </div>
        ) : null}
      </div>
      {chatOpen && !chatLeft ? chatPanel : null}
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
