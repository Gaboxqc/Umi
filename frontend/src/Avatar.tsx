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
}) {
  const area = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const { httpBase, analyser, handle } = props;

  useEffect(() => {
    let cancelled = false;
    let stage: Live2DStage | null = null;
    let director: AvatarDirector | null = null;
    (async () => {
      try {
        const info = (await (await fetch(`${httpBase}/avatar`)).json()) as AvatarInfo;
        if (!info.ok) throw new Error(info.reason);
        if (cancelled || !canvas.current || !area.current) return;
        stage = await Live2DStage.create(canvas.current, area.current, info, httpBase);
        if (cancelled) return stage.destroy();
        stage.listenTo(analyser);
        director = new AvatarDirector(stage, info.banks);
        handle.current = { director, stage };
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
  }, [httpBase, analyser, handle]);

  return (
    <div ref={area} className="relative h-full w-full overflow-hidden" title={problem ?? undefined}>
      <canvas ref={canvas} className={problem ? "hidden" : "absolute inset-0"} />
      {problem || loading ? (
        <div className="flex h-full flex-col items-center justify-center gap-2 p-4 text-center">
          <span className="text-7xl" aria-label={props.emotion}>{FACES[props.emotion] ?? "🙂"}</span>
          {problem ? <span className="text-xs text-slate-500">No Live2D face: {problem}</span> : null}
          {loading && !problem ? <span className="text-xs text-slate-500">Loading her face…</span> : null}
        </div>
      ) : null}
    </div>
  );
}
