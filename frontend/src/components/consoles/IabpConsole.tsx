"use client";

import { useEffect, useState } from "react";
import ConsoleAlarmBanner from "@/components/consoles/ConsoleAlarmBanner";
import Readout from "@/components/consoles/ConsoleReadout";
import ScrollingTrace from "@/components/consoles/ScrollingTrace";
import type { IABPStatus } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

const ALARM_TITLES: Record<string, string> = {
  "iabp.helium_leak": "Helium leak / gas loss",
  "iabp.trigger_lost": "Trigger lost",
  "iabp.timing": "Timing warning",
  "iabp.standby": "Standby",
};

const RATIOS = [1, 2, 3] as const;
const OFFSET_LIMIT = 100; // console adjustment range around each landmark, ms
const round = (x: number | null | undefined) => (x == null ? "--" : String(Math.round(x)));

/**
 * Inflation/deflation timing. Offsets are relative to the ideal landmarks (dicrotic notch for
 * inflation, systolic upstroke for deflation); the console never says which error is present,
 * so trainees have to read it off the arterial waveform (I / D markers show when the balloon moves).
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

  const clamp = (v: number) => Math.max(-OFFSET_LIMIT, Math.min(OFFSET_LIMIT, v));
  const slider = (label: string, landmark: string, value: number, set: (v: number) => void) => (
    <label className="grid grid-cols-[96px_minmax(0,1fr)_56px] items-center gap-2 text-sm">
      <span className="leading-tight text-white/70">
        {label}
        <span className="block text-[10px] text-white/40">{landmark}</span>
      </span>
      <input
        type="range"
        aria-label={`${label} timing offset`}
        min={-OFFSET_LIMIT}
        max={OFFSET_LIMIT}
        step={10}
        value={clamp(value)}
        onChange={(e) => {
          set(Number(e.target.value));
          setDirty(true);
        }}
        className="w-full min-w-0 accent-cyan-400"
      />
      <span className={`text-right font-mono tabular-nums ${Math.abs(value) > OFFSET_LIMIT ? "text-yellow-300" : ""}`}>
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
      {slider("Inflation", "vs dicrotic notch", inflate, setInflate)}
      {slider("Deflation", "vs systolic upstroke", deflate, setDeflate)}
      <div className="mt-2 flex gap-2">
        <button
          disabled={!dirty}
          onClick={() => {
            setIabp({ inflate_offset_ms: clamp(inflate), deflate_offset_ms: clamp(deflate) });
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

function AugmentationControl({ iabp }: { iabp: IABPStatus }) {
  const setIabp = useSimStore((s) => s.setIabp);
  const [value, setValue] = useState(iabp.augmentation_pct);
  useEffect(() => setValue(iabp.augmentation_pct), [iabp.augmentation_pct]);
  return (
    <label className="block">
      <div className="mb-1 flex justify-between text-[10px] font-semibold uppercase tracking-wider text-white/50">
        <span>Augmentation volume</span>
        <span className="font-mono text-white/80">{value}%</span>
      </div>
      <input
        type="range"
        aria-label="Augmentation volume"
        min={10}
        max={100}
        step={10}
        value={value}
        onChange={(e) => setValue(Number(e.target.value))}
        onPointerUp={() => value !== iabp.augmentation_pct && setIabp({ augmentation_pct: value })}
        onKeyUp={() => value !== iabp.augmentation_pct && setIabp({ augmentation_pct: value })}
        className="w-full accent-cyan-400"
      />
    </label>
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

/**
 * Bedside catheter checks, not console readings: the insertion depth recorded at the skin, the left
 * radial pulse (a balloon that has ridden up into the arch obstructs the left subclavian artery) and
 * the two procedural answers - reposition the catheter, or exchange it for a balloon sized to the
 * patient's aorta.
 */
function CatheterCheck({ iabp }: { iabp: IABPStatus }) {
  const setIabp = useSimStore((s) => s.setIabp);
  const moved = Math.abs(iabp.depth_change_cm) >= 1;
  return (
    <div className="rounded border border-white/10 bg-black/30 p-2">
      <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-white/50">Catheter at the bedside</div>
      <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-sm">
        <dt className="text-white/60">Depth vs record</dt>
        <dd className={`text-right font-mono tabular-nums ${moved ? "text-yellow-300" : ""}`}>
          {moved ? `${iabp.depth_change_cm > 0 ? "+" : ""}${iabp.depth_change_cm.toFixed(0)} cm` : "unchanged"}
        </dd>
        <dt className="text-white/60">Left radial pulse</dt>
        <dd className={`text-right ${iabp.left_radial_pulse === "diminished" ? "text-yellow-300" : ""}`}>{iabp.left_radial_pulse}</dd>
      </dl>
      <div className="mt-2 space-y-2">
        <button
          onClick={() => setIabp({ position: "correct" })}
          className="w-full rounded bg-white/10 py-1.5 text-sm font-semibold hover:bg-white/20"
        >
          Reposition catheter
        </button>
        <Segmented
          label="Exchange balloon"
          options={[30, 40, 50] as const}
          value={iabp.nominal_volume_ml as 30 | 40 | 50}
          onPick={(v) => setIabp({ balloon_volume_ml: v })}
          render={(v) => `${v} mL`}
        />
      </div>
    </div>
  );
}

function Segmented<T extends string | number>({
  label,
  options,
  value,
  onPick,
  render,
}: {
  label: string;
  options: readonly T[];
  value: T;
  onPick: (v: T) => void;
  render: (v: T) => string;
}) {
  return (
    <div>
      <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-white/50">{label}</div>
      <div className="grid gap-1" style={{ gridTemplateColumns: `repeat(${options.length}, minmax(0, 1fr))` }}>
        {options.map((o) => (
          <button
            key={String(o)}
            onClick={() => o !== value && onPick(o)}
            aria-pressed={o === value}
            className={`rounded py-1 font-mono text-sm font-bold ${o === value ? "bg-cyan-500 text-black" : "bg-white/10 hover:bg-white/20"}`}
          >
            {render(o)}
          </button>
        ))}
      </div>
    </div>
  );
}

export default function IabpConsole() {
  const iabp = useSimStore((s) => s.readouts?.iabp);
  const map = useSimStore((s) => s.readouts?.vitals?.mean_arterial_pressure);
  const setIabp = useSimStore((s) => s.setIabp);
  const insertIabp = useSimStore((s) => s.insertIabp);
  const connected = useSimStore((s) => s.status === "open");
  const lastReply = useSimStore((s) => s.lastReply);

  if (!iabp) {
    return (
      <section className="@container overflow-hidden rounded-lg border border-white/20 bg-zinc-950 text-white">
        <header className="border-b border-white/10 px-3 py-2 text-sm font-bold tracking-wide">Intra-aortic balloon pump</header>
        <div className="flex flex-col items-start gap-3 p-4 text-sm">
          <p className="text-white/70">No balloon in place.</p>
          <button disabled={!connected} onClick={() => insertIabp(40)} className="rounded bg-cyan-700 px-3 py-1.5 font-semibold disabled:opacity-40">
            Insert 40 mL balloon (1:1)
          </button>
          {lastReply && <p className={`text-xs ${lastReply.ok ? "text-emerald-400" : "text-red-400"}`}>{lastReply.text}</p>}
        </div>
      </section>
    );
  }

  const heliumLow = iabp.helium_volume_ml < 0.9 * iabp.nominal_volume_ml;
  // At 1:1 every beat is assisted, so there is nothing to measure: show "--" and say why.
  const noUnassistedBeat = iabp.pumping && iabp.ratio === 1 && iabp.unassisted_aortic_end_diastolic == null;
  const chip = iabp.blood_in_gas_line
    ? { text: "BLOOD IN GAS LINE", cls: "bg-red-600" }
    : iabp.gas_loss
    ? { text: "GAS LOSS · STOPPED", cls: "bg-red-600" }
    : iabp.pumping
      ? { text: `PUMPING 1:${iabp.ratio}`, cls: "bg-emerald-700" }
      : { text: "STANDBY", cls: "bg-yellow-400 text-black" };
  return (
    <section className="@container overflow-hidden rounded-lg border border-white/20 bg-zinc-950 text-white">
      <header className="flex items-center justify-between border-b border-white/10 px-3 py-2">
        <span className="text-sm font-bold tracking-wide">Intra-aortic balloon pump · {iabp.nominal_volume_ml} mL</span>
        <span className={`rounded px-2 py-0.5 text-xs font-bold ${chip.cls}`}>{chip.text}</span>
      </header>
      <ConsoleAlarmBanner source="iabp" titles={ALARM_TITLES} />
      {iabp.blood_in_gas_line && (
        <p className="border-b border-red-500/40 bg-red-950/70 px-3 py-1.5 text-sm font-semibold text-red-200">
          Blood in the shuttle-gas line.
        </p>
      )}
      <div className="grid grid-cols-[1fr_158px]">
        <div className="divide-y divide-white/10">
          <ScrollingTrace
            title={`Trigger · ${iabp.trigger === "ecg" ? "ECG" : "pressure"}`}
            traces={[{ channel: "ecg", color: "#22ff55", label: "II" }]}
            unit="mV"
            range={[-0.7, 1.5]}
            hideScale
            className="h-14"
          />
          <ScrollingTrace
            title="Arterial pressure"
            traces={[{ channel: "abp", color: "#ff4d4d", label: "mmHg" }]}
            unit="mmHg"
            autoStep={20}
            minSpan={60}
            className="h-36"
            markers={{
              channel: "bvol",
              threshold: 2,
              rise: { color: "#22d3ee", label: "I" },
              fall: { color: "#fbbf24", label: "D" },
              shade: "rgba(34, 211, 238, 0.10)",
            }}
          />
          <ScrollingTrace title="Balloon pressure" traces={[{ channel: "balloon", color: "#22d3ee", label: "mmHg" }]} unit="mmHg" autoStep={20} minSpan={80} className="h-24" />
          <div className="flex gap-4 px-3 py-1 text-[10px] text-white/50">
            <span><b className="text-cyan-300">I</b> inflation</span>
            <span><b className="text-amber-300">D</b> deflation</span>
            <span><span className="inline-block h-2 w-3 bg-cyan-400/20 align-middle" /> balloon-assisted interval</span>
          </div>
        </div>
        <div className="space-y-1.5 border-l border-white/10 p-2">
          <Readout label="Unassisted systole" value={round(iabp.unassisted_systole)} unit="mmHg" size="text-xl" />
          <Readout label="Augmented diastole" value={round(iabp.diastolic_augmentation)} unit="mmHg" tone="text-cyan-300" size="text-xl" />
          <Readout
            label="Assisted end-diastole"
            value={round(iabp.assisted_aortic_end_diastolic)}
            unit="mmHg"
            size="text-xl"
          />
          <Readout
            label="Unassisted end-diastole"
            value={round(iabp.unassisted_aortic_end_diastolic)}
            unit="mmHg"
            sub={noUnassistedBeat ? "no unassisted beat at 1:1" : undefined}
            size="text-xl"
          />
          <Readout label="Assisted systole" value={round(iabp.assisted_systole)} unit="mmHg" size="text-xl" />
          <Readout label="MAP" value={round(map)} unit="mmHg" size="text-xl" />
          <Readout
            label="Helium"
            value={iabp.helium_volume_ml.toFixed(0)}
            unit={`/ ${iabp.nominal_volume_ml} mL`}
            tone={heliumLow ? "text-red-400" : "text-white"}
            size="text-lg"
          />
        </div>
      </div>
      <div className="grid gap-3 border-t border-white/10 p-3 @min-[480px]:grid-cols-[190px_minmax(0,1fr)]">
        <div className="space-y-2">
          <button
            disabled={iabp.gas_loss}
            onClick={() => setIabp({ pumping: !iabp.pumping })}
            className={`w-full rounded py-2 text-sm font-bold disabled:opacity-40 ${iabp.pumping ? "bg-yellow-400 text-black hover:bg-yellow-300" : "bg-emerald-600 hover:bg-emerald-500"}`}
          >
            {iabp.pumping ? "Standby" : "Start pumping"}
          </button>
          <Segmented label="Assist ratio" options={RATIOS} value={iabp.ratio as 1 | 2 | 3} onPick={(r) => setIabp({ ratio: r })} render={(r) => `1:${r}`} />
          <Segmented
            label="Trigger"
            options={["ecg", "pressure"] as const}
            value={iabp.trigger}
            onPick={(t) => setIabp({ trigger: t })}
            render={(t) => (t === "ecg" ? "ECG" : "Pressure")}
          />
          <AugmentationControl iabp={iabp} />
        </div>
        <div className="space-y-2">
          <TimingControls iabp={iabp} />
          <CatheterCheck iabp={iabp} />
          <RemoveBalloon />
          {lastReply && <p className={`text-xs ${lastReply.ok ? "text-emerald-400" : "text-red-400"}`}>{lastReply.text}</p>}
        </div>
      </div>
    </section>
  );
}
