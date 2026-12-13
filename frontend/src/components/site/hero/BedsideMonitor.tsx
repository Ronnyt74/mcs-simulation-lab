"use client";

import { useEffect, useRef } from "react";

/**
 * Hero artwork, centre: a bedside monitor with live sweeping ECG, arterial and pleth traces drawn on
 * a <canvas> with requestAnimationFrame. The traces are decorative (a fixed VA-ECMO + microaxial pump picture
 * with a narrowed pulse pressure), not driven by the engine. Static frame for reduced motion.
 */

const HR = 92;
const SWEEP_S = 4; // seconds of trace across the screen

function gauss(t: number, mu: number, sigma: number) {
  return Math.exp(-((t - mu) ** 2) / (2 * sigma * sigma));
}

/** Synthetic waveforms, phase 0..1 within one beat; values roughly -1..1. */
function ecg(p: number) {
  return 0.12 * gauss(p, 0.12, 0.025) - 0.12 * gauss(p, 0.215, 0.008) + 1.0 * gauss(p, 0.235, 0.01) - 0.25 * gauss(p, 0.255, 0.01) + 0.25 * gauss(p, 0.48, 0.045);
}
function art(p: number) {
  const q = (p - 0.27 + 1) % 1;
  const up = q < 0.12 ? Math.sin((q / 0.12) * (Math.PI / 2)) : 1;
  const decay = q < 0.12 ? 1 : Math.exp(-(q - 0.12) * 2.4);
  const notch = -0.12 * gauss(q, 0.34, 0.015) + 0.06 * gauss(q, 0.38, 0.03);
  return up * decay + notch;
}
function pleth(p: number) {
  const q = (p - 0.36 + 1) % 1;
  return gauss(q, 0.16, 0.08) + 0.35 * gauss(q, 0.42, 0.07);
}

type Trace = { color: string; fn: (p: number) => number; gain: number };
const TRACES: Trace[] = [
  { color: "#34d399", fn: ecg, gain: 0.8 },
  { color: "#f87171", fn: art, gain: 0.7 },
  { color: "#38bdf8", fn: pleth, gain: 0.7 },
];

export default function BedsideMonitor() {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let w = 0;
    let h = 0;
    let prevX = 0;
    let prevY: number[] = [];
    let raf = 0;
    const beat = 60 / HR;

    const resize = () => {
      const dpr = window.devicePixelRatio || 1;
      const r = canvas.getBoundingClientRect();
      w = r.width;
      h = r.height;
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.fillStyle = "#04070a";
      ctx.fillRect(0, 0, w, h);
      // Fill one full sweep so the screen is never empty after a resize.
      prevY = [];
      prevX = 0;
      if (w > 0) plot(0, SWEEP_S * 0.999);
      prevY = [];
    };
    const yOf = (i: number, t: number) => {
      const band = h / TRACES.length;
      const p = (t % beat) / beat;
      return band * i + band * 0.58 - TRACES[i].fn(p) * TRACES[i].gain * band * 0.42;
    };
    const plot = (t0: number, t1: number) => {
      // Draw the segment from time t0 to t1 at its sweep position.
      const x0 = ((t0 % SWEEP_S) / SWEEP_S) * w;
      const x1 = Math.max(x0, ((t1 % SWEEP_S) / SWEEP_S) * w);
      ctx.fillStyle = "#04070a";
      ctx.fillRect(x0, 0, x1 - x0 + 14, h); // erase bar ahead of the pen
      ctx.lineWidth = 1.7;
      ctx.lineJoin = "round";
      const steps = Math.max(2, Math.ceil(x1 - x0));
      TRACES.forEach((tr, i) => {
        ctx.strokeStyle = tr.color;
        ctx.shadowColor = tr.color;
        ctx.shadowBlur = 4;
        ctx.beginPath();
        for (let s = 0; s <= steps; s++) {
          const x = x0 + ((x1 - x0) * s) / steps;
          const t = t0 + ((t1 - t0) * s) / steps;
          const y = yOf(i, t);
          if (s === 0) ctx.moveTo(x, prevY[i] !== undefined && Math.abs(prevX - x0) < 2 ? prevY[i] : y);
          else ctx.lineTo(x, y);
          if (s === steps) prevY[i] = y;
        }
        ctx.stroke();
      });
      ctx.shadowBlur = 0;
      prevX = x1;
    };

    const ro = new ResizeObserver(resize);
    ro.observe(canvas);

    resize();
    if (reduced) return () => ro.disconnect();
    const start = performance.now() / 1000;
    let last = 0;
    const loop = () => {
      const t = performance.now() / 1000 - start;
      if (t > last) {
        const wrap = Math.ceil(last / SWEEP_S + 1e-9) * SWEEP_S;
        if (t >= wrap) {
          plot(last, wrap - 1e-4);
          prevX = 0;
          prevY = [];
          plot(wrap, t);
        } else plot(last, t);
      }
      last = t;
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, []);

  return (
    <div className="relative">
      {/* Monitor bezel */}
      <div className="relative rounded-[22px] bg-gradient-to-b from-[#3a4049] to-[#16191d] p-2.5 shadow-[0_30px_60px_-20px_rgba(11,42,85,0.55)] ring-1 ring-black/40">
        <div className="mb-1.5 flex items-center justify-between px-1.5 text-[9px] font-semibold uppercase tracking-[0.18em] text-white/45">
          <span>CICU · Bed 4</span>
          <span className="flex items-center gap-1.5">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400 motion-reduce:animate-none" /> Live
          </span>
        </div>
        <div className="grid grid-cols-[1fr_auto] overflow-hidden rounded-xl bg-[#04070a] ring-1 ring-white/5">
          <div className="relative">
            <canvas ref={ref} className="block h-full min-h-[170px] w-full" aria-hidden />
            <div className="pointer-events-none absolute inset-0 grid grid-rows-3 px-1.5 pt-1 font-mono text-[9px] font-semibold">
              <span className="text-emerald-300/80">II</span>
              <span className="text-red-300/80">ART</span>
              <span className="text-sky-300/80">SpO₂</span>
            </div>
          </div>
          <div className="flex w-[104px] flex-col justify-around border-l border-white/10 px-2.5 py-2 font-mono leading-none">
            <Num label="HR" value="92" color="text-emerald-300" />
            <Num label="ART" value="84/72" sub="(77)" color="text-red-300" />
            <Num label="SpO₂" value="96" color="text-sky-300" />
          </div>
        </div>
        <div className="mt-2 grid grid-cols-2 gap-2 whitespace-nowrap font-mono text-[10px]">
          <div className="rounded-lg bg-black/35 px-2.5 py-1.5 text-white/80">
            <span className="text-white/45">ECMO </span>3.8 L/min
          </div>
          <div className="rounded-lg bg-black/35 px-2.5 py-1.5 text-white/80">
            <span className="text-white/45">Microaxial pump </span>P5 · 2.4 L/min
          </div>
        </div>
      </div>
      {/* Mount arm */}
      <div aria-hidden className="mx-auto h-7 w-3 bg-gradient-to-b from-[#2a2f36] to-[#9aa7b6]" />
      <div aria-hidden className="mx-auto h-2 w-28 rounded-full bg-gradient-to-r from-[#9aa7b6] via-[#d5dde6] to-[#9aa7b6]" />
    </div>
  );
}

function Num({ label, value, sub, color }: { label: string; value: string; sub?: string; color: string }) {
  return (
    <div className={color}>
      <div className="text-[9px] font-semibold opacity-70">{label}</div>
      <div className="mt-0.5 text-xl font-semibold tracking-tight">{value}</div>
      {sub && <div className="text-[11px] opacity-80">{sub}</div>}
    </div>
  );
}
