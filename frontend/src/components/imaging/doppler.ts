/**
 * Doppler and M-mode for the synthetic echo (TTE and TEE).
 *
 * Nothing here is a recorded clip: every Doppler signal is computed from the engine's live waveforms at
 * the shared playback position.
 *   - Blood velocities come from the valve and venous flows (mL/s) divided by an effective orifice area,
 *     after a short two-pole lag that stands in for the inertia of the blood column (the lumped model's
 *     flows are spikier than real transvalvular flow; the lag keeps the volume, so VTI x area = SV).
 *   - Regurgitant and shunt jets use the simplified Bernoulli equation on the model's own pressures:
 *     v = sqrt(dP / 4) m/s (MR: LV - LA, AR: aortic root - LV, TR: RV - RA, PR: PA - RV, VSD: LV - RV).
 *     Trace physiological TR / PR are always present when the gradient exists, so RVSP and PA diastolic
 *     pressure can be estimated as at the bedside; functional TR grows with RV dilation.
 *   - Tissue Doppler is the long-axis velocity of the annulus, from the rate of change of ventricular
 *     volume (MAPSE / TAPSE ~ long-axis shortening), so e' falls when the ventricle is big and stiff.
 *   - Devices add their own flows: microaxial pump (continuous, turbulent, LVOT / aortic root), durable
 *     LVAD inflow at the apex.
 * The measured velocity is the projection on the beam (no angle correction, as in cardiac echo), so a
 * poorly aligned cursor underestimates, and pulsed-wave Doppler aliases above its Nyquist limit, which
 * falls with the depth of the gate.
 */

import { waveforms, type Channel } from "@/lib/waveformBuffer";
import { add, clamp, lerp, norm, type P } from "./teeGeometry";

export type EchoMode = "2d" | "color" | "pw" | "cw" | "tdi" | "mmode";
export type SpectralMode = "pw" | "cw" | "tdi";

export const ECHO_MODES: { id: EchoMode; label: string; title: string }[] = [
  { id: "2d", label: "2D", title: "Two-dimensional (B-mode) only" },
  { id: "color", label: "Color", title: "Color flow Doppler (red toward the probe, blue away, mosaic = turbulence)" },
  { id: "pw", label: "PW", title: "Pulsed-wave Doppler at the sample gate (aliases above the Nyquist limit)" },
  { id: "cw", label: "CW", title: "Continuous-wave Doppler along the cursor (high velocities, jets)" },
  { id: "tdi", label: "TDI", title: "Tissue Doppler of the annulus (s', e', a')" },
  { id: "mmode", label: "M-mode", title: "M-mode along the cursor (TAPSE, MAPSE, LV dimensions, valve motion, IVC)" },
];

export type Signal =
  | "mv"
  | "lvot"
  | "av"
  | "tv"
  | "rvot"
  | "pv"
  | "pulmvein"
  | "hepatic"
  | "ivc"
  | "svc"
  | "tdi_lat"
  | "tdi_sept"
  | "tdi_rv"
  | "lvad"
  | "impella"
  | "vsd";

/** A place the sonographer can put the gate / cursor in the current view (scene coordinates). */
export interface Site {
  id: string;
  label: string;
  at: P;
  /** Forward-flow direction (or annular systolic motion toward the apex for TDI). */
  dir: P;
  signal?: Signal;
  modes: EchoMode[];
}

/** Colour-flow velocity field: a stroked path, full widths and velocities (cm/s along the path). */
export interface Jet {
  pts: P[];
  w: number[];
  v: number[];
  turb: number;
}

/** Slow context for the velocity functions. */
export interface DopplerCtx {
  hr: number;
  lvEdv: number;
  rvEdv: number;
  /** 0 normal .. 1 severely dilated RV (functional TR). */
  rvDilation: number;
  lvDevice: "impella" | "lvad" | null;
  /** Ultrasound frequency for Doppler (MHz): sets Doppler shift (sound) and the PW Nyquist limit. */
  f0: number;
}

interface Comp {
  /** cm/s along the site's forward direction. */
  v: number;
  amp: number;
  /** spectral half width, cm/s */
  spread: number;
  /** 0 = laminar (clear spectral window), 1 = filled (turbulent) */
  fill: number;
  click?: boolean;
  tissue?: boolean;
}

// ------------------------------------------------------------------ signals
const SR = () => waveforms.sampleRate;
const raw = (ch: Channel, i: number, fb = 0) => {
  const v = waveforms.at(ch, i);
  return Number.isNaN(v) ? fb : v;
};
/** Two-pole causal lag (inertia of the blood column), volume preserving. */
function smooth(ch: Channel, i: number, tau: number): number {
  const dt = 1 / SR();
  const a = dt / (tau + dt);
  const n = Math.ceil((8 * tau) / dt);
  let y1 = raw(ch, i - n);
  let y2 = y1;
  for (let k = i - n + 1; k <= i; k++) {
    y1 += a * (raw(ch, k) - y1);
    y2 += a * (y1 - y2);
  }
  return y2;
}
/** Simplified Bernoulli: cm/s from a pressure difference (mmHg). */
export const bernoulli = (dp: number) => 100 * Math.sqrt(Math.max(0, dp) / 4);

// effective orifice areas (cm2)
const A_MV = 5.0;
const A_LVOT = 4.0; // LVOT diameter 2.26 cm
const A_AV = 3.4;
const A_TV = 6.5;
const A_RVOT = 4.2;
const A_PV = 3.4;
const A_PULMV = 7.0;
const LVOT_D = 2 * Math.sqrt(A_LVOT / Math.PI);

/**
 * Atrioventricular inflow velocity: the leaflets open further the more flow they carry (the effective
 * orifice grows ~ sqrt(flow) up to the full area), so low-flow phases (diastasis, atrial kick) run at a
 * higher velocity per mL/s than the early filling wave.
 */
function inflowVelocity(q: number, area: number, qFull: number): number {
  if (q <= 0) return 0;
  return q / (area * Math.min(1, Math.sqrt(Math.max(q, 4) / qFull)));
}

function click(ch: Channel, i: number): boolean {
  return raw(ch, i) > 2 !== raw(ch, i - 1) > 2;
}

function mrComp(i: number): Comp | null {
  const q = raw("mrf", i);
  if (q < 3) return null;
  const v = bernoulli(raw("lvp", i) - raw("lap", i, 10));
  if (v < 30) return null;
  return { v: -v, amp: clamp(0.4 + q / 220, 0.4, 1), spread: 10 + 0.04 * v, fill: 0.6 };
}
function arComp(i: number): Comp | null {
  const q = raw("aof", i);
  if (q > -2) return null;
  const v = bernoulli(raw("aop", i, 70) - raw("lvp", i));
  if (v < 30) return null;
  return { v: -v, amp: clamp(0.4 + -q / 160, 0.4, 1), spread: 10 + 0.04 * v, fill: 0.6 };
}
function trComp(i: number, cx: DopplerCtx): Comp | null {
  if (raw("tvf", i) > 1) return null;
  const v = bernoulli(raw("rvp", i) - raw("cvp", i));
  if (v < 60) return null;
  return { v: -v, amp: 0.22 + 0.75 * cx.rvDilation, spread: 8 + 0.035 * v, fill: 0.45 + 0.4 * cx.rvDilation };
}
function prComp(i: number): Comp | null {
  if (raw("pvf", i) > 1) return null;
  const v = bernoulli(raw("pap", i) - raw("rvp", i));
  if (v < 40) return null;
  return { v: -v, amp: 0.2, spread: 8 + 0.04 * v, fill: 0.4 };
}
function deviceComp(i: number, cx: DopplerCtx, area: number, turb: number): Comp | null {
  const q = raw("lvdev", i);
  if (q < 5) return null;
  const v = q / area;
  return { v, amp: 0.85, spread: 5 + 0.05 * v + turb * 0.3 * v, fill: turb };
}
function tdi(ch: Channel, i: number, edv: number, lengthCm: number, k: number): number {
  const dv = (smooth(ch, i, 0.012) - smooth(ch, i - 1, 0.012)) * SR();
  return (-dv * lengthCm * k) / Math.max(40, edv);
}

/** All spectral components at sample i (forward-signed). PW sees only the gate; CW the whole line. */
export function components(sig: Signal, mode: SpectralMode, i: number, cx: DopplerCtx): Comp[] {
  const out: Comp[] = [];
  const push = (c: Comp | null) => c && out.push(c);
  const flow = (v: number, amp = 1, fill = 0.05) => ({ v, amp, spread: 5 + 0.06 * Math.abs(v), fill });
  switch (sig) {
    case "mv": {
      const v = inflowVelocity(smooth("mvf", i, 0.04), A_MV, 420);
      if (v > 2) out.push(flow(v));
      push(mrComp(i));
      if (mode === "pw" && click("mvf", i)) out.push({ v: 0, amp: 0.8, spread: 0, fill: 0, click: true });
      break;
    }
    case "lvot":
    case "av": {
      const v = smooth("aof", i, mode === "cw" ? 0.03 : 0.04) / (sig === "av" ? A_AV : A_LVOT);
      if (v > 2) out.push(flow(v, 1, mode === "cw" ? 0.25 : 0.05));
      push(arComp(i));
      if (cx.lvDevice === "impella") push(deviceComp(i, cx, sig === "av" ? 0.55 : 3.0, sig === "av" ? 0.9 : 0.6));
      if (click("aof", i) || (mode === "pw" && click("mvf", i))) out.push({ v: 0, amp: 0.7, spread: 0, fill: 0, click: true });
      break;
    }
    case "impella":
      push(deviceComp(i, cx, 0.55, 0.9));
      push(arComp(i));
      break;
    case "tv": {
      const v = inflowVelocity(smooth("tvf", i, 0.04), A_TV, 380);
      if (v > 2) out.push(flow(v));
      if (mode === "cw" || cx.rvDilation > 0.3) push(trComp(i, cx));
      if (mode === "pw" && click("tvf", i)) out.push({ v: 0, amp: 0.6, spread: 0, fill: 0, click: true });
      break;
    }
    case "rvot":
    case "pv": {
      const v = smooth("pvf", i, mode === "cw" ? 0.03 : 0.04) / (sig === "pv" ? A_PV : A_RVOT);
      if (v > 2) out.push(flow(v, 1, mode === "cw" ? 0.25 : 0.05));
      if (mode === "cw") push(prComp(i)); // trace PR: the PW gate below the valve is outside it
      if (click("pvf", i)) out.push({ v: 0, amp: 0.6, spread: 0, fill: 0, click: true });
      break;
    }
    case "pulmvein": {
      const v = smooth("pvin", i, 0.03) / A_PULMV;
      if (Math.abs(v) > 2) out.push({ ...flow(v, 0.8), spread: 4 + 0.08 * Math.abs(v) });
      break;
    }
    case "hepatic":
    case "ivc":
    case "svc": {
      const k = sig === "hepatic" ? 0.3 / 1.5 : sig === "ivc" ? 0.65 / 3.4 : 0.35 / 1.8;
      const v = smooth("svin", i, 0.04) * k;
      if (Math.abs(v) > 2) out.push({ ...flow(v, 0.75), spread: 4 + 0.1 * Math.abs(v) });
      break;
    }
    case "tdi_lat":
    case "tdi_sept":
    case "tdi_rv": {
      const v = sig === "tdi_rv" ? tdi("rvv", i, cx.rvEdv, 8.0, 0.24) : tdi("lvv", i, cx.lvEdv, 8.5, sig === "tdi_lat" ? 0.21 : 0.155);
      out.push({ v, amp: 1, spread: 1.2 + 0.07 * Math.abs(v), fill: 0.1, tissue: true });
      break;
    }
    case "lvad":
      if (cx.lvDevice === "lvad") push(deviceComp(i, cx, 1.6, 0.08));
      break;
    case "vsd": {
      const q = raw("vsdf", i);
      if (Math.abs(q) > 3) {
        const v = q > 0 ? bernoulli(raw("lvp", i) - raw("rvp", i)) : -bernoulli(raw("rvp", i) - raw("lvp", i));
        out.push({ v, amp: clamp(0.4 + Math.abs(q) / 150, 0.4, 1), spread: 10 + 0.05 * Math.abs(v), fill: 0.7 });
      }
      break;
    }
  }
  return out;
}

/** Default display range (cm/s) on the side of forward flow and of reverse flow. */
export function defaultRange(sig: Signal, mode: SpectralMode): [number, number] {
  if (mode === "tdi") return [20, 20];
  const cw = mode === "cw";
  switch (sig) {
    case "mv":
      return cw ? [160, 560] : [140, 50];
    case "lvot":
      return [160, 60];
    case "av":
      return [250, 450];
    case "impella":
      return [400, 150];
    case "tv":
      return cw ? [100, 420] : [90, 40];
    case "rvot":
      return [120, 50];
    case "pv":
      return [180, 320];
    case "pulmvein":
      return [100, 60];
    case "hepatic":
    case "ivc":
    case "svc":
      return [80, 60];
    case "lvad":
      return [200, 60];
    case "vsd":
      return [500, 120];
    default:
      return [120, 60];
  }
}

/** Highest PW velocity before aliasing at a gate depth (cm): c^2 / (8 f0 d). */
export function pwNyquist(depthCm: number, f0MHz: number): number {
  const c = 154000; // cm/s
  return (c * c) / (8 * f0MHz * 1e6 * Math.max(2, depthCm));
}

// ------------------------------------------------------------------ instantaneous flows for colour
export interface FlowNow {
  mv: number;
  mr: number;
  mrAmp: number;
  lvot: number;
  ar: number;
  arAmp: number;
  tv: number;
  tr: number;
  trAmp: number;
  rvot: number;
  pr: number;
  pvein: number;
  caval: number;
  /** LV device flow, cm/s at a microaxial outlet (impella) or LVAD inflow (lvad) */
  dev: number;
  devKind: "impella" | "lvad" | null;
  vsd: number;
  vsdAmp: number;
}

export function flowNow(i: number, cx: DopplerCtx): FlowNow {
  const mr = mrComp(i);
  const ar = arComp(i);
  const tr = trComp(i, cx);
  const pr = prComp(i);
  const q = raw("lvdev", i);
  const vq = raw("vsdf", i);
  return {
    mv: inflowVelocity(smooth("mvf", i, 0.04), A_MV, 420),
    mr: mr ? -mr.v : 0,
    mrAmp: mr ? mr.amp : 0,
    lvot: Math.max(0, smooth("aof", i, 0.04) / A_LVOT),
    ar: ar ? -ar.v : 0,
    arAmp: ar ? ar.amp : 0,
    tv: inflowVelocity(smooth("tvf", i, 0.04), A_TV, 380),
    tr: tr ? -tr.v : 0,
    trAmp: tr ? tr.amp : 0,
    rvot: Math.max(0, smooth("pvf", i, 0.04) / A_RVOT),
    pr: pr ? -pr.v : 0,
    pvein: smooth("pvin", i, 0.03) / A_PULMV,
    caval: smooth("svin", i, 0.04) * 0.2,
    dev: q > 5 ? q / (cx.lvDevice === "lvad" ? 1.6 : 0.55) : 0,
    devKind: cx.lvDevice,
    vsd: Math.abs(vq) > 3 ? (vq > 0 ? bernoulli(raw("lvp", i) - raw("rvp", i)) : -bernoulli(raw("rvp", i) - raw("lvp", i))) : 0,
    vsdAmp: clamp(Math.abs(vq) / 150, 0, 1),
  };
}

// ------------------------------------------------------------------ colour-flow geometry
/** Inflow across an atrioventricular valve: convergence in the atrium, orifice, fan into the ventricle. */
export function inflowJet(orifice: P, dir: P, width: number, len: number, v: number, cm: number): Jet | null {
  if (v < 8) return null;
  const d = norm(dir);
  return {
    pts: [add(orifice, d, -1.8 * cm), add(orifice, d, -0.8 * cm), orifice, add(orifice, d, len * 0.3), add(orifice, d, len * 0.65), add(orifice, d, len)],
    w: [width * 1.7, width * 1.2, width, width * 1.15, width * 1.4, width * 1.5],
    v: [0.22, 0.55, 1, 0.85, 0.5, 0.18].map((k) => k * v),
    turb: 0,
  };
}

/** Outflow: from the ventricle through the outflow tract and valve into the great vessel. */
export function outflowJet(from: P, orifice: P, dir: P, width: number, len: number, v: number, cm: number): Jet | null {
  if (v < 8) return null;
  const d = norm(dir);
  return {
    pts: [from, lerp(from, orifice, 0.55), orifice, add(orifice, d, len * 0.5), add(orifice, d, len)],
    w: [width * 1.8, width * 1.25, width, width * 1.05, width * 1.1].map((x) => Math.max(x, 0.3 * cm)),
    v: [0.3, 0.7, 1, 0.92, 0.75].map((k) => k * v),
    turb: 0,
  };
}

/** Regurgitant / shunt jet: proximal flow convergence (PISA), vena contracta, turbulent jet. */
export function regurgJet(orifice: P, dir: P, v: number, amp: number, maxLen: number, cm: number): Jet[] {
  if (v < 40 || amp <= 0) return [];
  const d = norm(dir);
  const L = maxLen * clamp(0.3 + 0.7 * amp, 0.25, 1);
  const r = (0.5 + 0.9 * amp) * cm;
  return [
    {
      pts: [add(orifice, d, -r), add(orifice, d, -r * 0.55), add(orifice, d, -r * 0.2), orifice],
      w: [2 * r, 1.3 * r, 0.7 * r, 0.3 * cm],
      v: [25, 55, 140, Math.min(v, 300)],
      turb: 0,
    },
    {
      pts: [orifice, add(orifice, d, L * 0.25), add(orifice, d, L * 0.6), add(orifice, d, L)],
      w: [0.3 * cm, (0.5 + 0.9 * amp) * cm, (0.8 + 1.6 * amp) * cm, (0.6 + 1.4 * amp) * cm],
      v: [v, 0.75 * v, 0.45 * v, 0.2 * v],
      turb: 1,
    },
  ];
}

/** Post-infarct ventricular septal defect in one imaging plane. */
export interface SeptalDefect {
  /** Openings on the LV and RV surfaces of the septum. */
  lv: P;
  rv: P;
  /** Direction of a left-to-right jet leaving the RV opening. */
  jet: P;
  /** Width of the defect, scene units. */
  size: number;
}

/** Defect width in cm from the engine's severity (0.7 = 1.8 cm). */
export const defectCm = (severity: number) => 2.15 * Math.sqrt(clamp(severity, 0, 1));

/** `n`: across the septum toward the RV; `lean`: how the torn track runs obliquely along the septum. */
export function septalDefect(at: P, n: P, wall: number, lean: P, severity: number, cm: number): SeptalDefect | undefined {
  if (severity <= 0) return undefined;
  const t = norm(add(n, lean));
  return { lv: at, rv: add(at, t, wall / Math.max(0.5, t.x * n.x + t.y * n.y)), jet: t, size: defectCm(severity) * cm };
}

/** Tear in the septum: a blood-filled track with ragged, slightly bright edges. */
export function paintDefect(g: CanvasRenderingContext2D, d: SeptalDefect, toPx: (p: P) => [number, number], pxPerUnit: number, cm: number, blood: string, edge: string) {
  const a = add(d.lv, d.jet, -0.25 * cm);
  const b = add(d.rv, d.jet, 0.25 * cm);
  const side = { x: -d.jet.y, y: d.jet.x };
  const half = d.size / 2;
  const mid = add(lerp(a, b, 0.5), side, 0.12 * cm);
  g.beginPath();
  [add(a, side, half * 1.1), add(mid, side, half * 0.85), add(b, side, half), add(b, side, -half), add(mid, side, -half * 0.8), add(a, side, -half * 1.15)].forEach((p, i) => (i === 0 ? g.moveTo(...toPx(p)) : g.lineTo(...toPx(p))));
  g.closePath();
  g.fillStyle = blood;
  g.fill();
  g.strokeStyle = edge;
  g.lineCap = "round";
  g.lineWidth = 0.09 * cm * pxPerUnit;
  for (const s of [-1, 1]) {
    g.beginPath();
    g.moveTo(...toPx(add(d.lv, side, s * half * 1.1)));
    g.lineTo(...toPx(add(mid, side, s * half * 0.84)));
    g.lineTo(...toPx(add(d.rv, side, s * half)));
    g.stroke();
  }
}

/** Shunt through the defect: convergence on the high-pressure side, fast core in the track, turbulent jet beyond. */
export function shuntJet(d: SeptalDefect | undefined, v: number, amp: number, maxLen: number, cm: number): Jet[] {
  if (!d || Math.abs(v) < 25) return [];
  const speed = Math.abs(v);
  const [from, to] = v > 0 ? [d.lv, d.rv] : [d.rv, d.lv];
  const dir = v > 0 ? d.jet : { x: -d.jet.x, y: -d.jet.y };
  const L = maxLen * clamp(0.45 + 0.55 * amp, 0.45, 1);
  const core = Math.max(0.45 * cm, d.size * clamp(0.45 + 0.4 * amp, 0.45, 0.85));
  const r = d.size * (0.5 + 0.45 * amp);
  return [
    { pts: [add(from, dir, -r), add(from, dir, -r * 0.45), from], w: [1.9 * r, 1.4 * r, core], v: [30, 70, Math.min(speed, 220)], turb: 0 },
    {
      pts: [from, to, add(to, dir, L * 0.3), add(to, dir, L * 0.65), add(to, dir, L)],
      w: [core, core, core * 1.35, core * 1.9, core * 1.7],
      v: [speed, speed, 0.8 * speed, 0.5 * speed, 0.22 * speed],
      turb: 1,
    },
  ];
}

/** Continuous device jet (microaxial outlet in the aortic root, cannula inflow), turbulent. */
export function deviceJet(from: P, dir: P, v: number, len: number, width: number, turb: number): Jet | null {
  if (v < 8) return null;
  const d = norm(dir);
  return {
    pts: [from, add(from, d, len * 0.35), add(from, d, len * 0.7), add(from, d, len)],
    w: [width, width * 1.5, width * 2.1, width * 2.4],
    v: [v, 0.75 * v, 0.45 * v, 0.2 * v],
    turb,
  };
}

/** Paint jets into the colour-flow velocity map (identity transform, map pixels). */
export function paintJets(g: CanvasRenderingContext2D, jets: Jet[], toPx: (p: P) => [number, number], pxPerUnit: number, vScale: number) {
  g.lineCap = "round";
  g.lineJoin = "round";
  // wide slow layer first, then the faster core over it (parabolic profile across the jet)
  for (const [wf, vf] of [
    [1, 0.5],
    [0.62, 0.8],
    [0.3, 1],
  ]) {
    for (const j of jets) {
      for (let k = 0; k < j.pts.length - 1; k++) {
        const [ax, ay] = toPx(j.pts[k]);
        const [bx, by] = toPx(j.pts[k + 1]);
        const l = Math.hypot(bx - ax, by - ay) || 1;
        const sp = ((j.v[k] + j.v[k + 1]) / 2) * vf;
        const R = clamp(Math.round(128 + ((bx - ax) / l) * (sp / vScale)), 1, 255);
        const G = clamp(Math.round(128 + ((by - ay) / l) * (sp / vScale)), 1, 255);
        g.strokeStyle = `rgb(${R},${G},${Math.round(j.turb * 255)})`;
        g.lineWidth = Math.max(1.5, ((j.w[k] + j.w[k + 1]) / 2) * wf * pxPerUnit);
        g.beginPath();
        g.moveTo(ax, ay);
        g.lineTo(bx, by);
        g.stroke();
      }
    }
  }
}

// ------------------------------------------------------------------ spectral strip
export interface SpectralSetup {
  sig: Signal;
  mode: SpectralMode;
  /** measured (toward the probe) = forward velocity x proj */
  proj: number;
  /** cm/s at the top (toward) and bottom (away) of the display */
  top: number;
  bottom: number;
  gainDb: number;
  seconds: number;
}

function noiseTable(n: number, seed: number): Float32Array {
  let x = seed >>> 0 || 1;
  const r = () => {
    x ^= x << 13;
    x ^= x >>> 17;
    x ^= x << 5;
    return ((x >>> 0) + 0.5) / 4294967296;
  };
  const t = new Float32Array(n);
  for (let i = 0; i < n; i++) t[i] = Math.sqrt(-2 * Math.log(r())) * 0.8; // Rayleigh, mean ~1
  return t;
}
const NOISE = typeof window === "undefined" ? new Float32Array(1) : noiseTable(65536, 991);

/** Scrolling (sweep) spectral display, one column per half sample. */
export class SpectralStrip {
  readonly rows = 200;
  cols = 600;
  canvas: HTMLCanvasElement;
  private ctx: CanvasRenderingContext2D;
  private img: ImageData;
  private lastIdx = -1;
  private key = "";
  private nz = 0;
  /** intensity of the newest column, per row (for Doppler sound) */
  readonly lastCol = new Float32Array(200);
  setup: SpectralSetup | null = null;

  constructor() {
    this.canvas = document.createElement("canvas");
    this.canvas.width = this.cols;
    this.canvas.height = this.rows;
    this.ctx = this.canvas.getContext("2d")!;
    this.img = this.ctx.createImageData(this.cols, this.rows);
    this.clear();
  }

  clear() {
    const d = this.img.data;
    for (let i = 0; i < d.length; i += 4) {
      d[i] = d[i + 1] = d[i + 2] = 0;
      d[i + 3] = 255;
    }
    this.lastIdx = -1;
  }

  /** x (0..1) of sample i on the sweep. */
  xOf(i: number): number {
    return ((i * 2) % this.cols) / this.cols;
  }

  update(idx: number, s: SpectralSetup, cx: DopplerCtx) {
    const cols = Math.round(s.seconds * SR() * 2);
    const key = `${s.sig}|${s.mode}|${s.top.toFixed(0)}|${s.bottom.toFixed(0)}|${Math.sign(s.proj)}|${cols}`;
    if (cols !== this.cols) {
      this.cols = cols;
      this.canvas.width = cols;
      this.img = this.ctx.createImageData(cols, this.rows);
      this.key = "";
    }
    if (key !== this.key) {
      this.key = key;
      this.clear();
    }
    this.setup = s;
    if (this.lastIdx < 0 || idx - this.lastIdx > cols / 2 || idx < this.lastIdx) this.lastIdx = idx - 1;
    for (let i = this.lastIdx + 1; i <= idx; i++) this.column(i, s, cx);
    this.lastIdx = Math.max(this.lastIdx, idx);
    this.ctx.putImageData(this.img, 0, 0);
  }

  private column(i: number, s: SpectralSetup, cx: DopplerCtx) {
    const comps = components(s.sig, s.mode, i, cx);
    const range = s.top + s.bottom;
    const alias = s.mode !== "cw";
    const G = (s.mode === "tdi" ? 1.1 : 2.4) * Math.pow(10, s.gainDb / 20);
    const wf = s.mode === "tdi" ? 0.8 : s.mode === "cw" ? 0.06 * range : 0.035 * range;
    const rows = this.rows;
    const d = this.img.data;
    for (let half = 0; half < 2; half++) {
      const x = (i * 2 + half) % this.cols;
      for (let r = 0; r < rows; r++) {
        const u0 = s.top - ((r + 0.5) / rows) * range;
        let I = 0;
        for (let k = alias ? -2 : 0; k <= (alias ? 2 : 0); k++) {
          const u = u0 + k * range;
          for (const c of comps) {
            if (c.click) {
              if (k === 0) I += c.amp * Math.exp(-Math.abs(u) / (0.3 * range));
              continue;
            }
            const vm = c.v * s.proj;
            const sd = Math.max(1, c.spread);
            const e = (u - vm) / sd;
            I += c.amp * Math.exp(-e * e);
            const q = vm !== 0 ? u / vm : -1;
            if (q > 0 && q < 1) {
              const fill = s.mode === "cw" ? Math.max(c.fill, 0.5) : c.fill;
              I += c.amp * fill * (0.25 + 0.75 * q * q);
            }
          }
        }
        const au = Math.abs(u0);
        if (au < wf) I *= (au / wf) ** 2;
        this.nz = (this.nz + 7919) & 65535;
        const n = NOISE[(this.nz + r * 31) & 65535];
        const bg = 0.012 * NOISE[(this.nz * 3 + r) & 65535];
        const val = 1 - Math.exp(-(I * n + bg) * G);
        const o = (r * this.cols + x) * 4;
        const c = Math.round(255 * Math.min(1, val));
        d[o] = c;
        d[o + 1] = c;
        d[o + 2] = c;
        if (half === 1) this.lastCol[r] = I;
      }
      // erase bar just ahead of the sweep
      for (let g = 1; g <= 6; g++) {
        const xe = (x + g) % this.cols;
        for (let r = 0; r < rows; r++) {
          const o = (r * this.cols + xe) * 4;
          d[o] = d[o + 1] = d[o + 2] = 0;
        }
      }
    }
  }
}

// ------------------------------------------------------------------ M-mode strip
export class MmodeStrip {
  readonly rows = 300;
  cols = 600;
  canvas: HTMLCanvasElement;
  private ctx: CanvasRenderingContext2D;
  private img: ImageData;
  private lastIdx = -1;
  private prev: Float32Array | null = null;
  private key = "";

  constructor() {
    this.canvas = document.createElement("canvas");
    this.canvas.width = this.cols;
    this.canvas.height = this.rows;
    this.ctx = this.canvas.getContext("2d")!;
    this.img = this.ctx.createImageData(this.cols, this.rows);
    this.clear();
  }
  clear() {
    const d = this.img.data;
    for (let i = 0; i < d.length; i += 4) {
      d[i] = d[i + 1] = d[i + 2] = 0;
      d[i + 3] = 255;
    }
    this.lastIdx = -1;
    this.prev = null;
  }
  xOf(i: number): number {
    return (Math.round(i * 2) % this.cols) / this.cols;
  }
  /** line: display values (0..1) from the probe to the full depth along the cursor. */
  update(idx: number, line: Float32Array, seconds: number, key: string) {
    const cols = Math.round(seconds * SR() * 2);
    if (cols !== this.cols) {
      this.cols = cols;
      this.canvas.width = cols;
      this.img = this.ctx.createImageData(cols, this.rows);
      this.key = "";
    }
    if (key !== this.key) {
      this.key = key;
      this.clear();
    }
    const i1 = Math.floor(idx * 2);
    if (this.lastIdx < 0 || i1 - this.lastIdx > cols / 2 || i1 < this.lastIdx) this.lastIdx = i1 - 1;
    const prev = this.prev ?? line;
    const n = i1 - this.lastIdx;
    const d = this.img.data;
    const ns = line.length;
    for (let c = 1; c <= n; c++) {
      const t = c / n;
      const x = (this.lastIdx + c) % this.cols;
      for (let r = 0; r < this.rows; r++) {
        const k = Math.min(ns - 1, Math.floor(((r + 0.5) / this.rows) * ns));
        const v = prev[k] * (1 - t) + line[k] * t;
        const o = (r * this.cols + x) * 4;
        const g = 255 * Math.pow(Math.max(0, Math.min(1, v)), 1.35);
        d[o] = g;
        d[o + 1] = g * 0.985;
        d[o + 2] = g * 0.95;
      }
      for (let g = 1; g <= 5; g++) {
        const xe = (x + g) % this.cols;
        for (let r = 0; r < this.rows; r++) {
          const o = (r * this.cols + xe) * 4;
          d[o] = d[o + 1] = d[o + 2] = 0;
        }
      }
    }
    this.lastIdx = i1;
    this.prev = line.slice();
    this.ctx.putImageData(this.img, 0, 0);
  }
}

// ------------------------------------------------------------------ measurements (last complete beat)
export interface Measurement {
  lines: string[];
  marks: { i: number; v: number; label: string }[];
}

/** Last two R waves on the monitor ECG (indices), or null. */
function lastBeat(idx: number, hr: number): [number, number] | null {
  const span = Math.round(SR() * 3);
  let mx = 0;
  for (let k = 0; k < span; k++) mx = Math.max(mx, raw("ecg", idx - k));
  const peaks: number[] = [];
  const thr = 0.55 * mx;
  const refractory = Math.round(SR() * 0.25);
  for (let k = 4; k < span; k++) {
    const i = idx - k;
    const v = raw("ecg", i);
    if (mx > 0.2 && v > thr && v >= raw("ecg", i - 1) && v > raw("ecg", i + 1)) {
      if (peaks.length && peaks[peaks.length - 1] - i < refractory) continue;
      peaks.push(i);
      if (peaks.length === 2) break;
    }
  }
  if (peaks.length === 2) return [peaks[1], peaks[0]];
  const n = Math.round((SR() * 60) / Math.max(30, hr || 75));
  return [idx - 6 - n, idx - 6];
}

const ms = (n: number) => `${Math.round((n / SR()) * 1000)} ms`;
const mps = (v: number) => `${(Math.abs(v) / 100).toFixed(2)} m/s`;

export function measure(sig: Signal, mode: SpectralMode, idx: number, cx: DopplerCtx): Measurement {
  const beat = lastBeat(idx, cx.hr);
  const out: Measurement = { lines: [], marks: [] };
  if (!beat) return out;
  const [i0, i1] = beat;
  const n = i1 - i0;
  if (n < 10) return out;
  // main forward component and the jet (largest |v| reverse) per sample
  const fwd: number[] = [];
  const rev: number[] = [];
  for (let i = i0; i <= i1; i++) {
    const cs = components(sig, mode, i, cx).filter((c) => !c.click);
    let f = 0;
    let r = 0;
    for (const c of cs) {
      if (c.tissue) {
        f = c.v;
        continue;
      }
      if (c.v > f) f = c.v;
      if (c.v < r) r = c.v;
    }
    fwd.push(f);
    rev.push(r);
  }
  const argmax = (a: number[], s = 0, e = a.length) => {
    let b = s;
    for (let k = s; k < e; k++) if (a[k] > a[b]) b = k;
    return b;
  };
  const argmin = (a: number[], s = 0, e = a.length) => {
    let b = s;
    for (let k = s; k < e; k++) if (a[k] < a[b]) b = k;
    return b;
  };
  const vti = (a: number[]) => a.reduce((s, v) => s + Math.max(0, v), 0) / SR();
  const mark = (k: number, v: number, label: string) => out.marks.push({ i: i0 + k, v, label });
  /** E and A peaks of an inflow trace: last two separated maxima in diastole. */
  const ea = (a: number[]) => {
    const peaks: number[] = [];
    for (let k = 2; k < a.length - 2; k++) if (a[k] > 12 && a[k] >= a[k - 1] && a[k] > a[k + 1] && a[k] >= a[k - 2] && a[k] > a[k + 2]) peaks.push(k);
    if (!peaks.length) return null;
    const e = peaks.reduce((b, k) => (a[k] > a[b] ? k : b), peaks[0]);
    let A: number | null = null;
    for (const k of peaks) {
      if (k <= e + Math.round(SR() * 0.08)) continue;
      let lo = Infinity;
      for (let j = e; j <= k; j++) lo = Math.min(lo, a[j]);
      if (lo < 0.85 * Math.min(a[e], a[k])) A = A === null || a[k] > a[A] ? k : A;
    }
    let dt: number | null = null;
    for (let j = e; j < a.length; j++)
      if (a[j] <= a[e] * 0.5) {
        dt = 2 * (j - e);
        break;
      }
    return { e, A, dt };
  };
  switch (sig) {
    case "mv":
    case "tv": {
      const r = ea(fwd);
      const name = sig === "mv" ? "" : "TV ";
      if (r) {
        mark(r.e, fwd[r.e], "E");
        let l = `${name}E ${mps(fwd[r.e])}`;
        if (r.A !== null) {
          mark(r.A, fwd[r.A], "A");
          l += ` · A ${mps(fwd[r.A])} · E/A ${(fwd[r.e] / fwd[r.A]).toFixed(1)}`;
        } else l += " · A not seen";
        if (r.dt !== null && sig === "mv") l += ` · DT ${ms(r.dt)}`;
        out.lines.push(l);
      }
      const j = argmin(rev);
      if (rev[j] < -60) {
        mark(j, rev[j], sig === "mv" ? "MR" : "TR");
        const g = 4 * (rev[j] / 100) ** 2;
        out.lines.push(sig === "mv" ? `MR Vmax ${mps(rev[j])} · LV–LA ${Math.round(g)} mmHg` : `TR Vmax ${mps(rev[j])} · RV–RA ${Math.round(g)} mmHg (RVSP = ${Math.round(g)} + RAP)`);
      } else if (sig === "tv" && mode === "cw") out.lines.push("No measurable TR envelope");
      break;
    }
    case "lvot":
    case "av":
    case "rvot":
    case "pv": {
      const left = sig === "lvot" || sig === "av";
      const k = argmax(fwd);
      if (fwd[k] > 8) {
        mark(k, fwd[k], "Vmax");
        const t = vti(fwd);
        let l = `${sig === "lvot" ? "LVOT" : sig === "av" ? "AV" : sig === "rvot" ? "RVOT" : "PV"} Vmax ${mps(fwd[k])} · VTI ${t.toFixed(1)} cm`;
        if (sig === "lvot") {
          const sv = t * A_LVOT;
          l += ` · SV ≈ ${Math.round(sv)} mL (LVOT ${LVOT_D.toFixed(1)} cm) · CO ≈ ${((sv * cx.hr) / 1000).toFixed(1)} L/min`;
        }
        if (sig === "av") l += ` · peak PG ${Math.round(4 * (fwd[k] / 100) ** 2)} mmHg`;
        out.lines.push(l);
      } else out.lines.push(left ? "No forward flow across the aortic valve this beat" : "No forward flow across the pulmonic valve this beat");
      if (left && cx.lvDevice === "impella") out.lines.push("Continuous turbulent device flow (microaxial pump)");
      const j = argmin(rev);
      if (rev[j] < -50) {
        mark(j, rev[j], left ? "AR" : "PR");
        if (left) {
          let h = j;
          while (h < rev.length - 1 && rev[h] < rev[j] / Math.SQRT2) h++;
          out.lines.push(`AR peak ${mps(rev[j])} · PHT ${ms(h - j)}`);
        } else {
          const ed = rev[Math.max(0, rev.length - 3)];
          out.lines.push(`PR early ${mps(rev[j])}${ed < -30 ? ` · end-diastolic ${mps(ed)} (PA–RV ${Math.round(4 * (ed / 100) ** 2)} mmHg)` : ""}`);
        }
      }
      break;
    }
    case "pulmvein":
    case "hepatic":
    case "ivc":
    case "svc": {
      const half = Math.round(n * 0.5);
      const s = argmax(fwd, 0, half);
      const dd = argmax(fwd, half);
      const a = argmin(rev);
      if (fwd[s] > 3) mark(s, fwd[s], "S");
      if (fwd[dd] > 3) mark(dd, fwd[dd], "D");
      let l = `S ${mps(fwd[s])} · D ${mps(fwd[dd])}`;
      if (fwd[dd] > 3) l += ` · S/D ${(fwd[s] / fwd[dd]).toFixed(1)}`;
      if (rev[a] < -3) {
        mark(a, rev[a], sig === "pulmvein" ? "Ar" : "a");
        l += ` · ${sig === "pulmvein" ? "Ar" : "reversal"} ${mps(rev[a])}`;
      }
      out.lines.push(l);
      break;
    }
    case "tdi_lat":
    case "tdi_sept":
    case "tdi_rv": {
      const s = argmax(fwd);
      const half = Math.min(fwd.length, s + Math.round(n * 0.45));
      const e = argmin(fwd, s, half);
      const a = argmin(fwd, half);
      mark(s, fwd[s], "s'");
      mark(e, fwd[e], "e'");
      let l = `s' ${Math.abs(fwd[s]).toFixed(1)} cm/s · e' ${Math.abs(fwd[e]).toFixed(1)} cm/s`;
      if (fwd[a] < -1) {
        mark(a, fwd[a], "a'");
        l += ` · a' ${Math.abs(fwd[a]).toFixed(1)} cm/s`;
      }
      out.lines.push(l);
      if (sig !== "tdi_rv") {
        let E = 0;
        for (let i = i0; i <= i1; i++) for (const c of components("mv", "pw", i, cx)) if (!c.click && c.v > E) E = c.v;
        if (E > 10 && Math.abs(fwd[e]) > 0.5) out.lines.push(`E/e' ${(E / Math.abs(fwd[e])).toFixed(0)} (mitral E ${mps(E)})`);
      }
      break;
    }
    case "lvad":
    case "impella": {
      const k = argmax(fwd);
      let lo = Infinity;
      for (const v of fwd) lo = Math.min(lo, v);
      if (fwd[k] > 5) {
        mark(k, fwd[k], "peak");
        out.lines.push(`${sig === "lvad" ? "Inflow cannula" : "Pump outlet"} peak ${mps(fwd[k])} · trough ${mps(Math.max(0, lo))}`);
      } else out.lines.push("No device flow detected");
      break;
    }
    case "vsd": {
      const k = argmax(fwd);
      if (fwd[k] > 30) {
        mark(k, fwd[k], "VSD");
        out.lines.push(`VSD peak ${mps(fwd[k])} · LV–RV ${Math.round(4 * (fwd[k] / 100) ** 2)} mmHg`);
      } else out.lines.push("No shunt flow detected");
      break;
    }
  }
  return out;
}

// ------------------------------------------------------------------ display helpers
/** Draw a spectral strip with its baseline, velocity scale, ECG and measurement calipers. */
export function drawSpectral(c: CanvasRenderingContext2D, strip: SpectralStrip, rect: { x: number; y: number; w: number; h: number }, idx: number, m: Measurement | null) {
  const s = strip.setup;
  if (!s) return;
  const { x, y, w, h } = rect;
  const sh = h - 30; // ECG band below
  c.imageSmoothingEnabled = true;
  c.drawImage(strip.canvas, x, y, w, sh);
  const range = s.top + s.bottom;
  const vy = (v: number) => y + ((s.top - v) / range) * sh;
  c.strokeStyle = "rgba(150,200,255,0.55)";
  c.lineWidth = 1;
  c.beginPath();
  c.moveTo(x, vy(0));
  c.lineTo(x + w, vy(0));
  c.stroke();
  // velocity scale
  const unit = s.mode === "tdi" ? 1 : 100;
  const raw = range / unit / 5;
  const pow = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map((k) => k * pow).find((k) => k >= raw) ?? raw;
  c.font = "10px ui-monospace, monospace";
  c.fillStyle = "rgba(255,255,255,0.6)";
  for (let v = -Math.floor(s.bottom / unit / step) * step; v <= s.top / unit + 1e-6; v += step) {
    const yy = vy(v * unit);
    c.fillRect(x + w - 8, yy, 6, 1);
    c.fillText(`${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(step < 1 ? 1 : 0)}`, x + w - 40, yy + 3);
  }
  c.fillText(s.mode === "tdi" ? "cm/s" : "m/s", x + w - 34, y + 10);
  // ECG
  const ecgY = y + h - 12;
  const sweep = Math.round(s.seconds * waveforms.sampleRate);
  c.strokeStyle = "#22ff55";
  c.lineWidth = 1.1;
  c.beginPath();
  let px = -1;
  for (let i = idx - sweep + 4; i <= idx; i++) {
    const e = waveforms.at("ecg", i);
    const xx = x + strip.xOf(i) * w;
    const yy = ecgY - (Number.isNaN(e) ? 0 : e) * 11;
    if (px < 0 || xx < px) c.moveTo(xx, yy);
    else c.lineTo(xx, yy);
    px = xx;
  }
  c.stroke();
  if (m) {
    c.font = "bold 10px ui-sans-serif, system-ui";
    for (const mk of m.marks) {
      if (idx - mk.i > sweep - 8) continue;
      const xx = x + strip.xOf(mk.i) * w;
      const yy = vy(mk.v * s.proj);
      c.strokeStyle = "#fde047";
      c.lineWidth = 1.2;
      c.beginPath();
      c.moveTo(xx - 4, yy);
      c.lineTo(xx + 4, yy);
      c.moveTo(xx, yy - 4);
      c.lineTo(xx, yy + 4);
      c.stroke();
      c.fillStyle = "#fde047";
      c.fillText(mk.label, xx + 5, yy - 4);
    }
    c.font = "11px ui-monospace, monospace";
    m.lines.forEach((l, k) => {
      const tw = c.measureText(l).width;
      c.fillStyle = "rgba(0,0,0,0.6)";
      c.fillRect(x + 4, y + 4 + k * 15, tw + 8, 14);
      c.fillStyle = "#fde047";
      c.fillText(l, x + 8, y + 15 + k * 15);
    });
  }
}

export function drawMmode(c: CanvasRenderingContext2D, strip: MmodeStrip, rect: { x: number; y: number; w: number; h: number }, idx: number, depthCm: number, seconds: number) {
  const { x, y, w, h } = rect;
  const sh = h - 30;
  c.imageSmoothingEnabled = true;
  c.drawImage(strip.canvas, x, y, w, sh);
  c.font = "10px ui-monospace, monospace";
  c.fillStyle = "rgba(255,255,255,0.55)";
  for (let cm = 1; cm <= depthCm; cm++) {
    const yy = y + (cm / depthCm) * sh;
    c.fillRect(x + w - 8, yy, cm % 5 === 0 ? 7 : 4, 1);
    if (cm % 5 === 0) c.fillText(String(cm), x + w - 24, yy + 3);
  }
  // time marks every 0.5 s along the top
  const sr = waveforms.sampleRate;
  const sweep = Math.round(seconds * sr);
  const half = Math.round(sr / 2);
  for (let i = Math.ceil((idx - sweep + 4) / half) * half; i <= idx; i += half) {
    const xx = x + strip.xOf(i) * w;
    c.fillRect(xx, y, 1, i % sr === 0 ? 7 : 4);
  }
  const ecgY = y + h - 12;
  c.strokeStyle = "#22ff55";
  c.lineWidth = 1.1;
  c.beginPath();
  let px = -1;
  for (let i = idx - sweep + 4; i <= idx; i++) {
    const e = waveforms.at("ecg", i);
    const xx = x + strip.xOf(i) * w;
    const yy = ecgY - (Number.isNaN(e) ? 0 : e) * 11;
    if (px < 0 || xx < px) c.moveTo(xx, yy);
    else c.lineTo(xx, yy);
    px = xx;
  }
  c.stroke();
}

/** BART colour bar with the Nyquist limits. */
export function drawColorBar(c: CanvasRenderingContext2D, x: number, y: number, h: number, nyq: number) {
  for (let k = 0; k < h; k++) {
    const u = 1 - (2 * k) / h;
    const [r, g, b] = colorOf(u, 0);
    c.fillStyle = `rgb(${r},${g},${b})`;
    c.fillRect(x, y + k, 8, 1);
  }
  c.font = "10px ui-monospace, monospace";
  c.fillStyle = "rgba(255,255,255,0.65)";
  c.fillText(`+${Math.round(nyq)}`, x + 11, y + 8);
  c.fillText(`−${Math.round(nyq)}`, x + 11, y + h);
  c.fillText("cm/s", x + 11, y + h / 2 + 3);
}

/** Velocity (fraction of Nyquist, toward = +) and turbulence -> RGB (BART map with variance green). */
export function colorOf(u: number, turb: number): [number, number, number] {
  const a = Math.min(1, Math.abs(u));
  let r = 0;
  let g = 0;
  let b = 0;
  if (u >= 0) {
    r = 70 + 185 * Math.min(1, a * 1.5);
    g = a > 0.55 ? (235 * (a - 0.55)) / 0.45 : 0;
  } else {
    b = 90 + 165 * Math.min(1, a * 1.5);
    g = a > 0.55 ? (225 * (a - 0.55)) / 0.45 : 0;
    r = a > 0.8 ? (120 * (a - 0.8)) / 0.2 : 0;
  }
  if (turb > 0) g = Math.max(g, 200 * turb);
  return [Math.round(r), Math.round(g), Math.round(b)];
}

// ------------------------------------------------------------------ Doppler sound
/**
 * Audible Doppler shift (f = 2 f0 v / c): toward-the-probe flow on the left channel, away on the right,
 * synthesised from the newest spectral column as band-limited noise (a bank of jittered tones).
 */
export class DopplerAudio {
  private ac: AudioContext | null = null;
  private node: ScriptProcessorNode | null = null;
  private readonly NB = 20;
  private amp = [new Float32Array(20), new Float32Array(20)];
  private freq = [new Float32Array(20), new Float32Array(20)];
  private phase = [new Float32Array(20), new Float32Array(20)];

  start() {
    if (this.ac) return;
    const AC = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    this.ac = new AC();
    this.node = this.ac.createScriptProcessor(1024, 0, 2);
    const sr = this.ac.sampleRate;
    this.node.onaudioprocess = (ev) => {
      for (let ch = 0; ch < 2; ch++) {
        const out = ev.outputBuffer.getChannelData(ch);
        out.fill(0);
        const A = this.amp[ch];
        const F = this.freq[ch];
        const Ph = this.phase[ch];
        for (let b = 0; b < this.NB; b++) {
          if (A[b] < 0.002 || F[b] < 40) continue;
          let ph = Ph[b];
          const f = F[b] * (0.92 + 0.16 * Math.random());
          const inc = (2 * Math.PI * f) / sr;
          const a = A[b] * (0.6 + 0.8 * Math.random());
          for (let k = 0; k < out.length; k++) {
            out[k] += a * Math.sin(ph);
            ph += inc;
          }
          Ph[b] = ph % (2 * Math.PI);
        }
      }
    };
    this.node.connect(this.ac.destination);
  }

  stop() {
    this.node?.disconnect();
    void this.ac?.close();
    this.ac = null;
    this.node = null;
  }

  get running() {
    return this.ac !== null;
  }

  /** Feed the newest spectral column (intensity per row) of a strip. */
  feed(strip: SpectralStrip, f0MHz: number) {
    const s = strip.setup;
    if (!this.ac || !s) return;
    const rows = strip.rows;
    const range = s.top + s.bottom;
    const NB = this.NB;
    for (let ch = 0; ch < 2; ch++) {
      this.amp[ch].fill(0);
      this.freq[ch].fill(0);
    }
    const vmax = Math.max(s.top, s.bottom);
    for (let r = 0; r < rows; r++) {
      const u = s.top - ((r + 0.5) / rows) * range;
      const ch = u >= 0 ? 0 : 1;
      const b = Math.min(NB - 1, Math.floor((Math.abs(u) / vmax) * NB));
      const I = strip.lastCol[r];
      this.amp[ch][b] += I;
      this.freq[ch][b] = ((b + 0.5) / NB) * vmax * ((2 * f0MHz * 1e6) / 154000);
    }
    for (let ch = 0; ch < 2; ch++) for (let b = 0; b < NB; b++) this.amp[ch][b] = Math.min(0.08, this.amp[ch][b] * 0.004);
  }
}
