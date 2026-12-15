/**
 * Canvas drawing for pressure-volume loops. Shared by the live PV loop panel in the case room and
 * by the debrief, which draws the same loops for the snapshots taken around each action.
 */

import type { PVLoop, PVLoopSet } from "@/lib/telemetry";

export type Chamber = "lv" | "rv";

export const COLORS = {
  now: "#38bdf8", // current loop
  fill: "rgba(56, 189, 248, 0.16)", // stroke work
  start: "#f59e0b", // case-start ghost
  normal: "#94a3b8", // normal heart ghost
  pinned: "#a78bfa",
  espvr: "#34d399",
  edpvr: "#60a5fa",
  ea: "#fb7185",
  // Valve events, in the colours of the teaching diagrams: green opens the outflow valve, orange
  // shuts it, red opens the inflow valve, blue shuts it.
  outflowOpen: "#22c55e",
  outflowClose: "#f59e0b",
  inflowOpen: "#ef4444",
  inflowClose: "#3b82f6",
  axis: "rgba(255,255,255,0.35)",
  grid: "rgba(255,255,255,0.07)",
};

const PAD = { left: 52, right: 14, top: 14, bottom: 38 };

export function loopOf(set: PVLoopSet | null | undefined, chamber: Chamber): PVLoop | null {
  if (!set) return null;
  return chamber === "lv" ? set.lv : set.rv;
}

function bounds(loops: (PVLoop | null)[], chamber: Chamber) {
  let vMax = chamber === "lv" ? 180 : 180;
  let pMax = chamber === "lv" ? 140 : 50;
  for (const l of loops) {
    if (!l) continue;
    for (const [v, p] of l.points) {
      if (v > vMax) vMax = v;
      if (p > pMax) pMax = p;
    }
  }
  return { vMax: Math.ceil((vMax * 1.12) / 25) * 25, pMax: Math.ceil((pMax * 1.15) / 20) * 20 };
}

function drawLoop(
  ctx: CanvasRenderingContext2D,
  loop: PVLoop,
  x: (v: number) => number,
  y: (p: number) => number,
  color: string,
  opts: { width?: number; dash?: number[]; fill?: string } = {},
) {
  ctx.save();
  ctx.beginPath();
  loop.points.forEach(([v, p], i) => (i === 0 ? ctx.moveTo(x(v), y(p)) : ctx.lineTo(x(v), y(p))));
  ctx.closePath();
  if (opts.fill) {
    ctx.fillStyle = opts.fill;
    ctx.fill();
  }
  ctx.strokeStyle = color;
  ctx.lineWidth = opts.width ?? 2;
  ctx.setLineDash(opts.dash ?? []);
  ctx.stroke();
  ctx.restore();
}

export function render(
  canvas: HTMLCanvasElement,
  chamber: Chamber,
  now: PVLoop | null,
  start: PVLoop | null,
  normal: PVLoop | null,
  pinned: PVLoop | null,
  show: { start: boolean; normal: boolean; relations: boolean; phases: boolean; events?: boolean },
) {
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);

  const { vMax, pMax } = bounds([now, show.start ? start : null, show.normal ? normal : null, pinned], chamber);
  const x = (v: number) => PAD.left + (v / vMax) * (w - PAD.left - PAD.right);
  const y = (p: number) => h - PAD.bottom - (p / pMax) * (h - PAD.top - PAD.bottom);

  // grid + axes
  ctx.strokeStyle = COLORS.grid;
  ctx.lineWidth = 1;
  ctx.fillStyle = "rgba(255,255,255,0.5)";
  ctx.font = "11px ui-sans-serif, system-ui";
  const vStep = vMax > 240 ? 100 : 50;
  for (let v = 0; v <= vMax; v += vStep) {
    ctx.beginPath();
    ctx.moveTo(x(v), PAD.top);
    ctx.lineTo(x(v), h - PAD.bottom);
    ctx.stroke();
    ctx.textAlign = "center";
    ctx.fillText(String(v), x(v), h - PAD.bottom + 15);
  }
  const pStep = pMax > 120 ? 40 : pMax > 60 ? 20 : 10;
  for (let p = 0; p <= pMax; p += pStep) {
    ctx.beginPath();
    ctx.moveTo(PAD.left, y(p));
    ctx.lineTo(w - PAD.right, y(p));
    ctx.stroke();
    ctx.textAlign = "right";
    ctx.fillText(String(p), PAD.left - 6, y(p) + 4);
  }
  ctx.strokeStyle = COLORS.axis;
  ctx.beginPath();
  ctx.moveTo(PAD.left, PAD.top);
  ctx.lineTo(PAD.left, h - PAD.bottom);
  ctx.lineTo(w - PAD.right, h - PAD.bottom);
  ctx.stroke();
  ctx.fillStyle = "rgba(255,255,255,0.6)";
  ctx.textAlign = "center";
  ctx.fillText("Volume (mL)", (PAD.left + w - PAD.right) / 2, h - 6);
  ctx.save();
  ctx.translate(13, (PAD.top + h - PAD.bottom) / 2);
  ctx.rotate(-Math.PI / 2);
  ctx.fillText("Pressure (mmHg)", 0, 0);
  ctx.restore();

  // relations of the ventricle as it is now
  if (now && show.relations) {
    ctx.save();
    ctx.setLineDash([6, 5]);
    ctx.lineWidth = 1.5;
    // ESPVR: P = Ees (V - V0) + P_ext
    ctx.strokeStyle = COLORS.espvr;
    ctx.beginPath();
    ctx.moveTo(x(now.v0), y(now.p_ext));
    const vEnd = Math.min(vMax, now.v0 + (pMax - now.p_ext) / Math.max(now.ees, 0.01));
    ctx.lineTo(x(vEnd), y(Math.min(pMax, now.ees * (vEnd - now.v0) + now.p_ext)));
    ctx.stroke();
    // EDPVR: exponential
    ctx.strokeStyle = COLORS.edpvr;
    ctx.beginPath();
    for (let i = 0; i <= 60; i++) {
      const v = now.v0 + ((vMax - now.v0) * i) / 60;
      const p = now.edpvr_a * (Math.exp(Math.min(now.edpvr_b * (v - now.v0), 50)) - 1) + now.p_ext;
      if (p > pMax) break;
      i === 0 ? ctx.moveTo(x(v), y(p)) : ctx.lineTo(x(v), y(p));
    }
    ctx.stroke();
    // Ea: from (EDV, P_ext) to the end-systolic point
    if (now.ea !== null) {
      ctx.strokeStyle = COLORS.ea;
      ctx.beginPath();
      ctx.moveTo(x(now.edv), y(now.p_ext));
      ctx.lineTo(x(now.esv), y(now.esp));
      ctx.stroke();
    }
    ctx.restore();
  }

  if (show.normal && normal) drawLoop(ctx, normal, x, y, COLORS.normal, { width: 1.25, dash: [3, 4] });
  if (show.start && start) drawLoop(ctx, start, x, y, COLORS.start, { width: 1.5, dash: [7, 5] });
  if (pinned) drawLoop(ctx, pinned, x, y, COLORS.pinned, { width: 1.5, dash: [2, 3] });
  if (now) {
    drawLoop(ctx, now, x, y, COLORS.now, { width: 2.5, fill: COLORS.fill });
    // corners
    const dot = (v: number, p: number, color: string, label?: string) => {
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(x(v), y(p), 4, 0, Math.PI * 2);
      ctx.fill();
      if (label) {
        ctx.fillStyle = "rgba(255,255,255,0.8)";
        ctx.textAlign = "left";
        ctx.fillText(label, x(v) + 7, y(p) - 6);
      }
    };
    dot(now.edv, now.edp, COLORS.edpvr, "ED");
    dot(now.esv, now.esp, COLORS.espvr, "ES");
    // phase labels need room: a collapsed loop (closed aortic valve) only gets the warning below
    const wide = Math.abs(x(now.edv) - x(now.esv)) > 70;

    // Valve events, as on the textbook loop: each corner of the loop is one valve opening or shutting.
    if (show.events && wide) {
      const names =
        chamber === "lv"
          ? { out: "Aortic valve", in: "Mitral valve" }
          : { out: "Pulmonic valve", in: "Tricuspid valve" };
      const pts = now.points;
      const tag = (
        idx: number | null,
        text: string,
        color: string,
        align: "left" | "right",
        dy: number,
      ) => {
        if (idx === null || !pts[idx]) return;
        const [v, p] = pts[idx];
        const px = x(v);
        const py = y(p);
        ctx.beginPath();
        ctx.arc(px, py, 4.5, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.fill();
        ctx.strokeStyle = "rgba(2,6,23,0.9)";
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.font = "10px ui-sans-serif, system-ui";
        const pad = 4;
        const tw = ctx.measureText(text).width;
        const bx = align === "left" ? px + 9 : px - 9 - tw - pad * 2;
        const by = py + dy - 8;
        ctx.fillStyle = "rgba(2,6,23,0.72)";
        ctx.fillRect(bx, by, tw + pad * 2, 15);
        ctx.fillStyle = color;
        ctx.textAlign = "left";
        ctx.fillText(text, bx + pad, by + 11);
      };
      // end-diastole is where the inflow valve shut; the loop is drawn from that point
      tag(0, `${names.in} closes`, COLORS.inflowClose, "left", 14);
      tag(now.i_valve_open, `${names.out} opens`, COLORS.outflowOpen, "left", -2);
      tag(now.i_valve_close, `${names.out} closes`, COLORS.outflowClose, "right", -2);
      tag(now.i_inflow_open, `${names.in} opens`, COLORS.inflowOpen, "right", 14);
      // stroke volume, measured between the two ends of the loop
      const yArrow = y(Math.max(now.p_ext, now.esp * 0.45));
      ctx.strokeStyle = "rgba(255,255,255,0.45)";
      ctx.fillStyle = "rgba(255,255,255,0.6)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x(now.esv), yArrow);
      ctx.lineTo(x(now.edv), yArrow);
      ctx.stroke();
      for (const [vx, dir] of [
        [x(now.esv), 1],
        [x(now.edv), -1],
      ] as [number, number][]) {
        ctx.beginPath();
        ctx.moveTo(vx, yArrow);
        ctx.lineTo(vx + dir * 6, yArrow - 3.5);
        ctx.lineTo(vx + dir * 6, yArrow + 3.5);
        ctx.closePath();
        ctx.fill();
      }
      ctx.font = "10px ui-sans-serif, system-ui";
      ctx.textAlign = "center";
      ctx.fillText(`Stroke volume ${Math.round(now.stroke_volume)} mL`, (x(now.esv) + x(now.edv)) / 2, yArrow - 6);
    }
    if (show.phases && wide) {
      ctx.fillStyle = "rgba(255,255,255,0.55)";
      ctx.font = "10px ui-sans-serif, system-ui";
      const pts = now.points;
      const mid = (a: [number, number], b: [number, number]) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2] as [number, number];
      if (now.i_valve_open !== null) {
        // the near-vertical rise from end-diastole to valve opening
        const [v, p] = mid(pts[0], pts[now.i_valve_open]);
        ctx.textAlign = "left";
        ctx.fillText("isovolumic contraction", x(v) + 9, y(p));
      }
      if (now.i_valve_open !== null && now.i_valve_close !== null) {
        const [v, p] = mid(pts[now.i_valve_open], pts[now.i_valve_close]);
        ctx.textAlign = "center";
        ctx.fillText("ejection", x(v), y(p) - 9);
      }
      if (now.i_valve_close !== null && now.i_inflow_open !== null) {
        const [v, p] = mid(pts[now.i_valve_close], pts[now.i_inflow_open]);
        ctx.textAlign = "right";
        ctx.fillText("isovolumic relaxation", x(v) - 9, y(p));
      }
      if (now.i_inflow_open !== null) {
        const [v, p] = mid(pts[now.i_inflow_open], pts[pts.length - 1]);
        ctx.textAlign = "center";
        ctx.fillText("filling", x(v), y(p) + 14);
      }
    }
    if (show.phases) {
      if (!now.valve_opened) {
        ctx.fillStyle = "#fca5a5";
        ctx.font = "12px ui-sans-serif, system-ui";
        ctx.textAlign = "center";
        ctx.fillText(chamber === "lv" ? "aortic valve not opening" : "pulmonic valve not opening", (PAD.left + w) / 2, PAD.top + 14);
      }
    }
  } else {
    ctx.fillStyle = "rgba(255,255,255,0.5)";
    ctx.textAlign = "center";
    ctx.fillText("Waiting for a complete beat…", w / 2, h / 2);
  }
}

