"use client";

import { useState } from "react";
import ConsoleAlarmBanner from "@/components/consoles/ConsoleAlarmBanner";
import Readout from "@/components/consoles/ConsoleReadout";
import ScrollingTrace from "@/components/consoles/ScrollingTrace";
import type { HeartMate3Status } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

const ALARM_TITLES: Record<string, string> = {
  "hm3.low_flow": "Low flow",
  "hm3.suction": "Suction event",
  "hm3.high_power": "High power",
};

// Commandable range of the engine; the usual clinical range is shown beside the setting.
const SPEED_MIN = 3000;
const SPEED_MAX = 9000;

function Stepper({
  label,
  value,
  onChange,
  min,
  max,
}: {
  label: string;
  value: number;
  onChange: (v: number) => void;
  min: number;
  max: number;
}) {
  const clamp = (v: number) => Math.min(max, Math.max(min, v));
  return (
    <div className="flex items-center gap-2">
      <span className="w-28 text-sm text-white/70">{label}</span>
      {[-100, -50].map((d) => (
        <button key={d} onClick={() => onChange(clamp(value + d))} className="rounded bg-white/10 px-2 py-1 font-mono text-xs hover:bg-white/20">
          {d}
        </button>
      ))}
      <span className="w-20 text-center font-mono text-lg tabular-nums">{value}</span>
      {[50, 100].map((d) => (
        <button key={d} onClick={() => onChange(clamp(value + d))} className="rounded bg-white/10 px-2 py-1 font-mono text-xs hover:bg-white/20">
          +{d}
        </button>
      ))}
    </div>
  );
}

/** Speed programming: changes are staged and need a confirm step, as on the clinical controller. */
function SpeedProgramming({ hm }: { hm: HeartMate3Status }) {
  const setHm3 = useSimStore((s) => s.setHeartMate3);
  const [draft, setDraft] = useState<{ speed: number; low: number } | null>(null);
  const speed = draft?.speed ?? hm.speed_set_rpm;
  const low = draft?.low ?? hm.low_speed_limit_rpm;
  const invalid = low > speed;
  return (
    <div className="rounded border border-white/10 bg-black/30 p-2">
      <div className="mb-1 flex justify-between text-[10px] font-semibold uppercase tracking-wider text-white/50">
        <span>Speed programming</span>
        <span>typical 4800–6200 rpm</span>
      </div>
      <div className="space-y-1.5">
        <Stepper label="Fixed speed" value={speed} min={SPEED_MIN} max={SPEED_MAX} onChange={(v) => setDraft({ speed: v, low: draft?.low ?? Math.min(low, v) })} />
        <Stepper label="Low speed limit" value={low} min={SPEED_MIN} max={SPEED_MAX} onChange={(v) => setDraft({ speed, low: v })} />
      </div>
      {draft && (
        <div className="mt-2 flex items-center gap-2 rounded border border-amber-400/60 bg-amber-400/10 px-2 py-1.5 text-sm">
          <span className="flex-1">
            {invalid ? (
              <span className="text-red-300">Low speed limit must not exceed fixed speed.</span>
            ) : (
              <>
                Program <b>{speed}</b> rpm, low limit <b>{low}</b>?
              </>
            )}
          </span>
          <button
            disabled={invalid}
            onClick={() => {
              setHm3({ speed_rpm: speed, low_speed_limit_rpm: low });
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

export default function Hm3Console() {
  const hm = useSimStore((s) => s.readouts?.heartmate3);
  const setHm3 = useSimStore((s) => s.setHeartMate3);
  const lastReply = useSimStore((s) => s.lastReply);
  if (!hm) return null;

  const suctionResponse = hm.speed_rpm < hm.speed_set_rpm && hm.speed_rpm === hm.low_speed_limit_rpm;
  return (
    <section className="overflow-hidden rounded-lg border border-white/20 bg-zinc-950 text-white">
      <header className="flex items-center justify-between border-b border-white/10 px-3 py-2">
        <span className="text-sm font-bold tracking-wide">Durable LVAD system monitor · centrifugal maglev</span>
        <span className="font-mono text-xs text-white/60">suction events {hm.suction_events}</span>
      </header>
      <ConsoleAlarmBanner source="heartmate3" titles={ALARM_TITLES} />
      <div className="grid grid-cols-4 gap-2 p-3">
        <Readout
          label="Speed"
          value={Math.round(hm.speed_set_rpm).toLocaleString()}
          unit="rpm"
          sub={suctionResponse ? `now ${Math.round(hm.speed_rpm)} (low limit)` : `low limit ${Math.round(hm.low_speed_limit_rpm)}`}
          tone={suctionResponse ? "text-yellow-300" : "text-white"}
          size="text-3xl"
        />
        <Readout label="Flow" value={hm.flow_lpm.toFixed(1)} unit="L/min" tone={hm.flow_lpm < 2.5 ? "text-red-400" : "text-emerald-300"} size="text-3xl" />
        <Readout label="PI" value={hm.pulsatility_index.toFixed(1)} tone={hm.pulsatility_index < 2 ? "text-yellow-300" : "text-white"} size="text-3xl" />
        <Readout label="Power" value={hm.power_w.toFixed(1)} unit="W" tone={hm.power_w > 7 ? "text-yellow-300" : "text-white"} size="text-3xl" />
      </div>
      <ScrollingTrace
        title="Pump flow"
        traces={[{ channel: "hm3flow", color: "#34d399", label: "L/min" }]}
        unit="L/min"
        seconds={6}
        autoStep={2}
        minSpan={6}
        className="h-32 border-y border-white/10"
      />
      <div className="grid gap-3 p-3 md:grid-cols-[1fr_200px]">
        <SpeedProgramming hm={hm} />
        <div className="space-y-2">
          <button
            onClick={() => setHm3({ artificial_pulse: !hm.artificial_pulse })}
            aria-pressed={hm.artificial_pulse}
            className={`w-full rounded py-2 text-sm font-semibold ${hm.artificial_pulse ? "bg-cyan-700 hover:bg-cyan-600" : "bg-white/10 hover:bg-white/20"}`}
          >
            Artificial pulse: {hm.artificial_pulse ? "on" : "off"}
          </button>
          <p className="text-[11px] leading-4 text-white/50">PI averages over several beats and excludes artificial-pulse and suction speed changes.</p>
          {lastReply && <p className={`text-xs ${lastReply.ok ? "text-emerald-400" : "text-red-400"}`}>{lastReply.text}</p>}
        </div>
      </div>
    </section>
  );
}
