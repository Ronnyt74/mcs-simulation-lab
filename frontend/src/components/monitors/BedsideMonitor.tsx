"use client";

import { useEffect, useRef } from "react";
import WaveformCanvas, { TRACE_COLORS } from "@/components/monitors/WaveformCanvas";
import { selectHighAlarms, useSimStore } from "@/store/useSimStore";
import type { Alarm } from "@/lib/telemetry";

const dash = "--";

function Box({
  label,
  color,
  main,
  sub,
  unit,
}: {
  label: string;
  color: string;
  main: string;
  sub?: string;
  unit?: string;
}) {
  return (
    <div className="flex h-full flex-col justify-center border-b border-white/10 px-3" style={{ color }}>
      <div className="flex items-baseline justify-between text-xs font-semibold tracking-wide">
        <span>{label}</span>
        {unit && <span className="opacity-70">{unit}</span>}
      </div>
      <div className="font-mono text-4xl leading-tight tabular-nums">{main}</div>
      {sub && <div className="font-mono text-lg tabular-nums opacity-90">{sub}</div>}
    </div>
  );
}

/** Numerics refresh from the throttled store (4 Hz); the canvas never depends on them. */
function Numerics() {
  const v = useSimStore((s) => s.readouts?.vitals);
  return (
    <div className="grid h-full grid-rows-4">
      <Box label="HR" unit="bpm" color={TRACE_COLORS.ecg} main={v ? String(v.heart_rate) : dash} />
      <Box
        label="ABP"
        unit="mmHg"
        color={TRACE_COLORS.abp}
        main={v ? `${v.systolic_bp}/${v.diastolic_bp}` : dash}
        sub={v ? `(${v.mean_arterial_pressure})` : undefined}
      />
      <Box
        label="PAP"
        unit="mmHg"
        color={TRACE_COLORS.pap}
        main={v ? `${v.pa_systolic}/${v.pa_diastolic}` : dash}
        sub={v ? `(${v.pa_mean})  PCWP ${v.pcwp}` : undefined}
      />
      <Box label="CVP" unit="mmHg" color={TRACE_COLORS.cvp} main={v ? String(v.cvp) : dash} />
    </div>
  );
}

function OxygenationBar() {
  const v = useSimStore((s) => s.readouts?.vitals);
  const ecmo = useSimStore((s) => s.readouts?.ecmo);
  const impella = useSimStore((s) => s.readouts?.impella);
  const c = TRACE_COLORS.spo2;
  return (
    <div className="flex flex-wrap items-end gap-x-8 gap-y-2 border-t border-white/15 px-4 py-2" style={{ color: c }}>
      <div>
        <div className="text-xs font-semibold">SpO₂ R-radial</div>
        <div className="font-mono text-4xl tabular-nums">{v ? `${v.spo2}` : dash}<span className="text-lg">%</span></div>
      </div>
      <div>
        <div className="text-xs font-semibold">SvO₂</div>
        <div className="font-mono text-3xl tabular-nums">{v ? `${v.svo2}` : dash}<span className="text-base">%</span></div>
      </div>
      <div className="opacity-80">
        <div className="text-xs font-semibold">SpO₂ lower body</div>
        <div className="font-mono text-2xl tabular-nums">{v ? `${v.spo2_lower_body}%` : dash}</div>
      </div>
      <div className="ml-auto flex gap-6 text-white/80">
        {ecmo && (
          <div className="font-mono text-sm leading-5">
            <div className="text-xs font-semibold text-white/60">{ecmo.mode}-ECMO</div>
            {Math.round(ecmo.rpm)} rpm · {ecmo.flow_lpm.toFixed(2)} L/min
            <div>
              sweep {ecmo.sweep_lpm} · FiO₂ {ecmo.fio2.toFixed(2)} · Pven {Math.round(ecmo.p_ven)}
            </div>
          </div>
        )}
        {impella && (
          <div className="font-mono text-sm leading-5">
            <div className="text-xs font-semibold text-white/60">Impella {impella.model}</div>
            P{impella.p_level} · {impella.flow_lpm.toFixed(1)} L/min
            <div>purge {Math.round(impella.purge_pressure_mmhg)} mmHg</div>
          </div>
        )}
        {v && (
          <div className="font-mono text-sm leading-5">
            <div className="text-xs font-semibold text-white/60">Flow / LVEF</div>
            {v.cardiac_output_lpm.toFixed(1)} L/min
            <div>LVEF {v.lvef_percent}%</div>
          </div>
        )}
      </div>
    </div>
  );
}

function AlarmBanner() {
  const alarms = useSimStore((s) => s.readouts?.alarms);
  const muted = useSimStore((s) => s.muted);
  const toggleMute = useSimStore((s) => s.toggleMute);
  const status = useSimStore((s) => s.status);
  const sorted = [...(alarms ?? [])].sort((a, b) => rank(a) - rank(b));
  return (
    <div className="flex min-h-10 items-center gap-2 border-b border-white/15 px-2 py-1">
      <span
        className={`rounded px-2 py-0.5 text-xs font-semibold ${
          status === "open" ? "bg-emerald-700 text-white" : "bg-zinc-700 text-zinc-200"
        }`}
      >
        {status === "open" ? "LIVE" : status === "connecting" ? "CONNECTING" : "DISCONNECTED"}
      </span>
      <div className="flex flex-1 flex-wrap gap-1">
        {sorted.slice(0, 4).map((a) => (
          <span
            key={a.code}
            title={a.message}
            className={`rounded px-2 py-0.5 text-xs font-bold ${
              a.priority === "high" ? "animate-pulse bg-red-600 text-white" : "bg-yellow-400 text-black"
            }`}
          >
            {a.message}
          </span>
        ))}
      </div>
      <button
        onClick={toggleMute}
        className="rounded border border-white/30 px-2 py-0.5 text-xs text-white hover:bg-white/10"
        aria-pressed={muted}
      >
        {muted ? "🔇 Alarms muted" : "🔊 Mute alarms"}
      </button>
    </div>
  );
}

const rank = (a: Alarm) => (a.priority === "high" ? 0 : a.priority === "medium" ? 1 : 2);

/** High-priority alarm tone (IEC-style triple beep every 2.5 s) unless muted. */
function useAlarmAudio() {
  const ctxRef = useRef<AudioContext | null>(null);
  useEffect(() => {
    const unlock = () => {
      ctxRef.current ??= new AudioContext();
      void ctxRef.current.resume();
    };
    window.addEventListener("pointerdown", unlock);
    const timer = setInterval(() => {
      const { muted, readouts } = useSimStore.getState();
      const ctx = ctxRef.current;
      if (muted || !ctx || ctx.state !== "running" || selectHighAlarms(readouts?.alarms).length === 0) return;
      [0, 0.2, 0.4].forEach((offset) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.frequency.value = 960;
        gain.gain.value = 0.06;
        osc.connect(gain).connect(ctx.destination);
        osc.start(ctx.currentTime + offset);
        osc.stop(ctx.currentTime + offset + 0.12);
      });
    }, 2500);
    return () => {
      window.removeEventListener("pointerdown", unlock);
      clearInterval(timer);
    };
  }, []);
}

export default function BedsideMonitor() {
  useAlarmAudio();
  const title = useSimStore((s) => s.scenarioTitle);
  return (
    <section className="overflow-hidden rounded-lg border border-white/20 bg-black text-white shadow-2xl">
      <AlarmBanner />
      <div className="grid h-[460px] grid-cols-[1fr_210px]">
        <WaveformCanvas />
        <div className="border-l border-white/15">
          <Numerics />
        </div>
      </div>
      <OxygenationBar />
      {title && <div className="border-t border-white/10 px-3 py-1 text-xs text-white/50">{title}</div>}
    </section>
  );
}
