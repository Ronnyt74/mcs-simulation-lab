/**
 * 12-lead EKG printout, drawn like a resting ECG cart prints it.
 *
 * Paper: pink millimetre grid (5 mm major lines), 25 mm/s, 10 mm/mV, standard 3 x 4 layout
 * (I II III | aVR aVL aVF | V1 V2 V3 | V4 V5 V6, 2.5 s each, recorded simultaneously) plus a 10 s
 * lead II rhythm strip, 1 mV calibration pulses, lead labels and column separator ticks.
 *
 * The signal is not a stored image: the engine sends beat templates (cardiac dipoles) and the 10 s
 * beat timeline it recorded (backend/app/engine/ecg12.py) and every lead is the projection of the
 * dipoles on the lead axis, so III = II - I and the augmented leads hold exactly. Artifact (baseline
 * wander, muscle tremor, LVAD interference, CRRT pump) is added here, seeded per study.
 */
import type { ECGStudy, ECGTemplate, ECGTracing } from "@/lib/telemetry";

export const LEADS = ["I", "II", "III", "aVR", "aVL", "aVF", "V1", "V2", "V3", "V4", "V5", "V6"] as const;
type Vec = [number, number, number];

const LIMB_ANGLE: Record<string, number> = { I: 0, II: 60, III: 120, aVR: -150, aVL: -30, aVF: 90 };
const PRECORDIAL: Record<string, [number, number]> = { V1: [115, 1.45], V2: [92, 2.2], V3: [72, 2.2], V4: [55, 1.95], V5: [30, 1.55], V6: [5, 1.2] };
const SPIKE_V: Record<string, Vec> = { A: [0.2, 0.8, 0.3], V: [0.3, -0.8, -0.3] };
const AF_V: Vec = [0.1, 0.4, 0.6];

export function leadAxis(lead: string): Vec {
  if (lead in LIMB_ANGLE) {
    const a = (LIMB_ANGLE[lead] * Math.PI) / 180;
    const g = lead.startsWith("aV") ? Math.sqrt(3) / 2 : 1;
    return [g * Math.cos(a), g * Math.sin(a), 0];
  }
  const [phi, g] = PRECORDIAL[lead];
  const p = (phi * Math.PI) / 180;
  return [g * Math.cos(p), 0, g * Math.sin(p)];
}

const dot = (a: Vec, b: Vec) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const sig = (x: number) => 1 / (1 + Math.exp(-Math.max(-40, Math.min(40, x))));
function asym(x: number, c: number, w1: number, w2: number) {
  const z = (x - c) / Math.max(x < c ? w1 : w2, 1e-4);
  return Math.abs(z) < 6 ? Math.exp(-0.5 * z * z) : 0;
}

export const qtOf = (tpl: ECGTemplate, rr: number) => tpl.qt_k * Math.sqrt(Math.max(0.25, Math.min(rr, 2.5))) + tpl.qt_extra_s;

function templateValue(tpl: ECGTemplate, axis: Vec, d: number, rr: number, qrsScale: number) {
  const qt = qtOf(tpl, rr);
  let v = 0;
  for (const c of tpl.comps) {
    const amp = dot(c.v, axis) * (c.qrs ? qrsScale : 1);
    if (amp === 0) continue;
    if (c.t1 != null) v += amp * sig((d - c.t) / c.w1) * sig((qt + c.t1 - d) / c.w1);
    else v += amp * asym(d, c.t + (c.anchor === "qt" ? qt : 0), c.w1, c.w2);
  }
  return v;
}

function rng(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Smooth value noise in [-1, 1] at frequency f (Hz). */
function valueNoise(seed: number, n = 4096) {
  const r = rng(seed);
  const tab = Array.from({ length: n }, () => r() * 2 - 1);
  return (t: number, f: number) => {
    const x = t * f;
    const i = Math.floor(x);
    const u = x - i;
    const a = tab[((i % n) + n) % n];
    const b = tab[(((i + 1) % n) + n) % n];
    const s = u * u * (3 - 2 * u);
    return a + (b - a) * s;
  };
}

/** Noise-free lead voltage (mV) at time t (s) of the acquisition: same maths as the engine. */
export function leadValue(tr: ECGTracing, lead: string, t: number): number {
  const axis = leadAxis(lead);
  let v = 0;
  for (const b of tr.beats) {
    const d = t - b.t;
    if (d < -0.05 || d > 1.4) continue;
    const tpl = tr.templates[`${b.ch}:${b.kind}`];
    if (!tpl) continue;
    v += templateValue(tpl, axis, d, b.rr, b.alt ? 1 - tr.alternans : 1);
  }
  for (const [ts, ch] of tr.spikes) {
    if (t - ts >= 0 && t - ts < 0.004) {
      const p = dot(SPIKE_V[ch], axis);
      v += tr.spike_mv * (0.35 + 0.65 * Math.abs(p)) * (p >= 0 ? 1 : -1);
    }
  }
  if (tr.af_mv > 0) {
    const p = dot(AF_V, axis);
    v += tr.af_mv * p * (Math.sin(2 * Math.PI * 6.1 * t) + 0.6 * Math.sin(2 * Math.PI * 8.7 * t + 1.3) + 0.4 * Math.sin(2 * Math.PI * 5.3 * t + 0.4));
  }
  return v;
}

/** Lead voltage with recording artifact. */
function makeSampler(tr: ECGTracing) {
  const noise = LEADS.map((_, i) => valueNoise(tr.seed * 31 + i * 101 + 7));
  const wanderPhase = LEADS.map((_, i) => (rng(tr.seed + i * 13)() * 2 * Math.PI));
  return (lead: string, t: number) => {
    const li = LEADS.indexOf(lead as (typeof LEADS)[number]);
    const n = noise[li];
    let v = leadValue(tr, lead, t);
    const limb = !lead.startsWith("V");
    for (const a of tr.artifacts) {
      if (a.kind === "wander") {
        v += a.amp_mv * (0.6 + 0.4 * Math.sin(li * 1.7)) * Math.sin(2 * Math.PI * a.freq_hz * t + wanderPhase[li]) + 0.025 * n(t + 50, 0.35);
      } else if (a.kind === "muscle") {
        v += a.amp_mv * (n(t, 37) + 0.6 * n(t + 7, 71));
      } else if (a.kind === "lvad_emi") {
        const gain = limb ? 1 : 0.45;
        const burst = 0.55 + 0.45 * Math.sin(2 * Math.PI * 0.21 * t + li);
        v += a.amp_mv * gain * burst * (Math.sin(2 * Math.PI * a.freq_hz * t) * 0.7 + n(t + 3, 160) * 0.8);
      } else if (a.kind === "crrt_pump") {
        const gain = limb ? (lead === "I" || lead === "aVL" ? 0.45 : 1) : 0.25;
        const ph = (t * a.freq_hz) % 1;
        const saw = ph < 0.7 ? ph / 0.7 : (1 - ph) / 0.3;
        v += a.amp_mv * gain * (2 * saw - 1);
      }
    }
    return v;
  };
}

// ------------------------------------------------------------------------------------------- paper
export const PAPER_MM = { w: 280, h: 216 };
const GRID = { x0: 8, x1: 272, y0: 40, y1: 204 }; // mm, multiples of 1 mm from the paper edge
const ROW_PITCH = 41; // mm between baselines
const SPEED = 25; // mm/s
const GAIN = 10; // mm/mV
const TRACE_X0 = 17; // mm: after the calibration pulse

export interface EkgMeta {
  patientId: string;
  age?: number;
  sex?: string;
  caseTime: string;
  showInterpretation: boolean;
}

export function renderEkg(ctx: CanvasRenderingContext2D, study: ECGStudy, meta: EkgMeta, pxPerMm: number) {
  const tr = study.tracing;
  if (!tr) return;
  const S = pxPerMm;
  const W = PAPER_MM.w * S;
  const H = PAPER_MM.h * S;
  ctx.save();
  ctx.clearRect(0, 0, W, H);
  // paper
  ctx.fillStyle = "#fffaf7";
  ctx.fillRect(0, 0, W, H);
  const r = rng(tr.seed * 7 + 3);
  for (let i = 0; i < 900; i++) {
    // faint paper fibre
    ctx.fillStyle = `rgba(190,150,140,${0.02 + r() * 0.03})`;
    ctx.fillRect(r() * W, r() * H, S * (0.3 + r() * 1.2), Math.max(1, S * 0.08));
  }
  // grid
  const gx = (mm: number) => Math.round(mm * S) + 0.5;
  for (let mm = GRID.x0; mm <= GRID.x1 + 1e-6; mm += 1) {
    const major = (mm - GRID.x0) % 5 === 0;
    ctx.strokeStyle = major ? "rgba(226,104,118,0.85)" : "rgba(240,160,170,0.55)";
    ctx.lineWidth = major ? Math.max(1, S * 0.16) : Math.max(0.6, S * 0.07);
    ctx.beginPath();
    ctx.moveTo(gx(mm), GRID.y0 * S);
    ctx.lineTo(gx(mm), GRID.y1 * S);
    ctx.stroke();
  }
  for (let mm = GRID.y0; mm <= GRID.y1 + 1e-6; mm += 1) {
    const major = (mm - GRID.y0) % 5 === 0;
    ctx.strokeStyle = major ? "rgba(226,104,118,0.85)" : "rgba(240,160,170,0.55)";
    ctx.lineWidth = major ? Math.max(1, S * 0.16) : Math.max(0.6, S * 0.07);
    ctx.beginPath();
    ctx.moveTo(GRID.x0 * S, gx(mm));
    ctx.lineTo(GRID.x1 * S, gx(mm));
    ctx.stroke();
  }

  // header
  const m = study.measurements;
  ctx.fillStyle = "#222";
  const font = (mm: number, weight = 400) => `${weight} ${Math.round(mm * S)}px "Helvetica Neue", Arial, sans-serif`;
  ctx.font = font(3.4, 700);
  ctx.fillText(meta.patientId, 8 * S, 9 * S, 60 * S);
  ctx.font = font(2.8);
  ctx.fillText(`${meta.age ? `${meta.age} yr` : ""}${meta.sex ? `   ${meta.sex === "F" ? "Female" : "Male"}` : ""}`, 8 * S, 14 * S);
  ctx.fillText(`Case time ${meta.caseTime}`, 8 * S, 19 * S);
  ctx.fillText(`12-lead EKG #${study.id}   Room CICU`, 8 * S, 24 * S);
  if (m) {
    const rows: [string, string][] = [
      ["Vent. rate", `${m.vent_rate} BPM`],
      ["PR interval", m.pr_ms != null ? `${m.pr_ms} ms` : "* ms"],
      ["QRS duration", `${m.qrs_ms} ms`],
      ["QT/QTc", `${m.qt_ms}/${m.qtc_ms} ms`],
      ["P-R-T axes", `${m.p_axis ?? "*"} ${m.qrs_axis} ${m.t_axis}`],
    ];
    rows.forEach(([k, v], i) => {
      ctx.fillText(k, 72 * S, (9 + i * 5) * S);
      ctx.fillText(v, 98 * S, (9 + i * 5) * S);
    });
  }
  if (meta.showInterpretation && study.impression?.length) {
    ctx.font = font(2.8, 600);
    const lines = study.impression.slice(0, 6);
    lines.forEach((l, i) => ctx.fillText(l.length > 92 ? `${l.slice(0, 90)}…` : l, 128 * S, (9 + i * 4.6) * S, 142 * S));
    ctx.font = font(2.4);
    ctx.fillStyle = "#555";
    ctx.fillText("Unconfirmed computer interpretation", 128 * S, 37 * S);
  } else {
    ctx.font = font(2.6);
    ctx.fillStyle = "#666";
    ctx.fillText("Interpretation withheld: read the tracing", 128 * S, 9 * S);
  }

  // traces
  const sample = makeSampler(tr);
  const baseY = (row: number) => GRID.y0 + 15 + row * ROW_PITCH; // mm
  ctx.strokeStyle = "#151515";
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  ctx.lineWidth = Math.max(1.1, S * 0.22);
  const cal = (row: number) => {
    const y = baseY(row) * S;
    const x = 9 * S;
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(x + 1 * S, y);
    ctx.lineTo(x + 1 * S, y - GAIN * S);
    ctx.lineTo(x + 6 * S, y - GAIN * S);
    ctx.lineTo(x + 6 * S, y);
    ctx.lineTo(TRACE_X0 * S, y);
    ctx.stroke();
  };
  const drawSeg = (lead: string, row: number, t0: number, t1: number) => {
    const y0 = baseY(row);
    const dt = 0.001;
    ctx.beginPath();
    for (let t = t0; t <= t1 + 1e-9; t += dt) {
      const x = (TRACE_X0 + t * SPEED) * S;
      const yv = Math.max(-18, Math.min(18, sample(lead, t))); // stylus limits
      const y = (y0 - yv * GAIN) * S;
      if (t === t0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.stroke();
  };
  const cols: string[][] = [["I", "II", "III"], ["aVR", "aVL", "aVF"], ["V1", "V2", "V3"], ["V4", "V5", "V6"]];
  for (let row = 0; row < 3; row++) {
    cal(row);
    cols.forEach((col, ci) => drawSeg(col[row], row, ci * 2.5, ci * 2.5 + 2.5 - 0.001));
  }
  cal(3);
  drawSeg("II", 3, 0, 9.999);
  // column separator ticks and lead labels
  ctx.fillStyle = "#111";
  ctx.font = font(3.0, 600);
  for (let row = 0; row < 3; row++) {
    cols.forEach((col, ci) => {
      const x = (TRACE_X0 + ci * 2.5 * SPEED) * S;
      ctx.fillText(col[row], x + 1.2 * S, (baseY(row) - 8.5) * S);
      if (ci > 0) {
        ctx.beginPath();
        ctx.moveTo(x, (baseY(row) - 3) * S);
        ctx.lineTo(x, (baseY(row) + 3) * S);
        ctx.stroke();
      }
    });
  }
  ctx.fillText("II", (TRACE_X0 + 1.2) * S, (baseY(3) - 8.5) * S);
  // footer
  ctx.fillStyle = "#333";
  ctx.font = font(2.6);
  ctx.fillText("25 mm/s    10 mm/mV    0.05-150 Hz    60 Hz notch    4 by 3 + 1 rhythm lead", 8 * S, 210 * S);
  ctx.textAlign = "right";
  ctx.fillText(`Acquired ${meta.caseTime}   Synthetic patient, simulated recording`, 272 * S, 210 * S);
  ctx.restore();
}

/** Time in seconds and mm conversion for calipers. */
export const EKG_SPEED_MM_S = SPEED;
