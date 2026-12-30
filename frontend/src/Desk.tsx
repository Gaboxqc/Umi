// Her window (Stage E1). In the app she stands on the desktop alone: a transparent, frameless,
// always-on-top window with her figure and a bubble with what she is saying. Click her to open or close
// the chat window, drag her to move her, scroll on her to resize her; clicks around her reach the desktop.
//
// This window holds the one connection to the core, the mic and her voice (B6, contract section 3), and
// her Live2D face (Stage D). The chat window reaches the core through it (lib/bus.ts).
import { useEffect, useMemo, useRef, useState } from "react";
import { Avatar, type AvatarHandle } from "./Avatar";
import type { Bus } from "./lib/bus";
import { CoreConnection, type ConnectionState } from "./lib/core";
import { isClick } from "./lib/desk";
import {
  clickThroughAroundHer, dragHer, rememberPlace, resizeHer, restorePlace, toggleChat,
} from "./lib/deskWindow";
import { CORE_URL, HTTP_BASE, IN_TAURI } from "./lib/env";
import { Mic } from "./lib/mic";
import { VoicePlayer, WebAudioOut } from "./lib/player";
import type { CoreMessage, Emotion } from "./lib/protocol";

const BUBBLE_LINGER_MS = 3000;          // her bubble stays this long after she goes quiet
const TIMER_BUBBLE_MS = 6000;

interface Bubble {
  text: string;
  turnId: string | null;                // null: a note of the app's own (timer, no core)
}

/** ``desktop``: the Tauri window on the desktop (transparent, click-through); else a panel in a page. */
export function Desk(props: { bus: Bus; desktop: boolean }) {
  const { bus, desktop } = props;
  const [emotion, setEmotion] = useState<Emotion>("neutral");
  const [bubble, setBubble] = useState<Bubble | null>(null);
  const [conn, setConn] = useState<ConnectionState>("connecting");

  const texts = useRef(new Map<string, string>());       // `${turn}:${seq}` → sentence text
  const audio = useMemo(() => new WebAudioOut(), []);
  const core = useRef<CoreConnection | null>(null);
  const face = useRef<AvatarHandle>({ director: null, stage: null });
  const area = useRef<HTMLDivElement>(null);
  const hideBubble = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const voiceless = useRef(false);                       // the core has no voice: subtitles follow the text

  const say = (b: Bubble, forMs?: number) => {
    clearTimeout(hideBubble.current);
    setBubble(b);
    if (forMs) hideBubble.current = setTimeout(() => setBubble(null), forMs);
  };
  const quietSoon = (ms = BUBBLE_LINGER_MS) => {
    clearTimeout(hideBubble.current);
    hideBubble.current = setTimeout(() => setBubble((b) => (b && b.turnId !== null ? null : b)), ms);
  };

  const player = useMemo(
    () => new VoicePlayer(audio, (m) => core.current?.send(m), (t, s) => texts.current.get(`${t}:${s}`) ?? "", {
      onStart: (emo, turnId, seq) => {
        const { director, stage } = face.current;
        if (stage) stage.talking = true;
        director?.speak(emo);
        const text = texts.current.get(`${turnId}:${seq}`);
        if (text) say({ text, turnId });
      },
      onQuiet: () => {
        const { director, stage } = face.current;
        if (stage) stage.talking = false;
        director?.quiet();
        quietSoon();
      },
    }),
    [audio],
  );
  const mic = useMemo(() => new Mic((frame) => core.current?.sendAudio(frame)), []);

  // The core connection, the mic and her voice; everything but her audio goes on to the chat window.
  useEffect(() => {
    let connState: ConnectionState = "connecting";
    const status = () => bus.toChat({ kind: "status", conn: connState, mic: mic.on });

    const onMessage = (m: CoreMessage) => {
      if (m.type !== "audio.chunk" && m.type !== "pong") bus.toChat({ kind: "core", msg: m });
      switch (m.type) {
        case "state":
          setEmotion(m.emotion);
          face.current.director?.setState(m.state);
          // The core heard the user start talking while her audio plays: barge-in (rule 5).
          if (m.state === "listening" && player.current()) player.bargeIn();
          break;
        case "transcript.partial":
        case "transcript.final":
          face.current.director?.heard();               // she nods at your words
          break;
        case "reply.segment":
          texts.current.set(`${m.turn_id}:${m.seq}`, m.text);
          if (voiceless.current) {
            say({ text: m.text, turnId: m.turn_id });
            quietSoon(BUBBLE_LINGER_MS + 60 * m.text.length);
          }
          break;
        case "audio.chunk":
          player.push(m);
          break;
        case "turn.end":
          if (m.status === "cancelled" || m.status === "interrupted") {
            player.stopTurn(m.turn_id);
            setBubble((b) => (b?.turnId === m.turn_id ? null : b));
          }
          break;
        case "timer.fired":
          say({ text: `⏰ ${m.label}`, turnId: null }, TIMER_BUBBLE_MS);
          break;
        case "error":
          if (m.code === "voice_unavailable") voiceless.current = true;
          break;
      }
    };
    const onState = (s: ConnectionState) => {
      connState = s;
      setConn(s);
      status();
    };
    const c = new CoreConnection(CORE_URL, onMessage, onState, () => {
      if (mic.on) c.send({ type: "mic.set", on: true });
    });
    core.current = c;
    c.connect();

    const setMic = async (on: boolean) => {
      await audio.resume();
      try {
        if (on && !mic.on) await mic.start();
        if (!on && mic.on) await mic.stop();
        c.send({ type: "mic.set", on: mic.on });
      } catch (err) {
        bus.toChat({ kind: "notice", text: `Microphone: ${(err as Error).message}` });
      }
      status();
      if (!mic.on) bus.toChat({ kind: "level", level: 0 });
    };
    const offDesk = bus.onDesk((m) => {
      switch (m.kind) {
        case "send":
          void audio.resume();
          c.send(m.msg);
          break;
        case "mic":
          void setMic(m.on);
          break;
        case "stop":
          player.stopAll();
          c.send({ type: "interrupt" });
          break;
        case "hello":
          status();
          break;
      }
    });
    const meter = setInterval(() => {
      if (mic.on) bus.toChat({ kind: "level", level: mic.level });
    }, 100);
    return () => {
      offDesk();
      clearInterval(meter);
      c.close();
      void mic.stop();
      player.stopAll();
    };
  }, [bus, mic, player, audio]);

  useEffect(() => () => clearTimeout(hideBubble.current), []);

  // On the desktop: her place, click-through around her figure.
  const held = useRef(false);
  useEffect(() => {
    if (!desktop || !IN_TAURI) return;
    void restorePlace();
    const stopRemembering = rememberPlace();
    const stopClickThrough = clickThroughAroundHer(async (x, y) => {
      const box = area.current?.getBoundingClientRect();
      if (!box) return false;
      const ax = x - box.left, ay = y - box.top;
      if (ax < 0 || ay < 0 || ax >= box.width || ay >= box.height) return false;
      const stage = face.current.stage;
      if (stage) return stage.hitTest(ax, ay);
      // No Live2D model (the emoji face): the middle of her area counts as her.
      return Math.abs(ax - box.width / 2) < box.width * 0.3 && Math.abs(ay - box.height / 2) < box.height * 0.3;
    }, () => held.current);
    return () => {
      stopRemembering();
      stopClickThrough();
    };
  }, [desktop]);

  // Click her: the chat. Drag her: move her. Scroll on her: resize her.
  const down = useRef<{ x: number; y: number } | null>(null);
  const onPointerDown = (e: React.PointerEvent) => {
    void audio.resume();
    if (e.button !== 0) return;
    down.current = { x: e.screenX, y: e.screenY };
    held.current = true;
  };
  const onPointerMove = (e: React.PointerEvent) => {
    const d = down.current;
    if (!d || !(e.buttons & 1) || isClick(e.screenX - d.x, e.screenY - d.y)) return;
    down.current = null;
    held.current = false;
    if (desktop && IN_TAURI) dragHer();
  };
  const onPointerUp = () => {
    const wasClick = down.current !== null;
    down.current = null;
    held.current = false;
    if (wasClick && desktop && IN_TAURI) void toggleChat();
  };
  const onWheel = (e: React.WheelEvent) => {
    if (!desktop || !IN_TAURI || e.deltaY === 0) return;
    void resizeHer(e.deltaY < 0 ? 1.08 : 1 / 1.08);
  };

  const note = conn === "closed" ? "I can't reach my core… is it running?" : null;
  const shown = bubble?.text ?? note;

  return (
    <div
      className={`flex h-full w-full select-none flex-col ${desktop ? "" : "bg-gradient-to-b from-slate-900 to-slate-950"}`}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onWheel={onWheel}
      onContextMenu={(e) => e.preventDefault()}
    >
      {/* Her bubble sits above her head; the band stays empty (and click-through) when she is quiet. */}
      <div className="flex h-[22%] shrink-0 items-end justify-center px-3 pb-1">
        {shown ? (
          <div className="relative max-h-full max-w-[92%] overflow-hidden rounded-2xl bg-white/95 px-3 py-2 text-[15px] leading-snug text-slate-900 shadow-lg">
            {shown}
            <span className="absolute -bottom-1.5 left-1/2 h-3 w-3 -translate-x-1/2 rotate-45 bg-white/95" />
          </div>
        ) : null}
      </div>
      <div ref={area} className="min-h-0 flex-1">
        <Avatar httpBase={HTTP_BASE} analyser={audio.analyser} emotion={emotion} handle={face} />
      </div>
    </div>
  );
}
