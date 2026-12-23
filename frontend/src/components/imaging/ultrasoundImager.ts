/**
 * Simulated phased-array image formation for the transthoracic echo.
 *
 * A scene is painted, in centimetres from the transducer, into a small "acoustic property" map:
 *   R = echogenicity (how much the tissue scatters), G = attenuation (what it takes out of the beam,
 *   for acoustic shadows), B = gas (lung, balloon helium: total reflection with reverberation).
 * Each frame then mimics the scanner:
 *   1. every scan line is traced from the probe outward: echoes are the scattering times the energy
 *      that is left, so calcified / metallic structures cast shadows, device walls ring down (comet
 *      tails), and gas gives a bright line with A-line reverberations and nothing beyond;
 *   2. the echoes are multiplied by speckle made the physical way (complex Gaussian scatterers blurred
 *      by the point-spread function, magnitude = Rayleigh), wider laterally with depth; blood carries a
 *      faint, fast-changing speckle;
 *   3. near-field clutter and haze (poor windows), time-gain compensation, log compression to the
 *      display dynamic range, frame persistence;
 *   4. scan conversion of the polar lines to the sector (bilinear), at a fixed internal resolution.
 */

export interface ImagerFrame {
  /** Overall gain, dB (0 = default). */
  gainDb: number;
  /** Displayed dynamic range, dB. */
  dynamicRangeDb: number;
  /** 0 = clean, 1 = heavy near-field clutter and haze (poor acoustic window). */
  haze: number;
  /** Seconds, drives speckle decorrelation and blood flicker. */
  time: number;
  /** Colour-flow Doppler inside a sector box (angles in rad, depths as fractions of the display depth). */
  color?: ColorFlow | null;
}

export interface ColorFlow {
  th0: number;
  th1: number;
  r0: number;
  r1: number;
  /** Nyquist velocity, cm/s */
  nyquist: number;
  /** cm/s per level of the velocity map (see paintJets) */
  vScale: number;
  /** colour gain, dB */
  gainDb: number;
}

const LINES = 176;
const SAMPLES = 400;

function gaussianKernel(sigma: number): Float32Array {
  const r = Math.max(1, Math.ceil(sigma * 2.5));
  const k = new Float32Array(2 * r + 1);
  let s = 0;
  for (let i = -r; i <= r; i++) {
    k[i + r] = Math.exp(-(i * i) / (2 * sigma * sigma));
    s += k[i + r];
  }
  for (let i = 0; i < k.length; i++) k[i] /= s;
  return k;
}

/** Separable blur of a lines x samples field (lateral sigma may grow with depth). */
function blurField(f: Float32Array, nl: number, ns: number, sigLat: (k: number) => number, sigAx: number): Float32Array {
  const tmp = new Float32Array(f.length);
  const ka = gaussianKernel(sigAx);
  const ra = (ka.length - 1) / 2;
  for (let l = 0; l < nl; l++) {
    for (let k = 0; k < ns; k++) {
      let s = 0;
      for (let j = -ra; j <= ra; j++) {
        const kk = Math.min(ns - 1, Math.max(0, k + j));
        s += f[l * ns + kk] * ka[j + ra];
      }
      tmp[l * ns + k] = s;
    }
  }
  const out = new Float32Array(f.length);
  const kernels = new Map<number, Float32Array>();
  for (let k = 0; k < ns; k++) {
    const sg = Math.round(sigLat(k) * 4) / 4;
    let kl = kernels.get(sg);
    if (!kl) {
      kl = gaussianKernel(sg);
      kernels.set(sg, kl);
    }
    const rl = (kl.length - 1) / 2;
    for (let l = 0; l < nl; l++) {
      let s = 0;
      for (let j = -rl; j <= rl; j++) {
        const ll = Math.min(nl - 1, Math.max(0, l + j));
        s += tmp[ll * ns + k] * kl[j + rl];
      }
      out[l * ns + k] = s;
    }
  }
  return out;
}

function rng(seed: number) {
  let x = seed >>> 0 || 1;
  return () => {
    x ^= x << 13;
    x ^= x >>> 17;
    x ^= x << 5;
    return ((x >>> 0) + 0.5) / 4294967296;
  };
}

/** Fully developed speckle: |PSF * complex Gaussian scatterers|, mean normalised to 1. */
function speckleField(nl: number, ns: number, seed: number, sigLat: (k: number) => number, sigAx: number): Float32Array {
  const r = rng(seed);
  const gauss = () => Math.sqrt(-2 * Math.log(r())) * Math.cos(2 * Math.PI * r());
  const re = new Float32Array(nl * ns);
  const im = new Float32Array(nl * ns);
  for (let i = 0; i < re.length; i++) {
    re[i] = gauss();
    im[i] = gauss();
  }
  const bre = blurField(re, nl, ns, sigLat, sigAx);
  const bim = blurField(im, nl, ns, sigLat, sigAx);
  const out = new Float32Array(nl * ns);
  let mean = 0;
  for (let i = 0; i < out.length; i++) {
    out[i] = Math.hypot(bre[i], bim[i]);
    mean += out[i];
  }
  mean /= out.length;
  for (let i = 0; i < out.length; i++) out[i] /= mean;
  return out;
}

import { colorOf } from "./doppler";

export class UltrasoundImager {
  readonly halfAngle: number;
  /** Acoustic property map (cm space). */
  readonly map: HTMLCanvasElement;
  readonly mg: CanvasRenderingContext2D;
  /** Colour-flow velocity map (same geometry as the property map): R,G = velocity, B = turbulence. */
  readonly flow: HTMLCanvasElement;
  readonly fg: CanvasRenderingContext2D;
  private readonly colV = new Float32Array(LINES * SAMPLES);
  private readonly colT = new Float32Array(LINES * SAMPLES);
  private readonly colOn = new Uint8Array(LINES * SAMPLES);
  /** Pixels per cm in the map, for the current depth. */
  pxPerCm = 1;
  depthCm = 16;
  /** Output image (scan converted). */
  readonly out: HTMLCanvasElement;
  private readonly og: CanvasRenderingContext2D;
  private readonly img: ImageData;
  private readonly OW: number;
  private readonly OH: number;
  private readonly MW: number;
  private readonly MH: number;
  private readonly mapIndex: Int32Array; // polar sample -> map pixel (RGBA offset) or -1
  private readonly lutIdx: Int32Array; // output pixel -> polar base index, -1 outside
  private readonly lutFl: Float32Array; // lateral fraction
  private readonly lutFk: Float32Array; // axial fraction
  private readonly spkA: Float32Array;
  private readonly spkB: Float32Array;
  private readonly flick: Float32Array;
  private readonly clutter: Float32Array;
  private readonly echo = new Float32Array(LINES * SAMPLES);
  private readonly disp = new Float32Array(LINES * SAMPLES);
  private readonly prev = new Float32Array(LINES * SAMPLES);
  private hasPrev = false;
  private readonly atten: number;

  /**
   * @param halfAngleDeg sector half angle
   * @param outWidth scan-converted output width (px)
   * @param opts.resolution speckle grain / point-spread scale: 1 = 2.5 MHz transthoracic, ~0.7 = 5-7 MHz TEE
   * @param opts.attenuation depth attenuation scale (higher frequency attenuates more per cm, but TEE depths are short)
   */
  constructor(halfAngleDeg = 42, outWidth = 640, opts: { resolution?: number; attenuation?: number; seed?: number } = {}) {
    const res = opts.resolution ?? 1;
    this.atten = opts.attenuation ?? 0.55;
    const seed = opts.seed ?? 0;
    this.halfAngle = (halfAngleDeg * Math.PI) / 180;
    const s = Math.sin(this.halfAngle);
    this.OW = outWidth;
    this.OH = Math.round(outWidth / (2 * s));
    this.MW = 380;
    this.MH = Math.round(this.MW / (2 * s));
    this.map = document.createElement("canvas");
    this.map.width = this.MW;
    this.map.height = this.MH;
    this.mg = this.map.getContext("2d", { willReadFrequently: true })!;
    this.flow = document.createElement("canvas");
    this.flow.width = this.MW;
    this.flow.height = this.MH;
    this.fg = this.flow.getContext("2d", { willReadFrequently: true })!;
    this.out = document.createElement("canvas");
    this.out.width = this.OW;
    this.out.height = this.OH;
    this.og = this.out.getContext("2d")!;
    this.img = this.og.createImageData(this.OW, this.OH);

    // polar sample -> map pixel. Geometry is normalised by depth, so this never changes.
    this.mapIndex = new Int32Array(LINES * SAMPLES);
    for (let l = 0; l < LINES; l++) {
      const th = -this.halfAngle + (2 * this.halfAngle * (l + 0.5)) / LINES;
      for (let k = 0; k < SAMPLES; k++) {
        const r = (k + 0.5) / SAMPLES; // fraction of depth
        const x = Math.round(this.MW / 2 + (r * Math.sin(th) * this.MW) / (2 * s));
        const y = Math.round((r * Math.cos(th) * this.MW) / (2 * s));
        this.mapIndex[l * SAMPLES + k] = x >= 0 && x < this.MW && y >= 0 && y < this.MH ? (y * this.MW + x) * 4 : -1;
      }
    }
    // output pixel -> polar coordinates
    const n = this.OW * this.OH;
    this.lutIdx = new Int32Array(n).fill(-1);
    this.lutFl = new Float32Array(n);
    this.lutFk = new Float32Array(n);
    const scale = this.OW / (2 * s); // px per depth
    for (let y = 0; y < this.OH; y++) {
      for (let x = 0; x < this.OW; x++) {
        const dx = (x + 0.5 - this.OW / 2) / scale;
        const dy = (y + 0.5) / scale;
        const r = Math.hypot(dx, dy);
        const th = Math.atan2(dx, dy);
        if (r >= 1 || Math.abs(th) > this.halfAngle) continue;
        const fl = ((th + this.halfAngle) / (2 * this.halfAngle)) * LINES - 0.5;
        const fk = r * SAMPLES - 0.5;
        const l0 = Math.max(0, Math.min(LINES - 2, Math.floor(fl)));
        const k0 = Math.max(0, Math.min(SAMPLES - 2, Math.floor(fk)));
        const i = y * this.OW + x;
        this.lutIdx[i] = l0 * SAMPLES + k0;
        this.lutFl[i] = Math.max(0, Math.min(1, fl - l0));
        this.lutFk[i] = Math.max(0, Math.min(1, fk - k0));
      }
    }
    // Lateral resolution worsens with depth (beam spreads beyond the focus at ~45% depth).
    const lat = (k: number) => res * (1.1 + 2.2 * Math.abs(k / SAMPLES - 0.45));
    this.spkA = speckleField(LINES, SAMPLES, 11 + seed, lat, 1.1 * res);
    this.spkB = speckleField(LINES, SAMPLES, 23 + seed, lat, 1.1 * res);
    this.flick = speckleField(LINES, SAMPLES * 2, 37 + seed, () => 0.8 * res, 0.9 * res);
    this.clutter = speckleField(LINES, SAMPLES, 53 + seed, () => 1.6, 2.2);
  }

  /** Clear the property map and set its transform to centimetres from the probe. */
  begin(depthCm: number): CanvasRenderingContext2D {
    this.depthCm = depthCm;
    const s = Math.sin(this.halfAngle);
    this.pxPerCm = this.MW / (2 * s * depthCm);
    const g = this.mg;
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.globalAlpha = 1;
    g.globalCompositeOperation = "source-over";
    g.fillStyle = "rgb(0,0,0)";
    g.fillRect(0, 0, this.MW, this.MH);
    g.setTransform(this.pxPerCm, 0, 0, this.pxPerCm, this.MW / 2, 0);
    return g;
  }

  /** Clear the colour-flow velocity map; same centimetre transform as begin(). */
  beginFlow(): CanvasRenderingContext2D {
    const g = this.fg;
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.globalAlpha = 1;
    g.clearRect(0, 0, this.MW, this.MH);
    g.setTransform(this.pxPerCm, 0, 0, this.pxPerCm, this.MW / 2, 0);
    return g;
  }

  /** Map pixel -> beam angle (rad, + = right) and depth as a fraction of the display depth. */
  polar(x: number, y: number): { th: number; r: number } {
    const s = Math.sin(this.halfAngle);
    const dx = ((x - this.MW / 2) * 2 * s) / this.MW;
    const dy = (y * 2 * s) / this.MW;
    return { th: Math.atan2(dx, dy), r: Math.hypot(dx, dy) };
  }

  /** Displayed (log-compressed) echo along a beam angle, probe to full depth: the M-mode line. */
  lineAt(th: number): Float32Array {
    const fl = clampN(((th + this.halfAngle) / (2 * this.halfAngle)) * LINES - 0.5, 0, LINES - 1.001);
    const l0 = Math.floor(fl);
    const f = fl - l0;
    const out = new Float32Array(SAMPLES);
    const D = this.disp;
    for (let k = 0; k < SAMPLES; k++) out[k] = D[l0 * SAMPLES + k] * (1 - f) + D[(l0 + 1) * SAMPLES + k] * f;
    return out;
  }

  /** Colour-flow estimate on a coarse polar grid (ensembles), with aliasing, noise and tissue priority. */
  private colorPass(c: ColorFlow) {
    this.colOn.fill(0);
    const fd = this.fg.getImageData(0, 0, this.MW, this.MH).data;
    const D = this.disp;
    const nyq = c.nyquist;
    const gain = Math.pow(10, c.gainDb / 20);
    const lo = Math.max(0, Math.floor(((c.th0 + this.halfAngle) / (2 * this.halfAngle)) * LINES));
    const hi = Math.min(LINES - 1, Math.ceil(((c.th1 + this.halfAngle) / (2 * this.halfAngle)) * LINES));
    const k0 = Math.max(0, Math.floor(c.r0 * SAMPLES));
    const k1 = Math.min(SAMPLES - 1, Math.ceil(c.r1 * SAMPLES));
    const gauss = () => Math.sqrt(-2 * Math.log(Math.random() + 1e-9)) * Math.cos(2 * Math.PI * Math.random());
    for (let l = lo; l <= hi; l++) {
      const th = -this.halfAngle + (2 * this.halfAngle * (l + 0.5)) / LINES;
      const sx = Math.sin(th);
      const sy = Math.cos(th);
      for (let k = k0 - (k0 % 2); k <= k1; k += 2) {
        const i = l * SAMPLES + k;
        const mi = this.mapIndex[i];
        if (mi < 0 || fd[mi + 3] < 100) continue;
        if (D[i] > 0.4 + 0.08 * Math.log10(gain)) continue; // tissue wins the write priority
        const vx = (fd[mi] - 128) * c.vScale;
        const vy = (fd[mi + 1] - 128) * c.vScale;
        const turb = fd[mi + 2] / 255;
        let v = -(vx * sx + vy * sy) + gauss() * (1.5 + turb * 0.9 * nyq);
        if (Math.abs(v) < 0.05 * nyq) continue; // wall filter
        if (Math.random() > Math.min(1, 0.96 * gain)) continue; // dropout at low colour gain
        v = ((((v + nyq) % (2 * nyq)) + 2 * nyq) % (2 * nyq)) - nyq;
        for (let dk = 0; dk < 2 && k + dk < SAMPLES; dk++) {
          const j = l * SAMPLES + k + dk;
          this.colV[j] = v / nyq;
          this.colT[j] = turb * (0.4 + 0.6 * Math.random());
          this.colOn[j] = 1;
        }
      }
    }
  }

  /** Trace the lines, add speckle and artefacts, compress and scan-convert. */
  render(f: ImagerFrame): HTMLCanvasElement {
    const data = this.mg.getImageData(0, 0, this.MW, this.MH).data;
    const E = this.echo;
    const cmPerSample = this.depthCm / SAMPLES;
    const shadowK = Math.min(1, cmPerSample / 0.04); // attenuation values are per 0.4 mm
    // speckle decorrelates slowly (tissue moves through the beam): cross-fade two fields
    const w = 0.5 + 0.5 * Math.sin(f.time * 2.1);
    const flickOff = (Math.floor(f.time * 30) * 37) % SAMPLES;
    for (let l = 0; l < LINES; l++) {
      let T = 1;
      let ring = 0;
      let gasAt = -1;
      const base = l * SAMPLES;
      for (let k = 0; k < SAMPLES; k++) {
        const mi = this.mapIndex[base + k];
        const R0 = mi < 0 ? 0 : data[mi] / 255;
        const R = R0 * Math.sqrt(R0); // painted values are perceptual; scattering is ~ value^1.5
        const A = mi < 0 ? 0 : data[mi + 1] / 255;
        const gas = mi >= 0 && data[mi + 2] > 140;
        let e = 0;
        if (gasAt < 0) {
          const tis = R0 > 0.03;
          const spk = tis ? this.spkA[base + k] * (1 - w) + this.spkB[base + k] * w : this.flick[l * SAMPLES * 2 + ((k + flickOff) % (SAMPLES * 2))];
          e = (tis ? R : Math.max(R, 0.0028)) * spk * T;
          if (gas) {
            gasAt = k;
            e = 1.4 * T;
          } else {
            e += ring;
            ring *= 0.72;
            if (A > 0.25) ring += A * 0.35 * T; // specular wall: ring-down (comet tail)
            T *= 1 - A * 0.55 * shadowK;
          }
        } else {
          // beyond gas: reverberations of the gas line at multiples of its depth, dirty haze
          const n = k / Math.max(1, gasAt);
          const frac = n - Math.round(n);
          const order = Math.round(n);
          const aline = order >= 2 && Math.abs(frac * gasAt) < 1.4 ? 0.55 * Math.pow(0.6, order - 2) : 0;
          e = (aline + 0.0035) * this.spkA[base + k];
        }
        E[base + k] = e;
      }
    }
    // beam point-spread: lateral (two [1 2 1] passes) and axial smoothing of the echoes
    const tmp = this.disp;
    for (let pass = 0; pass < 2; pass++) {
      for (let l = 0; l < LINES; l++) {
        const lm = Math.max(0, l - 1) * SAMPLES;
        const lp = Math.min(LINES - 1, l + 1) * SAMPLES;
        const lc = l * SAMPLES;
        for (let k = 0; k < SAMPLES; k++) tmp[lc + k] = 0.25 * E[lm + k] + 0.5 * E[lc + k] + 0.25 * E[lp + k];
      }
      E.set(tmp);
    }
    for (let l = 0; l < LINES; l++) {
      const lc = l * SAMPLES;
      for (let k = 1; k < SAMPLES - 1; k++) tmp[lc + k] = 0.25 * E[lc + k - 1] + 0.5 * E[lc + k] + 0.25 * E[lc + k + 1];
      tmp[lc] = E[lc];
      tmp[lc + SAMPLES - 1] = E[lc + SAMPLES - 1];
    }
    E.set(tmp);
    // display: TGC (slightly under-compensated), haze, log compression, persistence
    const D = this.disp;
    const dr = f.dynamicRangeDb;
    const floor = -dr + f.gainDb;
    const persist = this.hasPrev ? 0.38 : 0;
    const prev = this.prev;
    for (let l = 0; l < LINES; l++) {
      const edge = Math.min(l, LINES - 1 - l) / LINES;
      const edgeLoss = edge < 0.06 ? 0.55 + 0.45 * (edge / 0.06) : 1; // weaker element response at the sector edge
      for (let k = 0; k < SAMPLES; k++) {
        const i = l * SAMPLES + k;
        const z = k / SAMPLES;
        const tgc = Math.exp(-this.atten * z) * (1 - 0.35 * f.haze * z);
        const nearClutter = (0.06 + 0.22 * f.haze) * Math.exp(-z / (0.05 + 0.07 * f.haze));
        const haze = f.haze * 0.0035 * Math.exp(-z * 2);
        const e = E[i] * tgc * edgeLoss + (nearClutter + haze) * this.clutter[i];
        const db = 20 * Math.log10(e + 1e-6);
        const v = Math.max(0, Math.min(1, (db - floor) / dr));
        D[i] = persist ? prev[i] * persist + v * (1 - persist) : v;
        prev[i] = D[i];
      }
    }
    this.hasPrev = true;
    const color = f.color ?? null;
    if (color) this.colorPass(color);
    // scan conversion
    const px = this.img.data;
    const n = this.OW * this.OH;
    for (let p = 0; p < n; p++) {
      const i = this.lutIdx[p];
      const o = p * 4;
      if (i < 0) {
        px[o] = px[o + 1] = px[o + 2] = 0;
        px[o + 3] = 255;
        continue;
      }
      const fl = this.lutFl[p];
      const fk = this.lutFk[p];
      if (color) {
        const j = i + (fl > 0.5 ? SAMPLES : 0) + (fk > 0.5 ? 1 : 0);
        if (this.colOn[j]) {
          const [r, g, b] = colorOf(this.colV[j], this.colT[j]);
          px[o] = r;
          px[o + 1] = g;
          px[o + 2] = b;
          px[o + 3] = 255;
          continue;
        }
      }
      const a = D[i] * (1 - fk) + D[i + 1] * fk;
      const b = D[i + SAMPLES] * (1 - fk) + D[i + SAMPLES + 1] * fk;
      let v = a * (1 - fl) + b * fl;
      v = Math.pow(v, 1.35); // display gamma: dark blood, mid-grey myocardium, bright pericardium
      const c = v * 255;
      px[o] = c;
      px[o + 1] = c * 0.985;
      px[o + 2] = c * 0.95;
      px[o + 3] = 255;
    }
    this.og.putImageData(this.img, 0, 0);
    return this.out;
  }
}

function clampN(v: number, lo: number, hi: number) {
  return Math.max(lo, Math.min(hi, v));
}

/** Paint helpers for the acoustic property map (all sizes in cm). */
export function tissue(r: number, atten = 0, gas = false): string {
  return `rgb(${Math.round(Math.max(0, Math.min(1, r)) * 255)},${Math.round(Math.max(0, Math.min(1, atten)) * 255)},${gas ? 255 : 0})`;
}
