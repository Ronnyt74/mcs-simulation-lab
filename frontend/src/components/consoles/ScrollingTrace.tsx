"use client";

import { useEffect, useRef } from "react";
import { PlaybackClock } from "@/lib/playback";
import { waveforms, type Channel } from "@/lib/waveformBuffer";

export interface TraceSpec {
  channel: Channel;
  color: string;
  label: string;
}

/** Event markers from a second channel crossing a threshold (e.g. balloon inflation / deflation). */
export interface MarkerSpec {
  channel: Channel;
  threshold: number;
  rise: { color: string; label: string };
  fall: { color: string; label: string };
  /** Shade the trace background while the channel is above the threshold (e.g. balloon inflated). */
  shade?: string;
}

interface Props {
  traces: TraceSpec[];
  unit: string;
  seconds?: number;
  /** Fixed range, or auto-scale to the visible data rounded to `autoStep`. */
  range?: [number, number];
  autoStep?: number;
  minSpan?: number;
  title: string;
  className?: string;
  /** Hide the numeric scale (e.g. ECG, where amplitude labels add nothing). */
  hideScale?: boolean;
  markers?: MarkerSpec;
}

/**
 * Right-to-left scrolling waveform (console style), redrawn every animation frame straight from
 * the shared ring buffers. React renders it once.
 */
export default function ScrollingTrace({ traces, unit, seconds = 5, range, autoStep = 20, minSpan = 40, title, className, hideScale = false, markers }: Props) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const wrap = wrapRef.current!;
    const canvas = canvasRef.current!;
    const ctx = canvas.getContext("2d")!;
    const clock = new PlaybackClock();
    let width = 0;
    let height = 0;
    let shownRange: [number, number] = range ?? [0, minSpan];
    let raf = 0;

    const resize = () => {
      const r = wrap.getBoundingClientRect();
      const dpr = window.devicePixelRatio || 1;
      width = r.width;
      height = r.height;
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    const draw = (now: number) => {
      raf = requestAnimationFrame(draw);
      if (width === 0) return;
      ctx.fillStyle = "#05070a";
      ctx.fillRect(0, 0, width, height);

      const pos = clock.advance(now);
      const sr = waveforms.sampleRate;
      const n = Math.round(seconds * sr);
      const end = pos ? Math.floor(pos.index) : 0;
      const start = end - n;

      if (!range && pos) {
        let lo = Infinity;
        let hi = -Infinity;
        for (const t of traces) {
          for (let i = start; i <= end; i += 2) {
            const v = waveforms.at(t.channel, i);
            if (!Number.isNaN(v)) {
              lo = Math.min(lo, v);
              hi = Math.max(hi, v);
            }
          }
        }
        if (Number.isFinite(lo)) {
          let a = Math.floor(lo / autoStep) * autoStep;
          let b = Math.ceil(hi / autoStep) * autoStep;
          if (b - a < minSpan) {
            const mid = (a + b) / 2;
            a = Math.floor((mid - minSpan / 2) / autoStep) * autoStep;
            b = a + Math.ceil(minSpan / autoStep) * autoStep;
          }
          // Hysteresis: only rescale when data leaves the range or uses < 40% of it.
          const [ca, cb] = shownRange;
          if (lo < ca || hi > cb || hi - lo < 0.4 * (cb - ca)) shownRange = [a, b];
        }
      }
      const [lo, hi] = shownRange;
      const pad = 8;
      const yFor = (v: number) => pad + (1 - (v - lo) / (hi - lo)) * (height - 2 * pad);

      // grid + scale
      ctx.font = "10px ui-monospace, monospace";
      ctx.strokeStyle = "rgba(255,255,255,0.08)";
      ctx.fillStyle = "rgba(255,255,255,0.5)";
      for (const lv of [lo, (lo + hi) / 2, hi]) {
        const y = yFor(lv);
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(width - 34, y);
        ctx.stroke();
        if (!hideScale) ctx.fillText(String(Math.round(lv)), width - 30, y + 3);
      }
      for (let s = 1; s < seconds; s++) {
        const x = ((width - 36) * s) / seconds;
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, height);
        ctx.stroke();
      }

      if (pos && markers) {
        const plotW = width - 36;
        const xAt = (i: number) => ((i - start) / n) * plotW;
        let prev = waveforms.at(markers.channel, start);
        let shadeFrom: number | null = !Number.isNaN(prev) && prev > markers.threshold ? start : null;
        const flushShade = (to: number) => {
          if (shadeFrom !== null && markers.shade) {
            ctx.fillStyle = markers.shade;
            ctx.fillRect(xAt(shadeFrom), 0, xAt(to) - xAt(shadeFrom), height);
          }
        };
        const ticks: { x: number; up: boolean }[] = [];
        for (let i = start + 1; i <= end; i++) {
          const v = waveforms.at(markers.channel, i);
          if (Number.isNaN(v) || Number.isNaN(prev)) {
            prev = v;
            continue;
          }
          if (prev <= markers.threshold && v > markers.threshold) {
            ticks.push({ x: xAt(i), up: true });
            shadeFrom = i;
          } else if (prev > markers.threshold && v <= markers.threshold) {
            ticks.push({ x: xAt(i), up: false });
            flushShade(i);
            shadeFrom = null;
          }
          prev = v;
        }
        flushShade(end);
        ctx.font = "bold 9px ui-sans-serif, system-ui";
        for (const t of ticks) {
          const m = t.up ? markers.rise : markers.fall;
          ctx.strokeStyle = m.color;
          ctx.setLineDash([3, 3]);
          ctx.beginPath();
          ctx.moveTo(t.x, 16);
          ctx.lineTo(t.x, height);
          ctx.stroke();
          ctx.setLineDash([]);
          ctx.fillStyle = m.color;
          ctx.beginPath();
          ctx.moveTo(t.x - 4, height - 1);
          ctx.lineTo(t.x + 4, height - 1);
          ctx.lineTo(t.x, height - 8);
          ctx.fill();
          ctx.fillText(m.label, t.x + 3, height - 10);
        }
      }

      if (pos) {
        ctx.lineWidth = 1.6;
        for (const t of traces) {
          ctx.strokeStyle = t.color;
          ctx.beginPath();
          let pen = false;
          for (let i = start; i <= end; i++) {
            const v = waveforms.at(t.channel, i);
            if (Number.isNaN(v)) {
              pen = false;
              continue;
            }
            const x = ((i - start) / n) * (width - 36);
            const y = yFor(v);
            if (pen) ctx.lineTo(x, y);
            else {
              ctx.moveTo(x, y);
              pen = true;
            }
          }
          ctx.stroke();
        }
      }

      // legend
      ctx.font = "bold 11px ui-sans-serif, system-ui";
      let lx = 6;
      ctx.fillStyle = "rgba(255,255,255,0.75)";
      ctx.fillText(title, lx, 13);
      lx += ctx.measureText(title).width + 10;
      for (const t of traces) {
        ctx.fillStyle = t.color;
        ctx.fillText(t.label, lx, 13);
        lx += ctx.measureText(t.label).width + 8;
      }
    };

    const ro = new ResizeObserver(resize);
    ro.observe(wrap);
    resize();
    raf = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
    // Props are static per mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div ref={wrapRef} className={`relative ${className ?? "h-28"}`}>
      <canvas ref={canvasRef} className="absolute inset-0 h-full w-full" />
    </div>
  );
}
