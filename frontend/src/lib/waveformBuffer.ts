// Mutable ring buffers for 125 Hz waveform samples. Written by the WebSocket handler and read
// by the canvas render loop directly, never through React state, so streaming causes no renders.

export const CHANNELS = ["ecg", "abp", "pap", "cvp"] as const;
export type Channel = (typeof CHANNELS)[number];

const CAPACITY = 125 * 20; // 20 s of samples per channel

export class WaveformBuffers {
  sampleRate = 125;
  /** Total samples ever written (index of the next sample). */
  written = 0;
  /** performance.now() when sample `written` would be due; used to pace playback. */
  lastArrivalMs = 0;
  private data: Record<Channel, Float32Array> = {
    ecg: new Float32Array(CAPACITY),
    abp: new Float32Array(CAPACITY),
    pap: new Float32Array(CAPACITY),
    cvp: new Float32Array(CAPACITY),
  };

  push(chunk: Record<Channel, number[]>, sampleRate: number): void {
    this.sampleRate = sampleRate;
    const n = chunk.ecg.length;
    for (let i = 0; i < n; i++) {
      const slot = (this.written + i) % CAPACITY;
      for (const ch of CHANNELS) {
        const v = chunk[ch][i];
        this.data[ch][slot] = v === undefined ? NaN : v;
      }
    }
    this.written += n;
    this.lastArrivalMs = performance.now();
  }

  /** Sample at absolute index (must be within the last CAPACITY samples). */
  at(ch: Channel, index: number): number {
    if (index < 0 || index >= this.written || index < this.written - CAPACITY) return NaN;
    return this.data[ch][index % CAPACITY];
  }

  reset(): void {
    this.written = 0;
  }
}

export const waveforms = new WaveformBuffers();
