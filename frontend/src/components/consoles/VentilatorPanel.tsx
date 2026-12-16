"use client";

import { useState, type ReactNode } from "react";
import ConsoleAlarmBanner from "@/components/consoles/ConsoleAlarmBanner";
import ScrollingTrace from "@/components/consoles/ScrollingTrace";
import type { Ventilator, VentChanges } from "@/lib/telemetry";
import { spokenText } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";
import { postOrder } from "@/components/comms/useVoiceLink";

/**
 * Generic ICU ventilator: live airway pressure, flow and volume curves, measured mechanics and the
 * settings (mode, tidal volume or inspiratory pressure, rate, PEEP, FiO2, Ti, tube size, tube
 * compensation). Changes are staged and applied with "Confirm", as on a bedside ventilator.
 */

const ALARM_TITLES: Record<string, string> = {
  "vent.disconnect": "Disconnect / apnoea",
  "vent.high_peak": "High airway pressure",
  "vent.high_plateau": "High plateau",
  "vent.auto_peep": "Intrinsic PEEP",
  "vent.low_vte": "Low exhaled Vt",
};

const fmt = (x: number | null | undefined, d = 0) => (x == null ? "--" : x.toFixed(d));

function Measured({ label, value, unit, tone = "text-white", sub }: { label: string; value: string; unit: string; tone?: string; sub?: string }) {
  return (
    <div className="rounded border border-white/10 bg-black/50 px-2 py-1">
      <div className="flex items-baseline justify-between text-[10px] font-semibold uppercase tracking-wider text-white/50">
        <span>{label}</span>
        <span className="normal-case">{unit}</span>
      </div>
      <div className={`font-mono text-xl leading-tight tabular-nums ${tone}`}>{value}</div>
      {sub && <div className="text-[10px] text-white/45">{sub}</div>}
    </div>
  );
}

interface KnobProps {
  label: string;
  value: number;
  unit: string;
  step: number;
  min: number;
  max: number;
  digits?: number;
  changed: boolean;
  onChange: (v: number) => void;
  display?: (v: number) => string;
}

function Knob({ label, value, unit, step, min, max, digits = 0, changed, onChange, display }: KnobProps) {
  const set = (v: number) => onChange(Math.min(max, Math.max(min, Math.round(v / step) * step)));
  return (
    <div className={`rounded-lg border px-2 py-1.5 ${changed ? "border-amber-400 bg-amber-400/10" : "border-white/15 bg-white/5"}`}>
      <div className="text-[10px] font-semibold uppercase tracking-wider text-white/55">{label}</div>
      <div className="flex items-center justify-between gap-1">
        <button aria-label={`${label} down`} onClick={() => set(value - step)} className="h-7 w-7 rounded bg-white/10 text-lg leading-none hover:bg-white/20">
          −
        </button>
        <span className="font-mono text-lg tabular-nums">{display ? display(value) : value.toFixed(digits)}</span>
        <button aria-label={`${label} up`} onClick={() => set(value + step)} className="h-7 w-7 rounded bg-white/10 text-lg leading-none hover:bg-white/20">
          +
        </button>
      </div>
      <div className="text-center text-[10px] text-white/45">{unit}</div>
    </div>
  );
}

type Draft = Required<Pick<VentChanges, "mode" | "rate" | "tidal_volume_ml" | "inspiratory_pressure" | "ti_s" | "peep" | "fio2" | "ett_id_mm" | "atc_percent">>;

function fromVent(v: Ventilator): Draft {
  return {
    mode: v.mode,
    rate: v.set_rate,
    tidal_volume_ml: v.set_tidal_volume_ml,
    inspiratory_pressure: v.inspiratory_pressure,
    ti_s: v.ti_s,
    peep: v.peep,
    fio2: v.fio2,
    ett_id_mm: v.ett_id_mm,
    atc_percent: v.atc_percent,
  };
}

function Settings({ vent }: { vent: Ventilator }) {
  const setVent = useSimStore((s) => s.setVent);
  const connected = useSimStore((s) => s.status === "open");
  const live = fromVent(vent);
  const [draft, setDraft] = useState<Draft>(live);
  const diff = (Object.keys(draft) as (keyof Draft)[]).filter((k) => draft[k] !== live[k]);
  const ch = (k: keyof Draft) => diff.includes(k);
  const upd = (k: keyof Draft) => (v: number) => setDraft((d) => ({ ...d, [k]: v }));
  const period = 60 / draft.rate;
  const ie = draft.ti_s < period ? `1:${((period - draft.ti_s) / draft.ti_s).toFixed(1)}` : "inverse";
  const apply = () => {
    const changes: VentChanges = {};
    for (const k of diff) (changes as Record<string, unknown>)[k] = draft[k];
    setVent(changes);
  };
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2 text-xs">
        <span className="text-white/55">Mode</span>
        {(["VC", "PC"] as const).map((m) => (
          <button
            key={m}
            onClick={() => setDraft((d) => ({ ...d, mode: m }))}
            className={`rounded px-2.5 py-1 font-semibold ${draft.mode === m ? (ch("mode") ? "bg-amber-400 text-black" : "bg-sky-600 text-white") : "bg-white/10 text-white/70 hover:bg-white/20"}`}
          >
            {m === "VC" ? "Volume control" : "Pressure control"}
          </button>
        ))}
        <span className="ml-auto font-mono text-white/55">I:E {ie}</span>
      </div>
      <div className="grid grid-cols-4 gap-1.5">
        {draft.mode === "VC" ? (
          <Knob label="Vt" value={draft.tidal_volume_ml} unit="mL" step={10} min={150} max={900} changed={ch("tidal_volume_ml")} onChange={upd("tidal_volume_ml")} />
        ) : (
          <Knob label="P insp" value={draft.inspiratory_pressure} unit="cmH₂O > PEEP" step={1} min={5} max={40} changed={ch("inspiratory_pressure")} onChange={upd("inspiratory_pressure")} />
        )}
        <Knob label="Rate" value={draft.rate} unit="/min" step={1} min={4} max={40} changed={ch("rate")} onChange={upd("rate")} />
        <Knob label="PEEP" value={draft.peep} unit="cmH₂O" step={1} min={0} max={24} changed={ch("peep")} onChange={upd("peep")} />
        <Knob label="FiO₂" value={draft.fio2} unit="%" step={0.05} min={0.21} max={1} changed={ch("fio2")} onChange={upd("fio2")} display={(v) => `${Math.round(v * 100)}`} />
        <Knob label="Ti" value={draft.ti_s} unit="s" step={0.1} min={0.4} max={3} digits={1} changed={ch("ti_s")} onChange={upd("ti_s")} />
        <Knob label="ETT ID" value={draft.ett_id_mm} unit="mm" step={0.5} min={5} max={9} digits={1} changed={ch("ett_id_mm")} onChange={upd("ett_id_mm")} />
        <Knob label="ATC" value={draft.atc_percent} unit={draft.mode === "PC" ? "% tube comp." : "% (PC only)"} step={10} min={0} max={100} changed={ch("atc_percent")} onChange={upd("atc_percent")} />
        <div className="flex flex-col gap-1">
          <button
            disabled={!connected || diff.length === 0}
            onClick={apply}
            className="flex-1 rounded-lg bg-amber-400 px-2 font-bold text-black disabled:bg-white/10 disabled:text-white/40"
          >
            Confirm{diff.length ? ` (${diff.length})` : ""}
          </button>
          <button disabled={diff.length === 0} onClick={() => setDraft(live)} className="rounded border border-white/20 py-0.5 text-xs text-white/70 disabled:opacity-30">
            Cancel
          </button>
        </div>
      </div>
      <div className="flex flex-wrap gap-2 text-xs">
        <button disabled={!connected} onClick={() => setVent({ suction_ett: true })} className="rounded border border-white/20 px-2 py-1 hover:bg-white/10 disabled:opacity-40">
          Suction ETT
        </button>
        <button disabled={!connected} onClick={() => setVent({ bronchodilator: true })} className="rounded border border-white/20 px-2 py-1 hover:bg-white/10 disabled:opacity-40">
          Inline bronchodilator
        </button>
        {(vent.bronchodilator_remaining_s ?? 0) > 0 && (
          <span className="self-center text-emerald-300/80">bronchodilator given {Math.floor((600 - (vent.bronchodilator_remaining_s ?? 0)) / 60)}:{String(Math.floor((600 - (vent.bronchodilator_remaining_s ?? 0)) % 60)).padStart(2, "0")} ago</span>
        )}
        <button
          disabled={!connected}
          onClick={() => {
            if (window.confirm("Extubate the patient? The ventilator is removed and the patient breathes spontaneously.")) setVent({ intubate: false });
          }}
          className="ml-auto rounded border border-white/20 px-2 py-1 text-white/70 hover:bg-white/10 disabled:opacity-40"
        >
          Extubate
        </button>
        {vent.disconnected && (
          <button disabled={!connected} onClick={() => setVent({ reconnect: true })} className="animate-pulse rounded border border-red-400 bg-red-700 px-2 py-1 font-bold text-white">
            Reconnect circuit
          </button>
        )}
      </div>
    </div>
  );
}

/**
 * The AI Respiratory Therapist at the vent: the RT's latest line, and one-tap asks that go through the same
 * closed-loop order path as a spoken order (read-back, then the RT acts and reports).
 */
function RtStrip() {
  const roomId = useSimStore((s) => s.roomId);
  const connected = useSimStore((s) => s.status === "open");
  const last = useSimStore((s) => {
    for (let i = s.timeline.length - 1; i >= 0; i--) if (s.timeline[i].actor.role === "ai_rt") return s.timeline[i];
    return null;
  });
  const rtName = useSimStore((s) => s.cast?.members.ai_rt?.name);
  const [err, setErr] = useState<string | null>(null);
  const ask = (text: string) => {
    if (!roomId) return;
    setErr(null);
    postOrder(roomId, text, "text").catch((e: Error) => setErr(e.message));
  };
  const btn = "rounded border border-emerald-500/40 px-2 py-0.5 text-emerald-200 hover:bg-emerald-500/15 disabled:opacity-40";
  return (
    <div className="flex flex-wrap items-center gap-2 border-t border-white/10 bg-emerald-950/20 px-3 py-1.5 text-xs" aria-label="AI Respiratory Therapist">
      <span className="rounded bg-emerald-700/60 px-1.5 py-0.5 font-bold text-emerald-50">{rtName ? `${rtName} · RT (AI)` : "AI RT"}</span>
      <span className="min-w-0 flex-1 truncate text-white/75" title={last ? spokenText(last) : undefined}>
        {last ? spokenText(last) : "Respiratory therapist at the vent. Say or type \"RT, …\" to give vent orders."}
      </span>
      <button disabled={!connected} onClick={() => ask("RT, vent check")} className={btn}>Read mechanics</button>
      <button disabled={!connected} onClick={() => ask("RT, draw an ABG")} className={btn}>Blood gas</button>
      {err && <span className="text-red-300">{err}</span>}
    </div>
  );
}

/** Shown instead of the ventilator while the patient breathes on their own. */
function AirwayCard({ vent }: { vent: Ventilator }) {
  const setVent = useSimStore((s) => s.setVent);
  const connected = useSimStore((s) => s.status === "open");
  return (
    <section className="flex flex-wrap items-center gap-3 rounded-lg border border-white/15 bg-zinc-950 px-3 py-2 text-sm text-white" aria-label="Airway">
      <span className="font-semibold">Airway</span>
      <span className="text-white/65">Not intubated · breathing spontaneously · supplemental O₂ FiO₂ {Math.round(vent.fio2 * 100)}%</span>
      <button
        disabled={!connected}
        onClick={() => {
          if (window.confirm("Intubate the patient and start mechanical ventilation?")) setVent({ intubate: true });
        }}
        className="ml-auto rounded-lg border border-sky-400/60 bg-sky-950/60 px-3 py-1 font-semibold text-sky-100 hover:bg-sky-900/70 disabled:opacity-40"
      >
        Intubate
      </button>
    </section>
  );
}

export default function VentilatorPanel() {
  const vent = useSimStore((s) => s.readouts?.ventilator);
  if (!vent) return null;
  if (vent.intubated === false) return <AirwayCard vent={vent} />;
  const v = vent;
  const hiPeak = (v.peak_pressure ?? 0) > 40;
  const hiPlat = (v.plateau_pressure ?? 0) > 30;
  const autoPeep = (v.auto_peep ?? 0) > 5;
  const row: ReactNode = (
    <div className="grid grid-cols-2 gap-1.5">
      <Measured label="P peak" value={fmt(v.peak_pressure)} unit="cmH₂O" tone={hiPeak ? "text-red-400" : "text-yellow-200"} />
      <Measured label="P plat" value={fmt(v.plateau_pressure)} unit="cmH₂O" tone={hiPlat ? "text-yellow-300" : "text-yellow-200"} />
      <Measured label="P mean" value={fmt(v.mean_pressure)} unit="cmH₂O" tone="text-yellow-200" />
      <Measured label="PEEP tot" value={fmt(v.total_peep)} unit="cmH₂O" tone={autoPeep ? "text-yellow-300" : "text-yellow-200"} sub={`auto-PEEP ${fmt(v.auto_peep, 1)}`} />
      <Measured label="ΔP drive" value={fmt(v.driving_pressure)} unit="cmH₂O" tone={(v.driving_pressure ?? 0) > 15 ? "text-yellow-300" : "text-white"} />
      <Measured label="Vte" value={fmt(v.exhaled_tidal_volume_ml)} unit="mL" tone="text-emerald-300" />
      <Measured label="MVe" value={fmt(v.minute_ventilation_lpm, 1)} unit="L/min" tone="text-emerald-300" />
      <Measured label="f tot" value={String(v.measured_rate)} unit="/min" tone="text-emerald-300" />
      <Measured label="C stat" value={fmt(v.static_compliance)} unit="mL/cmH₂O" />
      <Measured label="C dyn" value={fmt(v.dynamic_compliance)} unit="mL/cmH₂O" />
      <Measured label="R aw" value={fmt(v.resistance)} unit="cmH₂O/L/s" sub="incl. tube" />
      <Measured label="PIF" value={fmt(v.peak_flow_lpm)} unit="L/min" sub={`P trach ${fmt(v.peak_tracheal_pressure)}`} />
    </div>
  );
  return (
    <section className="overflow-hidden rounded-lg border border-white/20 bg-zinc-950 text-white" aria-label="Ventilator">
      <header className="flex flex-wrap items-baseline justify-between gap-2 px-3 py-2">
        <span className="text-lg font-semibold">Ventilator</span>
        <span className="font-mono text-sm text-white/70">
          {v.mode === "VC" ? `VC ${v.set_tidal_volume_ml} mL` : `PC ${v.inspiratory_pressure} > PEEP`} · f {v.set_rate} · PEEP {v.peep} · FiO₂ {Math.round(v.fio2 * 100)}% ·
          ETT {v.ett_id_mm.toFixed(1)}
          {v.atc_percent > 0 && v.mode === "PC" ? ` · ATC ${v.atc_percent}%` : ""}
        </span>
      </header>
      <ConsoleAlarmBanner source="ventilator" titles={ALARM_TITLES} />
      <RtStrip />
      <div className="grid gap-3 p-3 lg:grid-cols-[minmax(0,1fr)_260px]">
        <div className="space-y-1">
          <ScrollingTrace title="Paw" traces={[{ channel: "paw", color: "#fde047", label: "cmH₂O" }]} unit="cmH₂O" seconds={10} autoStep={10} minSpan={30} className="h-24" />
          <ScrollingTrace title="Flow" traces={[{ channel: "vflow", color: "#f472b6", label: "L/min" }]} unit="L/min" seconds={10} autoStep={20} minSpan={80} className="h-24" />
          <ScrollingTrace title="Volume" traces={[{ channel: "vvol", color: "#34d399", label: "mL" }]} unit="mL" seconds={10} autoStep={100} minSpan={500} className="h-24" />
        </div>
        {row}
      </div>
      <div className="border-t border-white/10 p-3">
        <Settings key={JSON.stringify(fromVent(v))} vent={v} />
      </div>
    </section>
  );
}
