"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import type { Readouts } from "@/store/useSimStore";
import { useSimStore } from "@/store/useSimStore";

interface Preset {
  id: string;
  label: string;
  problem: string;
  fix: string;
  /** Live check on the current readouts; returns a short status line and whether it is resolved. */
  check: (r: Readouts) => { resolved: boolean; detail: string };
}

const PRESETS: Preset[] = [
  {
    id: "preset_va_ecmo_lv_distension",
    label: "1 · VA-ECMO LV distension",
    problem: "Closed aortic valve, PCWP ~32, flat pulse pressure, smoke on TEE.",
    fix: "Insert Impella, run P4–P6 to vent the LV.",
    check: (r) => {
      const pcwp = r.vitals?.pcwp ?? 99;
      const imp = r.impella;
      const vented = !!imp && imp.p_level >= 4 && imp.flow_lpm >= 1.5;
      return { resolved: vented && pcwp < 25, detail: `PCWP ${pcwp} · ${imp ? `Impella P${imp.p_level} ${imp.flow_lpm.toFixed(1)} L/min` : "no vent"}` };
    },
  },
  {
    id: "preset_impella_suction",
    label: "2 · Impella suction event",
    problem: "Hypovolaemia with a lagging RV: underfilled LV, suction alarm, low flow.",
    fix: "Reduce the P-level and give a volume bolus.",
    check: (r) => {
      const imp = r.impella;
      const map = r.vitals?.mean_arterial_pressure ?? 0;
      return { resolved: !!imp && !imp.suction && map >= 65, detail: `${imp?.suction ? "SUCTION" : "no suction"} · P${imp?.p_level ?? "-"} · MAP ${map}` };
    },
  },
  {
    id: "preset_harlequin",
    label: "3 · Harlequin syndrome",
    problem: "Recovering LV + lung failure on femoral VA-ECMO: right radial SpO₂ low, femoral high.",
    fix: "Raise ventilator FiO₂ / PEEP, or convert to V-AV ECMO.",
    check: (r) => {
      const up = r.vitals?.spo2 ?? 0;
      const low = r.vitals?.spo2_lower_body ?? 0;
      return { resolved: up >= 92, detail: `SpO₂ R-radial ${up}% · femoral ${low}%` };
    },
  },
  {
    id: "preset_iabp_timing_helium",
    label: "4 · IABP timing error & helium leak",
    problem: "Post-cardiotomy shock at 1:1 with early inflation and late deflation; helium leak at T+03:00.",
    fix: "Go 1:2, correct both landmarks on the waveform; after the leak remove the balloon and escalate.",
    check: (r) => {
      const b = r.iabp;
      if (!b) return { resolved: false, detail: "balloon removed · escalate support" };
      const timed = Math.abs(b.inflate_offset_ms) <= 30 && b.deflate_offset_ms >= -80 && b.deflate_offset_ms <= 30;
      return {
        resolved: timed && !b.gas_loss,
        detail: b.gas_loss ? "GAS LOSS · remove the balloon" : `1:${b.ratio} · inflation ${b.inflate_offset_ms > 0 ? "+" : ""}${b.inflate_offset_ms} · deflation ${b.deflate_offset_ms > 0 ? "+" : ""}${b.deflate_offset_ms} ms`,
      };
    },
  },
  {
    id: "preset_hm3_low_flow",
    label: "5 · HeartMate 3 low-flow crisis",
    problem: "Day-2 LVAD: rising CVP, flow → 1.9 L/min, PI ~1.2, suction events, hypotension.",
    fix: "Echo + speed ramp: RV failure vs tamponade vs graft obstruction; support the RV, do not raise speed.",
    check: (r) => {
      const m = r.heartmate3;
      const cvp = r.vitals?.cvp ?? 0;
      return {
        resolved: !!m && m.flow_lpm >= 3.5 && (r.vitals?.mean_arterial_pressure ?? 0) >= 65,
        detail: m ? `flow ${m.flow_lpm.toFixed(1)} · PI ${m.pulsatility_index.toFixed(1)} · CVP ${cvp}${m.ramp ? ` · ramp ${m.ramp.state.replace("_", " ")}` : ""}` : "no LVAD",
      };
    },
  },
];

/** One-click physiological states for testing the build. Each click starts a fresh room. */
export default function ScenarioPresetBar({ currentScenario }: { currentScenario?: string }) {
  const router = useRouter();
  const [open, setOpen] = useState(true);
  const readouts = useSimStore((s) => s.readouts);
  const active = PRESETS.find((p) => p.id === currentScenario);
  const status = active && readouts ? active.check(readouts) : null;

  const start = (id: string) => {
    const room = `${id.replace(/^preset_/, "").replace(/_/g, "-")}-${Date.now().toString(36).slice(-4)}`;
    router.push(`/?room=${room}&scenario=${id}`);
  };

  return (
    <section className="mb-4 rounded-lg border border-white/20 bg-zinc-950 text-white">
      <button onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex w-full items-center justify-between px-4 py-2 text-left">
        <span className="text-sm font-bold uppercase tracking-wider text-white/80">Scenario presets</span>
        <span className="flex items-center gap-3 text-sm">
          {active && status && (
            <span className={`rounded px-2 py-0.5 text-xs font-bold ${status.resolved ? "bg-emerald-600" : "bg-amber-400 text-black"}`}>
              {status.resolved ? "RESOLVED" : "ACTIVE PROBLEM"} · {status.detail}
            </span>
          )}
          <span className="text-white/50">{open ? "▾" : "▸"}</span>
        </span>
      </button>
      {open && (
        <div className="grid gap-2 border-t border-white/10 p-3 md:grid-cols-3">
          {PRESETS.map((p) => {
            const isActive = p.id === currentScenario;
            return (
              <button
                key={p.id}
                onClick={() => start(p.id)}
                className={`rounded-md border p-3 text-left transition hover:bg-white/10 ${isActive ? "border-sky-400 bg-sky-950/40" : "border-white/15 bg-white/5"}`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-semibold">{p.label}</span>
                  <span className="text-xs text-sky-300">{isActive ? "restart" : "load"} ↻</span>
                </div>
                <p className="mt-1 text-xs text-white/70">{p.problem}</p>
                <p className="mt-1 text-xs text-emerald-300/90">Fix: {p.fix}</p>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
