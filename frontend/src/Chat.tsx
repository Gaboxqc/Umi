// The chat (Stage E S3): subtitles, what she is doing, typing, mic, sleep, stop, memories, timers. Shown in its own window
// (ChatWindow below), or beside her in a plain browser. It only shows what her window sends and asks it to act.
import { useEffect, useRef, useState } from "react";
import { ACTION_EVENT, type ChatAction, type ChatSnap, LEVEL_EVENT, type Line, SNAP_EVENT } from "./lib/chatlink";
import { keyFrom, keyLabel } from "./lib/mutekey";
import type { AvatarState } from "./lib/protocol";
import { Icon, VoiceLine } from "./ui";

const STATE_LABEL: Record<AvatarState, string> = {
  idle: "Ready", listening: "Listening", thinking: "Thinking", speaking: "Speaking", sleeping: "Asleep",
};
const time = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/** One word or two for what she is doing, next to the voice line. */
function status(snap: ChatSnap): string {
  if (snap.run?.state === "paused") return `Paused while ${snap.run.game ?? "a game"} runs`;
  if (snap.conn !== "open") return snap.conn === "connecting" ? "Connecting" : "Not connected";
  if (snap.state === "idle" && !snap.micOn) return "Mic off";
  return STATE_LABEL[snap.state];
}

/** What to do while the chat is still empty. */
function firstWords(snap: ChatSnap): string {
  if (snap.run?.state === "failed") return "Right-click her icon next to the clock, choose Quit, then open her again.";
  if (snap.conn !== "open") return "She needs 1 to 4 minutes to wake up.";
  return `${snap.micOn ? "Say something to her, or type it." : "Turn on the mic and talk to her, or type."} You could start with “Umi, open Steam”.`;
}

/** A reply arrives sentence by sentence; the chat shows it as one paragraph. */
function turns(lines: Line[]): Line[][] {
  const out: Line[][] = [];
  for (const l of lines) {
    const last = out[out.length - 1];
    if (last && last[0].turnId === l.turnId) last.push(l);
    else out.push([l]);
  }
  return out;
}

/** ``chrome``: in its own window the chat draws the title bar, so the header drags the window and closes it. */
export function Chat(props: { snap: ChatSnap; level: number; act: (a: ChatAction) => void; chrome?: { minimize: () => void; close: () => void } }) {
  const { snap, level, act, chrome } = props;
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
    setMemOpen(false);
  }

  const { run } = snap;
  const paused = run?.state === "paused";
  const busy = snap.state === "speaking" || snap.state === "thinking";
  const drag = chrome ? { "data-tauri-drag-region": true } : {};

  return (
    <div className="relative flex h-full w-full flex-col overflow-hidden bg-night font-sans scheme-dark text-[15px] leading-normal text-ink">
      <header {...drag} className="flex h-12 shrink-0 items-center gap-1 pr-2 pl-5 select-none">
        <h1 {...drag} className="flex-1 font-umi text-lg">Umi</h1>
        <button onClick={toggleMemories} aria-pressed={memOpen}
                className={`rounded-full px-3 py-1.5 text-sm ${memOpen ? "bg-hover text-ink" : "text-muted hover:bg-raised hover:text-ink"}`}>
          Memories
        </button>
        {chrome ? (
          <>
            <WindowButton icon="minimize" label="Minimize" onClick={chrome.minimize} />
            <WindowButton icon="close" label="Close the chat" onClick={chrome.close} />
          </>
        ) : null}
      </header>

      <div className="shrink-0 space-y-1 px-5 text-sm empty:hidden">
        {run?.state === "starting" ? <Notice>Starting… {run.reason ? `(${run.reason})` : "It can take up to 4 minutes."}</Notice> : null}
        {run?.state === "failed" ? <Notice problem>She failed to start: {run.reason}</Notice> : null}
        {snap.update ? (
          <Notice action="Update now" hint="Umi closes, installs it and opens again" onAction={() => act({ kind: "update" })}>
            Umi {snap.update} is ready
          </Notice>
        ) : null}
        {snap.mutedUntil ? (
          <Notice action="Unmute" onAction={() => act({ kind: "unmute" })}>Mic muted until {time(snap.mutedUntil)}</Notice>
        ) : null}
        {snap.timers.map((t) => (
          <Notice key={t.id}>
            <span className="text-ink tabular-nums">{time(t.due)}</span> {t.label}
          </Notice>
        ))}
      </div>

      <div className="relative flex min-h-0 flex-1 flex-col">
        <main className="flex flex-1 flex-col overflow-y-auto mask-t-from-[calc(100%-1rem)] px-5 pt-4 pb-2">
          <div className="mt-auto space-y-5">
            {snap.lines.length === 0 ? (
              <p className="max-w-[32ch] text-muted">{firstWords(snap)}</p>
            ) : null}
            {turns(snap.lines).map((ls) => <Turn key={`${ls[0].turnId}:${ls[0].seq}`} lines={ls} />)}
            <div ref={bottom} />
          </div>
        </main>
        {memOpen ? <Memories snap={snap} act={act} /> : null}
        {/* Notices float over the chat so the row never changes height. */}
        <div className="pointer-events-none absolute inset-x-0 bottom-0 space-y-2 px-4 pb-1 text-sm">
          {snap.notice ? (
            <div role="alert" className="pointer-events-auto flex items-start gap-2 rounded-xl border border-strawberry/50 bg-raised py-2 pr-2 pl-4">
              <span className="min-w-0 flex-1 py-0.5 break-words">{snap.notice}</span>
              <button onClick={() => act({ kind: "dismiss" })} aria-label="Dismiss" title="Dismiss"
                      className="rounded-full p-1 text-muted hover:bg-hover hover:text-ink">
                <Icon name="close" className="size-4" />
              </button>
            </div>
          ) : null}
          {snap.toast ? <div role="status" className="rounded-xl bg-hover px-4 py-2.5">{snap.toast}</div> : null}
        </div>
      </div>

      <footer className="shrink-0 px-4 pb-3">
        <div className="flex h-11 items-center gap-3 pl-1">
          <span role="status" className="shrink-0 text-sm text-muted">{status(snap)}</span>
          <VoiceLine level={level} thinking={!paused && snap.state === "thinking"}
                     awake={!paused && snap.conn === "open" && (snap.state === "speaking" || (snap.micOn && !snap.mutedUntil))} />
          {busy ? (
            <button onClick={() => act({ kind: "stop" })}
                    className="shrink-0 rounded-full bg-raised px-4 py-1.5 text-sm font-medium hover:bg-hover">
              Stop
            </button>
          ) : null}
        </div>
        <div className="flex items-center gap-2">
          <button onClick={() => act({ kind: "mic" })} aria-pressed={snap.micOn} aria-label="Mic"
                  title={snap.micOn ? "She can hear you. Click to turn her mic off" : "Turn her mic on"}
                  className={`flex size-11 shrink-0 items-center justify-center rounded-full ${
                    snap.micOn ? "bg-violet text-night hover:bg-violet-bright" : "bg-raised text-muted hover:bg-hover hover:text-ink"}`}>
            <Icon name={snap.micOn ? "mic" : "micOff"} />
          </button>
          <form onSubmit={send} className="flex h-11 min-w-0 flex-1 items-center rounded-full bg-raised pr-1.5 pl-4 focus-within:outline-2 focus-within:outline-violet">
            <input value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Type to Umi" aria-label="Type to Umi"
                   className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-faint" />
            {draft.trim() ? (
              <button type="submit" aria-label="Send" title="Send"
                      className="flex size-8 shrink-0 items-center justify-center rounded-full bg-violet text-night hover:bg-violet-bright">
                <Icon name="send" className="size-4" />
              </button>
            ) : null}
          </form>
          <button onClick={() => act({ kind: "sleep" })} aria-label={snap.asleep ? "Wake her" : "Sleep"}
                  title={snap.asleep ? "Wake her (or say “Umi”)" : "Put her to sleep: she listens only for her name"}
                  className="flex size-11 shrink-0 items-center justify-center rounded-full text-muted hover:bg-raised hover:text-ink">
            <Icon name={snap.asleep ? "sun" : "moon"} />
          </button>
        </div>
        {snap.muteKey !== null ? <MuteKey muteKey={snap.muteKey} act={act} /> : null}
        {snap.credit ? <p className="mt-1.5 px-1 text-[10px] leading-tight text-faint">{snap.credit}</p> : null}
      </footer>
    </div>
  );
}

function WindowButton(props: { icon: "minimize" | "close"; label: string; onClick: () => void }) {
  return (
    <button onClick={props.onClick} aria-label={props.label} title={props.label}
            className="flex size-9 items-center justify-center rounded-full text-muted hover:bg-raised hover:text-ink">
      <Icon name={props.icon} className="size-4.5" />
    </button>
  );
}

/** One line under the header for something that lasts: a timer, a muted mic, a new version. */
function Notice(props: { children: React.ReactNode; problem?: boolean; action?: string; hint?: string; onAction?: () => void }) {
  return (
    <div className={`flex min-h-8 items-center gap-3 ${props.problem ? "text-strawberry" : "text-muted"}`}>
      <span className="min-w-0 flex-1 break-words">{props.children}</span>
      {props.action ? (
        <button onClick={props.onAction} title={props.hint} className="shrink-0 rounded-full py-1 font-medium text-violet hover:text-violet-bright">
          {props.action}
        </button>
      ) : null}
    </div>
  );
}

/** Her words stand on the window itself, in her own typeface; only yours get a bubble. */
function Turn({ lines }: { lines: Line[] }) {
  const text = lines.map((l) => <span key={l.seq} className={l.stopped ? "text-faint" : ""}>{l.text} </span>);
  if (lines[0].who === "umi") return <p className="max-w-[60ch] pr-6 font-umi text-base break-words">{text}</p>;
  return (
    <div className="flex justify-end">
      <p className={`max-w-[85%] rounded-2xl rounded-br-md bg-hover px-4 py-2 break-words ${lines[0].partial ? "text-muted" : ""}`}>{text}</p>
    </div>
  );
}

function Memories({ snap, act }: { snap: ChatSnap; act: (a: ChatAction) => void }) {
  return (
    <section className="absolute inset-0 overflow-y-auto bg-night px-5 pt-2 pb-4">
      <h2 className="mb-2 text-muted">What Umi remembers about you</h2>
      {snap.memories === null ? (
        <p className="text-muted">Loading…</p>
      ) : snap.memories.length === 0 ? (
        <p>Nothing yet. Tell her something about you, like your favorite game.</p>
      ) : (
        <ul className="divide-y divide-line/60">
          {snap.memories.map((m) => (
            <li key={m.id} className="flex items-baseline gap-3 py-2.5">
              <div className="min-w-0 flex-1 break-words">
                {m.fact}
                <div className="text-xs text-faint" title={`saved ${m.saved_at}`}>{new Date(m.saved_at).toLocaleDateString()}</div>
              </div>
              <button onClick={() => act({ kind: "forget", id: m.id })} aria-label={`Forget: ${m.fact}`}
                      className="shrink-0 rounded-full px-2 py-1 text-sm text-muted hover:text-strawberry">
                Forget
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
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
    <div className="mt-2 px-1 text-xs text-faint">
      {choosing ? null : "Mute key: "}
      <button onClick={choose} onKeyDown={pressed} onBlur={() => choosing && done(muteKey)}
              className={`rounded px-1.5 py-0.5 ${choosing ? "bg-violet font-medium text-night" : "text-muted hover:bg-raised hover:text-ink"}`}
              title="Turns Umi's mic on or off from any window. Other apps still hear you. Click to change it.">
        {choosing ? "Press the new key" : muteKey ? keyLabel(muteKey) : "none"}
      </button>
      {choosing ? <p className="mt-1 text-muted">{refused ?? "Esc: keep it. Delete: no key. Nothing happens? Another app uses that key."}</p> : null}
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
  const win = (what: "minimize" | "hide") => void import("@tauri-apps/api/window").then(({ getCurrentWindow }) => getCurrentWindow()[what]());
  const chrome = { minimize: () => win("minimize"), close: () => win("hide") };
  if (!snap) return <div data-tauri-drag-region className="flex h-screen items-center justify-center bg-night font-sans text-muted">Connecting to Umi…</div>;
  return (
    <div className="h-screen">
      <Chat snap={snap} level={level} act={act} chrome={chrome} />
    </div>
  );
}
