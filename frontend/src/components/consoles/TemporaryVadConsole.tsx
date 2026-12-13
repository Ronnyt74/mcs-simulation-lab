"use client";

import { useState } from "react";
import ConsoleAlarmBanner from "@/components/consoles/ConsoleAlarmBanner";
import Readout from "@/components/consoles/ConsoleReadout";
import ScrollingTrace from "@/components/consoles/ScrollingTrace";
import type { TemporaryVADStatus } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

export type Vad = "rvad" | "lvad";

const CANNULA_LABEL: Record<string, string> = {
  RVAD_Dual_Lumen: "Dual-lumen cannula (RIJ): RA → PA",
  LA_to_aorta: "Left atrium → ascending aorta",
  LV_apex_to_aorta: "LV apex → ascending aorta",
};

export function titles(source: string, name: string): Record<string, string> {
  return {
    [`${source}.power_failure`]: `${name} stopped: power failure`,
    [`${source}.hand_crank`]: `${name} on hand crank`,
    [`${source}.suction`]: `${name} inflow chatter`,
    [`${source}.inlet_pressure_low`]: "Low inlet pressure",
    [`${source}.low_flow`]: "Low flow",
    [`${source}.position`]: "Cannula position",
    [`${source}.circuit_thrombus`]: "Circuit thrombus?",
    [`${source}.high_delta_p`]: "Oxygenator delta-P high",
    [`${source}.sweep_off`]: "Oxygenator sweep off",
    [`${source}.oxygenator_exchange`]: "Oxygenator exchange",
  };
}

/** Staged speed change: pick a new speed, then confirm (no live dragging of a running pump). */
export function SpeedControl({ vad, v, min = 0, max = 5500, steps = [100, 200] }: { vad: Vad; v: TemporaryVADStatus; min?: number; max?: number; steps?: number[] }) {
  const setVad = useSimStore((s) => s.setTemporaryVad);
  const connected = useSimStore((s) => s.status === "open");
  const [draft, setDraft] = useState<number | null>(null);
  const target = draft ?? v.speed_set_rpm;
  const step = (d: number) => setDraft(Math.max(min, Math.min(max, target + d)));
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <span className="text-white/60">Speed</span>
      {[...steps].reverse().map((s) => -s).map((d) => (
        <button key={d} onClick={() => step(d)} className="rounded bg-white/10 px-2 py-1 font-mono hover:bg-white/20">
          {d}
        </button>
      ))}
      <span className={`w-20 text-center font-mono text-lg ${draft !== null ? "text-amber-300" : ""}`}>{Math.round(target)}</span>
      {steps.map((d) => (
        <button key={d} onClick={() => step(d)} className="rounded bg-white/10 px-2 py-1 font-mono hover:bg-white/20">
          +{d}
        </button>
      ))}
      <span className="text-xs text-white/50">rpm</span>
      {draft !== null && draft !== v.speed_set_rpm && (
        <>
          <button
            disabled={!connected}
            onClick={() => {
              setVad(vad, { speed_rpm: draft });
              setDraft(null);
            }}
            className="rounded bg-amber-400 px-3 py-1 font-semibold text-black disabled:opacity-40"
          >
            Confirm {Math.round(v.speed_set_rpm)} → {Math.round(draft)}
          </button>
          <button onClick={() => setDraft(null)} className="rounded border border-white/30 px-2 py-1">
            Cancel
          </button>
        </>
      )}
    </div>
  );
}

/** Staged numeric setting with +/- steps and Confirm (sweep, FdO2). */
export function StagedSetting({
  label, value, unit, steps, min, max, fmt, onConfirm,
}: {
  label: string; value: number; unit: string; steps: number[]; min: number; max: number;
  fmt: (x: number) => string; onConfirm: (x: number) => void;
}) {
  const connected = useSimStore((s) => s.status === "open");
  const [draft, setDraft] = useState<number | null>(null);
  const target = draft ?? value;
  const step = (d: number) => setDraft(Math.round(Math.max(min, Math.min(max, target + d)) * 100) / 100);
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-sm">
      <span className="w-14 text-white/60">{label}</span>
      {steps.filter((d) => d < 0).map((d) => (
        <button key={d} onClick={() => step(d)} className="rounded bg-white/10 px-2 py-0.5 font-mono hover:bg-white/20">−</button>
      ))}
      <span className={`w-14 text-center font-mono ${draft !== null ? "text-amber-300" : ""}`}>{fmt(target)}</span>
      {steps.filter((d) => d > 0).map((d) => (
        <button key={d} onClick={() => step(d)} className="rounded bg-white/10 px-2 py-0.5 font-mono hover:bg-white/20">+</button>
      ))}
      <span className="text-xs text-white/50">{unit}</span>
      {draft !== null && draft !== value && (
        <>
          <button
            disabled={!connected}
            onClick={() => { onConfirm(draft); setDraft(null); }}
            className="rounded bg-amber-400 px-2 py-0.5 text-xs font-semibold text-black disabled:opacity-40"
          >
            Confirm {fmt(value)} → {fmt(draft)}
          </button>
          <button onClick={() => setDraft(null)} className="rounded border border-white/30 px-2 py-0.5 text-xs">Cancel</button>
        </>
      )}
    </div>
  );
}

const pct = (x: number | null | undefined) => (x == null ? "--" : `${Math.round(x * 100)}`);

/** Circuit oxygenator: oxy-RVAD (RA blood oxygenated before the PA) or in the LA-FA circuit (before the femoral artery). */
export function CircuitOxygenator({ v, vad = "rvad" }: { v: TemporaryVADStatus; vad?: Vad }) {
  const setVad = useSimStore((s) => s.setTemporaryVad);
  const connected = useSimStore((s) => s.status === "open");
  const pump = vad === "rvad" ? "RVAD" : "LA-FA";
  const heart = vad === "rvad" ? "the RV" : "the LV";
  if (!v.oxygenator) {
    return (
      <div className="flex items-center justify-between border-t border-white/10 px-3 py-2 text-xs">
        <span className="text-white/50">No oxygenator in circuit</span>
        <button
          disabled={!connected}
          onClick={() => { if (window.confirm(`Splice a primed oxygenator into the ${pump} circuit?`)) setVad(vad, { oxygenator: true }); }}
          className="rounded border border-sky-400/60 px-2 py-1 text-sky-200 hover:bg-sky-400/10 disabled:opacity-40"
        >
          {vad === "rvad" ? "Add oxygenator (oxy-RVAD)" : "Add oxygenator"}
        </button>
      </div>
    );
  }
  const dp = v.transmembrane_pressure_mmhg ?? 0;
  const exchanging = (v.oxygenator_exchange_remaining_s ?? 0) > 0;
  const sweepOff = (v.sweep_lpm ?? 0) < 0.2;
  return (
    <div className="border-t border-white/10 px-3 py-2">
      <div className="mb-1.5 flex items-baseline justify-between">
        <span className="text-sm font-semibold text-sky-200">Oxygenator</span>
        {exchanging && <span className="animate-pulse text-xs font-bold text-red-400">EXCHANGE · pump off {Math.round(v.oxygenator_exchange_remaining_s ?? 0)} s</span>}
      </div>
      <div className="mb-2 grid grid-cols-4 gap-2">
        <Readout label="Pre SO₂" value={pct(v.pre_oxygenator_saturation)} unit="%" size="text-lg" />
        <Readout label="Post SO₂" value={pct(v.post_oxygenator_saturation)} unit="%" size="text-lg"
          tone={v.post_oxygenator_saturation != null && v.post_oxygenator_saturation < 0.95 ? "text-yellow-300" : "text-white"} />
        <Readout label="ΔP" value={String(Math.round(dp))} unit="mmHg" size="text-lg" tone={dp > 50 ? "text-yellow-300" : "text-white"}
          sub={`pre ${Math.round(v.pre_membrane_pressure_mmhg ?? 0)} · post ${Math.round(v.post_membrane_pressure_mmhg ?? 0)}`} />
        <Readout label="Sweep" value={(v.sweep_lpm ?? 0).toFixed(1)} unit="L/min" size="text-lg" tone={sweepOff ? "text-red-400" : "text-white"}
          sub={`FdO₂ ${pct(v.fio2)}%`} />
      </div>
      <div className="space-y-1.5">
        <StagedSetting key={`s${v.sweep_lpm}`} label="Sweep" value={v.sweep_lpm ?? 0} unit="L/min" steps={[-0.5, 0.5]} min={0} max={10}
          fmt={(x) => x.toFixed(1)} onConfirm={(x) => setVad(vad, { sweep_lpm: x })} />
        <StagedSetting key={`f${v.fio2}`} label="FdO₂" value={v.fio2 ?? 1} unit="%" steps={[-0.1, 0.1]} min={0.21} max={1}
          fmt={(x) => `${Math.round(x * 100)}`} onConfirm={(x) => setVad(vad, { fio2: x })} />
      </div>
      <div className="mt-2 flex flex-wrap gap-2 text-xs">
        <button
          disabled={!connected || exchanging}
          onClick={() => { if (window.confirm(`Change out the ${pump} oxygenator? The pump stops for about 45 s and ${heart} carries the circulation: ventilator to full support and pressors ready first.`)) setVad(vad, { exchange_oxygenator: true }); }}
          className="rounded border border-white/25 px-2 py-1 hover:bg-white/10 disabled:opacity-40"
        >
          Exchange oxygenator
        </button>
        <button
          disabled={!connected || exchanging}
          onClick={() => { if (window.confirm(`Take the oxygenator out of the ${pump} circuit?`)) setVad(vad, { oxygenator: false }); }}
          className="rounded border border-white/15 px-2 py-1 text-white/60 hover:bg-white/10 disabled:opacity-40"
        >
          Remove oxygenator
        </button>
      </div>
    </div>
  );
}

function VadPanel({ vad, v }: { vad: Vad; v: TemporaryVADStatus }) {
  const setVad = useSimStore((s) => s.setTemporaryVad);
  const connected = useSimStore((s) => s.status === "open");
  const source = vad === "rvad" ? "rvad" : "temp_lvad";
  const name = vad === "rvad" ? "RVAD" : "LVAD";
  const stopped = !v.powered && !v.hand_crank;
  return (
    <div className="border-t border-white/10 first:border-t-0">
      <div className="flex items-baseline justify-between px-3 pt-2">
        <span className="font-semibold">
          {name}{v.oxygenator ? " + oxygenator" : ""} <span className="text-xs font-normal text-white/55">· {CANNULA_LABEL[v.cannula] ?? v.cannula}</span>
        </span>
        <span className={`font-mono text-xs ${stopped ? "text-red-400" : "text-white/60"}`}>
          {stopped ? "STOPPED" : `${Math.round(v.speed_rpm).toLocaleString()} rpm${v.hand_crank ? " · hand crank" : ""}`}
        </span>
      </div>
      <ConsoleAlarmBanner source={source} titles={titles(source, name)} />
      <div className="grid grid-cols-[1fr_150px]">
        <ScrollingTrace
          title="Pump flow"
          traces={[{ channel: vad === "rvad" ? "rvadflow" : "tlvadflow", color: vad === "rvad" ? "#60a5fa" : "#f87171", label: "L/min" }]}
          unit="L/min"
          autoStep={2}
          minSpan={8}
          className="h-28"
        />
        <div className="space-y-1.5 border-l border-white/10 p-2">
          <Readout
            label="Flow"
            value={v.flow_lpm.toFixed(1)}
            unit="L/min"
            sub={`min ${v.flow_min_lpm.toFixed(1)} · max ${v.flow_max_lpm.toFixed(1)}`}
            tone={v.chatter || v.flow_lpm < v.low_flow_alarm_lpm ? "text-red-400" : "text-white"}
          />
          <Readout
            label="Inlet pressure"
            value={String(Math.round(v.inlet_pressure_mmhg))}
            unit="mmHg"
            sub={`outlet ${Math.round(v.outlet_pressure_mmhg)} mmHg`}
            tone={v.inlet_pressure_mmhg < -50 ? "text-yellow-300" : "text-white"}
            size="text-xl"
          />
        </div>
      </div>
      <div className="space-y-2 px-3 pb-3 pt-2">
        <SpeedControl key={v.speed_set_rpm} vad={vad} v={v} />
        <div className="flex flex-wrap gap-2 text-xs">
          {!v.powered && !v.hand_crank && (
            <button disabled={!connected} onClick={() => setVad(vad, { hand_crank: true })} className="animate-pulse rounded border border-red-400 bg-red-700 px-2 py-1 font-bold">
              Hand crank
            </button>
          )}
          {!v.powered && (
            <button disabled={!connected} onClick={() => setVad(vad, { restore_power: true })} className="rounded border border-white/30 px-2 py-1 hover:bg-white/10">
              Restore console power
            </button>
          )}
          {vad === "rvad" && (
            <button disabled={!connected} onClick={() => setVad(vad, { reposition: true })} className="rounded border border-white/20 px-2 py-1 hover:bg-white/10">
              Reposition cannula into PA (fluoro)
            </button>
          )}
        </div>
      </div>
      {vad === "rvad" && <CircuitOxygenator v={v} />}
    </div>
  );
}

/** Temporary centrifugal VAD console (generic styling): one panel per running pump (RVAD, LVAD or both = BiVAD). */
export default function TemporaryVadConsole() {
  const rvad = useSimStore((s) => s.readouts?.rvad ?? null);
  const anyLvad = useSimStore((s) => s.readouts?.temp_lvad ?? null);
  const lvad = anyLvad?.percutaneous ? null : anyLvad; // the percutaneous LA-FA pump has its own console
  const relieve = useSimStore((s) => s.relieveTamponade);
  const connected = useSimStore((s) => s.status === "open");
  const lastReply = useSimStore((s) => s.lastReply);
  if (!rvad && !lvad) return null;
  const left = lvad ?? anyLvad;
  const imbalance = rvad && left && rvad.flow_lpm >= left.flow_lpm - 0.3;
  return (
    <section className="overflow-hidden rounded-lg border border-white/20 bg-zinc-950 text-white" aria-label="Temporary VAD console">
      <header className="flex items-center justify-between border-b border-white/10 px-3 py-2">
        <span className="text-sm font-bold tracking-wide">Temporary centrifugal VAD {rvad && lvad ? "· BiVAD" : ""}</span>
        {imbalance && <span className="rounded bg-yellow-400/20 px-2 py-0.5 text-xs text-yellow-200">RVAD flow ≥ left-sided flow</span>}
      </header>
      {lvad && <VadPanel vad="lvad" v={lvad} />}
      {rvad && <VadPanel vad="rvad" v={rvad} />}
      <div className="flex flex-wrap items-center gap-2 border-t border-white/10 px-3 py-2 text-xs">
        <span className="text-white/50">Physician procedure</span>
        <button
          disabled={!connected}
          onClick={() => {
            if (window.confirm("Call cardiac surgery for bedside chest re-exploration?")) relieve("surgical_reexploration");
          }}
          className="rounded border border-white/25 px-2 py-1 hover:bg-white/10 disabled:opacity-40"
        >
          Call re-exploration
        </button>
        {lastReply && <span className={lastReply.ok ? "text-emerald-400" : "text-red-400"}>{lastReply.text}</span>}
      </div>
    </section>
  );
}
