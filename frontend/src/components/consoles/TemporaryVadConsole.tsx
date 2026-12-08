"use client";

import { useState } from "react";
import ConsoleAlarmBanner from "@/components/consoles/ConsoleAlarmBanner";
import Readout from "@/components/consoles/ConsoleReadout";
import ScrollingTrace from "@/components/consoles/ScrollingTrace";
import type { TemporaryVADStatus } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

type Vad = "rvad" | "lvad";

const CANNULA_LABEL: Record<string, string> = {
  RVAD_Dual_Lumen: "Dual-lumen cannula (RIJ): RA → PA",
  LA_to_aorta: "Left atrium → ascending aorta",
  LV_apex_to_aorta: "LV apex → ascending aorta",
};

function titles(source: string, name: string): Record<string, string> {
  return {
    [`${source}.power_failure`]: `${name} stopped: power failure`,
    [`${source}.hand_crank`]: `${name} on hand crank`,
    [`${source}.suction`]: `${name} inflow chatter`,
    [`${source}.inlet_pressure_low`]: "Low inlet pressure",
    [`${source}.low_flow`]: "Low flow",
    [`${source}.position`]: "Cannula position",
    [`${source}.circuit_thrombus`]: "Circuit thrombus?",
  };
}

/** Staged speed change: pick a new speed, then confirm (no live dragging of a running pump). */
function SpeedControl({ vad, v }: { vad: Vad; v: TemporaryVADStatus }) {
  const setVad = useSimStore((s) => s.setTemporaryVad);
  const connected = useSimStore((s) => s.status === "open");
  const [draft, setDraft] = useState<number | null>(null);
  const target = draft ?? v.speed_set_rpm;
  const step = (d: number) => setDraft(Math.max(0, Math.min(5500, target + d)));
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <span className="text-white/60">Speed</span>
      {[-200, -100].map((d) => (
        <button key={d} onClick={() => step(d)} className="rounded bg-white/10 px-2 py-1 font-mono hover:bg-white/20">
          {d}
        </button>
      ))}
      <span className={`w-20 text-center font-mono text-lg ${draft !== null ? "text-amber-300" : ""}`}>{Math.round(target)}</span>
      {[100, 200].map((d) => (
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
          {name} <span className="text-xs font-normal text-white/55">· {CANNULA_LABEL[v.cannula] ?? v.cannula}</span>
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
    </div>
  );
}

/** Temporary centrifugal VAD console (generic styling): one panel per running pump (RVAD, LVAD or both = BiVAD). */
export default function TemporaryVadConsole() {
  const rvad = useSimStore((s) => s.readouts?.rvad ?? null);
  const lvad = useSimStore((s) => s.readouts?.temp_lvad ?? null);
  const relieve = useSimStore((s) => s.relieveTamponade);
  const connected = useSimStore((s) => s.status === "open");
  const lastReply = useSimStore((s) => s.lastReply);
  if (!rvad && !lvad) return null;
  const imbalance = rvad && lvad && rvad.flow_lpm >= lvad.flow_lpm - 0.3;
  return (
    <section className="overflow-hidden rounded-lg border border-white/20 bg-zinc-950 text-white" aria-label="Temporary VAD console">
      <header className="flex items-center justify-between border-b border-white/10 px-3 py-2">
        <span className="text-sm font-bold tracking-wide">Temporary centrifugal VAD {rvad && lvad ? "· BiVAD" : ""}</span>
        {imbalance && <span className="rounded bg-yellow-400/20 px-2 py-0.5 text-xs text-yellow-200">RVAD flow ≥ LVAD flow</span>}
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
