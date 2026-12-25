import type { CannulaOut, ECMOCircuitMap, VentSite } from "@/lib/telemetry";

/**
 * Geometry of the live ECMO picture (components/imaging/EcmoPatientPicture.tsx). The patient, pump and
 * oxygenators are 3D renders from tools/device-art/case_map.py; everything that can change during a case is
 * drawn over them. Points are written in the scene's centimetres (x across, z up; the viewer faces the
 * patient, so patient right = viewer left) and converted to picture units, 10 per cm, so a tip that moves
 * 2 cm at the bedside moves 2 cm here.
 */
export type Pt = [number, number];
export const VIEW = { w: 1000, h: 820 };
const px = ([x, z]: Pt): Pt => [(x + 56) * 10, (70 - z) * 10];

/** Smooth curve through the points, in picture units. */
export function curve(cm: Pt[], n = 10): Pt[] {
  const q = cm.map(px);
  const p = [[2 * q[0][0] - q[1][0], 2 * q[0][1] - q[1][1]] as Pt, ...q, [2 * q[q.length - 1][0] - q[q.length - 2][0], 2 * q[q.length - 1][1] - q[q.length - 2][1]] as Pt];
  const out: Pt[] = [];
  for (let i = 1; i < p.length - 2; i++) {
    const [a, b, c, e] = p.slice(i - 1, i + 3);
    for (let k = 0; k < n; k++) {
      const t = k / n;
      out.push([0, 1].map((j) => 0.5 * (2 * b[j] + (c[j] - a[j]) * t + (2 * a[j] - 5 * b[j] + 4 * c[j] - e[j]) * t * t + (3 * b[j] - a[j] - 3 * c[j] + e[j]) * t ** 3)) as Pt);
    }
  }
  out.push(q[q.length - 1]);
  return out;
}

export const pathD = (pts: Pt[]) => pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join("");

export function pathLength(pts: Pt[]): number {
  let l = 0;
  for (let i = 1; i < pts.length; i++) l += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
  return l;
}

/** The first `len` picture units of a path. */
export function head(pts: Pt[], len: number): Pt[] {
  const out: Pt[] = [pts[0]];
  let left = len;
  for (let i = 1; i < pts.length; i++) {
    const s = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
    if (s >= left) {
      const f = left / Math.max(s, 1e-6);
      out.push([pts[i - 1][0] + f * (pts[i][0] - pts[i - 1][0]), pts[i - 1][1] + f * (pts[i][1] - pts[i - 1][1])]);
      return out;
    }
    out.push(pts[i]);
    left -= s;
  }
  return out;
}

export const last = (pts: Pt[]): Pt => pts[pts.length - 1];
export const reversed = (pts: Pt[]): Pt[] => [...pts].reverse();
/** Point at fraction t of the path, and the direction of the path there in degrees. */
export function along(pts: Pt[], t: number): { at: Pt; deg: number } {
  const h = head(pts, Math.max(1, t * pathLength(pts)));
  const at = last(h);
  const b = h[h.length - 2];
  return { at, deg: (Math.atan2(at[1] - b[1], at[0] - b[0]) * 180) / Math.PI };
}

// ------------------------------------------------------------------ blood colour: blue = venous, red = oxygenated
const BLUE = [52, 92, 200];
const RED = [218, 44, 38];
/** 0 = fully venous colour, 1 = fully oxygenated colour. 72% or less is blue, 97% or more is red. */
export function redness(so2: number | null | undefined): number {
  return Math.max(0, Math.min(1, ((so2 ?? 0.7) - 0.72) / 0.25)) ** 1.2;
}
export function bloodColor(so2: number | null | undefined): string {
  const t = redness(so2);
  return `rgb(${BLUE.map((b, i) => Math.round(b + (RED[i] - b) * t)).join(",")})`;
}

// ------------------------------------------------------------------ vessels of the rendered patient
const IVC_UP: Pt[] = [[-0.35, 18.9], [-0.3, 22.8], [-1.4, 26.7], [-2.03, 30.6], [-2.7, 34.5], [-2.64, 38.5], [-2.35, 42], [-2.4, 45], [-2.4, 48.5], [-2.7, 52]];
/** Aortic root to the bifurcation, the path that `mixing.position` runs along. */
export const AORTA = curve([[0.3, 50.4], [-0.4, 52.4], [-0.5, 54.4], [0.0, 56.4], [1.0, 56.9], [1.5, 55.4], [1.2, 52], [1.3, 46], [1.38, 42], [1.25, 35], [1.1, 30], [1.2, 25], [1.05, 20]]);
export const RIGHT_ARM = curve([[-15.8, 57.6], [-12, 61.5], [-8, 63.2], [-4.5, 63], [-1.6, 60.5], [-0.6, 57.8]]);
export const LEFT_ARM_HEAD = [curve([[15.8, 57.6], [12, 61.5], [8, 63.2], [4.5, 63.2], [2.3, 61], [1.6, 57.8]]), curve([[3, 69], [2.6, 64], [1.6, 58.5]])];
/** Below the groin puncture: what a femoral arterial cannula can cut off. */
export const LEG_ART = { right: curve([[-7.1, 0], [-7.6, -5], [-7.8, -13]]), left: curve([[7.3, 0], [7.8, -5], [8, -13]]) };

export type SiteKey = "fem_vein" | "fem_vein_l" | "rij" | "rij_dual" | "fem_art" | "fem_art_r" | "axillary" | "aorta" | "ra";
/** Cannula courses, skin entry first. */
const ROUTES: Record<SiteKey, Pt[]> = {
  fem_vein: curve([[-5.7, 0.2], [-5.1, 3.4], [-4.6, 6.2], [-3.9, 9], [-2.6, 12.5], [-1.0, 16.2], ...IVC_UP]),
  fem_vein_l: curve([[5.9, -0.2], [5.2, 3.4], [4.5, 7], [3.4, 10.5], [2.0, 14], [0.5, 17], [-0.3, 20], ...IVC_UP.slice(1)]),
  rij: curve([[-5.6, 65.2], [-4.5, 63.2], [-4.0, 60], [-2.9, 56], [-2.8, 52], [-2.5, 49], [-2.35, 45], [-2.6, 39], [-2.7, 34]]),
  rij_dual: curve([[-5.6, 65.2], [-4.5, 63.2], [-4.0, 60], [-2.9, 56], [-2.8, 52], [-2.5, 49], [-2.35, 45], [-2.6, 39], [-2.7, 34]]),
  fem_art: curve([[7.6, -0.6], [7.2, 1.2], [6.5, 4], [5.6, 8], [4.4, 11.5], [3.2, 14.5], [1.8, 17.6], [1.05, 20], [1.2, 25], [1.1, 30]]),
  fem_art_r: curve([[-7.4, -0.6], [-6.9, 1.2], [-5.9, 4], [-4.9, 8], [-3.6, 11.5], [-1.6, 14.5], [0.4, 17.6], [1.05, 20], [1.2, 25], [1.1, 30]]),
  axillary: curve([[-12, 61.4], [-8, 63.2], [-4.5, 63], [-1.6, 60.5], [-0.7, 57.5], [-0.5, 55]]),
  aorta: curve([[-7.6, 49], [-5.6, 52], [-3, 53.6], [-0.8, 53.4], [0.4, 55.8]]),
  ra: curve([[-6.4, 42], [-5.6, 46.6], [-4, 48.8], [-2.7, 47.6], [-2.35, 45], [-2.4, 42]]),
};
/** Height (z, cm) of the intended tip position, by the engine's tip name. */
const TIP_Z: [string, number][] = [
  ["intrahepatic", 38], ["infrahepatic", 30], ["ivc/ra", 46.5], ["svc/ra", 49.5], ["svc", 53], ["distal abdominal", 21],
];

export interface PlacedCannula {
  key: SiteKey;
  /** Skin entry to tip. */
  pts: Pt[];
  tip: Pt;
}

/** Path length at which a route first reaches height z (going up for groin routes, down for neck routes). */
function lengthAtZ(route: Pt[], z: number): number {
  const y = px([0, z])[1];
  const up = last(route)[1] < route[0][1];
  let l = 0;
  for (let i = 1; i < route.length; i++) {
    if (up ? route[i][1] <= y : route[i][1] >= y) return l;
    l += Math.hypot(route[i][0] - route[i - 1][0], route[i][1] - route[i - 1][1]);
  }
  return l;
}

function place(key: SiteKey, len: number): PlacedCannula {
  const pts = head(ROUTES[key], Math.max(40, len));
  return { key, pts, tip: last(pts) };
}

function placeByTip(key: SiteKey, c: CannulaOut): PlacedCannula {
  const route = ROUTES[key];
  const z = TIP_Z.find(([name]) => c.tip.toLowerCase().includes(name))?.[1];
  const fixed: Partial<Record<SiteKey, number>> = { axillary: 95, aorta: 85, ra: 95 };
  const base = fixed[key] ?? lengthAtZ(route, z ?? (key === "fem_vein_l" || key === "fem_vein" ? 47 : key.startsWith("fem_art") ? 21 : 49.5));
  return place(key, base + c.depth_offset_cm * 10);
}

const venousSite = (site: string): SiteKey => {
  const s = site.toLowerCase();
  return s.includes("atrium") ? "ra" : s.includes("jugular") ? "rij" : s.includes("left femoral") ? "fem_vein_l" : "fem_vein";
};
const returnSite = (site: string): SiteKey => {
  const s = site.toLowerCase();
  if (s.includes("axillary")) return "axillary";
  if (s.includes("aorta")) return "aorta";
  if (s.includes("jugular")) return "rij";
  if (s.includes("left femoral vein")) return "fem_vein_l";
  if (s.includes("femoral vein")) return "fem_vein";
  return s.includes("right femoral") ? "fem_art_r" : "fem_art";
};

export function placeCannulae(c: ECMOCircuitMap["cannulae"]): { drain: PlacedCannula; ret: PlacedCannula | null; drain2: PlacedCannula | null } {
  const drain2 = c.drainage2 ? placeByTip(venousSite(c.drainage2.site), c.drainage2) : null;
  if (c.configuration === "VV_Dual_Lumen") {
    return { drain: place("rij_dual", lengthAtZ(ROUTES.rij_dual, 40) + c.drainage.depth_offset_cm * 10), ret: null, drain2 };
  }
  const ret = placeByTip(returnSite(c.ret.site), c.ret);
  let drain = placeByTip(venousSite(c.drainage.site), c.drainage);
  // VV: draw the reported tip-to-tip distance to scale (a migrated cannula sits close to the return jet
  // even when nobody has moved it at the bedside).
  if (c.configuration.startsWith("VV") && c.tip_separation_cm != null) {
    drain = place(drain.key, lengthAtZ(ROUTES[drain.key], 70 - ret.tip[1] / 10 - c.tip_separation_cm));
  }
  return { drain, ret, drain2 };
}

// ------------------------------------------------------------------ circuit beside the patient
export const PUMP: Pt = px([-25, 4.4]);
export const OXY: Pt = px([-24, 25]);
export const OXY_HALF = 59; // half diagonal of the rendered housing
export const OXY_B: Pt = px([-34, 37]);
const PUMP_IN: Pt = [-22.6, 2.4];
const OXY_OUT: Pt = [-23.2, 30.2];

/** Pump outlet to oxygenator inlet. */
export const MID_TUBE = curve([[-26.4, 7.2], [-28.2, 10.4], [-26.6, 14.2], [-24.6, 17], [-24.2, 19.6]]);
/** Parallel oxygenator: a Y off the pump outlet, and a Y into the return line. */
export const PARALLEL_IN = curve([[-27.6, 11.6], [-33, 14], [-36.4, 22], [-35, 29], [-34, 32.9]]);
export const PARALLEL_OUT = curve([[-34, 41], [-32.4, 43.6], [-27.6, 42.6], [-24.4, 38], [-22.4, 32.4]]);

/** External drainage line, skin entry to pump inlet. */
const DRAIN_TUBES: Partial<Record<SiteKey, Pt[]>> = {
  fem_vein: curve([[-5.7, 0.2], [-8.6, -1.9], [-13, -2.6], [-18, -1.2], PUMP_IN]),
  fem_vein_l: curve([[5.9, -0.2], [4.6, -4.2], [-1, -7.2], [-10, -6.4], [-18, -2.6], PUMP_IN]),
  rij: curve([[-5.6, 65.2], [-9.4, 67.6], [-18, 66], [-28, 56], [-31.6, 42], [-32, 26], [-31.4, 12], [-28.2, 5.4]]),
  rij_dual: curve([[-5.6, 65.2], [-9.4, 67.6], [-18, 66], [-28, 56], [-31.6, 42], [-32, 26], [-31.4, 12], [-28.2, 5.4]]),
  ra: curve([[-6.4, 42], [-8, 30], [-11, 15], [-16, 4.6], PUMP_IN]),
};
/** External return line, oxygenator outlet to skin entry. */
const RETURN_TUBES: Partial<Record<SiteKey, Pt[]>> = {
  fem_art: curve([OXY_OUT, [-21, 32.6], [-17.4, 29], [-15.4, 18], [-13.6, 4], [-10.6, -4.6], [-2, -8], [6, -5.6], [7.6, -0.6]]),
  fem_art_r: curve([OXY_OUT, [-21, 32.6], [-17.4, 29], [-15.8, 18], [-13.6, 6], [-10.4, -0.6], [-7.4, -0.6]]),
  fem_vein: curve([OXY_OUT, [-21, 32.6], [-17.4, 29], [-15.4, 18], [-12.4, 4], [-8.6, -1.8], [-5.7, 0.2]]),
  fem_vein_l: curve([OXY_OUT, [-21, 32.6], [-17.4, 29], [-15.4, 18], [-13.6, 4], [-10.6, -4.6], [-2, -8], [4.8, -5], [5.9, -0.2]]),
  rij: curve([OXY_OUT, [-22, 38], [-20, 50], [-14.8, 61], [-9.2, 65.4], [-5.6, 65.2]]),
  rij_dual: curve([OXY_OUT, [-22, 38], [-20, 50], [-14.8, 61], [-9.2, 64.6], [-5.2, 64.4]]),
  axillary: curve([OXY_OUT, [-22, 37], [-20.6, 48], [-17.4, 57.4], [-12, 61.4]]),
  aorta: curve([OXY_OUT, [-21.4, 33.4], [-16, 36], [-11, 41.6], [-7.6, 49]]),
};
export const drainTube = (key: SiteKey): Pt[] => DRAIN_TUBES[key] ?? DRAIN_TUBES.fem_vein!;
export const returnTube = (key: SiteKey): Pt[] => RETURN_TUBES[key] ?? RETURN_TUBES.fem_art!;

// ------------------------------------------------------------------ LV vents and CRRT
/** Microaxial pump across the aortic valve, inlet first. */
export const MICROAXIAL = curve([[4.6, 45.6], [2.6, 48.4], [0.4, 50.6], [-0.4, 52.6], [-0.4, 54.8], [0.6, 56.6], [1.5, 55], [1.2, 51]]);
const VENT_SKIN: Pt = [5.4, 38];
const VENT_INSIDE: Record<VentSite, Pt[]> = {
  lv_apex: [[4.4, 46.4], [6.4, 43.4], [7.2, 41], VENT_SKIN],
  rspv_lv: [[4.6, 45.8], [2.2, 48.2], [-0.6, 48.4], [-3, 47.4], [-2.8, 43.6], [1, 40], VENT_SKIN],
  la: [[1.2, 49.2], [-1.4, 49.6], [-3.2, 48], [-2.8, 43.6], [1, 40], VENT_SKIN],
  pa: [[2.2, 52.6], [4.6, 51.8], [7.6, 47], [7.4, 41], VENT_SKIN],
};
export function ventCourse(site: VentSite, drain: Pt[]): { inside: Pt[]; tube: Pt[]; join: Pt } {
  const join = along(drain, 0.42).at;
  const j: Pt = [join[0] / 10 - 56, 70 - join[1] / 10];
  return { inside: curve(VENT_INSIDE[site]), tube: curve([VENT_SKIN, [5, 34], [-3, 25], [-9, 14], [j[0] + 0.6, j[1] + 5], j]), join };
}
/** Distal perfusion cannula: off the return line at the groin, down the same leg. */
export const DPC = {
  right: curve([[-7.4, -0.6], [-9.6, -2], [-9.8, -5], [-7.8, -6.8]]),
  left: curve([[7.6, -0.6], [9.8, -2], [10, -5], [8, -6.8]]),
};
/** CRRT machine: blood access after the oxygenator, return before it. */
export const CRRT_BOX = { x: 194, y: 499, w: 76, h: 74 };
export const CRRT_ACCESS = curve([[-22.2, 31.8], [-27, 34.2], [-32.6, 31.4], [-34, 26], [-33.8, 20]]);
export const CRRT_RETURN = curve([[-29.8, 16.2], [-28, 16.6], [-25, 16.4]]);

// ------------------------------------------------------------------ percutaneous LA -> femoral artery pump
export type TransseptalPosition = "la" | "partial_ra" | "ra";
/** Transseptal cannula from the right femoral vein: across the septum, straddling it, or fallen back into the RA. */
export const TRANSSEPTAL: Record<TransseptalPosition, Pt[]> = (() => {
  const up: Pt[] = [[-5.7, 0.2], [-5.1, 3.4], [-4.6, 6.2], [-3.9, 9], [-2.6, 12.5], [-1.0, 16.2], ...IVC_UP.slice(0, 7), [-2.2, 45.6]];
  return {
    la: curve([...up, [-1.4, 47.4], [-0.2, 48.6], [1.2, 49.1], [2.4, 49.2]]),
    partial_ra: curve([...up, [-1.4, 47.4], [0.2, 48.7]]),
    ra: curve([...up, [-2, 47.6]]),
  };
})();
/** Outflow line without an oxygenator: pump straight to the left femoral artery. */
export const LAFA_OUTFLOW = curve([[-26.4, 7.2], [-26.8, 12], [-22.4, 15.6], [-17, 11.6], [-13.8, 2], [-10.6, -4.6], [-2, -8], [6, -5.6], [7.6, -0.6]]);
export const INFUSATE_BAG = { x: 200, y: 484, w: 40, h: 62 };
export const INFUSATE_LINE = curve([[-34, 15.2], [-33.8, 10], [-31, 7], [-28.6, 5.8]]);
/** The opened atria (ecmo-case-atria render, 1000 x 1000): cannula course from the IVC, tip last. */
const atriaPath = (pts: Pt[]) => curve(pts.map(([x, y]) => [x / 10 - 56, 70 - y / 10] as Pt));
export const ATRIA_CANNULA: Record<TransseptalPosition, Pt[]> = {
  la: atriaPath([[287, 1052], [300, 894], [303, 793], [303, 681], [313, 553], [367, 447], [447, 368], [540, 334], [620, 328]]),
  partial_ra: atriaPath([[287, 1052], [300, 894], [303, 793], [303, 681], [313, 553], [367, 447], [447, 368], [488, 350]]),
  ra: atriaPath([[287, 1052], [300, 894], [303, 793], [303, 681], [316, 570], [352, 478]]),
};
