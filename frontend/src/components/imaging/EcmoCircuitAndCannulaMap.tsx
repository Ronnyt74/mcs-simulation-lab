"use client";

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useShallow } from "zustand/react/shallow";
import { useSimStore } from "@/store/useSimStore";
import type { CannulaOut, ECMOCircuitMap, ECMOStatus, SurgicalVentStatus, VentSite } from "@/lib/telemetry";
import { CannulaChangeForm, CannulaProcedureBanner } from "@/components/consoles/CannulaChangePanel";
import { CONFIG_LABEL } from "@/lib/cannulaOptions";

/**
 * Connected ECMO patient & circuit picture. The patient (cannulae at their sites, vessels coloured by
 * oxygen saturation, aortic mixing zone on femoral VA, recirculation arrows on VV) is joined by the
 * external tubing to a modern integrated pump-oxygenator mounted on its console: a diamond housing with a
 * clear fibre bundle, red connectors, a metal holder band and the centrifugal pump head built in, with
 * sweep gas, heater-exchanger, pressure ports, flow probe, clamps and the CRRT loop. Live values and
 * pre/post blood colour throughout; a "Values" tab lists the same circuit. Cannula tips, tubing, the DPC,
 * the pump head and the fibre bundle open bedside actions. Docked under the ECMO console; "Expand" goes
 * full screen. Drawn in code, generic (no manufacturer names, logos or trademarks).
 */

type Pt = [number, number];
type PopKind = "venous" | "pump" | "oxygenator" | "dpc" | "tip-venous" | "tip-return" | "tip-drain2";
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
const L_ILIAC_VEIN: Pt[] = [[154, 290], [178, 336], [186, 380], [188, 480]]; // IVC confluence -> left femoral vein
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
const ROUTE_R_FEM_ART: Pt[] = [[138, 440], [140, 380], [146, 336], [166, 306], [176, 280]];
const ROUTE_L_FEM_VEIN: Pt[] = [...L_ILIAC_VEIN].reverse().concat([[150, 225], [147, 178]] as Pt[]) as Pt[];
const ROUTE_R_AXILLARY: Pt[] = [[92, 134], [118, 110], [150, 104], [162, 112]];
const ROUTE_AORTA_CENTRAL: Pt[] = [[214, 150], [186, 144], [163, 140]];
const ROUTE_RA_CENTRAL: Pt[] = [[112, 196], [134, 186], [148, 176]];
const CM_T = 0.014; // fraction of a route per cm of advance / pull-back

type SiteKey = "fem_vein" | "fem_vein_l" | "rij" | "rij_dual" | "fem_art" | "fem_art_r" | "axillary" | "aorta" | "ra";
interface Route {
  key: SiteKey; // skin entry site, used to run the external tubing to the console
  pts: Pt[];
  tip: number; // intended tip position (fraction of route)
}

function drainageRoute(c: ECMOCircuitMap["cannulae"]): Route {
  const site = c.drainage.site.toLowerCase();
  if (c.configuration === "VV_Dual_Lumen") return { key: "rij_dual", pts: ROUTE_RIJ_DUAL, tip: 0.93 };
  if (site.includes("atrium")) return { key: "ra", pts: ROUTE_RA_CENTRAL, tip: 1 };
  if (site.includes("jugular")) return { key: "rij", pts: ROUTE_RIJ, tip: 0.9 };
  const intra = c.drainage.tip.toLowerCase().includes("intrahepatic");
  if (site.includes("left femoral")) return { key: "fem_vein_l", pts: ROUTE_L_FEM_VEIN, tip: intra ? 0.82 : 0.96 };
  return { key: "fem_vein", pts: ROUTE_FEM_VEIN, tip: intra ? 0.8 : 0.96 };
}

/** Second drainage cannula (Y onto the venous line). */
function drainage2Route(c2: CannulaOut): Route {
  const site = c2.site.toLowerCase();
  if (site.includes("jugular")) return { key: "rij", pts: ROUTE_RIJ, tip: 0.72 };
  if (site.includes("left femoral")) return { key: "fem_vein_l", pts: ROUTE_L_FEM_VEIN, tip: 0.55 };
  return { key: "fem_vein", pts: ROUTE_FEM_VEIN, tip: 0.55 };
}

function returnRoute(c: ECMOCircuitMap["cannulae"]): Route | null {
  const site = c.ret.site.toLowerCase();
  if (c.configuration === "VV_Dual_Lumen") return null;
  if (site.includes("axillary")) return { key: "axillary", pts: ROUTE_R_AXILLARY, tip: 0.8 };
  if (site.includes("aorta")) return { key: "aorta", pts: ROUTE_AORTA_CENTRAL, tip: 0.95 };
  if (site.includes("jugular")) return { key: "rij", pts: ROUTE_RIJ, tip: 0.85 };
  if (site.includes("left femoral vein")) return { key: "fem_vein_l", pts: ROUTE_L_FEM_VEIN, tip: 0.99 };
  if (site.includes("femoral vein")) return { key: "fem_vein", pts: ROUTE_FEM_VEIN, tip: 0.8 };
  if (site.includes("right femoral")) return { key: "fem_art_r", pts: ROUTE_R_FEM_ART, tip: 0.86 };
  return { key: "fem_art", pts: ROUTE_L_FEM_ART, tip: 0.86 };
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

// ------------------------------------------------------------------ patient layer (anatomy coordinates, 320 x 520)
function AnatomyLayer({ ecmo, map, onPop }: { ecmo: ECMOStatus; map: ECMOCircuitMap; onPop: (k: PopKind, e: React.MouseEvent) => void }) {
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
  const rightLeg = c.ret.site.toLowerCase().includes("right femoral");
  const d2Route = c.drainage2 ? drainage2Route(c.drainage2) : null;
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
    <g aria-label="Patient cannulation map">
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
      {[L_ILIAC_ART, R_ILIAC_ART].map((leg, i) => {
        const cannulated = (i === 1) === rightLeg;
        return (
          <g key={i}>
            <path d={d(slice(leg, 0, 0.72))} stroke={lower} strokeWidth={5} fill="none" strokeLinecap="round" />
            <path d={d(slice(leg, 0.72, 1))} stroke={cannulated ? legL : lower} strokeWidth={5} fill="none" strokeLinecap="round" strokeDasharray={cannulated && ischemic ? "4 3" : undefined} />
          </g>
        );
      })}
      <path d={d(L_ILIAC_VEIN)} stroke={venousColor} strokeWidth={5} fill="none" strokeLinecap="round" opacity={0.9} />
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
          <Badge x={316} anchor="end" y={232} lines={["LV vent (microaxial pump)", `${fmt(c.vent_limb_flow_lpm, 1)} L/min`]} tone="#a1a1aa" />
        </g>
      )}
      {ecmo.surgical_vent && <SurgicalVentCannula vent={ecmo.surgical_vent} />}
      {c.vent_limb === "v_av" && (
        <g>
          <CannulaPath route={{ key: "rij", pts: ROUTE_RIJ, tip: 0.85 }} t={0.85} color={returnColor} width={4} label="V-AV venous return limb" />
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
      {c.drainage2 && d2Route && (
        <g>
          <CannulaPath route={d2Route} t={tipT(d2Route, c.drainage2)} color={venousColor} width={4} label="Second drainage cannula tip" onTip={(e) => onPop("tip-drain2", e)} />
          <Badge
            x={d2Route.key === "rij" ? 4 : 316}
            anchor={d2Route.key === "rij" ? "start" : "end"}
            y={d2Route.key === "rij" ? 20 : 300}
            lines={[`${c.drainage2.size_fr} Fr 2nd drainage`, c.drainage2.tip]}
            tone="#93c5fd"
            onClick={(e) => onPop("tip-drain2", e)}
          />
        </g>
      )}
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
          y={retOnLeft ? (isVV ? 96 : rRoute.key === "fem_art_r" ? 330 : 150) : 392}
          lines={retLabel}
          tone="#fca5a5"
          onClick={(e) => onPop("tip-return", e)}
        />
      )}

      {/* distal perfusion cannula on the cannulated leg */}
      {c.dpc && c.dpc.present && (
        <g className="cursor-pointer" onClick={(e) => onPop("dpc", e)} role="button" aria-label="Distal perfusion cannula">
          <path d={rightLeg ? "M138 446 L128 452 L134 470" : "M196 446 L206 452 L200 470"} stroke={c.dpc.patent ? returnColor : "#52525b"} strokeWidth={3} fill="none" strokeDasharray={c.dpc.patent ? undefined : "3 2"} />
          <circle cx={rightLeg ? 134 : 200} cy={470} r={5} fill={c.dpc.patent ? returnColor : "#3f3f46"} stroke="#fafafa" strokeWidth={1.2} />
        </g>
      )}
      {nirs != null && (
        <Badge
          x={rightLeg ? 4 : 236}
          y={455}
          lines={[`${rightLeg ? "R" : "L"} leg NIRS ${Math.round(nirs)}%`, c.dpc?.present ? `DPC ${c.dpc.size_fr} Fr ${c.dpc.patent ? "patent" : "occluded"}` : "no DPC"]}
          tone={ischemic ? "#f87171" : nirs < 55 ? "#fde047" : "#86efac"}
          onClick={c.dpc?.present ? (e) => onPop("dpc", e) : undefined}
        />
      )}

    </g>
  );
}
// ------------------------------------------------------------------ values view: circuit as a list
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

// ------------------------------------------------------------------ surgical LV vent (VA): cannula from the left heart / PA to the venous line
/** Intracardiac course (tip first) and skin exit of each vent site, in patient-layer coordinates. */
const VENT_GEOMETRY: Record<VentSite, { inside: Pt[]; skin: Pt; label: string }> = {
  lv_apex: { inside: [[172, 186], [184, 197]], skin: [204, 222], label: "LV apex vent" },
  rspv_lv: { inside: [[174, 190], [160, 180], [146, 172], [138, 192], [156, 212]], skin: [190, 228], label: "RSPV → LV vent" },
  la: { inside: [[160, 172], [146, 170], [138, 192], [156, 212]], skin: [190, 228], label: "LA vent (RSPV)" },
  pa: { inside: [[168, 164], [192, 172], [196, 206]], skin: [200, 228], label: "PA vent" },
};
const VENT_LANE_X = 352; // runs down just left of the console housing
const VENT_Y: Pt = [520, 565]; // on the drainage line below P ven (x = PX, the console centre line)

function ventTube(site: VentSite): Pt[] {
  const [sx, sy] = VENT_GEOMETRY[site].skin;
  return [[sx, sy + OY], [VENT_LANE_X, sy + OY], [VENT_LANE_X, VENT_Y[1]], VENT_Y];
}

function SurgicalVentCannula({ vent }: { vent: SurgicalVentStatus }) {
  const g = VENT_GEOMETRY[vent.site];
  const pts = [...g.inside, g.skin];
  const tone = vent.suction ? "#f87171" : vent.flow_lpm < 0.5 && vent.open_pct > 0 && vent.inserting_s == null && vent.revision_s == null ? "#fde047" : "#e4e4e7";
  const state = vent.inserting_s != null ? `placing ${Math.round(vent.inserting_s)} s` : vent.revision_s != null ? `revision ${Math.round(vent.revision_s)} s`
    : vent.open_pct <= 0 ? "clamped" : `${fmt(vent.flow_lpm, 1)} L/min · clamp ${vent.open_pct}%`;
  return (
    <g aria-label={`Surgical vent ${vent.site_label}`}>
      <path d={d(pts)} stroke="#d4d4d8" strokeWidth={4} fill="none" strokeLinejoin="round" opacity={vent.inserting_s != null ? 0.4 : 1} />
      <path d={d(pts)} stroke="#b91c1c" strokeWidth={2} fill="none" strokeLinejoin="round" opacity={vent.inserting_s != null ? 0.4 : 1} />
      <circle cx={g.inside[0][0]} cy={g.inside[0][1]} r={2.8} fill={vent.suction ? "#f87171" : "#fafafa"}>
        {vent.suction && <animate attributeName="r" values="2;4;2" dur="0.4s" repeatCount="indefinite" />}
      </circle>
      <Badge x={316} anchor="end" y={262} lines={[`${g.label} ${vent.size_fr} Fr`, state, ...(vent.suction ? ["SUCTION"] : [])]} tone={tone} />
    </g>
  );
}

// ------------------------------------------------------------------ connected circuit: tubing, ports, integrated pump-oxygenator
const OY = 40; // the patient layer is drawn 40 px down to leave room for the tubing lanes above the head
const VIEW_W = 664;
const VIEW_H = 620;
// Integrated pump-oxygenator: diamond housing centred on the console.
const PX = 520;
const PY = 350;
const PH = 95; // half diagonal of the housing
const OUTLET: Pt = [PX, 238]; // top red connector (oxygenated blood out)
const INLET: Pt = [PX, 462]; // bottom red connector (drainage blood in, straight into the pump head)

/** Drainage tubing, in flow order: skin entry -> pump inlet. */
function drainageTube(key: SiteKey): Pt[] {
  const down: Pt[] = [[652, 12], [652, 590], [PX, 590], INLET]; // top lane round the right of the console
  switch (key) {
    case "rij":
    case "rij_dual":
      return [[141, 84 + OY], [110, 66 + OY], [110, 12], ...down];
    case "ra":
      return [[112, 196 + OY], [96, 180 + OY], [96, 12], ...down];
    case "fem_vein_l":
      return [[188, 480 + OY], [188, 590], [PX, 590], INLET];
    default:
      return [[122, 480 + OY], [122, 590], [PX, 590], INLET];
  }
}

/** Return tubing, in flow order: oxygenator outlet -> skin entry. */
function returnTube(key: SiteKey): Pt[] {
  const leftDown: Pt[] = [OUTLET, [PX, 150], [372, 150], [372, 575]]; // femoral returns drop down the left of the console
  switch (key) {
    case "rij":
    case "rij_dual":
      return [OUTLET, [PX, 26], [122, 26], [122, 70 + OY], [141, 84 + OY]];
    case "aorta":
      return [OUTLET, [PX, 26], [240, 26], [240, 130 + OY], [214, 150 + OY]];
    case "axillary":
      return [OUTLET, [PX, 26], [70, 26], [70, 120 + OY], [92, 134 + OY]];
    case "fem_vein":
      return [...leftDown, [138, 575], [138, 488 + OY], [126, 480 + OY]];
    case "fem_vein_l":
      return [...leftDown, [204, 575], [204, 488 + OY], [190, 480 + OY]];
    case "fem_art_r":
      return [...leftDown, [152, 575], [152, 450 + OY], [138, 440 + OY]];
    default:
      return [...leftDown, [228, 575], [228, 450 + OY], [196, 440 + OY]];
  }
}

/** V-AV: a Y off the return line up to the right internal jugular. */
const VENT_TUBE: Pt[] = [[PX, 150], [PX, 44], [118, 44], [118, 70 + OY], [141, 84 + OY]];

function longestSegmentMid(pts: Pt[]): { x: number; y: number; vertical: boolean } {
  let best = 0;
  let mid = { x: pts[0][0], y: pts[0][1], vertical: false };
  for (let i = 1; i < pts.length; i++) {
    const l = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
    if (l > best) {
      best = l;
      mid = { x: (pts[i][0] + pts[i - 1][0]) / 2, y: (pts[i][1] + pts[i - 1][1]) / 2, vertical: Math.abs(pts[i][0] - pts[i - 1][0]) < 1 };
    }
  }
  return mid;
}

/** Label riding beside a tube: above a horizontal run, rotated beside a vertical one. */
function TubeLabel({ at, text, tone }: { at: { x: number; y: number; vertical: boolean }; text: string; tone: string }) {
  if (at.vertical) {
    const x = at.x > 600 ? at.x + 13 : at.x - 9; // outside the console on the right-hand run
    return (
      <text x={x} y={at.y} fontSize={8} fill={tone} textAnchor="middle" transform={`rotate(-90 ${x} ${at.y})`}>
        {text}
      </text>
    );
  }
  return (
    <text x={at.x} y={at.y > 560 || at.y < 40 ? at.y + 18 : at.y - 8} fontSize={8} fill={tone} textAnchor="middle">
      {text}
    </text>
  );
}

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

function Clamp({ x, y, closed, vertical }: { x: number; y: number; closed: boolean; vertical?: boolean }) {
  const c = closed ? "#ef4444" : "#71717a";
  return (
    <g transform={`translate(${x} ${y}) rotate(${vertical ? 90 : 0})`}>
      <path d={closed ? "M-7 -9 L0 -2 L7 -9 M-7 9 L0 2 L7 9" : "M-7 -12 L0 -6 L7 -12 M-7 12 L0 6 L7 12"} stroke={c} strokeWidth={2.2} fill="none" strokeLinecap="round" />
    </g>
  );
}

/** A length of PVC tubing: clear wall, blood inside, moving cells while there is flow. */
function Tubing({ pts, color, flowing, dur, label, onClick, shake }: { pts: Pt[]; color: string; flowing: boolean; dur: string; label: string; onClick?: (e: React.MouseEvent) => void; shake?: boolean }) {
  const path = d(pts);
  return (
    <g className={onClick ? "cursor-pointer" : undefined} onClick={onClick} role={onClick ? "button" : undefined} aria-label={label}>
      <path d={path} stroke="transparent" strokeWidth={16} fill="none" />
      <path d={path} stroke="#e4e4e7" strokeOpacity={0.55} strokeWidth={9} fill="none" strokeLinejoin="round" strokeLinecap="round" />
      <path d={path} stroke={color} strokeWidth={6} fill="none" strokeLinejoin="round" strokeLinecap="round">
        {shake && <animateTransform attributeName="transform" type="translate" values="0 0;0 1.5;0 -1.5;0 0" dur="0.25s" repeatCount="indefinite" />}
      </path>
      {flowing && (
        <path d={path} stroke="#fafafa" strokeOpacity={0.35} strokeWidth={2} fill="none" strokeDasharray="2 14" strokeLinecap="round">
          <animate attributeName="stroke-dashoffset" values="32;0" dur={dur} repeatCount="indefinite" />
        </path>
      )}
    </g>
  );
}

/** CRRT machine in line: access from the post-oxygenator line, return into the pre-oxygenator luer. */
function CrrtLimb({ crrt, color }: { crrt: NonNullable<ECMOCircuitMap["crrt"]>; color: string }) {
  const running = crrt.state === "running" && crrt.blood_flow_lpm > 0;
  const ACCESS = `M${PX} 206 L392 206 L392 470 L400 470`;
  const RETURN = "M455 440 L455 382";
  const edge = crrt.alarm ? "#f87171" : "#2dd4bf";
  const flow = (p: string, dur: string) =>
    running ? (
      <path d={p} stroke="#fafafa" strokeOpacity={0.4} strokeWidth={1.5} fill="none" strokeDasharray="2 10" strokeLinecap="round">
        <animate attributeName="stroke-dashoffset" values="24;0" dur={dur} repeatCount="indefinite" />
      </path>
    ) : null;
  return (
    <g aria-label="CRRT connected to the ECMO circuit">
      <path d={ACCESS} stroke={color} strokeWidth={4} fill="none" strokeLinejoin="round" />
      <path d={ACCESS} stroke={edge} strokeOpacity={0.55} strokeWidth={1} fill="none" strokeDasharray="3 3" transform="translate(-3.5 -3.5)" />
      {flow(ACCESS, "2.4s")}
      <path d={RETURN} stroke={color} strokeWidth={4} fill="none" />
      {flow(RETURN, "1.6s")}
      <circle cx={PX} cy={206} r={3.5} fill="#fafafa" stroke={edge} strokeWidth={1.5} />
      <circle cx={455} cy={381} r={3.5} fill="#fafafa" stroke={edge} strokeWidth={1.5} />
      <text x={398} y={200} fontSize={7.5} fill="#5eead4">CRRT access {crrt.p_access > 0 ? "+" : ""}{fmt(crrt.p_access)}</text>
      <text x={451} y={404} fontSize={7.5} fill="#5eead4" textAnchor="end">CRRT</text>
      <text x={451} y={413} fontSize={7.5} fill="#5eead4" textAnchor="end">return</text>
      <text x={451} y={422} fontSize={7.5} fill="#5eead4" textAnchor="end">+{fmt(crrt.p_return)}</text>
      <rect x={400} y={440} width={66} height={60} rx={6} fill="#042f2e" stroke={edge} strokeWidth={crrt.alarm ? 2.5 : 1.5} />
      <text x={433} y={455} fontSize={8.5} fill="#ccfbf1" textAnchor="middle" fontWeight={700}>CRRT</text>
      <rect x={413} y={460} width={40} height={8} rx={2} fill={color} stroke="#5eead4" strokeWidth={0.8} />
      <text x={433} y={480} fontSize={7.5} fill="#ccfbf1" textAnchor="middle" fontFamily="ui-monospace, monospace">{crrt.modality}</text>
      <text x={433} y={492} fontSize={7.5} fill="#ccfbf1" textAnchor="middle" fontFamily="ui-monospace, monospace">
        {running ? `${Math.round(crrt.blood_flow_lpm * 1000)} mL/min` : crrt.state.replace("_", " ")}
      </text>
    </g>
  );
}

const diamond = (h: number) => `M${PX} ${PY - h} L${PX + h} ${PY} L${PX} ${PY + h} L${PX - h} ${PY} Z`;

/** Generic integrated pump-oxygenator on its console (no manufacturer styling or marks). */
function PumpOxygenator({ ecmo, map, onPop }: { ecmo: ECMOStatus; map: ECMOCircuitMap; onPop: (k: PopKind, e: React.MouseEvent) => void }) {
  const n = map.nodes;
  const pre = so2Color(n.venous_so2);
  const post = so2Color(n.post_so2 ?? n.venous_so2);
  const spinDur = n.pump_rpm > 0 ? Math.max(0.15, 600 / n.pump_rpm) : 0;
  const exchanging = n.exchange_remaining_s > 0;
  const pumpAlert = n.air || n.cavitation;
  return (
    <g>
      <defs>
        <linearGradient id="ecm-bundle" x1="0" y1="1" x2="0" y2="0">
          <stop offset="0%" stopColor={pre} />
          <stop offset="100%" stopColor={post} />
        </linearGradient>
        <pattern id="ecm-fibres" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="5" stroke="#7f1d1d" strokeOpacity={0.22} strokeWidth={1.2} />
        </pattern>
        <linearGradient id="ecm-steel" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#f4f4f5" />
          <stop offset="45%" stopColor="#a1a1aa" />
          <stop offset="55%" stopColor="#d4d4d8" />
          <stop offset="100%" stopColor="#71717a" />
        </linearGradient>
        <mask id="ecm-band-mask">
          <rect x={410} y={334} width={222} height={32} fill="#fff" />
          {[470, 520, 570].map((x) => (
            <ellipse key={x} cx={x} cy={350} rx={17} ry={9} fill="#000" />
          ))}
        </mask>
      </defs>

      {/* console */}
      <rect x={382} y={140} width={260} height={382} rx={14} fill="#1f1f23" stroke="#52525b" strokeWidth={1.5} />
      {/* second oxygenator spliced in parallel: drawn behind the main unit, sharing its inlet and outlet */}
      {(ecmo.oxygenator_count ?? 1) > 1 && (
        <g pointerEvents="none">
          <path d={`M${PX - 66} ${PY - 66} L${PX - 4} ${PY - 4} L${PX - 66} ${PY + 58} L${PX - 128} ${PY - 4} Z`} fill="url(#ecm-bundle)" fillOpacity={0.5} stroke="#dc2626" strokeWidth={6} strokeLinejoin="round" />
          <path d={`M${PX - 66} ${PY + 58} L${PX - 66} ${PY + 76} L${PX} ${PY + 76}`} stroke="#dc2626" strokeWidth={4} fill="none" />
          <path d={`M${PX - 66} ${PY - 66} L${PX - 66} ${PY - 96} L${PX} ${PY - 96}`} stroke="#dc2626" strokeWidth={4} fill="none" />
          <text x={PX - 66} y={PY + 2} fontSize={7.5} fill="#fafafa" textAnchor="middle" fontWeight={700}>OXY B</text>
        </g>
      )}
      <g fontFamily="ui-monospace, monospace">
        <rect x={390} y={150} width={118} height={30} rx={4} fill="#09090b" stroke={(ecmo.flow_per_oxygenator_lpm ?? 0) > (ecmo.rated_flow_lpm ?? 7) ? "#ef4444" : "#52525b"} />
        <text x={396} y={162} fontSize={7.5} fill="#a1a1aa">{(ecmo.oxygenator_count ?? 1) > 1 ? "2 oxygenators, parallel" : "1 oxygenator"}</text>
        <text x={396} y={174} fontSize={8.5} fill={(ecmo.flow_per_oxygenator_lpm ?? 0) > (ecmo.rated_flow_lpm ?? 7) ? "#f87171" : "#e4e4e7"} fontWeight={700}>
          {fmt(ecmo.flow_per_oxygenator_lpm ?? ecmo.flow_lpm, 1)} / {fmt(ecmo.rated_flow_lpm ?? 7, 0)} L/min rated
        </text>
      </g>
      <rect x={462} y={292} width={116} height={176} rx={8} fill="#0a0a0a" stroke="#27272a" />
      {Array.from({ length: 9 }, (_, i) => (
        <line key={i} x1={548} x2={574} y1={300 + i * 7} y2={300 + i * 7} stroke="#27272a" strokeWidth={2} />
      ))}
      <text x={390} y={514} fontSize={7.5} fill="#71717a">pump-oxygenator console</text>

      {/* sweep gas blender */}
      <g fontFamily="ui-monospace, monospace">
        <rect x={584} y={166} width={54} height={56} rx={5} fill="#09090b" stroke="#a3e635" strokeOpacity={0.6} />
        <text x={611} y={178} fontSize={7.5} fill="#bef264" textAnchor="middle">sweep</text>
        <text x={611} y={194} fontSize={10} fill="#ecfccb" textAnchor="middle" fontWeight={700}>{fmt(ecmo.sweep_lpm, 1)}</text>
        <text x={611} y={204} fontSize={7} fill="#a3e635" textAnchor="middle">L/min</text>
        <text x={611} y={216} fontSize={8} fill="#ecfccb" textAnchor="middle">FdO₂ {fmt(ecmo.fio2, 2)}</text>
      </g>
      <path d="M611 222 L611 290 L580 310" stroke="#a3e635" strokeWidth={2.5} fill="none" strokeDasharray="4 3">
        {ecmo.sweep_lpm > 0 && <animate attributeName="stroke-dashoffset" values="14;0" dur="0.8s" repeatCount="indefinite" />}
      </path>
      {/* gas exhaust */}
      <path d="M486 412 L476 426" stroke="#a3e635" strokeOpacity={0.5} strokeWidth={2.5} strokeDasharray="3 2">
        <title>sweep gas exhaust</title>
      </path>

      {/* heater-exchanger water lines */}
      <path d="M479 296 H444" stroke="#60a5fa" strokeWidth={3} />
      <path d="M471 304 H444" stroke="#fb923c" strokeWidth={3} />
      <text x={440} y={296} fontSize={7} fill="#a1a1aa" textAnchor="end">heater-</text>
      <text x={440} y={306} fontSize={7} fill="#a1a1aa" textAnchor="end">exchanger</text>

      {/* housing: red diamond frame with a clear shell */}
      {n.clot && (
        <path d={diamond(PH + 9)} fill="none" stroke="#ef4444" strokeWidth={3} strokeLinejoin="round">
          <animate attributeName="opacity" values="1;0.3;1" dur="1.2s" repeatCount="indefinite" />
        </path>
      )}
      <path d={diamond(PH)} className="cursor-pointer" onClick={(e) => onPop("oxygenator", e)} fill="#e2e8f0" fillOpacity={0.1} stroke="#dc2626" strokeWidth={12} strokeLinejoin="round" strokeDasharray={exchanging ? "14 8" : undefined} />
      <path d={diamond(PH - 7)} fill="none" stroke="#fecaca" strokeOpacity={0.45} strokeWidth={1} strokeLinejoin="round" />
      <path d={diamond(PH - 3)} fill="none" stroke="#7f1d1d" strokeOpacity={0.6} strokeWidth={1} strokeLinejoin="round" />

      {/* fibre bundle (oxygenator): click for oxygenator actions */}
      <g className="cursor-pointer" onClick={(e) => onPop("oxygenator", e)} role="button" aria-label="Oxygenator">
        {/* clear shell between frame and bundle */}
        <path d={diamond(PH - 6)} fill="#e2e8f0" fillOpacity={0.16} />
        {/* hollow-fibre mat: pale, tinted by the blood passing through it (pre at the bottom, post at the top) */}
        <path d={diamond(70)} fill="#f5f5f4" fillOpacity={0.85} stroke="#f8fafc" strokeOpacity={0.7} strokeWidth={1.2} strokeLinejoin="round" />
        <path d={diamond(70)} fill="url(#ecm-bundle)" fillOpacity={0.62} />
        <path d={diamond(70)} fill="url(#ecm-fibres)" />
        <path d={diamond(62)} fill="none" stroke="#fff" strokeOpacity={0.35} strokeWidth={0.8} strokeLinejoin="round" />
        <path d={`M${PX - 52} ${PY - 18} L${PX} ${PY - 70} L${PX + 18} ${PY - 52}`} stroke="#fff" strokeOpacity={0.35} strokeWidth={2} fill="none" />
        {n.clot && [[492, 324], [510, 330], [531, 322], [549, 328], [520, 316], [500, 380], [540, 384]].map(([cx, cy], i) => <circle key={i} cx={cx} cy={cy} r={3.6} fill="#1c1917" opacity={0.85} />)}
        <rect x={PX - 30} y={292} width={60} height={18} rx={4} fill={n.delta_p > 50 ? "#dc2626" : "#09090b"} fillOpacity={0.9} stroke="#fafafa" strokeOpacity={0.4} />
        <text x={PX} y={305} fontSize={10} fill="#fafafa" textAnchor="middle" fontFamily="ui-monospace, monospace" fontWeight={700}>ΔP {fmt(n.delta_p)}</text>
        {exchanging && <text x={PX} y={384} fontSize={8} fill="#fde047" textAnchor="middle" fontWeight={700}>{ecmo.exchange_kind === "splice" ? "SPLICING 2ND" : ecmo.exchange_kind === "cannula" ? "CANNULA SWITCH" : "EXCHANGE"} {fmt(n.exchange_remaining_s)} s</text>}
        {n.clot && !exchanging && <text x={PX} y={384} fontSize={8} fill="#fecaca" textAnchor="middle" fontWeight={700}>CLOT / FIBRIN</text>}
      </g>

      {/* metal holder band with three windows, clipped to the console */}
      <g pointerEvents="none">
      <g mask="url(#ecm-band-mask)">
        <rect x={414} y={337} width={214} height={26} rx={7} fill="url(#ecm-steel)" stroke="#52525b" strokeWidth={0.8} />
      </g>
      {[470, 520, 570].map((x) => (
        <ellipse key={x} cx={x} cy={350} rx={17} ry={9} fill="none" stroke="#71717a" strokeWidth={1} />
      ))}
      {[421, 619].map((x) => (
        <circle key={x} cx={x} cy={350} r={2.5} fill="#3f3f46" />
      ))}
      <rect x={624} y={339} width={16} height={22} rx={6} fill="#facc15" stroke="#a16207" strokeWidth={0.8} />
      </g>

      {/* integrated centrifugal pump head at the inlet corner */}
      <g className="cursor-pointer" onClick={(e) => onPop("pump", e)} role="button" aria-label="Centrifugal pump">
        <circle cx={PX} cy={412} r={22} fill="#f1f5f9" fillOpacity={0.15} stroke={pumpAlert ? "#ef4444" : "#e2e8f0"} strokeWidth={pumpAlert ? 2.5 : 1.5} />
        <circle cx={PX} cy={412} r={16} fill={pre} opacity={0.9} />
        <g>
          {[0, 60, 120, 180, 240, 300].map((a) => (
            <path key={a} d={`M${PX} 412 q6 -6 3 -14`} stroke="#e4e4e7" strokeWidth={2} fill="none" transform={`rotate(${a} ${PX} 412)`} />
          ))}
          {spinDur > 0 && !n.air && <animateTransform attributeName="transform" type="rotate" from={`0 ${PX} 412`} to={`360 ${PX} 412`} dur={`${spinDur}s`} repeatCount="indefinite" />}
        </g>
        <circle cx={PX} cy={412} r={3} fill="#e4e4e7" />
        {n.air && [0, 1, 2].map((i) => <circle key={i} cx={PX - 8 + i * 7} cy={405 + (i % 2) * 8} r={3} fill="#fafafa" />)}
      </g>

      {/* red connectors */}
      <rect x={PX - 7} y={OUTLET[1]} width={14} height={20} rx={2} fill="#dc2626" stroke="#7f1d1d" />
      <rect x={PX - 7} y={442} width={14} height={INLET[1] - 442} rx={2} fill="#dc2626" stroke="#7f1d1d" />

      {/* pre-oxygenator pressure port on the housing */}
      <Port x={566} y={396} label="P int" value={`${fmt(n.p_int)} mmHg`} tone="#e4e4e7" side="right" />

      {/* console display */}
      <g className="cursor-pointer" onClick={(e) => onPop("pump", e)} fontFamily="ui-monospace, monospace">
        <rect x={548} y={432} width={88} height={74} rx={5} fill="#09090b" stroke={pumpAlert ? "#ef4444" : "#38bdf8"} strokeOpacity={0.7} />
        <text x={556} y={448} fontSize={10} fill="#e0f2fe" fontWeight={700}>{fmt(n.pump_rpm)} rpm</text>
        <text x={556} y={462} fontSize={10} fill="#e0f2fe">{fmt(n.pump_flow_lpm, 2)} L/min</text>
        <text x={556} y={478} fontSize={8.5} fill="#a1a1aa">SpreO₂</text>
        <text x={630} y={478} fontSize={9} fill={pre} textAnchor="end" fontWeight={700}>{pct(n.venous_so2)}</text>
        <text x={556} y={492} fontSize={8.5} fill="#a1a1aa">SpostO₂</text>
        <text x={630} y={492} fontSize={9} fill={post} textAnchor="end" fontWeight={700}>{pct(n.post_so2)}</text>
        {pumpAlert && <text x={592} y={503} fontSize={7.5} fill="#f87171" textAnchor="middle" fontWeight={700}>{n.air ? "AIR IN PUMP" : "CAVITATION"}</text>}
      </g>
    </g>
  );
}

function ConnectedMap({ ecmo, map, onPop }: { ecmo: ECMOStatus; map: ECMOCircuitMap; onPop: (k: PopKind, e: React.MouseEvent) => void }) {
  const n = map.nodes;
  const c = map.cannulae;
  const pre = so2Color(n.venous_so2 ?? map.mixed_venous_so2);
  const post = so2Color(n.return_so2 ?? n.post_so2);
  const flowing = n.pump_flow_lpm > 0.2 && !ecmo.clamped;
  const dKey = drainageRoute(c).key;
  const rKey: SiteKey = c.configuration === "VV_Dual_Lumen" ? "rij_dual" : (returnRoute(c)?.key ?? "fem_art");
  const drain = drainageTube(dKey);
  const ret = returnTube(rKey);
  const dMid = longestSegmentMid(drain);
  const rMid = longestSegmentMid(ret);
  // Crop the empty tubing lanes above the head when no line runs over the top.
  const drain2 = c.drainage2 ? drainageTube(drainage2Route(c.drainage2).key) : [];
  const top = [drain, ret, drain2].some((t) => t.some((p) => p[1] < 50)) || c.vent_limb === "v_av" ? 0 : 46;
  return (
    <svg viewBox={`0 ${top} ${VIEW_W} ${VIEW_H - top}`} className="h-full w-full" role="img" aria-label="ECMO patient connected to the circuit">
      <defs>
        <marker id="ecm-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
          <path d="M0 0 L10 5 L0 10 z" fill="#fca5a5" />
        </marker>
        <radialGradient id="ecm-water">
          <stop offset="0%" stopColor="#fde68a" stopOpacity="0.9" />
          <stop offset="100%" stopColor="#fde68a" stopOpacity="0" />
        </radialGradient>
      </defs>

      <PumpOxygenator ecmo={ecmo} map={map} onPop={onPop} />
      <g transform={`translate(0 ${OY})`}>
        <AnatomyLayer ecmo={ecmo} map={map} onPop={onPop} />
      </g>

      {/* external tubing from the cannulae to the pump-oxygenator and back */}
      {c.vent_limb === "v_av" && (
        <g>
          <Tubing pts={VENT_TUBE} color={post} flowing={flowing} dur="2.2s" label="V-AV limb" />
          <circle cx={PX} cy={150} r={5} fill="#fafafa" stroke="#71717a" />
        </g>
      )}
      <Tubing pts={drain} color={pre} flowing={flowing} dur="2.4s" label="Drainage line" onClick={(e) => onPop("venous", e)} shake={n.chatter} />
      {c.drainage2 && (() => {
        const t2 = drainageTube(drainage2Route(c.drainage2).key);
        return (
          <g>
            <Tubing pts={t2} color={pre} flowing={flowing} dur="2.6s" label="Second drainage line" onClick={(e) => onPop("tip-drain2", e)} shake={n.chatter} />
            <circle cx={t2[0][0]} cy={t2[0][1]} r={3.5} fill="#fafafa" stroke="#52525b" />
            <circle cx={PX} cy={590} r={4.5} fill="#fafafa" stroke="#52525b" />
            <text x={PX + 8} y={603} fontSize={7.5} fill="#a1a1aa">Y: drainage cannulae join</text>
          </g>
        );
      })()}
      {ecmo.surgical_vent && (() => {
        const v = ecmo.surgical_vent;
        const tube = ventTube(v.site);
        const live = flowing && v.flow_lpm > 0.05;
        return (
          <g>
            <Tubing pts={tube} color={so2Color(map.upper_body_so2)} flowing={live} dur="2.8s" label="Vent line" shake={v.suction} />
            <Clamp x={VENT_LANE_X} y={420} closed={v.open_pct <= 0 || v.revision_s != null} vertical />
            <Port x={VENT_LANE_X} y={365} label={`Vent flow · clamp ${v.open_pct}%`} value={`${fmt(v.flow_lpm, 2)} L/min`} tone={v.suction ? "#f87171" : v.flow_lpm < 0.5 && v.open_pct > 0 ? "#fde047" : "#e4e4e7"} side="left" />
            <path d={`M${VENT_Y[0] - 7} ${VENT_Y[1] - 6} L${VENT_Y[0]} ${VENT_Y[1]} L${VENT_Y[0] - 7} ${VENT_Y[1] + 6}`} stroke="#fafafa" strokeWidth={1.5} fill="none" />
            <circle cx={VENT_Y[0]} cy={VENT_Y[1]} r={4.5} fill="#fafafa" stroke="#52525b" />
            <text x={VENT_Y[0] + 10} y={VENT_Y[1] + 3} fontSize={7.5} fill="#a1a1aa">Y: vent joins drainage</text>
          </g>
        );
      })()}
      <Tubing pts={ret} color={post} flowing={flowing} dur="2.4s" label="Return line" onClick={(e) => onPop("tip-return", e)} />
      <circle cx={drain[0][0]} cy={drain[0][1]} r={3.5} fill="#fafafa" stroke="#52525b" />
      <circle cx={ret[ret.length - 1][0]} cy={ret[ret.length - 1][1]} r={3.5} fill="#fafafa" stroke="#52525b" />
      <TubeLabel at={dMid} text="drainage line" tone="#93c5fd" />
      <TubeLabel at={rMid} text="return line" tone="#fca5a5" />

      {/* drainage line: clamp and venous pressure */}
      <Clamp x={PX} y={490} closed={ecmo.clamped} vertical />
      <Port x={PX} y={540} label="P ven" value={`${fmt(n.venous_p)} mmHg`} tone={n.chatter ? "#f87171" : "#93c5fd"} />
      {n.chatter && <text x={PX + 14} y={568} fontSize={8} fill="#f87171" fontWeight={700}>LINE CHATTER</text>}

      {/* return line: post-oxygenator pressure, CRRT tap, flow probe, clamp */}
      <Port x={PX} y={226} label="P post" value={`${fmt(n.p_post)} mmHg`} tone="#fca5a5" side="left" />
      {map.crrt && <CrrtLimb crrt={map.crrt} color={post} />}
      <rect x={PX - 10} y={178} width={20} height={16} rx={3} fill="#27272a" stroke="#a1a1aa" />
      <text x={PX + 14} y={184} fontSize={7} fill="#a1a1aa">flow probe</text>
      <text x={PX + 14} y={195} fontSize={9} fill="#fafafa" fontFamily="ui-monospace, monospace">{fmt(n.pump_flow_lpm, 1)} L/min</text>
      <Clamp x={PX} y={164} closed={ecmo.clamped} vertical />

      {ecmo.clamped && <text x={VIEW_W / 2} y={612} fontSize={10} fill="#f87171" textAnchor="middle" fontWeight={700}>LINES CLAMPED</text>}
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
  const [changing, setChanging] = useState(false);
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
          <div className="text-sm text-white/70">
            {(ecmo.oxygenator_count ?? 1) > 1 ? "Two oxygenators in parallel: " : ""}
            {fmt(ecmo.flow_per_oxygenator_lpm ?? ecmo.flow_lpm, 1)} L/min through {(ecmo.oxygenator_count ?? 1) > 1 ? "each" : "the membrane"}, rated {fmt(ecmo.rated_flow_lpm ?? 7, 0)} L/min
            {(ecmo.flow_per_oxygenator_lpm ?? 0) > (ecmo.rated_flow_lpm ?? 7) ? " (above rated flow: blood leaves before it is fully oxygenated)." : "."}
          </div>
          <Btn onClick={() => act(() => orderLab("ecmo_circuit_gas", true))} disabled={!connected}>
            Compare pre / post gases
          </Btn>
          {gas && v.o2_transfer_ml_min != null && (
            <div className="font-mono text-xs text-white/70">
              O₂ transfer ≈ {fmt(v.flow_lpm, 1)} L/min × (C<sub>post</sub> − C<sub>pre</sub>) × 10 = {fmt(v.o2_transfer_ml_min)} mL/min
            </div>
          )}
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
          <Btn onClick={() => act(() => ecmoCircuitAction("check_gas_supply"))} disabled={!connected}>
            Check sweep gas supply (blender, line, connections)
          </Btn>
          {n.exchange_remaining_s > 0 ? (
            <div className="text-sm text-yellow-300">{ecmo.exchange_kind === "splice" ? "Second oxygenator being spliced in" : "Exchange in progress"}: {fmt(n.exchange_remaining_s)} s off pump.</div>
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
          {changing ? (
            <CannulaChangeForm ecmo={ecmo} initial={c.dpc?.present ? "remove_dpc" : "add_dpc"} onDone={close} />
          ) : (
            <Btn onClick={() => setChanging(true)} disabled={!connected || !!c.procedure}>
              {c.dpc?.present ? "Remove DPC…" : "Place a DPC…"}
            </Btn>
          )}
        </>
      );
      break;
    }
    case "tip-drain2": {
      const c2 = c.drainage2;
      title = "Second drainage cannula";
      body = changing ? (
        <CannulaChangeForm ecmo={ecmo} initial="remove_second_drainage" onDone={close} />
      ) : (
        <>
          <div className="text-sm text-white/70">{c2 ? `${c2.size_fr} Fr, ${c2.site} → ${c2.tip}. Joins the venous line with a Y.` : "None."}</div>
          <Btn onClick={() => setChanging(true)} disabled={!connected || !!c.procedure}>Remove…</Btn>
        </>
      );
      break;
    }
    case "tip-venous":
    case "tip-return": {
      const which = pop.kind === "tip-venous" ? "venous" : "return";
      const can = which === "venous" ? c.drainage : c.ret;
      title = which === "venous" ? (c.configuration === "VV_Dual_Lumen" ? "Dual-lumen cannula" : "Drainage cannula") : "Return cannula";
      if (changing) {
        body = (
          <CannulaChangeForm
            ecmo={ecmo}
            initial={c.configuration === "VV_Dual_Lumen" ? "dual_lumen" : which === "venous" ? "exchange_drainage" : "exchange_return"}
            onDone={close}
          />
        );
        break;
      }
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
          <Btn onClick={() => setChanging(true)} disabled={!connected || !!c.procedure || !!ecmo.exchange_kind}>
            Exchange, resize or move…
          </Btn>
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
  const [view, setView] = useState<"picture" | "values">("picture");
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
  const configLabel = CONFIG_LABEL;

  return (
    <section
      aria-label="ECMO patient and circuit map"
      className={expanded ? "fixed inset-0 z-[55] overflow-auto bg-zinc-950 p-4" : "rounded-xl border border-white/10 bg-zinc-900/80 p-3"}
    >
      <div className="mb-2 flex items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-bold uppercase tracking-wider text-white/80">ECMO patient &amp; circuit map</h2>
          <div className="text-xs text-white/50">{configLabel[map.cannulae.configuration] ?? map.cannulae.configuration} · click a cannula tip, the tubing, the pump head, the fibre bundle or the DPC</div>
        </div>
        <button onClick={() => setExpanded((x) => !x)} className="rounded border border-white/20 px-3 py-1 text-sm text-white/80 hover:bg-white/10">
          {expanded ? "Dock" : "Expand"}
        </button>
      </div>
      <div className="mb-1 flex flex-wrap items-center gap-1 text-xs">
        <div role="tablist" aria-label="Circuit view" className="flex gap-1">
          {(["picture", "values"] as const).map((v) => (
            <button
              key={v}
              role="tab"
              aria-selected={view === v}
              onClick={() => setView(v)}
              className={`rounded px-2 py-1 ${view === v ? "bg-white/15 text-white" : "text-white/55 hover:bg-white/10"}`}
            >
              {v === "picture" ? "Patient + circuit" : "Values"}
            </button>
          ))}
        </div>
        <div className="ml-auto flex flex-wrap gap-x-3 font-mono text-[11px] text-white/70">
          <span>
            Upper body SO₂ <b style={{ color: so2Color(map.upper_body_so2) }} className="brightness-150">{pct(map.upper_body_so2)}</b>
          </span>
          <span>
            Lower body SO₂ <b style={{ color: so2Color(map.lower_body_so2) }} className="brightness-150">{pct(map.lower_body_so2)}</b>
          </span>
          <span>
            Mixed venous <b style={{ color: so2Color(map.mixed_venous_so2) }} className="brightness-150">{pct(map.mixed_venous_so2)}</b>
          </span>
        </div>
      </div>
      {map.cannulae.procedure && (
        <div className="mb-1">
          <CannulaProcedureBanner ecmo={ecmo} />
        </div>
      )}
      <div ref={wrap} className="relative" onClick={() => setPop(null)}>
        {view === "picture" ? (
          <div className={`rounded-lg bg-black/40 p-1 ${expanded ? "mx-auto h-[82vh] max-w-[1100px]" : ""}`}>
            <ConnectedMap ecmo={ecmo} map={map} onPop={openPop} />
          </div>
        ) : (
          <CircuitPane ecmo={ecmo} map={map} onPop={openPop} />
        )}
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
