/**
 * Transthoracic echo scenes, built every frame in centimetres from the transducer (x lateral, y depth)
 * from the live chamber volumes, valve flows and devices. Each scene is painted into the acoustic
 * property map of the UltrasoundImager (see ultrasoundImager.ts): echogenicity, attenuation, gas.
 *
 * Sizes are physiological: LV internal diameter from the volume by inverse Teichholz, wall thickness by
 * conservation of myocardial area (the wall thickens as the cavity empties), LV length shortening
 * ~10-15 %, RV / atrial sizes from their volumes. Chambers share walls (RV built on the LV septal border,
 * atria on their annuli) and are wrapped, from outside in, by pericardium, any pericardial collection,
 * epicardial fat and myocardium before the blood pools are carved out.
 */

import type { TTEContext } from "@/lib/telemetry";
import type { Readouts } from "@/store/useSimStore";
import { add, bagArc, clamp, dist, dot, lerp, mul, norm, normals, onBorder, type P, perp, pinEnds, ribbon, spline, sub, ventricle, type Ventricle } from "./teeGeometry";
import { tissue } from "./ultrasoundImager";
import { type SeptalDefect, paintDefect, septalDefect, shuntJet, deviceJet, type FlowNow, inflowJet, type Jet, outflowJet, regurgJet, type Site } from "./doppler";

export type TteView = "plax" | "psax_av" | "psax_pm" | "a4c" | "a5c" | "a2c" | "sc4c" | "ivc";
export type Window = "parasternal" | "apical" | "subcostal";

export const TTE_VIEWS: { id: TteView; short: string; long: string; window: Window; depth: number }[] = [
  { id: "plax", short: "PLAX", long: "Parasternal long axis", window: "parasternal", depth: 16 },
  { id: "psax_av", short: "PSAX AV", long: "Parasternal short axis, aortic valve level", window: "parasternal", depth: 14 },
  { id: "psax_pm", short: "PSAX mid", long: "Parasternal short axis, papillary muscle level", window: "parasternal", depth: 14 },
  { id: "a4c", short: "A4C", long: "Apical four-chamber", window: "apical", depth: 17 },
  { id: "a5c", short: "A5C", long: "Apical five-chamber (LVOT, aortic valve)", window: "apical", depth: 17 },
  { id: "a2c", short: "A2C", long: "Apical two-chamber", window: "apical", depth: 17 },
  { id: "sc4c", short: "Subcostal", long: "Subcostal four-chamber", window: "subcostal", depth: 19 },
  { id: "ivc", short: "IVC", long: "Subcostal IVC long axis", window: "subcostal", depth: 16 },
];

export interface Beat {
  lvv: number;
  rvv: number;
  lav: number;
  rav: number;
  lvp: number;
  rvp: number;
  cvp: number;
  pap: number;
  mv: number;
  av: number;
  tv: number;
  pv: number;
  lvEject: number;
  rvEject: number;
  bow: number;
  suction: boolean;
  /** 0 expiration .. 1 end-inspiration */
  resp: number;
  bvol: number;
  t: number;
  dt: number;
  /** instantaneous Doppler velocities (colour flow) */
  fl?: FlowNow;
  /** a ventricular septal defect shunt is present (recent flow) */
  /** Septal defect size from the engine, 0 (none) to 1. */
  vsdSeverity: number;
}

type G = CanvasRenderingContext2D;

export interface Shape {
  pts: P[];
  wall: number;
}
export interface Valve {
  hinge: P;
  closed: P;
  open: P;
  k: number;
  curl?: number;
  w?: number;
}
export interface TteScene {
  shapes: Shape[];
  solids: P[][];
  valves: Valve[];
  defect?: SeptalDefect;
  /** Painted before the heart (liver, effusions, deep structures). Untransformed. */
  pre?: (g: G) => void;
  /** Painted after the heart, inside the heart transform (devices, papillary muscles, smoke). */
  post?: (g: G) => void;
  labels: [string, P][];
  notes: [string, P, string?][];
  /** Heart placement (subcostal views): rotation (rad) then translation (cm). */
  xf?: { rot: number; tx: number; ty: number };
  window: Window;
  /** Side the lung curtain comes from: -1 left, 1 right. */
  lungSide: -1 | 1;
  ribs: boolean;
  /** Whether the chest-wall layers are drawn (not under the liver). */
  chestWall: boolean;
  extent: number;
  pericardium: boolean;
  /** Live caliper readout (IVC). */
  measure?: number;
  /** Doppler gates / M-mode cursors offered in this view. */
  sites?: Site[];
  /** Colour-flow velocity field (scene coordinates, cm). */
  jets?: Jet[];
}

const J = (...js: (Jet | null | Jet[])[]): Jet[] => js.flatMap((j) => (j === null ? [] : Array.isArray(j) ? j : [j]));

export interface SceneInput {
  b: Beat;
  st: Readouts | null;
  ctx: TTEContext | null;
  /** Spontaneous echo contrast in the LV, 0 (none) to 1 (dense). */
  smoke: number;
}

// ------------------------------------------------------------------ paint helpers
export function path(g: G, pts: P[], close: boolean) {
  g.beginPath();
  pts.forEach((p, i) => (i === 0 ? g.moveTo(p.x, p.y) : g.lineTo(p.x, p.y)));
  if (close) g.closePath();
}
function fillPoly(g: G, pts: P[], style: string) {
  path(g, pts, true);
  g.fillStyle = style;
  g.fill();
}
function strokeLine(g: G, pts: P[], w: number, style: string) {
  path(g, pts, false);
  g.strokeStyle = style;
  g.lineWidth = w;
  g.lineCap = "round";
  g.lineJoin = "round";
  g.stroke();
}
function circle(g: G, c: P, r: number, style: string, stroke = 0) {
  g.beginPath();
  g.arc(c.x, c.y, r, 0, Math.PI * 2);
  if (stroke > 0) {
    g.strokeStyle = style;
    g.lineWidth = stroke;
    g.stroke();
  } else {
    g.fillStyle = style;
    g.fill();
  }
}
function ellipsePoly(c: P, rx: number, ry: number, rot = 0, n = 40): P[] {
  const out: P[] = [];
  for (let i = 0; i < n; i++) {
    const a = (2 * Math.PI * i) / n;
    const x = rx * Math.cos(a);
    const y = ry * Math.sin(a);
    out.push({ x: c.x + x * Math.cos(rot) - y * Math.sin(rot), y: c.y + x * Math.sin(rot) + y * Math.cos(rot) });
  }
  return out;
}

/** Device: two specular walls (plastic / metal) with partial shadowing; gap = outer radius. */
export function catheter(g: G, pts: P[], radius: number, atten = 0.45, bright = 1, wallW = 0.085) {
  if (pts.length < 2) return;
  const ns = normals(pts, () => 1);
  if (radius <= 0.05) {
    strokeLine(g, pts, 0.06, tissue(0.75 * bright, atten * 0.4));
    return;
  }
  // lumen (blood or blood-filled plastic) between the walls
  strokeLine(g, pts, 2 * radius, tissue(0.03, 0.05));
  for (const s of [-1, 1]) strokeLine(g, pts.map((p, i) => add(p, ns[i], s * radius)), wallW, tissue(bright, atten));
}

const BLOOD = tissue(0.012);
const MYO = tissue(0.17);
const FAT = tissue(0.11);
const PERI = tissue(0.95, 0.12);
const VALVE = tissue(0.85, 0.06);

/** Pericardium, collection, fat, myocardium, blood pools, valves. */
export function paintHeart(g: G, s: TteScene, ctx: TTEContext | null) {
  const eff = ctx?.pericardial_cm ?? 0;
  const clot = !!ctx?.pericardial_clot;
  g.lineJoin = "round";
  g.lineCap = "round";
  const layer = (extra: number, style: string, solidsToo = true) => {
    g.fillStyle = style;
    g.strokeStyle = style;
    for (const sh of s.shapes) {
      path(g, sh.pts, true);
      g.lineWidth = 2 * (sh.wall + extra);
      g.stroke();
      g.fill();
    }
    if (solidsToo)
      for (const so of s.solids) {
        path(g, so, true);
        g.lineWidth = 2 * extra;
        if (extra > 0) g.stroke();
        g.fill();
      }
  };
  const fat = 0.16;
  if (s.pericardium) {
    layer(fat + eff + 0.16, PERI);
    if (eff > 0) layer(fat + eff, clot ? tissue(0.09) : tissue(0.004));
  }
  layer(fat, FAT);
  layer(0, MYO);
  for (const sh of s.shapes) fillPoly(g, sh.pts, BLOOD);
  if (s.defect) paintDefect(g, s.defect, (p) => [p.x, p.y], 1, 1, BLOOD, tissue(0.4, 0.02));
  for (const v of s.valves) {
    const tip = lerp(v.closed, v.open, v.k);
    const mid = lerp(v.hinge, tip, 0.5);
    const n = norm(perp(sub(tip, v.hinge)));
    const c = add(mid, n, (v.curl ?? 0) * (1 - 0.5 * v.k));
    g.beginPath();
    g.moveTo(v.hinge.x, v.hinge.y);
    g.quadraticCurveTo(c.x, c.y, tip.x, tip.y);
    g.strokeStyle = VALVE;
    g.lineWidth = v.w ?? 0.13;
    g.stroke();
  }
}

/** Skin, subcutaneous fat, muscle, intercostal layers under the transducer. */
export function paintChestWall(g: G, ctx: TTEContext | null): number {
  const bmi = ctx?.bmi ?? 26;
  const fatT = clamp(0.45 + (bmi - 25) * 0.09, 0.3, 2.6);
  const W = 30;
  g.fillStyle = tissue(0.6);
  g.fillRect(-W, 0, 2 * W, 0.14);
  g.fillStyle = tissue(0.06);
  g.fillRect(-W, 0.14, 2 * W, fatT);
  for (let i = 0; i < 3; i++) {
    const y = 0.14 + fatT * (0.25 + 0.3 * i);
    strokeLine(g, [{ x: -W, y }, { x: -2, y: y + 0.05 }, { x: 2, y: y - 0.04 }, { x: W, y }], 0.04, tissue(0.32));
  }
  const m0 = 0.14 + fatT;
  g.fillStyle = tissue(0.17);
  g.fillRect(-W, m0, 2 * W, 0.95);
  for (let i = 0; i < 5; i++) strokeLine(g, [{ x: -W, y: m0 + 0.15 + i * 0.17 }, { x: W, y: m0 + 0.12 + i * 0.17 }], 0.035, tissue(0.34));
  g.fillStyle = tissue(0.07);
  g.fillRect(-W, m0 + 0.95, 2 * W, 0.6);
  return m0 + 0.95;
}

/** Rib cartilage at the edges of the intercostal space: bright surface, acoustic shadow. */
export function paintRibs(g: G, top: number, quality: number) {
  const x = 1.2 + 0.55 * quality;
  for (const s of [-1, 1]) {
    fillPoly(g, ellipsePoly({ x: s * (x + 0.8), y: top - 0.25 }, 0.95, 0.55), tissue(0.85, 1));
  }
}

/** Inflated lung in front of the heart: gas line, reverberation, nothing beyond. */
export function paintLung(g: G, side: -1 | 1, cover: number, top: number, half: number, depth: number, t: number) {
  if (cover <= 0.01) return;
  const edge = side * half;
  const cut = edge - side * cover * 2 * half;
  const pts: P[] = [];
  const R = depth * 1.3;
  const steps = 14;
  for (let i = 0; i <= steps; i++) {
    const r = top + ((R - top) * i) / steps;
    const wob = 0.035 * Math.sin(i * 1.7 + t * 1.3) * (r / depth);
    const a = cut + wob;
    pts.push({ x: r * Math.sin(a), y: r * Math.cos(a) + 0.15 * Math.sin(i * 2.3) });
  }
  pts.push({ x: R * Math.sin(edge * 1.2), y: R * Math.cos(edge * 1.2) });
  pts.push({ x: top * Math.sin(edge * 1.2), y: top * Math.cos(edge * 1.2) });
  fillPoly(g, pts, tissue(1, 1, true));
}

// ------------------------------------------------------------------ physiology -> dimensions
/** Inverse Teichholz: internal diameter (cm) for an LV volume (mL). */
export function teichholzDiameter(v: number): number {
  let D = 4.8;
  for (let i = 0; i < 8; i++) {
    const f = (7 * D ** 3) / (2.4 + D) - v;
    const df = (21 * D * D * (2.4 + D) - 7 * D ** 3) / (2.4 + D) ** 2;
    D = clamp(D - f / df, 1.2, 10);
  }
  return D;
}

export function dims(b: Beat) {
  const D = clamp(teichholzDiameter(Math.max(15, b.lvv)), 2.0, 8.6);
  const r = D / 2;
  const twall = clamp(Math.sqrt(18.5 / Math.PI + r * r) - r, 0.5, 1.7);
  const L = clamp(8.4 * (b.lvv / 120) ** 0.15, 5.8, 11.5);
  const rvH = clamp(2.5 * (b.rvv / 110) ** (1 / 3), 1.1, 4.6);
  const la = clamp(3.6 * (b.lav / 60) ** (1 / 3), 2.0, 6.8);
  const ra = clamp(4.2 * (b.rav / 40) ** (1 / 3), 2.4, 7.5);
  return { D, r, twall, L, rvH, la, ra };
}

const CHEST = 2.15; // depth of the pericardium under a normal chest wall (cm)

// ------------------------------------------------------------------ device painters
function impellaInlet(pos: string | undefined): number {
  return pos === "too_deep" ? 5.6 : pos === "in_aorta" ? -1.2 : 3.6; // cm below the aortic annulus
}

/** microaxial pump across the aortic valve: catheter in the aorta, inlet in the LV, outlet above the valve. */
function paintImpella(g: G, st: Readouts | null, avC: P, aoDir: P, lvAxis: (dd: number, side: number) => P, notes: TteScene["notes"], suction: boolean) {
  const imp = st?.impella;
  if (!imp) return;
  const big = imp.model.includes("5.5");
  const rad = big ? 0.34 : 0.24;
  const depth = impellaInlet(imp.position);
  const wall = imp.position === "inlet_against_wall" ? 0.75 : 0;
  const pts: P[] = [];
  for (let k = 7; k > 0; k -= 0.35) pts.push(add(avC, aoDir, k));
  const tipDepth = depth + (big ? 0.6 : 1.2);
  for (let dd = 0; dd <= Math.max(0.01, tipDepth); dd += 0.3) pts.push(dd <= 0.01 ? avC : lvAxis(dd, wall * Math.min(1, dd / 2.5)));
  if (depth < 0) {
    pts.length = 0;
    for (let k = 7; k > -depth - (big ? 0.6 : 1.2); k -= 0.35) pts.push(add(avC, aoDir, k));
  }
  catheter(g, pts, rad, 0.5);
  const inlet = depth >= 0 ? lvAxis(depth, wall) : add(avC, aoDir, -depth);
  const outlet = add(avC, aoDir, Math.max(1.0, 2.0 - Math.max(0, depth - 3.6) * 0.5));
  // motor housing (metal): brighter, ring-down
  circle(g, add(outlet, aoDir, 0.9), rad * 1.05, tissue(1, 0.9), 0.1);
  for (const p of [inlet, outlet]) circle(g, p, rad * 0.55, tissue(1, 0.6));
  const tip = pts[pts.length - 1];
  if (!big) {
    g.beginPath();
    g.arc(tip.x, tip.y, 0.5, 0, Math.PI * 1.6);
    g.strokeStyle = tissue(0.9, 0.3);
    g.lineWidth = 0.08;
    g.stroke();
  }
  notes.push([suction ? "◀ inlet (suction)" : `◀ inlet ${depth >= 0 ? depth.toFixed(1) + " cm below AV" : "above AV"}`, add(inlet, { x: 0.5, y: 0.6 }), suction || imp.position !== "correct" ? "rgba(255,90,90,0.95)" : undefined]);
}

function paintSmoke(g: G, lv: Ventricle, t: number, density: number) {
  g.save();
  path(g, lv.poly, true);
  g.clip();
  const n = Math.round(70 + 260 * density);
  for (let i = 0; i < n; i++) {
    const s0 = ((i * 37) % 100) / 100;
    const r0 = (((i * 53) % 100) / 100) * 2 - 1;
    const ph = (i * 0.61) % (2 * Math.PI);
    const sp = 0.02 + ((i * 17) % 10) / 400;
    const s = 0.06 + 0.88 * ((s0 + sp * t * 2 + 0.05 * Math.sin(ph + t * 0.8)) % 1);
    const r = r0 * 0.85 + 0.12 * Math.cos(ph + t * 0.6);
    const p = lv.at(s, r);
    circle(g, p, 0.09 + 0.05 * ((i * 7) % 3), tissue((0.5 + 0.6 * density) * (0.045 + 0.03 * Math.sin(ph + t * 1.7))));
  }
  g.restore();
}

function paintVent(g: G, st: Readouts | null, where: { apex?: P; d?: P; mvMid?: P; laDir?: P; laDepth?: number; lvMid?: P }, notes: TteScene["notes"]) {
  const v = st?.ecmo?.surgical_vent;
  if (!v || v.inserting_s != null) return;
  let tip: P | null = null;
  if (v.site === "lv_apex" && where.apex && where.d) {
    tip = add(where.apex, where.d, 2.4);
    catheter(g, [add(where.apex, where.d, -1.5), tip], 0.3, 0.45);
  } else if (v.site === "rspv_lv" && where.mvMid && where.laDir && where.laDepth && where.lvMid) {
    tip = where.lvMid;
    catheter(g, spline([add(where.mvMid, where.laDir, where.laDepth * 0.95), add(where.mvMid, where.laDir, where.laDepth * 0.4), where.mvMid, where.lvMid], 6), 0.28, 0.45);
  } else if (v.site === "la" && where.mvMid && where.laDir && where.laDepth) {
    tip = add(where.mvMid, where.laDir, where.laDepth * 0.45);
    catheter(g, [add(where.mvMid, where.laDir, where.laDepth * 1.05), tip], 0.28, 0.45);
  }
  if (tip) notes.push([v.suction ? "◀ walls on vent" : v.site === "la" ? "LA vent" : "LV vent", add(tip, { x: 0.5, y: 0.3 }), v.suction ? "rgba(255,90,90,0.95)" : undefined]);
}

// ------------------------------------------------------------------ PLAX
function scenePLAX(inp: SceneInput): TteScene {
  const { b, st, ctx } = inp;
  const { r, twall, L, rvH, la } = dims(b);
  const eff = ctx?.pericardial_cm ?? 0;
  const d = norm({ x: -1, y: -0.16 });
  let nS = perp(d);
  if (nS.y > 0) nS = mul(nS, -1);
  const top = CHEST + eff + 0.4;
  const B: P = { x: 1.3, y: top + rvH + twall + r };
  const avA = add(B, nS, r);
  const aoDir = norm({ x: 1, y: -0.08 });
  let q = perp(aoDir);
  if (q.y > 0) q = mul(q, -1);
  const ann = 2.2;
  const mvA = add(avA, q, -ann);
  const mvP = add(B, nS, -r);
  const avC = lerp(avA, mvA, 0.5);
  const apex = add(B, d, L);
  const lv = ventricle(avA, mvP, apex, r, b.bow);
  const rad = (k: number) => (k < 0 ? ann / 2 : k < 2.2 ? ann / 2 + 0.42 * Math.sin((Math.PI * k) / 2.2) + 0.25 * (k / 2.2) : 1.35 + 0.15 * Math.min(1, (k - 2.2) / 1.5));
  const root = (k: number, side: 1 | -1) => add(add(avC, aoDir, k), q, side * rad(k));
  const ks: number[] = [];
  for (let k = -0.4; k <= 9; k += 0.2) ks.push(k);
  const aorta = [...ks.map((k) => root(k, -1)), ...[...ks].reverse().map((k) => root(k, 1))];
  // RV outflow: in front of the aortic root and the septum
  const aoPart: P[] = [];
  for (let k = 6; k > 0.1; k -= 0.3) aoPart.push(root(k, 1));
  const septPart = lv.sept.slice(1, Math.round(lv.sept.length * 0.97));
  const border = [...aoPart, ...septPart];
  const ns = normals(border, (_p, n) => -n.y);
  const nAo = aoPart.length;
  const rvSept = border.map((p, i) => add(p, ns[i], i < nAo ? 0.25 : twall));
  const rvFree = rvSept.map((p, i) => {
    const v = i / (border.length - 1);
    const w = rvH * (v < 0.15 ? 0.75 + 0.25 * (v / 0.15) : v > 0.8 ? Math.max(0.25, 1 - (v - 0.8) / 0.25) : 1);
    return add(p, ns[i], w);
  });
  const rv = [...rvSept, ...[...rvFree].reverse()];
  // LA behind the aortic root
  const kE = la * 1.1 + 0.6;
  const laTop: P[] = [];
  for (let k = 0.3; k <= kE; k += 0.35) laTop.push(add(root(k, -1), q, -0.28));
  const back = mul(q, -1);
  const laCtrl = [mvA, ...laTop, add(add(laTop[laTop.length - 1], back, la * 0.55), aoDir, 0.5), add(laTop[laTop.length - 1], back, la), add(laTop[Math.round(laTop.length * 0.4)], back, la * 1.04), lerp(mvP, add(laTop[0], back, la), 0.5), mvP];
  const laPoly = spline(laCtrl, 6);
  const cs = add(mvP, norm({ x: 0.85, y: 0.55 }), 0.85);
  const descAo = add(mvP, norm({ x: 0.2, y: 1 }), 2.0 + twall + eff * 0.9);
  const fibrosa = [mvA, root(0.2, -1), add(root(0.8, -1), q, -0.3), add(mvA, back, 0.5)];

  const co = add(lerp(mvA, mvP, 0.62), d, 0.55);
  const avCo = add(avC, aoDir, 0.35);
  const valves: Valve[] = [
    { hinge: mvA, closed: co, open: add(mvA, norm(add(d, nS, 0.55)), 2.3), k: b.mv, curl: 0.25 },
    { hinge: mvP, closed: co, open: add(mvP, norm(add(d, nS, -0.35)), 1.3), k: b.mv, curl: -0.15 },
    { hinge: avA, closed: avCo, open: add(add(avA, aoDir, 1.4), q, -0.18), k: b.av, w: 0.1 },
    { hinge: mvA, closed: avCo, open: add(add(mvA, aoDir, 1.4), q, 0.18), k: b.av, w: 0.1 },
  ];
  const notes: TteScene["notes"] = [];
  const effL = ctx?.effusion_left ?? 0;
  const fl = b.fl;
  const mvMidP = lerp(mvA, mvP, 0.5);
  const laC = add(laTop[Math.round(laTop.length * 0.5)], back, la * 0.5);
  const outlet = add(avC, aoDir, 1.8);
  const vsdI = Math.round(lv.sept.length * 0.44);
  const defect = septalDefect(lv.sept[vsdI], nS, twall, mul(d, 0.25), b.vsdSeverity, 1);
  const jets = fl
    ? J(
        inflowJet(add(mvMidP, d, 0.2), d, ann * 0.75, L * 0.55, fl.mv, 1),
        regurgJet(co, sub(laC, co), fl.mr, fl.mrAmp, la * 1.2, 1),
        outflowJet(lv.at(0.3, 0.45), avC, aoDir, ann * 0.8, 4.5, fl.lvot, 1),
        regurgJet(avCo, sub(lv.at(0.3, 0.35), avCo), fl.ar, fl.arAmp, 5, 1),
        fl.devKind === "impella" ? deviceJet(outlet, aoDir, Math.min(fl.dev, 420), 3.2, 0.45, 0.9) : null,
        shuntJet(defect, fl.vsd, fl.vsdAmp, fl.vsd > 0 ? Math.max(1.6, rvH * 0.95) : r * 1.3, 1),
      )
    : [];
  const sites: Site[] = [
    { id: "plax_mv", label: "Mitral leaflet tips", at: add(mvMidP, d, 0.9), dir: d, modes: ["mmode", "color"] },
    { id: "plax_lv", label: "LV at chordae (LVIDd / LVIDs)", at: lv.at(0.33, 0), dir: d, modes: ["mmode"] },
    { id: "plax_av", label: "Aortic root / aortic valve / LA", at: add(avC, aoDir, 0.5), dir: aoDir, modes: ["mmode", "color"] },
  ];
  if (defect) sites.push({ id: "vsd", label: "Septal defect (shunt)", at: lerp(defect.lv, defect.rv, 0.6), dir: defect.jet, signal: "vsd", modes: ["cw", "pw"] });
  return {
    sites,
    jets,
    defect,
    shapes: [
      { pts: lv.poly, wall: twall },
      { pts: aorta, wall: 0.25 },
      { pts: rv, wall: 0.4 },
      { pts: laPoly, wall: 0.2 },
      { pts: ellipsePoly(cs, 0.42, 0.32, 0.5, 20), wall: 0.1 },
    ],
    solids: [fibrosa],
    valves,
    pre: (g) => {
      if (effL > 0.2) {
        const c = add(descAo, { x: -3.2, y: 1.6 + effL * 1.4 });
        fillPoly(g, ellipsePoly(c, 6.5, 0.8 + effL * 2.6, -0.1), tissue(0.003));
        fillPoly(g, ellipsePoly(add(c, { x: -1.5, y: effL * 1.6 }), 3.2, 0.6, -0.2), tissue(0.16));
      }
    },
    post: (g) => {
      // posteromedial papillary muscle and chordae
      const pm = lv.at(0.5, -0.8);
      fillPoly(g, ellipsePoly(pm, 1.1, 0.55, Math.atan2(d.y, d.x), 24), MYO);
      const tipA = lerp(co, valves[0].open, b.mv);
      const tipP = lerp(co, valves[1].open, b.mv);
      for (const t of [tipA, tipP]) strokeLine(g, [add(pm, d, -0.7), t], 0.03, tissue(0.2));
      // descending thoracic aorta (behind the AV groove), IABP balloon in it
      circle(g, descAo, 1.25, tissue(0.55, 0.1));
      circle(g, descAo, 1.05, BLOOD);
      if (st?.iabp) {
        const rr = 0.12 + 0.8 * Math.sqrt(clamp(b.bvol / 40, 0, 1));
        circle(g, descAo, rr, rr > 0.3 ? tissue(1, 1, true) : tissue(0.9, 0.4));
        notes.push(["IABP", add(descAo, { x: 1.4, y: 0.2 })]);
      }
      if (inp.smoke > 0.12) paintSmoke(g, lv, b.t, inp.smoke);
      paintImpella(g, st, avC, aoDir, (dd, side) => add(add(lv.base, d, dd + 0.2), nS, -side * r * 0.75 + r * 0.15), notes, b.suction);
      paintVent(g, st, { mvMid: lerp(mvA, mvP, 0.5), laDir: back, laDepth: la, lvMid: lv.at(0.35, 0) }, notes);
      if (st?.heartmate3) notes.push(["LVAD inflow at apex (off this view)", add(apex, { x: 1.4, y: -1.2 })]);
    },
    labels: [
      ["RV", add(lerp(rvSept[Math.round(rvSept.length * 0.6)], rvFree[Math.round(rvFree.length * 0.6)], 0.5), { x: 0, y: 0 })],
      ["LV", lv.at(0.45, 0)],
      ["Ao", add(avC, aoDir, 3.4)],
      ["LA", add(laTop[Math.round(laTop.length * 0.5)], back, la * 0.5)],
      ["DAo", add(descAo, { x: -0.5, y: 0.2 })],
    ],
    notes,
    window: "parasternal",
    lungSide: -1,
    ribs: true,
    chestWall: true,
    extent: descAo.y + 1.5 + effL * 3,
    pericardium: true,
  };
}

// ------------------------------------------------------------------ PSAX papillary
function scenePSAXmid(inp: SceneInput): TteScene {
  const { b, st, ctx } = inp;
  const { r, twall, rvH } = dims(b);
  const eff = ctx?.pericardial_cm ?? 0;
  const C: P = { x: 0.9, y: CHEST + eff + 0.4 + rvH * 0.85 + twall + r };
  const s = norm({ x: -0.72, y: -0.7 });
  const lim = r * (1 - 0.42 * Math.max(0, b.bow));
  const lvPoly: P[] = [];
  for (let i = 0; i < 72; i++) {
    const a = (2 * Math.PI * i) / 72;
    let p = add(C, { x: Math.cos(a), y: Math.sin(a) }, r);
    const pr = dot(sub(p, C), s);
    if (pr > lim) p = add(p, s, -(pr - lim));
    lvPoly.push(p);
  }
  // septal arc (toward the RV), in order
  const arcIdx: number[] = [];
  for (let i = 0; i < 72; i++) {
    const a = (2 * Math.PI * i) / 72;
    if (dot({ x: Math.cos(a), y: Math.sin(a) }, s) > Math.cos((78 * Math.PI) / 180)) arcIdx.push(i);
  }
  // keep contiguous order around the circle
  arcIdx.sort((i, j) => ((i - 120 + 72) % 72) - ((j - 120 + 72) % 72));
  const border = arcIdx.map((i) => lvPoly[i]);
  const ns = normals(border, (p, n) => dot(n, sub(p, C)));
  const rv = onBorder(border, ns, twall, (v) => rvH * 1.05 * Math.sin(Math.PI * v) ** 0.55 + 0.05);
  const labels: TteScene["labels"] = [
    ["LV", add(C, { x: 0.3, y: 0.2 })],
    ["RV", lerp(rv.sept[Math.round(rv.sept.length * 0.5)], rv.free[Math.round(rv.free.length * 0.5)], 0.5)],
  ];
  const notes: TteScene["notes"] = [];
  // the septal point facing the RV
  const mid = Math.round(border.length * 0.5);
  const defect = septalDefect(border[mid], s, twall, { x: 0, y: 0 }, b.vsdSeverity, 1);
  const sites: Site[] = [{ id: "psax_lv", label: "LV short axis (LVIDd / LVIDs, septal motion)", at: C, dir: { x: 0, y: 1 }, modes: ["mmode", "color"] }];
  if (defect) sites.push({ id: "vsd", label: "Septal defect (shunt)", at: lerp(defect.lv, defect.rv, 0.6), dir: defect.jet, signal: "vsd", modes: ["cw", "pw"] });
  return {
    sites,
    jets: b.fl ? shuntJet(defect, b.fl.vsd, b.fl.vsdAmp, b.fl.vsd > 0 ? Math.max(1.8, rvH) : r * 1.2, 1) : [],
    defect,
    shapes: [
      { pts: lvPoly, wall: twall },
      { pts: rv.poly, wall: 0.4 },
    ],
    solids: [],
    valves: [],
    post: (g) => {
      for (const [a, n] of [
        [0.6, "AL"],
        [2.45, "PM"],
      ] as const) {
        const dir = { x: Math.cos(a), y: Math.sin(a) };
        const pc = add(C, dir, r - 0.35 - twall * 0.05);
        fillPoly(g, ellipsePoly(pc, 0.62, 0.48, a, 24), MYO);
        labels.push([n, add(C, dir, r * 0.45)]);
      }
      const imp = st?.impella;
      if (imp && imp.position !== "in_aorta") {
        const a = imp.position === "inlet_against_wall" ? 2.2 : -1.9;
        const pc = add(C, { x: Math.cos(a), y: Math.sin(a) }, imp.position === "inlet_against_wall" ? r - 0.55 : r * 0.35);
        circle(g, pc, imp.model.includes("5.5") ? 0.36 : 0.26, tissue(1, 0.6), 0.1);
        notes.push(["Microaxial pump cannula (cross-section)", add(pc, { x: 0.5, y: -0.4 }), b.suction ? "rgba(255,90,90,0.95)" : undefined]);
      }
      if (st?.ecmo?.surgical_vent?.site === "rspv_lv") notes.push(["vent tip above this level", add(C, { x: 0.5, y: r + 1.2 })]);
    },
    labels,
    notes,
    window: "parasternal",
    lungSide: -1,
    ribs: true,
    chestWall: true,
    extent: C.y + r + twall + 1.5,
    pericardium: true,
  };
}

// ------------------------------------------------------------------ PSAX AV level
function scenePSAXav(inp: SceneInput): TteScene {
  const { b, st, ctx } = inp;
  const { rvH, la, ra } = dims(b);
  const eff = ctx?.pericardial_cm ?? 0;
  const ar = 1.3;
  const A: P = { x: 0.3, y: CHEST + eff + 0.4 + rvH * 1.25 + ar + 0.35 };
  const ring: P[] = [];
  for (let a = 0; a < 360; a += 8) ring.push(add(A, { x: Math.cos((a * Math.PI) / 180), y: Math.sin((a * Math.PI) / 180) }, ar));
  const ang = (deg: number, rr: number) => add(A, { x: Math.cos((deg * Math.PI) / 180), y: Math.sin((deg * Math.PI) / 180) }, rr);
  // tricuspid annulus at ~9-10 o'clock, TAPSE moves it slightly
  const tapse = 0.6 * clamp(b.rvEject, 0, 0.6);
  const tvS = add(ang(178, ar + 0.5), { x: 0, y: -tapse * 0.3 });
  const tvA = add(ang(196, ar + 3.0), { x: 0.2, y: -0.2 - tapse * 0.5 });
  // pulmonic valve at ~1-2 o'clock, PA heading right and posterior
  const paDir = norm({ x: 0.5, y: 1 });
  const pvMid = ang(322, ar + 1.65);
  let pq = perp(paDir);
  if (dot(pq, sub(pvMid, A)) < 0) pq = mul(pq, -1);
  const pvHalf = 1.0;
  const pvP = add(pvMid, pq, -pvHalf);
  const pvA = add(pvMid, pq, pvHalf);
  const inner: P[] = [tvS];
  for (let a = 190; a <= 312; a += 8) inner.push(ang(a, ar + 0.4));
  inner.push(pvP);
  const innerS = spline(inner, 4);
  const ns = normals(innerS, (p, n) => dot(n, sub(p, A)));
  const outerRaw = innerS.map((p, i) => {
    const v = i / (innerS.length - 1);
    return add(p, ns[i], rvH * (0.85 + 0.45 * Math.sin(Math.PI * Math.min(1, v / 0.85))));
  });
  const outer = pinEnds(outerRaw, tvA, pvA, 0.3);
  const rvPoly = [...innerS, ...[...outer].reverse()];
  const paW = 2 * pvHalf * clamp(1 + (b.pap - 18) / 45, 0.95, 1.5);
  const paC = spline([pvMid, add(pvMid, paDir, 1.4), add(pvMid, paDir, 3.0)], 5);
  const pa = ribbon(paC, (v) => 2 * pvHalf + (paW - 2 * pvHalf) * Math.min(1, v * 2.5));
  const bif = paC[paC.length - 1];
  const rpa = ribbon(spline([bif, add(bif, norm({ x: -0.3, y: 1 }), 2.6)], 4), () => paW * 0.62);
  const lpa = ribbon(spline([bif, add(bif, norm({ x: 0.75, y: 0.7 }), 2.4)], 4), () => paW * 0.58);
  // RA: lower left on the tricuspid annulus; LA: posterior to the aortic root
  let raDir = norm(perp(sub(tvA, tvS)));
  if (raDir.y < 0) raDir = mul(raDir, -1);
  raDir = norm(add(raDir, { x: -0.25, y: 0.1 }));
  const raArc = bagArc(tvS, tvA, raDir, ra * 0.85, { widen1: 0.3, lean: 0.15, n: 2.3 });
  const laB1 = ang(32, ar + 0.3);
  const laB2 = ang(150, ar + 0.3);
  const laArc = bagArc(laB1, laB2, { x: 0, y: 1 }, la * 0.95, { widen1: 0.3, widen2: 0.1, n: 2.4 });
  const laTop: P[] = [];
  for (let a = 140; a >= 40; a -= 10) laTop.push(ang(a, ar + 0.3));
  const laPoly = [...laArc, ...laTop];
  const ias = [laB2, laArc[laArc.length - 1], laArc[Math.round(laArc.length * 0.82)], raArc[Math.round(raArc.length * 0.22)], tvS];
  const core = [tvS, ang(150, ar + 0.2), ang(200, ar + 0.2), ...innerS.slice(1, -1), pvP, ang(330, ar + 0.2), laB1, laB2];

  const tvMid = lerp(tvS, tvA, 0.5);
  const inflow = mul(raDir, -1);
  const tvCo = add(tvMid, inflow, 0.45);
  const pvCo = add(pvMid, paDir, 0.35);
  const valves: Valve[] = [
    { hinge: tvS, closed: tvCo, open: add(tvS, norm(add(inflow, { x: 0.3, y: 0 })), 1.5), k: b.tv, curl: -0.12 },
    { hinge: tvA, closed: tvCo, open: add(tvA, norm(add(inflow, { x: -0.2, y: 0.1 })), 2.0), k: b.tv, curl: 0.12 },
    { hinge: pvP, closed: pvCo, open: add(pvP, paDir, 1.3), k: b.pv, w: 0.09 },
    { hinge: pvA, closed: pvCo, open: add(pvA, paDir, 1.3), k: b.pv, w: 0.09 },
  ];
  const rvMid = innerS.map((p, i) => lerp(p, outer[i], 0.45));
  const raIn = add(tvMid, raDir, ra * 0.5);
  const notes: TteScene["notes"] = [];
  const fl = b.fl;
  const rvotP = rvMid[Math.round(rvMid.length * 0.72)];
  const jets = fl
    ? J(
        inflowJet(tvMid, inflow, dist(tvS, tvA) * 0.7, 3.2, fl.tv, 1),
        regurgJet(tvCo, raDir, fl.tr, fl.trAmp, ra * 0.9, 1),
        outflowJet(rvMid[Math.round(rvMid.length * 0.45)], pvMid, paDir, pvHalf * 1.6, 3.4, fl.rvot, 1),
        regurgJet(pvCo, sub(rvotP, pvCo), fl.pr, 0.15, 2.5, 1),
      )
    : [];
  const sites: Site[] = [
    { id: "psax_rvot", label: "RVOT (below the pulmonic valve)", at: add(pvMid, paDir, -0.8), dir: paDir, signal: "rvot", modes: ["pw", "color"] },
    { id: "psax_pv", label: "Pulmonic valve / PA", at: add(pvMid, paDir, 0.5), dir: paDir, signal: "pv", modes: ["cw"] },
    { id: "psax_tv", label: "Tricuspid valve (TR)", at: tvCo, dir: inflow, signal: "tv", modes: ["cw", "pw"] },
    { id: "psax_ao", label: "Aortic root / LA", at: A, dir: { x: 0, y: 1 }, modes: ["mmode"] },
  ];
  return {
    sites,
    jets,
    shapes: [
      { pts: ring, wall: 0.28 },
      { pts: rvPoly, wall: 0.4 },
      { pts: pa.poly, wall: 0.2 },
      { pts: rpa.poly, wall: 0.18 },
      { pts: lpa.poly, wall: 0.18 },
      { pts: raArc, wall: 0.2 },
      { pts: laPoly, wall: 0.2 },
    ],
    solids: [ias, core],
    valves,
    post: (g) => {
      // aortic cusps: closed "Mercedes" Y, open triangular orifice
      const k = b.av;
      const comm = [-30, 90, 210].map((a) => ang(a, ar));
      for (let i = 0; i < 3; i++) {
        const a = comm[i];
        const c = comm[(i + 1) % 3];
        const mid = add(A, norm(sub(lerp(a, c, 0.5), A)), ar * 0.8 * k);
        strokeLine(g, [a, mid, c], 0.1, VALVE);
      }
      // PA catheter: RA -> TV -> RV -> PA
      catheter(g, spline([add(raIn, { x: -1.6, y: 1.2 }), raIn, tvMid, ...rvMid.filter((_, i) => i % 6 === 3), pvMid, paC[3]], 4), 0, 0.3, 0.7);
      const imp = st?.impella;
      if (imp) {
        const rr = imp.model.includes("5.5") ? 0.36 : 0.26;
        circle(g, add(A, { x: 0.15, y: 0.1 }), imp.position === "in_aorta" ? rr * 1.35 : rr, tissue(1, 0.6), 0.1);
        notes.push(["Microaxial pump in the valve orifice", add(A, { x: 0.6, y: 0.9 })]);
      }
      const rp = st?.impella_rp;
      if (rp) {
        const migrated = rp.position === "outlet_in_rv";
        const pth: P[] = [add(raIn, { x: -1.8, y: 1.4 }), raIn, tvMid, ...rvMid.slice(4, migrated ? Math.round(rvMid.length * 0.75) : undefined).filter((_, i) => i % 3 === 0)];
        if (!migrated) pth.push(pvMid, paC[4]);
        catheter(g, spline(pth, 3), 0.3, 0.45);
        const out = pth[pth.length - 1];
        notes.push([migrated ? "RP outlet in RVOT (migrated)" : "RP outlet in PA", add(out, { x: 0.6, y: 0.4 }), migrated ? "rgba(255,90,90,0.95)" : undefined]);
      }
      if (st?.rvad) {
        catheter(g, spline([add(raIn, { x: -0.6, y: 2.4 }), raIn, tvMid, ...rvMid.filter((_, i) => i % 4 === 0), pvMid, paC[5]], 3), 0.45, 0.5);
        notes.push(["RVAD cannula outflow in PA", add(paC[5], { x: 0.4, y: 0.9 })]);
      }
      paintVent(g, st, {}, notes);
      if (st?.ecmo?.surgical_vent?.site === "pa") notes.push(["PA vent", add(bif, { x: 0.6, y: -0.3 })]);
    },
    labels: [
      ["AV", add(A, { x: -0.3, y: -ar - 0.1 })],
      ["RA", add(tvMid, raDir, ra * 0.45)],
      ["RV", rvMid[Math.round(rvMid.length * 0.45)]],
      ["PA", add(paC[3], { x: 0.4, y: 0 })],
      ["LA", add(A, { x: 0.2, y: ar + 0.3 + la * 0.5 })],
    ],
    notes,
    window: "parasternal",
    lungSide: 1,
    ribs: true,
    chestWall: true,
    extent: A.y + ar + la + 1.6,
    pericardium: true,
  };
}

// ------------------------------------------------------------------ apical family (and subcostal 4C)
type Apical = "a4c" | "a5c" | "a2c" | "sc4c";

function sceneApical(inp: SceneInput, kind: Apical): TteScene {
  const { b, st, ctx } = inp;
  const { D, r, twall, L } = dims(b);
  const eff = ctx?.pericardial_cm ?? 0;
  const subcostal = kind === "sc4c";
  const apex: P = { x: 0.35, y: CHEST + eff + twall + 0.55 };
  const dd = norm({ x: 0.14, y: 1 }); // apex -> base
  const base = add(apex, dd, L);
  let nS = perp(dd);
  if (nS.x > 0) nS = mul(nS, -1); // toward the RV (screen left)
  const mvHalf = clamp(0.36 * D, 1.3, 2.8);
  const mvS = add(base, nS, mvHalf);
  const mvL = add(base, nS, -mvHalf);
  const lv = ventricle(mvS, mvL, apex, r, kind === "a2c" ? 0 : b.bow);
  const up = dd; // atria hang away from the apex
  const notes: TteScene["notes"] = [];
  const shapes: Shape[] = [{ pts: lv.poly, wall: twall }];
  const solids: P[][] = [];
  const valves: Valve[] = [];
  const labels: TteScene["labels"] = [["LV", lv.at(0.5, 0)]];
  const laDepth = clamp(4.8 * (b.lav / 60) ** (1 / 3), 2.6, 8.5);
  const raDepth = clamp(4.6 * (b.rav / 40) ** (1 / 3), 2.6, 8.5);
  let mvLoA = mvS; // septal (anterior) mitral hinge
  let avC: P | null = null;
  let aoDir = dd;
  if (kind === "a5c") {
    // LVOT, aortic valve and root between the mitral valve and the septum
    const avS = mvS;
    const avP = lerp(mvS, mvL, 0.44);
    avC = lerp(avS, avP, 0.5);
    aoDir = norm(add(dd, nS, 0.12));
    const ar = dist(avS, avP) / 2;
    let q = perp(aoDir);
    if (dot(q, nS) < 0) q = mul(q, -1);
    const root = (k: number, side: 1 | -1) => add(add(avC!, aoDir, k), q, side * (k < 0 ? ar : ar + 0.22 * Math.sin(Math.PI * Math.min(1, k / 2.2)) + 0.12 * Math.min(1, k / 2.2)));
    const ks: number[] = [];
    for (let k = -0.3; k <= 7; k += 0.2) ks.push(k);
    shapes.push({ pts: [...ks.map((k) => root(k, -1)), ...[...ks].reverse().map((k) => root(k, 1))], wall: 0.25 });
    const co = add(avC, aoDir, 0.3);
    valves.push({ hinge: avS, closed: co, open: add(add(avS, aoDir, 1.3), q, 0.15), k: b.av, w: 0.1 }, { hinge: avP, closed: co, open: add(add(avP, aoDir, 1.3), q, -0.15), k: b.av, w: 0.1 });
    mvLoA = avP;
    labels.push(["Ao", add(avC, aoDir, 3.2)]);
  }
  const mvMid = lerp(mvLoA, mvL, 0.5);
  // mitral valve and LA
  const laArc = bagArc(mvLoA, mvL, up, laDepth, { widen2: laDepth * 0.12, lean: kind === "a5c" ? -0.25 : -0.1, n: 2.5 });
  shapes.push({ pts: laArc, wall: 0.2 });
  const mvCo = add(mvMid, dd, -0.5);
  valves.push(
    { hinge: mvLoA, closed: mvCo, open: add(mvLoA, norm(add(mul(dd, -1), nS, 0.35)), kind === "a5c" ? 1.9 : 2.3), k: b.mv, curl: -0.2 },
    { hinge: mvL, closed: mvCo, open: add(mvL, norm(add(mul(dd, -1), nS, -0.25)), 1.4), k: b.mv, curl: 0.15 },
  );
  labels.push(["LA", add(mvMid, up, laDepth * 0.55)]);
  let tvMid: P | null = null;
  let rvMid: P | null = null;
  let tvDirA: P = mul(dd, -1);
  let tvLat: P | null = null;
  let tvSep: P | null = null;
  let rvFreeMid: P | null = null;
  if (kind !== "a2c") {
    const rvRatio = b.rvv / 110;
    const uR = Math.max(clamp(0.66 + 0.26 * (rvRatio - 1), 0.55, 0.95), b.vsdSeverity > 0 ? 0.84 : 0);
    const N = lv.sept.length - 1;
    const u0 = 0.02 + 0.12 * clamp(b.rvEject, 0, 0.6) * 0.5; // TAPSE
    const i0 = Math.round(u0 * N);
    const i1 = Math.round(uR * N);
    // lv.sept runs base -> apex; RV border from base to its apex
    const border = lv.sept.slice(i0, i1 + 1);
    const ns = normals(border, (_p, n) => dot(n, nS));
    const rw = clamp(3.3 * rvRatio ** 0.5, 1.6, 6.4);
    const rv = onBorder(border, ns, twall * 0.95, (v) => rw * (v < 0.2 ? 0.86 + 0.14 * Math.sin((Math.PI / 2) * (v / 0.2)) : Math.max(0, 1 - ((v - 0.2) / 0.8) ** 2) ** 0.72));
    shapes.push({ pts: rv.poly, wall: 0.4 });
    const tvS = rv.sept[0];
    const tvL = rv.free[0];
    const raArc = bagArc(tvL, tvS, up, raDepth, { widen1: raDepth * 0.5, widen2: raDepth * 0.08, lean: 0.12, n: 2.5 });
    shapes.push({ pts: raArc, wall: 0.2 });
    const tvm = lerp(tvS, tvL, 0.5);
    tvMid = tvm;
    rvMid = lerp(rv.sept[Math.round(rv.sept.length * 0.4)], rv.free[Math.round(rv.free.length * 0.4)], 0.5);
    const tvDir = norm(sub(rvMid, tvm));
    const tvCo = add(tvm, tvDir, 0.45);
    tvDirA = tvDir;
    tvLat = tvL;
    tvSep = tvS;
    rvFreeMid = rv.free[Math.round(rv.free.length * 0.35)];
    valves.push(
      { hinge: tvS, closed: tvCo, open: add(tvS, norm(add(tvDir, nS, -0.2)), 1.5), k: b.tv, curl: 0.12 },
      { hinge: tvL, closed: tvCo, open: add(tvL, norm(add(tvDir, nS, 0.25)), 2.0), k: b.tv, curl: -0.12 },
    );
    if (kind !== "a5c") solids.push([mvS, add(mvS, up, laDepth * 0.85), add(tvS, up, raDepth * 0.8), tvS]);
    else solids.push([mvS, tvS, add(tvS, up, raDepth * 0.7)]);
    solids.push([mvS, tvS, rv.sept[Math.min(3, rv.sept.length - 1)], lv.sept[Math.min(i0 + 3, N)]]);
    labels.push(["RV", rvMid], ["RA", add(tvm, up, raDepth * 0.55)]);
  } else {
    // two-chamber: left atrial appendage and coronary sinus
    const laa = ribbon(spline([add(mvL, up, 0.6), add(add(mvL, up, 1.0), nS, -1.0), add(add(mvL, up, 0.8), nS, -2.2)], 5), (v) => 1.0 * (1 - 0.6 * v));
    shapes.push({ pts: laa.poly, wall: 0.15 });
    shapes.push({ pts: ellipsePoly(add(add(mvS, nS, 0.85), up, 0.4), 0.45, 0.35, 0, 18), wall: 0.1 });
    labels.push(["LAA", add(add(mvL, up, 0.9), nS, -2.4)]);
  }
  const lvMid = lv.at(0.45, 0);
  // apical-septal defect; the jet leaves obliquely toward the apex, so it has a component along the beam
  const defect = kind === "a2c" ? undefined : septalDefect(lv.sept[Math.round((lv.sept.length - 1) * 0.55)], nS, twall * 0.95, mul(dd, -0.6), b.vsdSeverity, 1);
  const post = (g: G) => {
    // papillary muscles and chordae
    for (const side of kind === "a2c" ? [0.7, -0.7] : [-0.72]) {
      const pm = lv.at(0.48, side);
      fillPoly(g, ellipsePoly(pm, 0.45, 0.95, Math.atan2(dd.y, dd.x) - Math.PI / 2, 22), MYO);
      for (const v of valves.slice(kind === "a5c" ? 2 : 0, kind === "a5c" ? 4 : 2)) strokeLine(g, [add(pm, dd, 0.7), lerp(v.closed, v.open, v.k)], 0.03, tissue(0.2));
    }
    if (inp.smoke > 0.12) paintSmoke(g, lv, b.t, inp.smoke);
    const hm3 = st?.heartmate3;
    const tl = st?.temp_lvad;
    if (hm3) {
      // titanium inflow cannula in the apex, pump body in the pericardial space beside it
      const tip = add(apex, dd, 1.7);
      const tail = add(apex, dd, -1.4);
      catheter(g, [tail, tip], 0.95, 0.7, 1, 0.18);
      strokeLine(g, [add(tip, mul(perp(dd), 1), 0.95), add(tip, mul(perp(dd), 1), -0.95)], 0.12, tissue(1, 0.4));
      fillPoly(g, ellipsePoly(add(add(apex, dd, -1.2), nS, -2.6), 1.7, 0.9, -0.35), tissue(1, 0.55));
      notes.push(["LVAD inflow cannula", add(tip, { x: 1.2, y: 0.1 }), b.suction ? "rgba(255,90,90,0.95)" : undefined]);
      if (b.suction) notes.push(["septum on the inflow", add(lv.at(0.25, 0.9), { x: -0.2, y: 0 }), "rgba(255,90,90,0.95)"]);
    } else if (tl && tl.inflow_site === "lv") {
      catheter(g, [add(apex, dd, -1.5), add(apex, dd, 1.6)], 0.55, 0.5);
      notes.push(["Temporary LVAD inflow", add(apex, { x: 1.2, y: 1.8 })]);
    } else if (tl && tl.percutaneous) {
      // Transseptal LA-FA inflow: enters from the RA side (RV / RA are on +nS) and crosses the septum.
      const t = add(mvMid, up, laDepth * 0.5);
      const pos = tl.percutaneous.inflow_position;
      const tip = pos === "la" ? add(t, nS, -0.4) : pos === "partial_ra" ? add(t, nS, 1.4) : add(t, nS, 2.6);
      catheter(g, [add(add(t, nS, 4.2), up, 1.2), add(t, nS, 2.4), tip], 0.5, 0.5);
      notes.push([pos === "la" ? "Transseptal LA-FA cannula (LA)" : pos === "partial_ra" ? "LA-FA cannula at septum, holes in RA" : "LA-FA cannula tip in RA (migrated)",
        add(tip, { x: 0.6, y: 0.8 }), pos === "la" ? undefined : "rgba(255,90,90,0.95)"]);
    } else if (tl && tl.inflow_site === "la") {
      const t = add(mvMid, up, laDepth * 0.5);
      catheter(g, [add(t, nS, -2.5), t], 0.5, 0.5);
      notes.push(["Temporary LVAD inflow (LA)", add(t, { x: 0.6, y: 0.8 })]);
    }
    if (st?.impella) {
      if (avC) {
        paintImpella(g, st, avC, aoDir, (ddd, side) => add(add(avC!, dd, -ddd), nS, side * -1.2 + 0.1), notes, b.suction);
      } else if (kind !== "a2c" && st.impella.position !== "in_aorta") {
        // the catheter crosses the LVOT just anterior to this plane: a bright tube in the LV
        const depth = impellaInlet(st.impella.position);
        const wall = st.impella.position === "inlet_against_wall" ? 0.75 : 0.25;
        const pts = spline([lv.at(0, 0.35), lv.at((depth / L) * 0.5, wall * 0.6), lv.at(depth / L, wall)], 6);
        catheter(g, pts, st.impella.model.includes("5.5") ? 0.32 : 0.22, 0.45);
        notes.push([b.suction ? "◀ inlet (suction)" : "Microaxial pump (LVOT, partly off-plane)", add(pts[pts.length - 1], { x: 0.5, y: -0.2 }), b.suction ? "rgba(255,90,90,0.95)" : undefined]);
      }
    }
    paintVent(g, st, { apex, d: dd, mvMid, laDir: up, laDepth, lvMid }, notes);
    if (tvMid && rvMid) {
      const raIn = add(tvMid, up, raDepth * 0.55);
      catheter(g, spline([add(raIn, nS, 1.0), raIn, tvMid, rvMid], 5), 0, 0.3, 0.7);
      const rp = st?.impella_rp;
      if (rp) {
        catheter(g, spline([add(add(raIn, up, 1.5), nS, 0.6), raIn, tvMid, lerp(tvMid, rvMid, 1.25)], 5), 0.3, 0.45);
        notes.push(["Right-sided microaxial pump: RA → RV (to PA off-plane)", add(raIn, { x: -3.2, y: 1.6 })]);
      }
      const cann = st?.ecmo?.circuit?.cannulae;
      if (subcostal && cann) {
        const fem = cann.drainage.site.includes("Femoral");
        if (cann.configuration === "VV_Dual_Lumen") {
          catheter(g, [add(raIn, up, raDepth * 0.6), raIn, add(raIn, nS, 0.6)], 0.5, 0.5);
          notes.push(["dual-lumen cannula in RA", add(raIn, { x: -2.6, y: -0.4 })]);
        } else if (fem && cann.drainage.depth_offset_cm > 1) {
          const tip = add(raIn, up, Math.max(0, raDepth * 0.6 - cann.drainage.depth_offset_cm * 0.8));
          catheter(g, [add(raIn, up, raDepth * 1.3), tip], 0.45, 0.5);
          notes.push(["drainage cannula tip in RA", add(tip, { x: -2.8, y: -0.4 }), "rgba(255,200,90,0.95)"]);
        }
      }
    }
  };
  const window: Window = subcostal ? "subcostal" : "apical";
  // ---- Doppler: colour jets and sample sites
  const fl = b.fl;
  const toApex = mul(dd, -1);
  const jets: Jet[] = [];
  const sites: Site[] = [];
  if (fl) {
    jets.push(...J(inflowJet(add(mvMid, toApex, 0.2), toApex, mvHalf * 1.1, L * 0.6, fl.mv, 1), regurgJet(mvCo, up, fl.mr, fl.mrAmp, laDepth * 0.95, 1)));
    if (tvMid) jets.push(...J(inflowJet(tvMid, tvDirA, 1.8, 4.2, fl.tv, 1), regurgJet(add(tvMid, tvDirA, 0.4), up, fl.tr, fl.trAmp, raDepth * 0.95, 1)));
    const roof = add(mvMid, up, laDepth * 0.95);
    if (Math.abs(fl.pvein) > 8 && kind !== "a5c") jets.push({ pts: [roof, add(roof, up, -1.6)], w: [0.7, 1.0], v: [fl.pvein, fl.pvein * 0.6], turb: 0 });
    if (avC) {
      jets.push(...J(outflowJet(lv.at(0.45, 0.25), avC, aoDir, dist(mvS, lerp(mvS, mvL, 0.44)) * 0.85, 4, fl.lvot, 1), regurgJet(add(avC, aoDir, 0.3), sub(lv.at(0.35, 0.3), avC), fl.ar, fl.arAmp, 5, 1)));
      if (fl.devKind === "impella") jets.push(...J(deviceJet(add(avC, aoDir, 1.8), aoDir, Math.min(fl.dev, 420), 3, 0.4, 0.9)));
    }
    if (fl.devKind === "lvad" && fl.dev > 8) {
      const tip = add(apex, dd, 1.75);
      jets.push({ pts: [lv.at(0.45, 0), lv.at(0.65, 0), lerp(lv.at(0.65, 0), tip, 0.6), tip], w: [3.2, 2.4, 1.8, 1.4], v: [0.15, 0.3, 0.6, 1].map((k) => k * fl.dev), turb: 0.15 });
    }
    jets.push(...shuntJet(defect, fl.vsd, fl.vsdAmp, fl.vsd > 0 ? 3.2 : r * 1.4, 1));
  }
  if (!subcostal) {
    // inflow cursors: the sonographer aligns the beam with the inflow (probe at the origin)
    sites.push({ id: "mv", label: "Mitral inflow (leaflet tips)", at: add(mvMid, toApex, 0.7), dir: mul(norm(mvMid), -1), signal: "mv", modes: ["pw", "cw"] });
    if (kind === "a5c" && avC) {
      sites.push({ id: "lvot", label: "LVOT (VTI, stroke volume)", at: add(avC, aoDir, -0.7), dir: aoDir, signal: "lvot", modes: ["pw"] });
      sites.push({ id: "av", label: "Aortic valve (AR, gradient)", at: add(avC, aoDir, 0.4), dir: aoDir, signal: "av", modes: ["cw"] });
      if (st?.impella) sites.push({ id: "imp", label: "Pump outlet (aortic root)", at: add(avC, aoDir, 1.9), dir: aoDir, signal: "impella", modes: ["pw", "cw"] });
    }
    if (tvMid) sites.push({ id: "tv", label: "Tricuspid inflow / TR (RVSP)", at: add(tvMid, tvDirA, 0.6), dir: mul(norm(tvMid), -1), signal: "tv", modes: ["pw", "cw"] });
    if (kind === "a4c") sites.push({ id: "pulmv", label: "Right upper pulmonary vein", at: add(mvMid, up, laDepth * 0.9), dir: mul(up, -1), signal: "pulmvein", modes: ["pw"] });
    if (st?.heartmate3) sites.push({ id: "lvad", label: "LVAD inflow cannula", at: add(apex, dd, 2.4), dir: toApex, signal: "lvad", modes: ["pw"] });
    sites.push({ id: "tdi_lat", label: "Lateral mitral annulus", at: mvL, dir: toApex, signal: "tdi_lat", modes: ["tdi"] });
    sites.push({ id: "tdi_sept", label: "Septal mitral annulus", at: mvS, dir: toApex, signal: "tdi_sept", modes: ["tdi"] });
    if (tvLat) sites.push({ id: "tdi_rv", label: "Tricuspid annulus, RV free wall (s')", at: tvLat, dir: toApex, signal: "tdi_rv", modes: ["tdi"] });
    if (tvLat) sites.push({ id: "tapse", label: "TAPSE (lateral tricuspid annulus)", at: add(tvLat, toApex, 0.4), dir: toApex, modes: ["mmode"] });
    sites.push({ id: "mapse", label: "MAPSE (lateral mitral annulus)", at: add(mvL, toApex, 0.4), dir: toApex, modes: ["mmode"] });
    void tvSep;
  } else {
    if (rvFreeMid) sites.push({ id: "sc_rv", label: "RV free wall (diastolic collapse)", at: add(rvFreeMid, nS, 0.6), dir: { x: 0, y: 1 }, modes: ["mmode", "color"] });
    sites.push({ id: "sc_mv", label: "Left heart inflow", at: add(mvMid, toApex, 0.6), dir: toApex, modes: ["color"] });
  }
  if (defect) sites.push({ id: "vsd", label: "Septal defect (shunt)", at: lerp(defect.lv, defect.rv, 0.6), dir: defect.jet, signal: "vsd", modes: ["cw", "pw"] });
  const scene: TteScene = {
    sites,
    jets,
    defect,
    shapes,
    solids,
    valves,
    post,
    labels,
    notes,
    window,
    lungSide: 1,
    ribs: !subcostal,
    chestWall: !subcostal,
    extent: base.y + Math.max(laDepth, raDepth) + 1.2,
    pericardium: true,
  };
  if (!subcostal) return scene;
  // Subcostal: rotate so the apex points to the right, RV nearest to the liver.
  const rot = (64 * Math.PI) / 180;
  const R = (p: P): P => ({ x: p.x * Math.cos(rot) - p.y * Math.sin(rot), y: p.x * Math.sin(rot) + p.y * Math.cos(rot) });
  const c = R(lerp(apex, base, 0.55));
  const target: P = { x: 1.6 - 0.3 * b.resp, y: 9.0 + r * 0.8 + 0.4 - 0.55 * b.resp };
  scene.xf = { rot, tx: target.x - c.x, ty: target.y - c.y };
  const toScreen = (p: P): P => add(R(p), { x: scene.xf!.tx, y: scene.xf!.ty });
  let heartTop = Infinity;
  let heartTopX = 0;
  for (const sh of shapes)
    for (const p of sh.pts) {
      const s = toScreen(p);
      if (s.y < heartTop) {
        heartTop = s.y;
        heartTopX = s.x;
      }
    }
  scene.extent = 18;
  scene.pre = (g) => paintLiver(g, heartTop - 0.5 - eff, heartTopX, b, false);
  return scene;
}

/** Liver (near field of the subcostal views) with hepatic veins, portal triads and the diaphragm. */
function paintLiver(g: G, diaTop: number, diaX: number, b: Beat, deep: boolean) {
  const W = 25;
  const dia = (x: number) => diaTop + 0.028 * (x - diaX) ** 2 - (deep ? 0 : 0);
  // abdominal wall
  g.fillStyle = tissue(0.55);
  g.fillRect(-W, 0, 2 * W, 0.15);
  g.fillStyle = tissue(0.06);
  g.fillRect(-W, 0.15, 2 * W, 0.7);
  g.fillStyle = tissue(0.2);
  g.fillRect(-W, 0.85, 2 * W, 0.7);
  const pts: P[] = [{ x: -W, y: 1.55 }, { x: W, y: 1.55 }];
  for (let x = W; x >= -W; x -= 0.5) pts.push({ x, y: Math.max(1.6, dia(x)) });
  fillPoly(g, pts, tissue(0.13));
  // vessels in the liver (fixed pattern, drifting with respiration)
  const dy = -0.5 * b.resp;
  for (let i = 0; i < 9; i++) {
    const x = -7 + ((i * 3.7) % 13);
    const y = 2.8 + ((i * 2.3) % 4.5) + dy;
    if (y > dia(x) - 0.6) continue;
    const rr = 0.22 + ((i * 7) % 4) * 0.09;
    if (i % 3 === 0) {
      circle(g, { x, y }, rr + 0.12, tissue(0.6));
      circle(g, { x, y }, rr * 0.7, BLOOD);
    } else circle(g, { x, y }, rr, BLOOD);
  }
  const dl: P[] = [];
  for (let x = -W; x <= W; x += 0.5) dl.push({ x, y: Math.max(1.6, dia(x)) });
  strokeLine(g, dl, 0.28, tissue(0.85, 0.08));
}

// ------------------------------------------------------------------ IVC long axis
function sceneIVC(inp: SceneInput): TteScene {
  const { b, st, ctx } = inp;
  const { ra } = dims(b);
  const spont = !ctx?.intubated;
  const cvp = b.cvp;
  const dmax = clamp(1.25 + 0.085 * cvp, 0.7, 2.8);
  // spontaneous breathing collapses the IVC on inspiration; positive pressure distends it
  const coll = spont ? clamp(0.6 - 0.04 * (cvp - 4), 0.04, 0.75) : -clamp(0.22 - 0.013 * (cvp - 6), 0.02, 0.25);
  const Dv = clamp(dmax * (1 - coll * b.resp) * (spont ? 1 : 1 / (1 - coll)), 0.25, 3.2);
  const shift = { x: 0.4 * b.resp, y: -0.5 * b.resp };
  const y0 = 8.6;
  const raC: P = add({ x: 4.6 + ra * 0.25, y: y0 - 0.4 }, shift);
  const ivcC = spline([add({ x: -12, y: y0 + 0.6 }, shift), add({ x: -4, y: y0 + 0.3 }, shift), add({ x: 1, y: y0 }, shift), add({ x: 3.4, y: y0 - 0.25 }, shift)], 8);
  const ivc = ribbon(ivcC, (v) => Dv * (1 + 0.35 * Math.max(0, v - 0.78) / 0.22));
  const hv = ribbon(spline([add({ x: -4.2, y: 3.6 }, shift), add({ x: -2.2, y: 4.6 }, shift), add({ x: -0.2, y: 6.6 }, shift), add({ x: 1.4, y: y0 - Dv * 0.3 }, shift)], 6), (v) => 0.35 + 0.3 * v);
  const raPoly = ellipsePoly(raC, ra * 0.62, ra * 0.5, -0.25, 40);
  const notes: TteScene["notes"] = [];
  const diaX = 3.0 + shift.x;
  const fl = b.fl;
  const hvPts = spline([add({ x: -4.2, y: 3.6 }, shift), add({ x: -2.2, y: 4.6 }, shift), add({ x: -0.2, y: 6.6 }, shift), add({ x: 1.4, y: y0 - Dv * 0.3 }, shift)], 3);
  const jets: Jet[] = [];
  if (fl && Math.abs(fl.caval) > 6) {
    const iv = ivcC.filter((_, i) => i % 3 === 0);
    jets.push({ pts: iv, w: iv.map(() => Dv * 0.8), v: iv.map((_, i) => fl.caval * 0.55 * (0.7 + (0.5 * i) / iv.length)), turb: 0 });
    jets.push({ pts: hvPts, w: hvPts.map(() => 0.45), v: hvPts.map(() => fl.caval * 0.75), turb: 0 });
  }
  const hvAt = hvPts[Math.round(hvPts.length * 0.45)];
  const hvDir = norm(sub(hvPts[Math.round(hvPts.length * 0.45) + 1], hvAt));
  const sites: Site[] = [
    { id: "ivc_m", label: "IVC 2 cm from the RA (collapse)", at: add({ x: 0.6, y: y0 }, shift), dir: { x: 1, y: 0 }, modes: ["mmode", "color"] },
    { id: "hv", label: "Hepatic vein", at: hvAt, dir: hvDir, signal: "hepatic", modes: ["pw", "color"] },
    { id: "ivc_pw", label: "IVC flow", at: add({ x: -1.5, y: y0 + 0.2 }, shift), dir: { x: 1, y: -0.05 }, signal: "ivc", modes: ["pw"] },
  ];
  return {
    sites,
    jets,
    shapes: [
      { pts: ivc.poly, wall: 0.14 },
      { pts: hv.poly, wall: 0.1 },
      { pts: raPoly, wall: 0.2 },
    ],
    solids: [],
    valves: [{ hinge: add({ x: 3.2, y: y0 + Dv * 0.45 }, shift), closed: add({ x: 4.1, y: y0 + 0.1 }, shift), open: add({ x: 4.1, y: y0 + 0.1 }, shift), k: 0, w: 0.07 }],
    pre: (g) => {
      paintLiver(g, 30, 0, b, true);
      // liver ends at the diaphragm, which curves down behind the right atrium
      const dia = spline([add({ x: diaX - 0.6, y: 1.6 }, shift), add({ x: diaX + 0.2, y: 5 }, shift), add({ x: diaX - 0.2, y: 9.5 }, shift), add({ x: diaX - 1.2, y: 15 }, shift)], 6);
      const right = [...dia, { x: 25, y: 16 }, { x: 25, y: 1.6 }];
      fillPoly(g, right, tissue(0.1));
      strokeLine(g, dia, 0.28, tissue(0.85, 0.08));
      // posterior: caudate / retroperitoneum
      fillPoly(g, [{ x: -25, y: y0 + 2.4 }, { x: diaX - 0.5, y: y0 + 2.2 }, { x: diaX - 1.5, y: 25 }, { x: -25, y: 25 }], tissue(0.1));
    },
    post: (g) => {
      const cann = st?.ecmo?.circuit?.cannulae;
      if (cann) {
        const fem = cann.drainage.site.includes("Femoral");
        const at = (x: number): P => add({ x, y: y0 + 0.6 * Math.max(0, -x / 12) - 0.25 * Math.max(0, (x - 1) / 2.4) }, shift);
        const rad = (cann.drainage.size_fr / 3 / 10) * 0.5;
        if (cann.configuration === "VV_Dual_Lumen") {
          const tipX = -1.0 - cann.drainage.depth_offset_cm;
          const pts: P[] = [];
          for (let x = 8; x >= tipX; x -= 0.5) pts.push(at(x));
          catheter(g, pts, rad, 0.55);
          notes.push([cann.drainage.depth_offset_cm > 3 ? "dual-lumen tip too deep (hepatic)" : "dual-lumen cannula", add(at(tipX), { x: -1.5, y: 1.4 }), Math.abs(cann.drainage.depth_offset_cm) >= 3 ? "rgba(255,90,90,0.95)" : undefined]);
        } else if (fem) {
          const want = cann.configuration.startsWith("VA") || cann.configuration === "V_AV_Hybrid" ? 2.6 : -1.0;
          const tipX = want + cann.drainage.depth_offset_cm;
          const pts: P[] = [];
          for (let x = -12; x <= tipX; x += 0.5) pts.push(at(x));
          catheter(g, pts, rad, 0.55);
          for (let x = tipX - 0.4; x > tipX - 8; x -= 1.1) circle(g, add(at(x), { x: 0, y: rad * 0.9 }), 0.09, tissue(1, 0.3));
          const off = cann.drainage.depth_offset_cm;
          notes.push([off > 3 ? "drainage tip in the RA (advanced)" : off < -3 ? "drainage tip low in the IVC" : "drainage cannula tip", add(at(tipX), { x: -1.2, y: -Dv - 0.6 }), Math.abs(off) >= 3 ? "rgba(255,90,90,0.95)" : "rgba(255,220,120,0.95)"]);
        }
      }
      const rp = st?.impella_rp;
      if (rp) {
        const pts: P[] = [];
        for (let x = -12; x <= 5; x += 0.5) pts.push(add({ x, y: y0 + 0.6 * Math.max(0, -x / 12) - 0.2 * Math.max(0, x / 5) - 0.25 }, shift));
        catheter(g, pts, 0.25, 0.45);
        notes.push(["Right-sided microaxial pump (from the femoral vein)", add({ x: -6, y: y0 - 1.4 }, shift)]);
      }
    },
    labels: [
      ["Liver", add({ x: -4.5, y: 4.2 }, shift)],
      ["IVC", add({ x: -5.5, y: y0 + 0.1 }, shift)],
      ["HV", add({ x: -2.6, y: 4.5 }, shift)],
      ["RA", raC],
    ],
    notes,
    window: "subcostal",
    lungSide: 1,
    ribs: false,
    chestWall: false,
    extent: 15,
    pericardium: false,
    measure: Dv,
  };
}

export function buildScene(view: TteView, inp: SceneInput): TteScene {
  switch (view) {
    case "plax":
      return scenePLAX(inp);
    case "psax_pm":
      return scenePSAXmid(inp);
    case "psax_av":
      return scenePSAXav(inp);
    case "a4c":
    case "a5c":
    case "a2c":
    case "sc4c":
      return sceneApical(inp, view);
    case "ivc":
      return sceneIVC(inp);
  }
}
