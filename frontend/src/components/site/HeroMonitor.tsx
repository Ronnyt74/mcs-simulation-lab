"use client";

import { useEffect, useRef } from "react";

/** Synthetic waveform shapes over one cardiac cycle (phase 0-1). Decorative only. */
const g = (x: number, mu: number, s: number) => Math.exp(-((x - mu) ** 2) / (2 * s * s));
const ecg = (p: number) => 0.12 * g(p, 0.1, 0.025) - 0.12 * g(p, 0.2, 0.008) + 1.0 * g(p, 0.225, 0.009) - 0.25 * g(p, 0.25, 0.01) + 0.28 * g(p, 0.48, 0.045);
const abp = (p: number) => {
  const up = p < 0.28 ? 0 : p < 0.36 ? (p - 0.28) / 0.08 : Math.exp(-(p - 0.36) * 3.2);
  const notch = -0.12 * g(p, 0.6, 0.012) + 0.08 * g(p, 0.64, 0.02);
  return Math.max(0, up) * 0.85 + notch + (p < 0.28 ? 0.32 * Math.exp(-(p + 0.64) * 3.2) : 0);
};
const pap = (p: number) => 0.6 * abp((p + 0.97) % 1) + 0.1;
const cvp = (p: number) => 0.45 * g(p, 0.12, 0.04) + 0.3 * g(p, 0.3, 0.03) + 0.4 * g(p, 0.62, 0.06);

const CHANNELS = [
  { label: "II", color: "#34d399", fn: ecg, lo: -0.3, hi: 1.05 },
  { label: "ABP", color: "#f87171", fn: abp, lo: -0.05, hi: 0.95 },
  { label: "PAP", color: "#facc15", fn: pap, lo: 0, hi: 0.75 },
  { label: "CVP", color: "#60a5fa", fn: cvp, lo: -0.3, hi: 1.1 },
];

/**
 * Hero visual: a bedside-monitor style card with sweeping canvas traces (requestAnimationFrame,
 * no chart library), drawn from simple synthetic shapes. Stops animating for reduced-motion users.
 */
export default function HeroMonitor() {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let raf = 0;
    const period = 0.72; // s per beat (HR ~83)
    const sweepS = 4.0; // seconds across the screen
    const draw = (tMs: number) => {
      const dpr = window.devicePixelRatio || 1;
      const w = canvas.clientWidth;
      const h = canvas.clientHeight;
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const t = reduce ? sweepS * 0.92 : tMs / 1000;
      const cursor = ((t % sweepS) / sweepS) * w;
      const rowH = h / CHANNELS.length;
      ctx.lineWidth = 1.8;
      ctx.lineJoin = "round";
      CHANNELS.forEach((c, i) => {
        const top = i * rowH + 6;
        const span = rowH - 14;
        ctx.strokeStyle = "rgba(255,255,255,0.05)";
        ctx.beginPath();
        ctx.moveTo(0, top + span + 4);
        ctx.lineTo(w, top + span + 4);
        ctx.stroke();
        ctx.fillStyle = c.color;
        ctx.font = "600 11px ui-monospace, monospace";
        ctx.fillText(c.label, 4, top + 10);
        ctx.strokeStyle = c.color;
        ctx.shadowColor = c.color;
        ctx.shadowBlur = 6;
        ctx.beginPath();
        let started = false;
        for (let x = 0; x <= w; x += 1.5) {
          if (x > cursor - 2 && x < cursor + 18) {
            started = false; // erase gap ahead of the sweep
            continue;
          }
          // Samples left of the cursor are from this sweep, right of it from the previous one.
          const lag = x <= cursor ? cursor - x : cursor + w - x;
          const tx = t - (lag / w) * sweepS;
          const p = (((tx / period) % 1) + 1) % 1;
          const v = (c.fn(p) - c.lo) / (c.hi - c.lo);
          const y = top + span - v * span;
          if (!started) {
            ctx.moveTo(x, y);
            started = true;
          } else ctx.lineTo(x, y);
        }
        ctx.stroke();
        ctx.shadowBlur = 0;
      });
      if (!reduce) raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, []);

  return (
    <div className="relative rounded-2xl border border-white/10 bg-black/60 p-3 shadow-2xl shadow-sky-950/60 ring-1 ring-inset ring-white/5">
      <div className="mb-2 flex items-center justify-between px-1 text-[11px] uppercase tracking-wider text-white/45">
        <span className="flex items-center gap-1.5">
          <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400 motion-reduce:animate-none" /> Demo trace
        </span>
        <span>Synthetic patient · not real data</span>
      </div>
      <div className="grid grid-cols-[1fr_118px] gap-3">
        <canvas ref={ref} className="h-64 w-full" aria-label="Animated demonstration of bedside monitor waveforms" role="img" />
        <div className="flex flex-col justify-between gap-1.5 font-mono">
          <Tile label="HR" value="83" color="text-emerald-300" />
          <Tile label="ABP" value="104/62" sub="(76)" color="text-red-300" />
          <Tile label="PAP" value="32/16" color="text-yellow-200" />
          <Tile label="CVP" value="9" color="text-sky-300" />
        </div>
      </div>
      <div className="mt-3 grid grid-cols-3 gap-2 text-[11px]">
        <Chip k="VA-ECMO" v="3,600 rpm · 4.1 L/min" />
        <Chip k="Impella CP" v="P4 · 2.3 L/min" />
        <Chip k="SpO₂ R-radial" v="97%" />
      </div>
    </div>
  );
}

function Tile({ label, value, sub, color }: { label: string; value: string; sub?: string; color: string }) {
  return (
    <div className="rounded-lg border border-white/10 bg-white/[0.03] px-2 py-1.5">
      <div className="text-[10px] text-white/45">{label}</div>
      <div className={`text-lg leading-tight ${color}`}>
        {value} {sub && <span className="text-xs text-white/50">{sub}</span>}
      </div>
    </div>
  );
}

function Chip({ k, v }: { k: string; v: string }) {
  return (
    <div className="rounded-lg border border-white/10 bg-white/[0.03] px-2 py-1.5">
      <div className="text-white/45">{k}</div>
      <div className="font-mono text-white/85">{v}</div>
    </div>
  );
}
