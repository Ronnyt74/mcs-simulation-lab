"use client";

import { useEffect, useState } from "react";
import ConsoleAlarmBanner from "@/components/consoles/ConsoleAlarmBanner";
import { useSimStore } from "@/store/useSimStore";

const ALARM_TITLES: Record<string, string> = {
  "ecmo.retrograde_flow": "Retrograde flow",
  "ecmo.low_venous_pressure": "Low venous pressure",
  "ecmo.high_delta_p": "High ΔP (oxygenator)",
  "ecmo.low_flow": "Low flow",
  "ecmo.oxygenator_exchange": "Off pump: circuit procedure",
};

const MAX_RPM = 5000;

/** 270° dial showing set speed. */
function RpmDial({ rpm }: { rpm: number }) {
  const frac = Math.max(0, Math.min(1, rpm / MAX_RPM));
  const start = 135;
  const sweep = 270;
  const polar = (deg: number, r: number) => {
    const rad = (deg * Math.PI) / 180;
    return [60 + r * Math.cos(rad), 60 + r * Math.sin(rad)];
  };
  const arc = (from: number, to: number, r: number) => {
    const [x1, y1] = polar(from, r);
    const [x2, y2] = polar(to, r);
    return `M ${x1} ${y1} A ${r} ${r} 0 ${to - from > 180 ? 1 : 0} 1 ${x2} ${y2}`;
  };
  const end = start + sweep * frac;
  const [nx, ny] = polar(end, 40);
  return (
    <svg viewBox="0 0 120 120" className="h-32 w-32" aria-label={`Pump speed ${rpm} rpm`}>
      <path d={arc(start, start + sweep, 48)} stroke="#27272a" strokeWidth="10" fill="none" strokeLinecap="round" />
      {frac > 0.001 && <path d={arc(start, end, 48)} stroke="#38bdf8" strokeWidth="10" fill="none" strokeLinecap="round" />}
      {[0, 1000, 2000, 3000, 4000, 5000].map((t) => {
        const [x, y] = polar(start + (sweep * t) / MAX_RPM, 33);
        return (
          <text key={t} x={x} y={y + 3} fontSize="7" fill="#a1a1aa" textAnchor="middle">
            {t / 1000}k
          </text>
        );
      })}
      <line x1="60" y1="60" x2={nx} y2={ny} stroke="#f4f4f5" strokeWidth="2.5" strokeLinecap="round" />
      <circle cx="60" cy="60" r="4" fill="#f4f4f5" />
      <text x="60" y="92" fontSize="14" fill="#fff" textAnchor="middle" fontFamily="ui-monospace, monospace" fontWeight="700">
        {Math.round(rpm)}
      </text>
      <text x="60" y="103" fontSize="7" fill="#a1a1aa" textAnchor="middle">
        RPM
      </text>
    </svg>
  );
}

function Value({ label, value, unit, big, tone = "text-white" }: { label: string; value: string; unit: string; big?: boolean; tone?: string }) {
  return (
    <div className="rounded border border-white/10 bg-black/40 px-2 py-1.5">
      <div className="text-[10px] font-semibold uppercase tracking-wider text-white/50">{label}</div>
      <div className={`font-mono tabular-nums leading-tight ${big ? "text-3xl" : "text-xl"} ${tone}`}>
        {value}
        <span className="ml-1 text-xs text-white/50">{unit}</span>
      </div>
    </div>
  );
}

function GasBlender({ sweep, fio2 }: { sweep: number; fio2: number }) {
  const setEcmo = useSimStore((s) => s.setEcmo);
  const [draftSweep, setDraftSweep] = useState(sweep);
  const [draftFdo2, setDraftFdo2] = useState(Math.round(fio2 * 100));
  const changed = draftSweep !== sweep || draftFdo2 !== Math.round(fio2 * 100);
  return (
    <div className="space-y-2 rounded border border-white/10 bg-black/30 p-2">
      <div className="text-[10px] font-semibold uppercase tracking-wider text-white/50">Gas blender</div>
      <label className="flex items-center gap-2 text-sm">
        <span className="w-14 text-white/70">Sweep</span>
        <input type="range" min={0} max={10} step={0.5} value={draftSweep} onChange={(e) => setDraftSweep(Number(e.target.value))} className="flex-1 accent-sky-400" aria-label="Sweep gas flow" />
        <span className="w-20 text-right font-mono">{draftSweep.toFixed(1)} L/min</span>
      </label>
      <label className="flex items-center gap-2 text-sm">
        <span className="w-14 text-white/70">FdO₂</span>
        <input type="range" min={21} max={100} step={1} value={draftFdo2} onChange={(e) => setDraftFdo2(Number(e.target.value))} className="flex-1 accent-sky-400" aria-label="Fraction of delivered oxygen" />
        <span className="w-20 text-right font-mono">{draftFdo2}%</span>
      </label>
      <button
        disabled={!changed}
        onClick={() => setEcmo({ sweep_lpm: draftSweep, fio2: draftFdo2 / 100 })}
        className="w-full rounded bg-sky-600 py-1 text-sm font-semibold enabled:hover:bg-sky-500 disabled:opacity-40"
      >
        Apply gas settings
      </button>
    </div>
  );
}

/**
 * Oxygenator rated flow and the parallel second oxygenator. The bar shows blood flow through each membrane against
 * its rated flow: past the mark, blood leaves the fibre bundle before it is fully oxygenated.
 */
function OxygenatorPanel({ count, rated, perOxy, postSat, exchanging }: { count: number; rated: number; perOxy: number; postSat: number | null | undefined; exchanging: boolean }) {
  const ecmoCircuitAction = useSimStore((s) => s.ecmoCircuitAction);
  const scale = Math.max(rated * 1.5, perOxy * 1.1, 1);
  const over = perOxy > rated;
  const near = !over && perOxy > rated * 0.9;
  const tone = over ? "bg-red-500" : near ? "bg-yellow-400" : "bg-sky-500";
  const add = () => {
    const sat = postSat == null ? null : Math.round(postSat * 100);
    const why =
      sat != null && sat >= 99 && perOxy < rated - 0.3
        ? `Post-oxygenator sat is already ${sat}% at ${perOxy.toFixed(1)} L/min, below the ${rated.toFixed(0)} L/min rating: a second oxygenator will add very little oxygen. `
        : "";
    if (window.confirm(`${why}Splice a second oxygenator in parallel? The pump stops for about 30 s while it is connected and de-aired.`)) ecmoCircuitAction("add_parallel_oxygenator");
  };
  return (
    <div className="mx-3 mb-3 rounded border border-white/10 bg-black/30 p-2 text-sm">
      <div className="mb-1 flex justify-between text-[10px] font-semibold uppercase tracking-wider text-white/50">
        <span>Oxygenator{count > 1 ? "s · 2 in parallel" : ""}</span>
        <span>rated {rated.toFixed(1)} L/min each</span>
      </div>
      <div className="relative h-3 rounded bg-white/10" aria-label={`Flow per oxygenator ${perOxy.toFixed(1)} of rated ${rated.toFixed(1)} L/min`}>
        <div className={`h-3 rounded ${tone}`} style={{ width: `${Math.min(100, (perOxy / scale) * 100)}%` }} />
        <div className="absolute top-[-3px] h-[18px] w-0.5 bg-white" style={{ left: `${(rated / scale) * 100}%` }} title="Rated flow" />
      </div>
      <div className="mt-1 flex justify-between font-mono text-xs tabular-nums">
        <span className={over ? "font-bold text-red-400" : "text-white/80"}>
          {perOxy.toFixed(2)} L/min {count > 1 ? "through each" : "through the membrane"}
        </span>
        <span className="text-white/50">{over ? "above rated flow" : `${Math.round((perOxy / rated) * 100)}% of rated`}</span>
      </div>
      <div className="mt-2 grid grid-cols-1 gap-1">
        {count < 2 ? (
          <button disabled={exchanging} onClick={add} className="rounded bg-white/10 py-1 text-xs font-semibold enabled:hover:bg-white/20 disabled:opacity-40">
            Add a second oxygenator in parallel (~30 s off pump)
          </button>
        ) : (
          <button
            disabled={exchanging}
            onClick={() => window.confirm("Clamp out the parallel oxygenator? All the flow goes back through one membrane.") && ecmoCircuitAction("remove_parallel_oxygenator")}
            className="rounded bg-white/10 py-1 text-xs font-semibold enabled:hover:bg-white/20 disabled:opacity-40"
          >
            Clamp out the parallel oxygenator
          </button>
        )}
      </div>
    </div>
  );
}

/** V-AV conversion: a jugular return limb sends part of the oxygenated flow to the right atrium. */
function VavControl({ fraction }: { fraction: number }) {
  const setVav = useSimStore((s) => s.setVav);
  const [draft, setDraft] = useState(Math.round(fraction * 100));
  const changed = draft !== Math.round(fraction * 100);
  return (
    <div className="mx-3 mb-3 rounded border border-white/10 bg-black/30 p-2 text-sm">
      <div className="mb-1 flex justify-between text-[10px] font-semibold uppercase tracking-wider text-white/50">
        <span>Return configuration</span>
        <span>{fraction > 0 ? `V-AV · ${Math.round(fraction * 100)}% to right atrium` : "VA · femoral arterial return"}</span>
      </div>
      <label className="grid grid-cols-[150px_1fr_48px] items-center gap-2">
        <span className="text-white/70">Jugular return limb</span>
        <input type="range" aria-label="V-AV venous return share" min={0} max={60} step={5} value={draft} onChange={(e) => setDraft(Number(e.target.value))} className="accent-sky-400" />
        <span className="text-right font-mono tabular-nums">{draft}%</span>
      </label>
      <button
        disabled={!changed}
        onClick={() => setVav(draft / 100)}
        className="mt-2 w-full rounded bg-sky-700 py-1.5 font-semibold disabled:opacity-40"
      >
        {fraction === 0 && draft > 0 ? "Convert to V-AV" : draft === 0 && fraction > 0 ? "Back to VA" : "Apply return split"}
      </button>
    </div>
  );
}

export default function EcmoConsole() {
  const ecmo = useSimStore((s) => s.readouts?.ecmo);
  const oxy = useSimStore((s) => s.readouts?.oxygenation);
  const setEcmo = useSimStore((s) => s.setEcmo);
  const setClamp = useSimStore((s) => s.setEcmoClamp);
  const [rpmDraft, setRpmDraft] = useState<number | null>(null);

  // Drop the local draft once the pump reports the new speed.
  useEffect(() => {
    if (ecmo && rpmDraft !== null && Math.abs(ecmo.rpm - rpmDraft) < 1) setRpmDraft(null);
  }, [ecmo, rpmDraft]);

  if (!ecmo) {
    return (
      <section className="rounded-lg border border-white/20 bg-zinc-950 p-4 text-sm text-white/70">No ECMO circuit in this scenario.</section>
    );
  }
  const shownRpm = rpmDraft ?? ecmo.rpm;
  const step = (delta: number) => {
    const next = Math.max(0, Math.min(MAX_RPM, Math.round(shownRpm + delta)));
    setRpmDraft(next);
    setEcmo({ rpm: next });
  };
  const pct = (v: number | null | undefined) => (v == null ? "--" : String(Math.round(v * 100)));

  return (
    <section className="overflow-hidden rounded-lg border border-white/20 bg-zinc-950 text-white">
      <header className="flex items-center justify-between border-b border-white/10 px-3 py-2">
        <span className="text-sm font-bold tracking-wide">{ecmo.mode === "VA" && ecmo.venous_return_fraction > 0 ? "V-AV" : ecmo.mode}-ECMO · centrifugal pump console</span>
        <span className={`rounded px-2 py-0.5 text-xs font-bold ${ecmo.clamped ? "bg-red-600" : "bg-emerald-700"}`}>
          {ecmo.clamped ? "CLAMPED" : "RUNNING"}
        </span>
      </header>
      <ConsoleAlarmBanner source="ecmo" titles={ALARM_TITLES} />
      <div className="grid grid-cols-[150px_1fr] gap-3 p-3">
        <div className="flex flex-col items-center gap-2">
          <RpmDial rpm={shownRpm} />
          <div className="grid w-full grid-cols-4 gap-1">
            {[-100, -10, 10, 100].map((d) => (
              <button key={d} onClick={() => step(d)} className="rounded bg-white/10 py-1 font-mono text-xs font-bold hover:bg-white/20" aria-label={`${d > 0 ? "Increase" : "Decrease"} speed by ${Math.abs(d)} rpm`}>
                {d > 0 ? `+${d}` : d}
              </button>
            ))}
          </div>
        </div>
        <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-3">
          <Value label="Blood flow" value={ecmo.flow_lpm.toFixed(2)} unit="L/min" big tone={ecmo.flow_lpm < 0 ? "text-red-400" : "text-sky-300"} />
          <Value label="P ven" value={String(Math.round(ecmo.p_ven))} unit="mmHg" tone={ecmo.p_ven < -100 ? "text-yellow-300" : "text-white"} />
          <Value label="P int" value={String(Math.round(ecmo.p_int))} unit="mmHg" />
          <Value label="P art" value={String(Math.round(ecmo.p_art))} unit="mmHg" />
          <Value label="ΔP" value={String(Math.round(ecmo.p_int - ecmo.p_art))} unit="mmHg" tone={ecmo.p_int - ecmo.p_art > 50 ? "text-yellow-300" : "text-white"} />
          <Value label="S pre O₂ / S post O₂" value={`${pct(oxy?.pre_oxygenator_saturation)} / ${pct(oxy?.post_oxygenator_saturation)}`} unit="%" />
        </div>
      </div>
      <div className="grid grid-cols-[1fr_170px] gap-3 px-3 pb-3">
        <GasBlender key={`${ecmo.sweep_lpm}-${ecmo.fio2}`} sweep={ecmo.sweep_lpm} fio2={ecmo.fio2} />
        <button
          onClick={() => setClamp(!ecmo.clamped)}
          className={`rounded-lg border-2 px-2 text-sm font-extrabold uppercase tracking-wide ${
            ecmo.clamped ? "animate-pulse border-red-300 bg-red-600 text-white" : "border-red-500 bg-red-950 text-red-300 hover:bg-red-900"
          }`}
        >
          {ecmo.clamped ? "Lines clamped · release" : "Emergency clamp arterial / venous lines"}
        </button>
      </div>
      <OxygenatorPanel
        count={ecmo.oxygenator_count ?? 1}
        rated={ecmo.rated_flow_lpm ?? 7}
        perOxy={ecmo.flow_per_oxygenator_lpm ?? Math.max(0, ecmo.flow_lpm)}
        postSat={oxy?.post_oxygenator_saturation}
        exchanging={!!ecmo.exchange_kind}
      />
      {ecmo.mode === "VA" && <VavControl key={ecmo.venous_return_fraction} fraction={ecmo.venous_return_fraction} />}
    </section>
  );
}
