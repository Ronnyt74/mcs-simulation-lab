"use client";

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useShallow } from "zustand/react/shallow";
import { useSimStore } from "@/store/useSimStore";
import type { CannulaOut, ECMOCircuitMap, ECMOStatus } from "@/lib/telemetry";

/**
 * Unified ECMO patient & circuit schematic. Left pane: anatomical map with the cannulae at their sites
 * (size, tip, flow badges), vessels coloured by oxygen saturation, the aortic mixing zone on femoral VA
 * and recirculation arrows on VV. Right pane: a pictorial circuit drawing (tubing loop, centrifugal pump,
 * oxygenator with sweep gas and heater-exchanger, pressure and sampling ports, bridge, clamps, flow probe)
 * with live values and pre/post blood colour, or the same circuit as a list of values. Cannula tips, the DPC, the drainage line, the pump and
 * the oxygenator open bedside actions. Docked under the ECMO console; "Expand" goes full screen.
 * Generic naming only (no manufacturer names).
 */

type Pt = [number, number];
type PopKind = "venous" | "pump" | "oxygenator" | "dpc" | "tip-venous" | "tip-return";
interface Pop {
  kind: PopKind;
  x: number;
  y: number;
}

// ------------------------------------------------------------------ colour and geometry helpers
const DEOXY = [0x7f, 0x1d, 0x1d];
const OXY = [0xef, 0x44, 0x44];
/** SO2 0.55 (or lower) -> #7f1d1d, 1.0 -> #ef4444. */
export function so2Color(so2: number | null | undefined): string {
  // Quadratic so that a mixed-venous 65-80% reads clearly darker than arterial 95-100%.
  const t = Math.max(0, Math.min(1, ((so2 ?? 0.7) - 0.55) / 0.45)) ** 2;
  const c = DEOXY.map((d, i) => Math.round(d + (OXY[i] - d) * t));
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}

const pct = (x: number | null | undefined) => (x == null ? "--" : `${Math.round(x * 100)}%`);
const fmt = (x: number | null | undefined, d = 0) => (x == null ? "--" : x.toFixed(d));

function lengths(pts: Pt[]): number[] {
  const out = [0];
  for (let i = 1; i < pts.length; i++) out.push(out[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
  return out;
}

/** Point at fraction t (0..1) of the polyline's length. */
function pointAt(pts: Pt[], t: number): Pt {
  const L = lengths(pts);
  const target = Math.max(0, Math.min(1, t)) * L[L.length - 1];
  for (let i = 1; i < pts.length; i++) {
    if (L[i] >= target) {
      const f = (target - L[i - 1]) / Math.max(L[i] - L[i - 1], 1e-6);
      return [pts[i - 1][0] + f * (pts[i][0] - pts[i - 1][0]), pts[i - 1][1] + f * (pts[i][1] - pts[i - 1][1])];
    }
  }
  return pts[pts.length - 1];
}

/** Sub-polyline from t0 to t1. */
function slice(pts: Pt[], t0: number, t1: number): Pt[] {
  const L = lengths(pts);
  const total = L[L.length - 1];
  const out: Pt[] = [pointAt(pts, t0)];
  for (let i = 1; i < pts.length - 1; i++) {
    const ti = L[i] / total;
    if (ti > t0 && ti < t1) out.push(pts[i]);
  }
  out.push(pointAt(pts, t1));
  return out;
}

const d = (pts: Pt[]) => pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(" ");

// ------------------------------------------------------------------ anatomy (viewer faces the patient: patient right = viewer left)
const AORTA: Pt[] = [
  [166, 168], [161, 140], [166, 120], [182, 116], [194, 128], [192, 165], [186, 225], [178, 280], [166, 306],
];
const R_ILIAC_ART: Pt[] = [[166, 306], [146, 336], [140, 380], [138, 480]];
const L_ILIAC_ART: Pt[] = [[166, 306], [186, 336], [192, 380], [196, 480]];
const IVC: Pt[] = [[147, 178], [150, 225], [154, 290], [134, 336], [124, 380], [122, 480]]; // RA -> right femoral vein
const SVC_RIJ: Pt[] = [[147, 172], [145, 125], [141, 84]]; // RA -> right internal jugular
const BRANCHES: Pt[][] = [
  [[166, 120], [150, 104], [118, 110], [86, 140]], // innominate -> right subclavian / arm
  [[150, 104], [146, 82]], // right carotid
  [[176, 116], [176, 82]], // left carotid
  [[190, 122], [208, 108], [236, 140]], // left subclavian / arm
];
// Cannula routes, from the skin (t = 0) to deep (t = 1).
const ROUTE_FEM_VEIN: Pt[] = [...IVC].reverse() as Pt[];
const ROUTE_RIJ: Pt[] = [...SVC_RIJ].reverse() as Pt[];
const ROUTE_RIJ_DUAL: Pt[] = [[141, 84], [145, 125], [147, 172], [150, 225]];
const ROUTE_L_FEM_ART: Pt[] = [[196, 440], [192, 380], [186, 336], [166, 306], [176, 280]];
const ROUTE_R_AXILLARY: Pt[] = [[92, 134], [118, 110], [150, 104], [162, 112]];
const ROUTE_AORTA_CENTRAL: Pt[] = [[214, 150], [186, 144], [163, 140]];
const ROUTE_RA_CENTRAL: Pt[] = [[112, 196], [134, 186], [148, 176]];
const CM_T = 0.014; // fraction of a route per cm of advance / pull-back

interface Route {
  pts: Pt[];
  tip: number; // intended tip position (fraction of route)
}

function drainageRoute(c: ECMOCircuitMap["cannulae"]): Route {
  const site = c.drainage.site.toLowerCase();
  if (c.configuration === "VV_Dual_Lumen") return { pts: ROUTE_RIJ_DUAL, tip: 0.93 };
  if (site.includes("atrium")) return { pts: ROUTE_RA_CENTRAL, tip: 1 };
  if (site.includes("jugular")) return { pts: ROUTE_RIJ, tip: 0.9 };
  const tip = c.drainage.tip.toLowerCase().includes("intrahepatic") ? 0.8 : 0.96;
  return { pts: ROUTE_FEM_VEIN, tip };
}

function returnRoute(c: ECMOCircuitMap["cannulae"]): Route | null {
  const site = c.ret.site.toLowerCase();
  if (c.configuration === "VV_Dual_Lumen") return null;
  if (site.includes("axillary")) return { pts: ROUTE_R_AXILLARY, tip: 0.8 };
  if (site.includes("aorta")) return { pts: ROUTE_AORTA_CENTRAL, tip: 0.95 };
  if (site.includes("jugular")) return { pts: ROUTE_RIJ, tip: 0.85 };
  if (site.includes("femoral vein")) return { pts: ROUTE_FEM_VEIN, tip: 0.8 };
  return { pts: ROUTE_L_FEM_ART, tip: 0.86 };
}

const tipT = (r: Route, cannula: CannulaOut) => Math.max(0.15, Math.min(1, r.tip + cannula.depth_offset_cm * CM_T));

// ------------------------------------------------------------------ small SVG pieces
function Badge({ x, y, lines, anchor = "start", tone = "#e4e4e7", onClick }: { x: number; y: number; lines: string[]; anchor?: "start" | "end"; tone?: string; onClick?: (e: React.MouseEvent) => void }) {
  const w = Math.max(...lines.map((l) => l.length)) * 5.25 + 10;
  const h = lines.length * 10 + 5;
  const x0 = anchor === "start" ? x : x - w;
  return (
    <g onClick={onClick} className={onClick ? "cursor-pointer" : undefined}>
      <rect x={x0} y={y} width={w} height={h} rx={4} fill="#09090b" fillOpacity={0.85} stroke={tone} strokeOpacity={0.6} />
      {lines.map((l, i) => (
        <text key={i} x={x0 + 5} y={y + 11 + i * 10} fontSize={8.5} fill={i === 0 ? tone : "#d4d4d8"} fontFamily="ui-monospace, monospace">
          {l}
        </text>
      ))}
    </g>
  );
}

function CannulaPath({ route, t, color, width, onTip, label }: { route: Route; t: number; color: string; width: number; onTip?: (e: React.MouseEvent) => void; label: string }) {
  const pts = slice(route.pts, 0, t);
  const tip = pointAt(route.pts, t);
  return (
    <g>
      <path d={d(pts)} stroke="#d4d4d8" strokeWidth={width + 2.5} fill="none" strokeLinecap="round" opacity={0.85} />
      <path d={d(pts)} stroke={color} strokeWidth={width} fill="none" strokeLinecap="round" />
      <circle
        cx={tip[0]}
        cy={tip[1]}
        r={6}
        fill={color}
        stroke="#fafafa"
        strokeWidth={1.5}
        className={onTip ? "cursor-pointer" : undefined}
        onClick={onTip}
        role={onTip ? "button" : undefined}
        aria-label={label}
      />
    </g>
  );
}

// ------------------------------------------------------------------ left pane: anatomy
function AnatomyPane({ ecmo, map, onPop }: { ecmo: ECMOStatus; map: ECMOCircuitMap; onPop: (k: PopKind, e: React.MouseEvent) => void }) {
  const c = map.cannulae;
  const n = map.nodes;
  const venousColor = so2Color(n.venous_so2 ?? map.mixed_venous_so2);
  const returnColor = so2Color(n.return_so2 ?? n.post_so2);
  const upper = so2Color(map.upper_body_so2);
  const lower = so2Color(map.lower_body_so2);
  const mix = map.mixing;
  const isVV = c.configuration.startsWith("VV");
  const dRoute = drainageRoute(c);
  const rRoute = returnRoute(c);
  // VV femoral-jugular: draw the drainage tip from the reported tip separation (a migrated cannula
  // sits close to the return jet even when nobody has moved it at the bedside).
  const dT =
    c.configuration === "VV_Fem_Jugular" && c.tip_separation_cm != null
      ? Math.max(0.15, Math.min(0.99, dRoute.tip + (12 - c.tip_separation_cm - c.ret.depth_offset_cm) * CM_T))
      : tipT(dRoute, c.drainage);
  const rT = rRoute ? tipT(rRoute, c.ret) : 0;
  const nirs = c.limb_nirs;
  const ischemic = nirs != null && nirs < 45;
  const recirc = ecmo.recirculation_fraction ?? 0;
  const flow = n.pump_flow_lpm;

  // Aorta: native (upper) blood above the watershed, circuit blood below on femoral VA.
  const aortaSegs: { pts: Pt[]; color: string }[] = mix
    ? [
        { pts: slice(AORTA, 0, Math.max(0.001, mix.position)), color: so2Color(mix.native_so2) },
        { pts: slice(AORTA, Math.min(0.999, mix.position), 1), color: so2Color(mix.circuit_so2 ?? map.lower_body_so2) },
      ]
    : [{ pts: AORTA, color: upper }];
  const water = mix ? pointAt(AORTA, mix.position) : null;
  const legL = ischemic ? "#3f1010" : lower;

  const dTip = pointAt(dRoute.pts, dT);
  const rTip = rRoute ? pointAt(rRoute.pts, rT) : null;
  const drainLabel = [`${c.drainage.size_fr} Fr drainage`, c.drainage.tip, `${fmt(flow, 1)} L/min${c.drainage.depth_offset_cm ? `  ${c.drainage.depth_offset_cm > 0 ? "+" : ""}${c.drainage.depth_offset_cm} cm` : ""}`];
  const retLabel = [`${c.ret.size_fr} Fr return`, c.ret.tip, `${fmt(flow * (1 - (ecmo.venous_return_fraction ?? 0)), 1)} L/min${c.ret.depth_offset_cm ? `  ${c.ret.depth_offset_cm > 0 ? "+" : ""}${c.ret.depth_offset_cm} cm` : ""}`];
  const drainOnLeft = dRoute.pts[0][0] < 160;
  const retOnLeft = rRoute ? rRoute.pts[0][0] < 160 : false;

  return (
    <svg viewBox="0 0 320 520" className="h-full max-h-[640px] w-full" role="img" aria-label="Patient cannulation map">
      <defs>
        <marker id="ecm-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
          <path d="M0 0 L10 5 L0 10 z" fill="#fca5a5" />
        </marker>
        <radialGradient id="ecm-water">
          <stop offset="0%" stopColor="#fde68a" stopOpacity="0.9" />
          <stop offset="100%" stopColor="#fde68a" stopOpacity="0" />
        </radialGradient>
      </defs>
      {/* body outline */}
      <g fill="#18181b" stroke="#3f3f46" strokeWidth={1.5}>
        <circle cx={160} cy={46} r={30} />
        <path d="M146 74 h28 v22 h-28 z" />
        <path d="M100 100 Q160 88 220 100 L246 118 L262 250 L246 254 L230 150 L222 230 L214 330 L208 505 L172 505 L164 340 L156 340 L148 505 L112 505 L106 330 L98 230 L90 150 L74 254 L58 250 L74 118 Z" />
      </g>
      {/* heart */}
      <ellipse cx={164} cy={180} rx={22} ry={18} fill="#27272a" stroke="#52525b" />
      <text x={190} y={200} fontSize={7} fill="#71717a">heart</text>

      {/* vessels */}
      {BRANCHES.map((b, i) => (
        <path key={i} d={d(b)} stroke={mix && mix.position < 0.2 && i > 1 ? so2Color(mix.circuit_so2) : upper} strokeWidth={4} fill="none" strokeLinecap="round" />
      ))}
      {aortaSegs.map((s, i) => (
        <path key={i} d={d(s.pts)} stroke={s.color} strokeWidth={8} fill="none" strokeLinecap="round" />
      ))}
      <path d={d(R_ILIAC_ART)} stroke={lower} strokeWidth={5} fill="none" strokeLinecap="round" />
      <path d={d(slice(L_ILIAC_ART, 0, 0.72))} stroke={lower} strokeWidth={5} fill="none" strokeLinecap="round" />
      <path d={d(slice(L_ILIAC_ART, 0.72, 1))} stroke={legL} strokeWidth={5} fill="none" strokeLinecap="round" strokeDasharray={ischemic ? "4 3" : undefined} />
      <path d={d(IVC)} stroke={venousColor} strokeWidth={8} fill="none" strokeLinecap="round" opacity={0.95} />
      <path d={d(SVC_RIJ)} stroke={venousColor} strokeWidth={6} fill="none" strokeLinecap="round" opacity={0.95} />

      {/* mixing (watershed) zone */}
      {mix && water && (
        <g>
          <circle cx={water[0]} cy={water[1]} r={10} fill="url(#ecm-water)">
            <animate attributeName="r" values="8;15;8" dur="1.6s" repeatCount="indefinite" />
            <animate attributeName="opacity" values="0.9;0.4;0.9" dur="1.6s" repeatCount="indefinite" />
          </circle>
          <circle cx={water[0]} cy={water[1]} r={4} fill="none" stroke="#fde68a" strokeWidth={1.5} />
          <Badge x={316} anchor="end" y={water[1] - 12} lines={["Mixing zone", mix.label, `native ${Math.round(mix.native_fraction * 100)}% of flow`]} tone="#fde68a" />
          <line x1={water[0] + 5} y1={water[1]} x2={222} y2={water[1] - 2} stroke="#fde68a" strokeOpacity={0.5} strokeDasharray="2 2" />
        </g>
      )}

      {/* vent limbs */}
      {c.vent_limb === "impella" && (
        <g>
          <path d="M163 142 L166 168 L172 196" stroke="#a1a1aa" strokeWidth={3} fill="none" />
          <circle cx={172} cy={196} r={3} fill="#a1a1aa" />
          <Badge x={316} anchor="end" y={232} lines={["LV vent (Impella)", `${fmt(c.vent_limb_flow_lpm, 1)} L/min`]} tone="#a1a1aa" />
        </g>
      )}
      {c.vent_limb === "v_av" && (
        <g>
          <CannulaPath route={{ pts: ROUTE_RIJ, tip: 0.85 }} t={0.85} color={returnColor} width={4} label="V-AV venous return limb" />
          <Badge x={4} y={60} lines={["V-AV limb to RA", `${fmt(c.vent_limb_flow_lpm, 1)} L/min`]} tone="#fca5a5" />
        </g>
      )}

      {/* VV recirculation arrows between the tips */}
      {isVV && rTip && (
        <g opacity={Math.min(1, 0.25 + recirc * 2.2)}>
          <path
            d={`M${rTip[0] + 6} ${rTip[1] + 4} Q${rTip[0] + 30} ${(rTip[1] + dTip[1]) / 2} ${dTip[0] + 7} ${dTip[1] - 4}`}
            stroke="#fca5a5"
            strokeWidth={2}
            fill="none"
            strokeDasharray="5 3"
            markerEnd="url(#ecm-arrow)"
          >
            <animate attributeName="stroke-dashoffset" values="16;0" dur="0.8s" repeatCount="indefinite" />
          </path>
          <Badge x={316} anchor="end" y={(rTip[1] + dTip[1]) / 2 - 10} lines={["Recirculation", `${Math.round(recirc * 100)}%`, `tips ${fmt(c.tip_separation_cm)} cm apart`]} tone={recirc > 0.2 ? "#f87171" : "#fca5a5"} />
        </g>
      )}
      {c.configuration === "VV_Dual_Lumen" && (
        <g>
          <path d="M147 168 q14 4 18 12" stroke="#fca5a5" strokeWidth={2} fill="none" markerEnd="url(#ecm-arrow)" />
          <Badge x={316} anchor="end" y={140} lines={["Return jet", "toward tricuspid"]} tone="#fca5a5" />
        </g>
      )}

      {/* cannulae */}
      <CannulaPath route={dRoute} t={dT} color={venousColor} width={5} label="Drainage cannula tip" onTip={(e) => onPop("tip-venous", e)} />
      {rRoute && <CannulaPath route={rRoute} t={rT} color={returnColor} width={4} label="Return cannula tip" onTip={(e) => onPop("tip-return", e)} />}
      <Badge
        x={drainOnLeft ? 4 : 316}
        anchor={drainOnLeft ? "start" : "end"}
        y={drainOnLeft ? 392 : 210}
        lines={drainLabel}
        tone={n.chatter ? "#f87171" : "#93c5fd"}
        onClick={(e) => onPop("tip-venous", e)}
      />
      {rRoute && (
        <Badge
          x={retOnLeft ? 4 : 316}
          anchor={retOnLeft ? "start" : "end"}
          y={retOnLeft ? (isVV ? 96 : 150) : 392}
          lines={retLabel}
          tone="#fca5a5"
          onClick={(e) => onPop("tip-return", e)}
        />
      )}

      {/* distal perfusion cannula on the cannulated leg */}
      {c.dpc && c.dpc.present && (
        <g className="cursor-pointer" onClick={(e) => onPop("dpc", e)} role="button" aria-label="Distal perfusion cannula">
          <path d="M196 446 L206 452 L200 470" stroke={c.dpc.patent ? returnColor : "#52525b"} strokeWidth={3} fill="none" strokeDasharray={c.dpc.patent ? undefined : "3 2"} />
          <circle cx={200} cy={470} r={5} fill={c.dpc.patent ? returnColor : "#3f3f46"} stroke="#fafafa" strokeWidth={1.2} />
        </g>
      )}
      {nirs != null && (
        <Badge
          x={316}
          anchor="end"
          y={470}
          lines={[`Leg NIRS ${Math.round(nirs)}%`, c.dpc?.present ? `DPC ${c.dpc.size_fr} Fr ${c.dpc.patent ? "patent" : "occluded"}` : "no DPC"]}
          tone={ischemic ? "#f87171" : nirs < 55 ? "#fde047" : "#86efac"}
          onClick={c.dpc?.present ? (e) => onPop("dpc", e) : undefined}
        />
      )}

      {/* body SO2 readouts */}
      <Badge x={4} y={4} lines={[`Upper body SO₂ ${pct(map.upper_body_so2)}`, `Lower body SO₂ ${pct(map.lower_body_so2)}`, `Mixed venous ${pct(map.mixed_venous_so2)}`]} tone="#e4e4e7" />
    </svg>
  );
}

// ------------------------------------------------------------------ right pane: circuit
function Flag({ on, children, tone = "red" }: { on: boolean; children: ReactNode; tone?: "red" | "yellow" }) {
  if (!on) return null;
  const cls = tone === "red" ? "border-red-500 bg-red-600/80 text-white" : "border-yellow-400 bg-yellow-400/90 text-black";
  return <span className={`ml-1 rounded border px-1.5 py-0.5 text-[10px] font-bold uppercase ${cls}`}>{children}</span>;
}

function Node({ title, children, onClick, alert }: { title: string; children: ReactNode; onClick?: (e: React.MouseEvent) => void; alert?: boolean }) {
  const Tag = onClick ? "button" : "div";
  return (
    <Tag
      onClick={onClick}
      className={`w-full rounded-lg border px-3 py-2 text-left ${alert ? "border-red-500/80 bg-red-950/40" : "border-white/15 bg-black/40"} ${onClick ? "hover:bg-white/10" : ""}`}
    >
      <div className="text-[10px] font-semibold uppercase tracking-wider text-white/55">{title}</div>
      <div className="font-mono text-sm tabular-nums text-white">{children}</div>
    </Tag>
  );
}

function Tube({ color, label }: { color: string; label?: string }) {
  return (
    <div className="flex items-center gap-2 pl-6">
      <div className="h-5 w-1.5 rounded" style={{ background: color }} />
      {label && <span className="font-mono text-[11px] text-white/60">{label}</span>}
    </div>
  );
}

function CircuitPane({ ecmo, map, onPop }: { ecmo: ECMOStatus; map: ECMOCircuitMap; onPop: (k: PopKind, e: React.MouseEvent) => void }) {
  const n = map.nodes;
  const venous = so2Color(n.venous_so2);
  const art = so2Color(n.post_so2);
  return (
    <div className="flex flex-col gap-1" aria-label="ECMO circuit">
      <Node title="Drainage line" onClick={(e) => onPop("venous", e)} alert={n.chatter || n.cavitation}>
        P<sub>ven</sub> {fmt(n.venous_p)} mmHg · S<sub>pre</sub>O₂ {pct(n.venous_so2)}
        <Flag on={n.chatter}>chatter</Flag>
        <div className="text-[11px] text-white/50">cannula ceiling ≈ {fmt(map.cannulae.drainage_max_flow_lpm, 1)} L/min</div>
      </Node>
      <Tube color={venous} label="P_ven" />
      <Node title="Centrifugal pump" onClick={(e) => onPop("pump", e)} alert={n.air || n.cavitation}>
        {fmt(n.pump_rpm)} RPM · {fmt(n.pump_flow_lpm, 2)} L/min
        <Flag on={n.cavitation}>cavitation</Flag>
        <Flag on={n.air}>air</Flag>
        {ecmo.clamped && <Flag on tone="yellow">clamped</Flag>}
      </Node>
      <Tube color={venous} label={`P_int ${fmt(n.p_int)} mmHg`} />
      <Node title="Oxygenator" onClick={(e) => onPop("oxygenator", e)} alert={n.clot || n.exchange_remaining_s > 0}>
        <span className={`mr-2 rounded px-1.5 py-0.5 text-xs font-bold ${n.delta_p > 50 ? "bg-red-600 text-white" : "bg-white/10 text-white"}`}>ΔP {fmt(n.delta_p)}</span>
        S<sub>post</sub>O₂ {pct(n.post_so2)}
        <Flag on={n.clot}>clot</Flag>
        <Flag on={n.exchange_remaining_s > 0} tone="yellow">
          exchange {fmt(n.exchange_remaining_s)} s
        </Flag>
        <div className="text-[11px] text-white/50">sweep {fmt(ecmo.sweep_lpm, 1)} L/min · FdO₂ {fmt(ecmo.fio2, 2)}</div>
      </Node>
      <Tube color={art} label={`P_post ${fmt(n.p_post)} mmHg`} />
      {map.crrt && (
        <Node title="CRRT in line (post-oxygenator → pre-oxygenator)" alert={map.crrt.alarm}>
          {map.crrt.modality} · {map.crrt.state === "running" ? `${fmt(map.crrt.blood_flow_lpm * 1000)} mL/min` : map.crrt.state.replace("_", " ")}
          <div className="text-[11px] text-white/50">
            access {fmt(map.crrt.p_access)} · return {fmt(map.crrt.p_return)} mmHg
          </div>
        </Node>
      )}
      <Node title="Return line" onClick={(e) => onPop("tip-return", e)}>
        P<sub>art</sub> {fmt(n.p_art)} mmHg · {map.cannulae.ret.size_fr} Fr to {map.cannulae.ret.tip}
        {map.mixing && <div className="text-[11px] text-amber-200/80">mixing zone: {map.mixing.label}</div>}
        {map.cannulae.tip_separation_cm != null && <div className="text-[11px] text-white/50">tip separation {fmt(map.cannulae.tip_separation_cm)} cm · recirculation {pct(ecmo.recirculation_fraction)}</div>}
      </Node>
    </div>
  );
}

// ------------------------------------------------------------------ right pane: pictorial circuit
function Port({ x, y, label, value, tone = "#e4e4e7", side = "right" }: { x: number; y: number; label: string; value: string; tone?: string; side?: "left" | "right" }) {
  const w = Math.max(label.length, value.length) * 5.6 + 12;
  const bx = side === "right" ? x + 12 : x - 12 - w;
  return (
    <g>
      {/* pressure transducer on a stopcock */}
      <line x1={x} y1={y} x2={side === "right" ? x + 12 : x - 12} y2={y} stroke="#a1a1aa" strokeWidth={1.5} />
      <circle cx={x} cy={y} r={4.5} fill="#27272a" stroke="#d4d4d8" strokeWidth={1.2} />
      <rect x={bx} y={y - 13} width={w} height={26} rx={4} fill="#09090b" stroke={tone} strokeOpacity={0.7} />
      <text x={bx + 6} y={y - 2} fontSize={8} fill="#a1a1aa" fontFamily="ui-monospace, monospace">{label}</text>
      <text x={bx + 6} y={y + 9} fontSize={10} fill={tone} fontFamily="ui-monospace, monospace" fontWeight={700}>{value}</text>
    </g>
  );
}

function SamplePort({ x, y, label }: { x: number; y: number; label: string }) {
  return (
    <g>
      <path d={`M${x} ${y} l0 -10`} stroke="#a1a1aa" strokeWidth={1.5} />
      <path d={`M${x - 5} ${y - 10} h10 l-2 -6 h-6 z`} fill="#3b82f6" stroke="#bfdbfe" strokeWidth={0.8} />
      <text x={x} y={y - 20} fontSize={7} fill="#93c5fd" textAnchor="middle">{label}</text>
    </g>
  );
}

function Clamp({ x, y, closed, vertical }: { x: number; y: number; closed: boolean; vertical?: boolean }) {
  const c = closed ? "#ef4444" : "#71717a";
  return (
    <g transform={`translate(${x} ${y}) rotate(${vertical ? 90 : 0})`}>
      <path d={closed ? "M-7 -9 L0 -2 L7 -9 M-7 9 L0 2 L7 9" : "M-7 -12 L0 -6 L7 -12 M-7 12 L0 6 L7 12"} stroke={c} strokeWidth={2.2} fill="none" strokeLinecap="round" />
    </g>
  );
}

/** CRRT machine connected in line: access after the oxygenator, return before it (between pump and oxygenator). */
function CrrtLimb({ crrt, color }: { crrt: NonNullable<ECMOCircuitMap["crrt"]>; color: string }) {
  const running = crrt.state === "running" && crrt.blood_flow_lpm > 0;
  const ACCESS = "M164 120 L164 98 L357 98 L357 298 L356 298";
  const RETURN = "M302 300 L242 300 L242 336";
  const edge = crrt.alarm ? "#f87171" : "#2dd4bf";
  const flow = (d: string, dur: string) =>
    running ? (
      <path d={d} stroke="#fafafa" strokeOpacity={0.4} strokeWidth={1.5} fill="none" strokeDasharray="2 10" strokeLinecap="round">
        <animate attributeName="stroke-dashoffset" values="24;0" dur={dur} repeatCount="indefinite" />
      </path>
    ) : null;
  return (
    <g aria-label="CRRT connected to the ECMO circuit">
      <path d={ACCESS} stroke={color} strokeWidth={4} fill="none" strokeLinecap="round" />
      <path d={ACCESS} stroke={edge} strokeOpacity={0.55} strokeWidth={1} fill="none" strokeDasharray="3 3" transform="translate(0 -3.5)" />
      {flow(ACCESS, "2.4s")}
      <path d={RETURN} stroke={color} strokeWidth={4} fill="none" strokeLinecap="round" />
      {flow(RETURN, "1.6s")}
      <circle cx={164} cy={120} r={3.5} fill="#fafafa" stroke={edge} strokeWidth={1.5} />
      <circle cx={242} cy={338} r={3.5} fill="#fafafa" stroke={edge} strokeWidth={1.5} />
      <text x={170} y={92} fontSize={7.5} fill="#5eead4">CRRT access (post-oxygenator) {crrt.p_access > 0 ? "+" : ""}{fmt(crrt.p_access)} mmHg</text>
      <text x={246} y={296} fontSize={7.5} fill="#5eead4" textAnchor="start">return (pre-oxy)</text>
      <text x={246} y={318} fontSize={7.5} fill="#5eead4">+{fmt(crrt.p_return)} mmHg</text>
      <rect x={302} y={268} width={54} height={60} rx={6} fill="#042f2e" stroke={edge} strokeWidth={crrt.alarm ? 2.5 : 1.5} />
      <text x={329} y={283} fontSize={8.5} fill="#ccfbf1" textAnchor="middle" fontWeight={700}>CRRT</text>
      <rect x={312} y={288} width={34} height={8} rx={2} fill={color} stroke="#5eead4" strokeWidth={0.8} />
      <text x={329} y={308} fontSize={7.5} fill="#ccfbf1" textAnchor="middle" fontFamily="ui-monospace, monospace">{crrt.modality}</text>
      <text x={329} y={320} fontSize={7.5} fill="#ccfbf1" textAnchor="middle" fontFamily="ui-monospace, monospace">
        {running ? `${Math.round(crrt.blood_flow_lpm * 1000)} mL/min` : crrt.state.replace("_", " ")}
      </text>
    </g>
  );
}

function CircuitDrawing({ ecmo, map, onPop }: { ecmo: ECMOStatus; map: ECMOCircuitMap; onPop: (k: PopKind, e: React.MouseEvent) => void }) {
  const n = map.nodes;
  const pre = so2Color(n.venous_so2);
  const post = so2Color(n.post_so2 ?? n.venous_so2);
  const flowing = n.pump_flow_lpm > 0.2 && !ecmo.clamped;
  const spinDur = n.pump_rpm > 0 ? Math.max(0.15, 600 / n.pump_rpm) : 0;
  const tube = 7;
  const dash = flowing ? { strokeDasharray: "2 14", animate: true } : { strokeDasharray: undefined, animate: false };
  // Flowing "cells" overlay on a tube path.
  const Cells = ({ path, dur }: { path: string; dur: string }) =>
    dash.animate ? (
      <path d={path} stroke="#fafafa" strokeOpacity={0.35} strokeWidth={2} fill="none" strokeDasharray="2 14" strokeLinecap="round">
        <animate attributeName="stroke-dashoffset" values="32;0" dur={dur} repeatCount="indefinite" />
      </path>
    ) : null;
  const DRAIN = "M18 470 L250 470 Q262 470 262 458 L262 418";
  const PUMP_OUT = "M262 372 L262 352 Q262 340 250 340 L232 340";
  const RETURN = "M120 120 L120 70 Q120 58 108 58 L18 58";
  const ox = { x: 120, y: 150, w: 112, h: 190 };
  return (
    <svg viewBox="0 0 360 520" className="h-full max-h-[640px] w-full" role="img" aria-label="ECMO circuit schematic">
      <defs>
        <linearGradient id="ecm-oxy" x1="0" y1="1" x2="0" y2="0">
          <stop offset="0%" stopColor={pre} />
          <stop offset="100%" stopColor={post} />
        </linearGradient>
        <pattern id="ecm-fibres" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="6" stroke="#000" strokeOpacity={0.25} strokeWidth={2} />
        </pattern>
      </defs>
      <text x={8} y={20} fontSize={9} fill="#a1a1aa">from / to patient</text>
      <text x={6} y={40} fontSize={8} fill="#fca5a5">◀ return</text>
      <text x={6} y={490} fontSize={8} fill="#93c5fd">drainage ▶</text>

      {/* bridge between the lines, normally clamped */}
      <path d="M56 58 L56 470" stroke="#52525b" strokeWidth={4} strokeDasharray="6 4" fill="none" />
      <Clamp x={56} y={264} closed vertical />
      <text x={8} y={250} fontSize={7.5} fill="#a1a1aa">bridge</text>
      <text x={8} y={290} fontSize={7.5} fill="#a1a1aa">clamped</text>

      {/* drainage line */}
      <g className="cursor-pointer" onClick={(e) => onPop("venous", e)} role="button" aria-label="Drainage line">
        <path d={DRAIN} stroke="transparent" strokeWidth={18} fill="none" />
        <path d={DRAIN} stroke={pre} strokeWidth={tube} fill="none" strokeLinecap="round">
          {n.chatter && <animateTransform attributeName="transform" type="translate" values="0 0;0 1.5;0 -1.5;0 0" dur="0.25s" repeatCount="indefinite" />}
        </path>
        <Cells path={DRAIN} dur="1.2s" />
      </g>
      <Clamp x={32} y={470} closed={ecmo.clamped} />
      <Port x={110} y={470} label="P ven" value={`${fmt(n.venous_p)} mmHg`} tone={n.chatter ? "#f87171" : "#93c5fd"} />
      {n.chatter && <text x={120} y={500} fontSize={8} fill="#f87171" fontWeight={700}>LINE CHATTER</text>}
      <SamplePort x={180} y={470} label="pre-pump" />

      {/* centrifugal pump */}
      <g className="cursor-pointer" onClick={(e) => onPop("pump", e)} role="button" aria-label="Centrifugal pump">
        <circle cx={262} cy={395} r={24} fill="#18181b" stroke={n.air || n.cavitation ? "#ef4444" : "#a1a1aa"} strokeWidth={2.5} />
        <circle cx={262} cy={395} r={16} fill={pre} opacity={0.85} />
        <g>
          {[0, 60, 120, 180, 240, 300].map((a) => (
            <path key={a} d="M262 395 q6 -6 3 -14" stroke="#e4e4e7" strokeWidth={2} fill="none" transform={`rotate(${a} 262 395)`} />
          ))}
          {spinDur > 0 && !n.air && <animateTransform attributeName="transform" type="rotate" from="0 262 395" to="360 262 395" dur={`${spinDur}s`} repeatCount="indefinite" />}
        </g>
        {n.air && [0, 1, 2].map((i) => <circle key={i} cx={254 + i * 7} cy={388 + (i % 2) * 8} r={3} fill="#fafafa" />)}
        <rect x={290} y={375} width={68} height={40} rx={4} fill="#09090b" stroke="#38bdf8" strokeOpacity={0.6} />
        <text x={295} y={390} fontSize={9.5} fill="#e0f2fe" fontFamily="ui-monospace, monospace" fontWeight={700}>{fmt(n.pump_rpm)} rpm</text>
        <text x={295} y={406} fontSize={9.5} fill="#e0f2fe" fontFamily="ui-monospace, monospace">{fmt(n.pump_flow_lpm, 2)} L/min</text>
        {(n.air || n.cavitation) && <text x={262} y={436} fontSize={8} fill="#f87171" textAnchor="middle" fontWeight={700}>{n.air ? "AIR IN PUMP" : "CAVITATION"}</text>}
      </g>
      <text x={234} y={392} fontSize={7.5} fill="#71717a" textAnchor="end">centrifugal</text>
      <text x={234} y={402} fontSize={7.5} fill="#71717a" textAnchor="end">pump</text>

      {/* pump -> oxygenator */}
      <path d={PUMP_OUT} stroke={pre} strokeWidth={tube} fill="none" strokeLinecap="round" />
      <Cells path={PUMP_OUT} dur="0.6s" />
      <Port x={250} y={340} label="P int" value={`${fmt(n.p_int)} mmHg`} tone="#e4e4e7" side="right" />

      {/* oxygenator with heater-exchanger and sweep gas */}
      <g className="cursor-pointer" onClick={(e) => onPop("oxygenator", e)} role="button" aria-label="Oxygenator">
        <rect x={ox.x} y={ox.y} width={ox.w} height={ox.h} rx={14} fill="url(#ecm-oxy)" stroke={n.clot ? "#ef4444" : "#d4d4d8"} strokeWidth={n.clot ? 3 : 1.5} strokeDasharray={n.exchange_remaining_s > 0 ? "6 4" : undefined} />
        <rect x={ox.x} y={ox.y} width={ox.w} height={ox.h} rx={14} fill="url(#ecm-fibres)" />
        {n.clot && [[150, 290], [175, 305], [200, 280], [160, 315], [190, 318]].map(([cx, cy], i) => <circle key={i} cx={cx} cy={cy} r={4} fill="#1c1917" opacity={0.85} />)}
        <text x={ox.x + ox.w / 2} y={ox.y + 92} fontSize={10} fill="#fafafa" textAnchor="middle" fontWeight={700}>OXYGENATOR</text>
        <rect x={ox.x + 26} y={ox.y + 100} width={60} height={20} rx={4} fill={n.delta_p > 50 ? "#dc2626" : "#18181b"} stroke="#fafafa" strokeOpacity={0.4} />
        <text x={ox.x + ox.w / 2} y={ox.y + 114} fontSize={10} fill="#fafafa" textAnchor="middle" fontFamily="ui-monospace, monospace" fontWeight={700}>ΔP {fmt(n.delta_p)}</text>
        {n.exchange_remaining_s > 0 && <text x={ox.x + ox.w / 2} y={ox.y + 140} fontSize={9} fill="#fde047" textAnchor="middle" fontWeight={700}>EXCHANGE {fmt(n.exchange_remaining_s)} s</text>}
        {n.clot && <text x={ox.x + ox.w / 2} y={ox.y + 140} fontSize={9} fill="#fecaca" textAnchor="middle" fontWeight={700}>CLOT / FIBRIN</text>}
      </g>
      {/* heater-exchanger water lines */}
      <path d={`M${ox.x} ${ox.y + 150} h-30`} stroke="#60a5fa" strokeWidth={3} />
      <path d={`M${ox.x} ${ox.y + 165} h-30`} stroke="#fb923c" strokeWidth={3} />
      <text x={ox.x - 4} y={ox.y + 180} fontSize={7} fill="#a1a1aa" textAnchor="end">heater-</text>
      <text x={ox.x - 4} y={ox.y + 189} fontSize={7} fill="#a1a1aa" textAnchor="end">exchanger</text>
      {/* sweep gas */}
      <path d={`M${ox.x + ox.w} ${ox.y + 30} h40`} stroke="#a3e635" strokeWidth={2.5} strokeDasharray="4 3">
        {ecmo.sweep_lpm > 0 && <animate attributeName="stroke-dashoffset" values="0;14" dur="0.8s" repeatCount="indefinite" />}
      </path>
      <text x={ox.x + ox.w + 6} y={ox.y + 22} fontSize={8} fill="#bef264">sweep gas in</text>
      <text x={ox.x + ox.w + 6} y={ox.y + 46} fontSize={8.5} fill="#ecfccb" fontFamily="ui-monospace, monospace">{fmt(ecmo.sweep_lpm, 1)} L/min · FdO₂ {fmt(ecmo.fio2, 2)}</text>
      <path d={`M${ox.x + ox.w} ${ox.y + ox.h - 60} h40`} stroke="#a3e635" strokeOpacity={0.5} strokeWidth={2.5} strokeDasharray="4 3" />
      <text x={ox.x + ox.w + 6} y={ox.y + ox.h - 66} fontSize={8} fill="#a3e635" fillOpacity={0.7}>gas exhaust ▶</text>

      {/* oxygenator -> return line */}
      <g className="cursor-pointer" onClick={(e) => onPop("tip-return", e)} role="button" aria-label="Return line">
        <path d={`M176 150 L176 120 L120 120`} stroke={post} strokeWidth={tube} fill="none" strokeLinecap="round" />
        <path d={RETURN} stroke="transparent" strokeWidth={18} fill="none" />
        <path d={RETURN} stroke={post} strokeWidth={tube} fill="none" strokeLinecap="round" />
        <Cells path={`M176 150 L176 120 L120 120 L120 70 Q120 58 108 58 L18 58`} dur="1.2s" />
      </g>
      <Port x={176} y={132} label="P post / P art" value={`${fmt(n.p_post)} mmHg`} tone="#fca5a5" side="right" />
      <SamplePort x={150} y={120} label="post-oxy" />
      {/* flow probe */}
      <rect x={76} y={48} width={22} height={20} rx={3} fill="#27272a" stroke="#a1a1aa" />
      <text x={87} y={44} fontSize={7.5} fill="#a1a1aa" textAnchor="middle">flow probe</text>
      <text x={87} y={82} fontSize={9} fill="#fafafa" textAnchor="middle" fontFamily="ui-monospace, monospace">{fmt(n.pump_flow_lpm, 1)}</text>
      <Clamp x={32} y={58} closed={ecmo.clamped} />

      {/* saturations pre / post */}
      <g fontFamily="ui-monospace, monospace">
        <rect x={244} y={212} width={110} height={46} rx={5} fill="#09090b" stroke="#52525b" />
        <text x={252} y={228} fontSize={9} fill="#a1a1aa">S pre O₂</text>
        <text x={346} y={228} fontSize={10} fill={pre} textAnchor="end" fontWeight={700}>{pct(n.venous_so2)}</text>
        <text x={252} y={248} fontSize={9} fill="#a1a1aa">S post O₂</text>
        <text x={346} y={248} fontSize={10} fill={post} textAnchor="end" fontWeight={700}>{pct(n.post_so2)}</text>
      </g>
      {map.crrt && <CrrtLimb crrt={map.crrt} color={post} />}
      {ecmo.clamped && <text x={180} y={510} fontSize={10} fill="#f87171" textAnchor="middle" fontWeight={700}>LINES CLAMPED</text>}
    </svg>
  );
}

// ------------------------------------------------------------------ popovers
function Btn({ children, onClick, tone = "default", disabled }: { children: ReactNode; onClick: () => void; tone?: "default" | "danger"; disabled?: boolean }) {
  const cls = tone === "danger" ? "border-red-500/70 bg-red-900/50 hover:bg-red-800/60" : "border-white/20 bg-white/5 hover:bg-white/15";
  return (
    <button disabled={disabled} onClick={onClick} className={`rounded border px-2.5 py-1.5 text-left text-sm disabled:opacity-40 ${cls}`}>
      {children}
    </button>
  );
}

function PopoverBody({ pop, ecmo, map, close }: { pop: Pop; ecmo: ECMOStatus; map: ECMOCircuitMap; close: () => void }) {
  const { giveBolus, orderLab, adjustCannula, ecmoCircuitAction, connected, labs, lastReply } = useSimStore(
    useShallow((s) => ({
      giveBolus: s.giveBolus,
      orderLab: s.orderLab,
      adjustCannula: s.adjustCannula,
      ecmoCircuitAction: s.ecmoCircuitAction,
      connected: s.status === "open",
      labs: s.labs,
      lastReply: s.lastReply,
    })),
  );
  const [note, setNote] = useState<string | null>(null);
  const [confirmExchange, setConfirmExchange] = useState(false);
  const [checked, setChecked] = useState(false);
  const n = map.nodes;
  const c = map.cannulae;
  const sentAt = useRef(0);
  const act = (fn: () => string | null) => {
    sentAt.current = Date.now();
    fn();
  };
  const reply = lastReply && lastReply.at >= sentAt.current && sentAt.current > 0 ? lastReply : null;
  let title = "";
  let body: ReactNode = null;

  switch (pop.kind) {
    case "venous":
      title = "Drainage line";
      body = (
        <>
          <Btn onClick={() => setNote(n.chatter ? `Line chattering and kicking; P_ven ${fmt(n.venous_p)} mmHg. Flow ${fmt(n.pump_flow_lpm, 1)} L/min against a cannula ceiling of about ${fmt(c.drainage_max_flow_lpm, 1)} L/min.` : `Line still, no chatter; P_ven ${fmt(n.venous_p)} mmHg, pre-oxygenator SO₂ ${pct(n.venous_so2)}.`)}>
            Inspect line
          </Btn>
          <Btn onClick={() => setNote("Not flushed: the drainage line runs at negative pressure, and flushing or opening it entrains air. Check for kinks, then treat preload or reduce RPM.")}>Flush line</Btn>
          <Btn onClick={() => act(() => giveBolus(250))} disabled={!connected}>
            Volume challenge 250 mL
          </Btn>
        </>
      );
      break;
    case "pump":
      title = "Pump";
      body = (
        <>
          <div className="text-sm text-white/70">
            {fmt(n.pump_rpm)} RPM, {fmt(n.pump_flow_lpm, 2)} L/min. {n.air ? "Air in the pump head: flow stopped." : n.cavitation ? "Inlet pressure below −150 mmHg: cavitation risk." : "No air seen."}
          </div>
          {n.air && (
            <Btn tone="danger" onClick={() => act(() => ecmoCircuitAction("deair_circuit"))} disabled={!connected}>
              Clamp, de-air and restart
            </Btn>
          )}
        </>
      );
      break;
    case "oxygenator": {
      const gas = labs.find((l) => l.panel === "ecmo_circuit_gas" && l.status === "resulted");
      const v = (gas?.values ?? {}) as Record<string, number>;
      title = "Oxygenator";
      body = (
        <>
          <div className="text-sm text-white/70">
            ΔP {fmt(n.delta_p)} mmHg (P_int {fmt(n.p_int)} / P_post {fmt(n.p_post)}).{n.clot ? " Above 50 mmHg: clot burden." : ""}
          </div>
          <Btn onClick={() => act(() => orderLab("ecmo_circuit_gas", true))} disabled={!connected}>
            Compare pre / post gases
          </Btn>
          {gas && (
            <table className="w-full text-left font-mono text-xs">
              <thead className="text-white/50">
                <tr>
                  <th />
                  <th>PO₂</th>
                  <th>SO₂</th>
                  <th>PCO₂</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td className="text-white/60">pre</td>
                  <td>{fmt(v.pre_po2)}</td>
                  <td>{pct(v.pre_so2)}</td>
                  <td>{fmt(v.pre_pco2)}</td>
                </tr>
                <tr>
                  <td className="text-white/60">post</td>
                  <td className={v.post_po2 < 200 ? "text-red-400 font-bold" : ""}>{fmt(v.post_po2)}</td>
                  <td>{pct(v.post_so2)}</td>
                  <td>{fmt(v.post_pco2)}</td>
                </tr>
              </tbody>
            </table>
          )}
          {n.exchange_remaining_s > 0 ? (
            <div className="text-sm text-yellow-300">Exchange in progress: {fmt(n.exchange_remaining_s)} s off pump.</div>
          ) : confirmExchange ? (
            <Btn tone="danger" onClick={() => act(() => ecmoCircuitAction("exchange_oxygenator"))} disabled={!connected}>
              Confirm: clamp and exchange (~45 s off pump)
            </Btn>
          ) : (
            <Btn tone="danger" onClick={() => setConfirmExchange(true)}>
              Emergency oxygenator exchange
            </Btn>
          )}
        </>
      );
      break;
    }
    case "dpc": {
      const nirs = c.limb_nirs ?? 0;
      const doppler = nirs >= 55 ? "biphasic pedal signal" : nirs >= 45 ? "weak monophasic signal" : "no pedal Doppler signal";
      const temp = nirs >= 55 ? "warm foot, brisk capillary refill" : nirs >= 45 ? "cool foot" : "cold, mottled foot";
      title = "Distal perfusion cannula";
      body = (
        <>
          <div className="text-sm text-white/70">
            {c.dpc ? `${c.dpc.size_fr} Fr` : "None"} · cannulated leg NIRS {fmt(c.limb_nirs)}%
          </div>
          <Btn onClick={() => setChecked(true)}>Doppler and temperature check</Btn>
          {checked && (
            <div className="text-sm">
              {doppler}; {temp}.
            </div>
          )}
          <Btn onClick={() => act(() => adjustCannula("dpc", "flush_dpc"))} disabled={!connected || !c.dpc?.present}>
            Flush DPC clot
          </Btn>
        </>
      );
      break;
    }
    case "tip-venous":
    case "tip-return": {
      const which = pop.kind === "tip-venous" ? "venous" : "return";
      const can = which === "venous" ? c.drainage : c.ret;
      title = which === "venous" ? "Drainage cannula" : "Return cannula";
      body = (
        <>
          <div className="text-sm text-white/70">
            {can.size_fr} Fr, {can.site} → {can.tip}
            {can.depth_offset_cm !== 0 && ` (${can.depth_offset_cm > 0 ? "+" : ""}${can.depth_offset_cm} cm)`}
            {c.tip_separation_cm != null && `. Tips ${fmt(c.tip_separation_cm)} cm apart, recirculation ${pct(ecmo.recirculation_fraction)}.`}
          </div>
          <div className="text-xs text-white/45">Reposition under echo / fluoroscopy with the physician.</div>
          <div className="flex gap-2">
            <Btn onClick={() => act(() => adjustCannula(which, "advance_2cm"))} disabled={!connected}>
              Advance 2 cm
            </Btn>
            <Btn onClick={() => act(() => adjustCannula(which, "pullback_2cm"))} disabled={!connected}>
              Pull back 2 cm
            </Btn>
          </div>
        </>
      );
      break;
    }
  }
  return (
    <>
      <div className="mb-2 flex items-center justify-between">
        <span className="text-xs font-bold uppercase tracking-wider text-white/70">{title}</span>
        <button onClick={close} aria-label="Close" className="px-1 text-white/60 hover:text-white">
          ✕
        </button>
      </div>
      <div className="flex flex-col gap-2">{body}</div>
      {note && <div className="mt-2 rounded bg-white/5 p-2 text-sm text-white/85">{note}</div>}
      {reply && <div className={`mt-2 text-xs ${reply.ok ? "text-emerald-300" : "text-red-300"}`}>{reply.text}</div>}
    </>
  );
}

// ------------------------------------------------------------------ main
export default function EcmoCircuitAndCannulaMap() {
  const ecmo = useSimStore((s) => s.readouts?.ecmo ?? null);
  const [expanded, setExpanded] = useState(false);
  const [pop, setPop] = useState<Pop | null>(null);
  const [circuitView, setCircuitView] = useState<"drawing" | "values">("drawing");
  const wrap = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (pop) setPop(null);
      else setExpanded(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pop]);

  const openPop = useMemo(
    () => (kind: PopKind, e: React.MouseEvent) => {
      const r = wrap.current?.getBoundingClientRect();
      if (!r) return;
      e.stopPropagation();
      const x = Math.max(8, Math.min(e.clientX - r.left + 8, r.width - 300));
      const y = Math.max(8, Math.min(e.clientY - r.top + 8, r.height - 120));
      setPop({ kind, x, y });
    },
    [],
  );

  const map = ecmo?.circuit;
  if (!ecmo || !map) return null;
  const configLabel: Record<string, string> = {
    VA_Femoral: "VA · femoral",
    VA_Central: "VA · central / axillary",
    V_AV_Hybrid: "V-AV hybrid",
    VV_Fem_Jugular: "VV · femoral-jugular",
    VV_Dual_Lumen: "VV · dual-lumen jugular",
  };

  return (
    <section
      aria-label="ECMO patient and circuit map"
      className={
        expanded
          ? "fixed inset-0 z-[55] overflow-auto bg-zinc-950 p-4"
          : "@container rounded-xl border border-white/10 bg-zinc-900/80 p-3"
      }
    >
      <div className="mb-2 flex items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-bold uppercase tracking-wider text-white/80">ECMO patient &amp; circuit map</h2>
          <div className="text-xs text-white/50">{configLabel[map.cannulae.configuration] ?? map.cannulae.configuration} · click a cannula tip, the DPC or a circuit node</div>
        </div>
        <button onClick={() => setExpanded((x) => !x)} className="rounded border border-white/20 px-3 py-1 text-sm text-white/80 hover:bg-white/10">
          {expanded ? "Dock" : "Expand"}
        </button>
      </div>
      <div ref={wrap} className="relative" onClick={() => setPop(null)}>
        <div className={`grid gap-3 ${expanded ? "lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]" : "@xl:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]"}`}>
          <div className={`rounded-lg bg-black/40 p-1 ${expanded ? "h-[80vh]" : ""}`}>
            <AnatomyPane ecmo={ecmo} map={map} onPop={openPop} />
          </div>
          <div className="min-w-0">
            <div className="mb-1 flex gap-1 text-xs" role="tablist" aria-label="Circuit view">
              {(["drawing", "values"] as const).map((v) => (
                <button
                  key={v}
                  role="tab"
                  aria-selected={circuitView === v}
                  onClick={(e) => {
                    e.stopPropagation();
                    setCircuitView(v);
                  }}
                  className={`rounded px-2 py-1 ${circuitView === v ? "bg-white/15 text-white" : "text-white/55 hover:bg-white/10"}`}
                >
                  {v === "drawing" ? "Circuit drawing" : "Values"}
                </button>
              ))}
            </div>
            {circuitView === "drawing" ? (
              <div className={`rounded-lg bg-black/40 p-1 ${expanded ? "h-[76vh]" : ""}`}>
                <CircuitDrawing ecmo={ecmo} map={map} onPop={openPop} />
              </div>
            ) : (
              <CircuitPane ecmo={ecmo} map={map} onPop={openPop} />
            )}
          </div>
        </div>
        {pop && (
          <div
            role="dialog"
            aria-label="Bedside actions"
            onClick={(e) => e.stopPropagation()}
            className="absolute z-10 w-[290px] rounded-lg border border-white/20 bg-zinc-900 p-3 text-white shadow-2xl"
            style={{ left: pop.x, top: pop.y }}
          >
            <PopoverBody key={pop.kind} pop={pop} ecmo={ecmo} map={map} close={() => setPop(null)} />
          </div>
        )}
      </div>
    </section>
  );
}
