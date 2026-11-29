// AudioWorklet: microphone → 16 kHz PCM16 mono frames of 320 samples (20 ms, contract section 3).
// Linear resampling from the context's rate; the read position and the last input sample carry over
// between render blocks, so there is no drift or click at block edges.
class PcmFrames extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const o = (options && options.processorOptions) || {};
    this.step = sampleRate / (o.targetRate || 16000);   // input samples per output sample
    this.frame = new Int16Array(o.frameSamples || 320);
    this.fill = 0;
    this.pos = 0;          // read position relative to the current block (may be negative: in `prev`)
    this.prev = 0;         // last sample of the previous block
  }

  push(x) {
    const s = Math.max(-1, Math.min(1, x));
    this.frame[this.fill++] = s < 0 ? s * 0x8000 : s * 0x7fff;
    if (this.fill === this.frame.length) {
      const out = this.frame.slice().buffer;
      this.port.postMessage(out, [out]);
      this.fill = 0;
    }
  }

  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch || ch.length === 0) return true;
    // sample i of the block is ch[i]; sample -1 is this.prev
    while (this.pos < ch.length - 1) {
      const i = Math.floor(this.pos);
      const frac = this.pos - i;
      const a = i < 0 ? this.prev : ch[i];
      const b = ch[i + 1];
      this.push(a + (b - a) * frac);
      this.pos += this.step;
    }
    this.pos -= ch.length;
    this.prev = ch[ch.length - 1];
    return true;
  }
}

registerProcessor("pcm-frames", PcmFrames);
