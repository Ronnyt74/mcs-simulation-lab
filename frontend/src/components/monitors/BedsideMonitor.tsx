"use client";

import { useAlarmTone } from "@/lib/alarmTone";
import WaveformCanvas, { TRACE_COLORS } from "@/components/monitors/WaveformCanvas";
import { useSimStore } from "@/store/useSimStore";
import type { Alarm } from "@/lib/telemetry";

const dash = "--";
const CO_COLOR = "#f5f5f5";

function Box({
  label,
  color,
  main,
  sub,
  unit,
  tag,
  onClick,
  title,
}: {
  label: string;
  color: string;
  main: string;
  sub?: string;
  unit?: string;
  tag?: string;
  onClick?: () => void;
  title?: string;
}) {
  const Tag = onClick ? "button" : "div";
  return (
    <Tag
      onClick={onClick}
      title={title}
      className={`flex h-full w-full flex-col justify-center border-b border-white/10 px-3 text-left ${onClick ? "cursor-pointer hover:bg-white/[0.06]" : ""}`}
      style={{ color }}
    >
      <div className="flex items-baseline justify-between text-xs font-semibold tracking-wide">
        <span>
          {label}
          {tag && <span className="ml-2 rounded bg-white/15 px-1 text-[10px] text-white">{tag}</span>}
        </span>
        {unit && <span className="opacity-70">{unit}</span>}
      </div>
      <div className="font-mono text-4xl leading-tight tabular-nums">{main}</div>
      {sub && <div className="font-mono text-lg tabular-nums opacity-90">{sub}</div>}
    </Tag>
  );
}

/** Numerics refresh from the throttled store (4 Hz); the canvas never depends on them. */
function Numerics() {
  const v = useSimStore((s) => s.readouts?.vitals);
  return (
    <div className="grid h-full grid-rows-4">
      <Box label="HR" unit="bpm" color={TRACE_COLORS.ecg} main={v ? String(v.heart_rate) : dash} tag={v?.paced ? "PACED" : undefined} />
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
  const iabp = useSimStore((s) => s.readouts?.iabp);
  const hm3 = useSimStore((s) => s.readouts?.heartmate3);
  const renal = useSimStore((s) => s.readouts?.renal);
  const pacer = useSimStore((s) => s.readouts?.pacemaker);
  const p = useSimStore((s) => s.readouts?.profile);
  const openProfile = useSimStore((s) => s.setProfileOpen);
  const onMcs = p?.flow_basis === "native_plus_devices";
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
      <button
        onClick={() => openProfile(true)}
        title={onMcs ? "Total systemic flow (native + pump). Click for the full CO / CI / SVR profile." : "Click for the full CO / CI / SVR profile."}
        className="rounded border border-white/15 px-3 py-1 text-left hover:bg-white/[0.08]"
        style={{ color: CO_COLOR }}
      >
        <div className="flex items-center gap-2 text-xs font-semibold">
          CO / CI <span className="font-normal opacity-60">L/min · /m²</span>
          {onMcs && <span className="rounded bg-white/15 px-1 text-[10px]">TOTAL</span>}
        </div>
        <div className="font-mono text-3xl tabular-nums">{p ? `${p.total_flow_lpm.toFixed(1)}/${p.cardiac_index.toFixed(1)}` : dash}</div>
        <div className="font-mono text-sm tabular-nums opacity-85">SVR {p ? p.svr : dash}</div>
      </button>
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
            <div className="text-xs font-semibold text-white/60">{impella.model === "5.5" ? "Surgical" : "Percutaneous"} microaxial pump</div>
            P{impella.p_level} · {impella.flow_lpm.toFixed(1)} L/min
            <div>purge {Math.round(impella.purge_pressure_mmhg)} mmHg</div>
          </div>
        )}
        {iabp && (
          <div className="font-mono text-sm leading-5">
            <div className="text-xs font-semibold text-white/60">IABP</div>
            {iabp.pumping ? `1:${iabp.ratio}` : "standby"} · aug {iabp.diastolic_augmentation != null ? Math.round(iabp.diastolic_augmentation) : "--"}
            <div>He {Math.round(iabp.helium_volume_ml)}/{Math.round(iabp.nominal_volume_ml)} mL</div>
          </div>
        )}
        {hm3 && (
          <div className="font-mono text-sm leading-5">
            <div className="text-xs font-semibold text-white/60">LVAD</div>
            {Math.round(hm3.speed_set_rpm)} rpm · {(hm3.estimated_flow_lpm ?? hm3.flow_lpm).toFixed(1)} L/min
            <div>
              PI {hm3.pulsatility_index.toFixed(1)} · {hm3.power_w.toFixed(1)} W
            </div>
          </div>
        )}
        {pacer && (
          <div className="font-mono text-sm leading-5">
            <div className="text-xs font-semibold text-white/60">Pacer</div>
            {pacer.pacing_on ? `${pacer.mode} ${pacer.rate}` : "paused"}
            <div>V {pacer.v_output_ma} mA{pacer.atrial_wires ? ` · A ${pacer.a_output_ma} mA` : ""}</div>
          </div>
        )}
        {renal && (
          <div className="font-mono text-sm leading-5" title="Urine output (Foley) and net fluid balance since the case started">
            <div className="text-xs font-semibold text-white/60">Urine / balance</div>
            <span className={renal.urine_ml_kg_h < 0.5 ? "text-amber-300" : undefined}>{Math.round(renal.urine_ml_h)} mL/h</span>
            <div>
              {renal.net_balance_ml >= 0 ? "+" : "−"}
              {Math.abs(Math.round(renal.net_balance_ml))} mL net
            </div>
            {renal.urine_appearance && <div className="text-xs text-amber-300">{renal.urine_appearance} urine</div>}
          </div>
        )}
        {v && (
          <div className="font-mono text-sm leading-5">
            <div className="text-xs font-semibold text-white/60">Native / LVEF</div>
            AV {(v.native_cardiac_output_lpm ?? v.cardiac_output_lpm).toFixed(1)} L/min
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
        title="Silences the bedside monitor and every device console"
      >
        {muted ? "🔇 All alarms muted" : "🔊 Mute all alarms"}
      </button>
    </div>
  );
}

const rank = (a: Alarm) => (a.priority === "high" ? 0 : a.priority === "medium" ? 1 : 2);

export default function BedsideMonitor() {
  const muted = useSimStore((s) => s.muted);
  useAlarmTone(() => {
    const alarms = useSimStore.getState().readouts?.alarms ?? [];
    return alarms.some((a) => a.priority === "high" && a.source === "patient") ? "high" : null;
  }, muted);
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
