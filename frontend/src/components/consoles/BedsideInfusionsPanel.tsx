"use client";

import { useState } from "react";
import { DOSE_DRUGS, DRUG_LIMITS, DRUGS, type BedsideCareAction, type DecompressionMethod, type Drug } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

function InfusionRow({ drug }: { drug: Drug }) {
  const { max, step, label, unit } = DRUG_LIMITS[drug];
  const running = useSimStore((s) => s.readouts?.infusions?.[drug] ?? 0);
  const setInfusion = useSimStore((s) => s.setInfusion);
  const [draft, setDraft] = useState<number>(running);
  const [seen, setSeen] = useState<number>(running);
  if (seen !== running) {
    // Someone else (another team member or the AI RN) changed the rate: follow it.
    setSeen(running);
    setDraft(running);
  }
  const changed = Math.abs(draft - running) > 1e-9;

  return (
    <div className="grid grid-cols-[8.5rem_minmax(0,1fr)_4.5rem_4.5rem] items-center gap-x-3 gap-y-1 rounded-md border border-white/10 bg-white/5 px-3 py-2">
      <div className="leading-tight">
        <div className="font-semibold">{label}</div>
        <div className="whitespace-nowrap font-mono text-xs text-white/60">
          <span className={running > 0 ? "text-emerald-300" : ""}>{running}</span> {unit}
        </div>
      </div>
      <input
        type="range"
        min={0}
        max={max}
        step={step}
        value={draft}
        onChange={(e) => setDraft(Number(e.target.value))}
        className="min-w-0 accent-sky-400"
        aria-label={`${label} rate`}
      />
      <input
        type="number"
        min={0}
        max={max}
        step={step}
        value={draft}
        onChange={(e) => setDraft(Math.min(max, Math.max(0, Number(e.target.value))))}
        className="w-full rounded bg-black/60 px-2 py-1 text-right font-mono"
        aria-label={`${label} rate value`}
      />
      <button
        disabled={!changed}
        onClick={() => setInfusion(drug, draft)}
        className="rounded bg-sky-600 px-2 py-1 text-sm font-semibold text-white enabled:hover:bg-sky-500 disabled:opacity-40"
      >
        {running === 0 && draft > 0 ? "Start" : draft === 0 && running > 0 ? "Stop" : "Titrate"}
      </button>
    </div>
  );
}

function DoseRow({ connected }: { connected: boolean }) {
  const giveDrugDose = useSimStore((s) => s.giveDrugDose);
  return (
    <div className="space-y-2 border-t border-white/10 pt-3">
      <span className="text-sm font-semibold">Give as a dose</span>
      <div className="flex flex-wrap gap-2">
        {DOSE_DRUGS.map((d) => (
          <button
            key={d.drug}
            disabled={!connected}
            title={`${d.dose} ${d.unit}, ${d.over}`}
            onClick={() => giveDrugDose(d.drug, d.dose)}
            className="rounded bg-sky-700 px-3 py-1.5 text-sm font-semibold text-white enabled:hover:bg-sky-600 disabled:opacity-40"
          >
            {d.label} {d.dose} {d.unit}
          </button>
        ))}
      </div>
      <p className="text-xs text-white/50">Runs in over 15-30 minutes, like at the bedside.</p>
    </div>
  );
}

const CARE: { action: BedsideCareAction; label: string; hint: string }[] = [
  { action: "fever_control", label: "Fever control", hint: "Antipyretic + active cooling" },
  { action: "deepen_sedation", label: "Deepen sedation", hint: "Less drive and O2 demand" },
  { action: "neuromuscular_blockade", label: "Neuromuscular blockade", hint: "Stops shivering, eases a tight abdomen" },
  { action: "measure_bladder_pressure", label: "Measure bladder pressure", hint: "Intra-abdominal pressure + exam" },
];

const DECOMPRESS: { method: DecompressionMethod; label: string }[] = [
  { method: "ng_rectal", label: "NG / rectal tube" },
  { method: "paracentesis", label: "Paracentesis" },
  { method: "surgical", label: "Surgical decompression" },
];

function BedsideCareRow({ connected }: { connected: boolean }) {
  const bedsideCare = useSimStore((s) => s.bedsideCare);
  return (
    <div className="space-y-2 border-t border-white/10 pt-3">
      <span className="text-sm font-semibold">Bedside care</span>
      <div className="flex flex-wrap gap-2">
        {CARE.map((c) => (
          <button
            key={c.action}
            disabled={!connected}
            title={c.hint}
            onClick={() => bedsideCare(c.action)}
            className="rounded bg-sky-700 px-3 py-1.5 text-sm font-semibold text-white enabled:hover:bg-sky-600 disabled:opacity-40"
          >
            {c.label}
          </button>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs text-white/60">Abdominal decompression:</span>
        {DECOMPRESS.map((d) => (
          <button
            key={d.method}
            disabled={!connected}
            onClick={() => bedsideCare("abdominal_decompression", d.method)}
            className="rounded border border-white/30 px-3 py-1 text-sm text-white enabled:hover:bg-white/10 disabled:opacity-40"
          >
            {d.label}
          </button>
        ))}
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
          {DRUGS.map((d) => (
            <InfusionRow key={d} drug={d} />
          ))}
          <DoseRow connected={connected} />
          <BedsideCareRow connected={connected} />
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
