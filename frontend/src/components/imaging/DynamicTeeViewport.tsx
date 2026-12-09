"use client";

import { useEffect, useRef, useState } from "react";
import { PlaybackClock } from "@/lib/playback";
import { waveforms } from "@/lib/waveformBuffer";
import { useSimStore } from "@/store/useSimStore";

/**
 * Stylised, live echocardiogram (mid-oesophageal long-axis, or parasternal long-axis which is the
 * same plane seen from the front). Nothing here is a recorded loop: every frame is drawn from the
 * engine's instantaneous values at the shared playback position:
 *
 * - LV cavity size from LV volume; wall thickness from constant myocardial area (so the wall
 *   visibly thickens as the LV empties: contractility).
 * - Septal position from the instantaneous RV-LV pressure gradient (flattens / bows into the LV
 *   when RV pressure exceeds LV pressure) and from Impella suction (septum pulled in).
 * - Aortic and mitral leaflets open with native aortic / mitral flow; a closed aortic valve with
 *   LV stasis and no LV device flow shows spontaneous echo contrast ("smoke").
 * - Impella catheter drawn across the aortic valve at the depth given by its position; a durable
 *   LVAD inflow cannula at the apex (septum pulled in on LVAD suction as well).
 *
 * - Right-heart views (ME RV inflow-outflow, ME bicaval) show the RA, IVC/SVC, tricuspid and
 *   pulmonic valves, RVOT and PA: the Impella RP (IVC -> RA -> RV -> PA), venous ECMO / RVAD
 *   cannulae and their tip positions, and the PA catheter.
 *
 * Geometry is schematic, not a measurement tool.
 */

type View = "me_lax" | "plax" | "rv_io" | "bicaval";

const VIEW_LABEL: Record<View, [string, string]> = {
  me_lax: ["ME LAX", "TEE mid-oesophageal long axis (~120°)"],
  rv_io: ["RV in-out", "TEE mid-oesophageal RV inflow-outflow (~60°): RA, tricuspid, RV, RVOT, pulmonic valve, PA"],
  bicaval: ["Bicaval", "TEE mid-oesophageal bicaval (~100°): IVC, RA, SVC, interatrial septum"],
  plax: ["PLAX", "TTE parasternal long axis"],
};

// Normalised canvas coordinates (0..1). ME LAX anatomy; PLAX is drawn as its vertical mirror.
const APEX = { x: 0.5, y: 0.04 };
const SECTOR_R = 0.93;
const SECTOR_HALF_ANGLE = (47 * Math.PI) / 180;
const BASE = { x: 0.47, y: 0.4 }; // LV base (centre of the mitral/LVOT opening)
const AXIS = norm({ x: -0.5, y: 0.87 }); // base -> apex
const SEPTAL = { x: AXIS.y, y: -AXIS.x }; // perpendicular, towards the RV/RVOT (lower right)
const AO_DIR = norm({ x: 0.9, y: -0.22 }); // aortic root runs to the right and slightly up
const AO_ANNULUS = { x: 0.6, y: 0.41 }; // aortic valve centre
const AO_RADIUS = 0.055;
const MV_POST = { x: 0.37, y: 0.37 };
const MV_ANT = { x: 0.56, y: 0.36 };
const V_REF = 120; // mL

function norm(v: { x: number; y: number }) {
  const l = Math.hypot(v.x, v.y);
  return { x: v.x / l, y: v.y / l };
}
const add = (a: P, b: P, k = 1): P => ({ x: a.x + b.x * k, y: a.y + b.y * k });
type P = { x: number; y: number };

interface Smoke {
  s: number;
  r: number;
  phase: number;
  speed: number;
}

/** LV cavity outline: an ellipse truncated at the base, with the septal side bowed by `bow`. */
function lvContour(volume: number, bow: number): { pts: P[]; length: number; width: number } {
  const f = Math.max(0.15, volume / V_REF);
  const width = Math.min(0.2, 0.1 * f ** 0.45);
  const length = Math.min(0.6, 0.42 * f ** 0.22);
  const pts: P[] = [];
  const n = 48;
  // Septal side (sign +1) from base to apex, then lateral side (sign -1) back to base.
  for (const side of [1, -1]) {
    for (let i = 0; i <= n; i++) {
      const t = side === 1 ? i / n : 1 - i / n;
      const s = t * length;
      // ellipse centred at 0.42*length with semi-axis 0.58*length -> truncated (open) at the base
      const u = (s - 0.42 * length) / (0.58 * length);
      let half = width * Math.sqrt(Math.max(0, 1 - u * u));
      if (side === 1) half -= bow * 0.045 * Math.sin(Math.PI * Math.min(1, t * 1.25)) * (width / 0.1);
      const c = add(BASE, AXIS, s);
      pts.push(add(c, SEPTAL, side * Math.max(0.004, half)));
    }
  }
  return { pts, length, width };
}

function perimeter(pts: P[]): number {
  let l = 0;
  for (let i = 1; i < pts.length; i++) l += Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y);
  return l;
}

function signedArea(pts: P[]): number {
  let a = 0;
  for (let i = 0; i < pts.length; i++) {
    const p = pts[i];
    const q = pts[(i + 1) % pts.length];
    a += p.x * q.y - q.x * p.y;
  }
  return a / 2;
}

/** Outer epicardial contour: offset outward so myocardial area stays constant. */
function offsetContour(pts: P[], thickness: number): P[] {
  const sign = signedArea(pts) > 0 ? 1 : -1;
  const out: P[] = [];
  for (let i = 0; i < pts.length; i++) {
    const a = pts[Math.max(0, i - 1)];
    const b = pts[Math.min(pts.length - 1, i + 1)];
    const t = norm({ x: b.x - a.x, y: b.y - a.y });
    // outward normal: contour runs base->apex on the septal side then back, i.e. clockwise on screen
    const nrm = { x: t.y, y: -t.x };
    out.push(add(pts[i], nrm, sign * thickness));
  }
  return out;
}

function makeSpeckle(size: number, seed: number): HTMLCanvasElement {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const g = c.getContext("2d")!;
  const img = g.createImageData(size, size);
  let x = seed;
  for (let i = 0; i < img.data.length; i += 4) {
    x = (x * 1103515245 + 12345) & 0x7fffffff;
    const v = (x >> 16) & 255;
    const level = v > 200 ? v : v * 0.55;
    img.data[i] = img.data[i + 1] = img.data[i + 2] = level;
    img.data[i + 3] = 255;
  }
  g.putImageData(img, 0, 0);
  return c;
}

export default function DynamicTeeViewport() {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [view, setView] = useState<View>("me_lax");
  const viewRef = useRef<View>(view);
  viewRef.current = view;

  useEffect(() => {
    const wrap = wrapRef.current!;
    const canvas = canvasRef.current!;
    const ctx = canvas.getContext("2d")!;
    const clock = new PlaybackClock();
    const tissue = ctx.createPattern(makeSpeckle(160, 7), "repeat")!;
    const blood = ctx.createPattern(makeSpeckle(128, 99), "repeat")!;
    const smoke: Smoke[] = Array.from({ length: 160 }, (_, i) => ({
      s: ((i * 37) % 100) / 100,
      r: (((i * 53) % 100) / 100) * 2 - 1,
      phase: (i * 0.61) % (2 * Math.PI),
      speed: 0.02 + ((i * 17) % 10) / 400,
    }));
    let size = 0;
    let raf = 0;
    let avOpen = 0;
    let mvOpen = 0;
    let lastNow = performance.now();

    const resize = () => {
      const r = wrap.getBoundingClientRect();
      const dpr = window.devicePixelRatio || 1;
      size = Math.min(r.width, r.height);
      canvas.width = Math.round(r.width * dpr);
      canvas.height = Math.round(r.height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    const sample = (ch: Parameters<typeof waveforms.at>[0], idx: number, fallback: number) => {
      const v = waveforms.at(ch, idx);
      return Number.isNaN(v) ? fallback : v;
    };

    let tvOpen = 0;
    let pvOpen = 0;
    let frameCtx: { w: number; h: number; ax: number; ay: number; a0: number; a1: number; idx: number } | null = null;

    const drawFrame = () => {
      if (!frameCtx) return;
      const { w, h, ax, ay, a0, a1, idx } = frameCtx;
      // Sector border, depth marks and labels.
      ctx.strokeStyle = "rgba(255,255,255,0.25)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(ax, ay);
      ctx.arc(ax, ay, SECTOR_R * size, a0, a1);
      ctx.closePath();
      ctx.stroke();
      ctx.fillStyle = "rgba(255,255,255,0.45)";
      ctx.font = "10px ui-monospace, monospace";
      for (let cm = 2; cm <= 14; cm += 2) {
        const y = ay + (cm / 15) * SECTOR_R * size;
        ctx.fillRect(ax + Math.sin(SECTOR_HALF_ANGLE) * (y - ay) + 6, y, 4, 1);
        ctx.fillText(String(cm), ax + Math.sin(SECTOR_HALF_ANGLE) * (y - ay) + 12, y + 3);
      }
      ctx.font = "bold 12px ui-sans-serif, system-ui";
      ctx.fillStyle = "rgba(255,255,255,0.7)";
      // Mini ECG with playback marker.
      const ecgY = h - 28;
      ctx.strokeStyle = "#22ff55";
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      const span = Math.round(waveforms.sampleRate * 3);
      for (let i = 0; i <= span; i++) {
        const v = waveforms.at("ecg", idx - span + i);
        const x = 12 + (i / span) * (w - 24);
        const y = ecgY - (Number.isNaN(v) ? 0 : v) * 14;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.stroke();
      ctx.fillStyle = "#22ff55";
      ctx.fillRect(w - 13, ecgY - 14, 2, 20);
    };

    /** Right-heart TEE views drawn in plain normalised coordinates (no mirroring). */
    const drawRightHeart = (view: "rv_io" | "bicaval", rvv: number, aof: number, mvf: number, dt: number) => {
      if (!frameCtx) return;
      const { w, h } = frameCtx;
      const ox = (w - size) / 2;
      const X = (p: P): [number, number] => [ox + p.x * size, p.y * size];
      const st = useSimStore.getState().readouts;
      const hemo = st?.hemodynamics ?? null;
      const rp = st?.impella_rp ?? null;
      const rvad = st?.rvad ?? null;
      const cann = st?.ecmo?.circuit?.cannulae ?? null;
      const crrtCath = st?.crrt && st.crrt.access === "catheter";
      const raScale = Math.max(0.8, Math.min(1.45, 0.85 + ((hemo?.cvp ?? 8) - 6) / 30));
      const rvScale = Math.max(0.6, Math.min(1.7, (rvv / 110) ** 0.5));
      tvOpen += ((mvf > 1 ? 1 : 0) - tvOpen) * Math.min(1, dt / 0.03);
      pvOpen += ((aof > 1 ? 1 : 0) - pvOpen) * Math.min(1, dt / 0.025);
      const chamber = (c: P, rx: number, ry: number, rot = 0) => {
        const [cx, cy] = X(c);
        ctx.beginPath();
        ctx.ellipse(cx, cy, (rx + 0.016) * size, (ry + 0.016) * size, rot, 0, Math.PI * 2);
        ctx.fillStyle = tissue;
        ctx.fill();
        ctx.beginPath();
        ctx.ellipse(cx, cy, rx * size, ry * size, rot, 0, Math.PI * 2);
        ctx.fillStyle = "#020202";
        ctx.fill();
      };
      const vessel = (pts: P[], width: number) => {
        for (const [wd, fill] of [[width + 0.03, tissue], [width, "#020202"]] as const) {
          ctx.strokeStyle = fill;
          ctx.lineWidth = wd * size;
          ctx.lineCap = "round";
          ctx.lineJoin = "round";
          ctx.beginPath();
          pts.forEach((p, i) => (i === 0 ? ctx.moveTo(...X(p)) : ctx.lineTo(...X(p))));
          ctx.stroke();
        }
      };
      const catheter = (pts: P[], gap: number, bright = "#f4f4f5") => {
        ctx.strokeStyle = bright;
        ctx.lineWidth = Math.max(1, size * 0.004);
        for (const off of gap > 0 ? [-gap, gap] : [0]) {
          ctx.beginPath();
          pts.forEach((p, i) => {
            const a = pts[Math.max(0, i - 1)];
            const b = pts[Math.min(pts.length - 1, i + 1)];
            const t = norm({ x: b.x - a.x, y: b.y - a.y });
            const q = { x: p.x - t.y * off, y: p.y + t.x * off };
            if (i === 0) ctx.moveTo(...X(q));
            else ctx.lineTo(...X(q));
          });
          ctx.stroke();
        }
      };
      const dot = (p: P, r = 3) => {
        const [x, y] = X(p);
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
      };
      const leaflet = (hinge: P, closed: P, open: P, k: number, len: number) => {
        const d = norm({ x: closed.x * (1 - k) + open.x * k, y: closed.y * (1 - k) + open.y * k });
        ctx.strokeStyle = "#e5e5e5";
        ctx.lineWidth = Math.max(1.5, size * 0.006);
        ctx.beginPath();
        ctx.moveTo(...X(hinge));
        ctx.lineTo(...X(add(hinge, d, len)));
        ctx.stroke();
      };
      const text = (t: string, p: P) => {
        const [x, y] = X(p);
        ctx.font = "bold 12px ui-sans-serif, system-ui";
        ctx.fillStyle = "rgba(255,255,255,0.7)";
        ctx.fillText(t, x - 8, y + 4);
      };
      const note = (t: string, p: P, color = "rgba(255,255,255,0.75)") => {
        const [x, y] = X(p);
        ctx.font = "bold 10px ui-sans-serif, system-ui";
        ctx.fillStyle = color;
        ctx.fillText(t, x, y);
      };

      if (view === "rv_io") {
        const av: P = { x: 0.5, y: 0.42 };
        const ra: P = { x: 0.24, y: 0.43 };
        const tv: P = { x: 0.3, y: 0.56 };
        const pv: P = { x: 0.72, y: 0.42 };
        chamber({ x: 0.5, y: 0.2 }, 0.12, 0.065); // LA (near field)
        chamber(ra, 0.1 * raScale, 0.11 * raScale, 0.2);
        // RV wraps around the aortic valve: inflow (left) -> body (bottom) -> RVOT (right)
        const rvR = 0.15 + 0.02 * rvScale;
        const arc: P[] = [];
        for (let a = 150; a >= 25; a -= 5) arc.push({ x: av.x + Math.cos((a * Math.PI) / 180) * rvR * 1.25, y: av.y + Math.sin((a * Math.PI) / 180) * rvR });
        vessel(arc, 0.07 * rvScale);
        vessel([{ x: 0.68, y: 0.53 }, pv, { x: 0.74, y: 0.34 }, { x: 0.71, y: 0.27 }], 0.06); // RVOT -> PV -> main PA
        // aortic valve in short axis (tri-leaflet "Mercedes" sign)
        const [cx, cy] = X(av);
        ctx.beginPath();
        ctx.arc(cx, cy, 0.075 * size, 0, Math.PI * 2);
        ctx.fillStyle = tissue;
        ctx.fill();
        ctx.beginPath();
        ctx.arc(cx, cy, 0.058 * size, 0, Math.PI * 2);
        ctx.fillStyle = "#020202";
        ctx.fill();
        ctx.strokeStyle = "#e5e5e5";
        ctx.lineWidth = Math.max(1.5, size * 0.005);
        const avOpenK = aof > 1 ? 0.6 : 0;
        for (const a of [90, 210, 330]) {
          const r = (a * Math.PI) / 180;
          ctx.beginPath();
          ctx.moveTo(cx + Math.cos(r) * 0.058 * size, cy + Math.sin(r) * 0.058 * size);
          ctx.lineTo(cx + Math.cos(r) * 0.058 * size * avOpenK, cy + Math.sin(r) * 0.058 * size * avOpenK);
          ctx.stroke();
        }
        // tricuspid and pulmonic leaflets
        leaflet({ x: 0.25, y: 0.53 }, { x: 1, y: 0.35 }, { x: 0.45, y: 1 }, tvOpen, 0.06);
        leaflet({ x: 0.35, y: 0.6 }, { x: -1, y: -0.3 }, { x: 0.2, y: 1 }, tvOpen, 0.05);
        leaflet({ x: 0.69, y: 0.44 }, { x: 0.9, y: -0.2 }, { x: 0.4, y: -1 }, pvOpen, 0.035);
        leaflet({ x: 0.755, y: 0.42 }, { x: -0.9, y: 0.2 }, { x: 0.3, y: -1 }, pvOpen, 0.035);
        // PA catheter (thin, single line) along the same course
        catheter([{ x: 0.12, y: 0.36 }, { x: 0.22, y: 0.45 }, tv, { x: 0.45, y: 0.64 }, { x: 0.68, y: 0.56 }, pv, { x: 0.735, y: 0.31 }], 0, "rgba(230,230,230,0.55)");
        if (rp) {
          const migrated = rp.position === "outlet_in_rv";
          const pts: P[] = [{ x: 0.1, y: 0.5 }, { x: 0.2, y: 0.5 }, tv, { x: 0.44, y: 0.655 }, { x: 0.66, y: 0.575 }];
          if (!migrated) pts.push(pv, { x: 0.725, y: 0.3 });
          catheter(pts, 0.006);
          dot({ x: 0.2, y: 0.5 }); // inlet in the RA / IVC
          const outlet = pts[pts.length - 1];
          dot(outlet);
          note(migrated ? "RP outlet in RVOT (migrated)" : "RP outlet in PA", migrated ? { x: outlet.x + 0.03, y: outlet.y + 0.06 } : { x: outlet.x - 0.17, y: outlet.y + 0.01 }, migrated ? "rgba(255,90,90,0.95)" : "rgba(255,255,255,0.75)");
          note("RP inlet (RA/IVC)", { x: 0.06, y: 0.56 });
        }
        if (rvad) {
          catheter([{ x: 0.2, y: 0.3 }, ra, tv, { x: 0.44, y: 0.655 }, { x: 0.66, y: 0.575 }, pv, { x: 0.725, y: 0.3 }], 0.01);
          dot({ x: 0.725, y: 0.3 }, 4);
          note("RVAD outflow in PA", { x: 0.53, y: 0.33 });
        }
        text("LA", { x: 0.5, y: 0.2 });
        text("RA", ra);
        text("RV", { x: 0.47, y: 0.62 });
        text("RVOT", { x: 0.79, y: 0.53 });
        text("PA", { x: 0.775, y: 0.4 });
        text("AV", { x: 0.5, y: 0.53 });
        return;
      }

      // ME bicaval: LA near field, RA below, IVC to the left, SVC to the right
      const ra: P = { x: 0.5, y: 0.43 };
      chamber({ x: 0.5, y: 0.21 }, 0.2, 0.065);
      chamber(ra, 0.16 * raScale, 0.1 * raScale);
      vessel([{ x: 0.36, y: 0.45 }, { x: 0.2, y: 0.5 }, { x: 0.04, y: 0.55 }], 0.075);
      vessel([{ x: 0.64, y: 0.4 }, { x: 0.8, y: 0.34 }, { x: 0.96, y: 0.29 }], 0.06);
      // interatrial septum
      ctx.strokeStyle = tissue;
      ctx.lineWidth = 0.02 * size;
      ctx.beginPath();
      ctx.moveTo(...X({ x: 0.32, y: 0.3 }));
      ctx.quadraticCurveTo(...X({ x: 0.5, y: 0.33 }), ...X({ x: 0.68, y: 0.29 }));
      ctx.stroke();
      // Eustachian valve at the IVC inlet
      ctx.strokeStyle = "#cfcfcf";
      ctx.lineWidth = Math.max(1, size * 0.004);
      ctx.beginPath();
      ctx.moveTo(...X({ x: 0.34, y: 0.49 }));
      ctx.lineTo(...X({ x: 0.4, y: 0.47 }));
      ctx.stroke();
      const junctionIvc = 0.34;
      const cm = 0.025; // 1 cm on this view
      const tvOut: P = { x: 0.55, y: 0.5 };
      if (cann) {
        const fem = cann.drainage.site.includes("Femoral");
        if (cann.configuration === "VV_Dual_Lumen") {
          const off = cann.drainage.depth_offset_cm * cm;
          catheter([{ x: 0.98, y: 0.28 }, { x: 0.66, y: 0.4 }, { x: 0.5, y: 0.45 }, { x: Math.max(0.05, 0.2 - off), y: 0.5 }], 0.016);
          dot({ x: 0.52 + off * 0.3, y: 0.46 }, 4);
          note("return jet → tricuspid", { x: 0.47, y: 0.58 });
        } else {
          if (fem) {
            const tipX = junctionIvc + cann.drainage.depth_offset_cm * cm;
            catheter([{ x: 0.02, y: 0.55 }, { x: 0.2, y: 0.5 }, { x: tipX, y: 0.455 }], 0.016);
            dot({ x: tipX, y: 0.455 }, 4);
            note("drainage tip", { x: tipX - 0.05, y: 0.4 });
          }
          if (cann.ret.site.includes("Jugular")) {
            const tipX = 0.64 - cann.ret.depth_offset_cm * cm;
            catheter([{ x: 0.98, y: 0.28 }, { x: 0.8, y: 0.34 }, { x: tipX, y: 0.4 }], 0.013);
            dot({ x: tipX, y: 0.4 }, 4);
            note("return tip", { x: tipX - 0.03, y: 0.36 });
          }
        }
      }
      if (rp) {
        catheter([{ x: 0.02, y: 0.57 }, { x: 0.22, y: 0.52 }, { x: 0.42, y: 0.48 }, tvOut], 0.006);
        dot({ x: 0.26, y: 0.51 });
        note("Impella RP → TV (leaves plane)", { x: 0.38, y: 0.56 });
      }
      if (rvad) {
        catheter([{ x: 0.98, y: 0.28 }, { x: 0.66, y: 0.4 }, { x: 0.52, y: 0.46 }, tvOut], 0.012);
        note("RVAD cannula → RV/PA", { x: 0.56, y: 0.56 });
      }
      catheter([{ x: 0.98, y: 0.31 }, { x: 0.7, y: 0.41 }, { x: 0.5, y: 0.49 }], 0, "rgba(230,230,230,0.5)"); // PA catheter
      if (crrtCath) catheter([{ x: 0.98, y: 0.33 }, { x: 0.68, y: 0.42 }], 0.007, "rgba(240,240,240,0.8)");
      text("LA", { x: 0.5, y: 0.21 });
      text("RA", { x: 0.5, y: 0.41 });
      text("IVC", { x: 0.08, y: 0.61 });
      text("SVC", { x: 0.74, y: 0.37 });
    };

    const draw = (now: number) => {
      raf = requestAnimationFrame(draw);
      if (size === 0) return;
      const dt = Math.min(0.1, (now - lastNow) / 1000);
      lastNow = now;
      const w = canvas.width / (window.devicePixelRatio || 1);
      const h = canvas.height / (window.devicePixelRatio || 1);
      ctx.fillStyle = "#000";
      ctx.fillRect(0, 0, w, h);
      const pos = clock.advance(now);
      if (!pos) {
        ctx.fillStyle = "rgba(255,255,255,0.4)";
        ctx.font = "13px ui-sans-serif, system-ui";
        ctx.fillText("Waiting for telemetry…", 16, 24);
        return;
      }
      const idx = Math.floor(pos.index);
      const lvv = sample("lvv", idx, V_REF);
      const lvp = sample("lvp", idx, 10);
      const rvp = sample("rvp", idx, 5);
      const rvv = sample("rvv", idx, 110);
      const aof = sample("aof", idx, 0);
      const mvf = sample("mvf", idx, 0);

      const st = useSimStore.getState().readouts;
      const imp = st?.impella ?? null;
      const hm3 = st?.heartmate3 ?? null;
      const hemo = st?.hemodynamics ?? null;
      const ventFlow = (imp?.flow_lpm ?? 0) + (hm3?.flow_lpm ?? 0);
      const showSmoke = !!hemo?.lv_stasis && ventFlow < 1.0;
      const suction = !!imp?.suction || !!st?.alarms?.some((a) => a.code === "hm3.suction");

      // Septal bow: + = into the LV (RV pressure > LV pressure, or suction), - = into the RV.
      let bow = Math.max(-0.5, Math.min(1, (rvp - lvp) / 12));
      if (suction) bow = Math.max(bow, 0.9);

      // Leaflet motion, smoothed a little so the valves do not flicker.
      const avTarget = aof > 1 ? Math.min(1, 0.45 + aof / 250) : 0;
      const mvTarget = mvf > 1 ? Math.min(1, 0.35 + mvf / 300) : 0;
      avOpen += (avTarget - avOpen) * Math.min(1, dt / 0.025);
      mvOpen += (mvTarget - mvOpen) * Math.min(1, dt / 0.03);

      // ---------------------------------------------------------------- geometry
      const ox = (w - size) / 2;
      const S = (p: P): [number, number] => {
        const y = viewRef.current === "plax" ? 1.0 - p.y + 0.06 : p.y;
        return [ox + p.x * size, y * size];
      };
      const path = (pts: P[], close = true) => {
        ctx.beginPath();
        pts.forEach((p, i) => (i === 0 ? ctx.moveTo(...S(p)) : ctx.lineTo(...S(p))));
        if (close) ctx.closePath();
      };
      const ellipse = (c: P, rx: number, ry: number, rot: number) => {
        const [cx, cy] = S(c);
        ctx.beginPath();
        ctx.ellipse(cx, cy, rx * size, ry * size, viewRef.current === "plax" ? -rot : rot, 0, Math.PI * 2);
      };

      // Sector clip (the sector itself is never mirrored: the probe is always at the top).
      const a0 = Math.PI / 2 - SECTOR_HALF_ANGLE;
      const a1 = Math.PI / 2 + SECTOR_HALF_ANGLE;
      const ax = ox + APEX.x * size;
      const ay = APEX.y * size;
      frameCtx = { w, h, ax, ay, a0, a1, idx };
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(ax, ay);
      ctx.arc(ax, ay, SECTOR_R * size, a0, a1);
      ctx.closePath();
      ctx.fillStyle = "#050505";
      ctx.fill();
      ctx.clip();

      // Background tissue (pericardium, mediastinum): dim speckle.
      ctx.globalAlpha = 0.13;
      ctx.fillStyle = tissue;
      ctx.fillRect(0, 0, w, h);
      ctx.globalAlpha = 1;

      if (viewRef.current === "rv_io" || viewRef.current === "bicaval") {
        drawRightHeart(viewRef.current, rvv, aof, mvf, dt);
        ctx.restore(); // sector clip
        drawFrame();
        return;
      }
      const lv = lvContour(lvv, bow);
      const myocardialArea = 0.033 * 1.05; // ~ perimeter*thickness at V_REF
      const thick = Math.min(0.06, Math.max(0.018, myocardialArea / perimeter(lv.pts)));
      const epi = offsetContour(lv.pts, thick);

      // RV / RVOT (far field, beyond the septum): size from RV volume.
      const rvScale = Math.max(0.5, Math.min(1.8, (rvv / 110) ** 0.5));
      const rvC = add(add(BASE, AXIS, lv.length * 0.28), SEPTAL, lv.width + thick + 0.08 * rvScale);
      ellipse(rvC, 0.2 * rvScale, 0.075 * rvScale, Math.atan2(AXIS.y, AXIS.x) - 0.25);
      ctx.fillStyle = tissue;
      ctx.fill();
      ellipse(rvC, 0.2 * rvScale - 0.014, 0.075 * rvScale - 0.012, Math.atan2(AXIS.y, AXIS.x) - 0.25);
      ctx.fillStyle = "#020202";
      ctx.fill();

      // LV myocardium then cavity.
      path(epi);
      ctx.fillStyle = tissue;
      ctx.fill();
      ctx.fillStyle = "rgba(190,190,190,0.25)"; // myocardium brighter than surrounding tissue
      ctx.fill();
      path(lv.pts);
      ctx.fillStyle = "#020202";
      ctx.fill();
      ctx.save();
      path(lv.pts);
      ctx.clip();
      ctx.globalAlpha = 0.04;
      ctx.fillStyle = blood;
      ctx.fillRect(0, 0, w, h);
      ctx.globalAlpha = 1;
      if (showSmoke) {
        // Spontaneous echo contrast: slow swirling speckle in the static blood pool.
        for (const p of smoke) {
          p.phase += dt * p.speed * 6;
          const s = 0.1 + 0.8 * ((p.s + 0.08 * Math.sin(p.phase)) % 1);
          const r = p.r * 0.85 + 0.1 * Math.cos(p.phase * 0.7);
          const c = add(add(BASE, AXIS, s * lv.length), SEPTAL, r * lv.width);
          const [x, y] = S(c);
          ctx.fillStyle = `rgba(200,200,200,${0.18 + 0.12 * Math.sin(p.phase * 2)})`;
          ctx.fillRect(x, y, 2.2, 1.6);
        }
      }
      ctx.restore();

      // Open the LV base into the mitral orifice / LVOT (the wall ring is closed geometrically).
      {
        const b1 = lv.pts[0];
        const b2 = lv.pts[lv.pts.length - 1];
        const back = -(thick + 0.02);
        path([add(b1, AXIS, 0.012), add(b2, AXIS, 0.012), add(b2, AXIS, back), add(b1, AXIS, back)]);
        ctx.fillStyle = "#020202";
        ctx.fill();
      }

      // LA (near field in ME LAX), size from PCWP.
      const laScale = Math.max(0.85, Math.min(1.35, 0.85 + ((hemo?.pcwp ?? 12) - 10) / 60));
      const laC = { x: 0.45, y: 0.24 };
      ellipse(laC, 0.13 * laScale + 0.014, 0.085 * laScale + 0.012, -0.15);
      ctx.fillStyle = tissue;
      ctx.fill();
      ellipse(laC, 0.13 * laScale, 0.085 * laScale, -0.15);
      ctx.fillStyle = "#020202";
      ctx.fill();

      // Aortic root (LVOT -> sinuses -> ascending aorta).
      const aoWallP = (k: number) => add(add(AO_ANNULUS, AO_DIR, k), { x: AO_DIR.y, y: -AO_DIR.x }, AO_RADIUS * (k > 0.02 && k < 0.12 ? 1.25 : 1));
      const aoWallA = (k: number) => add(add(AO_ANNULUS, AO_DIR, k), { x: -AO_DIR.y, y: AO_DIR.x }, AO_RADIUS * (k > 0.02 && k < 0.12 ? 1.25 : 1));
      const ks = [-0.06, 0, 0.03, 0.07, 0.11, 0.15, 0.25, 0.4, 0.55];
      const outer = [...ks.map((k) => add(aoWallP(k), { x: AO_DIR.y, y: -AO_DIR.x }, 0.016)), ...ks.reverse().map((k) => add(aoWallA(k), { x: -AO_DIR.y, y: AO_DIR.x }, 0.016))];
      ks.reverse();
      path(outer);
      ctx.fillStyle = tissue;
      ctx.fill();
      path([...ks.map(aoWallP), ...[...ks].reverse().map(aoWallA)]);
      ctx.fillStyle = "#020202";
      ctx.fill();

      // Valves: bright leaflets hinged at the annulus.
      ctx.strokeStyle = "#e5e5e5";
      ctx.lineWidth = Math.max(1.5, size * 0.006);
      ctx.lineCap = "round";
      const leaflet = (hinge: P, closedDir: P, openDir: P, open: number, len: number) => {
        const d = norm({ x: closedDir.x * (1 - open) + openDir.x * open, y: closedDir.y * (1 - open) + openDir.y * open });
        ctx.beginPath();
        ctx.moveTo(...S(hinge));
        ctx.lineTo(...S(add(hinge, d, len)));
        ctx.stroke();
      };
      const avP = aoWallP(0);
      const avA = aoWallA(0);
      const avMid = { x: (avP.x + avA.x) / 2, y: (avP.y + avA.y) / 2 };
      leaflet(avP, norm({ x: avMid.x - avP.x + AO_DIR.x * 0.01, y: avMid.y - avP.y + AO_DIR.y * 0.01 }), AO_DIR, avOpen, AO_RADIUS * 1.02);
      leaflet(avA, norm({ x: avMid.x - avA.x + AO_DIR.x * 0.01, y: avMid.y - avA.y + AO_DIR.y * 0.01 }), AO_DIR, avOpen, AO_RADIUS * 1.02);
      const mvMid = { x: (MV_POST.x + MV_ANT.x) / 2, y: (MV_POST.y + MV_ANT.y) / 2 - 0.012 };
      leaflet(MV_POST, norm({ x: mvMid.x - MV_POST.x, y: mvMid.y - MV_POST.y }), AXIS, mvOpen, 0.075);
      leaflet(MV_ANT, norm({ x: mvMid.x - MV_ANT.x, y: mvMid.y - MV_ANT.y }), norm({ x: AXIS.x + 0.3, y: AXIS.y }), mvOpen, 0.1);

      // Durable LVAD: echogenic inflow cannula entering through the apex, pointing at the mitral valve.
      if (hm3) {
        const apex = add(BASE, AXIS, lv.length);
        const tip = add(apex, AXIS, -0.07);
        const tail = add(apex, AXIS, 0.05);
        const n = { x: SEPTAL.x * 0.018, y: SEPTAL.y * 0.018 };
        ctx.strokeStyle = "#f5f5f5";
        ctx.lineWidth = Math.max(1.5, size * 0.006);
        for (const k of [1, -1]) {
          ctx.beginPath();
          ctx.moveTo(...S(add(tail, n, k)));
          ctx.lineTo(...S(add(tip, n, k)));
          ctx.stroke();
        }
      }

      // Impella: echogenic double line from the aorta across the valve into the LV.
      if (imp) {
        const pos = imp.position;
        const depth = pos === "too_deep" ? 0.36 : pos === "in_aorta" ? -0.05 : 0.18; // inlet depth below annulus
        const toWall = pos === "inlet_against_wall" ? 0.7 : 0;
        // Inside the LV the catheter follows the cavity (from the valve towards the LV long axis),
        // so it stays within the chamber however small the LV gets.
        const inside = (d: number): P => {
          const dd = Math.min(d, lv.length * 0.85);
          const k = Math.min(1, dd / 0.12);
          const onAxis = add(add(BASE, AXIS, dd + 0.01), SEPTAL, lv.width * 0.25 + toWall * lv.width * 0.55 * k);
          return { x: avMid.x + (onAxis.x - avMid.x) * k, y: avMid.y + (onAxis.y - avMid.y) * k + (1 - k) * AXIS.y * dd };
        };
        const pts: P[] = [];
        for (let k = 0.5; k > 0; k -= 0.05) pts.push(add(avMid, AO_DIR, k));
        const tipDepth = depth + 0.07;
        for (let d = 0; d <= Math.max(0, tipDepth); d += 0.02) pts.push(inside(d));
        ctx.strokeStyle = "#f4f4f5";
        ctx.lineWidth = Math.max(1, size * 0.004);
        for (const off of [-0.006, 0.006]) {
          ctx.beginPath();
          pts.forEach((p, i) => {
            const q = add(p, { x: -AO_DIR.y, y: AO_DIR.x }, off);
            if (i === 0) ctx.moveTo(...S(q));
            else ctx.lineTo(...S(q));
          });
          ctx.stroke();
        }
        // Inlet window (bright hatch) and outlet in the aorta.
        const inlet = depth >= 0 ? inside(depth) : add(avMid, AO_DIR, -depth);
        const outlet = add(avMid, AO_DIR, Math.max(0.08, 0.14 - depth * 0.3));
        ctx.fillStyle = "#ffffff";
        for (const c of [inlet, outlet]) {
          const [x, y] = S(c);
          ctx.fillRect(x - 3, y - 3, 6, 6);
        }
        // Pigtail at the tip.
        const tip = depth >= 0 ? inside(Math.max(0, tipDepth)) : add(avMid, AO_DIR, -depth - 0.07);
        const [tx, ty] = S(tip);
        ctx.beginPath();
        ctx.arc(tx, ty, size * 0.014, 0, Math.PI * 1.6);
        ctx.stroke();
        if (suction) {
          ctx.fillStyle = "rgba(255,60,60,0.9)";
          ctx.font = "bold 11px ui-sans-serif, system-ui";
          const [ix, iy] = S(inlet);
          ctx.fillText("◀ inlet", ix + 8, iy + 4);
        }
      }

      ctx.restore(); // sector clip

      drawFrame();
      ctx.font = "bold 12px ui-sans-serif, system-ui";
      ctx.fillStyle = "rgba(255,255,255,0.7)";
      const label = (t: string, p: P) => {
        const [x, y] = S(p);
        ctx.fillText(t, x - 8, y + 4);
      };
      label("LA", laC);
      label("LV", add(BASE, AXIS, lv.length * 0.55));
      label("Ao", add(AO_ANNULUS, AO_DIR, 0.33));
      label("RV", add(rvC, SEPTAL, 0.02));

    };

    const ro = new ResizeObserver(resize);
    ro.observe(wrap);
    resize();
    raf = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, []);

  const hr = useSimStore((s) => s.readouts?.vitals?.heart_rate);
  return (
    <section className="overflow-hidden rounded-lg border border-white/20 bg-black text-white">
      <header className="flex items-center justify-between border-b border-white/10 px-3 py-2">
        <span className="text-sm font-bold tracking-wide">Echo · {VIEW_LABEL[view][1]}</span>
        <div className="flex items-center gap-2 text-xs">
          <span className="font-mono text-white/50">HR {hr ?? "--"}</span>
          {(["me_lax", "rv_io", "bicaval", "plax"] as const).map((v) => (
            <button
              key={v}
              onClick={() => setView(v)}
              className={`rounded px-2 py-1 font-semibold ${view === v ? "bg-sky-500 text-black" : "bg-white/10 hover:bg-white/20"}`}
            >
              {VIEW_LABEL[v][0]}
            </button>
          ))}
        </div>
      </header>
      <div ref={wrapRef} className="relative h-[420px] w-full">
        <canvas ref={canvasRef} className="absolute inset-0 h-full w-full" />
        <span className="pointer-events-none absolute bottom-1 right-2 text-[10px] text-white/35">Synthetic schematic echo · not to scale</span>
      </div>
    </section>
  );
}
