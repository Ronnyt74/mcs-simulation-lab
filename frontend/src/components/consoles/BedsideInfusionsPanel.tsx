"use client";

import { useState } from "react";
import { DRUG_LIMITS, type Drug } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

function InfusionRow({ drug }: { drug: Drug }) {
  const { max, step, label } = DRUG_LIMITS[drug];
  const running = useSimStore((s) => s.readouts?.infusions?.[drug] ?? 0);
  const setInfusion = useSimStore((s) => s.setInfusion);
  const [draft, setDraft] = useState<number>(running);
  const changed = Math.abs(draft - running) > 1e-9;

  return (
    <div className="rounded-md border border-white/10 bg-white/5 p-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className="font-semibold">{label}</span>
        <span className="whitespace-nowrap font-mono text-sm text-white/70">
          running: <span className="text-white">{running}</span> mcg/kg/min
        </span>
      </div>
      <div className="mt-2 flex items-center gap-3">
        <input
          type="range"
          min={0}
          max={max}
          step={step}
          value={draft}
          onChange={(e) => setDraft(Number(e.target.value))}
          className="flex-1 accent-sky-400"
          aria-label={`${label} rate`}
        />
        <input
          type="number"
          min={0}
          max={max}
          step={step}
          value={draft}
          onChange={(e) => setDraft(Math.min(max, Math.max(0, Number(e.target.value))))}
          className="w-20 rounded bg-black/60 px-2 py-1 text-right font-mono"
          aria-label={`${label} rate value`}
        />
        <button
          disabled={!changed}
          onClick={() => setInfusion(drug, draft)}
          className="rounded bg-sky-600 px-3 py-1 text-sm font-semibold text-white enabled:hover:bg-sky-500 disabled:opacity-40"
        >
          {running === 0 && draft > 0 ? "Start" : draft === 0 && running > 0 ? "Stop" : "Titrate"}
        </button>
      </div>
    </div>
  );
}

export default function BedsideInfusionsPanel() {
  const [open, setOpen] = useState(true);
  const giveBolus = useSimStore((s) => s.giveBolus);
  const lastReply = useSimStore((s) => s.lastReply);
  const connected = useSimStore((s) => s.status === "open");

  return (
    <section className="rounded-lg border border-white/20 bg-zinc-900 text-white">
      <button
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center justify-between px-4 py-3 text-left font-semibold"
        aria-expanded={open}
      >
        <span>Bedside infusions &amp; volume</span>
        <span className="text-white/60">{open ? "▾" : "▸"}</span>
      </button>
      {open && (
        <div className="space-y-3 px-4 pb-4">
          <div className="flex items-center gap-3">
            <button
              disabled={!connected}
              onClick={() => giveBolus(500)}
              className="rounded bg-emerald-600 px-4 py-2 font-semibold text-white enabled:hover:bg-emerald-500 disabled:opacity-40"
            >
              Give 500 mL crystalloid bolus
            </button>
            <span className="text-xs text-white/50">Most crystalloid leaves the vessels over ~20 min.</span>
          </div>
          <InfusionRow drug="norepinephrine" />
          <InfusionRow drug="dobutamine" />
          {lastReply && (
            <p className={`text-sm ${lastReply.ok ? "text-emerald-400" : "text-red-400"}`}>
              {lastReply.ok ? "✓ " : "✗ "}
              {lastReply.text}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
