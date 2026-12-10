"use client";

import { useState } from "react";
import ConsoleAlarmBanner from "@/components/consoles/ConsoleAlarmBanner";
import Readout from "@/components/consoles/ConsoleReadout";
import type { PacemakerStatus, PacingMode } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

const TITLES: Record<string, string> = {
  "pacer.not_capture": "Pacer not capturing",
  "pacer.not_capture_atrial": "Atrial non-capture",
  "pacer.not_pacing": "Pacer not pacing",
  "pacer.low_battery": "Low battery",
  "pacer.placing": "Transvenous wire being placed",
};

const MODES: { mode: PacingMode; atrial: boolean; hint: string }[] = [
  { mode: "AAI", atrial: true, hint: "Atrial demand: needs intact AV conduction" },
  { mode: "VVI", atrial: false, hint: "Ventricular demand: no AV synchrony" },
  { mode: "DDD", atrial: true, hint: "Dual chamber, tracks P waves: keeps the atrial kick" },
  { mode: "AOO", atrial: true, hint: "Atrial asynchronous (no sensing)" },
  { mode: "VOO", atrial: false, hint: "Ventricular asynchronous (no sensing)" },
  { mode: "DOO", atrial: true, hint: "Dual asynchronous (no sensing)" },
];

/** Status light that flashes for each pace / sense event (as on the pulse generator). */
function Led({ on, label, color }: { on: boolean; label: string; color: string }) {
  return (
    <div className="flex flex-col items-center gap-0.5">
      <span
        className="h-3 w-3 rounded-full border border-white/30"
        style={{ background: on ? color : "#27272a", boxShadow: on ? `0 0 8px ${color}` : "none" }}
        aria-label={`${label} ${on ? "on" : "off"}`}
      />
      <span className="text-[9px] font-bold tracking-wider text-white/60">{label}</span>
    </div>
  );
}

/** Staged numeric setting: step with − / +, then Confirm (nothing changes on the box until confirmed). */
function Setting({
  label, value, unit, step, min, max, digits = 0, disabled, onConfirm,
}: {
  label: string; value: number; unit: string; step: number; min: number; max: number; digits?: number; disabled?: boolean;
  onConfirm: (x: number) => void;
}) {
  const connected = useSimStore((s) => s.status === "open");
  const [draft, setDraft] = useState<number | null>(null);
  const target = draft ?? value;
  const fmt = (x: number) => x.toFixed(digits);
  const bump = (d: number) => setDraft(Math.round(Math.max(min, Math.min(max, target + d)) * 10) / 10);
  return (
    <div className={`flex flex-wrap items-center gap-1.5 text-sm ${disabled ? "opacity-35" : ""}`}>
      <span className="w-28 text-white/60">{label}</span>
      <button disabled={disabled} onClick={() => bump(-step)} className="rounded bg-white/10 px-2 py-0.5 font-mono hover:bg-white/20" aria-label={`${label} down`}>−</button>
      <span className={`w-12 text-center font-mono ${draft !== null ? "text-amber-300" : ""}`}>{fmt(target)}</span>
      <button disabled={disabled} onClick={() => bump(step)} className="rounded bg-white/10 px-2 py-0.5 font-mono hover:bg-white/20" aria-label={`${label} up`}>+</button>
      <span className="w-8 text-xs text-white/50">{unit}</span>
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

function ModeSelect({ p }: { p: PacemakerStatus }) {
  const setPacer = useSimStore((s) => s.setPacemaker);
  const connected = useSimStore((s) => s.status === "open");
  const [draft, setDraft] = useState<PacingMode | null>(null);
  const shown = draft ?? p.mode;
  return (
    <div>
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="w-28 text-sm text-white/60">Mode</span>
        {MODES.map((m) => {
          const blocked = m.atrial && !p.atrial_wires;
          return (
            <button
              key={m.mode}
              disabled={blocked}
              title={blocked ? "No atrial wires connected" : m.hint}
              onClick={() => setDraft(m.mode === p.mode ? null : m.mode)}
              className={`rounded px-2 py-1 font-mono text-sm font-bold disabled:opacity-25 ${
                shown === m.mode ? (draft ? "bg-amber-400 text-black" : "bg-emerald-500 text-black") : "bg-white/10 hover:bg-white/20"
              }`}
            >
              {m.mode}
            </button>
          );
        })}
      </div>
      {draft && (
        <div className="mt-1 flex items-center gap-2 pl-28 text-xs">
          <button
            disabled={!connected}
            onClick={() => { setPacer({ mode: draft }); setDraft(null); }}
            className="rounded bg-amber-400 px-2 py-0.5 font-semibold text-black disabled:opacity-40"
          >
            Confirm {p.mode} → {draft}
          </button>
          <button onClick={() => setDraft(null)} className="rounded border border-white/30 px-2 py-0.5">Cancel</button>
          <span className="text-white/50">{MODES.find((m) => m.mode === draft)?.hint}</span>
        </div>
      )}
    </div>
  );
}

/** Not connected: offer the epicardial wires (post-cardiotomy) or a transvenous wire. */
function NotConnected() {
  const connect = useSimStore((s) => s.connectPacemaker);
  const connected = useSimStore((s) => s.status === "open");
  return (
    <section className="flex flex-wrap items-center gap-2 rounded-lg border border-white/15 bg-zinc-950 px-3 py-2 text-sm text-white" aria-label="Temporary pacemaker">
      <span className="font-semibold">Temporary pacemaker</span>
      <span className="text-xs text-white/45">not connected</span>
      <span className="ml-auto" />
      <button
        disabled={!connected}
        onClick={() => { if (window.confirm("Connect the pacing box to the epicardial wires left at surgery?")) connect("epicardial"); }}
        className="rounded border border-white/25 px-2 py-1 text-xs hover:bg-white/10 disabled:opacity-40"
      >
        Connect epicardial wires
      </button>
      <button
        disabled={!connected}
        onClick={() => { if (window.confirm("Float a transvenous pacing wire (about 90 s to position and capture)?")) connect("transvenous"); }}
        className="rounded border border-white/25 px-2 py-1 text-xs hover:bg-white/10 disabled:opacity-40"
      >
        Transvenous wire
      </button>
    </section>
  );
}

/**
 * Temporary pacemaker console (generic dual-chamber external pulse generator, no manufacturer styling).
 * Every change is staged and confirmed. The box only shows what it delivers and senses: whether a
 * spike captured is read from the ECG on the bedside monitor.
 */
export default function PacemakerConsole() {
  const p = useSimStore((s) => s.readouts?.pacemaker ?? null);
  const setPacer = useSimStore((s) => s.setPacemaker);
  const action = useSimStore((s) => s.pacemakerAction);
  const connected = useSimStore((s) => s.status === "open");
  if (!p) return <NotConnected />;
  const dual = p.mode === "DDD" || p.mode === "DOO";
  const atrialUsed = p.mode !== "VVI" && p.mode !== "VOO";
  const ventUsed = p.mode !== "AAI" && p.mode !== "AOO";
  const wires = p.lead_type === "transvenous" ? "Transvenous RV wire" : p.atrial_wires ? "Epicardial A + V wires" : "Epicardial V wires";
  return (
    <section className="overflow-hidden rounded-lg border border-white/20 bg-zinc-950 text-white" aria-label="Temporary pacemaker console">
      <header className="flex items-center justify-between border-b border-white/10 px-3 py-2">
        <span className="text-sm font-bold tracking-wide">
          Temporary pacemaker <span className="text-xs font-normal text-white/55">· {wires}</span>
        </span>
        <span className={`font-mono text-xs ${p.battery_pct < 15 ? "text-yellow-300" : "text-white/55"}`}>battery {p.battery_pct}%</span>
      </header>
      <ConsoleAlarmBanner source="pacemaker" titles={TITLES} />
      <div className="grid grid-cols-[auto_1fr] gap-3 border-b border-white/10 px-3 py-2">
        <div className="flex items-center gap-3 rounded border border-white/10 bg-black/50 px-3 py-2">
          <Led on={p.a_pace} label="A PACE" color="#34d399" />
          <Led on={p.a_sense} label="A SENSE" color="#fbbf24" />
          <Led on={p.v_pace} label="V PACE" color="#34d399" />
          <Led on={p.v_sense} label="V SENSE" color="#fbbf24" />
        </div>
        <div className="grid grid-cols-4 gap-2">
          <Readout label="Mode" value={p.pacing_on ? p.mode : "PAUSED"} size="text-xl" tone={!p.pacing_on ? "text-red-400" : p.emergency ? "text-amber-300" : "text-emerald-300"}
            sub={p.emergency ? "EMERGENCY" : p.placement_remaining_s ? `placing ${p.placement_remaining_s}s` : undefined} />
          <Readout label="Rate" value={String(p.rate)} unit="ppm" size="text-xl" sub={dual ? `URL ${p.upper_rate}` : undefined} />
          <Readout label="A output" value={atrialUsed && p.atrial_wires ? p.a_output_ma.toFixed(1) : "--"} unit="mA" size="text-xl"
            sub={atrialUsed && p.atrial_wires ? `sens ${p.a_sensitivity_mv.toFixed(1)} mV` : undefined} />
          <Readout label="V output" value={ventUsed ? p.v_output_ma.toFixed(1) : "--"} unit="mA" size="text-xl"
            sub={ventUsed ? `sens ${p.v_sensitivity_mv.toFixed(1)} mV` : undefined} />
        </div>
      </div>
      <div className="space-y-1.5 px-3 py-2">
        <ModeSelect key={p.mode} p={p} />
        <Setting key={`r${p.rate}`} label="Rate" value={p.rate} unit="ppm" step={5} min={30} max={180} onConfirm={(x) => setPacer({ rate: x })} />
        <Setting key={`ao${p.a_output_ma}`} label="A output" value={p.a_output_ma} unit="mA" step={1} min={0.1} max={20} digits={1}
          disabled={!p.atrial_wires} onConfirm={(x) => setPacer({ a_output_ma: x })} />
        <Setting key={`vo${p.v_output_ma}`} label="V output" value={p.v_output_ma} unit="mA" step={1} min={0.1} max={25} digits={1}
          onConfirm={(x) => setPacer({ v_output_ma: x })} />
        <Setting key={`as${p.a_sensitivity_mv}`} label="A sensitivity" value={p.a_sensitivity_mv} unit="mV" step={0.5} min={0.4} max={10} digits={1}
          disabled={!p.atrial_wires} onConfirm={(x) => setPacer({ a_sensitivity_mv: x })} />
        <Setting key={`vs${p.v_sensitivity_mv}`} label="V sensitivity" value={p.v_sensitivity_mv} unit="mV" step={0.5} min={0.8} max={20} digits={1}
          onConfirm={(x) => setPacer({ v_sensitivity_mv: x })} />
        <Setting key={`av${p.av_delay_ms}`} label="AV delay" value={p.av_delay_ms} unit="ms" step={10} min={20} max={300}
          disabled={!dual} onConfirm={(x) => setPacer({ av_delay_ms: x })} />
        <p className="pl-28 text-[11px] text-white/40">Sensitivity: a lower mV number is more sensitive.</p>
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-white/10 px-3 py-2 text-xs">
        <button
          disabled={!connected}
          onClick={() => { if (window.confirm("EMERGENCY: asynchronous pacing at 80/min, maximum output?")) action("emergency_pacing"); }}
          className="rounded border border-red-400 bg-red-700 px-3 py-1 font-bold hover:bg-red-600 disabled:opacity-40"
        >
          EMERGENCY
        </button>
        <button
          disabled={!connected}
          onClick={() => {
            if (!p.pacing_on || window.confirm("Pause pacing? A pacer-dependent patient will have no rhythm.")) setPacer({ pacing_on: !p.pacing_on });
          }}
          className={`rounded border px-2 py-1 disabled:opacity-40 ${p.pacing_on ? "border-white/25 hover:bg-white/10" : "animate-pulse border-emerald-400 bg-emerald-800"}`}
        >
          {p.pacing_on ? "Pause pacing" : "Resume pacing"}
        </button>
        <span className="mx-1 h-4 w-px bg-white/15" />
        <button disabled={!connected} onClick={() => action("threshold_test", "V")} className="rounded border border-white/25 px-2 py-1 hover:bg-white/10 disabled:opacity-40">
          V threshold test
        </button>
        {p.atrial_wires && (
          <button disabled={!connected} onClick={() => action("threshold_test", "A")} className="rounded border border-white/25 px-2 py-1 hover:bg-white/10 disabled:opacity-40">
            A threshold test
          </button>
        )}
        <button disabled={!connected} onClick={() => action("sensing_test", "V")} className="rounded border border-white/25 px-2 py-1 hover:bg-white/10 disabled:opacity-40">
          V sensing test
        </button>
        <button disabled={!connected} onClick={() => action("reconnect_cables")} className="rounded border border-white/15 px-2 py-1 text-white/70 hover:bg-white/10 disabled:opacity-40">
          Check connections
        </button>
        {p.lead_type === "transvenous" && (
          <button disabled={!connected} onClick={() => action("reposition_lead")} className="rounded border border-white/15 px-2 py-1 text-white/70 hover:bg-white/10 disabled:opacity-40">
            Re-advance wire
          </button>
        )}
        <button disabled={!connected} onClick={() => action("change_battery")} className="rounded border border-white/15 px-2 py-1 text-white/70 hover:bg-white/10 disabled:opacity-40">
          Change battery
        </button>
      </div>
      {p.last_test && <div className="border-t border-white/10 bg-black/40 px-3 py-2 font-mono text-xs text-sky-200">{p.last_test}</div>}
    </section>
  );
}
