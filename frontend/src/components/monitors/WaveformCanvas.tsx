"use client";

import { useEffect, useRef } from "react";
import { waveforms, type Channel } from "@/lib/waveformBuffer";
import { useSimStore } from "@/store/useSimStore";

const SCREEN_SECONDS = 8; // sweep width
const ERASE_SECONDS = 0.25; // erase-bar ahead of the trace
const LATENCY_SECONDS = 0.2; // playback delay that absorbs network jitter

interface Trace {
  channel: Channel;
  label: string;
  color: string;
  unit: string;
  /** Candidate [min, max] ranges; the monitor picks the smallest that fits the current numbers. */
  ranges: [number, number][];
  pick: () => number; // value that must fit (e.g. systolic pressure)
}

export const TRACE_COLORS = {
  ecg: "#22ff55",
  abp: "#ff3b3b",
  pap: "#ffe23b",
  cvp: "#3b9bff",
  spo2: "#22e5ff",
} as const;

const TRACES: Trace[] = [
  {
    channel: "ecg",
    label: "II",
    color: TRACE_COLORS.ecg,
    unit: "mV",
    // precordial leads and aVR have deep negative deflections: give them a symmetric scale
    ranges: [[-0.6, 1.4], [-1.9, 1.9]],
    pick: () => {
      const lead = useSimStore.getState().readouts?.ecg_lead ?? "II";
      return lead.startsWith("V") || lead === "aVR" ? 1.9 : 0;
    },
  },
  {
    channel: "abp",
    label: "ABP",
    color: TRACE_COLORS.abp,
    unit: "mmHg",
    ranges: [[0, 100], [0, 150], [0, 200], [0, 250]],
    pick: () => useSimStore.getState().readouts?.vitals?.systolic_bp ?? 0,
  },
  {
    channel: "pap",
    label: "PAP",
    color: TRACE_COLORS.pap,
    unit: "mmHg",
    ranges: [[0, 40], [0, 60], [0, 80], [0, 120]],
    pick: () => useSimStore.getState().readouts?.vitals?.pa_systolic ?? 0,
  },
  {
    channel: "cvp",
    label: "CVP",
    color: TRACE_COLORS.cvp,
    unit: "mmHg",
    ranges: [[0, 20], [0, 40], [0, 60]],
    pick: () => useSimStore.getState().readouts?.vitals?.cvp ?? 0,
  },
];

function chooseRange(t: Trace): [number, number] {
  const v = t.pick();
  return t.ranges.find(([, max]) => v <= max * 0.85) ?? t.ranges[t.ranges.length - 1];
}

const MONITOR_LEADS = ["I", "II", "III", "aVR", "aVL", "aVF", "V1", "V2", "V3", "V4", "V5", "V6"];

/** Which ECG lead the monitor shows (shared by the room: it is a monitor setting, like on a real bedside monitor). */
function LeadSelector() {
  const lead = useSimStore((s) => s.readouts?.ecg_lead ?? "II");
  const send = useSimStore((s) => s.send);
  return (
    <select
      aria-label="Monitor ECG lead"
      value={lead}
      onChange={(e) => send({ type: "set_monitor_lead", lead: e.target.value })}
      className="absolute left-1 top-0.5 z-10 cursor-pointer appearance-none rounded bg-transparent px-1 text-[13px] font-bold text-[#22ff55] hover:bg-white/10 focus:outline-none"
      title="Change the monitored ECG lead"
    >
      {MONITOR_LEADS.map((l) => (
        <option key={l} value={l} className="bg-zinc-900">
          {l}
        </option>
      ))}
    </select>
  );
}

/**
 * Classic sweeping erase-bar monitor. Everything happens in a requestAnimationFrame loop that
 * reads the shared ring buffers directly; React renders this component once.
 */
export default function WaveformCanvas() {
  const wrapRef = useRef<HTMLDivElement>(null);
  const gridRef = useRef<HTMLCanvasElement>(null);
  const traceRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const wrap = wrapRef.current!;
    const grid = gridRef.current!;
    const trace = traceRef.current!;
    const g = grid.getContext("2d")!;
    const ctx = trace.getContext("2d")!;

    let width = 0;
    let height = 0;
    let dpr = 1;
    let ranges = TRACES.map(chooseRange);
    let playhead: number | null = null;
    let drawnUpTo = -1;
    let lastFrameMs = performance.now();
    let lastRangeCheck = 0;
    let raf = 0;

    const rowHeight = () => height / TRACES.length;
    const yFor = (row: number, v: number) => {
      const [min, max] = ranges[row];
      const pad = 6;
      const h = rowHeight();
      const frac = (v - min) / (max - min);
      return row * h + pad + (1 - Math.min(1.05, Math.max(-0.05, frac))) * (h - 2 * pad);
    };

    const drawGrid = () => {
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.fillStyle = "#000";
      g.fillRect(0, 0, width, height);
      const h = rowHeight();
      TRACES.forEach((t, row) => {
        const [min, max] = ranges[row];
        g.strokeStyle = "rgba(255,255,255,0.08)";
        g.setLineDash([2, 6]);
        g.lineWidth = 1;
        const levels = t.channel === "ecg" ? [0] : [min, (min + max) / 2, max];
        g.font = "11px ui-monospace, monospace";
        g.fillStyle = t.color;
        for (const lv of levels) {
          const y = yFor(row, lv);
          g.beginPath();
          g.moveTo(0, y);
          g.lineTo(width, y);
          g.stroke();
          if (t.channel !== "ecg") g.fillText(String(lv), width - 28, y + (lv === max ? 11 : -3));
        }
        g.setLineDash([]);
        g.font = "bold 13px ui-sans-serif, system-ui";
        if (t.channel !== "ecg") g.fillText(t.label, 6, row * h + 16); // ECG lead name is the selector below
        if (row > 0) {
          g.strokeStyle = "rgba(255,255,255,0.15)";
          g.beginPath();
          g.moveTo(0, row * h);
          g.lineTo(width, row * h);
          g.stroke();
        }
      });
    };

    const resize = () => {
      const rect = wrap.getBoundingClientRect();
      dpr = window.devicePixelRatio || 1;
      width = rect.width;
      height = rect.height;
      for (const c of [grid, trace]) {
        c.width = Math.round(width * dpr);
        c.height = Math.round(height * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, height);
      drawGrid();
      if (playhead !== null) repaint(playhead);
    };

    const xFor = (index: number, n: number) => ((index % n) / n) * width;

    /** Stroke samples [from, to] for every trace (pen lifts at gaps and at the sweep wrap). */
    const drawRange = (from: number, to: number, n: number) => {
      ctx.lineWidth = 1.6;
      ctx.lineJoin = "round";
      TRACES.forEach((t, row) => {
        ctx.strokeStyle = t.color;
        ctx.beginPath();
        let penDown = false;
        for (let i = from; i <= to; i++) {
          const v = waveforms.at(t.channel, i);
          if (Number.isNaN(v)) {
            penDown = false;
            continue;
          }
          const x = xFor(i, n);
          const y = yFor(row, v);
          if (!penDown || i % n === 0) {
            ctx.moveTo(x, y);
            penDown = true;
          } else {
            ctx.lineTo(x, y);
          }
        }
        ctx.stroke();
      });
    };

    /**
     * Redraw the whole visible sweep from buffered history (after a resize, a scale change or a
     * playback resync), so the screen never goes blank while data is still in the ring buffer.
     */
    const repaint = (head: number) => {
      const n = Math.round(SCREEN_SECONDS * waveforms.sampleRate);
      ctx.clearRect(0, 0, width, height);
      const from = Math.max(0, Math.floor(head) - n + Math.ceil(ERASE_SECONDS * waveforms.sampleRate));
      drawRange(from, Math.floor(head), n);
      drawnUpTo = Math.floor(head);
    };

    const frame = (now: number) => {
      raf = requestAnimationFrame(frame);
      const dt = Math.min(0.1, (now - lastFrameMs) / 1000);
      lastFrameMs = now;
      const sr = waveforms.sampleRate;
      const n = Math.round(SCREEN_SECONDS * sr);
      if (waveforms.written === 0 || width === 0) return;

      // Re-check scales twice a second; a scale change redraws the sweep at the new scale.
      if (now - lastRangeCheck > 500) {
        lastRangeCheck = now;
        const next = TRACES.map(chooseRange);
        if (next.some((r, i) => r[0] !== ranges[i][0] || r[1] !== ranges[i][1])) {
          ranges = next;
          drawGrid();
          if (playhead !== null) repaint(playhead);
        }
      }

      // Playback clock: runs at the sample rate, gently steered towards (newest - latency).
      const sinceArrival = (now - waveforms.lastArrivalMs) / 1000;
      const target = Math.min(waveforms.written - 1, waveforms.written - LATENCY_SECONDS * sr + sinceArrival * sr);
      if (playhead === null || Math.abs(target - playhead) > sr) {
        playhead = target;
        repaint(target);
        return;
      }
      playhead += dt * sr + (target - playhead) * 0.05;
      const end = Math.min(Math.floor(playhead), waveforms.written - 1);
      if (end <= drawnUpTo) return;

      // Erase bar: clear from the last drawn x to slightly ahead of the new head (handles wrap).
      const eraseAhead = ERASE_SECONDS * sr;
      for (let i = drawnUpTo + 1; i <= end + eraseAhead; i += Math.max(1, Math.floor(n / 50))) {
        const x0 = xFor(i, n);
        const x1 = Math.min(width, x0 + width / 50 + 2);
        ctx.clearRect(x0, 0, x1 - x0, height);
      }

      drawRange(drawnUpTo, end, n);
      drawnUpTo = end;
    };

    const ro = new ResizeObserver(resize);
    ro.observe(wrap);
    resize();
    raf = requestAnimationFrame(frame);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, []);

  return (
    <div ref={wrapRef} className="relative h-full w-full">
      <canvas ref={gridRef} className="absolute inset-0 h-full w-full" />
      <canvas ref={traceRef} className="absolute inset-0 h-full w-full" />
      <LeadSelector />
    </div>
  );
}
