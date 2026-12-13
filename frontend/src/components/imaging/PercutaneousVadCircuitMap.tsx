"use client";

import { useShallow } from "zustand/react/shallow";
import { so2Color } from "@/components/imaging/EcmoCircuitAndCannulaMap";
import type { PercutaneousLvadStatus, TemporaryVADStatus } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

/**
 * Patient and circuit picture for the percutaneous transseptal LA -> femoral artery pump. Left: the patient,
 * with the 21 Fr inflow cannula running from the right femoral vein up the IVC, the pump strapped to the
 * right thigh, the outflow line crossing to the left femoral artery cannula (and a distal perfusion
 * catheter if placed), and the infusate bag feeding the pump. Right: a zoomed atrial view showing where the
 * transseptal tip sits (left atrium, straddling the septum, or back in the right atrium) with the shunt it
 * makes. Tubing and chambers are coloured by oxygen saturation, so a migrated cannula turns the inflow
 * line dark. Drawn in code, generic (no manufacturer names or logos).
 */

type Pt = [number, number];
const d = (pts: Pt[]) => pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(" ");
const pct = (x: number | null | undefined) => (x == null ? "--" : `${Math.round(x * 100)}%`);

// Viewer faces the patient: patient's right = viewer's left.
const IVC: Pt[] = [[150, 182], [152, 230], [154, 292], [134, 336], [124, 380], [120, 432]];
const AORTA: Pt[] = [[168, 170], [163, 142], [168, 122], [184, 118], [194, 130], [192, 168], [186, 228], [178, 282], [166, 306]];
const L_ILIAC: Pt[] = [[166, 306], [186, 336], [192, 380], [196, 482]];
const R_ILIAC: Pt[] = [[166, 306], [146, 336], [140, 380], [138, 482]];
const PUMP: Pt = [78, 420];
const INFLOW_TUBE: Pt[] = [[120, 432], [108, 436], [96, 430], [PUMP[0] + 14, PUMP[1] + 2]];
const OUTFLOW_TUBE: Pt[] = [[PUMP[0], PUMP[1] + 16], [84, 470], [130, 500], [176, 498], [198, 470], [196, 446]];
const DPC_TUBE: Pt[] = [[196, 446], [214, 452], [214, 478], [200, 486]];
const INFUSATE_LINE: Pt[] = [[40, 330], [40, 400], [PUMP[0] - 14, PUMP[1] - 4]];

function Legend({ x, y, lines, tone = "#e4e4e7", anchor = "start" }: { x: number; y: number; lines: string[]; tone?: string; anchor?: "start" | "end" }) {
  return (
    <text x={x} y={y} fontSize={9} fill={tone} textAnchor={anchor} fontFamily="ui-monospace, monospace">
      {lines.map((l, i) => (
        <tspan key={i} x={x} dy={i ? 11 : 0}>{l}</tspan>
      ))}
    </text>
  );
}

function Flowing({ pts, color, width, on, label }: { pts: Pt[]; color: string; width: number; on: boolean; label: string }) {
  return (
    <g aria-label={label}>
      <path d={d(pts)} stroke="#0a0a0a" strokeWidth={width + 3} fill="none" strokeLinecap="round" strokeLinejoin="round" />
      <path d={d(pts)} stroke={color} strokeWidth={width} fill="none" strokeLinecap="round" strokeLinejoin="round" />
      {on && (
        <path d={d(pts)} stroke="#ffffff" strokeOpacity={0.35} strokeWidth={1.4} fill="none" strokeDasharray="3 9">
          <animate attributeName="stroke-dashoffset" from="24" to="0" dur="0.9s" repeatCount="indefinite" />
        </path>
      )}
    </g>
  );
}

/** Zoomed atria: RA (viewer left), interatrial septum, LA (viewer right), with the transseptal cannula. */
function AtrialInset({ v, pc, raSat, laSat, pcwp }: { v: TemporaryVADStatus; pc: PercutaneousLvadStatus; raSat: number | null; laSat: number | null; pcwp: number | null }) {
  const ox = 352;
  const oy = 34;
  const septumX = ox + 140;
  // LA swells with filling pressure; empties (and chatters) on suction.
  const laR = Math.max(34, Math.min(70, 40 + 1.2 * ((pcwp ?? 12) - 10)));
  const laC: Pt = [septumX + 12 + laR, oy + 110];
  const raC: Pt = [septumX - 62, oy + 118];
  const pos = pc.inflow_position;
  // Cannula: up the IVC into the RA, then across the septum.
  const entry: Pt = [raC[0] - 6, oy + 232];
  const turn: Pt = [raC[0] + 4, oy + 132];
  const tip: Pt = pos === "la" ? [laC[0] - laR * 0.25, laC[1] - 6] : pos === "partial_ra" ? [septumX + 8, oy + 118] : [raC[0] + 22, oy + 104];
  const path: Pt[] = [entry, turn, tip];
  const inflowColor = so2Color(pc.inflow_saturation ?? null);
  const holes: Pt[] = [0.78, 0.86, 0.94].map((t) => [turn[0] + (tip[0] - turn[0]) * t, turn[1] + (tip[1] - turn[1]) * t] as Pt);
  const flowing = v.flow_lpm > 0.2;
  return (
    <g aria-label="Atrial view of the transseptal cannula">
      <rect x={ox} y={oy - 20} width={276} height={272} rx={8} fill="#0b0b0f" stroke="#3f3f46" />
      <text x={ox + 10} y={oy - 4} fontSize={10} fill="#a1a1aa">Atria (zoomed), patient's right on the left</text>
      {/* IVC into RA */}
      <path d={d([[raC[0] - 6, oy + 248], [raC[0] - 6, oy + 170]])} stroke={so2Color(raSat)} strokeWidth={22} fill="none" opacity={0.85} />
      <circle cx={raC[0]} cy={raC[1]} r={58} fill={so2Color(raSat)} fillOpacity={0.55} stroke="#71717a" />
      <circle cx={laC[0]} cy={laC[1]} r={laR} fill={so2Color(laSat)} fillOpacity={0.55} stroke={v.chatter ? "#facc15" : "#71717a"} strokeWidth={v.chatter ? 2.5 : 1}>
        {v.chatter && <animate attributeName="r" values={`${laR};${laR * 0.86};${laR}`} dur="0.5s" repeatCount="indefinite" />}
      </circle>
      {/* septum with the puncture */}
      <path d={`M${septumX} ${oy + 40} L${septumX} ${oy + 106} M${septumX} ${oy + 130} L${septumX} ${oy + 196}`} stroke="#e4e4e7" strokeWidth={4} />
      <text x={septumX} y={oy + 212} fontSize={9} fill="#a1a1aa" textAnchor="middle">septum</text>
      <text x={raC[0] - 40} y={oy + 60} fontSize={11} fill="#e4e4e7">RA</text>
      <text x={laC[0] + 6} y={laC[1] - laR + 18} fontSize={11} fill="#e4e4e7">LA</text>
      <text x={raC[0] - 50} y={oy + 244} fontSize={9} fill="#a1a1aa">IVC</text>
      {/* cannula */}
      <path d={d(path)} stroke="#d4d4d8" strokeWidth={11} fill="none" strokeLinecap="round" strokeLinejoin="round" />
      <path d={d(path)} stroke={inflowColor} strokeWidth={7} fill="none" strokeLinecap="round" strokeLinejoin="round" />
      {flowing && (
        <path d={d([...path].reverse() as Pt[])} stroke="#fff" strokeOpacity={0.4} strokeWidth={1.4} fill="none" strokeDasharray="3 8">
          <animate attributeName="stroke-dashoffset" from="22" to="0" dur="0.8s" repeatCount="indefinite" />
        </path>
      )}
      {holes.map((h, i) => (
        <circle key={i} cx={h[0]} cy={h[1] - 4} r={1.8} fill="#0a0a0a" />
      ))}
      <circle cx={tip[0]} cy={tip[1]} r={5} fill="#d4d4d8" />
      {pos !== "la" && flowing && (
        <g aria-label="Right-to-left shunt">
          {[0, 1, 2].map((i) => (
            <path key={i} d={`M${raC[0] - 30 + i * 18} ${oy + 80 + i * 14} q 18 6 ${tip[0] - raC[0] + 10 - i * 18} ${tip[1] - oy - 86 - i * 14}`}
              stroke="#7f1d1d" strokeWidth={2} fill="none" markerEnd="url(#lafa-arrow)" opacity={0.9} />
          ))}
          <text x={ox + 138} y={oy + 18} fontSize={10} fill="#fca5a5" textAnchor="middle" fontWeight={700}>
            {pos === "ra" ? "TIP IN THE RIGHT ATRIUM" : "SIDE HOLES IN THE RIGHT ATRIUM"}
          </text>
        </g>
      )}
      {pos === "la" && <text x={ox + 138} y={oy + 18} fontSize={10} fill="#86efac" textAnchor="middle">Tip across the septum in the left atrium</text>}
    </g>
  );
}

export default function PercutaneousVadCircuitMap({ v }: { v: TemporaryVADStatus }) {
  const o = useSimStore(useShallow((s) => ({
    up: s.readouts?.oxygenation?.spo2_right_radial ?? null,
    low: s.readouts?.oxygenation?.spo2_lower_body ?? null,
    svo2: s.readouts?.oxygenation?.svo2 ?? null,
    pcwp: s.readouts?.hemodynamics?.pcwp ?? null,
  })));
  const pc = v.percutaneous;
  if (!pc) return null;
  const inflow = so2Color(pc.inflow_saturation ?? null);
  const outSat = v.oxygenator && v.post_oxygenator_saturation != null ? v.post_oxygenator_saturation : pc.inflow_saturation ?? null;
  const outflow = so2Color(outSat);
  const upper = so2Color(o.up);
  const lower = so2Color(o.low);
  const venous = so2Color(o.svo2);
  const ischemic = pc.limb_nirs < 45;
  const flowing = v.flow_lpm > 0.2;
  const legTone = ischemic ? "#3f1010" : lower;
  const infusateBad = pc.infusate_rate_ml_h < 2 || pc.infusate_pressure_mmhg > 1100;
  const laSat = (pc.inflow_position === "la" ? pc.inflow_saturation : null) ?? o.up;
  return (
    <svg viewBox="0 0 640 520" className="h-auto w-full" role="img" aria-label="Percutaneous LA-FA VAD patient and circuit map">
      <defs>
        <marker id="lafa-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
          <path d="M0 0 L10 5 L0 10 z" fill="#b91c1c" />
        </marker>
      </defs>
      <rect width={640} height={520} fill="#09090b" />
      {/* body */}
      <g fill="#18181b" stroke="#3f3f46" strokeWidth={1.5}>
        <circle cx={160} cy={46} r={30} />
        <path d="M146 74 h28 v22 h-28 z" />
        <path d="M100 100 Q160 88 220 100 L246 118 L262 250 L246 254 L230 150 L222 230 L214 330 L208 505 L172 505 L164 340 L156 340 L148 505 L112 505 L106 330 L98 230 L90 150 L74 254 L58 250 L74 118 Z" />
      </g>
      <ellipse cx={164} cy={176} rx={24} ry={19} fill="#27272a" stroke="#52525b" />
      {/* vessels */}
      <path d={d(AORTA)} stroke={upper} strokeWidth={8} fill="none" strokeLinecap="round" />
      <path d={d(R_ILIAC)} stroke={lower} strokeWidth={5} fill="none" strokeLinecap="round" />
      <path d={d(L_ILIAC.slice(0, 3))} stroke={lower} strokeWidth={5} fill="none" strokeLinecap="round" />
      <path d={d(L_ILIAC.slice(2))} stroke={legTone} strokeWidth={5} fill="none" strokeLinecap="round" strokeDasharray={ischemic ? "4 3" : undefined} />
      <path d={d(IVC)} stroke={venous} strokeWidth={8} fill="none" strokeLinecap="round" />
      {/* inflow cannula inside the body: femoral vein -> IVC -> heart */}
      <path d={d([...IVC].reverse() as Pt[])} stroke="#d4d4d8" strokeWidth={5} fill="none" strokeLinecap="round" />
      <path d={d([...IVC].reverse() as Pt[])} stroke={inflow} strokeWidth={3} fill="none" strokeLinecap="round" />
      <line x1={150} y1={182} x2={170} y2={172} stroke="#d4d4d8" strokeWidth={4} />
      {/* arterial cannula */}
      <path d={d([[196, 446], [194, 404]])} stroke="#d4d4d8" strokeWidth={6} strokeLinecap="round" />
      <path d={d([[196, 446], [194, 404]])} stroke={outflow} strokeWidth={3.5} strokeLinecap="round" />
      {/* leg */}
      {ischemic && <text x={214} y={500} fontSize={9} fill="#fca5a5">cool, mottled</text>}
      {/* tubing, pump, infusate */}
      <Flowing pts={INFLOW_TUBE} color={inflow} width={6} on={flowing} label="Inflow tubing" />
      <Flowing pts={OUTFLOW_TUBE} color={outflow} width={5} on={flowing} label="Outflow tubing" />
      {pc.distal_perfusion && <Flowing pts={DPC_TUBE} color={outflow} width={2.5} on={flowing} label="Distal perfusion catheter" />}
      <g aria-label="Infusate">
        <rect x={28} y={300} width={24} height={34} rx={4} fill="#e0f2fe" fillOpacity={0.15} stroke={infusateBad ? "#f87171" : "#7dd3fc"} />
        <rect x={30} y={302 + 30 * (1 - Math.min(1, pc.infusate_bag_ml / 500))} width={20} height={30 * Math.min(1, pc.infusate_bag_ml / 500)} fill="#7dd3fc" fillOpacity={0.4} />
        <path d={d(INFUSATE_LINE)} stroke={infusateBad ? "#f87171" : "#7dd3fc"} strokeWidth={1.6} fill="none" strokeDasharray={pc.infusate_rate_ml_h < 2 ? "3 3" : undefined} />
        <Legend x={6} y={290} lines={["Infusate"]} tone={infusateBad ? "#fca5a5" : "#bae6fd"} />
      </g>
      <g aria-label="Pump">
        <circle cx={PUMP[0]} cy={PUMP[1]} r={16} fill="#27272a" stroke={v.chatter ? "#facc15" : "#a1a1aa"} strokeWidth={2} />
        <circle cx={PUMP[0]} cy={PUMP[1]} r={7} fill="none" stroke="#71717a" strokeDasharray="3 2">
          {flowing && <animateTransform attributeName="transform" type="rotate" from={`0 ${PUMP[0]} ${PUMP[1]}`} to={`360 ${PUMP[0]} ${PUMP[1]}`} dur="0.6s" repeatCount="indefinite" />}
        </circle>
        {v.oxygenator && <rect x={PUMP[0] - 18} y={PUMP[1] + 22} width={36} height={14} rx={3} fill="#1e3a8a" stroke="#93c5fd" />}
      </g>
      <Legend x={10} y={460} lines={[`Pump ${Math.round(v.speed_rpm)} rpm`, `${v.flow_lpm.toFixed(1)} L/min`, ...(v.oxygenator ? ["+ oxygenator"] : [])]} />
      <Legend x={14} y={180} lines={["21 Fr transseptal", "inflow (R fem vein)", `inflow blood ${pct(pc.inflow_saturation)}`]} tone={pc.inflow_saturation != null && pc.inflow_saturation < 0.85 ? "#fca5a5" : "#e4e4e7"} />
      <Legend x={230} y={392} lines={[`${pc.arterial_cannula_fr} Fr return`, "(L fem artery)", `leg NIRS ${Math.round(pc.limb_nirs)}%`, pc.distal_perfusion ? "DPC in" : "no DPC"]}
        tone={ischemic ? "#fca5a5" : "#e4e4e7"} />
      <Legend x={230} y={130} lines={[`SpO2 R radial ${pct(o.up)}`, `lower body ${pct(o.low)}`]} />
      <AtrialInset v={v} pc={pc} raSat={o.svo2} laSat={laSat} pcwp={o.pcwp} />
      <Legend x={352} y={330} lines={[
        `Infusate ${pc.infusate_rate_ml_h.toFixed(0)} mL/h  ${Math.round(pc.infusate_pressure_mmhg)} mmHg  bag ${Math.round(pc.infusate_bag_ml)} mL`,
        `Right-to-left shunt ${pc.ra_shunt_lpm.toFixed(1)} L/min`,
        `PCWP ${o.pcwp == null ? "--" : Math.round(o.pcwp)} mmHg`,
        ...(pc.reposition_remaining_s ? [`Repositioning under TEE / fluoro: ${Math.round(pc.reposition_remaining_s)} s`] : []),
        ...(pc.seal_at_risk ? ["NO INFUSATE TO THE SEAL: pump clot risk"] : []),
      ]} tone={pc.seal_at_risk || pc.ra_shunt_lpm > 0 ? "#fca5a5" : "#e4e4e7"} />
    </svg>
  );
}
