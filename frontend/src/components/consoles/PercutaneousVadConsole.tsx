"use client";

import { useState } from "react";
import ConsoleAlarmBanner from "@/components/consoles/ConsoleAlarmBanner";
import Readout from "@/components/consoles/ConsoleReadout";
import ScrollingTrace from "@/components/consoles/ScrollingTrace";
import { CircuitOxygenator, SpeedControl, StagedSetting, titles } from "@/components/consoles/TemporaryVadConsole";
import PercutaneousVadCircuitMap from "@/components/imaging/PercutaneousVadCircuitMap";
import { so2Color } from "@/components/imaging/EcmoCircuitAndCannulaMap";
import { useSimStore } from "@/store/useSimStore";

const SOURCE = "temp_lvad";
const ALARM_TITLES: Record<string, string> = {
  ...titles(SOURCE, "LA-FA pump"),
  [`${SOURCE}.suction`]: "LA suction / inflow chatter",
  [`${SOURCE}.repositioning`]: "Cannula repositioning",
  [`${SOURCE}.infusate_high_pressure`]: "Infusate pressure high",
  [`${SOURCE}.infusate_low_pressure`]: "Infusate pressure low",
  [`${SOURCE}.seal`]: "No infusate to pump seal",
  [`${SOURCE}.limb_ischemia`]: "Leg ischaemia",
};

/**
 * Percutaneous transseptal left atrial -> femoral artery centrifugal VAD console (generic styling, no
 * manufacturer names). Speed 3000-7500 rpm, flow trace, infusate (rate, pressure, bag), cannulated-leg
 * NIRS, inflow blood colour, bedside actions (reposition the transseptal cannula, distal perfusion catheter,
 * clear the infusate line / hang a new bag), the optional circuit oxygenator, and the patient & circuit map.
 */
export default function PercutaneousVadConsole() {
  const v = useSimStore((s) => s.readouts?.temp_lvad ?? null);
  const setVad = useSimStore((s) => s.setTemporaryVad);
  const connected = useSimStore((s) => s.status === "open");
  const lastReply = useSimStore((s) => s.lastReply);
  const [mapOpen, setMapOpen] = useState(true);
  const [expanded, setExpanded] = useState(false);
  const pc = v?.percutaneous;
  if (!v || !pc) return null;
  const stopped = !v.powered && !v.hand_crank;
  const infBad = pc.infusate_rate_ml_h < 2 || pc.infusate_pressure_mmhg > 1100;
  const darkInflow = pc.inflow_saturation != null && pc.inflow_saturation < 0.85;
  const confirm = (msg: string, fn: () => void) => { if (window.confirm(msg)) fn(); };
  const map = <PercutaneousVadCircuitMap v={v} />;
  return (
    <section className="overflow-hidden rounded-lg border border-white/20 bg-zinc-950 text-white" aria-label="Percutaneous LA-FA VAD console">
      <header className="flex items-baseline justify-between border-b border-white/10 px-3 py-2">
        <span className="text-sm font-bold tracking-wide">
          Percutaneous LA→FA VAD{v.oxygenator ? " + oxygenator" : ""}
          <span className="ml-2 text-xs font-normal text-white/55">21 Fr transseptal inflow · {pc.arterial_cannula_fr} Fr femoral arterial return</span>
        </span>
        <span className={`font-mono text-xs ${stopped ? "text-red-400" : "text-white/60"}`}>
          {stopped ? "STOPPED" : `${Math.round(v.speed_rpm).toLocaleString()} rpm${v.hand_crank ? " · hand crank" : ""}`}
        </span>
      </header>
      <ConsoleAlarmBanner source={SOURCE} titles={ALARM_TITLES} />
      <div className="grid grid-cols-[1fr_160px]">
        <ScrollingTrace title="Pump flow" traces={[{ channel: "tlvadflow", color: "#f87171", label: "L/min" }]} unit="L/min" autoStep={2} minSpan={8} className="h-28" />
        <div className="space-y-1.5 border-l border-white/10 p-2">
          <Readout label="Flow" value={v.flow_lpm.toFixed(1)} unit="L/min" sub={`min ${v.flow_min_lpm.toFixed(1)} · max ${v.flow_max_lpm.toFixed(1)}`}
            tone={v.chatter || v.flow_lpm < v.low_flow_alarm_lpm ? "text-red-400" : "text-white"} />
          <Readout label="Inlet pressure" value={String(Math.round(v.inlet_pressure_mmhg))} unit="mmHg" size="text-xl"
            tone={v.inlet_pressure_mmhg < -50 ? "text-yellow-300" : "text-white"} />
        </div>
      </div>
      <div className="grid grid-cols-3 gap-2 px-3 pt-2">
        <Readout label="Infusate" value={pc.infusate_rate_ml_h.toFixed(0)} unit="mL/h" size="text-lg" tone={infBad ? "text-red-400" : "text-white"}
          sub={`${Math.round(pc.infusate_pressure_mmhg)} mmHg · bag ${Math.round(pc.infusate_bag_ml)}`} />
        <Readout label="Leg NIRS" value={String(Math.round(pc.limb_nirs))} unit="%" size="text-lg"
          tone={pc.limb_nirs < 40 ? "text-red-400" : pc.limb_nirs < 50 ? "text-yellow-300" : "text-white"} sub={pc.distal_perfusion ? "DPC in place" : "no DPC"} />
        <div className="rounded border border-white/10 bg-black/40 px-2 py-1.5">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-white/50">Inflow line</div>
          <div className="mt-1 flex items-center gap-2">
            <span className="inline-block h-5 w-8 rounded-sm border border-white/30" style={{ background: so2Color(pc.inflow_saturation ?? null) }} aria-label="Inflow blood colour" />
            <span className={`text-xs ${darkInflow ? "font-bold text-red-300" : "text-white/70"}`}>{darkInflow ? "dark" : "bright red"}</span>
            {pc.reposition_remaining_s ? <span className="text-[11px] text-amber-300">repositioning {Math.round(pc.reposition_remaining_s)} s</span> : null}
          </div>
        </div>
        {/* No tip position on the console: the pump cannot see it. Imaging (TEE / CXR / map) and the inflow colour tell. */}
      </div>
      <div className="space-y-2 px-3 pb-3 pt-2">
        <SpeedControl key={v.speed_set_rpm} vad="lvad" v={v} min={3000} max={7500} steps={[100, 250]} />
        <StagedSetting key={`i${pc.infusate_rate_set_ml_h}`} label="Infusate" value={pc.infusate_rate_set_ml_h} unit="mL/h" steps={[-2, 2]} min={0} max={30}
          fmt={(x) => x.toFixed(0)} onConfirm={(x) => setVad("lvad", { infusate_rate_ml_h: x })} />
        <div className="flex flex-wrap gap-2 text-xs">
          {stopped && (
            <button disabled={!connected} onClick={() => setVad("lvad", { hand_crank: true })} className="animate-pulse rounded border border-red-400 bg-red-700 px-2 py-1 font-bold">Hand crank</button>
          )}
          {!v.powered && (
            <button disabled={!connected} onClick={() => setVad("lvad", { restore_power: true })} className="rounded border border-white/30 px-2 py-1 hover:bg-white/10">Restore console power</button>
          )}
          <button disabled={!connected || pc.inflow_position === "la" || !!pc.reposition_remaining_s}
            onClick={() => confirm("Readvance the transseptal cannula into the left atrium under TEE / fluoroscopy (about 90 s)? Turn the pump down first to limit the shunt.", () => setVad("lvad", { reposition: true }))}
            className="rounded border border-white/25 px-2 py-1 hover:bg-white/10 disabled:opacity-40">
            Reposition transseptal cannula (TEE / fluoro)
          </button>
          <button disabled={!connected || pc.distal_perfusion}
            onClick={() => confirm("Place an antegrade distal perfusion catheter in the cannulated leg?", () => setVad("lvad", { distal_perfusion: true }))}
            className="rounded border border-white/25 px-2 py-1 hover:bg-white/10 disabled:opacity-40">
            Place distal perfusion catheter
          </button>
          <button disabled={!connected} onClick={() => setVad("lvad", { infusate_action: "clear_line" })} className="rounded border border-sky-400/50 px-2 py-1 text-sky-200 hover:bg-sky-400/10 disabled:opacity-40">
            Clear infusate line
          </button>
          <button disabled={!connected} onClick={() => setVad("lvad", { infusate_action: "change_bag" })} className="rounded border border-sky-400/50 px-2 py-1 text-sky-200 hover:bg-sky-400/10 disabled:opacity-40">
            New infusate bag / reconnect
          </button>
        </div>
        {lastReply && <div className={`text-xs ${lastReply.ok ? "text-emerald-400" : "text-red-400"}`}>{lastReply.text}</div>}
      </div>
      <CircuitOxygenator v={v} vad="lvad" />
      <div className="border-t border-white/10">
        <div className="flex items-center justify-between px-3 py-1.5 text-xs">
          <button onClick={() => setMapOpen((o) => !o)} className="font-semibold text-white/80 hover:text-white">
            {mapOpen ? "▾" : "▸"} Patient & circuit map
          </button>
          {mapOpen && <button onClick={() => setExpanded(true)} className="rounded border border-white/25 px-2 py-0.5 hover:bg-white/10">Expand</button>}
        </div>
        {mapOpen && <div className="px-2 pb-2">{map}</div>}
      </div>
      {expanded && (
        <div className="fixed inset-0 z-50 flex flex-col bg-black/90 p-4" role="dialog" aria-label="Percutaneous LA-FA VAD map, full screen">
          <div className="mb-2 flex justify-end">
            <button onClick={() => setExpanded(false)} className="rounded border border-white/30 px-3 py-1 text-sm text-white hover:bg-white/10">Close ✕</button>
          </div>
          <div className="mx-auto w-full max-w-5xl flex-1 overflow-auto">{map}</div>
        </div>
      )}
    </section>
  );
}
