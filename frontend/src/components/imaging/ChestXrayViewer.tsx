"use client";

import { useEffect, useRef, useState } from "react";
import type { CXRStudy } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";
import { FILM_H, FILM_W, renderChestXray } from "./chestXrayRender";

/**
 * Portable chest X-ray viewer (PACS-style). Films are ordered here or by voice ("get a chest X-ray"),
 * shot at once and resulted about a minute later. Each film is drawn from the findings the engine
 * captured when it was shot: heart size, oedema, ARDS, effusions and every line and device position.
 */
const tStamp = (t: number) => `T+${String(Math.floor(Math.max(0, t) / 60)).padStart(2, "0")}:${String(Math.floor(Math.max(0, t) % 60)).padStart(2, "0")}`;

function Film({ study, window: w, invert }: { study: CXRStudy; window: { brightness: number; contrast: number }; invert: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current;
    if (!c || !study.findings) return;
    const ctx = c.getContext("2d");
    if (ctx) renderChestXray(ctx, study.findings, study.id, { label: `CXR #${study.id}  ${tStamp(study.ordered_at_s)}` });
  }, [study]);
  return (
    <canvas
      ref={ref}
      width={FILM_W}
      height={FILM_H}
      aria-label={`Chest X-ray ${study.id}`}
      className="h-auto max-h-[72vh] w-auto max-w-full bg-black"
      style={{ filter: `brightness(${w.brightness}) contrast(${w.contrast})${invert ? " invert(1)" : ""}` }}
    />
  );
}

export default function ChestXrayViewer({ open, onClose }: { open: boolean; onClose: () => void }) {
  const studies = useSimStore((s) => s.cxr);
  const send = useSimStore((s) => s.send);
  const connected = useSimStore((s) => s.status === "open");
  const paused = useSimStore((s) => s.paused);
  const [selected, setSelected] = useState<number | null>(null);
  const [win, setWin] = useState({ brightness: 1, contrast: 1 });
  const [invert, setInvert] = useState(false);
  if (!open) return null;
  const resulted = studies.filter((s) => s.resulted);
  const pending = studies.filter((s) => !s.resulted);
  const current = resulted.find((s) => s.id === selected) ?? resulted[0];
  return (
    <aside role="dialog" aria-label="Chest X-ray" className="fixed inset-0 z-[60] flex flex-col bg-black/95 text-white backdrop-blur">
      <header className="flex flex-wrap items-center gap-3 border-b border-white/10 px-5 py-3">
        <div className="mr-auto">
          <h2 className="text-lg font-semibold">Chest X-ray</h2>
          <p className="text-xs text-white/50">
            Portable AP film. Shot when ordered, on screen about a minute later.
            {pending.length > 0 && <span className="ml-1 text-amber-300">{pending.length} film{pending.length > 1 ? "s" : ""} processing…</span>}
          </p>
        </div>
        <button
          disabled={!connected || paused}
          onClick={() => send({ type: "order_cxr" })}
          className="rounded-lg border border-sky-400/60 bg-sky-950/60 px-4 py-2 font-semibold text-sky-100 hover:bg-sky-900/70 disabled:opacity-40"
        >
          Order portable CXR
        </button>
        <button onClick={onClose} className="rounded px-3 py-2 text-sm text-white/70 hover:bg-white/10" aria-label="Close chest X-ray">
          Close ✕
        </button>
      </header>
      <div className="grid min-h-0 flex-1 gap-4 p-4 lg:grid-cols-[180px_minmax(0,1fr)_360px]">
        <nav aria-label="Films" className="space-y-1 overflow-y-auto">
          {studies.length === 0 && <p className="text-sm text-white/50">No films yet.</p>}
          {studies.map((s) => (
            <button
              key={s.id}
              disabled={!s.resulted}
              onClick={() => setSelected(s.id)}
              className={`w-full rounded border px-3 py-2 text-left text-sm ${current?.id === s.id ? "border-sky-400 bg-sky-950/50" : "border-white/15 hover:bg-white/5"} disabled:opacity-50`}
            >
              <div className="font-semibold">CXR #{s.id}</div>
              <div className="font-mono text-xs text-white/60">{tStamp(s.ordered_at_s)}</div>
              {!s.resulted && <div className="text-xs text-amber-300">processing, ready {tStamp(s.result_at_s)}</div>}
            </button>
          ))}
        </nav>
        <div className="flex min-h-0 flex-col items-center justify-center gap-2">
          {current ? (
            <>
              <Film study={current} window={win} invert={invert} />
              <div className="flex flex-wrap items-center gap-4 text-xs text-white/70">
                <label className="flex items-center gap-2">
                  Brightness
                  <input type="range" min={0.6} max={1.6} step={0.05} value={win.brightness} onChange={(e) => setWin((w) => ({ ...w, brightness: +e.target.value }))} />
                </label>
                <label className="flex items-center gap-2">
                  Contrast
                  <input type="range" min={0.6} max={2} step={0.05} value={win.contrast} onChange={(e) => setWin((w) => ({ ...w, contrast: +e.target.value }))} />
                </label>
                <button onClick={() => setInvert((v) => !v)} aria-pressed={invert} className="rounded border border-white/25 px-2 py-1 hover:bg-white/10">
                  Invert
                </button>
                <button onClick={() => setWin({ brightness: 1, contrast: 1 })} className="rounded border border-white/25 px-2 py-1 hover:bg-white/10">
                  Reset
                </button>
              </div>
            </>
          ) : (
            <p className="text-white/50">{pending.length ? "Film processing…" : "Order a portable chest X-ray to see the film."}</p>
          )}
        </div>
        <section aria-label="Radiology read" className="overflow-y-auto rounded-lg border border-white/10 bg-zinc-950 p-4 text-sm">
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-white/50">Preliminary read</h3>
          {current?.findings ? (
            <>
              <ul className="list-disc space-y-1.5 pl-4 text-white/85">
                {current.findings.impression.filter((l) => !l.startsWith("Lines and devices")).map((l) => (
                  <li key={l}>{l}</li>
                ))}
              </ul>
              <h3 className="mb-2 mt-4 text-xs font-semibold uppercase tracking-wider text-white/50">Lines, tubes and devices</h3>
              <ul className="space-y-1.5">
                {current.findings.devices.map((d, i) => (
                  <li key={`${d.kind}-${i}`} className={d.ok ? "text-white/80" : "font-semibold text-amber-300"}>
                    {d.ok ? "✓" : "⚠"} {d.label}
                    {d.tip && <span className="text-white/55">: {d.tip}</span>}
                  </li>
                ))}
              </ul>
              <p className="mt-4 text-[11px] text-white/40">
                Generated film for training, drawn from the simulated patient. Compare films over time; the read is a preliminary bedside read, not a radiology report.
              </p>
            </>
          ) : (
            <p className="text-white/50">No film selected.</p>
          )}
        </section>
      </div>
    </aside>
  );
}
