// Umi's desktop window (task B6): talk to her, see subtitles, hear her, stop her.
// Stage C: her memories in a panel (list, delete) and her timers (contract sections 7 and 8).
// Stage D: her Live2D face, its emotion set as each sentence's audio starts (contract section 1).
// Stage E (S1): she stands alone in a see-through, always-on-top window with her sentence in a bubble. The chat
// is its own window (S3), moved and sized apart from her; this window keeps the core connection, the mic and her
// voice, and sends the chat what to show (lib/chatlink.ts). Her place, size and zoom are kept across starts.
import { useEffect, useMemo, useRef, useState } from "react";
import { Avatar, type AvatarHandle } from "./Avatar";
import { Chat } from "./Chat";
import { Icon } from "./ui";
import { ACTION_EVENT, type ChatAction, type ChatSnap, LEVEL_EVENT, type Line, LINES_KEPT, SNAP_EVENT } from "./lib/chatlink";
import { CoreConnection, type ConnectionState } from "./lib/core";
import { Mic } from "./lib/mic";
import { ALLOW_MIC, keyLabel, loadMuteKey, micNote, MUTE_KEY } from "./lib/mutekey";
import { VoicePlayer, WebAudioOut } from "./lib/player";
import type { AvatarState, CoreMessage, Emotion, MemoryItem, RunStatus } from "./lib/protocol";
import {
  CHAT_KEY, chatBeside, HER_SIZE, loadPlace, loadView, onScreen, type Place, panBy, savePlace, type Screen, VIEW_KEY, type View, zoomAt,
} from "./lib/desktop";

const CORE_URL = (import.meta.env.VITE_CORE_URL as string | undefined) ?? "ws://127.0.0.1:8765/ws";
const IN_TAURI = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
const HTTP_BASE = CORE_URL.replace(/^ws/, "http").replace(/\/ws\/?$/, "");
const RUN_STATUS_URL = (import.meta.env.VITE_RUN_STATUS_URL as string | undefined) ?? "http://127.0.0.1:8766/status";

export default function App() {
  const [conn, setConn] = useState<ConnectionState>("connecting");
  const [avatar, setAvatar] = useState<{ state: AvatarState; emotion: Emotion }>({ state: "idle", emotion: "neutral" });
  const [lines, setLines] = useState<Line[]>([]);
  const [credit, setCredit] = useState<string | null>(null);     // her model's credit line (contract section 1)
  const [micOn, setMicOn] = useState(false);
  // Stage E (S0): asleep she hears only her name; the mic stays on (contract v0.13)
  const [asleep, setAsleep] = useState(false);
  const [level, setLevel] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const [memories, setMemories] = useState<MemoryItem[] | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [timers, setTimers] = useState<{ id: string; label: string; due: Date }[]>([]);
  const [mutedUntil, setMutedUntil] = useState<Date | null>(null);    // T5: Windows' mic is muted until then
  const [run, setRun] = useState<RunStatus | null>(null);             // T6: umi-run's state; null = not running under it
  const [update, setUpdate] = useState<string | null>(null);          // a newer version is waiting (src-tauri/src/update.rs)
  const [bubble, setBubble] = useState<string | null>(null);
  const bubbleTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [note, setNote] = useState<string | null>(null);              // the mute key's answer, over her sentence
  const [muteKey, setMuteKey] = useState(() => loadMuteKey(localStorage));
  const micWanted = useRef(false);
  const micWork = useRef<Promise<void> | null>(null);                 // the mic change under way
  const keyWork = useRef<Promise<void>>(Promise.resolve());
  const herPlace = useRef<Place | null>(null);       // her window, in logical pixels
  const herColumn = useRef<HTMLDivElement>(null);
  const clickable = useRef<(HTMLDivElement | null)[]>([]);    // S2: the bubble, the hover buttons
  const press = useRef<{ x: number; y: number } | null>(null);
  const chatBusy = useRef(false);                    // one open or close of the chat at a time
  const [view, setView] = useState<View>(() => loadView(localStorage));   // her zoom and framing
  const panning = useRef<{ x: number; y: number } | null>(null);   // the right button is moving her in her window
  const boxesStale = useRef(false);
  const hoveredAt = useRef(-1e9);
  const pausedRef = useRef(false);
  const saveView = useRef<ReturnType<typeof setTimeout> | null>(null);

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
  // so she doesn't jump). Her place is saved whenever she is moved or resized.
  useEffect(() => {
    if (!IN_TAURI) return;
    let unlisten: (() => void)[] = [];
    let saveTimer: ReturnType<typeof setTimeout> | null = null;
    void (async () => {
      const { getCurrentWindow, availableMonitors, LogicalPosition, LogicalSize } = await import("@tauri-apps/api/window");
      const win = getCurrentWindow();
      const screens: Screen[] = (await availableMonitors()).map(workArea);
      const saved = loadPlace(localStorage);
      const start = onScreen(saved ?? { x: Number.MAX_SAFE_INTEGER, y: 0, ...HER_SIZE }, screens);
      await win.setSize(new LogicalSize(start.width, start.height));
      await win.setPosition(new LogicalPosition(start.x, start.y));
      herPlace.current = start;
      await win.show();
      const save = async () => {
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
      if (panning.current) return;                  // herDown opened the whole window to the mouse
      const boxes: { x: number; y: number; width: number; height: number }[] = [];
      const col = herColumn.current?.getBoundingClientRect();
      const fig = pausedRef.current ? null : face.current.stage?.figureBoxes();
      if (col && pausedRef.current) {
        // only the 💤, if he shows her during a game
        boxes.push({ x: col.x + col.width / 2 - 40, y: col.y + col.height / 2 - 50, width: 80, height: 80 });
      } else if (col && fig) {
        for (const b of fig) boxes.push({ x: col.x + b.x, y: col.y + b.y, width: b.width, height: b.height });
      } else if (col) {
        // the middle of her column while the emoji face shows
        boxes.push({ x: col.x + col.width * 0.2, y: col.y + col.height * 0.15, width: col.width * 0.6, height: col.height * 0.75 });
      }
      // The buttons take clicks only while they show, and a moment longer, so the cursor can get from her to them.
      if (herColumn.current?.matches(":hover")) hoveredAt.current = performance.now();
      const buttons = performance.now() - hoveredAt.current < 1500;
      clickable.current.forEach((el, i) => {
        const r = el?.getBoundingClientRect();
        if (r && r.width > 0 && (i === 0 || buttons)) boxes.push({ x: r.x, y: r.y, width: r.width, height: r.height });
      });
      if (boxes.length === 0) boxes.push({ x: 0, y: 0, width: 0, height: 0 });   // none at all means "everywhere"
      // to 4 pixels: her breathing alone shouldn't send new boxes all the time
      const key = JSON.stringify(boxes.map((b) => [b.x, b.y, b.width, b.height].map((n) => Math.round(n / 4))));
      if (key === last && !boxesStale.current) return;
      last = key;
      boxesStale.current = false;
      void import("@tauri-apps/api/core").then(({ invoke }) => invoke("set_hit_boxes", { boxes }));
    }, 300);
    return () => clearInterval(id);
  }, []);

  // S4: the tray's Chat, Mic and Sleep/Wake items (Show/Hide and Quit are handled in the shell), and the mute key
  const trayActions = useRef<Record<string, () => void>>({});
  trayActions.current = {
    chat: () => void toggleChat(),
    mic: () => void toggleMic(),
    "mute-key": () => void muteKeyPressed(),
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

  // A newer version was downloaded: the chat offers it. It may have been waiting since before the page loaded.
  useEffect(() => {
    if (!IN_TAURI) return;
    let unlisten: (() => void) | null = null;
    let gone = false;
    void (async () => {
      const { listen } = await import("@tauri-apps/api/event");
      const u = await listen<string | null>("update-ready", (e) => setUpdate(e.payload));
      if (gone) return u();
      unlisten = u;
      const { invoke } = await import("@tauri-apps/api/core");
      const waiting = await invoke<string | null>("update_ready");
      if (waiting && !gone) setUpdate(waiting);
    })();
    return () => {
      gone = true;
      unlisten?.();
    };
  }, []);

  // S2: drag her by her figure; a press without a move is a click (opens or closes the chat).
  // The right button moves her inside her window instead, to frame her face when she is zoomed in.
  function herDown(e: React.MouseEvent) {
    if (e.button === 2) {
      panning.current = { x: e.clientX, y: e.clientY };
      // The whole window takes the mouse while she is moved, so the drag goes on when the cursor leaves her.
      if (IN_TAURI) void import("@tauri-apps/api/core").then(({ invoke }) => invoke("set_hit_boxes", { boxes: [] }));
    }
    if (e.button === 0) press.current = { x: e.screenX, y: e.screenY };
  }
  function herMove(e: React.MouseEvent) {
    const p = press.current;
    if (!p || !IN_TAURI || Math.hypot(e.screenX - p.x, e.screenY - p.y) < 4) return;
    press.current = null;
    void import("@tauri-apps/api/window").then(({ getCurrentWindow }) => getCurrentWindow().startDragging());
  }
  useEffect(() => {
    const move = (e: MouseEvent) => {
      const from = panning.current;
      const box = herColumn.current?.getBoundingClientRect();
      if (!from || !box) return;
      if (!(e.buttons & 2)) return stop();             // released outside the window
      panning.current = { x: e.clientX, y: e.clientY };
      changeView((v) => panBy(v, e.clientX - from.x, e.clientY - from.y, { width: box.width, height: box.height }));
    };
    const stop = () => {
      if (!panning.current) return;
      panning.current = null;
      boxesStale.current = true;                       // her own boxes again
    };
    const up = (e: MouseEvent) => e.button === 2 && stop();
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
    window.addEventListener("blur", stop);
    return () => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
      window.removeEventListener("blur", stop);
    };
  }, []);
  function herUp() {
    if (press.current) void toggleChat();
    press.current = null;
  }

  // S3: the chat is its own window. A click on her shows or hides it; her window never moves or changes size for
  // it. The first time it opens beside her, after that wherever he left it (kept across starts).
  async function toggleChat() {
    if (!IN_TAURI || chatBusy.current) return;
    chatBusy.current = true;
    try {
      const { Window, availableMonitors, currentMonitor, LogicalPosition, LogicalSize } = await import("@tauri-apps/api/window");
      const chat = await Window.getByLabel("chat");
      if (!chat) return;
      if (await chat.isVisible()) {
        await chat.hide();
        return;
      }
      if (!chatPlaced.current) {
        chatPlaced.current = true;
        const saved = loadPlace(localStorage, CHAT_KEY);
        const herScreen = await currentMonitor();
        const her = herPlace.current ?? { x: 0, y: 0, ...HER_SIZE };
        const at = saved ? onScreen(saved, (await availableMonitors()).map(workArea))
                         : chatBeside(her, herScreen ? workArea(herScreen) : null);
        await chat.setSize(new LogicalSize(at.width, at.height));
        // its title bar and borders make it bigger than its inner size: keep all of it above the taskbar
        const area = !saved && herScreen ? workArea(herScreen) : null;
        const outer = (await chat.outerSize()).toLogical(await chat.scaleFactor());
        const x = area ? Math.max(area.x, Math.min(at.x, area.x + area.width - outer.width)) : at.x;
        const y = area ? Math.max(area.y, Math.min(at.y, area.y + area.height - outer.height)) : at.y;
        await chat.setPosition(new LogicalPosition(x, y));
      }
      await chat.show();
      await chat.setFocus();
    } finally {
      chatBusy.current = false;
    }
  }
  const chatPlaced = useRef(false);

  // Zoom her in and out with the mouse wheel over her, toward the cursor, like a streamer's model.
  function herWheel(e: React.WheelEvent) {
    const box = herColumn.current?.getBoundingClientRect();
    if (!box || e.deltaY === 0) return;
    changeView((v) => zoomAt(v, e.deltaY, e.clientX - box.x, e.clientY - box.y, { width: box.width, height: box.height }));
  }
  function changeView(how: (v: View) => View) {
    setView((v) => {
      const next = how(v);
      if (saveView.current) clearTimeout(saveView.current);
      saveView.current = setTimeout(() => localStorage.setItem(VIEW_KEY, JSON.stringify(next)), 500);
      return next;
    });
  }
  function resetView() {
    setView({ zoom: 1, dx: 0, dy: 0 });
    localStorage.removeItem(VIEW_KEY);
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
                                        partial: m.type === "transcript.partial" }, true).slice(-LINES_KEPT));
          break;
        case "reply.segment":
          texts.current.set(`${m.turn_id}:${m.seq}`, m.text);
          setLines((ls) => upsert(ls, { who: "umi", turnId: m.turn_id, seq: m.seq, text: m.text, emotion: m.emotion }).slice(-LINES_KEPT));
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
          setToast(`Time’s up: ${m.label}`);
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
    const meter = setInterval(() => {
      // the chat's voice line: hers while she talks, else his
      const loud = player.current() ? audio.loudness() : mic.on ? mic.level : 0;
      setLevel(Math.min(1, Math.round(loud * 50) / 10));
    }, 100);
    return () => {
      clearInterval(meter);
      c.close();
      void mic.stop();
      player.stopAll();
    };
  }, [mic, player, audio]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 5000);
    return () => clearTimeout(t);
  }, [toast]);

  useEffect(() => {
    if (!note || note === ALLOW_MIC) return;            // that one stays until he answers
    const t = setTimeout(() => setNote(null), 2500);
    return () => clearTimeout(t);
  }, [note]);

  // The mute key: Windows gives it to one app only. Another app may have taken it since he chose it; while he chooses,
  // such a key never reaches the chat at all (its hint says so).
  useEffect(() => {
    if (IN_TAURI) applyMuteKey(muteKey);
  }, []);
  function applyMuteKey(key: string | null) {
    keyWork.current = keyWork.current.then(async () => {
      const { invoke } = await import("@tauri-apps/api/core");
      try {
        await invoke("set_mute_key", { key: key ?? "" });
        if (key === null) return;
        localStorage.setItem(MUTE_KEY, key);
        setMuteKey(key);
        setNotice((n) => (n?.includes("mute key") ? null : n));
      } catch (err) {
        console.error("mute key", err);
        setNotice(`${keyLabel(key ?? "")} can't be the mute key: another app or Windows uses it. Choose another one below.`);
        const old = loadMuteKey(localStorage);
        if (old !== key) await invoke("set_mute_key", { key: old }).catch(() => undefined);
      }
    });
  }

  async function muteKeyPressed() {
    // The first time ever, Windows asks for the microphone in her window: he may be looking elsewhere, or have her hidden.
    const allowed = await navigator.permissions.query({ name: "microphone" });
    if (!mic.on && allowed.state === "prompt") {
      setNote(ALLOW_MIC);
      const { getCurrentWindow } = await import("@tauri-apps/api/window");
      await getCurrentWindow().show();
    }
    await toggleMic();
    setNote(micNote(mic.on, asleep, mutedUntil));
  }

  /** On or off. Asked again while the mic is still starting, it ends the way he asked last. */
  function toggleMic(): Promise<void> {
    micWanted.current = micWork.current ? !micWanted.current : !mic.on;
    micWork.current ??= (async () => {
      while (mic.on !== micWanted.current) {
        const was = mic.on;
        await switchMic();
        if (mic.on === was) break;                       // it failed, and the notice says why
      }
    })().finally(() => (micWork.current = null));
    return micWork.current;
  }

  async function switchMic() {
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

  async function sendText(text: string) {
    await audio.resume();
    const turnId = crypto.randomUUID();
    core.current?.send({ type: "user.text", turn_id: turnId, text });
    setLines((ls) => [...ls, { who: "you" as const, turnId: "you:" + turnId, seq: 0, text }].slice(-LINES_KEPT));
  }

  // What the chat pressed or typed (in its own window, or beside her in a browser).
  const actions = useRef<(a: ChatAction) => void>(() => undefined);
  actions.current = (a: ChatAction) => {
    switch (a.kind) {
      case "hello": void sendSnap(); break;
      case "mic": void toggleMic(); break;
      case "sleep": core.current?.send({ type: "mode.set", mode: asleep ? "normal" : "sleep" }); break;
      case "stop": stop(); break;
      case "text": void sendText(a.text); break;
      case "memories": core.current?.send({ type: "memory.list" }); break;
      case "forget": core.current?.send({ type: "memory.forget", id: a.id }); break;
      case "unmute": core.current?.send({ type: "mic.unmute" }); break;
      case "muteKey": applyMuteKey(a.key); break;
      case "update": void import("@tauri-apps/api/core").then(({ invoke }) => invoke("update_now")); break;
      case "dismiss": setNotice(null); break;
    }
  };
  const act = (a: ChatAction) => actions.current(a);

  const snap: ChatSnap = {
    conn, state: avatar.state, lines, micOn, asleep, notice, toast, memories,
    timers: timers.map((t) => ({ id: t.id, label: t.label, due: t.due.toISOString() })),
    mutedUntil: mutedUntil?.toISOString() ?? null, run, credit, update,
    muteKey: IN_TAURI ? muteKey : null,
  };
  const snapRef = useRef(snap);
  snapRef.current = snap;
  async function sendSnap() {
    if (!IN_TAURI) return;
    const { emitTo } = await import("@tauri-apps/api/event");
    await emitTo("chat", SNAP_EVENT, snapRef.current);
  }
  useEffect(() => {
    void sendSnap();
  }, [conn, avatar.state, lines, micOn, asleep, notice, toast, memories, timers, mutedUntil, run, credit, update, muteKey]);
  useEffect(() => {
    if (!IN_TAURI) return;
    void import("@tauri-apps/api/event").then(({ emitTo }) => emitTo("chat", LEVEL_EVENT, level));
  }, [level]);
  useEffect(() => {
    if (!IN_TAURI) return;
    let unlisten: (() => void) | null = null;
    let gone = false;
    void import("@tauri-apps/api/event").then(async ({ listen }) => {
      const u = await listen<ChatAction>(ACTION_EVENT, (e) => actions.current(e.payload));
      if (gone) u();
      else unlisten = u;
    });
    return () => {
      gone = true;
      unlisten?.();
    };
  }, []);

  const paused = run?.state === "paused";
  pausedRef.current = paused;

  return (
    <div className="flex h-screen font-sans text-ink">
      <div ref={herColumn} className="group relative h-full min-w-0 flex-1 select-none">
        <div className="h-full w-full cursor-grab" onMouseDown={herDown} onMouseMove={herMove} onMouseUp={herUp}
             onWheel={herWheel} onAuxClick={(e) => e.button === 1 && resetView()}
             onContextMenu={(e) => e.preventDefault()}
             onMouseLeave={() => (press.current = null)} title="Click for the chat, drag to move, scroll to zoom, right-drag to move her inside her window (middle click: back to her whole figure)">

        {paused ? (
          // T7 (G3): while a game runs her model isn't drawn (no GPU work at all), and the shell hides her window;
          // this shows only if he brings it back from the tray.
          <div className="flex h-full flex-col items-center justify-center gap-3">
            <div className="rounded-full bg-night p-4 text-violet"><Icon name="moon" className="size-10" /></div>
            <div className="max-w-full rounded-full bg-night px-4 py-1.5 text-center text-sm">Paused while {run?.game ?? "a game"} runs</div>
          </div>
        ) : (
          <Avatar httpBase={HTTP_BASE} analyser={audio.analyser} emotion={avatar.emotion} handle={face} onCredit={setCredit}
                  view={view} />
        )}
      
        </div>
        {note ?? bubble ? (
          // S1 (D5): her sentence in a bubble next to her, gone a few seconds after she stops
          <div ref={(el) => void (clickable.current[0] = el)}
               className="pointer-events-none absolute inset-x-3 top-3 rounded-2xl border border-line bg-night px-4 py-2.5 font-umi text-[15px] leading-snug">
            {note ?? bubble}
          </div>
        ) : null}
        {IN_TAURI ? (
          // Mic, sleep and the chat on hover (also in the tray, S4)
          <div ref={(el) => void (clickable.current[1] = el)}
               className="absolute right-2 bottom-2 flex gap-1 rounded-full border border-line bg-night p-1 opacity-0 transition-opacity group-hover:opacity-100 has-focus-visible:opacity-100">
            <HerButton icon={micOn ? "mic" : "micOff"} on={micOn} title={micOn ? "Mic on" : "Mic off"} onClick={() => void toggleMic()} />
            <HerButton icon={asleep ? "sun" : "moon"} title={asleep ? "Wake her" : "Sleep"}
                       onClick={() => core.current?.send({ type: "mode.set", mode: asleep ? "normal" : "sleep" })} />
            <HerButton icon="chat" title="Chat" onClick={() => void toggleChat()} />
          </div>
        ) : null}
      </div>
      {!IN_TAURI ? (
        // In a plain browser (vite dev) there is one page: the chat sits beside her.
        <div className="h-full shrink-0" style={{ width: "60%" }}>
          <Chat snap={snap} level={level} act={act} />
        </div>
      ) : null}
    </div>
  );
}

/** One of the round buttons that show when he points at her. */
function HerButton(props: { icon: "mic" | "micOff" | "moon" | "sun" | "chat"; title: string; on?: boolean; onClick: () => void }) {
  return (
    <button onClick={props.onClick} title={props.title} aria-label={props.title}
            className={`flex size-8 items-center justify-center rounded-full ${
              props.on ? "bg-violet text-night hover:bg-violet-bright" : "text-muted hover:bg-hover hover:text-ink"}`}>
      <Icon name={props.icon} className="size-4.5" />
    </button>
  );
}

/** A screen's work area (without the taskbar), in logical pixels: where her window and the chat may go. */
function workArea(m: { workArea: { position: { x: number; y: number }; size: { width: number; height: number } }; scaleFactor: number }): Screen {
  const { position, size } = m.workArea;
  return { x: position.x / m.scaleFactor, y: position.y / m.scaleFactor,
           width: size.width / m.scaleFactor, height: size.height / m.scaleFactor };
}

function upsert(lines: Line[], line: Line, replaceAll = false): Line[] {
  const i = lines.findIndex((l) => l.turnId === line.turnId && (replaceAll || l.seq === line.seq));
  if (i < 0) return [...lines, line];
  const next = lines.slice();
  next[i] = line;
  return next;
}
