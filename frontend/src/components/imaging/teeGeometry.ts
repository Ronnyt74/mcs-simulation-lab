/**
 * Geometry helpers for the synthetic TEE. Chambers are built so that neighbouring cavities share
 * their walls: the RV is constructed on the LV's septal border (offset by the septal thickness),
 * atria hang on their valve annuli, and vessels are ribbons attached to their valve rings. The
 * renderer then strokes every cavity with its wall thickness and carves the blood pools out, so
 * anything closer than two wall thicknesses fuses into one continuous septum.
 */

export type P = { x: number; y: number };

export const add = (a: P, b: P, k = 1): P => ({ x: a.x + b.x * k, y: a.y + b.y * k });
export const sub = (a: P, b: P): P => ({ x: a.x - b.x, y: a.y - b.y });
export const mul = (a: P, k: number): P => ({ x: a.x * k, y: a.y * k });
export const lerp = (a: P, b: P, t: number): P => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t });
export const len = (a: P) => Math.hypot(a.x, a.y);
export const dist = (a: P, b: P) => Math.hypot(a.x - b.x, a.y - b.y);
export const dot = (a: P, b: P) => a.x * b.x + a.y * b.y;
export const norm = (a: P): P => {
  const l = len(a) || 1;
  return { x: a.x / l, y: a.y / l };
};
/** Left-hand perpendicular (screen coordinates, y down). */
export const perp = (a: P): P => ({ x: -a.y, y: a.x });
export const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

/** Centripetal-ish Catmull-Rom through control points. */
export function spline(ctrl: P[], per = 8): P[] {
  const out: P[] = [];
  for (let i = 0; i < ctrl.length - 1; i++) {
    const p0 = ctrl[Math.max(0, i - 1)];
    const p1 = ctrl[i];
    const p2 = ctrl[i + 1];
    const p3 = ctrl[Math.min(ctrl.length - 1, i + 2)];
    for (let j = 0; j < per; j++) {
      const t = j / per;
      const t2 = t * t;
      const t3 = t2 * t;
      out.push({
        x: 0.5 * (2 * p1.x + (-p0.x + p2.x) * t + (2 * p0.x - 5 * p1.x + 4 * p2.x - p3.x) * t2 + (-p0.x + 3 * p1.x - 3 * p2.x + p3.x) * t3),
        y: 0.5 * (2 * p1.y + (-p0.y + p2.y) * t + (2 * p0.y - 5 * p1.y + 4 * p2.y - p3.y) * t2 + (-p0.y + 3 * p1.y - 3 * p2.y + p3.y) * t3),
      });
    }
  }
  out.push(ctrl[ctrl.length - 1]);
  return out;
}

/** Unit normals of a polyline, oriented by `orient(point, normal) > 0`. */
export function normals(pts: P[], orient: (p: P, n: P) => number): P[] {
  return pts.map((p, i) => {
    const a = pts[Math.max(0, i - 1)];
    const b = pts[Math.min(pts.length - 1, i + 1)];
    let n = norm(perp(sub(b, a)));
    if (orient(p, n) < 0) n = mul(n, -1);
    return n;
  });
}

/** Shift a polyline so its first/last points land exactly on `start`/`end`, fading over `fade`. */
export function pinEnds(pts: P[], start: P | null, end: P | null, fade = 0.35): P[] {
  const n = pts.length - 1;
  const ds = start ? sub(start, pts[0]) : { x: 0, y: 0 };
  const de = end ? sub(end, pts[n]) : { x: 0, y: 0 };
  return pts.map((p, i) => {
    const t = i / n;
    const ws = Math.max(0, 1 - t / fade) ** 2;
    const we = Math.max(0, 1 - (1 - t) / fade) ** 2;
    return add(add(p, ds, ws), de, we);
  });
}

/**
 * Atrium-like bag hanging on a base segment b1 -> b2, bulging along `dir` by `depth`.
 * Superellipse exponent `n` (> 2 = boxier, so neighbouring atria form a straight septum).
 * `widen1/2` let the bag balloon past the base on either side; `lean` slides the dome toward b1 (+).
 * Returns the arc only (b1 ... b2); close it with the base or a custom floor.
 */
export function bagArc(b1: P, b2: P, dir: P, depth: number, opts: { n?: number; widen1?: number; widen2?: number; lean?: number; steps?: number } = {}): P[] {
  const { n = 2.6, widen1 = 0, widen2 = 0, lean = 0, steps = 32 } = opts;
  const m = lerp(b1, b2, 0.5);
  const hv = sub(b1, m);
  const hl = len(hv);
  const u = norm(hv);
  const d = norm(dir);
  const out: P[] = [];
  for (let i = 0; i <= steps; i++) {
    const th = (Math.PI * i) / steps;
    const c = Math.cos(th);
    const s = Math.sin(th);
    const X = Math.sign(c) * Math.abs(c) ** (2 / n);
    const Y = Math.abs(s) ** (2 / n);
    const wid = c >= 0 ? widen1 : widen2;
    let p = add(m, u, X * (hl + wid * Y) + lean * Y * Y * depth);
    p = add(p, d, depth * Y);
    out.push(p);
  }
  return out;
}

export interface Ventricle {
  sept: P[]; // septal endocardium, base -> apex
  lat: P[]; // lateral endocardium, base -> apex
  poly: P[];
  base: P;
  apex: P;
  d: P; // base -> apex unit
  nS: P; // unit normal toward the septum
  L: number;
  hMax: number;
  /** point inside the cavity: u along the axis (0 base .. 1 apex), r across (-1 lateral .. +1 septal) */
  at: (u: number, r: number) => P;
}

const lvProfile = (u: number) => (u < 0.25 ? 0.84 + 0.16 * Math.sin((Math.PI / 2) * (u / 0.25)) : Math.sqrt(Math.max(0, 1 - ((u - 0.25) / 0.75) ** 2)));

/**
 * Bullet-shaped LV from its two basal hinges to the apex. `bow` > 0 flattens the septum into the LV
 * (RV pressure/volume overload, suction), < 0 bows it toward the RV.
 */
export function ventricle(bS: P, bL: P, apex: P, hMax: number, bow: number, N = 44): Ventricle {
  const base = lerp(bS, bL, 0.5);
  const axis = sub(apex, base);
  const L = len(axis);
  const d = norm(axis);
  let nS = perp(d);
  if (dot(nS, sub(bS, base)) < 0) nS = mul(nS, -1);
  const sraw = (u: number) => add(add(base, d, L * u), nS, Math.max(0.004, hMax * lvProfile(u) * (1 - bow * 0.45 * Math.sin(Math.PI * Math.min(1, u * 1.1)))));
  const lraw = (u: number) => add(add(base, d, L * u), nS, -Math.max(0.004, hMax * lvProfile(u)));
  const cs = sub(bS, sraw(0));
  const cl = sub(bL, lraw(0));
  const sept: P[] = [];
  const lat: P[] = [];
  for (let i = 0; i <= N; i++) {
    const u = i / N;
    const f = (1 - Math.min(1, u / 0.45)) ** 2;
    sept.push(add(sraw(u), cs, f));
    lat.push(add(lraw(u), cl, f));
  }
  const at = (u: number, r: number) => {
    const i = clamp(Math.round(u * N), 0, N);
    return lerp(lerp(lat[i], sept[i], 0.5), r >= 0 ? sept[i] : lat[i], Math.abs(r));
  };
  return { sept, lat, poly: [...sept, ...[...lat].reverse()], base, apex, d, nS, L, hMax, at };
}

/**
 * A chamber built on another chamber's border (RV on the interventricular septum): the shared
 * border is offset by the septal thickness `ts`, then the free wall by `width * profile(v)`.
 */
export function onBorder(border: P[], ns: P[], ts: number, width: (v: number) => number): { sept: P[]; free: P[]; poly: P[] } {
  const sept = border.map((p, i) => add(p, ns[i], ts));
  const free = sept.map((p, i) => add(p, ns[i], width(i / (sept.length - 1))));
  return { sept, free, poly: [...sept, ...[...free].reverse()] };
}

/** Closed ribbon (vessel lumen) around a centreline with width w(v). */
export function ribbon(center: P[], w: (v: number) => number): { left: P[]; right: P[]; poly: P[] } {
  const ns = center.map((p, i) => {
    const a = center[Math.max(0, i - 1)];
    const b = center[Math.min(center.length - 1, i + 1)];
    return norm(perp(sub(b, a)));
  });
  const left = center.map((p, i) => add(p, ns[i], w(i / (center.length - 1)) / 2));
  const right = center.map((p, i) => add(p, ns[i], -w(i / (center.length - 1)) / 2));
  return { left, right, poly: [...left, ...[...right].reverse()] };
}

export function perimeter(pts: P[]): number {
  let l = 0;
  for (let i = 1; i < pts.length; i++) l += dist(pts[i], pts[i - 1]);
  return l + dist(pts[0], pts[pts.length - 1]);
}

/** Rayleigh-distributed, laterally smeared speckle (ultrasound grain runs along the scan arcs). */
export function makeSpeckle(w: number, h: number, seed: number, gain: number): HTMLCanvasElement {
  const raw = document.createElement("canvas");
  raw.width = w;
  raw.height = h;
  const g = raw.getContext("2d")!;
  const img = g.createImageData(w, h);
  let x = seed;
  const rnd = () => {
    x = (x * 1103515245 + 12345) & 0x7fffffff;
    return (x + 1) / 0x80000001;
  };
  for (let i = 0; i < img.data.length; i += 4) {
    const r = Math.sqrt(-2 * Math.log(rnd())) * 0.55; // Rayleigh, mean ~0.69
    const v = Math.min(255, 255 * gain * r);
    img.data[i] = img.data[i + 1] = img.data[i + 2] = v;
    img.data[i + 3] = 255;
  }
  g.putImageData(img, 0, 0);
  const out = document.createElement("canvas");
  out.width = w * 3;
  out.height = Math.round(h * 1.4);
  const o = out.getContext("2d")!;
  o.imageSmoothingEnabled = true;
  o.drawImage(raw, 0, 0, out.width, out.height);
  return out;
}
