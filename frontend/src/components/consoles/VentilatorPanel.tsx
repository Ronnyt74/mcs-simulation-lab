"use client";

import { useState } from "react";
import { useSimStore } from "@/store/useSimStore";

/** Minimal ventilator settings that matter for the gas exchange model (FiO2 and PEEP). */
function VentilatorForm({ fio2, peep }: { fio2: number; peep: number }) {
  const setVentilator = useSimStore((s) => s.setVentilator);
  const [f, setF] = useState(Math.round(fio2 * 100));
  const [p, setP] = useState(peep);
  const changed = f !== Math.round(fio2 * 100) || p !== peep;
  return (
    <div className="space-y-2 px-4 pb-4 text-sm">
      <label className="grid grid-cols-[70px_1fr_70px] items-center gap-3">
        <span className="text-white/70">FiO₂</span>
        <input type="range" aria-label="Ventilator FiO2" min={21} max={100} value={f} onChange={(e) => setF(Number(e.target.value))} className="accent-sky-400" />
        <span className="text-right font-mono tabular-nums">{f}%</span>
      </label>
      <label className="grid grid-cols-[70px_1fr_70px] items-center gap-3">
        <span className="text-white/70">PEEP</span>
        <input type="range" aria-label="Ventilator PEEP" min={0} max={20} value={p} onChange={(e) => setP(Number(e.target.value))} className="accent-sky-400" />
        <span className="text-right font-mono tabular-nums">{p} cmH₂O</span>
      </label>
      <button
        disabled={!changed}
        onClick={() => setVentilator({ ventilator_fio2: f / 100, peep: p })}
        className="w-full rounded bg-sky-700 py-1.5 font-semibold disabled:opacity-40"
      >
        Apply ventilator settings
      </button>
    </div>
  );
}

export default function VentilatorPanel() {
  const vent = useSimStore((s) => s.readouts?.ventilator);
  if (!vent) return null;
  return (
    <section className="rounded-lg border border-white/20 bg-zinc-950 text-white">
      <header className="flex items-baseline justify-between px-4 py-3">
        <span className="text-lg font-semibold">Ventilator</span>
        <span className="font-mono text-sm text-white/60">
          FiO₂ {Math.round(vent.fio2 * 100)}% · PEEP {vent.peep}
          {vent.plateau_pressure != null ? ` · Pplat ${Math.round(vent.plateau_pressure)}` : ""}
        </span>
      </header>
      <VentilatorForm key={`${vent.fio2}-${vent.peep}`} fio2={vent.fio2} peep={vent.peep} />
    </section>
  );
}
