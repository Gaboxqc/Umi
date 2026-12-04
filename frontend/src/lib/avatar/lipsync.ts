// Adapted from OpenAmika ui/live2d-engine.js (updateLipSyncFromWS, detectVowelFromFormants) (MIT, (c) 2026 MekaHime Inc.)
//
// Her mouth from the audio actually playing (contract section 1, Stage D task D3): loudness opens it,
// the formant bands pick a vowel shape (A I U E O). No phoneme data needed. Silence closes it.

export interface Mouth {
  open: number;                         // 0..1  → ParamMouthOpenY
  form: number;                         // -1..1 → ParamMouthForm
}

const VOWELS = {
  A: { open: 1.0, form: 0.0 },
  I: { open: 0.35, form: 1.0 },
  U: { open: 0.45, form: -1.0 },
  E: { open: 0.6, form: 0.6 },
  O: { open: 0.8, form: -0.6 },
} as const;
type Vowel = keyof typeof VOWELS;

/** The vowel shape of one analyser frame (byte frequency data, fftSize = 2 x bins). */
export function vowelOf(bins: Uint8Array, sampleRate: number): { vowel: Vowel | "silence"; open: number; form: number } {
  let total = 0;
  for (let i = 0; i < bins.length; i++) total += bins[i];
  if (total < 10) return { vowel: "silence", open: 0, form: 0 };
  const hz = sampleRate / (bins.length * 2);
  const band = (lo: number, hi: number) => {
    const a = Math.floor(lo / hz), b = Math.ceil(hi / hz);
    let v = 0;
    for (let i = a; i < Math.min(b, bins.length); i++) v += bins[i];
    return v / Math.max(1, b - a);
  };
  const f1l = band(200, 400), f1m = band(400, 650), f1h = band(650, 900);
  const f2l = band(700, 1200), f2m = band(1200, 2000), f2h = band(2000, 2800);
  const sum = f1l + f1m + f1h + f2l + f2m + f2h;
  if (sum < 10) return { vowel: "silence", open: 0, form: 0 };
  const n = (v: number) => v / sum;
  const scores: Record<Vowel, number> = {
    A: n(f1h) * 2 + n(f2m) * 1.5, I: n(f1l) * 2 + n(f2h) * 2, U: n(f1l) * 1.8 + n(f2l) * 2,
    E: n(f1m) * 1.8 + n(f2m) * 1.5, O: n(f1m) * 1.5 + n(f2l) * 1.8,
  };
  let best: Vowel = "A";
  for (const v of Object.keys(scores) as Vowel[]) if (scores[v] > scores[best]) best = v;
  return { vowel: best, ...VOWELS[best] };
}

export class LipSync {
  private last: Mouth = { open: 0, form: 0 };

  constructor(private sampleRate: number, private sensitivity = 1.5, private smoothing = 0.5) {}

  /** One frame: the mouth to draw, smoothed with the previous frame. */
  update(bins: Uint8Array): Mouth {
    let sq = 0;
    for (let i = 0; i < bins.length; i++) {
      const x = bins[i] / 255;
      sq += x * x;
    }
    const rms = Math.sqrt(sq / Math.max(1, bins.length));
    const loud = Math.min(1, rms * 4 * this.sensitivity);
    const v = vowelOf(bins, this.sampleRate);
    const s = this.smoothing;
    this.last = { open: this.last.open * s + v.open * loud * (1 - s), form: this.last.form * s + v.form * loud * (1 - s) };
    if (this.last.open < 0.01) this.last = { open: 0, form: this.last.form * s };
    return this.last;
  }
}
