"use client";

import { useEffect, useMemo, useState } from "react";
import type { BloodProduct, LabPanel, LabReport } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

/**
 * Labs & on-demand DO2 / VO2 drawer (opened from the cockpit bar; the AI RN / perfusionist can send
 * the same panels by voice). Values come only from panels the team ordered: the engine samples them
 * at the draw, point-of-care panels result at once, central-lab panels after a turnaround.
 *
 * Tab 1  DO2 / VO2 calculator: sample ABG + VBG + Hgb, or type values to check bedside math.
 * Tab 2  Point-of-care gases by site (Harlequin: right radial vs left radial vs femoral; PA; circuit).
 * Tab 3  Coagulation / haemolysis / metabolic flowsheet (Baseline, T+05:00, Current) + blood products.
 */

type Tab = "do2" | "gases" | "flowsheet";
type Values = Record<string, number | string | null | Record<string, number | string>>;

const DO2I_CRIT = 280;
const O2ER_CRIT = 50;
// Categorical slots (dark steps of the reference palette): native, VA-ECMO, microaxial pump, LVAD.
const FLOW_SERIES = [
  { key: "q_native", label: "Native", color: "#338ced" },
  { key: "q_va_ecmo", label: "VA-ECMO", color: "#e76624" },
  { key: "q_impella", label: "Microaxial pump", color: "#00a888" },
  { key: "q_lvad", label: "LVAD", color: "#d28e05" },
] as const;

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const mmss = (t: number) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;

/** The bedside equations (same as backend labs_and_oxygenation.oxygen_transport). */
function transport(q: number, hb: number, sao2: number, pao2: number, svo2: number, pvo2: number, bsa: number) {
  const cao2 = 1.34 * hb * sao2 + 0.0031 * pao2;
  const cvo2 = 1.34 * hb * svo2 + 0.0031 * pvo2;
  const do2i = (q * cao2 * 10) / bsa;
  const vo2i = (q * (cao2 - cvo2) * 10) / bsa;
  const o2er = cao2 > 0 ? ((cao2 - cvo2) / cao2) * 100 : 0;
  return { cao2, cvo2, do2i, vo2i, o2er, ratio: vo2i > 0 ? do2i / vo2i : Infinity };
}

export default function LabsAndOxygenationDrawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [tab, setTab] = useState<Tab>("do2");
  const labs = useSimStore((s) => s.labs);
  const pending = labs.filter((l) => l.status === "pending").length;
  if (!open) return null;
  return (
    <aside
      role="dialog"
      aria-label="Labs and oxygenation"
      className="fixed inset-y-0 right-[var(--comms-w)] z-[60] flex w-[calc(100%-var(--comms-w))] max-w-[720px] flex-col border-l border-white/15 bg-zinc-950/98 text-white shadow-2xl backdrop-blur"
    >
      <header className="flex items-center justify-between border-b border-white/10 px-5 py-3">
        <div>
          <h2 className="text-lg font-semibold">Labs &amp; oxygen delivery</h2>
          <p className="text-xs text-white/50">Values are sampled at the draw. {pending > 0 ? `${pending} result${pending > 1 ? "s" : ""} pending from the lab.` : ""}</p>
        </div>
        <button onClick={onClose} className="rounded px-3 py-1 text-sm text-white/70 hover:bg-white/10" aria-label="Close labs drawer">
          Close ✕
        </button>
      </header>
      <nav className="flex gap-1 border-b border-white/10 px-4 pt-2" role="tablist">
        {(
          [
            ["do2", "DO₂ / VO₂ calculator"],
            ["gases", "Blood gases"],
            ["flowsheet", "Coags, haemolysis & chemistry"],
          ] as [Tab, string][]
        ).map(([k, label]) => (
          <button
            key={k}
            role="tab"
            aria-selected={tab === k}
            onClick={() => setTab(k)}
            className={`rounded-t px-3 py-2 text-sm font-semibold ${tab === k ? "bg-white/10 text-white" : "text-white/55 hover:text-white"}`}
          >
            {label}
          </button>
        ))}
      </nav>
      <div className="flex-1 overflow-y-auto px-5 py-4">
        {tab === "do2" && <Do2Tab />}
        {tab === "gases" && <GasesTab />}
        {tab === "flowsheet" && <FlowsheetTab />}
      </div>
    </aside>
  );
}

// ------------------------------------------------------------------ shared
function useOrder() {
  const orderLab = useSimStore((s) => s.orderLab);
  const connected = useSimStore((s) => s.status === "open");
  return { orderLab, connected };
}

function latest(labs: LabReport[], panel: LabPanel): LabReport | undefined {
  return labs.find((l) => l.panel === panel && l.status === "resulted");
}

function Gauge({
  label,
  value,
  unit,
  max,
  threshold,
  thresholdLabel,
  bad,
  digits = 0,
}: {
  label: string;
  value: number | null;
  unit: string;
  max: number;
  threshold?: number;
  thresholdLabel?: string;
  bad: boolean;
  digits?: number;
}) {
  const pct = value === null ? 0 : Math.max(0, Math.min(1, value / max)) * 100;
  return (
    <div className="space-y-1">
      <div className="flex items-baseline justify-between">
        <span className="text-sm text-white/70">{label}</span>
        <span className="font-mono text-lg tabular-nums">
          {value === null || !Number.isFinite(value) ? "—" : value.toFixed(digits)} <span className="text-xs text-white/50">{unit}</span>
          {value !== null && bad && <span className="ml-2 rounded bg-red-600 px-1.5 py-0.5 text-[11px] font-bold text-white">▲ CRITICAL</span>}
        </span>
      </div>
      <div className="relative h-3 rounded-full bg-white/10" aria-hidden>
        <div className={`absolute inset-y-0 left-0 rounded-full ${bad ? "bg-red-500" : "bg-sky-400"}`} style={{ width: `${pct}%` }} />
        {threshold !== undefined && (
          <div className="absolute -inset-y-1 w-0.5 bg-white" style={{ left: `${(threshold / max) * 100}%` }} title={thresholdLabel} />
        )}
      </div>
      {thresholdLabel && <p className="text-[11px] text-white/45">{thresholdLabel}</p>}
    </div>
  );
}

// ------------------------------------------------------------------ Tab 1
const FIELDS = [
  { key: "hgb", label: "Hgb", unit: "g/dL", step: 0.1 },
  { key: "sao2", label: "SaO₂", unit: "%", step: 1 },
  { key: "pao2", label: "PaO₂", unit: "mmHg", step: 1 },
  { key: "svo2", label: "SvO₂", unit: "%", step: 1 },
  { key: "pvo2", label: "PvO₂", unit: "mmHg", step: 1 },
  { key: "q_total", label: "Total flow", unit: "L/min", step: 0.1 },
  { key: "bsa", label: "BSA", unit: "m²", step: 0.01 },
] as const;
type FieldKey = (typeof FIELDS)[number]["key"];

function Do2Tab() {
  const labs = useSimStore((s) => s.labs);
  const { orderLab, connected } = useOrder();
  const sample = latest(labs, "oxygen_transport");
  const v = (sample?.values ?? null) as Values | null;
  const [inputs, setInputs] = useState<Record<FieldKey, string>>({ hgb: "", sao2: "", pao2: "", svo2: "", pvo2: "", q_total: "", bsa: "" });
  const [manual, setManual] = useState(false);

  // Prefill from each new sample (systemic, flow-weighted values; percentages for saturations).
  useEffect(() => {
    if (!v) return;
    const f = (k: string, scale = 1, d = 1) => (num(v[k]) === null ? "" : (num(v[k])! * scale).toFixed(d));
    setInputs({ hgb: f("hgb"), sao2: f("sao2", 100, 0), pao2: f("pao2", 1, 0), svo2: f("svo2", 100, 0), pvo2: f("pvo2", 1, 0), q_total: f("q_total", 1, 2), bsa: f("bsa", 1, 2) });
    setManual(false);
  }, [sample?.id]); // re-prefill only when a new sample arrives

  const calc = useMemo(() => {
    const n = Object.fromEntries(FIELDS.map((f) => [f.key, parseFloat(inputs[f.key])])) as Record<FieldKey, number>;
    if (FIELDS.some((f) => !Number.isFinite(n[f.key])) || n.bsa <= 0) return null;
    return transport(n.q_total, n.hgb, n.sao2 / 100, n.pao2, n.svo2 / 100, n.pvo2, n.bsa);
  }, [inputs]);

  const flows = FLOW_SERIES.map((s) => ({ ...s, value: num(v?.[s.key]) ?? 0 })).filter((s) => s.value > 0.05);
  const qTotal = flows.reduce((a, s) => a + s.value, 0);
  const abg = (v?.abg_radial ?? null) as Record<string, number> | null;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <button
          disabled={!connected}
          onClick={() => orderLab("oxygen_transport")}
          className="rounded bg-emerald-600 px-4 py-2 font-semibold hover:bg-emerald-500 disabled:opacity-40"
        >
          Calculate now (sample ABG + VBG + Hgb)
        </button>
        {sample && (
          <span className="text-xs text-white/55">
            Sampled {mmss(sample.ordered_at_s)} · right radial ABG pH {abg?.ph?.toFixed(2) ?? "—"}, lactate {num(v?.lactate)?.toFixed(1) ?? "—"} mmol/L, MAP{" "}
            {num(v?.map)?.toFixed(0) ?? "—"}
          </span>
        )}
      </div>

      {!sample && <p className="text-sm text-white/55">No sample yet. Draw one, or type values below to check your bedside math.</p>}

      {flows.length > 0 && (
        <section aria-label="Flow contribution" className="space-y-2">
          <h3 className="text-sm font-semibold text-white/80">Total systemic flow: native vs pump</h3>
          <div className="flex h-5 w-full gap-[2px] overflow-hidden rounded" role="img" aria-label={flows.map((f) => `${f.label} ${f.value.toFixed(1)} L/min`).join(", ")}>
            {flows.map((f) => (
              <div key={f.key} style={{ width: `${(f.value / Math.max(qTotal, 0.1)) * 100}%`, background: f.color }} title={`${f.label} ${f.value.toFixed(1)} L/min`} />
            ))}
          </div>
          <p className="font-mono text-sm tabular-nums">
            {flows.map((f, i) => (
              <span key={f.key}>
                {i > 0 && " + "}
                <span className="mr-1 inline-block h-2.5 w-2.5 rounded-sm align-middle" style={{ background: f.color }} aria-hidden />
                {f.label} {f.value.toFixed(1)}
              </span>
            ))}{" "}
            = Total {qTotal.toFixed(1)} L/min
          </p>
        </section>
      )}

      <section aria-label="Calculator inputs" className="space-y-2">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-white/80">Inputs {manual ? "(edited)" : sample ? "(from sample)" : ""}</h3>
          <span className="text-[11px] text-white/45">SaO₂ / PaO₂ are flow-weighted systemic values; edit any field to test your math.</span>
        </div>
        <div className="grid grid-cols-4 gap-2 sm:grid-cols-7">
          {FIELDS.map((f) => (
            <label key={f.key} className="flex flex-col text-xs text-white/60">
              {f.label}
              <input
                inputMode="decimal"
                value={inputs[f.key]}
                onChange={(e) => {
                  setManual(true);
                  setInputs((s) => ({ ...s, [f.key]: e.target.value }));
                }}
                className="mt-1 w-full rounded border border-white/15 bg-black px-2 py-1 font-mono text-sm text-white"
                aria-label={`${f.label} (${f.unit})`}
              />
              <span className="text-[10px] text-white/40">{f.unit}</span>
            </label>
          ))}
        </div>
      </section>

      <section aria-label="Oxygen transport" className="grid gap-4 sm:grid-cols-2">
        <Gauge label="DO₂I" value={calc?.do2i ?? null} unit="mL/min/m²" max={800} threshold={DO2I_CRIT} thresholdLabel="Critical delivery below 280 mL/min/m²" bad={!!calc && calc.do2i < DO2I_CRIT} />
        <Gauge label="VO₂I" value={calc?.vo2i ?? null} unit="mL/min/m²" max={250} thresholdLabel="Typical 110-160 mL/min/m² at rest" bad={false} />
        <Gauge label="O₂ extraction (O₂ER)" value={calc?.o2er ?? null} unit="%" max={100} threshold={O2ER_CRIT} thresholdLabel="Dysoxia above 50% (normal 20-30%)" bad={!!calc && calc.o2er > O2ER_CRIT} />
        <Gauge label="DO₂ : VO₂" value={calc?.ratio ?? null} unit=": 1" max={6} threshold={2} thresholdLabel="Supply dependency below 2 : 1" bad={!!calc && calc.ratio < 2} digits={1} />
      </section>
      {calc && (
        <p className="font-mono text-xs text-white/55">
          CaO₂ {calc.cao2.toFixed(1)} · CvO₂ {calc.cvo2.toFixed(1)} mL O₂/dL · CaO₂ = 1.34 × Hgb × SaO₂ + 0.0031 × PaO₂ · DO₂I = Q × CaO₂ × 10 / BSA
        </p>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ Tab 2
const GAS_BUTTONS: { panel: LabPanel; label: string; hint: string; ecmoOnly?: boolean }[] = [
  { panel: "abg_radial", label: "Right radial ABG", hint: "what the brain and heart receive (Harlequin)" },
  { panel: "abg_left_radial", label: "Left radial ABG", hint: "arch mixing zone" },
  { panel: "abg_femoral", label: "Femoral ABG", hint: "lower body / circuit return" },
  { panel: "vbg", label: "PA / mixed venous gas", hint: "SvO₂" },
  { panel: "ecmo_circuit_gas", label: "ECMO pre / post-oxygenator", hint: "membrane O₂ transfer", ecmoOnly: true },
];

const tone = (bad: boolean, crit: boolean) => (crit ? "text-red-400 font-bold" : bad ? "text-yellow-300" : "text-white");

function GasesTab() {
  const labs = useSimStore((s) => s.labs);
  const hasEcmo = useSimStore((s) => !!s.readouts?.ecmo);
  const { orderLab, connected } = useOrder();
  const gases = labs.filter((l) => l.panel.startsWith("abg") || l.panel === "vbg").filter((l) => l.status === "resulted");
  const circuit = labs.filter((l) => l.panel === "ecmo_circuit_gas" && l.status === "resulted");
  return (
    <div className="space-y-5">
      <div className="grid gap-2 sm:grid-cols-2">
        {GAS_BUTTONS.filter((b) => !b.ecmoOnly || hasEcmo).map((b) => (
          <button
            key={b.panel}
            disabled={!connected}
            onClick={() => orderLab(b.panel)}
            className="rounded border border-white/15 bg-white/5 px-3 py-2 text-left hover:bg-white/10 disabled:opacity-40"
          >
            <span className="block font-semibold">{b.label}</span>
            <span className="text-xs text-white/50">{b.hint}</span>
          </button>
        ))}
      </div>
      {gases.length === 0 ? (
        <p className="text-sm text-white/55">No gases drawn yet.</p>
      ) : (
        <table className="w-full font-mono text-sm tabular-nums">
          <thead>
            <tr className="text-left text-[11px] uppercase tracking-wider text-white/50">
              <th className="py-1 pr-2">Time</th>
              <th className="pr-2">Site</th>
              <th className="pr-2 text-right">pH</th>
              <th className="pr-2 text-right">PCO₂</th>
              <th className="pr-2 text-right">PO₂</th>
              <th className="pr-2 text-right">SO₂ %</th>
              <th className="pr-2 text-right">HCO₃⁻</th>
              <th className="pr-2 text-right">Lac</th>
              <th className="pr-2 text-right">Hgb</th>
            </tr>
          </thead>
          <tbody>
            {gases.slice(0, 12).map((g, i) => {
              const v = g.values as Values;
              const venous = g.panel === "vbg";
              const ph = num(v.ph) ?? 0;
              const pco2 = num(venous ? v.pco2 : v.paco2) ?? 0;
              const po2 = num(venous ? v.po2 : v.pao2) ?? 0;
              const so2 = num(venous ? v.so2 : v.sao2) ?? 0;
              const lac = num(v.lactate) ?? 0;
              return (
                <tr key={g.id} className={i === 0 ? "" : "opacity-70"}>
                  <td className="py-1 pr-2">{mmss(g.ordered_at_s)}</td>
                  <td className="pr-2 font-sans">{g.label.replace(" ABG", "").replace(" gas", "")}</td>
                  <td className={`pr-2 text-right ${tone(ph < 7.35 || ph > 7.45, ph < 7.2 || ph > 7.6)}`}>{ph.toFixed(2)}</td>
                  <td className={`pr-2 text-right ${tone(pco2 < 35 || pco2 > 45, pco2 > 60)}`}>{pco2.toFixed(0)}</td>
                  <td className={`pr-2 text-right ${tone(!venous && po2 < 80, !venous && po2 < 55)}`}>{po2.toFixed(0)}</td>
                  <td className={`pr-2 text-right ${tone(venous ? so2 < 0.65 : so2 < 0.92, venous ? so2 < 0.5 : so2 < 0.88)}`}>{(so2 * 100).toFixed(0)}</td>
                  <td className="pr-2 text-right">{(num(v.hco3) ?? 0).toFixed(1)}</td>
                  <td className={`pr-2 text-right ${tone(lac > 2, lac > 4)}`}>{lac.toFixed(1)}</td>
                  <td className={`pr-2 text-right ${tone((num(v.hgb) ?? 12) < 10, (num(v.hgb) ?? 12) < 7)}`}>{(num(v.hgb) ?? 0).toFixed(1)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {circuit[0] && <CircuitGas report={circuit[0]} />}
      <OximetryRun />
      <p className="text-[11px] text-white/40">Pressures mmHg · HCO₃⁻, lactate mmol/L · Hgb g/dL · time = simulation clock. Red = critical, yellow = abnormal.</p>
    </div>
  );
}

/** Saturation run through the PA catheter: a step-up from RA to RV / PA means a left-to-right shunt (post-MI VSD). */
function OximetryRun() {
  const labs = useSimStore((s) => s.labs);
  const { orderLab, connected } = useOrder();
  const run = latest(labs, "oximetry_run");
  const v = (run?.values ?? {}) as Values;
  const n = (k: string) => num(v[k]);
  const cells: [string, string][] = [
    ["svc", "SVC"], ["ivc", "IVC"], ["ra", "RA"], ["rv", "RV"], ["pa", "PA"],
    ["arterial_right_radial", "Art (R radial)"], ["arterial_femoral", "Art (femoral)"], ["pulmonary_venous", "Pulm vein"],
  ];
  return (
    <div className="rounded border border-white/10 p-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold">Oximetry run (shunt run)</h3>
        <button disabled={!connected} onClick={() => orderLab("oximetry_run")} className="rounded bg-sky-700 px-3 py-1 text-xs font-semibold hover:bg-sky-600 disabled:opacity-40">
          Draw saturation run
        </button>
      </div>
      {run ? (
        <>
          <table className="mt-2 w-full font-mono text-sm tabular-nums">
            <thead>
              <tr className="text-[11px] uppercase tracking-wider text-white/50">
                {cells.map(([, label]) => <th key={label} className="px-1 text-right font-sans">{label}</th>)}
              </tr>
            </thead>
            <tbody>
              <tr>{cells.map(([k]) => <td key={k} className="px-1 text-right">{n(k) ?? "-"}%</td>)}</tr>
            </tbody>
          </table>
          <p className="mt-2 text-xs text-white/65">
            Mixed venous (3 × SVC + IVC) / 4 ≈ {n("mixed_venous_estimate")}% · RA → PA step-up {n("step_up_ra_to_pa")}%
            {n("qp_qs") !== undefined && n("qp_qs") !== null ? ` · Qp/Qs ≈ ${n("qp_qs")?.toFixed(2)}` : ""} (drawn {mmss(run.ordered_at_s)})
          </p>
          <p className="text-[10px] text-white/40">Qp/Qs = (SaO₂ − SvO₂) / (SpvO₂ − SpaO₂). A step-up of ≥ 7-8% from RA to PA suggests a left-to-right shunt; the PA saturation then overstates the true mixed venous.</p>
        </>
      ) : (
        <p className="mt-1 text-xs text-white/50">SVC, IVC, RA, RV and PA saturations through the PA catheter, with arterial and pulmonary venous values.</p>
      )}
    </div>
  );
}

function CircuitGas({ report }: { report: LabReport }) {
  const v = report.values as Values;
  const n = (k: string) => num(v[k]) ?? 0;
  return (
    <section className="rounded border border-white/10 p-3">
      <h3 className="mb-2 text-sm font-semibold">Oxygenator gases ({mmss(report.ordered_at_s)})</h3>
      <div className="grid grid-cols-3 gap-2 font-mono text-sm tabular-nums">
        <span className="text-white/50">&nbsp;</span>
        <span className="text-white/50">Pre</span>
        <span className="text-white/50">Post</span>
        <span className="font-sans text-white/70">PO₂</span>
        <span>{n("pre_po2").toFixed(0)}</span>
        <span className={tone(n("post_po2") < 200, n("post_po2") < 100)}>{n("post_po2").toFixed(0)}</span>
        <span className="font-sans text-white/70">SO₂ %</span>
        <span>{(n("pre_so2") * 100).toFixed(0)}</span>
        <span>{(n("post_so2") * 100).toFixed(0)}</span>
        <span className="font-sans text-white/70">PCO₂</span>
        <span>{n("pre_pco2").toFixed(0)}</span>
        <span>{n("post_pco2").toFixed(0)}</span>
      </div>
      <p className="mt-2 text-sm">
        O₂ transfer <span className="font-mono">{n("o2_transfer_ml_min").toFixed(0)} mL/min</span> at {n("flow_lpm").toFixed(1)} L/min, sweep{" "}
        {n("sweep_lpm")} L/min, FdO₂ {(n("fdo2") * 100).toFixed(0)}%, ΔP{" "}
        <span className={tone(false, n("delta_p") > 50)}>{n("delta_p").toFixed(0)} mmHg</span>
      </p>
    </section>
  );
}

// ------------------------------------------------------------------ Tab 3
type Row = { key: string; label: string; unit: string; panel: LabPanel; digits: number; flag: (v: number) => "" | "amber" | "red" };
const ROWS: Row[] = [
  { key: "hgb", label: "Hemoglobin", unit: "g/dL", panel: "cbc", digits: 1, flag: (v) => (v < 7 ? "red" : v < 10 ? "amber" : "") },
  { key: "platelets", label: "Platelets", unit: "×10³/µL", panel: "cbc", digits: 0, flag: (v) => (v < 50 ? "red" : v < 100 ? "amber" : "") },
  { key: "act", label: "ACT", unit: "s", panel: "coags_act", digits: 0, flag: (v) => (v > 250 ? "red" : v < 160 || v > 220 ? "amber" : "") },
  { key: "aptt", label: "aPTT", unit: "s", panel: "coags_act", digits: 0, flag: (v) => (v > 100 ? "red" : v < 45 || v > 80 ? "amber" : "") },
  { key: "anti_xa", label: "Anti-Xa", unit: "IU/mL", panel: "coags_act", digits: 2, flag: (v) => (v > 1.0 ? "red" : v < 0.3 || v > 0.7 ? "amber" : "") },
  { key: "inr", label: "INR", unit: "", panel: "coags_act", digits: 1, flag: (v) => (v > 2.5 ? "red" : v > 1.5 ? "amber" : "") },
  { key: "fibrinogen", label: "Fibrinogen", unit: "mg/dL", panel: "coags_act", digits: 0, flag: (v) => (v < 100 ? "red" : v < 150 ? "amber" : "") },
  { key: "pfhb", label: "Plasma-free Hb", unit: "mg/dL", panel: "hemolysis_bmp", digits: 0, flag: (v) => (v > 40 ? "red" : v > 20 ? "amber" : "") },
  { key: "ldh", label: "LDH", unit: "U/L", panel: "hemolysis_bmp", digits: 0, flag: (v) => (v > 1000 ? "red" : v > 250 ? "amber" : "") },
  { key: "bilirubin", label: "Total bilirubin", unit: "mg/dL", panel: "hemolysis_bmp", digits: 1, flag: (v) => (v > 4 ? "red" : v > 1.2 ? "amber" : "") },
  { key: "k", label: "Potassium", unit: "mmol/L", panel: "hemolysis_bmp", digits: 1, flag: (v) => (v > 6 || v < 3 ? "red" : v > 5.0 || v < 3.5 ? "amber" : "") },
  { key: "creatinine", label: "Creatinine", unit: "mg/dL", panel: "hemolysis_bmp", digits: 2, flag: (v) => (v > 2 ? "red" : v > 1.2 ? "amber" : "") },
  { key: "ast", label: "AST", unit: "U/L", panel: "hemolysis_bmp", digits: 0, flag: (v) => (v > 1000 ? "red" : v > 40 ? "amber" : "") },
  { key: "alt", label: "ALT", unit: "U/L", panel: "hemolysis_bmp", digits: 0, flag: (v) => (v > 1000 ? "red" : v > 40 ? "amber" : "") },
  { key: "lactate", label: "Lactate", unit: "mmol/L", panel: "hemolysis_bmp", digits: 1, flag: (v) => (v > 4 ? "red" : v > 2 ? "amber" : "") },
];
const FLAG_CLASS = { "": "text-white", amber: "text-yellow-300 font-semibold", red: "text-red-400 font-bold" } as const;
const FLAG_MARK = { "": "", amber: " ↕", red: " !" } as const;

const PRODUCTS: { product: BloodProduct; label: string; note: string }[] = [
  { product: "prbc", label: "1 unit pRBC", note: "~+1 g/dL Hgb, raises CaO₂ / DO₂I" },
  { product: "platelets", label: "1 unit platelets", note: "~+30 ×10³/µL" },
  { product: "ffp", label: "1 unit FFP", note: "factors, fibrinogen" },
  { product: "cryo", label: "Cryo (1 pooled dose)", note: "~+30 mg/dL fibrinogen" },
];

function FlowsheetTab() {
  const labs = useSimStore((s) => s.labs);
  const transfuse = useSimStore((s) => s.transfuse);
  const { orderLab, connected } = useOrder();
  const [stat, setStat] = useState(false);
  const resulted = labs.filter((l) => l.status === "resulted" && ["cbc", "coags_act", "hemolysis_bmp"].includes(l.panel));
  const pending = labs.filter((l) => l.status === "pending");

  // Columns: Baseline (first result of each panel), T+05:00 (first result drawn at or after 5 min), Current (latest).
  const pick = (panel: LabPanel, which: "baseline" | "t5" | "current") => {
    const all = resulted.filter((l) => l.panel === panel).sort((a, b) => a.ordered_at_s - b.ordered_at_s);
    if (all.length === 0) return undefined;
    if (which === "baseline") return all[0];
    if (which === "current") return all[all.length - 1];
    const t0 = all[0].ordered_at_s;
    return all.find((l) => l.ordered_at_s >= t0 + 300);
  };
  const cell = (r: Row, which: "baseline" | "t5" | "current") => {
    const rep = pick(r.panel, which);
    const v = num(rep?.values?.[r.key]);
    if (v === null) return <td className="px-2 text-right text-white/30">—</td>;
    const f = r.flag(v);
    return (
      <td className={`px-2 text-right ${FLAG_CLASS[f]}`} title={rep ? `drawn ${mmss(rep.ordered_at_s)}` : undefined}>
        {v.toFixed(r.digits)}
        {FLAG_MARK[f]}
      </td>
    );
  };
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        {(
          [
            ["cbc", "CBC"],
            ["coags_act", "Coags + ACT"],
            ["hemolysis_bmp", "Haemolysis + chemistry"],
          ] as [LabPanel, string][]
        ).map(([p, label]) => (
          <button key={p} disabled={!connected} onClick={() => orderLab(p, stat)} className="rounded bg-sky-600 px-3 py-1.5 text-sm font-semibold hover:bg-sky-500 disabled:opacity-40">
            Send {label}
          </button>
        ))}
        <label className="ml-2 flex items-center gap-1.5 text-sm text-white/70">
          <input type="checkbox" checked={stat} onChange={(e) => setStat(e.target.checked)} /> Stat / point-of-care
        </label>
      </div>
      {pending.length > 0 && (
        <p className="text-xs text-white/55">Pending: {pending.map((p) => `${p.label} (back at ${mmss(p.result_at_s)})`).join(", ")}</p>
      )}
      <table className="w-full font-mono text-sm tabular-nums">
        <thead>
          <tr className="text-left text-[11px] uppercase tracking-wider text-white/50">
            <th className="py-1 pr-2 font-sans">Test</th>
            <th className="px-2 text-right">Baseline</th>
            <th className="px-2 text-right">T+05:00</th>
            <th className="px-2 text-right">Current</th>
            <th className="pl-2 font-sans">Unit</th>
          </tr>
        </thead>
        <tbody>
          {ROWS.map((r) => (
            <tr key={r.key} className="border-t border-white/5">
              <td className="py-1 pr-2 font-sans text-white/80">{r.label}</td>
              {cell(r, "baseline")}
              {cell(r, "t5")}
              {cell(r, "current")}
              <td className="pl-2 font-sans text-xs text-white/45">{r.unit}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-[11px] text-white/40">Red ! = critical, yellow ↕ = outside range (anti-Xa target 0.3-0.7 IU/mL; pfHb &gt; 40 mg/dL = haemolysis). T+05:00 = first draw at least 5 min after baseline.</p>
      <section aria-label="Blood products" className="space-y-2 rounded border border-white/10 p-3">
        <h3 className="text-sm font-semibold">Blood products</h3>
        <div className="grid gap-2 sm:grid-cols-2">
          {PRODUCTS.map((p) => (
            <button key={p.product} disabled={!connected} onClick={() => transfuse(p.product, 1)} className="rounded border border-red-400/40 bg-red-950/40 px-3 py-2 text-left hover:bg-red-900/50 disabled:opacity-40">
              <span className="block font-semibold">{p.label}</span>
              <span className="text-xs text-white/55">{p.note}</span>
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}
