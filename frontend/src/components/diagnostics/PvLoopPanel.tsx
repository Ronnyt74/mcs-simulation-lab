"use client";

import { useEffect, useRef, useState } from "react";
import { useShallow } from "zustand/react/shallow";

import type { PVLoop } from "@/lib/telemetry";
import { COLORS, loopOf, render, type Chamber } from "@/components/diagnostics/pvLoopRender";
import { useSimStore } from "@/store/useSimStore";

/**
 * Pressure-volume loop panel (teaching view).
 *
 * The loop is the engine's own LV (or RV) pressure and volume for the last completed beat, drawn
 * on a canvas against:
 *
 * * the ESPVR (slope Ees = contractility) and the EDPVR (passive filling curve) of that ventricle
 *   right now, both lifted by pericardial + intrathoracic pressure;
 * * the Ea line (effective arterial elastance = afterload), from end-diastolic volume to the
 *   end-systolic point;
 * * ghost loops: the patient at case start, a normal adult heart, and any loop the learner pins.
 *
 * Reading it is the point, so the four phases are labelled and the numbers that a trainee is
 * expected to quote (EDV/EDP, ESV/ESP, SV, Ees, Ea, Ea/Ees, stroke work, PVA) sit beside the chart
 * with their normal ranges.
 */

function Legend({ show, pinnedLabel }: { show: { start: boolean; normal: boolean }; pinnedLabel: string | null }) {
  const items = [
    { c: COLORS.now, t: "Now" },
    ...(show.start ? [{ c: COLORS.start, t: "Case start" }] : []),
    ...(show.normal ? [{ c: COLORS.normal, t: "Normal heart" }] : []),
    ...(pinnedLabel ? [{ c: COLORS.pinned, t: pinnedLabel }] : []),
    { c: COLORS.espvr, t: "ESPVR (contractility)" },
    { c: COLORS.edpvr, t: "EDPVR (filling)" },
    { c: COLORS.ea, t: "Ea (afterload)" },
  ];
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-white/60">
      {items.map((i) => (
        <li key={i.t} className="flex items-center gap-1.5">
          <span className="inline-block h-0.5 w-4 rounded" style={{ background: i.c }} />
          {i.t}
        </li>
      ))}
    </ul>
  );
}

function num(v: number | null | undefined, digits = 1, suffix = ""): string {
  return v === null || v === undefined ? "—" : `${v.toFixed(digits)}${suffix}`;
}

function Numbers({ loop, start, chamber }: { loop: PVLoop | null; start: PVLoop | null; chamber: Chamber }) {
  if (!loop) return null;
  const delta = (now: number | null, was: number | null | undefined, digits = 0) => {
    if (now === null || was === null || was === undefined) return null;
    const d = now - was;
    if (Math.abs(d) < (digits === 0 ? 1 : 0.05)) return null;
    return `${d > 0 ? "+" : ""}${d.toFixed(digits)} vs start`;
  };
  const rows: { label: string; value: string; hint?: string; sub?: string | null }[] = [
    { label: "End-diastolic volume / pressure", value: `${num(loop.edv, 0)} mL · ${num(loop.edp, 0)} mmHg`,
      hint: chamber === "lv" ? "Preload. EDP tracks the wedge." : "RV preload; EDP tracks the CVP.",
      sub: delta(loop.edv, start?.edv) },
    { label: "End-systolic volume / pressure", value: `${num(loop.esv, 0)} mL · ${num(loop.esp, 0)} mmHg`,
      hint: "Where the loop meets the ESPVR.", sub: delta(loop.esv, start?.esv) },
    { label: "Stroke volume (loop width)", value: `${num(loop.stroke_volume, 0)} mL`,
      hint: "Everything leaving the chamber: valve plus any pump.", sub: delta(loop.stroke_volume, start?.stroke_volume) },
    { label: "Ees (contractility)", value: num(loop.ees, 2, " mmHg/mL"), hint: "ESPVR slope; load-independent." },
    { label: "Ea (afterload)", value: num(loop.ea, 2, " mmHg/mL"), hint: "ESP / SV: what the ventricle ejects against." },
    { label: "Ea / Ees (coupling)", value: num(loop.coupling, 2),
      hint: "Normal ~0.6-1.0; above ~1.5 the ventricle is uncoupled from its load." },
    { label: "Stroke work (loop area)", value: num(loop.stroke_work_j, 2, " J"), sub: delta(loop.stroke_work_j, start?.stroke_work_j, 2) },
    { label: "PVA (oxygen demand)", value: `${loop.pva_mmhg_ml} mmHg·mL`,
      hint: "Stroke work + potential energy; tracks myocardial O₂ consumption.", sub: delta(loop.pva_mmhg_ml, start?.pva_mmhg_ml) },
    { label: "Ejection fraction", value: `${Math.round(loop.ejection_fraction * 100)} %` },
    ...(loop.p_ext > 1
      ? [{ label: "External pressure", value: num(loop.p_ext, 0, " mmHg"), hint: "Pericardial + intrathoracic: both relations are lifted by it." }]
      : []),
  ];
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-2 sm:grid-cols-2">
      {rows.map((r) => (
        <div key={r.label} className="border-b border-white/10 pb-1.5">
          <dt className="text-[11px] uppercase tracking-wide text-white/45">{r.label}</dt>
          <dd className="font-mono text-sm tabular-nums text-white">
            {r.value}
            {r.sub && <span className="ml-2 font-sans text-[11px] text-amber-200/80">{r.sub}</span>}
          </dd>
          {r.hint && <p className="text-[11px] text-white/40">{r.hint}</p>}
        </div>
      ))}
    </dl>
  );
}

/** One-line reading of the loop, so a trainee has something to check their own reading against. */
export function interpret(loop: PVLoop | null, chamber: Chamber): string[] {
  if (!loop) return [];
  const out: string[] = [];
  if (!loop.valve_opened) {
    out.push(
      chamber === "lv"
        ? "The loop has no ejection phase: the aortic valve is not opening. Everything leaving the chamber is going through a pump, and the LV is distending."
        : "The pulmonic valve is not opening this beat: the RV is not ejecting.",
    );
  }
  if (loop.coupling !== null && loop.coupling > 1.5) {
    out.push(`Ea/Ees ${loop.coupling.toFixed(2)}: the ventricle is uncoupled from its load, so stroke volume is afterload-sensitive.`);
  } else if (loop.coupling !== null && loop.coupling < 0.55) {
    out.push(`Ea/Ees ${loop.coupling.toFixed(2)}: contractility is high relative to the load (efficient, often underfilled).`);
  }
  if (chamber === "lv" && loop.edp > 20) out.push(`End-diastolic pressure ${loop.edp.toFixed(0)} mmHg: a high filling pressure, and the wedge will follow it.`);
  if (chamber === "rv" && loop.edp > 12) out.push(`RV end-diastolic pressure ${loop.edp.toFixed(0)} mmHg: a loaded, poorly compliant right ventricle.`);
  if (loop.ea !== null && loop.ea > 3) out.push(`Ea ${loop.ea.toFixed(1)} mmHg/mL: the ventricle is ejecting against a very high effective afterload.`);
  if (loop.p_ext > 10) out.push(`External pressure ${loop.p_ext.toFixed(0)} mmHg lifts both relations: filling is limited from outside the heart.`);
  return out;
}

export default function PvLoopPanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { pvLoop, pinned, pinPvLoop, clearPvPin, caseTimeS } = useSimStore(
    useShallow((s) => ({
      pvLoop: s.pvLoop,
      pinned: s.pvPinned,
      pinPvLoop: s.pinPvLoop,
      clearPvPin: s.clearPvPin,
      caseTimeS: s.caseTimeS,
    })),
  );
  const [chamber, setChamber] = useState<Chamber>("lv");
  const [show, setShow] = useState({ start: true, normal: true, relations: true, phases: true, events: true });
  const canvas = useRef<HTMLCanvasElement>(null);

  const now = loopOf(pvLoop, chamber);
  const start = loopOf(pvLoop?.case_start?.lv ? { ...pvLoop, lv: pvLoop.case_start.lv, rv: pvLoop.case_start.rv ?? null } : null, chamber);
  const normal = loopOf(pvLoop?.normal?.lv ? { ...pvLoop, lv: pvLoop.normal.lv, rv: pvLoop.normal.rv ?? null } : null, chamber);
  const pinnedLoop = loopOf(pinned?.loops ?? null, chamber);

  useEffect(() => {
    if (!open || !canvas.current) return;
    render(canvas.current, chamber, now, start, normal, pinnedLoop, show);
  }, [open, chamber, now, start, normal, pinnedLoop, show]);

  useEffect(() => {
    if (!open) return;
    const onResize = () => canvas.current && render(canvas.current, chamber, now, start, normal, pinnedLoop, show);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [open, chamber, now, start, normal, pinnedLoop, show]);

  if (!open) return null;
  const mmss = `${Math.floor(caseTimeS / 60)}:${String(Math.floor(caseTimeS % 60)).padStart(2, "0")}`;
  const readings = interpret(now, chamber);
  const toggle = (k: keyof typeof show, label: string) => (
    <label key={k} className="flex items-center gap-1.5 text-xs text-white/70">
      <input type="checkbox" checked={show[k]} onChange={(e) => setShow((s) => ({ ...s, [k]: e.target.checked }))} className="accent-sky-400" />
      {label}
    </label>
  );

  return (
    <aside
      role="dialog"
      aria-label="Pressure-volume loops"
      className="fixed inset-y-0 right-[var(--comms-w)] z-[60] flex w-[calc(100%-var(--comms-w))] max-w-[820px] flex-col border-l border-white/15 bg-zinc-950/98 text-white shadow-2xl backdrop-blur"
    >
      <header className="flex items-center justify-between border-b border-white/10 px-5 py-3">
        <div>
          <h2 className="text-lg font-semibold">Pressure-volume loops</h2>
          <p className="text-xs text-white/50">The last completed beat, from the same engine that drives the monitor. Ghost loops are fixed references.</p>
        </div>
        <button onClick={onClose} className="rounded px-3 py-1 text-sm text-white/70 hover:bg-white/10" aria-label="Close pressure-volume loops">
          Close ✕
        </button>
      </header>
      <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
        <div className="flex flex-wrap items-center gap-3">
          <div role="group" aria-label="Ventricle" className="flex overflow-hidden rounded-lg border border-white/20">
            {(["lv", "rv"] as Chamber[]).map((c) => (
              <button
                key={c}
                onClick={() => setChamber(c)}
                aria-pressed={chamber === c}
                className={`px-4 py-1.5 text-sm font-semibold ${chamber === c ? "bg-sky-600 text-white" : "text-white/70 hover:bg-white/10"}`}
              >
                {c === "lv" ? "Left ventricle" : "Right ventricle"}
              </button>
            ))}
          </div>
          {toggle("start", "Case start")}
          {toggle("normal", "Normal heart")}
          {toggle("relations", "ESPVR / EDPVR / Ea")}
          {toggle("phases", "Phase labels")}
          {toggle("events", "Valve events")}
          <div className="ml-auto flex items-center gap-2">
            <button
              onClick={() => pinPvLoop(`Pinned ${mmss}`)}
              disabled={!pvLoop}
              className="rounded border border-violet-300/50 bg-violet-950/50 px-3 py-1.5 text-xs font-semibold text-violet-100 hover:bg-violet-900/60 disabled:opacity-40"
            >
              Pin this loop
            </button>
            {pinned && (
              <button onClick={clearPvPin} className="rounded border border-white/20 px-3 py-1.5 text-xs text-white/70 hover:bg-white/10">
                Clear pin
              </button>
            )}
          </div>
        </div>
        <div className="rounded-xl border border-white/15 bg-black/40 p-2">
          <canvas ref={canvas} className="h-[360px] w-full" aria-label={`${chamber === "lv" ? "Left" : "Right"} ventricular pressure-volume loop`} />
        </div>
        <Legend show={show} pinnedLabel={pinned?.label ?? null} />
        {readings.length > 0 && (
          <section aria-label="Reading the loop" className="space-y-1 rounded-lg border border-amber-300/30 bg-amber-950/20 px-3 py-2">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-amber-200/80">Reading this loop</h3>
            {readings.map((r) => (
              <p key={r} className="text-sm text-amber-50/90">
                {r}
              </p>
            ))}
          </section>
        )}
        <Numbers loop={now} start={start} chamber={chamber} />
        <details className="rounded-lg border border-white/10 bg-white/[0.03] px-3 py-2 text-sm text-white/70">
          <summary className="cursor-pointer text-sm font-semibold text-white/85">How each device moves the loop</summary>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-[13px]">
            <li>
              <strong>VA-ECMO:</strong> retrograde arterial flow raises Ea. The loop moves right and up and narrows; end-diastolic
              pressure climbs the EDPVR and the aortic valve may stop opening altogether.
            </li>
            <li>
              <strong>Transvalvular microaxial pump:</strong> blood leaves the LV continuously, so there is no isovolumic phase. The loop
              becomes triangular, moves left and PVA (oxygen demand) falls.
            </li>
            <li>
              <strong>VA-ECMO + microaxial pump:</strong> ECMO holds the arterial pressure, the pump holds the LV down: a small
              triangular loop at a low end-diastolic pressure.
            </li>
            <li>
              <strong>Balloon pump:</strong> lowers end-systolic pressure (afterload) and raises diastolic coronary pressure, so the loop
              widens a little and shifts left; the effect is small compared with a pump.
            </li>
            <li>
              <strong>Durable LVAD:</strong> a continuous drain on a dilated LV: a small, left-shifted, often triangular loop with a low
              end-diastolic pressure.
            </li>
            <li>
              <strong>LA-FA VAD / surgical vent:</strong> blood is removed upstream of the ventricle, so the loop shrinks mainly by losing
              preload (left shift with a lower EDP).
            </li>
            <li>
              <strong>RV loop:</strong> low-pressure and more triangular than the LV even when normal; on VA-ECMO it shrinks as the right
              heart is bypassed, and in RV failure it moves right with a rising end-diastolic pressure.
            </li>
          </ul>
        </details>
      </div>
    </aside>
  );
}
