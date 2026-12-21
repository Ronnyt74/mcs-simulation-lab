/**
 * Procedural portable AP chest radiograph.
 *
 * Works like a radiograph: every structure adds X-ray attenuation ("density") to an accumulation
 * buffer (additive canvas compositing), air in the lungs removes it, and the sum goes through a
 * simulated portable detector: Beer-Lambert transmission, scatter fog (no grid), anode heel effect,
 * quantum mottle, log transform and S-shaped characteristic curve, then multi-frequency edge
 * processing as on a digital radiograph. The body outline (neck, shoulders, arms) sits in air. Soft tissue is heavily blurred, bone edges less,
 * devices are sharp and very dense. Findings (heart size and shape, oedema, ARDS, effusions, devices
 * and their tip positions) come from the engine. No photographs: everything is generated, seeded per
 * study so a film never changes.
 *
 * Film is 900 x 1080. Radiographic convention: the patient's right is on the image left.
 */
import type { CXRDevice, CXRFindings } from "@/lib/telemetry";

export const FILM_W = 900;
export const FILM_H = 1080;

type Pt = [number, number];
type Ctx = CanvasRenderingContext2D;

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

const MID = 450;
const CARINA: Pt = [452, 418];
const HILUM_R: Pt = [378, 478];
const HILUM_L: Pt = [532, 462];

const d = (v: number, a = 1) => `rgba(${v},${v},${v},${a})`;

function layer(): [HTMLCanvasElement, Ctx] {
  const c = document.createElement("canvas");
  c.width = FILM_W;
  c.height = FILM_H;
  const ctx = c.getContext("2d")!;
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, FILM_W, FILM_H);
  ctx.globalCompositeOperation = "lighter";
  return [c, ctx];
}

function smooth(ctx: Ctx, pts: Pt[], close = false) {
  ctx.beginPath();
  ctx.moveTo(pts[0][0], pts[0][1]);
  for (let i = 1; i < pts.length - 1; i++) {
    const xc = (pts[i][0] + pts[i + 1][0]) / 2;
    const yc = (pts[i][1] + pts[i + 1][1]) / 2;
    ctx.quadraticCurveTo(pts[i][0], pts[i][1], xc, yc);
  }
  const l = pts[pts.length - 1];
  ctx.lineTo(l[0], l[1]);
  if (close) ctx.closePath();
}

function blob(ctx: Ctx, x: number, y: number, rx: number, ry: number, v: number) {
  ctx.save();
  ctx.translate(x, y);
  ctx.scale(1, ry / rx);
  const grd = ctx.createRadialGradient(0, 0, 0, 0, 0, rx);
  grd.addColorStop(0, d(v));
  grd.addColorStop(1, d(0));
  ctx.fillStyle = grd;
  ctx.beginPath();
  ctx.arc(0, 0, rx, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

interface Geo {
  baseR: number;
  baseL: number;
  lungR: Pt[];
  lungL: Pt[];
  heart: { w: number; right: number; left: number; apex: Pt; glob: boolean };
}

function geometry(f: CXRFindings): Geo {
  const inf = f.inflation;
  const baseR = 742 + (inf - 1) * 150;
  const baseL = 768 + (inf - 1) * 150;
  const lungR: Pt[] = [[425, 205], [395, 160], [330, 150], [262, 185], [212, 260], [182, 370], [166, 500], [162, 640], [170, baseR + 30], [182, baseR + 62], [260, baseR - 10], [350, baseR - 40], [432, baseR - 20], [440, 560], [436, 300]];
  const lungL: Pt[] = [[478, 205], [508, 160], [575, 150], [643, 185], [692, 262], [722, 372], [738, 505], [742, 650], [734, baseL + 30], [720, baseL + 62], [640, baseL - 10], [550, baseL - 40], [468, baseL - 20], [466, 560], [470, 300]];
  const thorax = 590;
  const w = f.ctr * thorax;
  const glob = f.silhouette === "globular";
  const right = MID - (glob ? 0.47 : 0.34) * w;
  const left = MID + (glob ? 0.53 : 0.66) * w;
  return { baseR, baseL, lungR, lungL, heart: { w, right, left, apex: [left - 18, baseL - 22], glob } };
}

// ------------------------------------------------------------------ soft tissue (heavily blurred)
function softTissue(ctx: Ctx, g: Geo, f: CXRFindings) {
  // Body outline: neck, sloping shoulders, lateral chest wall; outside the body is air (no density).
  ctx.fillStyle = d(58);
  smooth(ctx, [[372, -20], [376, 40], [350, 92], [250, 112], [140, 128], [62, 160], [22, 230], [6, 420], [10, 700], [16, 1000], [20, 1120], [450, 1120], [880, 1120], [884, 1000], [890, 700], [894, 420], [878, 230], [838, 160], [760, 128], [650, 112], [550, 92], [524, 40], [528, -20]], true);
  ctx.fill();
  // tangential path through the lateral chest wall and axillary folds: denser toward the edges
  for (const s of [-1, 1]) {
    blob(ctx, MID + s * 440, 620, 150, 560, 34);
    blob(ctx, MID + s * 395, 250, 90, 140, 26); // axillary fold / pectoral muscle near the shoulder
    blob(ctx, MID + s * 400, 150, 120, 70, 22); // trapezius / shoulder soft tissue
  }
  blob(ctx, MID, 40, 90, 110, 26); // neck soft tissue
  // arms at the film edge (upper arm soft tissue)
  for (const s of [-1, 1]) {
    ctx.fillStyle = d(40);
    smooth(ctx, [[MID + s * 470, 170], [MID + s * 430, 210], [MID + s * 432, 600], [MID + s * 438, 1100]], false);
    ctx.lineTo(MID + s * 480, 1100);
    ctx.lineTo(MID + s * 480, 170);
    ctx.closePath();
    ctx.fill();
  }
  // pectoral and breast soft tissue over the lower zones
  blob(ctx, 270, 760, 170, 120, 14);
  blob(ctx, 630, 770, 170, 120, 14);
  void f;
}

/**
 * Upper abdomen below the domes (liver right, spleen and stomach left). Painted in its own, heavily
 * blurred layer: its outline is only sharp where aerated lung meets the diaphragm (the air mask),
 * not laterally over the chest wall.
 */
function abdomen(ctx: Ctx, g: Geo) {
  ctx.fillStyle = d(46);
  ctx.beginPath();
  ctx.moveTo(-20, g.baseR + 80);
  ctx.bezierCurveTo(110, g.baseR + 50, 200, g.baseR - 60, 315, g.baseR - 50);
  ctx.bezierCurveTo(400, g.baseR - 40, 435, g.baseR + 5, MID, g.baseR + 12);
  ctx.bezierCurveTo(470, g.baseL - 25, 520, g.baseL - 58, 610, g.baseL - 48);
  ctx.bezierCurveTo(705, g.baseL - 38, 775, g.baseL + 40, 920, g.baseL + 80);
  ctx.lineTo(920, 1100);
  ctx.lineTo(-20, 1100);
  ctx.closePath();
  ctx.fill();
  blob(ctx, 290, g.baseR + 120, 230, 150, 20); // liver
}

function heartPath(ctx: Ctx, g: Geo) {
  const h = g.heart;
  ctx.beginPath();
  if (h.glob) {
    ctx.moveTo(MID - 40, 468);
    ctx.bezierCurveTo(h.right - 34, 500, h.right - 44, 760, MID - 40, g.baseR + 20);
    ctx.bezierCurveTo(MID + 60, g.baseL + 26, h.left + 32, 780, h.left, 690);
    ctx.bezierCurveTo(h.left + 22, 560, MID + 80, 468, MID - 40, 468);
  } else {
    // right border: SVC then the convex right atrium; left border: knob, PA, LA appendage, LV, apex
    ctx.moveTo(MID - 30, 480);
    ctx.bezierCurveTo(h.right - 2, 515, h.right - 12, 640, h.right + 4, 700);
    ctx.bezierCurveTo(h.right + 14, g.baseR - 12, MID - 30, g.baseR + 10, MID + 30, g.baseR + 4);
    ctx.bezierCurveTo(h.apex[0] - 90, g.baseL + 6, h.apex[0] - 6, h.apex[1] + 22, h.apex[0], h.apex[1] - 10);
    ctx.bezierCurveTo(h.left + 12, 650, h.left - 36, 560, 552, 512);
    ctx.bezierCurveTo(540, 492, 500, 474, MID - 30, 480);
  }
  ctx.closePath();
}

function mediastinum(ctx: Ctx, g: Geo) {
  // mediastinum and heart (thick: denser centrally)
  const h = g.heart;
  ctx.fillStyle = d(52);
  smooth(ctx, [[418, 120], [410, 300], [404, 420], [h.right + 26, 505], [h.left - 44, 505], [548, 448], [552, 395], [560, 348], [532, 300], [494, 286], [488, 120]], true);
  ctx.fill();
  blob(ctx, 535, 336, 40, 34, 60); // aortic knob
  ctx.fillStyle = d(70);
  heartPath(ctx, g);
  ctx.fill();
  blob(ctx, (h.right + h.left) / 2, 640, h.w * 0.45, 120, 26);
  // descending aorta and paraspinal line
  ctx.strokeStyle = d(16);
  ctx.lineWidth = 36;
  ctx.beginPath();
  ctx.moveTo(514, 350);
  ctx.lineTo(500, 980);
  ctx.stroke();
  // hila
  blob(ctx, HILUM_R[0], HILUM_R[1], 46, 64, 44);
  blob(ctx, HILUM_L[0], HILUM_L[1], 42, 60, 44);
}

/** Air in the lungs removes density (destination-out on the accumulated soft tissue). */
function aboveDiaphragm(ctx: Ctx, g: Geo) {
  ctx.beginPath();
  ctx.moveTo(-20, -20);
  ctx.lineTo(920, -20);
  ctx.lineTo(920, g.baseL + 80);
  ctx.bezierCurveTo(775, g.baseL + 40, 705, g.baseL - 38, 610, g.baseL - 48);
  ctx.bezierCurveTo(520, g.baseL - 58, 470, g.baseL - 25, MID, g.baseR + 12);
  ctx.bezierCurveTo(435, g.baseR + 5, 400, g.baseR - 40, 315, g.baseR - 50);
  ctx.bezierCurveTo(200, g.baseR - 60, 110, g.baseR + 50, -20, g.baseR + 80);
  ctx.closePath();
}

/** Air in the lungs as an alpha mask (1 = full aeration), carved out where the heart and mediastinum sit. */
function lungAir(ctx: Ctx, g: Geo, r: () => number) {
  ctx.save();
  aboveDiaphragm(ctx, g);
  ctx.clip();
  for (const lung of [g.lungR, g.lungL]) {
    smooth(ctx, lung, true);
    const cx = lung === g.lungR ? 300 : 605;
    const grd = ctx.createRadialGradient(cx, 430, 30, cx, 470, 400);
    grd.addColorStop(0, "rgba(255,255,255,0.86)");
    grd.addColorStop(0.75, "rgba(255,255,255,0.9)");
    grd.addColorStop(1, "rgba(255,255,255,0.62)");
    ctx.fillStyle = grd;
    ctx.fill();
  }
  ctx.restore();
  // uneven aeration (texture)
  ctx.save();
  ctx.globalCompositeOperation = "destination-out";
  for (let i = 0; i < 320; i++) {
    const x = 170 + r() * 570;
    const y = 170 + r() * 600;
    const rad = 8 + r() * 26;
    const grd = ctx.createRadialGradient(x, y, 0, x, y, rad);
    grd.addColorStop(0, `rgba(0,0,0,${0.12 * r()})`);
    grd.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = grd;
    ctx.beginPath();
    ctx.arc(x, y, rad, 0, Math.PI * 2);
    ctx.fill();
  }
  // heart and mediastinum displace the lung
  const h = g.heart;
  ctx.fillStyle = "rgba(0,0,0,0.9)";
  heartPath(ctx, g);
  ctx.fill();
  ctx.fillStyle = "rgba(0,0,0,0.8)";
  smooth(ctx, [[418, 150], [410, 300], [404, 420], [h.right + 26, 505], [h.left - 44, 505], [548, 448], [552, 395], [560, 348], [532, 300], [494, 286], [488, 150]], true);
  ctx.fill();
  ctx.restore();
  // air columns: trachea, main bronchi, gastric bubble (add air)
  ctx.save();
  ctx.lineCap = "round";
  ctx.strokeStyle = "rgba(255,255,255,0.5)";
  ctx.lineWidth = 28;
  ctx.beginPath();
  ctx.moveTo(452, 20);
  ctx.quadraticCurveTo(456, 250, CARINA[0], CARINA[1]);
  ctx.stroke();
  ctx.lineWidth = 16;
  ctx.beginPath();
  ctx.moveTo(CARINA[0], CARINA[1]);
  ctx.quadraticCurveTo(428, 445, 398, 468);
  ctx.moveTo(CARINA[0], CARINA[1]);
  ctx.quadraticCurveTo(488, 448, 522, 482);
  ctx.stroke();
  ctx.fillStyle = "rgba(255,255,255,0.55)";
  ctx.beginPath();
  ctx.ellipse(612, g.baseL + 45, 54, 36, 0, 0, Math.PI * 2);
  ctx.fill();
  // splenic flexure / transverse colon gas, irregular and faint
  for (let i = 0; i < 7; i++) {
    const x = 540 + r() * 260;
    const y = g.baseL + 120 + r() * 140;
    ctx.fillStyle = `rgba(255,255,255,${0.06 + 0.12 * r()})`;
    ctx.beginPath();
    ctx.ellipse(x, y, 10 + r() * 18, 7 + r() * 10, r() * Math.PI, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();
}

function lungDisease(ctx: Ctx, g: Geo, f: CXRFindings, r: () => number) {
  const ed = f.oedema;
  for (const [lung, hil] of [[g.lungR, HILUM_R], [g.lungL, HILUM_L]] as const) {
    ctx.save();
    aboveDiaphragm(ctx, g);
    ctx.clip();
    smooth(ctx, lung, true);
    ctx.clip();
    if (ed > 0.5) blob(ctx, hil[0], hil[1] + 20, 120 + 45 * ed, 140 + 40 * ed, Math.min(55, 14 * ed));
    if (ed > 1.9) {
      const a = Math.min(52, 34 * (ed - 1.8));
      for (let i = 0; i < 90; i++) {
        const ang = r() * Math.PI * 2;
        const dist = Math.pow(r(), 0.85) * 200;
        const fall = Math.max(0, 1 - dist / 240);
        blob(ctx, hil[0] + Math.cos(ang) * dist * 1.05, hil[1] + 50 + Math.sin(ang) * dist * 0.95, 22 + r() * 40, 22 + r() * 40, a * fall);
      }
    }
    if (f.ards > 0.05) {
      // diffuse ground glass with a dependent gradient, then confluent patches
      const veil = ctx.createLinearGradient(0, 180, 0, 800);
      veil.addColorStop(0, d(Math.round(18 * f.ards)));
      veil.addColorStop(1, d(Math.round(40 * f.ards)));
      ctx.fillStyle = veil;
      ctx.fillRect(140, 160, 620, 680);
      const a = Math.min(34, 36 * f.ards);
      for (let i = 0; i < 260; i++) {
        const x = 160 + r() * 590;
        const y = 175 + Math.pow(r(), 0.7) * 640;
        const rad = 14 + r() * 30;
        blob(ctx, x, y, rad, rad * (0.7 + r() * 0.6), a * (0.3 + 0.7 * r()));
      }
    }
    ctx.restore();
  }
  // effusions: dependent density with a lateral meniscus plus a supine veil
  for (const [lung, eff, base, right] of [[g.lungR, f.effusion_right, g.baseR, true], [g.lungL, f.effusion_left, g.baseL, false]] as const) {
    if (eff < 0.08) continue;
    ctx.save();
    smooth(ctx, lung, true);
    ctx.clip();
    const top = base - 30 - eff * 300;
    const lat = right ? 150 : 755;
    const med = right ? 445 : 460;
    ctx.beginPath();
    ctx.moveTo(lat, top - 60 * eff);
    ctx.quadraticCurveTo((lat + med) / 2, top + 30, med, top + 40);
    ctx.lineTo(med, base + 80);
    ctx.lineTo(lat, base + 80);
    ctx.closePath();
    const grd = ctx.createLinearGradient(0, top - 50, 0, base + 30);
    grd.addColorStop(0, d(0));
    grd.addColorStop(0.3, d(Math.round(30 + 25 * eff)));
    grd.addColorStop(1, d(Math.round(55 + 15 * eff)));
    ctx.fillStyle = grd;
    ctx.fill();
    ctx.fillStyle = d(Math.round(16 * eff));
    ctx.fillRect(right ? 150 : 455, 180, 300, 720);
    ctx.restore();
  }
}

// ------------------------------------------------------------------ fine structures (lightly blurred)
function vessels(ctx: Ctx, g: Geo, f: CXRFindings, r: () => number) {
  const ceph = Math.min(1.4, f.oedema);
  const branch = (x: number, y: number, ang: number, len: number, wid: number, depth: number) => {
    if (depth <= 0 || len < 7) return;
    const x2 = x + Math.cos(ang) * len;
    const y2 = y + Math.sin(ang) * len;
    const upper = y2 < 440;
    const k = (upper ? 1 + 0.8 * ceph : 1 - 0.2 * Math.min(1, ceph)) * (0.45 + 0.55 * Math.min(1, depth / 5)); // fade toward the periphery
    ctx.strokeStyle = d(Math.round(Math.min(24, (5 + wid * 1.4) * k)));
    ctx.lineWidth = Math.max(1, wid * (upper ? 1 + 0.25 * ceph : 1));
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.quadraticCurveTo((x + x2) / 2 + (r() - 0.5) * 10, (y + y2) / 2 + (r() - 0.5) * 10, x2, y2);
    ctx.stroke();
    for (let i = 0; i < 2; i++) branch(x2, y2, ang + (r() - 0.5) * 0.95, len * (0.66 + r() * 0.16), wid * 0.7, depth - 1);
  };
  ctx.lineCap = "round";
  for (const [lung, hil, dir] of [[g.lungR, HILUM_R, -1], [g.lungL, HILUM_L, 1]] as const) {
    ctx.save();
    smooth(ctx, lung, true);
    ctx.clip();
    const angles = [-1.9, -1.45, -0.95, -0.45, 0.1, 0.55, 0.95, 1.3];
    for (const a of angles) {
      const ang = dir < 0 ? Math.PI - a : a;
      const ox = hil[0] + Math.cos(ang) * 26 + (r() - 0.5) * 10;
      const oy = hil[1] + Math.sin(ang) * 34 + (r() - 0.5) * 16;
      branch(ox, oy, ang + (r() - 0.5) * 0.25, 58 + r() * 22, 9, 6);
    }
    // Kerley B lines at the lateral bases
    if (f.oedema > 1.1) {
      ctx.strokeStyle = d(Math.round(Math.min(40, 18 * (f.oedema - 0.8))));
      ctx.lineWidth = 1.6;
      const lateral = dir < 0 ? 168 : 738;
      for (let i = 0; i < 10; i++) {
        const y = 520 + i * 21 + r() * 8;
        ctx.beginPath();
        ctx.moveTo(lateral - dir * 3, y);
        ctx.lineTo(lateral - dir * (20 + r() * 16), y + (r() - 0.5) * 2);
        ctx.stroke();
      }
    }
    ctx.restore();
  }
  // lung parenchyma: fine, faint reticulonodular texture (end-on vessels, interstitium)
  for (const lung of [g.lungR, g.lungL]) {
    ctx.save();
    smooth(ctx, lung, true);
    ctx.clip();
    const x0 = lung === g.lungR ? 160 : 460;
    for (let i = 0; i < 900; i++) {
      const x = x0 + r() * 290;
      const y = 160 + r() * 640;
      const rad = 1.5 + r() * 3.5;
      ctx.fillStyle = d(Math.round(3 + r() * 6));
      ctx.beginPath();
      ctx.arc(x, y, rad, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();
  }
  // main pulmonary arteries
  ctx.strokeStyle = d(26);
  ctx.lineWidth = 20;
  ctx.beginPath();
  ctx.moveTo(505, 465);
  ctx.quadraticCurveTo(470, 470, HILUM_R[0] + 10, HILUM_R[1]);
  ctx.stroke();
}

function rib(ctx: Ctx, pts: Pt[], width: number, v: number) {
  // cortical bone: brighter edges, lucent medulla
  ctx.lineCap = "round";
  ctx.strokeStyle = d(Math.round(v * 0.55));
  ctx.lineWidth = width;
  smooth(ctx, pts);
  ctx.stroke();
  ctx.strokeStyle = d(Math.round(v * 0.45));
  ctx.lineWidth = width * 0.22;
  ctx.save();
  ctx.translate(0, -width * 0.42);
  smooth(ctx, pts);
  ctx.stroke();
  ctx.translate(0, width * 0.84);
  smooth(ctx, pts);
  ctx.stroke();
  ctx.restore();
}

/** Breast shadows (female): soft upper margin, sharp convex lower-lateral margin over the lower zones. */
function breasts(ctx: Ctx, g: Geo) {
  for (const s of [-1, 1]) {
    const cx = MID + s * 205;
    const bottom = Math.max(g.baseR, g.baseL) + 10;
    ctx.save();
    ctx.beginPath();
    ctx.moveTo(cx - s * 175, bottom - 250);
    ctx.bezierCurveTo(cx - s * 60, bottom - 300, cx + s * 150, bottom - 260, cx + s * 205, bottom - 150);
    ctx.bezierCurveTo(cx + s * 235, bottom - 40, cx + s * 120, bottom + 45, cx - s * 20, bottom + 40);
    ctx.bezierCurveTo(cx - s * 130, bottom + 35, cx - s * 185, bottom - 10, cx - s * 175, bottom - 250);
    ctx.closePath();
    const grd = ctx.createLinearGradient(0, bottom - 290, 0, bottom + 40);
    grd.addColorStop(0, d(0));
    grd.addColorStop(0.45, d(12));
    grd.addColorStop(1, d(30));
    ctx.fillStyle = grd;
    ctx.fill();
    ctx.restore();
  }
}

function bones(ctx: Ctx, r: () => number) {
  // thoracic spine: vertebral bodies, endplates, pedicles (seen through the mediastinum)
  for (let i = 0; i < 16; i++) {
    const y = 120 + i * 57 + i * i * 0.6;
    const hgt = 40 + i * 1.2;
    ctx.fillStyle = d(9);
    ctx.fillRect(MID - 31, y, 62, hgt);
    ctx.fillStyle = d(7);
    ctx.fillRect(MID - 31, y, 62, 4);
    ctx.fillRect(MID - 31, y + hgt - 4, 62, 4);
    ctx.strokeStyle = d(11);
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.ellipse(MID - 25, y + hgt * 0.4, 6, 10, 0, 0, Math.PI * 2);
    ctx.ellipse(MID + 25, y + hgt * 0.4, 6, 10, 0, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = d(9);
    ctx.beginPath();
    ctx.ellipse(MID, y + hgt * 0.75, 7, 12, 0, 0, Math.PI * 2); // spinous process
    ctx.fill();
  }
  // posterior ribs: from the transverse process, up and out, then sweeping down laterally
  for (let i = 0; i < 10; i++) {
    const y = 140 + i * 58;
    const reach = 195 + Math.min(i, 6) * 17 - Math.max(0, i - 7) * 12;
    for (const s of [-1, 1]) {
      const x0 = MID + s * 30;
      const pts: Pt[] = [
        [x0, y + 6],
        [x0 + s * 60, y - 22],
        [x0 + s * (reach * 0.65), y - 18 + r() * 3],
        [x0 + s * reach, y + 22],
        [x0 + s * (reach + 12), y + 64],
      ];
      rib(ctx, pts, 21 - i * 0.4, 20);
      // anterior rib (costal cartilage is not seen): lateral, sloping down and medially
      const a: Pt[] = [
        [x0 + s * (reach + 22), y + 70],
        [x0 + s * (reach - 30), y + 140],
        [x0 + s * (reach - 110), y + 178],
        [x0 + s * (reach - 165), y + 190],
      ];
      rib(ctx, a, 15, 10);
    }
  }
  // clavicles (S-shaped)
  for (const s of [-1, 1]) {
    rib(ctx, [[MID + s * 36, 182], [MID + s * 100, 168], [MID + s * 190, 128], [MID + s * 270, 118], [MID + s * 330, 128]], 22, 50);
  }
  // scapulae, glenoid and humeral heads
  for (const s of [-1, 1]) {
    ctx.strokeStyle = d(16);
    ctx.lineWidth = 7;
    smooth(ctx, [[MID + s * 330, 150], [MID + s * 300, 260], [MID + s * 285, 400], [MID + s * 300, 520]]);
    ctx.stroke();
    rib(ctx, [[MID + s * 404, 210], [MID + s * 428, 420], [MID + s * 446, 640], [MID + s * 455, 800]], 58, 46); // humeral shaft
    blob(ctx, MID + s * 405, 185, 70, 76, 52);
    blob(ctx, MID + s * 368, 180, 22, 40, 30);
  }
}

// ------------------------------------------------------------------ devices (sharp, very dense)
function tube(ctx: Ctx, pts: Pt[], width: number, v = 120, wire = false) {
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.strokeStyle = d(Math.round(v * 0.35));
  ctx.lineWidth = width;
  smooth(ctx, pts);
  ctx.stroke();
  ctx.strokeStyle = d(Math.round(v * 0.5));
  ctx.lineWidth = Math.max(1.6, width * 0.16);
  for (const o of [-width * 0.42, width * 0.42]) {
    ctx.save();
    ctx.translate(o, 0);
    smooth(ctx, pts);
    ctx.stroke();
    ctx.restore();
  }
  if (wire) {
    ctx.save();
    ctx.setLineDash([2, 6]);
    ctx.strokeStyle = d(Math.round(v * 0.55));
    ctx.lineWidth = width * 0.9;
    smooth(ctx, pts);
    ctx.stroke();
    ctx.restore();
  }
}

function wireLine(ctx: Ctx, pts: Pt[], width = 3, v = 150) {
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.strokeStyle = d(v);
  ctx.lineWidth = width;
  smooth(ctx, pts);
  ctx.stroke();
}

function marker(ctx: Ctx, p: Pt, w = 10, h = 16, v = 200) {
  ctx.fillStyle = d(v);
  ctx.fillRect(p[0] - w / 2, p[1] - h / 2, w, h);
}

/** Points along a Catmull-Rom curve through `ctrl`, about every `step` px. */
function curvePts(ctrl: Pt[], step = 6): Pt[] {
  const out: Pt[] = [];
  for (let i = 0; i < ctrl.length - 1; i++) {
    const p0 = ctrl[Math.max(0, i - 1)];
    const p1 = ctrl[i];
    const p2 = ctrl[i + 1];
    const p3 = ctrl[Math.min(ctrl.length - 1, i + 2)];
    const n = Math.max(2, Math.round(Math.hypot(p2[0] - p1[0], p2[1] - p1[1]) / step));
    for (let j = 0; j < n; j++) {
      const t = j / n;
      const t2 = t * t;
      const t3 = t2 * t;
      const f = (a: number, b: number, c: number, e: number) => 0.5 * (2 * b + (-a + c) * t + (2 * a - 5 * b + 4 * c - e) * t2 + (-a + 3 * b - 3 * c + e) * t3);
      out.push([f(p0[0], p1[0], p2[0], p3[0]), f(p0[1], p1[1], p2[1], p3[1])]);
    }
  }
  out.push(ctrl[ctrl.length - 1]);
  return out;
}

/**
 * Large-bore chest drain (28-32 Fr): faint plastic body with two walls and the radiopaque stripe,
 * which is interrupted at the sentinel (most proximal) side hole a few cm from the tip. The path
 * runs from outside the film (entry) to the tip.
 */
function chestTube(ctx: Ctx, ctrl: Pt[]) {
  const pts = curvePts(ctrl);
  const nrm = pts.map((p, i) => {
    const a = pts[Math.max(0, i - 1)];
    const b = pts[Math.min(pts.length - 1, i + 1)];
    const l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    return [-(b[1] - a[1]) / l, (b[0] - a[0]) / l] as Pt;
  });
  const along: number[] = [0];
  for (let i = 1; i < pts.length; i++) along.push(along[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
  const total = along[along.length - 1];
  const poly = (off: number, from = 0, to = total) => {
    ctx.beginPath();
    let started = false;
    pts.forEach((p, i) => {
      if (along[i] < from || along[i] > to) return;
      const q: Pt = [p[0] + nrm[i][0] * off, p[1] + nrm[i][1] * off];
      if (!started) ctx.moveTo(q[0], q[1]);
      else ctx.lineTo(q[0], q[1]);
      started = true;
    });
    ctx.stroke();
  };
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.strokeStyle = d(34);
  ctx.lineWidth = 19;
  poly(0, 0, total - 2);
  ctx.strokeStyle = d(58);
  ctx.lineWidth = 2.4;
  poly(-9.5, 0, total - 3);
  poly(9.5, 0, total - 3);
  // radiopaque stripe with the sentinel-hole gap; side holes as short breaks near the tip
  ctx.strokeStyle = d(215);
  ctx.lineWidth = 3.8;
  ctx.lineCap = "butt";
  const sentinel = total - 118;
  poly(5, 0, sentinel);
  poly(5, sentinel + 22, total - 62);
  poly(5, total - 50, total - 30);
  poly(5, total - 18, total - 6);
  ctx.lineCap = "round";
}

function devices(ctx: Ctx, list: CXRDevice[], g: Geo) {
  const hg = g.heart;
  const AV: Pt = [480, 566];
  const lvMid: Pt = [MID + 0.3 * hg.w, 660];
  const apex: Pt = [hg.apex[0] - 30, hg.apex[1] - 40];
  const AO_ARCH: Pt[] = [[506, 1080], [501, 760], [508, 450], [520, 352], [490, 318], [455, 345], [447, 420], [462, 512]];
  const IJ_R: Pt[] = [[392, 0], [400, 150], [412, 262], [420, 330]];
  const IJ_L: Pt[] = [[512, 0], [500, 150], [482, 262], [442, 304], [424, 340]];
  const pc = (cm: number) => cm * 14;
  for (const dv of list) {
    switch (dv.kind) {
      case "ett":
        tube(ctx, [[452, 0], [453, 150], [453, CARINA[1] - pc(4)]], 17, 70);
        wireLine(ctx, [[459, 0], [459, 150], [459, CARINA[1] - pc(4) - 3]], 2.6, 150);
        break;
      case "pa_catheter_right":
      case "pa_catheter_left":
        wireLine(ctx, [...(dv.kind === "pa_catheter_right" ? IJ_R : IJ_L), [418, 470], [405, 575], [440, 640], [490, 625], [510, 555], [502, 494], [445, 472], [350, 486]], 3.4, 130);
        break;
      case "ecmo_drainage_fem": {
        const tip = Math.max(360, 740 - pc(dv.offset_cm ?? 0));
        tube(ctx, [[420, FILM_H], [419, 960], [412, 860], [407, tip]], 25, 110, true);
        for (let i = 1; i <= 4; i++) {
          ctx.save();
          ctx.globalCompositeOperation = "destination-out";
          ctx.fillStyle = "rgba(0,0,0,0.6)";
          ctx.fillRect(399, tip + i * 30, 13, 6);
          ctx.restore();
        }
        marker(ctx, [407, tip], 18, 8);
        break;
      }
      case "ecmo_drainage_ra":
        tube(ctx, [[440, FILM_H], [424, 880], [412, 760], [398, 640]], 25, 110, true);
        marker(ctx, [398, 640], 18, 8);
        break;
      case "ecmo_return_ij": {
        const tip = 518 + pc(dv.offset_cm ?? 0);
        tube(ctx, [...IJ_R, [421, tip]], 21, 110, true);
        marker(ctx, [421, tip], 14, 8);
        break;
      }
      case "ecmo_return_fem": {
        // left femoral venous return threaded up the IVC, tip in the right atrium
        const tip = Math.max(420, 600 - pc(dv.offset_cm ?? 0));
        tube(ctx, [[452, FILM_H], [440, 960], [424, 860], [414, 740], [410, tip]], 21, 110, true);
        marker(ctx, [410, tip], 14, 8);
        break;
      }
      case "ecmo_drainage_fem2":
        tube(ctx, [[452, FILM_H], [440, 960], [430, 900]], 21, 100, true);
        marker(ctx, [430, 900], 14, 8);
        break;
      case "ecmo_drainage_ij":
        tube(ctx, [...IJ_R, [421, 430]], 19, 105, true);
        marker(ctx, [421, 430], 12, 8);
        break;
      case "ecmo_dual_lumen": {
        const off = pc(dv.offset_cm ?? 0);
        tube(ctx, [...IJ_R, [420, 520], [416, 700], [418, 880 + off]], 23, 115, true);
        marker(ctx, [418, 880 + off], 14, 8);
        marker(ctx, [417, 640 + off], 20, 5);
        break;
      }
      case "ecmo_return_aorta":
        tube(ctx, [[320, 0], [396, 200], [448, 382]], 21, 110, true);
        marker(ctx, [448, 382], 12, 8);
        break;
      case "ecmo_return_axillary":
        tube(ctx, [[40, 205], [200, 236], [332, 272]], 16, 60);
        break;
      case "impella_cp":
      case "impella_55": {
        const pos = dv.position ?? "correct";
        const shift = pos === "too_deep" ? 72 : pos === "in_aorta" ? -98 : 0;
        const dx = lvMid[0] - AV[0];
        const dy = lvMid[1] - AV[1];
        const len = Math.hypot(dx, dy);
        const u: Pt = [dx / len, dy / len];
        const at = (s: number): Pt => [AV[0] + u[0] * s, AV[1] + u[1] * s];
        const inlet = at(52 + shift);
        const motor = at(-58 + shift);
        const route: Pt[] = dv.kind === "impella_55" ? [[20, 232], [220, 256], [382, 290], [447, 332], [447, 420], [462, 512]] : AO_ARCH;
        wireLine(ctx, [...route, motor], 5.5, 140);
        ctx.save();
        ctx.translate(motor[0], motor[1]);
        ctx.rotate(Math.atan2(u[1], u[0]));
        ctx.fillStyle = d(230);
        ctx.fillRect(-28, -8, 36, 16);
        ctx.restore();
        tube(ctx, [motor, inlet], 13, 140);
        if (dv.kind === "impella_cp") {
          ctx.strokeStyle = d(150);
          ctx.lineWidth = 3;
          ctx.beginPath();
          ctx.arc(inlet[0] + u[0] * 20, inlet[1] + u[1] * 20 + 8, 15, -Math.PI / 2, Math.PI * 1.45);
          ctx.stroke();
        }
        marker(ctx, inlet, 8, 7);
        break;
      }
      case "impella_rp": {
        const tip: Pt = dv.ok ? [520, 472] : [486, 600];
        wireLine(ctx, [[420, FILM_H], [416, 860], [410, 720], [446, 690], [500, 640], tip], 5.5, 140);
        tube(ctx, [[488, 624], tip], 12, 140);
        marker(ctx, tip, 8, 7);
        break;
      }
      case "iabp":
        tube(ctx, [[502, 700], [508, 402]], 11, 40);
        wireLine(ctx, [[506, FILM_H], [502, 700], [508, 400]], 3.5, 150);
        marker(ctx, [508, 396], 8, 12, 230);
        break;
      case "lvad": {
        const c: Pt = [apex[0] - 6, apex[1] - 4];
        blob(ctx, c[0], c[1], 46, 46, 120);
        ctx.fillStyle = d(170);
        ctx.beginPath();
        ctx.arc(c[0], c[1], 38, 0, Math.PI * 2);
        ctx.fill();
        ctx.save();
        ctx.globalCompositeOperation = "destination-out";
        ctx.strokeStyle = "rgba(0,0,0,0.5)";
        ctx.lineWidth = 4;
        ctx.beginPath();
        ctx.arc(c[0], c[1], 21, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
        ctx.fillStyle = d(120);
        ctx.fillRect(c[0] - 50, c[1] - 7, 16, 14);
        ctx.save();
        ctx.setLineDash([4, 4]);
        tube(ctx, [[c[0] - 12, c[1] - 34], [c[0] - 46, 560], [472, 468], [449, 420]], 15, 70);
        ctx.restore();
        wireLine(ctx, [[c[0] + 22, c[1] + 30], [c[0] + 58, 900], [c[0] + 30, FILM_H]], 6, 120);
        break;
      }
      case "rvad_dual_lumen":
        tube(ctx, [...IJ_R, [420, 520], [402, 610], [456, 690], [506, 630], [520, 520], [518, 478]], 21, 110, true);
        marker(ctx, [518, 478], 12, 8);
        marker(ctx, [404, 600], 20, 5);
        break;
      case "la_fa_transseptal": {
        // 21 Fr inflow from the right femoral vein up the IVC into the RA, then across the septum into the LA.
        const tip: Pt = dv.position === "ra" ? [416, 606] : dv.position === "partial_ra" ? [450, 584] : [492, 532];
        const path: Pt[] = dv.position === "ra" ? [[420, FILM_H], [416, 860], [410, 720], [412, 650], tip]
          : [[420, FILM_H], [416, 860], [410, 720], [418, 640], [440, 596], tip];
        tube(ctx, path, 15, 105, true);
        marker(ctx, tip, 9, 8);
        const back: Pt = path[path.length - 2];
        for (let i = 1; i <= 3; i++) {
          const f = 0.18 * i;
          ctx.fillStyle = d(40);
          ctx.beginPath();
          ctx.arc(tip[0] + (back[0] - tip[0]) * f, tip[1] + (back[1] - tip[1]) * f, 2.6, 0, Math.PI * 2);
          ctx.fill();
        }
        break;
      }
      case "temp_lvad": {
        const inflow: Pt = dv.tip.startsWith("left atrial") ? [472, 526] : apex;
        tube(ctx, [[300, FILM_H], [330, 900], [382, 722], inflow], 21, 100, true);
        tube(ctx, [[562, FILM_H], [542, 900], [472, 600], [452, 420]], 19, 100, true);
        break;
      }
      case "lv_vent_lv_apex":
        tube(ctx, [[apex[0] + 70, FILM_H], [apex[0] + 52, 940], [apex[0] + 18, apex[1] + 40], [apex[0] - 30, apex[1] - 28]], 17, 100, true);
        marker(ctx, [apex[0] - 30, apex[1] - 28], 10, 7);
        break;
      case "lv_vent_rspv_lv":
      case "lv_vent_la": {
        const toLv = dv.kind === "lv_vent_rspv_lv";
        const path: Pt[] = [[330, FILM_H], [352, 900], [392, 660], [428, 552], [472, 526]];
        const tip: Pt = toLv ? lvMid : [472, 526];
        tube(ctx, toLv ? [...path, tip] : path, 17, 100, true);
        marker(ctx, tip, 10, 7);
        break;
      }
      case "lv_vent_pa":
        tube(ctx, [[566, FILM_H], [560, 900], [544, 640], [520, 476]], 17, 100, true);
        marker(ctx, [520, 476], 10, 7);
        break;
      case "dialysis_catheter":
        tube(ctx, [...IJ_L, [420, 400], [418, 518]], 13, 120);
        marker(ctx, [418, 518], 10, 7);
        break;
      case "chest_tube_mediastinal":
        chestTube(ctx, [[500, FILM_H + 20], [494, 980], [486, 880], [480, 760], [478, 640], [480, 545], [486, 482]]);
        break;
      case "chest_tube_pericardial":
        chestTube(ctx, [[505, FILM_H + 20], [508, 975], [522, g.baseL + 6], [585, g.baseL - 14], [hg.apex[0] - 46, hg.apex[1] - 10]]);
        break;
      case "chest_tube_left_pleural":
      case "chest_tube_right_pleural": {
        const right = dv.kind === "chest_tube_right_pleural";
        const base = right ? g.baseR : g.baseL;
        const m = (pts: Pt[]): Pt[] => pts.map(([x, y]) => [right ? FILM_W - x : x, y]);
        if (dv.position === "lateral") chestTube(ctx, m([[FILM_W + 20, 690], [800, 684], [722, 648], [702, 560], [680, 425], [640, 305], [600, 240]]));
        else chestTube(ctx, m([[548, FILM_H + 20], [580, 985], [652, base + 14], [712, base - 40], [724, 620], [708, 460], [672, 330], [628, 252]]));
        break;
      }
      case "sternal_wires":
        for (let i = 0; i < 6; i++) {
          const y = 300 + i * 68;
          ctx.strokeStyle = d(220);
          ctx.lineWidth = 3.2;
          ctx.beginPath();
          ctx.ellipse(MID + 2, y, 13, 7, 0.1, 0, Math.PI * 2);
          ctx.stroke();
          ctx.beginPath();
          ctx.moveTo(MID + 12, y + 4);
          ctx.lineTo(MID + 22, y + 15);
          ctx.stroke();
        }
        break;
    }
  }
  // ECG electrodes (button + clip) and their leads
  for (const p of [[196, 176], [706, 176], [716, 940], [204, 956]] as Pt[]) {
    ctx.strokeStyle = d(110);
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.arc(p[0], p[1], 12, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = d(200);
    ctx.beginPath();
    ctx.arc(p[0], p[1], 4, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.strokeStyle = d(45);
  ctx.lineWidth = 2.5;
  smooth(ctx, [[196, 176], [150, 120], [90, 40], [60, 0]]);
  ctx.stroke();
  smooth(ctx, [[706, 176], [760, 110], [830, 40], [860, 0]]);
  ctx.stroke();
}

/**
 * Gaussian-ish blur of a film-sized float field: downsample by `down`, three box passes of radius
 * `sigma` (in downsampled pixels), bilinear upsample.
 */
function blurFloat(src: Float32Array, down: number, sigma: number): Float32Array {
  const W = Math.ceil(FILM_W / down);
  const H = Math.ceil(FILM_H / down);
  let a = new Float32Array(W * H);
  if (down === 1) a.set(src);
  else {
    const cnt = new Float32Array(W * H);
    for (let y = 0; y < FILM_H; y++) {
      const yy = Math.floor(y / down) * W;
      for (let x = 0; x < FILM_W; x++) {
        const k = yy + Math.floor(x / down);
        a[k] += src[y * FILM_W + x];
        cnt[k]++;
      }
    }
    for (let k = 0; k < a.length; k++) a[k] /= cnt[k];
  }
  const r = Math.max(1, Math.round(sigma));
  let b = new Float32Array(W * H);
  for (let pass = 0; pass < 3; pass++) {
    for (let y = 0; y < H; y++) {
      let acc = 0;
      const row = y * W;
      for (let x = -r; x <= r; x++) acc += a[row + Math.min(W - 1, Math.max(0, x))];
      for (let x = 0; x < W; x++) {
        b[row + x] = acc / (2 * r + 1);
        acc += a[row + Math.min(W - 1, x + r + 1)] - a[row + Math.max(0, x - r)];
      }
    }
    [a, b] = [b, a];
    for (let x = 0; x < W; x++) {
      let acc = 0;
      for (let y = -r; y <= r; y++) acc += a[Math.min(H - 1, Math.max(0, y)) * W + x];
      for (let y = 0; y < H; y++) {
        b[y * W + x] = acc / (2 * r + 1);
        acc += a[Math.min(H - 1, y + r + 1) * W + x] - a[Math.max(0, y - r) * W + x];
      }
    }
    [a, b] = [b, a];
  }
  if (down === 1) return a;
  const out = new Float32Array(FILM_W * FILM_H);
  for (let y = 0; y < FILM_H; y++) {
    const fy = Math.min(H - 1.001, Math.max(0, (y + 0.5) / down - 0.5));
    const y0 = Math.floor(fy);
    const ty = fy - y0;
    for (let x = 0; x < FILM_W; x++) {
      const fx = Math.min(W - 1.001, Math.max(0, (x + 0.5) / down - 0.5));
      const x0 = Math.floor(fx);
      const tx = fx - x0;
      const i = y0 * W + x0;
      out[y * FILM_W + x] = (a[i] * (1 - tx) + a[i + 1] * tx) * (1 - ty) + (a[i + W] * (1 - tx) + a[i + W + 1] * tx) * ty;
    }
  }
  return out;
}

/** Draw the whole film (900 x 1080). */
export function renderChestXray(ctx: CanvasRenderingContext2D, f: CXRFindings, seed: number, meta: { label: string }) {
  const r = rng(seed * 9973 + 17);
  const g = geometry(f);

  const [softC, soft] = layer();
  softTissue(soft, g, f);
  mediastinum(soft, g);
  const [abdC, abd] = layer();
  abdomen(abd, g);
  const [disC, dis] = layer();
  lungDisease(dis, g, f, r);

  const airC = document.createElement("canvas");
  airC.width = FILM_W;
  airC.height = FILM_H;
  lungAir(airC.getContext("2d")!, g, r);

  const [vesC, ves] = layer();
  vessels(ves, g, f, r);
  const [fineC, fine] = layer();
  bones(fine, r);
  const [breC, bre] = layer();
  if (f.sex === "F") breasts(bre, g);

  const [devC, dev] = layer();
  devices(dev, f.devices, g);

  const read = (src: HTMLCanvasElement, blur: number, transparent = false) => {
    const c = document.createElement("canvas");
    c.width = FILM_W;
    c.height = FILM_H;
    const x = c.getContext("2d")!;
    if (!transparent) {
      x.fillStyle = "#000";
      x.fillRect(0, 0, FILM_W, FILM_H);
    }
    x.filter = `blur(${blur}px)`;
    x.drawImage(src, 0, 0);
    return x.getImageData(0, 0, FILM_W, FILM_H).data;
  };
  const softBroad = read(softC, 10);
  const softEdge = read(softC, 2.5);
  const abdD = read(abdC, 22);
  const air = read(airC, 4, true);
  const disD = read(disC, 7);
  const fineD = read(fineC, 2);
  const vesD = read(vesC, 2.6);
  const breD = read(breC, 5);
  const devD = read(devC, 0.6);

  // ---- image formation, like a portable digital radiograph:
  // 1. primary transmission T = exp(-mu*x) from the summed density (Beer-Lambert);
  // 2. scatter (no grid on a portable): a broad, blurred fraction of the transmitted beam fogs the image
  //    and lowers contrast, most visibly over the dense mediastinum and abdomen;
  // 3. anode heel effect: slightly less exposure toward the top of the film;
  // 4. quantum mottle: Poisson-like noise, relatively larger where fewer photons arrive (dense areas);
  // 5. log transform and the detector's characteristic S-curve;
  // 6. multi-frequency processing (unsharp masking) that sharpens ribs, vessels and line edges.
  const N = FILM_W * FILM_H;
  const T = new Float32Array(N);
  for (let p = 0, i = 0; p < N; p++, i += 4) {
    const softD = 0.5 * softBroad[i] + 0.5 * softEdge[i] + abdD[i];
    const fluid = disD[i];
    const aer = (air[i + 3] / 255) * Math.max(0, 1 - fluid / 70); // fluid replaces air
    const dens = softD * (1 - 0.8 * aer) + 0.9 * fluid + (fineD[i] + vesD[i]) * (1 - Math.min(0.6, fluid / 90)) + breD[i] + devD[i];
    const heel = 1 - 0.12 * (1 - p / N); // anode side up
    T[p] = Math.exp(-dens / 46) * heel;
  }
  const scatter = blurFloat(T, 6, 9); // broad scatter kernel (downsampled blur)
  const nr = rng(seed + 991);
  const white = new Float32Array(N);
  for (let p = 0; p < N; p++) white[p] = nr() - 0.5;
  const mottle = blurFloat(white, 1, 1.1);
  const V = new Float32Array(N);
  for (let p = 0; p < N; p++) {
    const sig = T[p] + 0.28 * scatter[p] + 0.004;
    const noise = (mottle[p] * 2.2 + white[p] * 0.5) * 0.06 / Math.sqrt(sig + 0.02);
    const logE = Math.log(sig) + noise * 0.9;
    // characteristic curve: bright (white) where little reaches the detector
    V[p] = 1 / (1 + Math.exp((logE + 1.35) / 0.75));
  }
  const b1 = blurFloat(V, 1, 2.2);
  const b2 = blurFloat(V, 4, 6);
  const img = ctx.createImageData(FILM_W, FILM_H);
  const px = img.data;
  for (let p = 0, i = 0; p < N; p++, i += 4) {
    const v = V[p] + 0.9 * (V[p] - b1[p]) + 0.35 * (V[p] - b2[p]);
    const out = Math.max(0, Math.min(255, 255 * (0.03 + 0.95 * v)));
    px[i] = out;
    px[i + 1] = out;
    px[i + 2] = out;
    px[i + 3] = 255;
  }
  ctx.putImageData(img, 0, 0);
  // slight edge fall-off (collimation)
  const vig = ctx.createRadialGradient(MID, 520, 380, MID, 520, 820);
  vig.addColorStop(0, "rgba(0,0,0,0)");
  vig.addColorStop(1, "rgba(0,0,0,0.3)");
  ctx.fillStyle = vig;
  ctx.fillRect(0, 0, FILM_W, FILM_H);

  ctx.fillStyle = "rgba(255,255,255,0.9)";
  ctx.font = "bold 34px Arial, sans-serif";
  ctx.fillText("R", 40, 300);
  ctx.font = "bold 19px Arial, sans-serif";
  ctx.fillText("AP PORTABLE  SUPINE", FILM_W - 272, 48);
  ctx.font = "15px ui-monospace, monospace";
  ctx.fillStyle = "rgba(255,255,255,0.7)";
  ctx.fillText(meta.label, FILM_W - 272, 70);
}
