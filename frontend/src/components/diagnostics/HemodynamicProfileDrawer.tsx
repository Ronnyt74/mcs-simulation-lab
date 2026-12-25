"use client";

import type { HemodynamicProfile, LabReport } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

/**
 * Hemodynamic profile drawer: CO, CI, SVR and the rest of the PA-catheter profile.
 *
 * "Calculated now" is the engine-derived profile, recomputed every beat. On mechanical support the
 * cardiac output is the TOTAL systemic flow (native aortic-valve output + device flow), and SVR uses
 * that total. "Cardiac output study" is what the bedside team measures on demand: three thermodilution
 * injections, an estimated Fick and (on support) pump flow + native output, with a validity flag,
 * because thermodilution is not valid on VA-ECMO and is unreliable on VV-ECMO.
 */

// Same categorical slots as the Labs & DO2 flow bar: native, VA-ECMO, microaxial pump, LVAD.
const FLOW_SERIES = [
  { key: "native", label: "Native (aortic valve)", color: "#338ced" },
  { key: "va_ecmo", label: "VA-ECMO", color: "#e76624" },
  { key: "impella", label: "Microaxial pump", color: "#00a888" },
  { key: "lvad", label: "LVAD", color: "#d28e05" },
] as const;

type Row = {
  label: string;
  value: string;
  unit: string;
  normal: string;
  flag?: "low" | "high" | null;
  hint?: string;
};

const mmss = (t: number) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
const flag = (v: number, lo: number, hi: number): "low" | "high" | null => (v < lo ? "low" : v > hi ? "high" : null);

/** Mirrors backend hemodynamic_profile.shock_phenotype (teaching heuristic). */
export function shockPhenotype(ci: number, svr: number, pcwp: number, cvp: number, onSupport: boolean): string {
  let label: string;
  if (ci < 2.2) {
    if (pcwp > 15 && cvp > 12 && cvp / Math.max(pcwp, 1) > 0.8) label = "Biventricular / RV-predominant cardiogenic (low CI, high CVP)";
    else if (pcwp > 15) label = `Cardiogenic, cold and wet (low CI, high PCWP${svr > 1200 ? ", high SVR" : ""})`;
    else if (cvp > 12) label = "RV failure or obstructive (low CI, high CVP, low PCWP)";
    else label = "Hypovolaemic, cold and dry (low CI, low filling pressures)";
  } else if (svr < 800) label = "Vasodilatory, warm (normal or high CI, low SVR)";
  else if (pcwp > 18) label = "Warm and wet (adequate CI, high PCWP)";
  else label = "Compensated (CI and SVR in range)";
  if (onSupport) label += ". On MCS the CI is mostly pump flow: judge the heart by native output, pulsatility and PCWP.";
  return label;
}

function profileRows(p: HemodynamicProfile, map: number, cvp: number): Row[] {
  const onMcs = p.flow_basis === "native_plus_devices";
  return [
    { label: onMcs ? "CO (total systemic flow)" : "Cardiac output", value: p.total_flow_lpm.toFixed(1), unit: "L/min", normal: "4.0–8.0", flag: flag(p.total_flow_lpm, 4, 8) },
    { label: "Cardiac index", value: p.cardiac_index.toFixed(1), unit: "L/min/m²", normal: "2.5–4.0", flag: p.cardiac_index < 2.2 ? "low" : p.cardiac_index > 4.2 ? "high" : null, hint: "< 2.2 with adequate filling = cardiogenic" },
    ...(onMcs
      ? [{ label: "Native CO (aortic valve)", value: p.native_co_lpm.toFixed(1), unit: "L/min", normal: "—", hint: `CI ${p.native_ci.toFixed(1)}; the heart's own output` } as Row]
      : []),
    { label: "Stroke volume / SVI", value: `${p.stroke_volume_ml.toFixed(0)} / ${p.stroke_volume_index.toFixed(0)}`, unit: "mL · mL/m²", normal: "60–100 / 33–47", flag: flag(p.stroke_volume_index, 33, 60) },
    { label: "SVR", value: String(p.svr), unit: "dyn·s·cm⁻⁵", normal: "800–1200", flag: flag(p.svr, 800, 1200), hint: `80 × (MAP ${map} − CVP ${cvp}) / ${p.total_flow_lpm.toFixed(1)}` },
    { label: "SVRI", value: String(p.svri), unit: "dyn·s·cm⁻⁵·m²", normal: "1970–2390", flag: flag(p.svri, 1700, 2400) },
    { label: "PVR", value: `${p.pvr} (${p.pvr_wood.toFixed(1)} WU)`, unit: "dyn·s·cm⁻⁵", normal: "< 250 (< 3 WU)", flag: p.pvr_wood > 3 ? "high" : null, hint: `TPG ${p.tpg.toFixed(0)} mmHg over pulmonary flow ${p.pulmonary_flow_lpm.toFixed(1)} L/min` },
    { label: "Cardiac power output", value: p.cpo_w.toFixed(2), unit: "W", normal: "> 0.6", flag: p.cpo_w < 0.6 ? "low" : null, hint: "MAP × CO / 451; < 0.6 W predicts mortality in cardiogenic shock" },
    { label: "PAPi", value: p.papi.toFixed(1), unit: "", normal: "> 1.0", flag: p.papi < 1.0 ? "low" : null, hint: "(PAs − PAd) / CVP; < 1 suggests RV failure" },
    { label: "CVP / PCWP", value: p.rap_pcwp.toFixed(2), unit: "", normal: "< 0.63", flag: p.rap_pcwp > 0.86 ? "high" : null, hint: "> 0.86 suggests RV-predominant failure" },
  ];
}

function Flag({ f }: { f?: "low" | "high" | null }) {
  if (!f) return null;
  return <span className="ml-2 rounded bg-amber-400 px-1.5 py-0.5 text-[10px] font-bold text-black">{f === "low" ? "▼ LOW" : "▲ HIGH"}</span>;
}

function ValidityBanner({ p }: { p: HemodynamicProfile }) {
  if (p.thermodilution === "reliable") {
    return <p className="rounded border border-emerald-500/40 bg-emerald-950/40 px-3 py-2 text-xs text-emerald-100">Thermodilution valid now: nothing bypasses the right heart.</p>;
  }
  const red = p.thermodilution === "unreliable";
  return (
    <p className={`rounded border px-3 py-2 text-xs ${red ? "border-red-500/60 bg-red-950/50 text-red-100" : "border-yellow-400/60 bg-yellow-950/40 text-yellow-100"}`}>
      <span className="font-bold">{red ? "Thermodilution NOT valid: " : "Thermodilution, use caution: "}</span>
      {p.thermodilution_note}
    </p>
  );
}

function CalculatedNow() {
  const p = useSimStore((s) => s.readouts?.profile);
  const v = useSimStore((s) => s.readouts?.vitals);
  if (!p || !v) return <p className="text-sm text-white/55">Waiting for the first heartbeat…</p>;
  const flows = FLOW_SERIES.map((s) => ({ ...s, value: p.flow_sources[s.key] ?? 0 })).filter((s) => s.value > 0.05);
  const sum = flows.reduce((a, s) => a + s.value, 0);
  const onMcs = p.flow_basis === "native_plus_devices";
  return (
    <section aria-label="Calculated profile" className="space-y-4">
      <div className="flex items-baseline justify-between">
        <h3 className="text-sm font-semibold text-white/85">Calculated now (continuous)</h3>
        <span className="text-[11px] text-white/45">BSA {p.bsa_m2.toFixed(2)} m² · HR {v.heart_rate} · MAP {v.mean_arterial_pressure} · CVP {v.cvp} · PCWP {v.pcwp}</span>
      </div>
      {flows.length > 0 && (
        <div className="space-y-1.5">
          <div className="flex h-5 w-full gap-[2px] overflow-hidden rounded" role="img" aria-label={flows.map((f) => `${f.label} ${f.value.toFixed(1)} L/min`).join(", ")}>
            {flows.map((f) => (
              <div key={f.key} style={{ width: `${(f.value / Math.max(sum, 0.1)) * 100}%`, background: f.color }} title={`${f.label} ${f.value.toFixed(1)} L/min`} />
            ))}
          </div>
          <p className="font-mono text-xs tabular-nums text-white/80">
            {flows.map((f, i) => (
              <span key={f.key}>
                {i > 0 && " + "}
                <span className="mr-1 inline-block h-2.5 w-2.5 rounded-sm align-middle" style={{ background: f.color }} aria-hidden />
                {f.label} {f.value.toFixed(1)}
              </span>
            ))}{" "}
            = {p.total_flow_lpm.toFixed(1)} L/min to the body{onMcs ? " (SVR and CI use this total)" : ""}
          </p>
        </div>
      )}
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-[11px] uppercase tracking-wide text-white/45">
            <th className="py-1 font-medium">Parameter</th>
            <th className="py-1 text-right font-medium">Value</th>
            <th className="py-1 pl-3 font-medium">Normal</th>
          </tr>
        </thead>
        <tbody className="font-mono tabular-nums">
          {profileRows(p, v.mean_arterial_pressure, v.cvp).map((r) => (
            <tr key={r.label} className="border-t border-white/10 align-top">
              <td className="py-1.5 pr-2 font-sans text-white/80">
                {r.label}
                {r.hint && <div className="text-[10px] text-white/40">{r.hint}</div>}
              </td>
              <td className="whitespace-nowrap py-1.5 text-right">
                {r.value} <span className="text-[10px] text-white/45">{r.unit}</span>
                <Flag f={r.flag} />
              </td>
              <td className="whitespace-nowrap py-1.5 pl-3 text-xs text-white/50">{r.normal}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="rounded bg-white/[0.06] px-3 py-2 text-sm">
        <span className="font-semibold text-white/85">Profile: </span>
        {shockPhenotype(p.cardiac_index, p.svr, v.pcwp, v.cvp, onMcs)}
      </p>
      <ValidityBanner p={p} />
    </section>
  );
}

type Study = {
  td_runs: number[];
  td_co: number;
  td_ci: number;
  td_spread_pct: number;
  td_reliability: "reliable" | "caution" | "unreliable";
  td_note: string | null;
  svr_td: number;
  fick_co: number;
  fick_ci: number;
  fick_note: string;
  svr_fick: number;
  on_support: boolean;
  native_echo_co: number;
  device_flow: number;
  support_total_co: number;
  support_total_ci: number;
  svr_support: number;
  recommended: "td" | "fick" | "support_total";
  map: number;
  cvp: number;
  pcwp: number;
  pvr: number;
  papi: number;
  cpo: number;
  svo2: number;
};

function StudyCard({ r }: { r: LabReport }) {
  const s = r.values as unknown as Study;
  const rows: { key: Study["recommended"]; label: string; co: number; ci: number; svr: number; note?: string | null }[] = [
    { key: "td", label: `Thermodilution (${s.td_runs.map((x) => x.toFixed(1)).join(", ")}; spread ${s.td_spread_pct}%)`, co: s.td_co, ci: s.td_ci, svr: s.svr_td, note: s.td_note },
    { key: "fick", label: `Estimated Fick (SvO₂ ${Math.round(s.svo2 * 100)}%)`, co: s.fick_co, ci: s.fick_ci, svr: s.svr_fick, note: s.fick_note },
    ...(s.on_support
      ? [{ key: "support_total" as const, label: `Pump flow ${s.device_flow.toFixed(1)} + native (LVOT VTI) ${s.native_echo_co.toFixed(1)}`, co: s.support_total_co, ci: s.support_total_ci, svr: s.svr_support }]
      : []),
  ];
  const td = s.td_reliability;
  return (
    <article className="space-y-2 rounded border border-white/15 bg-white/[0.03] p-3">
      <header className="flex items-baseline justify-between text-xs text-white/55">
        <span className="font-semibold text-white/85">Study at {mmss(r.ordered_at_s)}</span>
        <span>
          MAP {s.map} · CVP {s.cvp} · PCWP {s.pcwp} · PVR {s.pvr} · PAPi {s.papi.toFixed(1)} · CPO {s.cpo.toFixed(2)} W
        </span>
      </header>
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-[11px] uppercase tracking-wide text-white/45">
            <th className="font-medium">Method</th>
            <th className="text-right font-medium">CO</th>
            <th className="text-right font-medium">CI</th>
            <th className="text-right font-medium">SVR</th>
          </tr>
        </thead>
        <tbody className="font-mono tabular-nums">
          {rows.map((x) => {
            const bad = x.key === "td" && td === "unreliable";
            return (
              <tr key={x.key} className={`border-t border-white/10 ${bad ? "text-white/40 line-through decoration-red-500/70" : ""}`}>
                <td className="py-1 pr-2 font-sans text-xs">
                  {x.label}
                  {s.recommended === x.key && <span className="ml-2 rounded bg-emerald-600 px-1.5 py-0.5 text-[10px] font-bold text-white no-underline">USE</span>}
                  {x.key === "td" && td !== "reliable" && (
                    <span className={`ml-2 rounded px-1.5 py-0.5 text-[10px] font-bold no-underline ${td === "unreliable" ? "bg-red-600 text-white" : "bg-yellow-400 text-black"}`}>
                      {td === "unreliable" ? "NOT VALID" : "CAUTION"}
                    </span>
                  )}
                </td>
                <td className="text-right">{x.co.toFixed(1)}</td>
                <td className="text-right">{x.ci.toFixed(1)}</td>
                <td className="text-right">{x.svr}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {td !== "reliable" && s.td_note && <p className={`text-xs ${td === "unreliable" ? "text-red-200" : "text-yellow-100"}`}>{s.td_note}</p>}
      <p className="text-[11px] text-white/45">{s.fick_note}</p>
    </article>
  );
}

function Studies() {
  const labs = useSimStore((s) => s.labs);
  const orderLab = useSimStore((s) => s.orderLab);
  const connected = useSimStore((s) => s.status === "open");
  const studies = labs.filter((l) => l.panel === "cardiac_output_study" && l.status === "resulted").slice(0, 4);
  return (
    <section aria-label="Cardiac output studies" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-white/85">Cardiac output study (PA catheter)</h3>
        <button
          disabled={!connected}
          onClick={() => orderLab("cardiac_output_study")}
          className="rounded bg-emerald-600 px-4 py-2 text-sm font-semibold hover:bg-emerald-500 disabled:opacity-40"
        >
          Shoot cardiac output (3 injections + Fick)
        </button>
      </div>
      {studies.length === 0 && <p className="text-sm text-white/55">No study yet. The nurse can also do it by voice: “shoot a cardiac output”.</p>}
      {studies.map((r) => (
        <StudyCard key={r.id} r={r} />
      ))}
    </section>
  );
}

export default function HemodynamicProfileDrawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  if (!open) return null;
  return (
    <aside
      role="dialog"
      aria-label="Hemodynamic profile"
      className="fixed inset-y-0 right-[var(--comms-w)] z-[60] flex w-[calc(100%-var(--comms-w))] max-w-[720px] flex-col border-l border-white/15 bg-zinc-950/98 text-white shadow-2xl backdrop-blur"
    >
      <header className="flex items-center justify-between border-b border-white/10 px-5 py-3">
        <div>
          <h2 className="text-lg font-semibold">Hemodynamic profile: CO, CI, SVR</h2>
          <p className="text-xs text-white/50">On mechanical support, cardiac output means total systemic flow (native + pump); SVR uses that total.</p>
        </div>
        <button onClick={onClose} className="rounded px-3 py-1 text-sm text-white/70 hover:bg-white/10" aria-label="Close hemodynamic profile">
          Close ✕
        </button>
      </header>
      <div className="flex-1 space-y-6 overflow-y-auto px-5 py-4">
        <CalculatedNow />
        <Studies />
      </div>
    </aside>
  );
}
