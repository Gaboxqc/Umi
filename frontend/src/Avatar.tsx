// Her face (Stage D): the Live2D model when the core has one, else the emoji face and why.
import { useEffect, useRef, useState } from "react";
import type { AvatarInfo } from "./lib/avatar/banks";
import { AvatarDirector } from "./lib/avatar/director";
import { Live2DStage } from "./lib/avatar/live2d";
import type { Emotion } from "./lib/protocol";

const FACES: Record<Emotion, string> = {
  neutral: "🙂", happy: "😊", excited: "🤩", teasing: "😏", affectionate: "🥰",
  flustered: "😳", surprised: "😮", sad: "😢", worried: "😟", annoyed: "😤",
};

export interface AvatarHandle {
  director: AvatarDirector | null;
  stage: Live2DStage | null;
}

export function Avatar(props: {
  httpBase: string;
  analyser: AnalyserNode;
  emotion: Emotion;                    // the fallback face shows the core's latest emotion
  handle: React.MutableRefObject<AvatarHandle>;
  onCredit?: (credit: string | null) => void;   // the credit line of the model that loaded
  view?: { zoom: number; dx: number; dy: number };   // her zoom and framing (Stage E)
}) {
  const area = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [fps, setFps] = useState<{ now: number; speaking: number | null } | null>(null);
  const { httpBase, analyser, handle, onCredit, view } = props;
  const viewRef = useRef(view);
  viewRef.current = view;
  useEffect(() => {
    if (view) handle.current.stage?.setView(view);
  }, [view, handle]);

  // D5: frames per second, now and the lowest second while she spoke (shown in `npm run tauri dev` only).
  useEffect(() => {
    if (!import.meta.env.DEV) return;
    let last = -1, low: number | null = null;
    const timer = setInterval(() => {
      const stage = handle.current.stage;
      if (!stage) return;
      const now = last < 0 ? 0 : stage.frames - last;
      last = stage.frames;
      if (stage.talking && now > 0) low = low === null ? now : Math.min(low, now);
      setFps({ now, speaking: low });
    }, 1000);
    return () => clearInterval(timer);
  }, [handle]);

  useEffect(() => {
    let cancelled = false;
    let stage: Live2DStage | null = null;
    let director: AvatarDirector | null = null;
    (async () => {
      try {
        // Stage E (S5): the app may start the core itself, ~40-60 s before /avatar answers: keep asking until then.
        let reply: Response | null = null;
        for (let tries = 0; !reply; tries++) {
          try {
            reply = await fetch(`${httpBase}/avatar`);
          } catch (err) {
            if (cancelled) return;
            if (tries >= 400) throw err;                 // about 20 minutes: a slow disk takes 4 or more
            await new Promise((r) => setTimeout(r, 3000));
            if (cancelled) return;
          }
        }
        const info = (await reply.json()) as AvatarInfo;
        if (!info.ok) throw new Error(info.reason);
        if (cancelled || !canvas.current || !area.current) return;
        stage = await Live2DStage.create(canvas.current, area.current, info, httpBase);
        if (cancelled) return stage.destroy();
        stage.listenTo(analyser);
        if (viewRef.current) stage.setView(viewRef.current);
        director = new AvatarDirector(stage, info.banks);
        handle.current = { director, stage };
        onCredit?.(info.config.credit ?? null);
        setProblem(null);
      } catch (err) {
        if (!cancelled) setProblem((err as Error).message || String(err));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
      director?.stop();
      stage?.destroy();
      handle.current = { director: null, stage: null };
    };
  }, [httpBase, analyser, handle, onCredit]);

  return (
    <div ref={area} className="relative h-full w-full overflow-hidden" title={problem ?? undefined}>
      <canvas ref={canvas} className={problem ? "hidden" : "absolute inset-0"} />
      {fps && !problem ? (
        <span className="absolute bottom-1 left-2 text-[10px] text-muted" title="frames per second (dev build only)">
          {fps.now} fps{fps.speaking !== null ? ` · lowest while speaking ${fps.speaking}` : ""}
        </span>
      ) : null}
      {problem || loading ? (
        <div className="flex h-full flex-col items-center justify-center gap-2 p-4 text-center">
          <span className="text-7xl" aria-label={props.emotion}>{FACES[props.emotion] ?? "🙂"}</span>
          {problem ? <span className="rounded-full bg-night px-3 py-1 text-xs text-muted">No Live2D face: {problem}</span> : null}
          {loading && !problem ? <span className="rounded-full bg-night px-3 py-1 text-xs text-muted">Loading her face…</span> : null}
        </div>
      ) : null}
    </div>
  );
}
