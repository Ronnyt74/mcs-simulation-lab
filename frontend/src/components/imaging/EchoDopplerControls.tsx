"use client";

import { ECHO_MODES, type EchoMode } from "./doppler";
import type { DopplerKnobs } from "./echoDoppler";

/** Mode keys (2D, Color, PW, CW, TDI, M-mode), sample site, scale, baseline, measure and sound. */
export default function EchoDopplerControls({
  knobs,
  set,
  sites,
  accent = "sky",
}: {
  knobs: DopplerKnobs;
  set: (k: Partial<DopplerKnobs>) => void;
  sites: { id: string; label: string }[];
  accent?: "sky" | "violet";
}) {
  const on = accent === "sky" ? "bg-sky-500 text-black" : "bg-violet-400 text-black";
  const spectral = knobs.mode === "pw" || knobs.mode === "cw" || knobs.mode === "tdi";
  const pick = (m: EchoMode) => set({ mode: m, scale: 1, baseline: 0 });
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs text-white/75">
      {ECHO_MODES.map((m) => (
        <button key={m.id} title={m.title} onClick={() => pick(m.id)} className={`rounded px-2 py-1 font-semibold ${knobs.mode === m.id ? on : "bg-white/10 hover:bg-white/20"}`}>
          {m.label}
        </button>
      ))}
      {knobs.mode !== "2d" && (
        <>
          <select
            aria-label={knobs.mode === "mmode" ? "M-mode cursor" : "Sample site"}
            value={knobs.siteId ?? sites[0]?.id ?? ""}
            onChange={(e) => set({ siteId: e.target.value, scale: 1, baseline: 0 })}
            className="max-w-[15rem] rounded bg-white/10 px-1.5 py-1 text-white"
          >
            {sites.length === 0 && <option value="">No site in this view</option>}
            {sites.map((s) => (
              <option key={s.id} value={s.id} className="bg-neutral-900">
                {s.label}
              </option>
            ))}
          </select>
          {knobs.mode !== "mmode" && (
            <span className="flex items-center gap-1" title={knobs.mode === "color" ? "Colour scale (Nyquist limit)" : "Velocity scale"}>
              Scale
              <button aria-label="Lower scale" onClick={() => set({ scale: Math.max(0.3, +(knobs.scale - 0.15).toFixed(2)) })} className="rounded bg-white/10 px-1.5 hover:bg-white/20">
                −
              </button>
              <button aria-label="Higher scale" onClick={() => set({ scale: Math.min(3, +(knobs.scale + 0.15).toFixed(2)) })} className="rounded bg-white/10 px-1.5 hover:bg-white/20">
                +
              </button>
            </span>
          )}
          {spectral && (
            <>
              <span className="flex items-center gap-1" title="Move the baseline">
                Baseline
                <button aria-label="Baseline up" onClick={() => set({ baseline: Math.max(-0.45, knobs.baseline - 0.1) })} className="rounded bg-white/10 px-1.5 hover:bg-white/20">
                  ↑
                </button>
                <button aria-label="Baseline down" onClick={() => set({ baseline: Math.min(0.45, knobs.baseline + 0.1) })} className="rounded bg-white/10 px-1.5 hover:bg-white/20">
                  ↓
                </button>
              </span>
              <label className="flex items-center gap-1">
                <input type="checkbox" checked={knobs.measure} onChange={(e) => set({ measure: e.target.checked })} />
                Measure
              </label>
              <label className="flex items-center gap-1" title="Audible Doppler shift (toward = left, away = right)">
                <input type="checkbox" checked={knobs.sound} onChange={(e) => set({ sound: e.target.checked })} />
                Sound
              </label>
            </>
          )}
        </>
      )}
    </div>
  );
}
