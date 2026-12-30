/**
 * Shared Doppler / M-mode driver for the TTE and TEE viewports: picks the gate or cursor from the
 * view's sites, builds the colour box, runs the spectral and M-mode strips, measurements and sound,
 * and draws the overlays (cursor, sample gate, colour box, colour bar) on the 2D image.
 */

import { clamp, type P } from "./teeGeometry";
import {
  type DopplerCtx,
  DopplerAudio,
  type EchoMode,
  type Jet,
  type Measurement,
  type Site,
  type SpectralMode,
  defaultRange,
  drawColorBar,
  drawMmode,
  drawSpectral,
  measure,
  MmodeStrip,
  paintJets,
  pwNyquist,
  SpectralStrip,
} from "./doppler";
import type { ColorFlow, UltrasoundImager } from "./ultrasoundImager";

export interface DopplerKnobs {
  mode: EchoMode;
  siteId: string | null;
  /** multiplies the velocity range (spectral) or the colour Nyquist limit */
  scale: number;
  /** -0.45..0.45 baseline shift (fraction of the range moved to the top) */
  baseline: number;
  measure: boolean;
  sound: boolean;
}

export interface DopplerFrame {
  idx: number;
  knobs: DopplerKnobs;
  sites: Site[];
  jets: Jet[];
  /** scene point -> property-map pixel */
  toMap: (p: P) => [number, number];
  /** map pixels per scene unit */
  unitPx: number;
  depthCm: number;
  cx: DopplerCtx;
  colorNyquist: number;
  /** half width of the colour box, degrees, and half depth, cm */
  boxDeg: number;
  boxCm: number;
}

export const V_SCALE = 4; // cm/s per level in the velocity map
export const SWEEP_S = 2.6;

export function siteModes(sites: Site[], mode: EchoMode): Site[] {
  if (mode === "2d") return [];
  if (mode === "color") {
    const list = sites.filter((s) => s.modes.includes("pw") || s.modes.includes("cw") || s.modes.includes("color"));
    // with a septal defect the colour box starts over the septum
    return [...list.filter((s) => s.signal === "vsd"), ...list.filter((s) => s.signal !== "vsd")];
  }
  return sites.filter((s) => s.modes.includes(mode));
}

export class DopplerController {
  readonly spectral = new SpectralStrip();
  readonly mm = new MmodeStrip();
  readonly audio = new DopplerAudio();
  site: Site | null = null;
  th = 0;
  r = 0.5;
  proj = 1;
  angleDeg = 0;
  color: ColorFlow | null = null;
  nyqPw = 0;
  private meas: Measurement | null = null;
  private measAt = 0;
  private mode: EchoMode = "2d";
  private depthCm = 15;
  private f0 = 2;
  private lastMode: EchoMode = "2d";

  constructor(private readonly imager: UltrasoundImager) {}

  /** Before imager.render(): choose the site, paint the velocity map, return the colour box. */
  prepare(f: DopplerFrame): ColorFlow | null {
    const k = f.knobs;
    this.mode = k.mode;
    this.depthCm = f.depthCm;
    this.f0 = f.cx.f0;
    this.color = null;
    const list = siteModes(f.sites, k.mode);
    const prevId = this.site?.id ?? null;
    this.site = list.find((s) => s.id === k.siteId) ?? list[0] ?? null;
    // the cursor stays where the sonographer put it while the heart moves under it
    const jump = this.site?.id !== prevId || k.mode !== this.lastMode;
    this.lastMode = k.mode;
    if (k.mode === "2d") return null;
    if (this.site) {
      const [x, y] = f.toMap(this.site.at);
      const p = this.imager.polar(x, y);
      const a = jump ? 1 : 0.03;
      this.th += (p.th - this.th) * a;
      this.r += (p.r - this.r) * a;
      const eps = 6 / f.unitPx;
      const [x2, y2] = f.toMap({ x: this.site.at.x + this.site.dir.x * eps, y: this.site.at.y + this.site.dir.y * eps });
      const dl = Math.hypot(x2 - x, y2 - y) || 1;
      const dx = (x2 - x) / dl;
      const dy = (y2 - y) / dl;
      const d = dx * Math.sin(this.th) + dy * Math.cos(this.th);
      this.proj += (-d - this.proj) * a;
      this.angleDeg = (Math.acos(Math.min(1, Math.abs(this.proj))) * 180) / Math.PI;
    } else {
      this.th = 0;
      this.r = 0.5;
    }
    if (k.mode === "color") {
      const half = this.imager.halfAngle;
      const bh = (f.boxDeg * Math.PI) / 180;
      const th0 = clamp(this.th - bh, -half, half - 0.1);
      const th1 = clamp(this.th + bh, th0 + 0.1, half);
      const rr = f.boxCm / f.depthCm;
      this.color = { th0, th1, r0: clamp(this.r - rr, 0.03, 0.9), r1: clamp(this.r + rr, 0.1, 0.99), nyquist: f.colorNyquist * k.scale, vScale: V_SCALE, gainDb: 0 };
      const fg = this.imager.beginFlow();
      fg.setTransform(1, 0, 0, 1, 0, 0);
      paintJets(fg, f.jets, f.toMap, f.unitPx, V_SCALE);
    }
    return this.color;
  }

  /** After imager.render(): advance the strips, measurements and sound. */
  advance(f: DopplerFrame, gainDb: number, now: number) {
    const k = f.knobs;
    const site = this.site;
    if (k.sound !== this.audio.running) {
      if (k.sound) this.audio.start();
      else this.audio.stop();
    }
    if (!site) return;
    if (k.mode === "mmode") {
      this.mm.update(f.idx, this.imager.lineAt(this.th), SWEEP_S, `${site.id}|${f.depthCm}`);
      return;
    }
    if (k.mode !== "pw" && k.mode !== "cw" && k.mode !== "tdi") return;
    const sig = site.signal;
    if (!sig) return;
    const sm = k.mode as SpectralMode;
    const [fw, rv] = defaultRange(sig, sm).map((v) => v * k.scale);
    let total = fw + rv;
    this.nyqPw = pwNyquist(this.r * f.depthCm, f.cx.f0);
    if (sm !== "cw") total = Math.min(total, 2 * this.nyqPw);
    let topFrac = (this.proj >= 0 ? fw : rv) / (fw + rv);
    topFrac = clamp(topFrac + k.baseline, 0.05, 0.95);
    this.spectral.update(f.idx, { sig, mode: sm, proj: this.proj, top: total * topFrac, bottom: total * (1 - topFrac), gainDb, seconds: SWEEP_S }, f.cx);
    if (k.sound) this.audio.feed(this.spectral, f.cx.f0);
    if (k.measure && now - this.measAt > 400) {
      this.meas = measure(sig, sm, f.idx, f.cx);
      this.measAt = now;
    }
    if (!k.measure) this.meas = null;
  }

  dispose() {
    this.audio.stop();
  }

  /** Cursor, gate, colour box and colour bar over the 2D image. ps: (angle, depth fraction) -> screen. */
  drawOverlay(c: CanvasRenderingContext2D, ps: (th: number, r: number) => [number, number], barX: number, barY: number) {
    const mode = this.mode;
    if (mode === "2d") return;
    if (mode === "color" && this.color) {
      const b = this.color;
      c.strokeStyle = "rgba(255,255,255,0.55)";
      c.lineWidth = 1;
      c.setLineDash([3, 3]);
      c.beginPath();
      for (let k = 0; k <= 16; k++) {
        const [x, y] = ps(b.th0 + ((b.th1 - b.th0) * k) / 16, b.r0);
        if (k === 0) c.moveTo(x, y);
        else c.lineTo(x, y);
      }
      for (let k = 16; k >= 0; k--) {
        const [x, y] = ps(b.th0 + ((b.th1 - b.th0) * k) / 16, b.r1);
        c.lineTo(x, y);
      }
      c.closePath();
      c.stroke();
      c.setLineDash([]);
      drawColorBar(c, barX, barY, 90, b.nyquist);
      return;
    }
    if (!this.site) return;
    // cursor
    c.strokeStyle = "rgba(255,255,255,0.7)";
    c.lineWidth = 1;
    c.setLineDash([2, 4]);
    const [x0, y0] = ps(this.th, 0.01);
    const [x1, y1] = ps(this.th, 1);
    c.beginPath();
    c.moveTo(x0, y0);
    c.lineTo(x1, y1);
    c.stroke();
    c.setLineDash([]);
    const [gx, gy] = ps(this.th, this.r);
    const nx = Math.cos(this.th);
    const ny = -Math.sin(this.th);
    if (mode === "pw" || mode === "tdi") {
      const g = (mode === "tdi" ? 0.5 : 0.3) / this.depthCm; // gate length (cm) as depth fraction
      for (const rr of [this.r - g, this.r + g]) {
        const [x, y] = ps(this.th, rr);
        c.strokeStyle = "#fff";
        c.lineWidth = 1.6;
        c.beginPath();
        c.moveTo(x - nx * 9, y - ny * 9);
        c.lineTo(x + nx * 9, y + ny * 9);
        c.stroke();
      }
    } else if (mode === "cw") {
      c.fillStyle = "#fff";
      c.beginPath();
      c.moveTo(gx, gy - 5);
      c.lineTo(gx + 4, gy);
      c.lineTo(gx, gy + 5);
      c.lineTo(gx - 4, gy);
      c.closePath();
      c.fill();
    }
    c.font = "10px ui-monospace, monospace";
    c.fillStyle = "rgba(255,255,255,0.75)";
    if (mode === "pw" || mode === "cw" || mode === "tdi") {
      const txt = `${mode.toUpperCase()} ${this.site.label}  ∠${Math.round(this.angleDeg)}°${mode === "pw" ? `  Nyq ${(this.nyqPw / 100).toFixed(2)} m/s` : ""}`;
      c.fillText(txt, barX, barY + 10);
      if (this.angleDeg > 30) {
        c.fillStyle = "rgba(255,200,90,0.9)";
        c.fillText("beam poorly aligned: velocities underestimated", barX, barY + 23);
      }
    } else c.fillText(`M-mode ${this.site.label}`, barX, barY + 10);
  }

  drawStrip(c: CanvasRenderingContext2D, rect: { x: number; y: number; w: number; h: number }, idx: number) {
    c.fillStyle = "#000";
    c.fillRect(rect.x, rect.y, rect.w, rect.h);
    c.strokeStyle = "rgba(255,255,255,0.15)";
    c.strokeRect(rect.x + 0.5, rect.y + 0.5, rect.w - 1, rect.h - 1);
    if (this.mode === "mmode") {
      if (this.site) drawMmode(c, this.mm, rect, idx, this.depthCm, SWEEP_S);
      return;
    }
    if (!this.site?.signal) {
      c.fillStyle = "rgba(255,255,255,0.5)";
      c.font = "12px ui-sans-serif, system-ui";
      c.fillText("No Doppler sample site in this view for this mode", rect.x + 12, rect.y + 24);
      return;
    }
    drawSpectral(c, this.spectral, rect, idx, this.meas);
    void this.f0;
  }
}
