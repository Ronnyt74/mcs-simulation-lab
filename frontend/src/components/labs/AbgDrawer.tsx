"use client";

import { useState } from "react";
import type { AbgSite, BloodGas } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

const SITE_LABEL: Record<AbgSite, string> = { right_radial: "R radial", femoral: "Femoral" };

/** Flag values outside the usual reference ranges: red = critical, yellow = abnormal. */
function tone(key: keyof BloodGas, v: number): string {
  const ranges: Partial<Record<keyof BloodGas, [number, number, number, number]>> = {
    // [critical low, low, high, critical high]
    ph: [7.2, 7.35, 7.45, 7.6],
    paco2: [25, 35, 45, 60],
    pao2: [55, 80, 300, 1000],
    hco3: [15, 22, 26, 35],
    base_excess: [-10, -2, 2, 10],
    lactate: [-1, -1, 2, 4],
  };
  const r = ranges[key];
  if (!r) return "";
  if (v < r[0] || v > r[3]) return "text-red-400 font-bold";
  if (v < r[1] || v > r[2]) return "text-yellow-300";
  return "text-white";
}

const COLS: { key: keyof BloodGas; label: string; fmt: (v: number) => string }[] = [
  { key: "ph", label: "pH", fmt: (v) => v.toFixed(2) },
  { key: "paco2", label: "PaCO₂", fmt: (v) => v.toFixed(0) },
  { key: "pao2", label: "PaO₂", fmt: (v) => v.toFixed(0) },
  { key: "sao2", label: "SaO₂ %", fmt: (v) => (v * 100).toFixed(0) },
  { key: "hco3", label: "HCO₃⁻", fmt: (v) => v.toFixed(1) },
  { key: "base_excess", label: "BE", fmt: (v) => v.toFixed(1) },
  { key: "lactate", label: "Lactate", fmt: (v) => v.toFixed(1) },
];

const mmss = (t: number) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;

/**
 * Point-of-care arterial blood gas. Each draw is sent to the engine (so the debrief can see when
 * gases were checked) and the sampled result comes back with the acknowledgement. On femoral
 * VA-ECMO the sampling site matters: right radial reflects what the brain and heart receive.
 */
export default function AbgDrawer() {
  const [open, setOpen] = useState(false);
  const [site, setSite] = useState<AbgSite>("right_radial");
  const gases = useSimStore((s) => s.bloodGases);
  const drawAbg = useSimStore((s) => s.drawAbg);
  const connected = useSimStore((s) => s.status === "open");
  return (
    <section className="rounded-lg border border-white/20 bg-zinc-950 text-white">
      <button onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex w-full items-center justify-between px-4 py-3 text-left">
        <span className="text-lg font-semibold">Point-of-care blood gas</span>
        <span className="flex items-center gap-3 text-sm text-white/60">
          {gases[0] && (
            <span className="font-mono">
              last: pH {gases[0].ph.toFixed(2)} · lac {gases[0].lactate.toFixed(1)}
            </span>
          )}
          {open ? "▾" : "▸"}
        </span>
      </button>
      {open && (
        <div className="space-y-3 border-t border-white/10 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-white/60">Arterial line</span>
            {(["right_radial", "femoral"] as const).map((s) => (
              <button key={s} onClick={() => setSite(s)} className={`rounded px-3 py-1 font-semibold ${site === s ? "bg-sky-500 text-black" : "bg-white/10 hover:bg-white/20"}`}>
                {SITE_LABEL[s]}
              </button>
            ))}
            <button disabled={!connected} onClick={() => drawAbg(site)} className="ml-auto rounded bg-emerald-600 px-4 py-1.5 font-semibold hover:bg-emerald-500 disabled:opacity-40">
              Draw ABG
            </button>
          </div>
          {gases.length === 0 ? (
            <p className="text-sm text-white/50">No gases drawn yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full font-mono text-sm tabular-nums">
                <thead>
                  <tr className="text-left text-[11px] uppercase tracking-wider text-white/50">
                    <th className="py-1 pr-3 font-semibold">Time</th>
                    <th className="pr-3 font-semibold">Site</th>
                    {COLS.map((c) => (
                      <th key={c.key} className="pr-3 text-right font-semibold">
                        {c.label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {gases.map((g, i) => (
                    <tr key={`${g.sim_time_s}-${g.site}-${i}`} className={i === 0 ? "" : "opacity-60"}>
                      <td className="py-1 pr-3">{mmss(g.sim_time_s)}</td>
                      <td className="pr-3">{SITE_LABEL[g.site]}</td>
                      {COLS.map((c) => (
                        <td key={c.key} className={`pr-3 text-right ${tone(c.key, g[c.key] as number)}`}>
                          {c.fmt(g[c.key] as number)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-1 text-[11px] text-white/40">PaCO₂, PaO₂ mmHg · HCO₃⁻, BE mmol/L · lactate mmol/L · time = simulation clock</p>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
