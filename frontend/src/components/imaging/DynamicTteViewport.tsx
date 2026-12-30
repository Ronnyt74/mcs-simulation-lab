"use client";

import { useEffect, useRef, useState } from "react";
import { PlaybackClock } from "@/lib/playback";
import type { TTEContext } from "@/lib/telemetry";
import { waveforms } from "@/lib/waveformBuffer";
import { useSimStore } from "@/store/useSimStore";
import { clamp, type P } from "./teeGeometry";
import { type Beat, buildScene, paintChestWall, paintHeart, paintLung, paintRibs, teichholzDiameter, TTE_VIEWS, type TteView } from "./tteScenes";
import { tissue, UltrasoundImager } from "./ultrasoundImager";
import { type DopplerCtx, flowNow } from "./doppler";
import { DopplerController, type DopplerKnobs, siteModes } from "./echoDoppler";
import EchoDopplerControls from "./EchoDopplerControls";

/**
 * Live synthetic transthoracic echo. Every frame is built from the engine's instantaneous chamber
 * volumes and valve flows at the shared playback position (nothing is a recorded loop), painted as
 * tissue properties and passed through a simulated scanner (ultrasoundImager.ts): speckle, acoustic
 * shadows behind ribs and devices, lung curtain and reverberation, depth-dependent resolution,
 * near-field clutter, log compression.
 *
 * The bedside window is part of the case: the backend reports how good each window is now (ventilation
 * and PEEP, sternotomy dressings and drains, habitus) and any pericardial collection; poor windows show
 * lung sliding in with each breath and a hazy near field, usually leaving the subcostal views best.
 */

const HALF_ANGLE_DEG = 42;

export default function DynamicTteViewport({ roomId }: { roomId: string }) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [view, setView] = useState<TteView>("plax");
  const [depth, setDepth] = useState<number>(16);
  const [gain, setGain] = useState(0);
  const [labels, setLabels] = useState(true);
  const [ctx, setCtx] = useState<TTEContext | null>(null);
  const [ivcRange, setIvcRange] = useState<[number, number] | null>(null);
  const [knobs, setKnobs] = useState<DopplerKnobs>({ mode: "2d", siteId: null, scale: 1, baseline: 0, measure: true, sound: false });
  const [siteList, setSiteList] = useState<{ id: string; label: string }[]>([]);
  const setK = (k: Partial<DopplerKnobs>) => setKnobs((o) => ({ ...o, ...k }));
  const live = useRef({ view, depth, gain, labels, ctx, autoDepth: true, knobs });
  live.current = { ...live.current, view, depth, gain, labels, ctx, knobs };

  // acoustic windows and pericardial collection (slow-changing): poll
  useEffect(() => {
    let alive = true;
    const load = () =>
      fetch(`/api/rooms/${encodeURIComponent(roomId)}/echo-context`)
        .then((r) => (r.ok ? r.json() : null))
        .then((j) => alive && j && setCtx(j as TTEContext))
        .catch(() => {});
    load();
    const id = setInterval(load, 3000);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [roomId]);

  const pickView = (v: TteView) => {
    live.current.autoDepth = true;
    setK({ siteId: null, scale: 1, baseline: 0 });
    setDepth(TTE_VIEWS.find((x) => x.id === v)!.depth);
    setView(v);
  };

  useEffect(() => {
    const wrap = wrapRef.current!;
    const canvas = canvasRef.current!;
    const c2 = canvas.getContext("2d")!;
    const imager = new UltrasoundImager(HALF_ANGLE_DEG, 600);
    const dop = new DopplerController(imager);
    let siteKey = "";
    const clock = new PlaybackClock();
    const valveState: Record<string, number> = {};
    const ivcHist: number[] = [];
    let w = 0;
    let h = 0;
    let raf = 0;
    let last = performance.now();
    let lastIvcPush = 0;

    const resize = () => {
      const r = wrap.getBoundingClientRect();
      const dpr = window.devicePixelRatio || 1;
      w = r.width;
      h = r.height;
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      c2.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    const sample = (ch: Parameters<typeof waveforms.at>[0], idx: number, fb: number) => {
      const v = waveforms.at(ch, idx);
      return Number.isNaN(v) ? fb : v;
    };
    const recent = (ch: Parameters<typeof waveforms.at>[0], idx: number, sec: number): [number, number] => {
      let lo = Infinity;
      let hi = -Infinity;
      const n = Math.round(waveforms.sampleRate * sec);
      for (let i = 0; i < n; i += 2) {
        const v = waveforms.at(ch, idx - i);
        if (Number.isNaN(v)) continue;
        if (v < lo) lo = v;
        if (v > hi) hi = v;
      }
      return [lo, hi];
    };
    const valve = (key: string, flow: number, full: number, dt: number) => {
      // the aortic cusps separate in proportion to what crosses them: a trickle barely opens the valve
      const target = flow > 1 ? Math.min(1, key === "av" ? 0.15 + flow / 330 : 0.4 + flow / full) : 0;
      const cur = valveState[key] ?? 0;
      const tau = target > cur ? 0.02 : 0.035;
      valveState[key] = cur + (target - cur) * Math.min(1, dt / tau);
      return valveState[key];
    };

    const frame = (now: number) => {
      raf = requestAnimationFrame(frame);
      if (w === 0) return;
      const dt = Math.min(0.1, (now - last) / 1000);
      last = now;
      c2.fillStyle = "#000";
      c2.fillRect(0, 0, w, h);
      const pos = clock.advance(now);
      if (!pos) {
        c2.fillStyle = "rgba(255,255,255,0.4)";
        c2.font = "13px ui-sans-serif, system-ui";
        c2.fillText("Waiting for telemetry…", 16, 24);
        return;
      }
      const L = live.current;
      const idx = Math.floor(pos.index);
      const st = useSimStore.getState().readouts;
      const imp = st?.impella ?? null;
      const hm3 = st?.heartmate3 ?? null;
      const hemo = st?.hemodynamics ?? null;
      const lvv = sample("lvv", idx, 120);
      const rvv = sample("rvv", idx, 110);
      const lvp = sample("lvp", idx, 10);
      const rvp = sample("rvp", idx, 5);
      const [, lvMax0] = recent("lvv", idx, 1.6);
      const [, rvMax0] = recent("rvv", idx, 1.6);
      const lvMax = Math.max(lvv, lvMax0);
      const rvMax = Math.max(rvv, rvMax0);
      const suction = !!imp?.suction || !!st?.alarms?.some((a) => a.code === "hm3.suction");
      let bow = clamp((rvp - lvp) / 12, -0.5, 1);
      if (suction) bow = Math.max(bow, 0.9);
      const t = idx / waveforms.sampleRate;
      const cx: DopplerCtx = {
        hr: st?.vitals?.heart_rate ?? 75,
        lvEdv: lvMax,
        rvEdv: rvMax,
        rvDilation: clamp((rvMax - 150) / 110, 0, 1),
        lvDevice: imp ? "impella" : hm3 ? "lvad" : null,
        f0: 1.8,
      };
      let resp: number;
      if (L.ctx?.intubated ?? st?.ventilator?.intubated) {
        const paw = sample("paw", idx, NaN);
        const [lo, hi] = recent("paw", idx, 8);
        resp = Number.isFinite(paw) && hi - lo > 2 ? clamp((paw - lo) / (hi - lo), 0, 1) : 0.5 - 0.5 * Math.cos((2 * Math.PI * t) / 4);
      } else resp = 0.5 - 0.5 * Math.cos((2 * Math.PI * t) / 4.2);
      const b: Beat = {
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
        resp,
        bvol: sample("bvol", idx, 0),
        t,
        dt,
        fl: L.knobs.mode === "color" ? flowNow(idx, cx) : undefined,
        vsdSeverity: hemo?.vsd_severity ?? 0,
      };
      const ventFlow = (imp?.flow_lpm ?? 0) + (hm3?.flow_lpm ?? 0) + (st?.ecmo?.surgical_vent?.flow_lpm ?? 0);
      const smoke = ventFlow < 1.0 ? (hemo?.lv_smoke ?? (hemo?.lv_stasis ? 0.8 : 0)) : 0;
      const scene = buildScene(L.view, { b, st, ctx: L.ctx, smoke });
      // first frames of a view: fit the depth to the heart (the sonographer's first knob)
      let depthCm = L.depth;
      if (L.autoDepth) {
        const want = clamp(Math.ceil(scene.extent + 0.5), 10, 24);
        if (want > depthCm) {
          depthCm = want;
          setDepth(want);
        }
        L.autoDepth = false;
      }
      const q = L.ctx?.[scene.window]?.quality ?? 0.88;

      // ---- acoustic property map
      const g = imager.begin(depthCm);
      g.fillStyle = tissue(0.1);
      g.fillRect(-40, 0, 80, 40);
      let wallBottom = 1.6;
      if (scene.chestWall) wallBottom = paintChestWall(g, L.ctx);
      scene.pre?.(g);
      g.save();
      if (scene.xf) {
        g.translate(scene.xf.tx, scene.xf.ty);
        g.rotate(scene.xf.rot);
      }
      paintHeart(g, scene, L.ctx);
      scene.post?.(g);
      g.restore();
      if (scene.ribs) paintRibs(g, wallBottom, q);
      const half = (HALF_ANGLE_DEG * Math.PI) / 180;
      const intub = !!L.ctx?.intubated;
      const cover = clamp((0.86 - q) / 0.75, 0, 0.62) * (1 + (intub ? 0.6 : 0.3) * (resp - 0.5));
      paintLung(g, scene.lungSide, cover, wallBottom + 0.2, half, depthCm, t);
      // ---- Doppler: sites (sent to the controls when they change), colour-flow velocity map
      const sites = scene.sites ?? [];
      const avail = siteModes(sites, L.knobs.mode);
      const sk = avail.map((x) => x.id + ":" + x.label).join("|");
      if (sk !== siteKey) {
        siteKey = sk;
        setSiteList(avail.map((x) => ({ id: x.id, label: x.label })));
      }
      const xfP = (p: P): P => {
        if (!scene.xf) return p;
        const cr = Math.cos(scene.xf.rot);
        const sr = Math.sin(scene.xf.rot);
        return { x: p.x * cr - p.y * sr + scene.xf.tx, y: p.x * sr + p.y * cr + scene.xf.ty };
      };
      const MW = imager.map.width;
      const df = {
        idx,
        knobs: L.knobs,
        sites,
        jets: scene.jets ?? [],
        toMap: (p: P): [number, number] => {
          const s2 = xfP(p);
          return [MW / 2 + s2.x * imager.pxPerCm, s2.y * imager.pxPerCm];
        },
        unitPx: imager.pxPerCm,
        depthCm,
        cx,
        colorNyquist: 62,
        boxDeg: 15,
        boxCm: 4.2,
      };
      const color = dop.prepare(df);
      const out = imager.render({ gainDb: L.gain, dynamicRangeDb: 56, haze: clamp((0.9 - q) * 1.4, 0, 1), time: t, color });
      dop.advance(df, L.gain, now);

      // ---- display
      const split = L.knobs.mode === "pw" || L.knobs.mode === "cw" || L.knobs.mode === "tdi" || L.knobs.mode === "mmode";
      const ecgBand = split ? 4 : 34;
      const imgH = split ? h * 0.44 : h;
      const k = Math.min(w / (2 * depthCm * Math.sin(half)), (imgH - ecgBand - 10) / depthCm);
      const dw = 2 * depthCm * Math.sin(half) * k;
      const dh = depthCm * k;
      const ox = (w - dw) / 2;
      const oy = 6;
      c2.imageSmoothingEnabled = true;
      c2.drawImage(out, ox, oy, dw, dh);
      const S = (p: P): [number, number] => {
        let x = p.x;
        let y = p.y;
        if (scene.xf) {
          const cr = Math.cos(scene.xf.rot);
          const sr = Math.sin(scene.xf.rot);
          [x, y] = [x * cr - y * sr + scene.xf.tx, x * sr + y * cr + scene.xf.ty];
        }
        return [ox + dw / 2 + x * k, oy + y * k];
      };
      // depth scale (cm) on the right edge of the sector, orientation marker top right
      c2.fillStyle = "rgba(255,255,255,0.5)";
      c2.font = "10px ui-monospace, monospace";
      const ax = ox + dw / 2;
      for (let cm = 1; cm <= depthCm; cm++) {
        const y = oy + cm * k;
        const x = ax + Math.sin(half) * cm * k + 6;
        c2.fillRect(x, y, cm % 5 === 0 ? 7 : 4, 1);
        if (cm % 5 === 0) c2.fillText(String(cm), x + 9, y + 3);
      }
      c2.fillStyle = "#38bdf8";
      c2.beginPath();
      c2.arc(ax + 0.11 * dw, oy + 6, 3.2, 0, Math.PI * 2);
      c2.fill();
      // focus marker
      c2.fillStyle = "rgba(255,255,255,0.55)";
      c2.beginPath();
      const fy = oy + depthCm * 0.45 * k;
      c2.moveTo(w - 14, fy);
      c2.lineTo(w - 8, fy - 4);
      c2.lineTo(w - 8, fy + 4);
      c2.fill();
      c2.font = "bold 11px ui-monospace, monospace";
      c2.fillStyle = "rgba(255,255,255,0.6)";
      const vinfo = TTE_VIEWS.find((x) => x.id === L.view)!;
      c2.fillText(`TTE ${vinfo.short}`, 10, 18);
      c2.font = "10px ui-monospace, monospace";
      c2.fillStyle = "rgba(255,255,255,0.45)";
      c2.fillText(`D ${depthCm} cm  G ${L.gain >= 0 ? "+" : ""}${L.gain} dB  DR 56`, 10, 32);
      c2.fillText("2.5 MHz  FR 48 Hz", 10, 44);
      // the size is written out too, because the depth setting changes how large the LV looks
      if (L.knobs.mode === "2d" && L.view !== "ivc" && L.view !== "psax_av") c2.fillText(`LVIDd ${teichholzDiameter(lvMax).toFixed(1)} cm`, 10, 58);
      if (L.labels) {
        c2.font = "bold 12px ui-sans-serif, system-ui";
        c2.fillStyle = "rgba(255,255,255,0.7)";
        for (const [tx, p] of scene.labels) {
          const [x, y] = S(p);
          c2.fillText(tx, x - 9, y + 4);
        }
      }
      c2.font = "bold 10px ui-sans-serif, system-ui";
      for (const [tx, p, color] of scene.notes) {
        const [x, y] = S(p);
        c2.fillStyle = color ?? "rgba(255,255,255,0.78)";
        c2.fillText(tx, x, y);
      }
      if (scene.measure != null) {
        if (now - lastIvcPush > 100) {
          ivcHist.push(scene.measure);
          if (ivcHist.length > 80) ivcHist.shift();
          lastIvcPush = now;
          if (ivcHist.length % 10 === 0) setIvcRange([Math.min(...ivcHist), Math.max(...ivcHist)]);
        }
      } else if (ivcHist.length) ivcHist.length = 0;
      dop.drawOverlay(c2, (th, r) => [ax + Math.sin(th) * r * depthCm * k, oy + Math.cos(th) * r * depthCm * k], 10, 56);
      if (split) {
        dop.drawStrip(c2, { x: 6, y: imgH + 2, w: w - 12, h: h - imgH - 6 }, idx);
        return;
      }
      // ECG strip
      const ecgY = h - 16;
      c2.strokeStyle = "#22ff55";
      c2.lineWidth = 1.2;
      c2.beginPath();
      const span = Math.round(waveforms.sampleRate * 3);
      for (let i = 0; i <= span; i++) {
        const e = waveforms.at("ecg", idx - span + i);
        const x = 12 + (i / span) * (w - 24);
        const y = ecgY - (Number.isNaN(e) ? 0 : e) * 12;
        if (i === 0) c2.moveTo(x, y);
        else c2.lineTo(x, y);
      }
      c2.stroke();
    };

    const ro = new ResizeObserver(resize);
    ro.observe(wrap);
    resize();
    raf = requestAnimationFrame(frame);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      dop.dispose();
    };
  }, []);

  const hr = useSimStore((s) => s.readouts?.vitals?.heart_rate);
  const vinfo = TTE_VIEWS.find((x) => x.id === view)!;
  const win = ctx?.[vinfo.window];
  const winColor = !win ? "text-white/50" : win.grade === "good" ? "text-emerald-300" : win.grade === "limited" ? "text-amber-300" : "text-red-300";
  return (
    <section className="overflow-hidden rounded-lg border border-white/20 bg-black text-white">
      <header className="flex flex-col gap-1.5 border-b border-white/10 px-3 py-2">
        <div className="flex items-center justify-between gap-2">
          <span className="text-sm font-bold tracking-wide">TTE · {vinfo.long}</span>
          <span className="font-mono text-xs text-white/50">HR {hr != null ? Math.round(hr) : "--"}</span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          {TTE_VIEWS.map((v) => (
            <button
              key={v.id}
              onClick={() => pickView(v.id)}
              className={`rounded px-2 py-1 font-semibold whitespace-nowrap ${view === v.id ? "bg-sky-500 text-black" : "bg-white/10 hover:bg-white/20"}`}
            >
              {v.short}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-3 text-xs text-white/70">
          <span className="flex items-center gap-1">
            Depth
            <button aria-label="Less depth" onClick={() => setDepth((d) => Math.max(8, d - 1))} className="rounded bg-white/10 px-1.5 hover:bg-white/20">
              −
            </button>
            <span className="w-10 text-center font-mono">{depth} cm</span>
            <button aria-label="More depth" onClick={() => setDepth((d) => Math.min(26, d + 1))} className="rounded bg-white/10 px-1.5 hover:bg-white/20">
              +
            </button>
          </span>
          <label className="flex items-center gap-1">
            Gain
            <input type="range" min={-15} max={15} step={1} value={gain} onChange={(e) => setGain(Number(e.target.value))} className="w-24 accent-sky-400" />
          </label>
          <label className="flex items-center gap-1">
            <input type="checkbox" checked={labels} onChange={(e) => setLabels(e.target.checked)} className="accent-sky-400" />
            Labels
          </label>
          <span className={`ml-auto ${winColor}`} title={win?.reasons.join("; ") || undefined}>
            {vinfo.window} window: {win?.grade ?? "…"}
            {win && win.reasons.length > 0 ? ` (${win.reasons[0]})` : ""}
          </span>
        </div>
        <EchoDopplerControls knobs={knobs} set={setK} sites={siteList} />
        {view === "ivc" && ivcRange && (
          <div className="text-xs text-amber-200/90">
            IVC {ivcRange[1].toFixed(1)} cm max, {ivcRange[0].toFixed(1)} cm min · {ctx?.intubated ? "distensibility" : "collapse"}{" "}
            {Math.round(((ivcRange[1] - ivcRange[0]) / (ctx?.intubated ? ivcRange[0] : ivcRange[1])) * 100)}%{ctx?.intubated ? " (positive-pressure ventilation)" : ""}
          </div>
        )}
      </header>
      <div ref={wrapRef} className={`relative w-full ${knobs.mode === "2d" || knobs.mode === "color" ? "h-[470px]" : "h-[620px]"}`}>
        <canvas ref={canvasRef} className="absolute inset-0 h-full w-full" />
        <span className="pointer-events-none absolute right-2 bottom-1 text-[10px] text-white/35">Synthetic echo from the live model · not a measurement tool</span>
      </div>
    </section>
  );
}
