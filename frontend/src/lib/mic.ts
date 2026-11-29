// Microphone capture in the webview (task B6): getUserMedia with the browser's echo cancellation,
// noise suppression and auto gain (contract section 3), then the pcm-frames worklet makes 20 ms
// PCM16 frames at 16 kHz.
import { FRAME_SAMPLES, MIC_RATE } from "./protocol";

export class Mic {
  private ctx: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private node: AudioWorkletNode | null = null;
  frames = 0;                                  // frames sent since start (for the hidden-window spike)
  level = 0;                                   // RMS of the last frame, 0-1, for a meter

  constructor(private onFrame: (frame: ArrayBuffer) => void) {}

  get on(): boolean {
    return this.ctx !== null;
  }

  async start(): Promise<void> {
    if (this.ctx) return;
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    });
    // Ask for 16 kHz so no resampling is needed; the worklet resamples if the device refuses.
    let ctx: AudioContext;
    try {
      ctx = new AudioContext({ sampleRate: MIC_RATE });
    } catch {
      ctx = new AudioContext();
    }
    try {
      await ctx.audioWorklet.addModule("/pcm-frames.js");
      const source = ctx.createMediaStreamSource(stream);
      const node = new AudioWorkletNode(ctx, "pcm-frames", {
        processorOptions: { targetRate: MIC_RATE, frameSamples: FRAME_SAMPLES },
      });
      node.port.onmessage = (ev: MessageEvent<ArrayBuffer>) => {
        this.frames++;
        const pcm = new Int16Array(ev.data);
        let sum = 0;
        for (let i = 0; i < pcm.length; i++) sum += pcm[i] * pcm[i];
        this.level = Math.sqrt(sum / pcm.length) / 32768;
        this.onFrame(ev.data);
      };
      source.connect(node);
      const mute = ctx.createGain();          // keeps the graph pulling without playing the mic back
      mute.gain.value = 0;
      node.connect(mute).connect(ctx.destination);
      this.node = node;
      this.ctx = ctx;
      this.stream = stream;
      this.frames = 0;
    } catch (err) {
      stream.getTracks().forEach((t) => t.stop());
      await ctx.close();
      throw err;
    }
  }

  async stop(): Promise<void> {
    this.node?.disconnect();
    this.stream?.getTracks().forEach((t) => t.stop());
    await this.ctx?.close();
    this.ctx = null;
    this.stream = null;
    this.node = null;
    this.level = 0;
  }
}
