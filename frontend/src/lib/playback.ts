import { waveforms } from "@/lib/waveformBuffer";

const LATENCY_SECONDS = 0.2;

/**
 * Smooth playback position (absolute sample index) for canvases. Runs at the sample rate and is
 * steered gently towards (newest sample - latency), absorbing WebSocket jitter.
 */
export class PlaybackClock {
  position: number | null = null;
  private lastMs = performance.now();

  /** Advance to `now`; returns the playback index, or null before any data. Sets `jumped` on resync. */
  advance(now: number): { index: number; jumped: boolean } | null {
    const dt = Math.min(0.1, (now - this.lastMs) / 1000);
    this.lastMs = now;
    if (waveforms.written === 0) return null;
    const sr = waveforms.sampleRate;
    const sinceArrival = (now - waveforms.lastArrivalMs) / 1000;
    const target = Math.min(waveforms.written - 1, waveforms.written - LATENCY_SECONDS * sr + sinceArrival * sr);
    if (this.position === null || Math.abs(target - this.position) > sr) {
      this.position = target;
      return { index: target, jumped: true };
    }
    this.position += dt * sr + (target - this.position) * 0.05;
    return { index: Math.min(this.position, waveforms.written - 1), jumped: false };
  }

  reset(): void {
    this.position = null;
  }
}
