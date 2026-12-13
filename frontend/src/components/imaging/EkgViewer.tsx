"use client";

import { useEffect, useRef, useState } from "react";
import type { ECGStudy } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";
import { EKG_SPEED_MM_S, PAPER_MM, renderEkg } from "./ekgRender";

/**
 * 12-lead EKG viewer. Ordered here or by voice ("get a 12-lead"): the RN puts the electrodes on, the
 * cart records 10 s of the live patient and prints about 30 s after the order. The tracing is drawn
 * from what the engine recorded (rhythm, pacing, electrolytes, pressures, scenario infarct/BBB).
 * The cart interpretation is hidden until the reader asks for it, so the team reads the tracing first.
 * Calipers: drag across the paper to measure an interval (ms and rate).
 */
const tStamp = (t: number) => `T+${String(Math.floor(Math.max(0, t) / 60)).padStart(2, "0")}:${String(Math.floor(Math.max(0, t) % 60)).padStart(2, "0")}`;
const PX_PER_MM = 7;

type Patient = { id: string; age_years?: number; sex?: string };

function Paper({ study, showRead, zoom, patient }: { study: ECGStudy; showRead: boolean; zoom: boolean; patient: Patient }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [cal, setCal] = useState<{ x0: number; x1: number; y: number } | null>(null);
  const drag = useRef(false);
  useEffect(() => {
    const c = ref.current;
    const ctx = c?.getContext("2d");
    if (!c || !ctx) return;
    renderEkg(
      ctx,
      study,
      {
        patientId: patient.id,
        age: patient.age_years,
        sex: patient.sex,
        caseTime: tStamp(study.acquired_at_s ?? study.result_at_s),
        showInterpretation: showRead,
      },
      PX_PER_MM,
    );
  }, [study, showRead, patient]);
  const mmAt = (e: React.PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    return { x: ((e.clientX - r.left) / r.width) * PAPER_MM.w, y: ((e.clientY - r.top) / r.height) * PAPER_MM.h };
  };
  const ms = cal ? Math.round((Math.abs(cal.x1 - cal.x0) / EKG_SPEED_MM_S) * 1000) : 0;
  return (
    <div className={zoom ? "max-h-[78vh] max-w-full overflow-auto rounded" : "w-full"}>
      <div
        className="relative cursor-crosshair select-none shadow-[0_4px_30px_rgba(0,0,0,0.6)]"
        style={zoom ? { width: PAPER_MM.w * 6.5 } : { maxWidth: "min(100%, calc(72vh * 280 / 216))", margin: "0 auto" }}
        onPointerDown={(e) => {
          const p = mmAt(e);
          drag.current = true;
          e.currentTarget.setPointerCapture(e.pointerId);
          setCal({ x0: p.x, x1: p.x, y: p.y });
        }}
        onPointerMove={(e) => {
          if (!drag.current) return;
          const p = mmAt(e);
          setCal((c) => (c ? { ...c, x1: p.x } : c));
        }}
        onPointerUp={() => {
          drag.current = false;
        }}
        onDoubleClick={() => setCal(null)}
      >
        <canvas ref={ref} width={PAPER_MM.w * PX_PER_MM} height={PAPER_MM.h * PX_PER_MM} aria-label={`12-lead EKG ${study.id}`} className="block h-auto w-full" />
        {cal && Math.abs(cal.x1 - cal.x0) > 0.5 && (
          <svg viewBox={`0 0 ${PAPER_MM.w} ${PAPER_MM.h}`} className="pointer-events-none absolute inset-0 h-full w-full">
            {[cal.x0, cal.x1].map((x, i) => (
              <line key={i} x1={x} x2={x} y1={cal.y - 22} y2={cal.y + 22} stroke="#1d4ed8" strokeWidth={0.35} />
            ))}
            <line x1={cal.x0} x2={cal.x1} y1={cal.y - 18} y2={cal.y - 18} stroke="#1d4ed8" strokeWidth={0.3} />
            <rect x={Math.min(cal.x0, cal.x1)} y={cal.y - 26} width={36} height={6} rx={1} fill="rgba(29,78,216,0.9)" />
            <text x={Math.min(cal.x0, cal.x1) + 1.5} y={cal.y - 21.6} fontSize={3.6} fill="white">
              {ms} ms · {ms > 0 ? Math.round(60000 / ms) : 0}/min
            </text>
          </svg>
        )}
      </div>
    </div>
  );
}

export default function EkgViewer({ open, onClose, patient }: { open: boolean; onClose: () => void; patient: Patient }) {
  const studies = useSimStore((s) => s.ecg);
  const send = useSimStore((s) => s.send);
  const connected = useSimStore((s) => s.status === "open");
  const paused = useSimStore((s) => s.paused);
  const [selected, setSelected] = useState<number | null>(null);
  const [showRead, setShowRead] = useState(false);
  const [zoom, setZoom] = useState(false);
  if (!open) return null;
  const resulted = studies.filter((s) => s.resulted);
  const pending = studies.filter((s) => !s.resulted);
  const current = resulted.find((s) => s.id === selected) ?? resulted[0];
  return (
    <aside role="dialog" aria-label="12-lead EKG" className="fixed inset-0 z-[60] flex flex-col bg-zinc-950/95 text-white backdrop-blur">
      <header className="flex flex-wrap items-center gap-3 border-b border-white/10 px-5 py-3">
        <div className="mr-auto">
          <h2 className="text-lg font-semibold">12-lead EKG</h2>
          <p className="text-xs text-white/50">
            Leads on and a 10 s recording of the patient as they are now; printed about 30 seconds after the order.
            {pending.length > 0 && <span className="ml-1 text-amber-300">Recording…</span>}
          </p>
        </div>
        <button
          disabled={!connected || paused}
          onClick={() => send({ type: "order_ecg" })}
          className="rounded-lg border border-rose-300/60 bg-rose-950/60 px-4 py-2 font-semibold text-rose-100 hover:bg-rose-900/70 disabled:opacity-40"
        >
          Get a 12-lead
        </button>
        <button onClick={onClose} className="rounded px-3 py-2 text-sm text-white/70 hover:bg-white/10" aria-label="Close EKG">
          Close ✕
        </button>
      </header>
      <div className="grid min-h-0 flex-1 gap-4 p-4 lg:grid-cols-[170px_minmax(0,1fr)_330px]">
        <nav aria-label="Tracings" className="space-y-1 overflow-y-auto">
          {studies.length === 0 && <p className="text-sm text-white/50">No EKGs yet.</p>}
          {studies.map((s) => (
            <button
              key={s.id}
              disabled={!s.resulted}
              onClick={() => setSelected(s.id)}
              className={`w-full rounded border px-3 py-2 text-left text-sm ${current?.id === s.id ? "border-rose-300 bg-rose-950/40" : "border-white/15 hover:bg-white/5"} disabled:opacity-50`}
            >
              <div className="font-semibold">EKG #{s.id}</div>
              <div className="font-mono text-xs text-white/60">{tStamp(s.acquired_at_s ?? s.ordered_at_s)}</div>
              {s.resulted && s.measurements && <div className="text-xs text-white/50">rate {s.measurements.vent_rate}</div>}
              {!s.resulted && <div className="text-xs text-amber-300">recording, ready {tStamp(s.result_at_s)}</div>}
            </button>
          ))}
        </nav>
        <div className="flex min-h-0 flex-col items-center justify-center gap-2">
          {current ? (
            <>
              <Paper study={current} showRead={showRead} zoom={zoom} patient={patient} />
              <div className="flex flex-wrap items-center gap-3 text-xs text-white/60">
                <button onClick={() => setZoom((z) => !z)} aria-pressed={zoom} className="rounded border border-white/25 px-2 py-1 hover:bg-white/10">
                  {zoom ? "Fit to screen" : "Zoom"}
                </button>
                <span>Drag across the paper for calipers · double-click to clear</span>
              </div>
            </>
          ) : (
            <p className="text-white/50">{pending.length ? "Recording the 12-lead…" : "Get a 12-lead to see the tracing."}</p>
          )}
        </div>
        <section aria-label="EKG read" className="overflow-y-auto rounded-lg border border-white/10 bg-zinc-900 p-4 text-sm">
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-white/50">Cart interpretation</h3>
          {current ? (
            showRead ? (
              <>
                <ul className="list-disc space-y-1.5 pl-4 text-white/85">
                  {(current.impression ?? []).map((l) => (
                    <li key={l}>{l}</li>
                  ))}
                </ul>
                <button onClick={() => setShowRead(false)} className="mt-4 rounded border border-white/25 px-3 py-1.5 text-xs hover:bg-white/10">
                  Hide interpretation
                </button>
              </>
            ) : (
              <>
                <p className="text-white/60">Read the tracing first: rate, rhythm, axis, intervals, ST segments, T waves. Use the calipers.</p>
                <button onClick={() => setShowRead(true)} className="mt-3 rounded-lg border border-rose-300/50 bg-rose-950/40 px-3 py-1.5 font-semibold text-rose-100 hover:bg-rose-900/50">
                  Show interpretation
                </button>
              </>
            )
          ) : (
            <p className="text-white/50">No tracing selected.</p>
          )}
          <p className="mt-4 text-[11px] text-white/40">
            Generated from the simulated patient (live rhythm, pacing, potassium, pericardial and pulmonary pressures, plus the case&apos;s infarct or conduction background). Training tracing, not a diagnostic recording.
          </p>
        </section>
      </div>
    </aside>
  );
}
