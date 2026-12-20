"use client";

import { useEffect, useRef, useState } from "react";

import type { PVSnapshot } from "@/lib/debrief";
import { COLORS, render, type Chamber } from "@/components/diagnostics/pvLoopRender";

/**
 * Debrief: the pressure-volume loops the engine recorded at case start, one minute after each
 * device / drug / volume change, and at the end of the drill. Each loop is drawn against the
 * case-start ghost, so the team can see what their own actions did to the ventricle.
 */
function SnapshotChart({ snap, start, chamber }: { snap: PVSnapshot; start: PVSnapshot | null; chamber: Chamber }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const loop = chamber === "lv" ? snap.lv : snap.rv;
  const ghost = start ? (chamber === "lv" ? start.lv : start.rv) : null;
  useEffect(() => {
    if (ref.current) {
      render(ref.current, chamber, loop, snap === start ? null : ghost, null, null,
             { start: snap !== start, normal: false, relations: true, phases: false, events: false });
    }
  }, [loop, ghost, chamber, snap, start]);
  return (
    <figure className="min-w-0 rounded-lg border border-white/10 bg-black/40 p-2">
      <canvas ref={ref} className="h-[200px] w-full" aria-label={`PV loop: ${snap.label}`} />
      <figcaption className="mt-1 px-1 text-xs">
        <span className="font-mono text-white/55">{snap.t}</span>{" "}
        <span className="font-semibold text-white/90">{snap.label}</span>
        {loop && (
          <span className="block text-[11px] text-white/55">
            EDV {loop.edv.toFixed(0)} mL · EDP {loop.edp.toFixed(0)} mmHg · SV {loop.stroke_volume.toFixed(0)} mL ·{" "}
            Ea {loop.ea === null ? "—" : loop.ea.toFixed(1)} · PVA {loop.pva_mmhg_ml}
            {!loop.valve_opened && <span className="text-red-300"> · valve not opening</span>}
          </span>
        )}
      </figcaption>
    </figure>
  );
}

export default function PvLoopStrip({ snapshots }: { snapshots: PVSnapshot[] }) {
  const [chamber, setChamber] = useState<Chamber>("lv");
  const start = snapshots.find((s) => s.kind === "start") ?? null;
  const shown = snapshots.filter((s) => (chamber === "lv" ? s.lv : s.rv));
  if (shown.length === 0) return null;
  return (
    <div className="space-y-2">
      <div className="no-print flex items-center gap-3">
        <div role="group" aria-label="Ventricle" className="flex overflow-hidden rounded-lg border border-white/20">
          {(["lv", "rv"] as Chamber[]).map((c) => (
            <button
              key={c}
              onClick={() => setChamber(c)}
              aria-pressed={chamber === c}
              className={`px-3 py-1 text-xs font-semibold ${chamber === c ? "bg-sky-600 text-white" : "text-white/70 hover:bg-white/10"}`}
            >
              {c === "lv" ? "LV" : "RV"}
            </button>
          ))}
        </div>
        <p className="text-xs text-white/50">
          Each loop is one minute after the change named under it; the dashed amber loop is the ventricle at case start.
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {shown.map((s) => (
          <SnapshotChart key={`${s.t_s}-${s.label}`} snap={s} start={start} chamber={chamber} />
        ))}
      </div>
      <p className="text-[11px] text-white/40">
        Lines: <span style={{ color: COLORS.espvr }}>ESPVR</span> (contractility), <span style={{ color: COLORS.edpvr }}>EDPVR</span>{" "}
        (filling), <span style={{ color: COLORS.ea }}>Ea</span> (afterload).
      </p>
    </div>
  );
}
