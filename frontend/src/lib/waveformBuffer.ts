// Mutable ring buffers for 125 Hz waveform samples. Written by the WebSocket handler and read
// by the canvas render loop directly, never through React state, so streaming causes no renders.

export const CHANNELS = ["ecg", "abp", "pap", "cvp", "lvp", "placement", "motor", "balloon", "bvol", "hm3flow", "hm3power", "lvv", "rvv", "rvp", "aof", "mvf", "paw", "vflow", "vvol", "rpplace", "rpmotor", "rvadflow", "tlvadflow", "rav", "lav", "tvf", "pvf", "lap", "aop", "mrf", "pvin", "svin", "vsdf", "lvdev"] as const;
export type Channel = (typeof CHANNELS)[number];

const CAPACITY = 125 * 20; // 20 s of samples per channel

export class WaveformBuffers {
  sampleRate = 125;
  /** Total samples ever written (index of the next sample). */
  written = 0;
  /** performance.now() when sample `written` would be due; used to pace playback. */
  lastArrivalMs = 0;
  private data = Object.fromEntries(CHANNELS.map((c) => [c, new Float32Array(CAPACITY)])) as Record<
    Channel,
    Float32Array
  >;

  /** Channels missing from a chunk (e.g. no microaxial pump in place) are stored as gaps (NaN). */
  push(chunk: Partial<Record<Channel, number[] | null>>, sampleRate: number): void {
    this.sampleRate = sampleRate;
    const n = chunk.ecg?.length ?? 0;
    for (let i = 0; i < n; i++) {
      const slot = (this.written + i) % CAPACITY;
      for (const ch of CHANNELS) {
        const v = chunk[ch]?.[i];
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
