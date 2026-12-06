"use client";

import { useEffect, useState } from "react";
import ConsoleAlarmBanner from "@/components/consoles/ConsoleAlarmBanner";
import Readout from "@/components/consoles/ConsoleReadout";
import ScrollingTrace from "@/components/consoles/ScrollingTrace";
import type { IABPStatus } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

const ALARM_TITLES: Record<string, string> = {
  "iabp.helium_leak": "Helium leak",
  "iabp.timing": "Check timing",
  "iabp.standby": "Standby",
};

const RATIOS = [1, 2, 3] as const;
const round = (x: number | null | undefined) => (x == null ? "--" : String(Math.round(x)));

/**
 * Inflation/deflation timing. Offsets are relative to the ideal landmarks (dicrotic notch for
 * inflation, just before systolic upstroke for deflation); the console never says which error is
 * present, so trainees have to read it off the arterial waveform.
 */
function TimingControls({ iabp }: { iabp: IABPStatus }) {
  const setIabp = useSimStore((s) => s.setIabp);
  const [inflate, setInflate] = useState(iabp.inflate_offset_ms);
  const [deflate, setDeflate] = useState(iabp.deflate_offset_ms);
  const [dirty, setDirty] = useState(false);
  // Follow scenario-driven changes (e.g. timing drift) unless the user is mid-edit.
  useEffect(() => {
    if (!dirty) {
      setInflate(iabp.inflate_offset_ms);
      setDeflate(iabp.deflate_offset_ms);
    }
  }, [iabp.inflate_offset_ms, iabp.deflate_offset_ms, dirty]);

  const slider = (label: string, value: number, set: (v: number) => void, min: number, max: number) => (
    <label className="grid grid-cols-[88px_1fr_64px] items-center gap-2 text-sm">
      <span className="text-white/70">{label}</span>
      <input
        type="range"
        aria-label={`${label} timing offset`}
        min={min}
        max={max}
        step={10}
        value={value}
        onChange={(e) => {
          set(Number(e.target.value));
          setDirty(true);
        }}
        className="accent-cyan-400"
      />
      <span className="text-right font-mono tabular-nums">
        {value > 0 ? "+" : ""}
        {value} ms
      </span>
    </label>
  );

  return (
    <div className="rounded border border-white/10 bg-black/30 p-2">
      <div className="mb-1 flex justify-between text-[10px] font-semibold uppercase tracking-wider text-white/50">
        <span>Timing</span>
        <span>earlier ← → later</span>
      </div>
      {slider("Inflation", inflate, setInflate, -200, 200)}
      {slider("Deflation", deflate, setDeflate, -350, 200)}
      <div className="mt-2 flex gap-2">
        <button
          disabled={!dirty}
          onClick={() => {
            setIabp({ inflate_offset_ms: inflate, deflate_offset_ms: deflate });
            setDirty(false);
          }}
          className="flex-1 rounded bg-cyan-600 py-1.5 text-sm font-semibold disabled:opacity-40"
        >
          Apply timing
        </button>
        <button
          disabled={!dirty}
          onClick={() => {
            setInflate(iabp.inflate_offset_ms);
            setDeflate(iabp.deflate_offset_ms);
            setDirty(false);
          }}
          className="rounded border border-white/30 px-3 py-1.5 text-sm disabled:opacity-40"
        >
          Revert
        </button>
      </div>
    </div>
  );
}

function RemoveBalloon() {
  const [confirming, setConfirming] = useState(false);
  const removeDevice = useSimStore((s) => s.removeDevice);
  return confirming ? (
    <div className="flex items-center gap-2 rounded border border-red-500 bg-red-950/60 px-2 py-1.5 text-sm">
      <span className="flex-1">Remove the balloon catheter now?</span>
      <button onClick={() => removeDevice("iabp")} className="rounded bg-red-600 px-3 py-1 font-semibold">
        Remove
      </button>
      <button onClick={() => setConfirming(false)} className="rounded border border-white/30 px-3 py-1">
        Cancel
      </button>
    </div>
  ) : (
    <button onClick={() => setConfirming(true)} className="w-full rounded border border-red-500 bg-red-950 py-1.5 text-sm font-semibold text-red-300 hover:bg-red-900">
      Remove balloon catheter
    </button>
  );
}

export default function IabpConsole() {
  const iabp = useSimStore((s) => s.readouts?.iabp);
  const hr = useSimStore((s) => s.readouts?.vitals?.heart_rate);
  const map = useSimStore((s) => s.readouts?.vitals?.mean_arterial_pressure);
  const setIabp = useSimStore((s) => s.setIabp);
  const lastReply = useSimStore((s) => s.lastReply);
  if (!iabp) return null;

  const heliumLow = iabp.helium_volume_ml < 0.9 * iabp.nominal_volume_ml;
  return (
    <section className="overflow-hidden rounded-lg border border-white/20 bg-zinc-950 text-white">
      <header className="flex items-center justify-between border-b border-white/10 px-3 py-2">
        <span className="text-sm font-bold tracking-wide">Intra-aortic balloon pump · {iabp.nominal_volume_ml} mL</span>
        <span className={`rounded px-2 py-0.5 text-xs font-bold ${iabp.pumping ? "bg-emerald-700" : "bg-yellow-400 text-black"}`}>
          {iabp.pumping ? `PUMPING 1:${iabp.ratio}` : "STANDBY"}
        </span>
      </header>
      <ConsoleAlarmBanner source="iabp" titles={ALARM_TITLES} />
      <div className="grid grid-cols-[1fr_150px]">
        <div className="divide-y divide-white/10">
          <ScrollingTrace title="ECG · trigger" traces={[{ channel: "ecg", color: "#22ff55", label: "II" }]} unit="mV" range={[-0.7, 1.5]} hideScale className="h-16" />
          <ScrollingTrace title="Arterial pressure" traces={[{ channel: "abp", color: "#ff4d4d", label: "mmHg" }]} unit="mmHg" autoStep={20} minSpan={60} className="h-32" />
          <ScrollingTrace title="Balloon pressure" traces={[{ channel: "balloon", color: "#22d3ee", label: "mmHg" }]} unit="mmHg" autoStep={20} minSpan={80} className="h-28" />
        </div>
        <div className="space-y-1.5 border-l border-white/10 p-2">
          <Readout label="Augmentation" value={round(iabp.diastolic_augmentation)} unit="mmHg" tone="text-cyan-300" />
          <Readout label="Systole" value={`${round(iabp.unassisted_systole)} / ${round(iabp.assisted_systole)}`} sub="unassisted / assisted" size="text-xl" />
          <Readout label="End-diastole" value={`${round(iabp.unassisted_aortic_end_diastolic)} / ${round(iabp.assisted_aortic_end_diastolic)}`} sub="patient / balloon-assisted" size="text-xl" />
          <Readout label="HR · MAP" value={`${round(hr)} · ${round(map)}`} size="text-xl" />
          <Readout
            label="Helium"
            value={iabp.helium_volume_ml.toFixed(0)}
            unit={`/ ${iabp.nominal_volume_ml} mL`}
            tone={heliumLow ? "text-red-400" : "text-white"}
            size="text-xl"
          />
        </div>
      </div>
      <div className="grid gap-3 border-t border-white/10 p-3 md:grid-cols-[180px_1fr]">
        <div className="space-y-2">
          <button
            onClick={() => setIabp({ pumping: !iabp.pumping })}
            className={`w-full rounded py-2 text-sm font-bold ${iabp.pumping ? "bg-yellow-400 text-black hover:bg-yellow-300" : "bg-emerald-600 hover:bg-emerald-500"}`}
          >
            {iabp.pumping ? "Standby" : "Start pumping"}
          </button>
          <div>
            <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-white/50">Assist ratio</div>
            <div className="grid grid-cols-3 gap-1">
              {RATIOS.map((r) => (
                <button
                  key={r}
                  onClick={() => setIabp({ ratio: r })}
                  className={`rounded py-1 font-mono text-sm font-bold ${iabp.ratio === r ? "bg-cyan-500 text-black" : "bg-white/10 hover:bg-white/20"}`}
                >
                  1:{r}
                </button>
              ))}
            </div>
          </div>
          <div className="text-[11px] text-white/50">Trigger: ECG</div>
        </div>
        <div className="space-y-2">
          <TimingControls iabp={iabp} />
          <RemoveBalloon />
          {lastReply && <p className={`text-xs ${lastReply.ok ? "text-emerald-400" : "text-red-400"}`}>{lastReply.text}</p>}
        </div>
      </div>
    </section>
  );
}
