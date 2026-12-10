"use client";

import { useState } from "react";
import ConsoleAlarmBanner from "@/components/consoles/ConsoleAlarmBanner";
import ConsoleReadout from "@/components/consoles/ConsoleReadout";
import type { CRRTStatus, CrrtAction, CrrtAnticoag, CrrtModality, CrrtSettings, RenalStatus } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

/**
 * Kidneys & CRRT: urine output / fluid balance with a loop-diuretic button, and a generic
 * continuous renal replacement therapy console (modality, blood flow, dialysate, replacement,
 * net ultrafiltration, anticoagulation, circuit pressures and alarms). It connects either to a
 * dialysis catheter or in line with the ECMO circuit. Settings are staged and applied with Confirm.
 */

const ALARM_TITLES: Record<string, string> = {
  "crrt.clotted": "Filter clotted",
  "crrt.air": "Air in return line",
  "crrt.access_low": "Access pressure low",
  "crrt.return_high": "Return pressure high",
  "crrt.ecmo_positive_access": "ECMO connection",
  "crrt.filter_clotting": "Filter clotting",
  "crrt.ff_high": "Filtration fraction high",
  "crrt.paused": "Therapy paused",
};

const MODALITIES: { id: CrrtModality; label: string; hint: string }[] = [
  { id: "CVVHDF", label: "CVVHDF", hint: "dialysate + replacement" },
  { id: "CVVHD", label: "CVVHD", hint: "dialysate only" },
  { id: "CVVH", label: "CVVH", hint: "replacement only" },
  { id: "SCUF", label: "SCUF", hint: "fluid removal only" },
];

const ANTICOAG: { id: CrrtAnticoag; label: string }[] = [
  { id: "systemic_heparin", label: "Systemic heparin" },
  { id: "regional_citrate", label: "Regional citrate" },
  { id: "none", label: "None" },
];

const STATE_TEXT: Record<CRRTStatus["state"], string> = {
  priming: "Priming / connecting",
  running: "Running",
  paused: "Paused",
  clotted: "Clotted",
  changing_filter: "Changing filter set",
  stopped: "Stopped",
};

type Draft = Required<CrrtSettings>;

const DEFAULTS: Draft = {
  modality: "CVVHDF",
  blood_flow_ml_min: 150,
  dialysate_ml_h: 1000,
  replacement_ml_h: 1000,
  replacement_site: "pre",
  net_uf_ml_h: 0,
  anticoagulation: "systemic_heparin",
};

function fromStatus(c: CRRTStatus): Draft {
  return {
    modality: c.modality,
    blood_flow_ml_min: c.blood_flow_set_ml_min,
    dialysate_ml_h: c.dialysate_ml_h,
    replacement_ml_h: c.replacement_ml_h,
    replacement_site: c.replacement_site,
    net_uf_ml_h: c.net_uf_ml_h,
    anticoagulation: c.anticoagulation,
  };
}

function Stepper({
  label,
  value,
  unit,
  step,
  min,
  max,
  changed,
  disabled,
  onChange,
}: {
  label: string;
  value: number;
  unit: string;
  step: number;
  min: number;
  max: number;
  changed: boolean;
  disabled?: boolean;
  onChange: (v: number) => void;
}) {
  const set = (v: number) => onChange(Math.min(max, Math.max(min, Math.round(v / step) * step)));
  return (
    <div className={`rounded-lg border px-2 py-1.5 ${disabled ? "opacity-35" : ""} ${changed ? "border-amber-400 bg-amber-400/10" : "border-white/15 bg-white/5"}`}>
      <div className="text-[10px] font-semibold uppercase tracking-wider text-white/55">{label}</div>
      <div className="flex items-center justify-between gap-1">
        <button disabled={disabled} aria-label={`${label} down`} onClick={() => set(value - step)} className="h-7 w-7 rounded bg-white/10 text-lg leading-none hover:bg-white/20">
          −
        </button>
        <span className="font-mono text-lg tabular-nums">{value}</span>
        <button disabled={disabled} aria-label={`${label} up`} onClick={() => set(value + step)} className="h-7 w-7 rounded bg-white/10 text-lg leading-none hover:bg-white/20">
          +
        </button>
      </div>
      <div className="text-center text-[10px] text-white/45">{unit}</div>
    </div>
  );
}

function Pills<T extends string>({ options, value, live, onChange }: { options: { id: T; label: string; hint?: string }[]; value: T; live?: T; onChange: (v: T) => void }) {
  return (
    <div className="flex flex-wrap gap-1">
      {options.map((o) => (
        <button
          key={o.id}
          title={o.hint}
          onClick={() => onChange(o.id)}
          className={`rounded px-2 py-1 text-xs font-semibold ${
            value === o.id ? (live !== undefined && live !== value ? "bg-amber-400 text-black" : "bg-teal-600 text-white") : "bg-white/10 text-white/70 hover:bg-white/20"
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Prescription editor, used both to start therapy and to change a running one. */
function Prescription({ live, weightKg, onSubmit, submitLabel, onCancel }: { live: Draft; weightKg: number; onSubmit: (d: Draft, diff: (keyof Draft)[]) => void; submitLabel: string; onCancel?: () => void }) {
  const connected = useSimStore((s) => s.status === "open");
  const [draft, setDraft] = useState<Draft>(live);
  const diff = (Object.keys(draft) as (keyof Draft)[]).filter((k) => draft[k] !== live[k]);
  const ch = (k: keyof Draft) => diff.includes(k);
  const upd = (k: keyof Draft) => (v: number | string) => setDraft((d) => ({ ...d, [k]: v }));
  const usesDialysate = draft.modality === "CVVHD" || draft.modality === "CVVHDF";
  const usesReplacement = draft.modality === "CVVH" || draft.modality === "CVVHDF";
  const effluent = (usesDialysate ? draft.dialysate_ml_h : 0) + (usesReplacement ? draft.replacement_ml_h : 0) + draft.net_uf_ml_h;
  const dose = effluent / weightKg;
  const setModality = (m: CrrtModality) => setDraft((d) => ({ ...d, modality: m }));
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="w-24 text-white/55">Modality</span>
        <Pills options={MODALITIES} value={draft.modality} live={live.modality} onChange={setModality} />
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="w-24 text-white/55">Anticoagulation</span>
        <Pills options={ANTICOAG} value={draft.anticoagulation} live={live.anticoagulation} onChange={(v) => upd("anticoagulation")(v)} />
      </div>
      <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-4">
        <Stepper label="Blood flow" value={draft.blood_flow_ml_min} unit="mL/min" step={10} min={50} max={300} changed={ch("blood_flow_ml_min")} onChange={upd("blood_flow_ml_min")} />
        <Stepper label="Dialysate" value={draft.dialysate_ml_h} unit="mL/h" step={100} min={0} max={4000} disabled={!usesDialysate} changed={ch("dialysate_ml_h")} onChange={upd("dialysate_ml_h")} />
        <div className="space-y-1">
          <Stepper label="Replacement" value={draft.replacement_ml_h} unit="mL/h" step={100} min={0} max={4000} disabled={!usesReplacement} changed={ch("replacement_ml_h")} onChange={upd("replacement_ml_h")} />
          {usesReplacement && (
            <Pills
              options={[
                { id: "pre" as const, label: "Pre-filter" },
                { id: "post" as const, label: "Post-filter" },
              ]}
              value={draft.replacement_site}
              live={live.replacement_site}
              onChange={(v) => upd("replacement_site")(v)}
            />
          )}
        </div>
        <Stepper label="Net UF (removal)" value={draft.net_uf_ml_h} unit="mL/h" step={25} min={0} max={500} changed={ch("net_uf_ml_h")} onChange={upd("net_uf_ml_h")} />
      </div>
      <div className="flex flex-wrap items-center gap-3 text-xs">
        <span className={`font-mono ${dose < 20 || dose > 35 ? "text-amber-300" : "text-white/70"}`}>
          Prescribed dose ≈ {Math.round(dose)} mL/kg/h
        </span>
        <span className="text-white/45">(effluent {Math.round(effluent)} mL/h · {weightKg} kg)</span>
        <div className="ml-auto flex gap-1.5">
          {onCancel && (
            <button onClick={onCancel} className="rounded border border-white/20 px-3 py-1 text-white/70 hover:bg-white/10">
              Cancel
            </button>
          )}
          {!onCancel && diff.length > 0 && (
            <button onClick={() => setDraft(live)} className="rounded border border-white/20 px-3 py-1 text-white/70 hover:bg-white/10">
              Reset
            </button>
          )}
          <button
            disabled={!connected || (!onCancel && diff.length === 0)}
            onClick={() => onSubmit(draft, diff)}
            className="rounded-lg bg-amber-400 px-3 py-1 font-bold text-black disabled:bg-white/10 disabled:text-white/40"
          >
            {submitLabel}
            {!onCancel && diff.length ? ` (${diff.length})` : ""}
          </button>
        </div>
      </div>
    </div>
  );
}

function UrineStrip({ renal }: { renal: RenalStatus }) {
  const send = useSimStore((s) => s.send);
  const connected = useSimStore((s) => s.status === "open");
  const low = renal.urine_ml_kg_h < 0.5;
  const giveLoop = (drug: "furosemide" | "bumetanide", dose: number) => {
    if (window.confirm(`Give ${drug} ${dose} mg IV?`)) send({ type: "administer_diuretic", drug, dose_mg: dose });
  };
  return (
    <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-4">
      <ConsoleReadout label="Urine output" value={String(Math.round(renal.urine_ml_h))} unit="mL/h" sub={`${renal.urine_ml_kg_h.toFixed(2)} mL/kg/h`} tone={low ? "text-amber-300" : "text-emerald-300"} />
      <ConsoleReadout label="Net balance" value={`${renal.net_balance_ml >= 0 ? "+" : "−"}${Math.abs(Math.round(renal.net_balance_ml))}`} unit="mL" sub={`in ${Math.round(renal.intake_ml)} · out ${Math.round(renal.output_ml)}`} />
      <ConsoleReadout label="Urine total" value={String(Math.round(renal.urine_total_ml))} unit="mL" sub={renal.crrt_uf_total_ml > 0 ? `CRRT UF ${Math.round(renal.crrt_uf_total_ml)} mL` : "since case start"} />
      <div className="flex flex-col justify-center gap-1 rounded border border-white/10 bg-black/40 p-1.5 text-xs">
        <span className="text-[10px] font-semibold uppercase tracking-wider text-white/50">Loop diuretic IV</span>
        <div className="flex flex-wrap gap-1">
          {[40, 80].map((d) => (
            <button key={d} disabled={!connected} onClick={() => giveLoop("furosemide", d)} className="rounded border border-white/20 px-2 py-0.5 hover:bg-white/10 disabled:opacity-40">
              Furosemide {d}
            </button>
          ))}
          <button disabled={!connected} onClick={() => giveLoop("bumetanide", 2)} className="rounded border border-white/20 px-2 py-0.5 hover:bg-white/10 disabled:opacity-40">
            Bumetanide 2
          </button>
        </div>
      </div>
    </div>
  );
}

function pressureTone(v: number, lo: number, hi: number) {
  return v < lo || v > hi ? "text-amber-300" : "text-white";
}

function RunningConsole({ c, weightKg }: { c: CRRTStatus; weightKg: number }) {
  const send = useSimStore((s) => s.send);
  const connected = useSimStore((s) => s.status === "open");
  const [editing, setEditing] = useState(false);
  const act = (action: CrrtAction, confirmText?: string) => {
    if (confirmText && !window.confirm(confirmText)) return;
    send({ type: "crrt_action", action });
  };
  const live = fromStatus(c);
  const stopped = c.state === "paused" || c.state === "clotted";
  const accessLo = c.access === "ecmo" ? -50 : -200;
  const clotPct = Math.round(c.clot * 100);
  return (
    <>
      <div className="grid grid-cols-3 gap-1.5 p-3 sm:grid-cols-6">
        <ConsoleReadout label="Blood flow" value={String(Math.round(c.blood_flow_ml_min))} unit="mL/min" size="text-xl" tone="text-red-300" />
        <ConsoleReadout label="Access" value={String(Math.round(c.p_access))} unit="mmHg" size="text-xl" tone={pressureTone(c.p_access, accessLo, 300)} />
        <ConsoleReadout label="Return" value={String(Math.round(c.p_return))} unit="mmHg" size="text-xl" tone={pressureTone(c.p_return, 0, 250)} />
        <ConsoleReadout label="Pre-filter" value={String(Math.round(c.p_prefilter))} unit="mmHg" size="text-xl" />
        <ConsoleReadout label="Effluent" value={String(Math.round(c.p_effluent))} unit="mmHg" size="text-xl" />
        <ConsoleReadout label="TMP" value={String(Math.round(c.tmp))} unit="mmHg" size="text-xl" tone={pressureTone(c.tmp, -999, 150)} sub={`ΔP filter ${Math.round(c.filter_drop)}`} />
        <ConsoleReadout label="Dose" value={c.dose_ml_kg_h.toFixed(0)} unit="mL/kg/h" size="text-xl" tone={c.dose_ml_kg_h < 20 || c.dose_ml_kg_h > 35 ? "text-amber-300" : "text-emerald-300"} sub={`effluent ${Math.round(c.effluent_ml_h)} mL/h`} />
        <ConsoleReadout label="Net UF" value={String(Math.round(c.net_uf_ml_h))} unit="mL/h" size="text-xl" tone="text-sky-300" sub={`removed ${Math.round(c.net_removed_ml)} mL`} />
        <ConsoleReadout label="FF" value={String(Math.round(c.filtration_fraction * 100))} unit="%" size="text-xl" tone={c.filtration_fraction > 0.25 ? "text-amber-300" : "text-white"} />
        <ConsoleReadout label="Clearance" value={c.clearance_ml_min.toFixed(0)} unit="mL/min" size="text-xl" />
        <ConsoleReadout label="Filter age" value={c.filter_hours.toFixed(1)} unit="h" size="text-xl" sub={clotPct > 0 ? `clot ${clotPct}%` : undefined} tone={clotPct > 40 ? "text-amber-300" : "text-white"} />
        <ConsoleReadout label="Lines" value={c.lines_reversed ? "Reversed" : "Normal"} size="text-base" sub={c.access === "ecmo" ? "via ECMO circuit" : "dialysis catheter"} />
      </div>
      <div className="flex flex-wrap gap-1.5 border-t border-white/10 px-3 py-2 text-xs">
        {c.state === "running" && (
          <button disabled={!connected} onClick={() => act("pause")} className="rounded border border-white/20 px-2 py-1 hover:bg-white/10 disabled:opacity-40">
            Pause
          </button>
        )}
        {c.state === "paused" && !c.air && (
          <button disabled={!connected} onClick={() => act("resume")} className="rounded border border-emerald-400/60 bg-emerald-900/50 px-2 py-1 font-semibold hover:bg-emerald-800/60 disabled:opacity-40">
            Resume
          </button>
        )}
        {c.air && (
          <button disabled={!connected} onClick={() => act("clear_air")} className="animate-pulse rounded border border-red-400 bg-red-700 px-2 py-1 font-bold text-white">
            Clear air
          </button>
        )}
        <button
          disabled={!connected || c.state === "changing_filter" || c.state === "priming"}
          onClick={() => act("change_filter", c.state === "clotted" ? "Change the clotted filter set? The circuit blood is lost and the new set is primed (about 1 min, pump off)." : "Return the blood and change the filter set (about 1 min, pump off)?")}
          className={`rounded border px-2 py-1 disabled:opacity-40 ${c.state === "clotted" || clotPct > 40 ? "border-amber-400 bg-amber-400/15 font-semibold" : "border-white/20 hover:bg-white/10"}`}
        >
          Change filter set
        </button>
        {c.access === "catheter" && (
          <>
            <button disabled={!connected} onClick={() => act("reverse_lines", "Reverse the access and return lines? Flow improves but recirculation lowers clearance.")} className="rounded border border-white/20 px-2 py-1 hover:bg-white/10 disabled:opacity-40">
              {c.lines_reversed ? "Un-reverse lines" : "Reverse lines"}
            </button>
            <button disabled={!connected} onClick={() => act("reposition_catheter")} className="rounded border border-white/20 px-2 py-1 hover:bg-white/10 disabled:opacity-40">
              Reposition catheter
            </button>
          </>
        )}
        <button onClick={() => setEditing((e) => !e)} className="rounded border border-teal-400/60 px-2 py-1 text-teal-100 hover:bg-teal-900/40">
          {editing ? "Hide prescription" : "Change prescription"}
        </button>
        <span className="ml-auto flex gap-1.5">
          <button
            disabled={!connected}
            onClick={() => act("stop_return_blood", "End therapy and return the circuit blood to the patient?")}
            className="rounded border border-white/20 px-2 py-1 text-white/80 hover:bg-white/10 disabled:opacity-40"
          >
            Stop & return blood
          </button>
          {stopped && (
            <button
              disabled={!connected}
              onClick={() => act("stop_no_return", "Disconnect WITHOUT returning the circuit blood (about 180 mL lost)?")}
              className="rounded border border-red-400/50 px-2 py-1 text-red-200 hover:bg-red-900/40 disabled:opacity-40"
            >
              Disconnect, no return
            </button>
          )}
        </span>
      </div>
      {editing && (
        <div className="border-t border-white/10 p-3">
          <Prescription
            key={JSON.stringify(live)}
            live={live}
            weightKg={weightKg}
            submitLabel="Confirm"
            onSubmit={(d, diff) => {
              const changes: CrrtSettings = {};
              for (const k of diff) (changes as Record<string, unknown>)[k] = d[k];
              send({ type: "set_crrt", ...changes });
            }}
          />
        </div>
      )}
    </>
  );
}

function StartCard({ weightKg, hasEcmo }: { weightKg: number; hasEcmo: boolean }) {
  const send = useSimStore((s) => s.send);
  const [open, setOpen] = useState(false);
  const [access, setAccess] = useState<"catheter" | "ecmo">(hasEcmo ? "ecmo" : "catheter");
  if (!open)
    return (
      <div className="flex flex-wrap items-center gap-3 px-3 py-2 text-sm">
        <span className="text-white/60">No renal replacement therapy running.</span>
        <button onClick={() => setOpen(true)} className="ml-auto rounded-lg border border-teal-400/60 bg-teal-950/60 px-3 py-1 font-semibold text-teal-100 hover:bg-teal-900/70">
          Start CRRT…
        </button>
      </div>
    );
  return (
    <div className="space-y-2 p-3">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="w-24 text-white/55">Access</span>
        <Pills
          options={[
            { id: "catheter" as const, label: "Dialysis catheter", hint: "new temporary dialysis catheter (IJ or femoral)" },
            ...(hasEcmo ? [{ id: "ecmo" as const, label: "In line with ECMO", hint: "access post-oxygenator, return pre-oxygenator" }] : []),
          ]}
          value={access}
          onChange={setAccess}
        />
        {access === "ecmo" && <span className="text-white/45">access after the oxygenator, return before it</span>}
      </div>
      <Prescription
        live={DEFAULTS}
        weightKg={weightKg}
        submitLabel="Prime & start"
        onCancel={() => setOpen(false)}
        onSubmit={(d) => {
          if (!window.confirm(`Start ${d.modality} via ${access === "ecmo" ? "the ECMO circuit" : "a dialysis catheter"}? The set primes for about 30 s.`)) return;
          send({ type: "start_crrt", access, ...d });
          setOpen(false);
        }}
      />
    </div>
  );
}

export default function CrrtConsole() {
  const renal = useSimStore((s) => s.readouts?.renal);
  const crrt = useSimStore((s) => s.readouts?.crrt);
  const hasEcmo = useSimStore((s) => !!s.readouts?.ecmo);
  if (!renal) return null;
  const weightKg = Math.round(renal.weight_kg ?? 80);
  const active = crrt && crrt.state !== "stopped";
  return (
    <section className="overflow-hidden rounded-lg border border-white/20 bg-zinc-950 text-white" aria-label="Kidneys and CRRT">
      <header className="flex flex-wrap items-baseline justify-between gap-2 px-3 py-2">
        <span className="text-lg font-semibold">Kidneys &amp; CRRT</span>
        {active ? (
          <span className="font-mono text-sm text-white/70">
            <span className={crrt.state === "running" ? "text-emerald-300" : "text-amber-300"}>{STATE_TEXT[crrt.state]}</span>
            {crrt.state_remaining_s != null && ` ${Math.ceil(crrt.state_remaining_s)} s`} · {crrt.modality} · {crrt.anticoagulation.replace("_", " ")}
          </span>
        ) : (
          <span className="text-sm text-white/50">Foley · hourly urine</span>
        )}
      </header>
      <div className="px-3 pb-3">
        <UrineStrip renal={renal} />
      </div>
      {active ? (
        <div className="border-t border-white/10">
          <ConsoleAlarmBanner source="crrt" titles={ALARM_TITLES} />
          <RunningConsole c={crrt} weightKg={weightKg} />
        </div>
      ) : (
        <div className="border-t border-white/10">
          <StartCard weightKg={weightKg} hasEcmo={hasEcmo} />
        </div>
      )}
    </section>
  );
}
