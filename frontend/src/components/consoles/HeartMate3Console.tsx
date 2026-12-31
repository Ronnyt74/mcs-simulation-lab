"use client";

import { useState } from "react";
import ConsoleAlarmBanner from "@/components/consoles/ConsoleAlarmBanner";
import Readout from "@/components/consoles/ConsoleReadout";
import ScrollingTrace from "@/components/consoles/ScrollingTrace";
import type { HeartMate3Status, HM3Ramp } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

const ALARM_TITLES: Record<string, string> = {
  "hm3.driveline_disconnected": "Driveline disconnected",
  "hm3.low_flow": "Low flow",
  "hm3.suction": "Suction event",
  "hm3.pi_event": "PI event",
  "hm3.high_power": "High power",
  "hm3.low_battery": "Low battery",
};

// Commandable range of the engine; the usual clinical range is shown beside the setting.
const SPEED_MIN = 3000;
const SPEED_MAX = 9000;

function Stepper({
  label,
  value,
  display,
  onChange,
  min,
  max,
  step,
}: {
  label: string;
  value: number;
  display?: string;
  onChange: (v: number) => void;
  min: number;
  max: number;
  step: number;
}) {
  const clamp = (v: number) => Math.round(Math.min(max, Math.max(min, v)) * 100) / 100;
  return (
    <div className="flex items-center gap-2">
      <span className="w-28 text-sm text-white/70">{label}</span>
      <button aria-label={`${label} down`} onClick={() => onChange(clamp(value - step))} className="rounded bg-white/10 px-2 py-1 font-mono text-xs hover:bg-white/20">
        −{step}
      </button>
      <span className="w-20 text-center font-mono text-lg tabular-nums">{display ?? value}</span>
      <button aria-label={`${label} up`} onClick={() => onChange(clamp(value + step))} className="rounded bg-white/10 px-2 py-1 font-mono text-xs hover:bg-white/20">
        +{step}
      </button>
    </div>
  );
}

/** Speed and alarm programming: changes are staged behind a confirmation lock, as on the clinical monitor. */
function Programming({ hm }: { hm: HeartMate3Status }) {
  const setHm3 = useSimStore((s) => s.setHeartMate3);
  const [draft, setDraft] = useState<{ speed: number; low: number; lowFlow: number } | null>(null);
  const speed = draft?.speed ?? hm.speed_set_rpm;
  const low = draft?.low ?? hm.low_speed_limit_rpm;
  const lowFlow = draft?.lowFlow ?? hm.low_flow_alarm_lpm;
  const invalid = low > speed;
  const rampRunning = hm.ramp?.state === "running";
  const stage = (d: Partial<{ speed: number; low: number; lowFlow: number }>) => setDraft({ speed, low, lowFlow, ...d });
  return (
    <div className="rounded border border-white/10 bg-black/30 p-2">
      <div className="mb-1 flex justify-between text-[10px] font-semibold uppercase tracking-wider text-white/50">
        <span>Speed &amp; alarm programming</span>
        <span>typical 4800–6200 rpm</span>
      </div>
      <div className="space-y-1.5">
        <Stepper label="Fixed speed" value={speed} min={SPEED_MIN} max={SPEED_MAX} step={100} onChange={(v) => stage({ speed: v, low: Math.min(low, v) })} />
        <Stepper label="Low speed limit" value={low} min={SPEED_MIN} max={SPEED_MAX} step={100} onChange={(v) => stage({ low: v })} />
        <Stepper label="Low-flow alarm" value={lowFlow} display={`${lowFlow.toFixed(1)} L`} min={1} max={4} step={0.5} onChange={(v) => stage({ lowFlow: v })} />
      </div>
      {draft && (
        <div className="mt-2 flex items-center gap-2 rounded border border-amber-400/60 bg-amber-400/10 px-2 py-1.5 text-sm">
          <span className="flex-1">
            {invalid ? (
              <span className="text-red-300">Low speed limit must not exceed fixed speed.</span>
            ) : rampRunning && speed !== hm.speed_set_rpm ? (
              <span className="text-red-300">Abort the ramp study before changing the speed.</span>
            ) : (
              <>
                Program <b>{speed}</b> rpm, low limit <b>{low}</b>, low-flow alarm <b>{lowFlow.toFixed(1)}</b> L/min?
              </>
            )}
          </span>
          <button
            disabled={invalid || (rampRunning && speed !== hm.speed_set_rpm)}
            onClick={() => {
              const changes: Parameters<typeof setHm3>[0] = {};
              if (speed !== hm.speed_set_rpm || low !== hm.low_speed_limit_rpm) {
                changes.speed_rpm = speed;
                changes.low_speed_limit_rpm = low;
              }
              if (lowFlow !== hm.low_flow_alarm_lpm) changes.low_flow_alarm_lpm = lowFlow;
              setHm3(changes);
              setDraft(null);
            }}
            className="rounded bg-amber-400 px-3 py-1 font-semibold text-black disabled:opacity-40"
          >
            Confirm
          </button>
          <button onClick={() => setDraft(null)} className="rounded border border-white/30 px-3 py-1">
            Cancel
          </button>
        </div>
      )}
    </div>
  );
}

function RampStudy({ ramp }: { ramp: HM3Ramp | null }) {
  const setHm3 = useSimStore((s) => s.setHeartMate3);
  const running = ramp?.state === "running";
  const label: Record<HM3Ramp["state"], string> = {
    running: "running",
    complete: "complete",
    stopped_suction: "stopped: suction",
    aborted: "aborted",
  };
  return (
    <div className="rounded border border-white/10 bg-black/30 p-2">
      <div className="mb-1 flex items-center justify-between">
        <span className="text-[10px] font-semibold uppercase tracking-wider text-white/50">Echo-guided speed ramp</span>
        <button
          onClick={() => setHm3({ speed_ramp: running ? "abort" : "start" })}
          className={`rounded px-2 py-0.5 text-xs font-semibold ${running ? "bg-red-700 hover:bg-red-600" : "bg-cyan-700 hover:bg-cyan-600"}`}
        >
          {running ? "Abort ramp" : "Start ramp study"}
        </button>
      </div>
      {!ramp ? (
        <p className="text-[11px] leading-4 text-white/50">4800 → 6200 rpm in 200 rpm steps (12 s each in the simulator); records flow, PI, power, MAP, LVEDD, aortic valve opening and septum. Stops on suction and returns to the programmed speed.</p>
      ) : (
        <>
          <div className="mb-1 font-mono text-[11px] text-white/70">
            {label[ramp.state]}
            {running && ramp.target_rpm != null ? ` · step ${ramp.step}/${ramp.steps} at ${ramp.target_rpm} rpm` : ""}
          </div>
          {ramp.rows.length > 0 && (
            <table className="w-full font-mono text-[11px] tabular-nums">
              <thead className="text-white/50">
                <tr>
                  <th className="text-left font-normal">rpm</th>
                  <th className="text-right font-normal">flow</th>
                  <th className="text-right font-normal">PI</th>
                  <th className="text-right font-normal">W</th>
                  <th className="text-right font-normal">MAP</th>
                  <th className="text-right font-normal">LVEDD</th>
                  <th className="text-right font-normal">AV ms</th>
                  <th className="pl-2 text-left font-normal">septum</th>
                </tr>
              </thead>
              <tbody>
                {ramp.rows.map((r) => (
                  <tr key={r.rpm} className={r.suction ? "text-red-300" : ""}>
                    <td>{r.rpm}</td>
                    <td className="text-right">{r.flow_lpm.toFixed(1)}</td>
                    <td className="text-right">{r.pulsatility_index.toFixed(1)}</td>
                    <td className="text-right">{r.power_w.toFixed(1)}</td>
                    <td className="text-right">{r.map_mmhg}</td>
                    <td className="text-right">{r.lvedd_cm.toFixed(1)}</td>
                    <td className="text-right">{r.aortic_valve_open_ms}</td>
                    <td className="pl-2">{r.suction ? "SUCTION" : r.septum}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {ramp.interpretation && <p className="mt-1 text-[11px] leading-4 text-cyan-200">{ramp.interpretation}</p>}
        </>
      )}
    </div>
  );
}

function ControllerStatus({ hm }: { hm: HeartMate3Status }) {
  const setHm3 = useSimStore((s) => s.setHeartMate3);
  return (
    <div className="space-y-1.5 rounded border border-white/10 bg-black/30 p-2 text-sm">
      <div className="text-[10px] font-semibold uppercase tracking-wider text-white/50">Driveline &amp; controller</div>
      <div className="flex items-center justify-between">
        <span className="text-white/70">Driveline</span>
        {hm.driveline_connected ? (
          <span className="font-semibold text-emerald-300">connected</span>
        ) : (
          <button onClick={() => setHm3({ reconnect_driveline: true })} className="animate-pulse rounded bg-red-600 px-2 py-0.5 text-xs font-bold">
            DISCONNECTED · reconnect
          </button>
        )}
      </div>
      <div className="flex items-center justify-between">
        <span className="text-white/70">Power</span>
        <div className="flex gap-1">
          {(["mains", "batteries"] as const).map((p) => (
            <button
              key={p}
              aria-pressed={hm.power_source === p}
              onClick={() => hm.power_source !== p && setHm3({ power_source: p })}
              className={`rounded px-2 py-0.5 text-xs ${hm.power_source === p ? "bg-cyan-600 font-semibold" : "bg-white/10 hover:bg-white/20"}`}
            >
              {p === "mains" ? "AC mains" : "Batteries"}
            </button>
          ))}
        </div>
      </div>
      <div className="flex items-center justify-between">
        <span className="text-white/70">Battery</span>
        <span className={`font-mono ${hm.battery_pct < 15 ? "text-yellow-300" : ""}`}>{hm.battery_pct.toFixed(0)}%</span>
      </div>
      <button
        onClick={() => setHm3({ artificial_pulse: !hm.artificial_pulse })}
        aria-pressed={hm.artificial_pulse}
        className={`w-full rounded py-1.5 text-sm font-semibold ${hm.artificial_pulse ? "bg-cyan-800 hover:bg-cyan-700" : "bg-white/10 hover:bg-white/20"}`}
      >
        Artificial pulse: {hm.artificial_pulse ? "on" : "off"}
      </button>
    </div>
  );
}

export default function HeartMate3Console() {
  const hm = useSimStore((s) => s.readouts?.heartmate3);
  const lastReply = useSimStore((s) => s.lastReply);
  if (!hm) return null;

  const suctionResponse = hm.speed_rpm < hm.speed_set_rpm && hm.speed_rpm === hm.low_speed_limit_rpm;
  // The console has no flow probe: it shows the flow it computes from motor power and speed.
  const shownFlow = hm.estimated_flow_lpm ?? hm.flow_lpm;
  const lowFlow = hm.flow_lpm < hm.low_flow_alarm_lpm;
  return (
    <section className="@container overflow-hidden rounded-lg border border-white/20 bg-zinc-950 text-white">
      <header className="flex items-center justify-between border-b border-white/10 px-3 py-2">
        <span className="text-sm font-bold tracking-wide">Durable LVAD system monitor · centrifugal maglev</span>
        <span className="font-mono text-xs text-white/60">
          suction events {hm.suction_events} · {hm.power_source === "mains" ? "AC" : `battery ${hm.battery_pct.toFixed(0)}%`}
        </span>
      </header>
      <ConsoleAlarmBanner source="heartmate3" titles={ALARM_TITLES} />
      <div className="grid grid-cols-2 gap-2 bg-black p-3 @min-[560px]:grid-cols-4">
        <Readout label="Flow (est.)" value={shownFlow.toFixed(1)} unit="L/min" tone={lowFlow ? "text-red-400" : "text-emerald-300"} size="text-4xl" />
        <Readout
          label="Speed"
          value={Math.round(hm.speed_set_rpm).toLocaleString()}
          unit="rpm"
          sub={!hm.driveline_connected ? "pump stopped" : suctionResponse ? `now ${Math.round(hm.speed_rpm)} (low limit)` : `low limit ${Math.round(hm.low_speed_limit_rpm)}`}
          tone={!hm.driveline_connected ? "text-red-400" : suctionResponse ? "text-yellow-300" : "text-white"}
          size="text-4xl"
        />
        <Readout label="PI" value={hm.pulsatility_index.toFixed(1)} tone={hm.pi_event || hm.pulsatility_index < 1.5 ? "text-yellow-300" : "text-white"} size="text-4xl" />
        <Readout label="Power" value={hm.power_w.toFixed(1)} unit="W" tone={hm.power_w > 7 ? "text-yellow-300" : "text-white"} size="text-4xl" />
      </div>
      <div className="divide-y divide-white/10 border-y border-white/10">
        <ScrollingTrace title="Pump flow" traces={[{ channel: "hm3flow", color: "#34d399", label: "L/min" }]} unit="L/min" seconds={8} autoStep={2} minSpan={6} className="h-24" />
        <ScrollingTrace title="Motor power" traces={[{ channel: "hm3power", color: "#fbbf24", label: "W" }]} unit="W" seconds={8} autoStep={2} minSpan={6} className="h-20" />
      </div>
      <div className="grid gap-3 p-3 @min-[560px]:grid-cols-[minmax(0,1fr)_220px]">
        <div className="space-y-2">
          <Programming hm={hm} />
          <RampStudy ramp={hm.ramp} />
        </div>
        <div className="space-y-2">
          <ControllerStatus hm={hm} />
          <p className="text-[11px] leading-4 text-white/50">PI excludes beats with artificial-pulse or suction speed changes. Speed dips and overshoots every 2 s on the traces are the artificial pulse.</p>
          {lastReply && <p className={`text-xs ${lastReply.ok ? "text-emerald-400" : "text-red-400"}`}>{lastReply.text}</p>}
        </div>
      </div>
    </section>
  );
}
