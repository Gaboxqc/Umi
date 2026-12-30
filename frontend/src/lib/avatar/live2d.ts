// Adapted from OpenAmika ui/live2d-engine.js (Pixi stage, model loading, placement, expressions, lip sync)
// (MIT, (c) 2026 MekaHime Inc.)
//
// Her Live2D model on a canvas (Stage D). The renderer is PixiJS 6.5.8 (legacy) + pixi-live2d-display
// 0.4.0 on Live2D's Cubism Core, loaded as plain scripts from /live2d/ (copied there by
// tools/stage_d/setup_avatar.py, never from a CDN). The model's files come from the core
// (GET /avatar/files/..., contract section 3).
import type { Emotion } from "../protocol";
import type { AvatarInfo } from "./banks";
import type { PoseKind, Rig } from "./director";
import { LipSync, type Mouth } from "./lipsync";

const HIT_SLOP = 6;                                    // px around her that still count as her (E1)
const HIT_ALPHA = 24;                                  // 0-255: fainter pixels (soft edges, shadow) are not her

/* eslint-disable @typescript-eslint/no-explicit-any */
declare global {
  interface Window {
    PIXI?: any;
    Live2DCubismCore?: unknown;
  }
}

const SCRIPTS = ["live2dcubismcore.min.js", "pixi-legacy.min.js", "cubism4.min.js"];   // in this order

// Her body language on top of the motions (Stage D, Gabox's 3.5/5: more movement, bigger faces, react
// while you talk, a clearer thinking look). Standard Cubism parameter ids, so any model gets it; an id the
// model doesn't have is skipped. ``add`` is added to what the motion set (angles, in degrees), ``set`` is
// blended in with its weight (0..1).
type Layer = { add?: Record<string, number>; set?: Record<string, [number, number]> };
const FEEL: Partial<Record<Emotion, Layer>> = {
  happy: { set: { ParamEyeLSmile: [1, 0.8], ParamEyeRSmile: [1, 0.8], ParamBrowLY: [0.4, 0.6], ParamBrowRY: [0.4, 0.6] } },
  excited: { add: { ParamAngleY: 5, ParamBodyAngleY: 3 },
             set: { ParamEyeLSmile: [1, 0.6], ParamEyeRSmile: [1, 0.6], ParamBrowLY: [0.8, 0.8], ParamBrowRY: [0.8, 0.8] } },
  teasing: { add: { ParamAngleZ: 8, ParamAngleX: 5 },
             set: { ParamEyeLSmile: [1, 0.9], ParamBrowLY: [0.5, 0.7], ParamBrowRY: [-0.2, 0.5] } },
  affectionate: { add: { ParamAngleZ: -6, ParamBodyAngleZ: -3 },
                  set: { ParamEyeLSmile: [1, 0.8], ParamEyeRSmile: [1, 0.8], ParamCheek: [1, 0.9] } },
  flustered: { add: { ParamAngleY: -8, ParamAngleX: -6 },
               set: { ParamCheek: [1, 1], ParamEyeLSmile: [0.6, 0.5], ParamEyeRSmile: [0.6, 0.5] } },
  surprised: { add: { ParamAngleY: 6, ParamBodyAngleY: -3 },
               set: { ParamBrowLY: [1, 1], ParamBrowRY: [1, 1], ParamEyeLOpen: [1.2, 0.7], ParamEyeROpen: [1.2, 0.7] } },
  sad: { add: { ParamAngleY: -9, ParamBodyAngleY: -3 },
         set: { ParamBrowLY: [-0.8, 0.9], ParamBrowRY: [-0.8, 0.9], ParamBrowLForm: [-1, 0.9], ParamBrowRForm: [-1, 0.9],
                ParamEyeLOpen: [0.7, 0.5], ParamEyeROpen: [0.7, 0.5] } },
  worried: { add: { ParamAngleZ: 5, ParamAngleY: -4 },
             set: { ParamBrowLY: [0.3, 0.8], ParamBrowRY: [0.3, 0.8], ParamBrowLForm: [-0.8, 0.8], ParamBrowRForm: [-0.8, 0.8] } },
  annoyed: { add: { ParamAngleZ: -6, ParamAngleY: -3 },
             set: { ParamBrowLY: [-0.5, 0.9], ParamBrowRY: [-0.5, 0.9], ParamBrowLForm: [1, 0.9], ParamBrowRForm: [1, 0.9] } },
};
const STATE_LAYER: Partial<Record<PoseKind, Layer>> = {
  listening: { add: { ParamAngleZ: 4, ParamBodyAngleX: 2 },
               set: { ParamEyeLSmile: [0.5, 0.5], ParamEyeRSmile: [0.5, 0.5], ParamBrowLY: [0.3, 0.5], ParamBrowRY: [0.3, 0.5] } },
  thinking: { add: { ParamAngleZ: -12, ParamBodyAngleZ: -4 },
              set: { ParamBrowLY: [0.9, 0.9], ParamBrowRY: [0.2, 0.7], ParamEyeLOpen: [0.8, 0.5], ParamEyeROpen: [0.8, 0.5] } },
};
const NOD_S = 0.7;                                   // one nod, seconds
const NOD_DEG = 10;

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
  private kind: PoseKind = "idle";
  private feel: Emotion | null = null;
  private blend = 0;                                   // 0 → 1 as a new pose fades in
  private env = 0;                                     // her voice's loudness, smoothed (head bob)
  private nodAt = -1;                                  // when the last nod started (s)
  private nextNod = 0;
  private clock = 0;                                   // seconds since the model loaded
  private lastMs = 0;
  private resize = new ResizeObserver(() => this.place());
  frames = 0;                                          // drawn frames, for the fps check (D5)
  private probe: { x: number; y: number; answer: (hit: boolean) => void } | null = null;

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
    // After the frame is drawn (UTILITY runs after the renderer's LOW): answer a hit test (E1).
    app.ticker.add(() => stage.readProbe(), undefined, PIXI.UPDATE_PRIORITY?.UTILITY ?? -50);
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

  pose(kind: PoseKind, feel: Emotion | null): void {
    if (kind === this.kind && feel === this.feel) return;
    this.kind = kind;
    this.feel = feel;
    this.blend = 0;
    if (kind === "listening") this.nextNod = this.clock + 0.6;    // a first nod soon after you start
  }

  nod(): void {
    if (this.clock - this.nodAt > NOD_S) this.nodAt = this.clock;
  }

  // ------------------------------------------------------------------ drawing

  private hookMouth(): void {
    const im = this.model.internalModel;
    const core = im.coreModel;
    const openId = this.info.config.mouth_open_param ?? "ParamMouthOpenY";
    const formId = this.info.config.mouth_form_param ?? "ParamMouthForm";
    const hasForm = core.getParameterIndex?.(formId) >= 0;
    const lids = ["ParamEyeLOpen", "ParamEyeROpen"].filter((id) => core.getParameterIndex?.(id) >= 0);
    const has = new Map<string, boolean>();
    const ok = (id: string) => {
      if (!has.has(id)) has.set(id, core.getParameterIndex?.(id) >= 0);
      return has.get(id)!;
    };
    const add = (id: string, v: number) => { if (ok(id)) core.addParameterValueById(id, v); };
    const mix = (id: string, v: number, w: number) => { if (ok(id) && w > 0) core.setParameterValueById(id, v, w); };
    const layer = (l: Layer | undefined, k: number) => {
      if (!l) return;
      for (const [id, v] of Object.entries(l.add ?? {})) add(id, v * k);
      for (const [id, [v, w]] of Object.entries(l.set ?? {})) mix(id, v, w * k);
    };
    // After motions, before the model updates: the audio's mouth wins over the motion's while she speaks.
    im.on("beforeModelUpdate", () => {
      const nowMs = performance.now();
      const dt = this.lastMs ? Math.min(0.1, (nowMs - this.lastMs) / 1000) : 0;
      this.lastMs = nowMs;
      this.clock += dt;
      const t = this.clock;
      this.blend += (1 - this.blend) * Math.min(1, dt * 3);          // ~0.5 s fade into a new pose
      this.env += ((this.talking ? this.mouth.open : 0) - this.env) * Math.min(1, dt * 10);
      if (this.kind === "speaking") {
        // She moves while she talks: a slow sway, and her head follows the stress of her voice.
        add("ParamAngleX", 6 * Math.sin(t * 0.8));
        add("ParamAngleY", 10 * this.env + 3 * Math.sin(t * 1.9));
        add("ParamAngleZ", 5 * Math.sin(t * 0.55 + 1));
        add("ParamBodyAngleX", 4 * Math.sin(t * 0.5));
        add("ParamBodyAngleZ", 3 * Math.sin(t * 0.43 + 2));
        add("ParamBodyAngleY", 3 * this.env);
      }
      if (this.kind === "listening" && t >= this.nextNod) {
        this.nod();
        this.nextNod = t + 2 + Math.random() * 1.8;
      }
      const sinceNod = this.nodAt < 0 ? NOD_S : t - this.nodAt;
      if (sinceNod < NOD_S) add("ParamAngleY", -NOD_DEG * Math.sin((Math.PI * sinceNod) / NOD_S));
      layer(STATE_LAYER[this.kind], this.blend);
      if (this.feel) layer(FEEL[this.feel], this.blend);
      if (this.kind === "listening" && !this.expression && hasForm) mix(formId, 0.6, 0.6 * this.blend);   // a small smile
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

  /**
   * Is her figure drawn at (x, y), in CSS pixels of the area, or within a few pixels of it? Answered
   * right after the next frame is drawn, from the canvas's alpha (E1 click-through outside her figure).
   */
  hitTest(x: number, y: number): Promise<boolean> {
    return new Promise((answer) => {
      this.probe?.answer(false);
      this.probe = { x, y, answer };
    });
  }

  private readProbe(): void {
    const probe = this.probe;
    if (!probe) return;
    this.probe = null;
    try {
      const gl: WebGLRenderingContext = this.app.renderer.gl;
      const res: number = this.app.renderer.resolution ?? 1;
      const r = Math.max(1, Math.round(HIT_SLOP * res));
      const cx = Math.round(probe.x * res), cy = gl.drawingBufferHeight - 1 - Math.round(probe.y * res);
      const x0 = Math.max(0, cx - r), y0 = Math.max(0, cy - r);
      const w = Math.min(gl.drawingBufferWidth, cx + r + 1) - x0, h = Math.min(gl.drawingBufferHeight, cy + r + 1) - y0;
      if (w < 1 || h < 1) return probe.answer(false);
      const px = new Uint8Array(w * h * 4);
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.readPixels(x0, y0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, px);
      for (let i = 3; i < px.length; i += 4) if (px[i] > HIT_ALPHA) return probe.answer(true);
      probe.answer(false);
    } catch {
      probe.answer(true);                              // can't tell: keep her clickable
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
    this.probe?.answer(false);
    this.probe = null;
    try { this.app.destroy(false, { children: true }); } catch { /* already gone */ }
  }
}
