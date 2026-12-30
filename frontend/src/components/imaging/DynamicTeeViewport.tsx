"use client";

import { useEffect, useRef, useState } from "react";
import { PlaybackClock } from "@/lib/playback";
import { waveforms } from "@/lib/waveformBuffer";
import { useSimStore } from "@/store/useSimStore";
import {
  add,
  bagArc,
  clamp,
  dist,
  dot,
  lerp,
  mul,
  norm,
  normals,
  onBorder,
  type P,
  perimeter,
  perp,
  pinEnds,
  ribbon,
  spline,
  sub,
  ventricle,
  type Ventricle,
} from "./teeGeometry";
import { tissue, UltrasoundImager } from "./ultrasoundImager";
import { deviceJet, type DopplerCtx, type FlowNow, flowNow, inflowJet, type Jet, outflowJet, paintDefect, regurgJet, type SeptalDefect, septalDefect, shuntJet, type Site } from "./doppler";
import { DopplerController, type DopplerKnobs, siteModes } from "./echoDoppler";
import { teichholzDiameter } from "./tteScenes";
import EchoDopplerControls from "./EchoDopplerControls";

/**
 * Synthetic, live transoesophageal echo. Nothing is a recorded loop: every frame is built from the
 * engine's instantaneous values at the shared playback position.
 *
 * - Chamber sizes follow the engine volumes sample by sample: LV and RV (lvv, rvv), RA and LA
 *   (rav, lav). Long-axis shortening moves the mitral / tricuspid annuli toward the apex (MAPSE,
 *   TAPSE) in proportion to the ejected fraction of the last beats.
 * - Anatomy is contiguous: the RV is built on the LV's septal border (one shared septum), atria hang
 *   on their annuli and share the interatrial septum, vessels attach to their valve rings. Every
 *   cavity is stroked with its wall thickness and then carved out, so adjacent walls fuse.
 * - Wall thickness keeps myocardial area constant (thickens as the LV empties). Septal position
 *   from the instantaneous RV-LV pressure gradient and from LV device suction.
 * - Valves open with their own flows: mitral (mvf), aortic (aof), tricuspid (tvf), pulmonic (pvf).
 *   A closed aortic valve with LV stasis and no LV device flow shows spontaneous echo contrast.
 * - Devices: Microaxial pump across the aortic valve, durable LVAD inflow at the apex, right-sided microaxial pump
 *   (RA -> tricuspid -> RV -> PA), RVAD / venous ECMO cannula tips, PA catheter.
 *
 * Rendering goes through the same simulated scanner as the transthoracic echo (ultrasoundImager.ts):
 * each frame is painted as acoustic properties (echogenicity, attenuation), every scan line is traced
 * from the probe so catheters and cannulae cast shadows and ring down, speckle is formed by the
 * point-spread function (finer than TTE: 5-7 MHz probe), then time-gain compensation, log compression,
 * persistence and scan conversion. TEE-specific: no ribs or lung in the way, a bright oesophageal-wall
 * near field under the probe, the LA right in the near field, 90° sector. Depth and gain are adjustable.
 * Geometry is schematic, not a measurement tool.
 */

type View = "me_4c" | "me_lax" | "rv_io" | "bicaval" | "plax";

const VIEW_LABEL: Record<View, [string, string, string]> = {
  me_4c: ["ME 4C", "TEE mid-oesophageal four-chamber (~0°)", "0°"],
  me_lax: ["ME LAX", "TEE mid-oesophageal long axis (~120°)", "120°"],
  rv_io: ["RV in-out", "TEE mid-oesophageal RV inflow-outflow (~60°): RA, tricuspid, RV, RVOT, pulmonic valve, PA", "60°"],
  bicaval: ["Bicaval", "TEE mid-oesophageal bicaval (~100°): IVC, RA, SVC, interatrial septum", "100°"],
  plax: ["PLAX", "TTE parasternal long axis", "TTE"],
};
const VIEW_ORDER: View[] = ["me_4c", "me_lax", "rv_io", "bicaval", "plax"];

const PROBE = { x: 0.5, y: 0.04 };
const SECTOR_R = 0.93;
const HALF_ANGLE_DEG = 45;
const SECTOR_HALF_ANGLE = (HALF_ANGLE_DEG * Math.PI) / 180;
const CM = SECTOR_R / 15; // scene units per cm (scenes are laid out for 15 cm)

/** Acoustic properties (see ultrasoundImager.ts): echogenicity, attenuation. */
const BLOOD = tissue(0.012);
const VALVE = tissue(0.85, 0.06);
const BACKGROUND = tissue(0.085);

/**
 * Tissue heterogeneity: a smooth value-noise texture of echogenicity between lo and hi (attenuation
 * fixed), so the pericardium is brighter in places and drops out in others, and myocardium and fat
 * are not uniformly grey, as in a real image.
 */
function heteroTexture(lo: number, hi: number, cell: number, atten: number, seed: number): HTMLCanvasElement {
  const N = 128;
  const c = document.createElement("canvas");
  c.width = N;
  c.height = N;
  const x = c.getContext("2d")!;
  const img = x.createImageData(N, N);
  let a = seed >>> 0 || 1;
  const rnd = () => {
    a ^= a << 13;
    a ^= a >>> 17;
    a ^= a << 5;
    return (a >>> 0) / 4294967296;
  };
  const G = Math.ceil(N / cell);
  const grid = Array.from({ length: G * G }, rnd);
  const at = (i: number, j: number) => grid[((j + G) % G) * G + ((i + G) % G)];
  for (let y = 0; y < N; y++) {
    for (let xx = 0; xx < N; xx++) {
      const fx = xx / cell;
      const fy = y / cell;
      const i = Math.floor(fx);
      const j = Math.floor(fy);
      const u = fx - i;
      const v = fy - j;
      const su = u * u * (3 - 2 * u);
      const sv = v * v * (3 - 2 * v);
      const n = (at(i, j) * (1 - su) + at(i + 1, j) * su) * (1 - sv) + (at(i, j + 1) * (1 - su) + at(i + 1, j + 1) * su) * sv;
      const o = (y * N + xx) * 4;
      img.data[o] = Math.round((lo + (hi - lo) * n) * 255);
      img.data[o + 1] = Math.round(atten * 255);
      img.data[o + 2] = 0;
      img.data[o + 3] = 255;
    }
  }
  x.putImageData(img, 0, 0);
  return c;
}
/** Map a display grey (scene drawing colours) to a specular device / tissue reflector. */
function ech(color: string): string {
  const m = color.match(/rgba?\(([^)]+)\)/);
  let v: number;
  let a = 1;
  if (m) {
    const parts = m[1].split(",").map((x) => Number(x));
    v = parts[0] / 255;
    if (parts.length > 3) a = parts[3];
  } else {
    v = parseInt(color.slice(1, 3), 16) / 255;
  }
  const lvl = v * (0.35 + 0.65 * a);
  return lvl > 0.9 ? tissue(1, 0.5) : tissue(lvl * 0.95, lvl * 0.25);
}

interface Shape {
  pts: P[];
  wall: number;
}
interface Valve {
  hinge: P;
  closed: P;
  open: P;
  k: number;
  curl?: number;
}
interface Scene {
  shapes: Shape[];
  solids: P[][]; // myocardial septa / junctions
  fill?: P[][]; // non-myocardial tissue between chambers (fat, fibrous skeleton)
  valves: Valve[];
  defect?: SeptalDefect;
  draw?: () => void; // devices etc. (echogenic, drawn into the image)
  labels: [string, P][];
  notes: [string, P, string?][];
  lvFrame?: Ventricle; // for smoke
  sites?: Site[];
  jets?: Jet[];
}

const J = (...js: (Jet | null | Jet[])[]): Jet[] => js.flatMap((j) => (j === null ? [] : Array.isArray(j) ? j : [j]));

interface Smoke {
  s: number;
  r: number;
  phase: number;
  speed: number;
}

export default function DynamicTeeViewport() {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [view, setView] = useState<View>("me_4c");
  const [depth, setDepth] = useState(15);
  const [gain, setGain] = useState(0);
  const [labels, setLabels] = useState(true);
  const viewRef = useRef<View>(view);
  viewRef.current = view;
  const [dk, setDk] = useState<DopplerKnobs>({ mode: "2d", siteId: null, scale: 1, baseline: 0, measure: true, sound: false });
  const [siteList, setSiteList] = useState<{ id: string; label: string }[]>([]);
  const setK = (k: Partial<DopplerKnobs>) => setDk((o) => ({ ...o, ...k }));
  const knobs = useRef({ depth, gain, labels, dk });
  knobs.current = { depth, gain, labels, dk };

  useEffect(() => {
    const wrap = wrapRef.current!;
    const canvas = canvasRef.current!;
    const ctx = canvas.getContext("2d")!;
    // 5-7 MHz multiplane probe: finer speckle than the 2.5 MHz transthoracic probe
    const imager = new UltrasoundImager(HALF_ANGLE_DEG, 620, { resolution: 0.8, attenuation: 0.5, seed: 5 });
    const g = imager.mg;
    const dop = new DopplerController(imager);
    let siteKey = "";
    const periTex = g.createPattern(heteroTexture(0.32, 0.85, 16, 0.025, 7), "repeat")!;
    const myoTex = g.createPattern(heteroTexture(0.13, 0.22, 10, 0, 31), "repeat")!;
    const fatTex = g.createPattern(heteroTexture(0.07, 0.15, 12, 0, 77), "repeat")!;
    const clock = new PlaybackClock();
    const smoke: Smoke[] = Array.from({ length: 220 }, (_, i) => ({
      s: ((i * 37) % 100) / 100,
      r: (((i * 53) % 100) / 100) * 2 - 1,
      phase: (i * 0.61) % (2 * Math.PI),
      speed: 0.02 + ((i * 17) % 10) / 400,
    }));
    const valveState: Record<string, number> = {};
    let size = 0;
    let raf = 0;
    let lastNow = performance.now();
    let mirror = false;
    let zoom = { k: 1, c: { x: 0.5, y: 0.45 }, dy: 0 }; // per-view framing
    let ox = 0;
    // scene units -> pixels: probe position and scale, either in the acoustic map or on screen
    let PX = 0;
    let PY = 0;
    let S = 1;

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
    /** Max of a channel over the last `sec` seconds (for ejected-fraction driven annular motion). */
    const recentMax = (ch: Parameters<typeof waveforms.at>[0], idx: number, sec: number) => {
      let m = -Infinity;
      const n = Math.round(waveforms.sampleRate * sec);
      for (let i = 0; i < n; i += 2) {
        const v = waveforms.at(ch, idx - i);
        if (!Number.isNaN(v) && v > m) m = v;
      }
      return m;
    };
    /** Smoothed valve opening 0..1 from its flow (fast attack, slightly slower close). */
    const valve = (key: string, flow: number, full: number, dt: number) => {
      // the aortic cusps separate in proportion to what crosses them: a trickle barely opens the valve
      const target = flow > 1 ? Math.min(1, key === "av" ? 0.15 + flow / 330 : 0.4 + flow / full) : 0;
      const cur = valveState[key] ?? 0;
      const tau = target > cur ? 0.02 : 0.035;
      valveState[key] = cur + (target - cur) * Math.min(1, dt / tau);
      return valveState[key];
    };

    const X = (p0: P): [number, number] => {
      const p = { x: zoom.c.x + (p0.x - zoom.c.x) * zoom.k, y: zoom.c.y + (p0.y - zoom.c.y) * zoom.k + zoom.dy };
      return [PX + (p.x - PROBE.x) * S, PY + ((mirror ? 1.06 - p.y : p.y) - PROBE.y) * S];
    };
    const trace = (c: CanvasRenderingContext2D, pts: P[], close: boolean) => {
      c.beginPath();
      pts.forEach((p, i) => (i === 0 ? c.moveTo(...X(p)) : c.lineTo(...X(p))));
      if (close) c.closePath();
    };
    const line = (pts: P[], width: number, color: string, alpha = 1) => {
      g.globalAlpha = alpha;
      g.strokeStyle = ech(color);
      g.lineWidth = Math.max(1, width * S);
      g.lineCap = "round";
      g.lineJoin = "round";
      trace(g, pts, false);
      g.stroke();
      g.globalAlpha = 1;
    };
    /** Echogenic catheter: two bright parallel walls (gap > 0) or a single line. */
    const catheter = (pts: P[], gap: number, color = "#f4f4f5", alpha = 1) => {
      const ns = normals(pts, () => 1);
      for (const off of gap > 0 ? [-gap, gap] : [0]) line(pts.map((p, i) => add(p, ns[i], off)), 0.0045, color, alpha);
    };
    const dot2 = (p: P, r = 3) => {
      const [x, y] = X(p);
      const rr = (r / 420) * S;
      g.fillStyle = tissue(1, 0.6);
      g.fillRect(x - rr, y - rr, 2 * rr, 2 * rr);
    };

    // ------------------------------------------------------------------ scenes
    const readouts = () => useSimStore.getState().readouts;

    /** Shared values for all views at this sample. */
    interface Beat {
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
      lvEject: number; // fraction of the recent max volume ejected so far (0..)
      rvEject: number;
      bow: number;
      suction: boolean;
      dt: number;
      fl?: FlowNow;
      vsdSeverity: number;
    }

    const lvWall = (poly: P[]) => clamp(0.058 / perimeter(poly), 0.028, 0.075);

    /** Mid-oesophageal four-chamber: RA/RV on the left of the screen, LA/LV on the right. */
    const scene4C = (b: Beat): Scene => {
      const st = readouts();
      const apex: P = { x: 0.545, y: 0.88 };
      const d = norm({ x: -0.17, y: 1 });
      const L = 0.5 * clamp(b.lvv / 120, 0.3, 2.6) ** 0.18;
      const base = add(apex, d, -L);
      let nS = perp(d);
      if (nS.x > 0) nS = mul(nS, -1); // toward the RV (screen left)
      const hb = 0.1 + 0.012 * clamp(b.lvv / 120 - 1, -0.5, 1);
      const mvS = add(base, nS, hb);
      const mvL = add(base, nS, -hb);
      const hMax = clamp(0.135 * (b.lvv / 120) ** 0.5, 0.05, 0.236);
      const lv = ventricle(mvS, mvL, apex, hMax, b.bow);
      const wall = lvWall(lv.poly);
      const ts = wall * 1.05;
      // RV on the septum. Dilated RV becomes apex-forming; TAPSE moves the TV hinge toward the apex.
      const rvRatio = b.rvv / 110;
      const uR = Math.max(clamp(0.64 + 0.24 * (rvRatio - 1), 0.55, 0.93), b.vsdSeverity > 0 ? 0.84 : 0);
      const u0 = 0.05 + 0.32 * clamp(b.rvEject, 0, 0.6) * 0.5;
      const N = lv.sept.length - 1;
      const i0 = Math.round(u0 * N);
      const i1 = Math.round(uR * N);
      const border = lv.sept.slice(i0, i1 + 1);
      const ns = normals(border, (_p, n) => dot(n, lv.nS));
      const rw = clamp(0.1 * rvRatio ** 0.55, 0.045, 0.2);
      const rv = onBorder(border, ns, ts, (v) => rw * (v < 0.2 ? 0.86 + 0.14 * Math.sin((Math.PI / 2) * (v / 0.2)) : Math.max(0, 1 - ((v - 0.2) / 0.8) ** 2) ** 0.75));
      const tvS = rv.sept[0];
      const tvL = rv.free[0];
      // Atria on their annuli, IAS between them.
      const up = mul(d, -1);
      const laDepth = clamp(0.095 * (b.lav / 70) ** 0.5, 0.05, Math.min(0.27, dot(sub(lv.base, PROBE), d) - 0.06));
      const raDepth = clamp(0.1 * (b.rav / 45) ** 0.5, 0.055, 0.26);
      const laArc = bagArc(mvS, mvL, up, laDepth, { widen2: laDepth * 0.18, lean: -0.2 });
      const raArc = bagArc(tvL, tvS, up, raDepth, { widen1: raDepth * 0.35, lean: 0.1 });
      const ias = [mvS, add(mvS, up, laDepth * 0.85), add(tvS, up, raDepth * 0.8), tvS];
      const crux = [mvS, tvS, rv.sept[Math.min(4, rv.sept.length - 1)], lv.sept[Math.min(i0 + 4, N)]];

      const mvMid = lerp(mvS, mvL, 0.5);
      const tvMid = lerp(tvS, tvL, 0.5);
      const mvCo = add(mvMid, d, 0.022);
      const tvDir = norm(add(lerp(rv.sept[3], rv.free[3], 0.5), tvMid, -1));
      const tvCo = add(tvMid, tvDir, 0.02);
      const valves: Valve[] = [
        { hinge: mvS, closed: mvCo, open: add(mvS, norm(add(d, lv.nS, -0.1)), 0.105), k: b.mv, curl: 0.01 },
        { hinge: mvL, closed: mvCo, open: add(mvL, norm(add(d, lv.nS, 0.15)), 0.07), k: b.mv, curl: -0.008 },
        { hinge: tvS, closed: tvCo, open: add(tvS, norm(add(tvDir, lv.nS, -0.15)), 0.075), k: b.tv, curl: -0.008 },
        { hinge: tvL, closed: tvCo, open: add(tvL, norm(add(tvDir, lv.nS, 0.2)), 0.095), k: b.tv, curl: 0.008 },
      ];
      const imp = st?.impella ?? null;
      const hm3 = st?.heartmate3 ?? null;
      const rp = st?.impella_rp ?? null;
      const fl = b.fl;
      // apical-septal defect, oblique toward the apex so the jet is not square to the beam
      const defect = septalDefect(lv.sept[Math.round(N * 0.55)], lv.nS, ts, mul(d, 0.6), b.vsdSeverity, CM);
      const jets = fl
        ? J(
            inflowJet(mvMid, d, hb * 1.2, L * 0.6, fl.mv, CM),
            regurgJet(mvCo, up, fl.mr, fl.mrAmp, laDepth * 0.95, CM),
            inflowJet(tvMid, tvDir, dist(tvS, tvL) * 0.6, L * 0.5, fl.tv, CM),
            regurgJet(tvCo, up, fl.tr, fl.trAmp, raDepth * 0.95, CM),
            fl.devKind === "lvad" && fl.dev > 8
              ? { pts: [lv.at(0.45, 0), lv.at(0.7, 0), add(lv.apex, d, -0.075)], w: [0.2, 0.13, 0.08], v: [0.15, 0.4, 1].map((k) => k * fl.dev), turb: 0.15 }
              : null,
            shuntJet(defect, fl.vsd, fl.vsdAmp, fl.vsd > 0 ? rw * 0.8 : 3.6 * CM, CM),
          )
        : [];
      const sites: Site[] = [
        { id: "mv", label: "Mitral inflow (leaflet tips)", at: add(mvMid, d, 0.7 * CM), dir: norm(sub(mvMid, PROBE)), signal: "mv", modes: ["pw", "cw"] },
        { id: "tv", label: "Tricuspid inflow / TR (RVSP)", at: add(tvMid, tvDir, 0.6 * CM), dir: norm(sub(tvMid, PROBE)), signal: "tv", modes: ["pw", "cw"] },
        { id: "tdi_lat", label: "Lateral mitral annulus", at: mvL, dir: d, signal: "tdi_lat", modes: ["tdi"] },
        { id: "tdi_sept", label: "Septal mitral annulus", at: mvS, dir: d, signal: "tdi_sept", modes: ["tdi"] },
        { id: "tdi_rv", label: "Tricuspid annulus, RV free wall (s')", at: tvL, dir: d, signal: "tdi_rv", modes: ["tdi"] },
        { id: "tapse", label: "Lateral tricuspid annulus (TAPSE)", at: add(tvL, d, 0.4 * CM), dir: d, modes: ["mmode"] },
        { id: "mapse", label: "Lateral mitral annulus (MAPSE)", at: add(mvL, d, 0.4 * CM), dir: d, modes: ["mmode"] },
      ];
      if (defect) sites.push({ id: "vsd", label: "Septal defect (shunt)", at: lerp(defect.lv, defect.rv, 0.6), dir: defect.jet, signal: "vsd", modes: ["cw", "pw"] });
      if (hm3) sites.push({ id: "lvad", label: "LVAD inflow cannula", at: add(lv.apex, d, -0.11), dir: d, signal: "lvad", modes: ["pw"] });
      const lafa = st?.temp_lvad?.percutaneous ?? null;
      const notes: Scene["notes"] = [];
      const draw = () => {
        if (lafa) {
          // Transseptal LA-FA inflow: from the IVC through the RA, across the IAS (fossa) into the LA.
          const raC = add(tvMid, up, raDepth * 0.6);
          const fossa = lerp(add(mvS, up, laDepth * 0.5), add(tvS, up, raDepth * 0.5), 0.5);
          const laC = add(mvMid, up, laDepth * 0.5);
          const entry = add(raC, { x: -0.06, y: -0.1 });
          const tip = lafa.inflow_position === "la" ? laC : lafa.inflow_position === "partial_ra" ? fossa : add(raC, { x: 0.02, y: 0.02 });
          const pts = lafa.inflow_position === "ra" ? [entry, raC, tip] : [entry, raC, fossa, tip];
          catheter(spline(pts, 6), 0.017);
          dot2(tip, 4);
          const bad = lafa.inflow_position !== "la";
          notes.push([bad ? (lafa.inflow_position === "ra" ? "LA-FA cannula tip in RA (migrated)" : "LA-FA side holes in RA") : "LA-FA transseptal cannula in LA",
            add(tip, { x: 0.03, y: -0.04 }), bad ? "rgba(255,90,90,0.95)" : undefined]);
        }
        if (hm3) {
          const tip = add(lv.apex, d, -0.075);
          const tail = add(lv.apex, d, 0.06);
          for (const k of [1, -1]) line([add(tail, lv.nS, 0.018 * k), add(tip, lv.nS, 0.018 * k)], 0.006, "#f5f5f5");
        }
        if (imp) {
          // The catheter crosses the LVOT anterior to this plane: seen as a bright tube in the LV.
          const depth = imp.position === "too_deep" ? 0.62 : imp.position === "in_aorta" ? 0 : 0.36;
          if (depth > 0) {
            const r = imp.position === "inlet_against_wall" ? 0.75 : 0.25;
            const pts = [lv.at(0, 0.3), lv.at(depth * 0.5, r * 0.6), lv.at(depth, r)];
            catheter(spline(pts, 6), 0.006);
            dot2(lv.at(depth, r));
            if (b.suction) notes.push(["◀ inlet", add(lv.at(depth, r), { x: 0.02, y: 0 }), "rgba(255,60,60,0.95)"]);
          }
        }
        drawVent(lv.apex, d, mvMid, up, laDepth, lv.at(0.32, 0), notes);
        if (rp) {
          const raC = add(tvMid, up, raDepth * 0.6);
          const pts = [add(raC, { x: -0.04, y: -0.08 }), raC, tvMid, lerp(rv.sept[Math.round(rv.sept.length * 0.4)], rv.free[Math.round(rv.free.length * 0.4)], 0.45)];
          catheter(spline(pts, 6), 0.006);
          notes.push(["Right-sided microaxial pump: RA → RV (to PA out of plane)", add(lv.apex, { x: -0.36, y: -0.04 })]);
        }
      };
      return {
        shapes: [
          { pts: lv.poly, wall },
          { pts: rv.poly, wall: 0.022 },
          { pts: [...laArc], wall: 0.016 },
          { pts: [...raArc], wall: 0.016 },
        ],
        solids: [ias, crux],
        valves,
        defect,
        draw,
        sites,
        jets,
        labels: [
          ["LV", lv.at(0.5, 0)],
          ["RV", lerp(rv.sept[Math.round(rv.sept.length * 0.35)], rv.free[Math.round(rv.free.length * 0.35)], 0.5)],
          ["LA", add(mvMid, up, laDepth * 0.55)],
          ["RA", add(tvMid, up, raDepth * 0.55)],
        ],
        notes,
        lvFrame: lv,
      };
    };

    /** Surgical vent cannula (VA-ECMO): LV apex, RSPV across the mitral valve, LA roof; PA vent is out of these planes. */
    const drawVent = (apex: P, d: P, mvMid: P, laDir: P, laDepth: number, lvMid: P, notes: Scene["notes"]) => {
      const v = readouts()?.ecmo?.surgical_vent;
      if (!v || v.inserting_s != null) return;
      let tip: P | null = null;
      if (v.site === "lv_apex") {
        tip = add(apex, d, -0.09);
        catheter([add(apex, d, 0.07), tip], 0.007);
      } else if (v.site === "rspv_lv") {
        tip = lvMid;
        catheter(spline([add(mvMid, laDir, laDepth * 0.95), add(mvMid, laDir, laDepth * 0.4), mvMid, lvMid], 6), 0.007);
      } else if (v.site === "la") {
        tip = add(mvMid, laDir, laDepth * 0.45);
        catheter([add(mvMid, laDir, laDepth * 1.0), tip], 0.007);
      } else {
        notes.push(["PA vent (out of plane)", add(apex, { x: -0.36, y: 0.08 })]);
        return;
      }
      dot2(tip);
      if (v.suction) notes.push(["◀ walls on vent", add(tip, { x: 0.03, y: 0 }), "rgba(255,60,60,0.95)"]);
      else notes.push([v.site === "la" ? "LA vent" : "LV vent", add(tip, { x: 0.03, y: 0.02 })]);
    };

    /** Mid-oesophageal long axis (and PLAX, its vertical mirror). */
    const sceneLAX = (b: Beat): Scene => {
      const st = readouts();
      const apex: P = { x: 0.27, y: 0.83 };
      const d = norm({ x: -0.5, y: 0.87 });
      const L = 0.44 * clamp(b.lvv / 120, 0.3, 2.6) ** 0.18;
      const base = add(apex, d, -L);
      let nS = perp(d);
      if (nS.x < 0) nS = mul(nS, -1); // anteroseptum toward the lower right
      const mvP = add(base, nS, -0.125);
      const mvA = add(base, nS, 0.004); // anterior mitral leaflet hinge = posterior aortic annulus
      const aoDir = norm({ x: 0.88, y: -0.4 });
      let q = perp(aoDir);
      if (dot(q, nS) < 0) q = mul(q, -1);
      const r = 0.058;
      const avC = add(mvA, q, r);
      const avA = add(mvA, q, 2 * r);
      const hMax = clamp(0.115 * (b.lvv / 120) ** 0.5, 0.045, 0.2);
      const lv = ventricle(avA, mvP, apex, hMax, b.bow);
      const wall = lvWall(lv.poly);
      const ts = wall * 1.05;
      // Aortic root: LVOT -> sinuses -> STJ -> ascending aorta.
      const root = (k: number, side: 1 | -1) => add(add(avC, aoDir, k), q, side * r * (k > 0.01 && k < 0.13 ? 1 + 0.24 * Math.sin((Math.PI * (k - 0.01)) / 0.12) : k >= 0.13 ? 0.97 : 1));
      const ks: number[] = [];
      for (let k = -0.05; k <= 0.62; k += 0.015) ks.push(k);
      const aorta = [...ks.map((k) => root(k, -1)), ...[...ks].reverse().map((k) => root(k, 1))];
      // RVOT: continuous with the anteroseptum and wrapping anterior to the aortic root.
      const uR = Math.max(clamp(0.55 + 0.2 * (b.rvv / 110 - 1), 0.45, 0.85), b.vsdSeverity > 0 ? 0.75 : 0);
      const N = lv.sept.length - 1;
      const rootPart = spline([add(add(avA, aoDir, 0.22), q, 0.03), add(add(avA, aoDir, 0.1), q, 0.022), add(avA, q, 0.004)], 5).slice(0, -1);
      const border = [...rootPart, ...lv.sept.slice(2, Math.round(uR * N) + 1)];
      const ns = normals(border, (_p, n) => dot(n, add(nS, q)));
      const rw = clamp(0.085 * (b.rvv / 110) ** 0.55, 0.04, 0.17);
      const rv = onBorder(border, ns, ts, (v) => rw * (v < 0.12 ? 0.75 + 0.25 * Math.sin((Math.PI / 2) * (v / 0.12)) : Math.max(0, 1 - ((v - 0.12) / 0.88) ** 2) ** 0.6));
      // LA on the mitral annulus.
      let laDir = perp(sub(mvP, mvA));
      if (dot(laDir, d) > 0) laDir = mul(laDir, -1);
      const laDepth = clamp(0.1 * (b.lav / 70) ** 0.5, 0.05, Math.max(0.06, base.y - 0.11));
      const laArc = bagArc(mvA, mvP, laDir, laDepth, { widen2: laDepth * 0.35, lean: 0.1 });
      const fibrosa = [mvA, add(mvA, laDir, laDepth * 0.7), root(0.14, -1), root(0.02, -1)];
      const mvMid = lerp(mvA, mvP, 0.5);
      const mvCo = add(mvMid, d, 0.025);
      const avCo = add(avC, aoDir, 0.012);
      const valves: Valve[] = [
        { hinge: mvA, closed: mvCo, open: add(mvA, norm(add(d, nS, 0.25)), 0.11), k: b.mv, curl: 0.01 },
        { hinge: mvP, closed: mvCo, open: add(mvP, norm(add(d, nS, -0.1)), 0.07), k: b.mv, curl: -0.008 },
        { hinge: mvA, closed: avCo, open: add(mvA, aoDir, r * 1.05), k: b.av },
        { hinge: avA, closed: avCo, open: add(avA, aoDir, r * 1.05), k: b.av },
      ];
      const imp = st?.impella ?? null;
      const hm3 = st?.heartmate3 ?? null;
      const notes: Scene["notes"] = [];
      const fl = b.fl;
      const laC = add(mvMid, laDir, laDepth * 0.6);
      const defect = septalDefect(lv.sept[Math.round(N * 0.45)], lv.nS, ts, mul(d, 0.2), b.vsdSeverity, CM);
      const jets = fl
        ? J(
            inflowJet(mvMid, d, 0.06, L * 0.55, fl.mv, CM),
            regurgJet(mvCo, sub(laC, mvCo), fl.mr, fl.mrAmp, laDepth * 0.95, CM),
            outflowJet(lv.at(0.3, 0.45), avC, aoDir, r * 1.6, 0.3, fl.lvot, CM),
            regurgJet(avCo, sub(lv.at(0.3, 0.4), avCo), fl.ar, fl.arAmp, 5 * CM, CM),
            fl.devKind === "impella" ? deviceJet(add(avC, aoDir, 0.13), aoDir, Math.min(fl.dev, 420), 0.22, 0.025, 0.9) : null,
            shuntJet(defect, fl.vsd, fl.vsdAmp, fl.vsd > 0 ? rw * 0.85 : 3.4 * CM, CM),
          )
        : [];
      const sites: Site[] = [
        { id: "lax_mv", label: "Mitral valve (MR, inflow)", at: add(mvMid, d, 0.6 * CM), dir: d, signal: "mv", modes: ["pw", "cw"] },
        { id: "lax_lvot", label: "LVOT (poorly aligned from mid-oesophagus)", at: add(avC, aoDir, -0.7 * CM), dir: aoDir, signal: "lvot", modes: ["pw"] },
        { id: "lax_av", label: "Aortic valve / root (AR)", at: add(avC, aoDir, 0.5 * CM), dir: aoDir, signal: "av", modes: ["cw", "mmode"] },
      ];
      if (imp) sites.push({ id: "lax_imp", label: "Pump outlet (aortic root)", at: add(avC, aoDir, 0.15), dir: aoDir, signal: "impella", modes: ["pw", "cw"] });
      if (defect) sites.push({ id: "vsd", label: "Septal defect (shunt)", at: lerp(defect.lv, defect.rv, 0.6), dir: defect.jet, signal: "vsd", modes: ["cw", "pw"] });
      const draw = () => {
        if (hm3) {
          const tip = add(lv.apex, d, -0.075);
          const tail = add(lv.apex, d, 0.06);
          for (const k of [1, -1]) line([add(tail, nS, 0.018 * k), add(tip, nS, 0.018 * k)], 0.006, "#f5f5f5");
        }
        if (imp) {
          const pos = imp.position;
          const depth = pos === "too_deep" ? 0.36 : pos === "in_aorta" ? -0.05 : 0.18; // inlet depth below the annulus
          const toWall = pos === "inlet_against_wall" ? 0.7 : 0;
          const inside = (dd: number): P => {
            const ddc = Math.min(dd, lv.L * 0.85);
            const k = Math.min(1, ddc / 0.12);
            const onAxis = add(add(lv.base, d, ddc + 0.01), nS, hMax * 0.25 + toWall * hMax * 0.55 * k);
            return add(lerp(avC, onAxis, k), d, (1 - k) * ddc * 0.5);
          };
          const pts: P[] = [];
          for (let k = 0.55; k > 0; k -= 0.05) pts.push(add(avC, aoDir, k));
          const tipDepth = depth + 0.07;
          for (let dd = 0; dd <= Math.max(0, tipDepth); dd += 0.02) pts.push(inside(dd));
          catheter(pts, 0.006);
          const inlet = depth >= 0 ? inside(depth) : add(avC, aoDir, -depth);
          const outlet = add(avC, aoDir, Math.max(0.08, 0.14 - depth * 0.3));
          dot2(inlet);
          dot2(outlet);
          const tip = depth >= 0 ? inside(Math.max(0, tipDepth)) : add(avC, aoDir, -depth - 0.07);
          const [tx, ty] = X(tip);
          g.strokeStyle = tissue(1, 0.5);
          g.lineWidth = Math.max(1, S * 0.0045);
          g.beginPath();
          g.arc(tx, ty, S * 0.014, 0, Math.PI * 1.6);
          g.stroke();
          if (b.suction) notes.push(["◀ inlet", add(inlet, { x: 0.02, y: 0 }), "rgba(255,60,60,0.95)"]);
        }
        drawVent(lv.apex, d, mvMid, laDir, laDepth, lv.at(0.32, 0), notes);
      };
      return {
        shapes: [
          { pts: lv.poly, wall },
          { pts: aorta, wall: 0.02 },
          { pts: rv.poly, wall: 0.02 },
          { pts: laArc, wall: 0.016 },
        ],
        solids: [fibrosa],
        valves,
        defect,
        draw,
        sites,
        jets,
        labels: [
          ["LA", add(mvMid, laDir, laDepth * 0.55)],
          ["LV", lv.at(0.55, 0)],
          ["Ao", add(avC, aoDir, 0.34)],
          ["RV", lerp(rv.sept[Math.round(rv.sept.length * 0.45)], rv.free[Math.round(rv.free.length * 0.45)], 0.5)],
        ],
        notes,
        lvFrame: lv,
      };
    };

    /** ME RV inflow-outflow: RA -> tricuspid -> RV wrapping the aortic valve -> RVOT -> PV -> PA. */
    const sceneRVIO = (b: Beat): Scene => {
      const st = readouts();
      const hemo = st?.hemodynamics ?? null;
      const avC: P = { x: 0.5, y: 0.45 };
      const r = 0.056;
      // Tricuspid annulus on the left, moving toward the RV apex with RV ejection (TAPSE).
      const tapse = mul(norm({ x: 0.35, y: 1 }), 0.15 * clamp(b.rvEject, 0, 0.6));
      const tvL = add({ x: 0.18, y: 0.49 }, tapse);
      const tvS = add({ x: 0.355, y: 0.545 }, tapse, 0.6);
      const paDir = norm({ x: 0.3, y: -1 });
      const pvMid: P = { x: 0.7, y: 0.41 };
      const pvHalf = 0.04;
      const pvP = add(pvMid, perp(paDir), pvHalf).x < pvMid.x ? add(pvMid, perp(paDir), pvHalf) : add(pvMid, perp(paDir), -pvHalf);
      const pvA = add(pvMid, sub(pvMid, pvP));
      // RV inner (conal / septal) border hugging the aortic root, outer = free wall.
      const inner = spline([tvS, { x: 0.41, y: 0.585 }, { x: 0.5, y: 0.59 }, { x: 0.58, y: 0.565 }, { x: 0.62, y: 0.5 }, pvP], 7);
      const ns = normals(inner, (p, n) => dot(n, sub(p, avC)));
      const rw = clamp(0.08 * (b.rvv / 110) ** 0.6, 0.04, 0.16);
      const outerRaw = inner.map((p, i) => {
        const v = i / (inner.length - 1);
        const w = v < 0.75 ? rw * (1.0 + 0.75 * Math.sin(Math.PI * Math.min(1, v / 0.75) ** 0.8)) : rw + (2 * pvHalf - rw) * ((v - 0.75) / 0.25);
        return add(p, ns[i], w);
      });
      const outer = pinEnds(outerRaw, tvL, pvA, 0.3);
      const rvPoly = [...inner, ...[...outer].reverse()];
      // PA from the pulmonic ring, size from mean PA pressure.
      const paW = 2.4 * pvHalf * clamp(1 + (b.pap - 18) / 50, 0.9, 1.45);
      const paC = spline([pvMid, add(pvMid, paDir, 0.09), { x: 0.79, y: 0.23 }, { x: 0.9, y: 0.17 }], 6);
      const pa = ribbon(paC, (v) => 2 * pvHalf + (paW - 2 * pvHalf) * Math.min(1, v * 3));
      const paPoly = [...pinEnds(pa.left, pa.left[0].x < pa.right[0].x ? pvP : pvA, null, 0.2), ...[...pinEnds(pa.right, pa.left[0].x < pa.right[0].x ? pvA : pvP, null, 0.2)].reverse()];
      // Aortic root in short axis.
      const ring: P[] = [];
      for (let a = 0; a < 360; a += 10) ring.push(add(avC, { x: Math.cos((a * Math.PI) / 180), y: Math.sin((a * Math.PI) / 180) }, r));
      // Atria: RA on the tricuspid annulus (upper left), LA in the near field above the aortic root.
      let raDir = norm(perp(sub(tvL, tvS)));
      if (raDir.y > 0) raDir = mul(raDir, -1);
      raDir = norm(add(raDir, { x: -0.3, y: -0.1 }));
      const raDepth = clamp(0.12 * (b.rav / 45) ** 0.5, 0.08, 0.23);
      const raArc = bagArc(tvS, tvL, raDir, raDepth, { widen2: raDepth * 0.22, lean: -0.05, n: 2.3 });
      const laDepth = clamp(0.085 * (b.lav / 70) ** 0.5, 0.05, 0.2);
      const laB1 = { x: 0.43, y: 0.355 };
      const laB2 = { x: 0.67, y: 0.36 };
      const laArc = bagArc(laB1, laB2, { x: 0, y: -1 }, laDepth, { widen2: laDepth * 0.3, lean: 0.05 });
      const raTop = raArc[Math.round(raArc.length * 0.18)];
      const core = [tvS, ...inner.slice(1, -1), pvP, add(pvP, paDir, 0.06), laB2, laB1, raTop];
      const ias = [laB1, laArc[Math.round(laArc.length * 0.15)], raArc[Math.round(raArc.length * 0.25)], raTop];

      const tvMid = lerp(tvS, tvL, 0.5);
      const inflowDir = norm(sub(lerp(inner[6], outer[6], 0.5), tvMid));
      const tvCo = add(tvMid, inflowDir, 0.02);
      const pvCo = add(pvMid, paDir, 0.012);
      const valves: Valve[] = [
        { hinge: tvL, closed: tvCo, open: add(tvL, norm(add(inflowDir, { x: -0.25, y: 0 })), 0.1), k: b.tv, curl: 0.008 },
        { hinge: tvS, closed: tvCo, open: add(tvS, norm(add(inflowDir, { x: 0.15, y: 0 })), 0.075), k: b.tv, curl: -0.008 },
        { hinge: pvP, closed: pvCo, open: add(pvP, paDir, 0.042), k: b.pv },
        { hinge: pvA, closed: pvCo, open: add(pvA, paDir, 0.042), k: b.pv },
      ];
      const rp = st?.impella_rp ?? null;
      const rvad = st?.rvad ?? null;
      const rvMidline = inner.map((p, i) => lerp(p, outer[i], 0.42));
      const paMid = paC;
      const raIn = add(tvMid, raDir, raDepth * 0.55);
      const notes: Scene["notes"] = [];
      const fl = b.fl;
      const rvotP = rvMidline[Math.round(rvMidline.length * 0.8)];
      const jets = fl
        ? J(
            inflowJet(tvMid, inflowDir, dist(tvS, tvL) * 0.6, 0.2, fl.tv, CM),
            regurgJet(tvCo, raDir, fl.tr, fl.trAmp, raDepth * 0.95, CM),
            outflowJet(rvMidline[Math.round(rvMidline.length * 0.45)], pvMid, paDir, pvHalf * 1.6, 0.2, fl.rvot, CM),
            regurgJet(pvCo, sub(rvotP, pvCo), fl.pr, 0.15, 2.5 * CM, CM),
          )
        : [];
      const sites: Site[] = [
        { id: "rvio_tv", label: "Tricuspid inflow / TR (RVSP)", at: add(tvMid, inflowDir, 0.5 * CM), dir: norm(add(norm(sub(tvMid, PROBE)), inflowDir)), signal: "tv", modes: ["pw", "cw"] },
        { id: "rvio_rvot", label: "RVOT (below the pulmonic valve)", at: add(pvMid, paDir, -0.8 * CM), dir: paDir, signal: "rvot", modes: ["pw"] },
        { id: "rvio_pv", label: "Pulmonic valve / PA (PR)", at: add(pvMid, paDir, 0.5 * CM), dir: paDir, signal: "pv", modes: ["cw"] },
        { id: "rvio_av", label: "Aortic valve (short axis)", at: avC, dir: { x: 0, y: 1 }, modes: ["mmode"] },
      ];
      const draw = () => {
        // Aortic valve cusps: Mercedes sign when closed, triangular orifice when open.
        const k = b.av;
        const comm = [90, 210, 330].map((a) => add(avC, { x: Math.cos((a * Math.PI) / 180), y: Math.sin((a * Math.PI) / 180) }, r));
        for (let i = 0; i < 3; i++) {
          const a = comm[i];
          const c = comm[(i + 1) % 3];
          const mid = add(avC, norm(sub(lerp(a, c, 0.5), avC)), r * 0.78 * k);
          line([a, mid, c], 0.0055, "#e8e8e8");
        }
        // PA catheter: thin, single line along the same course.
        catheter(spline([add(raIn, { x: -0.07, y: -0.06 }), raIn, tvMid, ...rvMidline.filter((_, i) => i % 6 === 3), pvMid, paMid[3]], 4), 0, "rgba(230,230,230,0.35)");
        if (rp) {
          const migrated = rp.position === "outlet_in_rv";
          const path: P[] = [add(raIn, { x: -0.09, y: 0.02 }), raIn, tvMid, ...rvMidline.slice(4, migrated ? Math.round(rvMidline.length * 0.8) : undefined).filter((_, i) => i % 2 === 0)];
          if (!migrated) path.push(pvMid, paMid[4]);
          catheter(spline(path, 3), 0.006);
          dot2(raIn);
          const outlet = path[path.length - 1];
          dot2(outlet);
          notes.push([migrated ? "RP outlet in RVOT (migrated)" : "RP outlet in PA", migrated ? add(outlet, { x: 0.03, y: 0.06 }) : add(outlet, { x: 0.05, y: -0.03 }), migrated ? "rgba(255,90,90,0.95)" : undefined]);
          notes.push(["RP inlet (RA/IVC)", add(raIn, { x: -0.16, y: 0.08 })]);
        }
        if (rvad) {
          catheter([add(raIn, { x: -0.02, y: -0.14 }), raIn, tvMid, ...rvMidline.filter((_, i) => i % 3 === 0), pvMid, paMid[4]], 0.01);
          dot2(paMid[4], 4);
          notes.push(["RVAD outflow in PA", add(paMid[4], { x: -0.2, y: -0.02 })]);
        }
      };
      return {
        shapes: [
          { pts: ring, wall: 0.02 },
          { pts: rvPoly, wall: 0.02 },
          { pts: paPoly, wall: 0.012 },
          { pts: raArc, wall: 0.014 },
          { pts: laArc, wall: 0.014 },
        ],
        solids: [ias],
        fill: [core],
        valves,
        draw,
        sites,
        jets,
        labels: [
          ["LA", add(lerp(laB1, laB2, 0.5), { x: 0, y: -1 }, laDepth * 0.5)],
          ["RA", add(tvMid, raDir, raDepth * 0.5)],
          ["RV", rvMidline[Math.round(rvMidline.length * 0.45)]],
          ["RVOT", add(outer[Math.round(outer.length * 0.78)], { x: 0.035, y: 0.01 })],
          ["PA", add(paMid[5], { x: 0.05, y: 0.02 })],
          ["AV", add(avC, { x: -0.012, y: 0.1 })],
        ],
        notes,
      };
    };

    /** ME bicaval: LA near field, IAS, RA below, IVC to the left, SVC to the right. */
    const sceneBicaval = (b: Beat): Scene => {
      const st = readouts();
      const hemo = st?.hemodynamics ?? null;
      const cann = st?.ecmo?.circuit?.cannulae ?? null;
      const rp = st?.impella_rp ?? null;
      const rvad = st?.rvad ?? null;
      const lafaB = st?.temp_lvad?.percutaneous ?? null;
      const crrtCath = st?.crrt && st.crrt.access === "catheter";
      // IAS bows toward the lower-pressure atrium (LA mean vs instantaneous RA pressure).
      const bowIas = clamp(((hemo?.pcwp ?? 10) - b.cvp) / 20, -0.8, 0.8) * 0.03;
      const iasC = (t: number, off: number): P => ({ x: 0.3 + 0.4 * t, y: 0.315 - 0.01 * t + Math.sin(Math.PI * t) * bowIas + off });
      const iasUpper: P[] = [];
      const iasLower: P[] = [];
      for (let i = 0; i <= 20; i++) {
        const t = i / 20;
        const fossa = t > 0.35 && t < 0.65 ? 0.6 : 1; // thin fossa ovalis
        iasUpper.push(iasC(t, -0.011 * fossa));
        iasLower.push(iasC(t, 0.011 * fossa));
      }
      const laDepth = clamp(0.085 * (b.lav / 70) ** 0.5, 0.05, 0.19);
      const laArc = bagArc(iasUpper[20], iasUpper[0], { x: 0, y: -1 }, laDepth, { widen1: 0.02, widen2: 0.02, n: 2.2 });
      const la = [...laArc, ...iasUpper.slice(1, -1)];
      const raDepth = clamp(0.1 * (b.rav / 45) ** 0.5, 0.075, 0.25);
      const raArc = bagArc(iasLower[0], iasLower[20], { x: 0, y: 1 }, raDepth, { widen1: raDepth * 0.25, widen2: raDepth * 0.15, n: 2.3 });
      const ra = [...raArc, ...[...iasLower].reverse().slice(1, -1)];
      const ivcW = 0.07 * clamp(1 + ((hemo?.cvp ?? 8) - 8) / 30, 0.7, 1.4);
      const ivcC = spline([{ x: 0.4, y: 0.33 + raDepth * 0.55 }, { x: 0.3, y: 0.45 }, { x: 0.18, y: 0.505 }, { x: 0.02, y: 0.56 }], 6);
      const svcC = spline([{ x: 0.6, y: 0.33 + raDepth * 0.45 }, { x: 0.68, y: 0.385 }, { x: 0.8, y: 0.34 }, { x: 0.98, y: 0.28 }], 6);
      const ivc = ribbon(ivcC, () => ivcW);
      const svc = ribbon(svcC, () => 0.058);
      const ias = [...iasUpper, ...[...iasLower].reverse()];
      const junctionIvc = 0.34;
      const cm = 0.025; // 1 cm on this view (schematic)
      const tvOut: P = { x: 0.55, y: 0.43 + raDepth * 0.6 };
      const notes: Scene["notes"] = [];
      const fl = b.fl;
      const ivcIn = [...ivcC].reverse().filter((_, i) => i % 2 === 0);
      const svcIn = [...svcC].reverse().filter((_, i) => i % 2 === 0);
      const jets: Jet[] = [];
      if (fl && Math.abs(fl.caval) > 6) {
        jets.push({ pts: ivcIn, w: ivcIn.map(() => ivcW * 0.75), v: ivcIn.map(() => fl.caval * 0.55), turb: 0 });
        jets.push({ pts: svcIn, w: svcIn.map(() => 0.058 * 0.75), v: svcIn.map(() => fl.caval * 0.8), turb: 0 });
      }
      const at = (pts: P[], k: number) => pts[Math.round(pts.length * k)];
      const sites: Site[] = [
        { id: "svc", label: "SVC flow", at: at(svcIn, 0.4), dir: norm(sub(at(svcIn, 0.5), at(svcIn, 0.4))), signal: "svc", modes: ["pw", "color"] },
        { id: "ivc", label: "IVC flow", at: at(ivcIn, 0.4), dir: norm(sub(at(ivcIn, 0.5), at(ivcIn, 0.4))), signal: "ivc", modes: ["pw", "color"] },
        { id: "ias", label: "Interatrial septum (fossa)", at: iasC(0.5, 0), dir: { x: 0, y: 1 }, modes: ["color", "mmode"] },
      ];
      const draw = () => {
        // Eustachian valve at the IVC inlet, crista terminalis at the SVC.
        line([{ x: 0.33, y: 0.5 + raDepth * 0.2 }, { x: 0.4, y: 0.47 + raDepth * 0.2 }], 0.004, "#d4d4d4");
        if (cann) {
          const fem = cann.drainage.site.includes("Femoral");
          if (cann.configuration === "VV_Dual_Lumen") {
            const off = cann.drainage.depth_offset_cm * cm;
            catheter([{ x: 0.98, y: 0.28 }, { x: 0.66, y: 0.4 }, { x: 0.5, y: 0.45 }, { x: Math.max(0.05, 0.2 - off), y: 0.5 }], 0.016);
            dot2({ x: 0.52 + off * 0.3, y: 0.46 }, 4);
            notes.push(["return jet → tricuspid", { x: 0.47, y: 0.6 }]);
          } else {
            if (fem) {
              const tipX = junctionIvc + cann.drainage.depth_offset_cm * cm;
              catheter([{ x: 0.02, y: 0.56 }, { x: 0.2, y: 0.5 }, { x: tipX, y: 0.46 }], 0.016);
              dot2({ x: tipX, y: 0.46 }, 4);
              notes.push(["drainage tip", { x: tipX - 0.05, y: 0.4 }]);
            }
            if (cann.ret.site.includes("Jugular")) {
              const tipX = 0.64 - cann.ret.depth_offset_cm * cm;
              catheter([{ x: 0.98, y: 0.28 }, { x: 0.8, y: 0.34 }, { x: tipX, y: 0.4 }], 0.013);
              dot2({ x: tipX, y: 0.4 }, 4);
              notes.push(["return tip", { x: tipX - 0.03, y: 0.36 }]);
            }
          }
        }
        if (rp) {
          catheter([{ x: 0.02, y: 0.57 }, { x: 0.22, y: 0.52 }, { x: 0.42, y: 0.48 }, tvOut], 0.006);
          dot2({ x: 0.26, y: 0.51 });
          notes.push(["Right-sided microaxial pump → TV (leaves plane)", { x: 0.38, y: 0.6 }]);
        }
        if (rvad) {
          catheter([{ x: 0.98, y: 0.28 }, { x: 0.66, y: 0.4 }, { x: 0.52, y: 0.46 }, tvOut], 0.012);
          notes.push(["RVAD cannula → RV/PA", { x: 0.56, y: 0.6 }]);
        }
        if (lafaB) {
          // Transseptal inflow from the IVC, through the RA and the fossa ovalis into the LA (classic bicaval check).
          const fossa = iasC(0.5, 0);
          const laTip: P = { x: 0.52, y: 0.315 - laDepth * 0.55 };
          const raTip: P = { x: 0.44, y: 0.33 + raDepth * 0.45 };
          const pos = lafaB.inflow_position;
          const tip = pos === "la" ? laTip : pos === "partial_ra" ? { x: fossa.x - 0.01, y: fossa.y + 0.012 } : raTip;
          const path: P[] = [{ x: 0.02, y: 0.56 }, { x: 0.2, y: 0.5 }, { x: 0.38, y: 0.33 + raDepth * 0.5 }];
          if (pos !== "ra") path.push(fossa);
          path.push(tip);
          catheter(spline(path, 6), 0.02);
          dot2(tip, 4);
          const bad = pos !== "la";
          notes.push([pos === "la" ? "transseptal cannula across fossa, tip in LA" : pos === "partial_ra" ? "cannula pulled back: side holes in RA" : "cannula tip back in RA: shunt",
            { x: 0.5, y: pos === "la" ? 0.315 - laDepth - 0.03 : 0.6 }, bad ? "rgba(255,90,90,0.95)" : undefined]);
        }
        catheter([{ x: 0.98, y: 0.31 }, { x: 0.7, y: 0.41 }, { x: 0.5, y: 0.47 }, tvOut], 0, "rgba(230,230,230,0.5)"); // PA catheter
        if (crrtCath) catheter([{ x: 0.98, y: 0.33 }, { x: 0.68, y: 0.42 }], 0.007, "rgba(240,240,240,0.8)");
      };
      return {
        shapes: [
          { pts: la, wall: 0.014 },
          { pts: ra, wall: 0.014 },
          { pts: ivc.poly, wall: 0.012 },
          { pts: svc.poly, wall: 0.012 },
        ],
        solids: [ias],
        valves: [],
        draw,
        sites,
        jets,
        labels: [
          ["LA", { x: 0.5, y: 0.315 - laDepth * 0.5 }],
          ["RA", { x: 0.5, y: 0.33 + raDepth * 0.5 }],
          ["IVC", { x: 0.08, y: 0.62 }],
          ["SVC", { x: 0.83, y: 0.39 }],
        ],
        notes,
      };
    };

    // ------------------------------------------------------------------ render
    /** Paint the scene's acoustic properties: pericardium, fat, myocardium, blood pools, valves, devices. */
    const renderScene = (scene: Scene, smokeLevel: number, t: number) => {
      const HALO = 0.034;
      g.lineJoin = "round";
      g.lineCap = "round";
      const layer = (style: string | CanvasPattern, extra: number, fillToo = true) => {
        g.fillStyle = style;
        g.strokeStyle = style;
        for (const s of scene.shapes) {
          trace(g, s.pts, true);
          g.lineWidth = 2 * (s.wall + extra) * S;
          g.stroke();
          g.fill();
        }
        for (const s of [...scene.solids, ...(fillToo && extra > 0 ? (scene.fill ?? []) : [])]) {
          trace(g, s, true);
          g.lineWidth = 2 * extra * S;
          if (extra > 0) g.stroke();
          g.fill();
        }
      };
      layer(periTex, HALO + 0.009, false); // pericardium: the bright outer line, uneven
      layer(fatTex, HALO); // epicardial fat / mediastinum between the chambers
      layer(myoTex, 0); // myocardium and septa
      for (const s of scene.shapes) {
        trace(g, s.pts, true);
        g.fillStyle = BLOOD;
        g.fill();
      }
      if (scene.defect) paintDefect(g, scene.defect, X, S, CM, BLOOD, tissue(0.4, 0.02));
      const lv = scene.lvFrame;
      if (smokeLevel > 0.12 && lv) {
        // spontaneous echo contrast: slow swirling low-level echoes in the stagnant LV
        g.save();
        trace(g, lv.poly, true);
        g.clip();
        for (const p of smoke.slice(0, Math.round(50 + 170 * smokeLevel))) {
          const s = 0.06 + 0.88 * ((p.s + p.speed * t * 2 + 0.05 * Math.sin(p.phase + t * 0.8)) % 1);
          const r = p.r * 0.85 + 0.12 * Math.cos(p.phase + t * 0.6);
          const [x, y] = X(lv.at(s, r));
          g.fillStyle = tissue((0.5 + 0.6 * smokeLevel) * (0.05 + 0.03 * Math.sin(p.phase + t * 1.7)));
          g.beginPath();
          g.arc(x, y, (0.006 + 0.003 * (p.phase % 1)) * S, 0, Math.PI * 2);
          g.fill();
        }
        g.restore();
      }
      // Valves: bright leaflets, slightly curved, thicker at the hinge.
      for (const v of scene.valves) {
        const tip = lerp(v.closed, v.open, v.k);
        const mid = lerp(v.hinge, tip, 0.5);
        const n = norm(perp(sub(tip, v.hinge)));
        const ctrl = add(mid, n, (v.curl ?? 0) * (1 - 0.5 * v.k));
        g.strokeStyle = VALVE;
        g.lineCap = "round";
        g.lineWidth = Math.max(1.5, S * 0.0075);
        g.beginPath();
        g.moveTo(...X(v.hinge));
        g.quadraticCurveTo(...X(ctrl), ...X(tip));
        g.stroke();
      }
      scene.draw?.();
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
      const st = readouts();
      const imp = st?.impella ?? null;
      const hm3 = st?.heartmate3 ?? null;
      const hemo = st?.hemodynamics ?? null;
      const lvv = sample("lvv", idx, 120);
      const rvv = sample("rvv", idx, 110);
      const lvp = sample("lvp", idx, 10);
      const rvp = sample("rvp", idx, 5);
      const lvMax = Math.max(lvv, recentMax("lvv", idx, 1.6));
      const rvMax = Math.max(rvv, recentMax("rvv", idx, 1.6));
      const suction = !!imp?.suction || !!st?.alarms?.some((a) => a.code === "hm3.suction");
      let bow = clamp((rvp - lvp) / 12, -0.5, 1);
      if (suction) bow = Math.max(bow, 0.9);
      const K0 = knobs.current;
      const cx: DopplerCtx = {
        hr: st?.vitals?.heart_rate ?? 75,
        lvEdv: lvMax,
        rvEdv: rvMax,
        rvDilation: clamp((rvMax - 150) / 110, 0, 1),
        lvDevice: imp ? "impella" : hm3 ? "lvad" : null,
        f0: 3.0,
      };
      const beat: Beat = {
        lvv,
        rvv,
        lav: sample("lav", idx, 60),
        rav: sample("rav", idx, 40),
        lvp,
        rvp,
        cvp: sample("cvp", idx, hemo?.cvp ?? 8),
        pap: sample("pap", idx, 18),
        mv: valve("mv", sample("mvf", idx, 0), 300, dt),
        av: valve("av", sample("aof", idx, 0), 250, dt),
        tv: valve("tv", sample("tvf", idx, 0), 250, dt),
        pv: valve("pv", sample("pvf", idx, 0), 250, dt),
        lvEject: (lvMax - lvv) / lvMax,
        rvEject: (rvMax - rvv) / rvMax,
        bow,
        suction,
        dt,
        fl: K0.dk.mode === "color" ? flowNow(idx, cx) : undefined,
        vsdSeverity: hemo?.vsd_severity ?? 0,
      };
      const v = viewRef.current;
      const K = knobs.current;
      mirror = v === "plax";
      zoom = v === "rv_io" ? { k: 0.86, c: { x: 0.5, y: 0.45 }, dy: 0.07 } : { k: 1, c: { x: 0.5, y: 0.45 }, dy: 0 };
      const split = K.dk.mode === "pw" || K.dk.mode === "cw" || K.dk.mode === "tdi" || K.dk.mode === "mmode";
      const imgH = split ? h * 0.46 : h;
      const sz = split ? Math.min(w, imgH / (SECTOR_R + PROBE.y + 0.01)) : size;
      ox = (w - sz) / 2;
      const scene = v === "me_4c" ? scene4C(beat) : v === "rv_io" ? sceneRVIO(beat) : v === "bicaval" ? sceneBicaval(beat) : sceneLAX(beat);
      const ventFlow = (imp?.flow_lpm ?? 0) + (hm3?.flow_lpm ?? 0);
      const smokeLevel = ventFlow < 1.0 ? (hemo?.lv_smoke ?? (hemo?.lv_stasis ? 0.8 : 0)) : 0;
      const t = idx / waveforms.sampleRate;
      const depthCm = K.depth;

      // ---- acoustic property map (centimetres from the probe), then the simulated scanner
      const mg = imager.begin(depthCm);
      mg.fillStyle = BACKGROUND; // mediastinal tissue around the heart
      mg.fillRect(-40, 0, 80, 40);
      // oesophageal wall and probe contact: a thin bright band right under the transducer
      mg.fillStyle = tissue(0.32);
      mg.beginPath();
      mg.arc(0, 0, 0.45, 0, Math.PI * 2);
      mg.fill();
      mg.fillStyle = tissue(0.12);
      mg.beginPath();
      mg.arc(0, 0, 0.18, 0, Math.PI * 2);
      mg.fill();
      mg.setTransform(1, 0, 0, 1, 0, 0);
      PX = imager.map.width / 2;
      PY = 0;
      S = imager.pxPerCm / CM;
      renderScene(scene, smokeLevel, t);
      // ---- Doppler (still in map coordinates): sites for the controls, colour-flow velocity map
      const sites = scene.sites ?? [];
      const avail = siteModes(sites, K.dk.mode);
      const sk = avail.map((x) => x.id + ":" + x.label).join("|");
      if (sk !== siteKey) {
        siteKey = sk;
        setSiteList(avail.map((x) => ({ id: x.id, label: x.label })));
      }
      const mapS = S;
      const df = {
        idx,
        knobs: K.dk,
        sites,
        jets: scene.jets ?? [],
        toMap: (p: P) => X(p),
        unitPx: mapS,
        depthCm,
        cx,
        colorNyquist: 58,
        boxDeg: 16,
        boxCm: 3.6,
      };
      const color = dop.prepare(df);
      const out = imager.render({ gainDb: K.gain, dynamicRangeDb: 54, haze: 0.06, time: t, color });
      dop.advance(df, K.gain, now);

      // ---- display: the sector apex sits on the probe; depth changes the scale
      const ax = ox + PROBE.x * sz;
      const ay = PROBE.y * sz;
      const R = SECTOR_R * sz;
      const sh = Math.sin(SECTOR_HALF_ANGLE);
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(out, ax - R * sh, ay, 2 * R * sh, R);
      PX = ax;
      PY = ay;
      S = (sz * 15) / depthCm;
      const pxCm = R / depthCm;

      // ---- depth scale, labels, ECG
      ctx.fillStyle = "rgba(255,255,255,0.5)";
      ctx.font = "10px ui-monospace, monospace";
      for (let cm = 1; cm <= depthCm; cm++) {
        const y = ay + cm * pxCm;
        const x = ax + sh * cm * pxCm + 6;
        ctx.fillRect(x, y, cm % 5 === 0 ? 7 : 4, 1);
        if (cm % 5 === 0) ctx.fillText(String(cm), x + 9, y + 3);
      }
      // focus marker
      ctx.fillStyle = "rgba(255,255,255,0.55)";
      ctx.beginPath();
      const fy = ay + depthCm * 0.45 * pxCm;
      ctx.moveTo(w - 14, fy);
      ctx.lineTo(w - 8, fy - 4);
      ctx.lineTo(w - 8, fy + 4);
      ctx.fill();
      ctx.fillStyle = "rgba(255,255,255,0.6)";
      ctx.font = "bold 11px ui-monospace, monospace";
      ctx.fillText(`TEE ${VIEW_LABEL[v][0]}  ${VIEW_LABEL[v][2]}`, 12, 18);
      ctx.font = "10px ui-monospace, monospace";
      ctx.fillStyle = "rgba(255,255,255,0.45)";
      ctx.fillText(`D ${depthCm} cm  G ${K.gain >= 0 ? "+" : ""}${K.gain} dB  DR 54`, 12, 32);
      ctx.fillText("6.0 MHz  FR 52 Hz", 12, 44);
      if (K.dk.mode === "2d" && (v === "me_4c" || v === "me_lax" || v === "plax")) ctx.fillText(`LVIDd ${teichholzDiameter(lvMax).toFixed(1)} cm`, 12, 58);
      ctx.fillStyle = "#38bdf8";
      ctx.beginPath();
      ctx.arc(ax - 0.06 * sz, ay + 4, 3, 0, Math.PI * 2);
      ctx.fill();
      ctx.font = "bold 12px ui-sans-serif, system-ui";
      ctx.fillStyle = "rgba(255,255,255,0.72)";
      if (K.labels)
        for (const [tx, p] of scene.labels) {
          const [x, y] = X(p);
          ctx.fillText(tx, x - 8, y + 4);
        }
      ctx.font = "bold 10px ui-sans-serif, system-ui";
      for (const [t, p, color] of scene.notes) {
        const [x, y] = X(p);
        ctx.fillStyle = color ?? "rgba(255,255,255,0.78)";
        ctx.fillText(t, x, y);
      }
      dop.drawOverlay(ctx, (th, rr) => [ax + Math.sin(th) * rr * R, ay + Math.cos(th) * rr * R], 12, 58);
      if (split) {
        dop.drawStrip(ctx, { x: 6, y: imgH + 2, w: w - 12, h: h - imgH - 6 }, idx);
        return;
      }
      const ecgY = h - 28;
      ctx.strokeStyle = "#22ff55";
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      const span = Math.round(waveforms.sampleRate * 3);
      for (let i = 0; i <= span; i++) {
        const e = waveforms.at("ecg", idx - span + i);
        const x = 12 + (i / span) * (w - 24);
        const y = ecgY - (Number.isNaN(e) ? 0 : e) * 14;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.stroke();
      ctx.fillStyle = "#22ff55";
      ctx.fillRect(w - 13, ecgY - 14, 2, 20);
    };

    const ro = new ResizeObserver(resize);
    ro.observe(wrap);
    resize();
    raf = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      dop.dispose();
    };
  }, []);

  const hr = useSimStore((s) => s.readouts?.vitals?.heart_rate);
  return (
    <section className="overflow-hidden rounded-lg border border-white/20 bg-black text-white">
      <header className="flex items-center justify-between gap-2 border-b border-white/10 px-3 py-2">
        <span className="text-sm font-bold tracking-wide">Echo · {VIEW_LABEL[view][1]}</span>
        <div className="flex flex-wrap items-center justify-end gap-1.5 text-xs">
          <span className="font-mono text-white/50">HR {hr ?? "--"}</span>
          {VIEW_ORDER.map((v) => (
            <button
              key={v}
              onClick={() => {
                setView(v);
                setK({ siteId: null, scale: 1, baseline: 0 });
              }}
              className={`rounded px-2 py-1 font-semibold whitespace-nowrap ${view === v ? "bg-sky-500 text-black" : "bg-white/10 hover:bg-white/20"}`}
            >
              {VIEW_LABEL[v][0]}
            </button>
          ))}
        </div>
      </header>
      <div className="flex flex-wrap items-center gap-3 border-b border-white/10 px-3 py-1.5 text-xs text-white/70">
        <span className="flex items-center gap-1">
          Depth
          <button aria-label="Less depth" onClick={() => setDepth((d) => Math.max(8, d - 1))} className="rounded bg-white/10 px-1.5 hover:bg-white/20">
            −
          </button>
          <span className="w-10 text-center font-mono">{depth} cm</span>
          <button aria-label="More depth" onClick={() => setDepth((d) => Math.min(20, d + 1))} className="rounded bg-white/10 px-1.5 hover:bg-white/20">
            +
          </button>
        </span>
        <label className="flex items-center gap-1">
          Gain
          <input type="range" min={-15} max={15} step={1} value={gain} onChange={(e) => setGain(Number(e.target.value))} className="w-24 accent-violet-400" />
        </label>
        <label className="flex items-center gap-1">
          <input type="checkbox" checked={labels} onChange={(e) => setLabels(e.target.checked)} className="accent-violet-400" />
          Labels
        </label>
      </div>
      <div className="border-b border-white/10 px-3 py-1.5">
        <EchoDopplerControls knobs={dk} set={setK} sites={siteList} accent="violet" />
      </div>
      <div ref={wrapRef} className={`relative w-full ${dk.mode === "2d" || dk.mode === "color" ? "h-[440px]" : "h-[600px]"}`}>
        <canvas ref={canvasRef} className="absolute inset-0 h-full w-full" />
        <span className="pointer-events-none absolute bottom-1 right-2 text-[10px] text-white/35">Synthetic echo from the live model · not to scale</span>
      </div>
    </section>
  );
}
