// Adapted from OpenAmika ui/live2d-engine.js (Pixi stage, model loading, placement, expressions, lip sync)
// (MIT, (c) 2026 MekaHime Inc.)
//
// Her Live2D model on a canvas (Stage D). The renderer is PixiJS 6.5.8 (legacy) + pixi-live2d-display
// 0.4.0 on Live2D's Cubism Core, loaded as plain scripts from /live2d/ (copied there by
// tools/stage_d/setup_avatar.py, never from a CDN). The model's files come from the core
// (GET /avatar/files/..., contract section 3).
import type { AvatarInfo } from "./banks";
import type { Rig } from "./director";
import { LipSync, type Mouth } from "./lipsync";

/* eslint-disable @typescript-eslint/no-explicit-any */
declare global {
  interface Window {
    PIXI?: any;
    Live2DCubismCore?: unknown;
  }
}

const SCRIPTS = ["live2dcubismcore.min.js", "pixi-legacy.min.js", "cubism4.min.js"];   // in this order

function loadScript(src: string): Promise<void> {
  return new Promise((resolve, reject) => {
    if (document.querySelector(`script[data-live2d="${src}"]`)) return resolve();
    const el = document.createElement("script");
    el.src = src;
    el.async = false;
    el.dataset.live2d = src;
    el.onload = () => resolve();
    el.onerror = () => reject(new Error(`couldn't load ${src} (run tools\\stage_d\\setup_avatar.py)`));
    document.head.appendChild(el);
  });
}

export async function loadRuntime(base = "/live2d/"): Promise<any> {
  for (const s of SCRIPTS) await loadScript(base + s);
  const PIXI = window.PIXI;
  if (!PIXI?.live2d?.Live2DModel) throw new Error("pixi-live2d-display didn't load");
  PIXI.live2d.config.expressionFadingDuration = 500;
  return PIXI;
}

type Ready = Extract<AvatarInfo, { ok: true }>;

export class Live2DStage implements Rig {
  private model: any;
  private lips: LipSync | null = null;
  private analyser: AnalyserNode | null = null;
  private bins: Uint8Array | null = null;
  private mouth: Mouth = { open: 0, form: 0 };
  /** True while her audio plays: then the mouth follows it, otherwise the motions move it. */
  talking = false;
  private expression = false;                        // an expression is on: it owns the mouth's shape
  private eyes: number | null = null;                 // held eyelids (sleepy), or null for her own blinks
  private resize = new ResizeObserver(() => this.place());
  frames = 0;                                          // drawn frames, for the fps check (D5)

  private constructor(private app: any, private area: HTMLElement, private info: Ready) {}

  /** Load her model into ``canvas``, sized to ``area``. ``httpBase`` is the core (http://127.0.0.1:8765). */
  static async create(canvas: HTMLCanvasElement, area: HTMLElement, info: Ready, httpBase: string): Promise<Live2DStage> {
    const PIXI = await loadRuntime();
    const app = new PIXI.Application({
      view: canvas, autoStart: true, backgroundAlpha: 0,
      width: area.clientWidth || 400, height: area.clientHeight || 600,
      resolution: window.devicePixelRatio || 1, autoDensity: true, antialias: true,
      powerPreference: "high-performance",
    });
    app.ticker.maxFPS = 60;
    const stage = new Live2DStage(app, area, info);
    stage.model = await PIXI.live2d.Live2DModel.from(httpBase + info.model3_url, { autoInteract: false });
    stage.model.anchor.set(0.5, 0.5);
    app.stage.addChild(stage.model);
    stage.hookMouth();
    stage.place();
    stage.resize.observe(area);
    app.ticker.add(() => stage.frame());
    return stage;
  }

  /** Her mouth follows what this analyser hears (the player's output). */
  listenTo(analyser: AnalyserNode): void {
    this.analyser = analyser;
    this.bins = new Uint8Array(analyser.frequencyBinCount);
    this.lips = new LipSync(analyser.context.sampleRate);
  }

  // ------------------------------------------------------------------ Rig

  playMotion(name: string): boolean {
    const mm = this.model?.internalModel?.motionManager;
    const groups = Object.keys(mm?.definitions ?? {});
    for (const g of groups) {
      const idx = (mm.definitions[g] as { File?: string }[]).findIndex((d) => {
        const f = (d.File ?? "").split("/").pop() ?? "";
        return f === `${name}.motion3.json`;
      });
      if (idx >= 0) {
        void this.model.motion(g, idx, 3);                   // 3 = FORCE: the new sentence wins
        return true;
      }
    }
    return false;
  }

  motionPlaying(): boolean {
    const mm = this.model?.internalModel?.motionManager;
    return mm ? !mm.isFinished() : false;
  }

  setExpressions(names: string[]): void {
    const em = this.model?.internalModel?.motionManager?.expressionManager;
    if (!em) return;
    this.expression = false;
    if (!names.length) {
      try { em.resetExpression(); } catch { /* no expression yet */ }
      return;
    }
    const defs: { Name?: string; File?: string }[] = em.definitions ?? [];
    const idx = defs.findIndex((d) => d.Name === names[0] || (d.File ?? "").endsWith(`${names[0]}.exp3.json`));
    if (idx >= 0) {
      em.setExpression(idx);
      this.expression = true;
    }
  }

  look(x: number, y: number): void {
    // pixi-live2d-display turns the focus into head, eyes and body angles, easing there on its own.
    this.model?.internalModel?.focusController?.focus(x, y);
  }

  setEyes(open: number | null): void {
    this.eyes = open;
  }

  // ------------------------------------------------------------------ drawing

  private hookMouth(): void {
    const im = this.model.internalModel;
    const core = im.coreModel;
    const openId = this.info.config.mouth_open_param ?? "ParamMouthOpenY";
    const formId = this.info.config.mouth_form_param ?? "ParamMouthForm";
    const hasForm = core.getParameterIndex?.(formId) >= 0;
    const lids = ["ParamEyeLOpen", "ParamEyeROpen"].filter((id) => core.getParameterIndex?.(id) >= 0);
    // After motions, before the model updates: the audio's mouth wins over the motion's while she speaks.
    im.on("beforeModelUpdate", () => {
      if (this.eyes !== null) for (const id of lids) core.setParameterValueById(id, this.eyes);
      if (!this.lips || (!this.talking && this.mouth.open < 0.01)) return;
      core.setParameterValueById(openId, this.mouth.open);
      if (hasForm && !this.expression) core.setParameterValueById(formId, this.mouth.form);   // keep a smile or pout
    });
  }

  private frame(): void {
    this.frames++;
    if (this.analyser && this.bins && this.lips) {
      this.analyser.getByteFrequencyData(this.bins as Uint8Array<ArrayBuffer>);
      this.mouth = this.lips.update(this.bins);
    }
  }

  private place(): void {
    const w = this.area.clientWidth, h = this.area.clientHeight;
    if (!this.model || w < 1 || h < 1) return;
    this.app.renderer.resize(w, h);
    const scale = (h * (this.info.config.scale ?? 0.85)) / (this.model.height / this.model.scale.y);
    this.model.scale.set(scale, scale);
    this.model.x = w / 2;
    this.model.y = h / 2;
  }

  destroy(): void {
    this.resize.disconnect();
    try { this.app.destroy(false, { children: true }); } catch { /* already gone */ }
  }
}
