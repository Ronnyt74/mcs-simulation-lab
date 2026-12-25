"use client";

import { useState } from "react";
import { NUMBER_LABELS, SNAPSHOTS, type Comparison, type NumberKey, type Snapshot } from "@/lib/devicePhysiology";

/** Before / after charts recorded from the engine. Every device uses the same axes, so loops can be compared down the page. */
export const BEFORE = "#c98500";
export const AFTER = "#0ea5e9";
const INK = "rgba(255,255,255,0.6)";
const GRID = "rgba(255,255,255,0.08)";
const TRACE_HZ = 60;

const path = (pts: [number, number][]) => pts.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join("");

/** Flows keep their decimal (5.0, not 5) so a column reads evenly. */
const shown = (s: Snapshot, k: NumberKey) => (k === "native_co" || k === "total_flow" ? s[k].toFixed(1) : s[k]);

function LoopChart({ before, after, label }: { before: Snapshot; after: Snapshot; label: string }) {
  const [w, h, l, r, t, b] = [340, 250, 40, 10, 10, 36];
  const x = (v: number) => l + (v / 325) * (w - l - r);
  const y = (p: number) => h - b - (p / 140) * (h - t - b);
  const loop = (s: Snapshot) => `${path(s.lv.map(([v, p]) => [x(v), y(p)]))}Z`;
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-auto w-full" role="img" aria-label={label} fontSize="11" fill={INK}>
      {[0, 40, 80, 120].map((p) => (
        <g key={p}>
          <line x1={l} x2={w - r} y1={y(p)} y2={y(p)} stroke={GRID} />
          <text x={l - 6} y={y(p) + 4} textAnchor="end">{p}</text>
        </g>
      ))}
      {[0, 100, 200, 300].map((v) => (
        <text key={v} x={x(v)} y={h - b + 15} textAnchor="middle">{v}</text>
      ))}
      <text x={(l + w - r) / 2} y={h - 5} textAnchor="middle">LV volume (mL)</text>
      <text transform={`translate(10 ${(t + h - b) / 2}) rotate(-90)`} textAnchor="middle">LV pressure (mmHg)</text>
      <path d={loop(before)} fill="none" stroke={BEFORE} strokeWidth="2" strokeDasharray="5 4" strokeLinejoin="round" />
      <path d={loop(after)} fill={AFTER} fillOpacity="0.14" stroke={AFTER} strokeWidth="2" strokeLinejoin="round" />
    </svg>
  );
}

function ArterialChart({ before, after, label }: { before: Snapshot; after: Snapshot; label: string }) {
  const [w, h, l, r, t, b] = [340, 150, 40, 10, 8, 34];
  const x = (i: number) => l + (i / (3 * TRACE_HZ)) * (w - l - r);
  const y = (p: number) => h - b - ((p - 30) / 110) * (h - t - b);
  const line = (s: Snapshot) => path(s.abp.map((p, i) => [x(i), y(p)]));
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-auto w-full" role="img" aria-label={label} fontSize="11" fill={INK}>
      {[40, 80, 120].map((p) => (
        <g key={p}>
          <line x1={l} x2={w - r} y1={y(p)} y2={y(p)} stroke={GRID} />
          <text x={l - 6} y={y(p) + 4} textAnchor="end">{p}</text>
        </g>
      ))}
      {[0, 1, 2, 3].map((s) => (
        <text key={s} x={x(s * TRACE_HZ)} y={h - b + 14} textAnchor="middle">{s}</text>
      ))}
      <text x={(l + w - r) / 2} y={h - 4} textAnchor="middle">Arterial line (mmHg) over 3 seconds</text>
      <path d={line(before)} fill="none" stroke={BEFORE} strokeWidth="1.75" strokeDasharray="5 4" strokeLinejoin="round" />
      <path d={line(after)} fill="none" stroke={AFTER} strokeWidth="2" strokeLinejoin="round" />
    </svg>
  );
}

function Key({ color, dashed, children }: { color: string; dashed?: boolean; children: string }) {
  return (
    <span className="inline-flex items-center gap-2">
      <svg width="22" height="6" aria-hidden><line x1="0" x2="22" y1="3" y2="3" stroke={color} strokeWidth="2.5" strokeDasharray={dashed ? "5 3" : undefined} /></svg>
      {children}
    </span>
  );
}

export default function DeviceFigure({ name, comparisons, numbers }: { name: string; comparisons: Comparison[]; numbers: NumberKey[] }) {
  const [i, setI] = useState(0);
  const c = comparisons[i];
  const before = SNAPSHOTS[c.before];
  const after = SNAPSHOTS[c.after];
  return (
    <figure className="rounded-2xl border border-white/10 bg-[#0f1216] p-4 sm:p-5">
      {comparisons.length > 1 && (
        <div className="mb-4 flex flex-wrap gap-2" role="group" aria-label={`${name}: choose a comparison`}>
          {comparisons.map((o, n) => (
            <button
              key={o.label}
              type="button"
              aria-pressed={n === i}
              onClick={() => setI(n)}
              className={`rounded-lg border px-3 py-1.5 text-sm ${n === i ? "border-sky-400/60 bg-sky-400/15 text-white" : "border-white/15 text-white/65 hover:bg-white/5 hover:text-white"}`}
            >
              {o.label}
            </button>
          ))}
        </div>
      )}
      <div className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-white/80">
        <Key color={BEFORE} dashed>{c.beforeLabel}</Key>
        <Key color={AFTER}>{`${c.afterLabel} (${after.setting})`}</Key>
      </div>
      <div className="mt-3 grid gap-5 md:grid-cols-2">
        <LoopChart before={before} after={after} label={`Left ventricular pressure-volume loops, ${c.beforeLabel} and ${c.afterLabel}. ${c.notice}`} />
        <div>
          <ArterialChart before={before} after={after} label={`Arterial line, ${c.beforeLabel} and ${c.afterLabel}`} />
          <table className="mt-3 w-full text-sm">
            <thead className="text-xs text-white/50">
              <tr>
                <th className="pb-1 text-left font-normal"><span className="sr-only">Measurement</span></th>
                <th className="pb-1 pl-3 text-right align-bottom font-normal">{c.beforeLabel}</th>
                <th className="pb-1 pl-3 text-right align-bottom font-normal">{c.afterLabel}</th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {numbers.map((k) => (
                <tr key={k} className="border-t border-white/10">
                  <th scope="row" className="py-1 text-left font-normal text-white/65">{NUMBER_LABELS[k].label} <span className="text-white/40">{NUMBER_LABELS[k].unit}</span></th>
                  <td className="py-1 text-right text-white/65">{shown(before, k)}</td>
                  <td className="py-1 text-right font-semibold text-white">{shown(after, k)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <figcaption className="mt-4 border-t border-white/10 pt-3 text-sm leading-relaxed text-white/75">
        <strong className="text-white">What to notice.</strong> {c.notice}
        <span className="mt-1 block text-xs text-white/45">{c.patient}. Recorded from the lab&apos;s physiology model one minute after the change, with no other treatment.</span>
      </figcaption>
    </figure>
  );
}
