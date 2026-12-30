"use client";

import { useShallow } from "zustand/react/shallow";
import { ArterialColour, B, layer, Labels, Tip, Tube, type Label } from "@/components/imaging/EcmoPatientPicture";
import {
  along, ATRIA_CANNULA, bloodColor, DPC, drainTube, INFUSATE_BAG, INFUSATE_LINE, LAFA_OUTFLOW, last, MID_TUBE, OXY, pathD, placeCannulae,
  PUMP, returnTube, reversed, TRANSSEPTAL, VIEW, type Pt, type TransseptalPosition,
} from "@/lib/ecmoPicture";
import type { PercutaneousLvadStatus, TemporaryVADStatus } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

/**
 * Live picture of the percutaneous transseptal LA -> femoral artery pump, in the same 3D style as the ECMO
 * picture and the Devices page: the rendered patient with the inflow cannula from the right femoral vein,
 * the pump beside the thigh, the return to the left femoral artery and the infusate bag. The inset shows the
 * opened atria and where the tip sits (left atrium, across the septum, or back in the right atrium). Blood
 * is coloured by saturation, so a migrated cannula turns the inflow line blue. Generic device only.
 */

const RED = "#f87171";
const AMBER = "#fde047";
const pct = (x: number | null | undefined) => (x == null ? "--" : `${Math.round(x * 100)}%`);

const TIP_TEXT: Record<TransseptalPosition, { short: string[]; title: string }> = {
  la: { short: ["tip in the left atrium"], title: "Tip in the left atrium" },
  partial_ra: { short: ["tip across the septum,", "side holes in the RA"], title: "SIDE HOLES IN THE RA" },
  ra: { short: ["tip in the right atrium"], title: "TIP IN THE RIGHT ATRIUM" },
};

/** Opened atria with the cannula at its current position. */
function AtriaInset({ pc, chatter, flow }: { pc: PercutaneousLvadStatus; chatter: boolean; flow: number }) {
  const pos = pc.inflow_position;
  const path = ATRIA_CANNULA[pos];
  const ok = pos === "la";
  const text = { textAnchor: "middle", fill: "#fff", stroke: "#0c0f14", strokeWidth: 9, strokeOpacity: 0.7, paintOrder: "stroke", fontWeight: 600 } as const;
  const holes = [0.015, 0.035, 0.055, 0.075, 0.095, 0.115].map((t, i) => {
    const { at, deg } = along(path, 1 - t);
    const a = ((deg + 90) * Math.PI) / 180;
    const side = i % 2 ? 7 : -7;
    return [at[0] + Math.cos(a) * side, at[1] + Math.sin(a) * side] as Pt;
  });
  return (
    <g aria-label="Opened atria with the transseptal cannula">
      <rect x={8} y={8} width={300} height={338} rx={12} fill="#10161e" stroke={ok ? "rgba(255,255,255,0.2)" : RED} strokeWidth={ok ? 1.5 : 3} />
      <svg x={8} y={8} width={300} height={338} viewBox="170 0 710 800">
        <image href={layer("atria")} width={1000} height={1000} />
        <Tube pts={path} color={bloodColor(pc.inflow_saturation)} width={34} inside shake={chatter} />
        <path d={pathD(reversed(path))} fill="none" stroke="#fde047" strokeWidth={9} strokeLinecap="round" strokeDasharray="1 27" className={flow > 0.1 ? "device-flow" : undefined} opacity={flow > 0.1 ? 1 : 0} />
        {holes.map((h) => <circle key={String(h)} cx={h[0]} cy={h[1]} r={5} fill="#0a0a0a" />)}
        {!ok && flow > 0.1 && (
          <g fill="none" stroke="#93c5fd" strokeWidth={9} strokeLinecap="round" markerEnd="url(#lafa-arrow)">
            <path d="M410 590Q415 530 392 478" markerEnd="url(#lafa-arrow)" />
            <path d="M352 350Q360 390 376 412" markerEnd="url(#lafa-arrow)" />
          </g>
        )}
        <text x={405} y={535} fontSize={40} {...text}>RA</text>
        <text x={600} y={475} fontSize={40} {...text}>LA</text>
        <text x={735} y={560} fontSize={34} {...text}>LV</text>
        <text x={325} y={770} fontSize={30} {...text}>IVC</text>
      </svg>
      <rect x={9} y={9} width={298} height={32} rx={11} fill="#10161e" fillOpacity={0.85} />
      <text x={158} y={31} textAnchor="middle" fontSize={17} fontWeight={700} fill={ok ? "#86efac" : RED}>{TIP_TEXT[pos].title}</text>
    </g>
  );
}

export default function PercutaneousVadCircuitMap({ v }: { v: TemporaryVADStatus }) {
  const o = useSimStore(useShallow((s) => ({
    up: s.readouts?.oxygenation?.spo2_right_radial ?? null,
    low: s.readouts?.oxygenation?.spo2_lower_body ?? null,
    pcwp: s.readouts?.hemodynamics?.pcwp ?? null,
  })));
  const pc = v.percutaneous;
  if (!pc) return null;
  const flow = v.flow_lpm;
  const pre = bloodColor(pc.inflow_saturation);
  const outSat = v.oxygenator ? (v.post_oxygenator_saturation ?? pc.inflow_saturation) : pc.inflow_saturation;
  const post = bloodColor(outSat);
  const drain = TRANSSEPTAL[pc.inflow_position];
  const drainLine = drainTube("fem_vein");
  const returnLine = v.oxygenator ? returnTube("fem_art") : LAFA_OUTFLOW;
  const ret = placeCannulae({
    configuration: "VA_Femoral", drainage: { site: "Right Femoral Vein", size_fr: 21, tip: "IVC/RA Junction", depth_offset_cm: 0 },
    ret: { site: "Left Femoral Artery", size_fr: pc.arterial_cannula_fr, tip: "Iliac artery", depth_offset_cm: -9 },
    dpc: null, drainage_max_flow_lpm: 0, tip_separation_cm: null, limb_nirs: null, vent_limb: null, vent_limb_flow_lpm: null,
  }).ret!;
  const ischemic = pc.limb_nirs < 45;
  const infusateBad = pc.infusate_rate_ml_h < 2 || pc.infusate_pressure_mmhg > 1100;
  const migrated = pc.inflow_position !== "la";
  const stopped = v.speed_rpm < 1;
  const spin = stopped ? 0 : Math.max(0.25, 1100 / v.speed_rpm);
  const bagFull = Math.max(0, Math.min(1, pc.infusate_bag_ml / 500));
  const exchanging = (v.oxygenator_exchange_remaining_s ?? 0) > 0;

  const labels: Label[] = [
    {
      side: "left", at: [INFUSATE_BAG.x + 4, INFUSATE_BAG.y + 24], title: `Infusate ${pc.infusate_rate_ml_h.toFixed(0)} mL/h`,
      lines: [<>{Math.round(pc.infusate_pressure_mmhg)} mmHg · bag <B>{Math.round(pc.infusate_bag_ml)}</B></>, ...(pc.seal_at_risk ? [<B key="s" tone={RED}>NO SEAL: CLOT RISK</B>] : [])],
      tone: infusateBad ? RED : "#7dd3fc",
    },
    {
      side: "left", at: [PUMP[0] - 20, PUMP[1] + 6], title: "Pump", tone: v.chatter || stopped ? RED : undefined,
      lines: [<B key="r">{Math.round(v.speed_rpm)} rpm</B>, <B key="f">{flow.toFixed(1)} L/min</B>, ...(stopped ? [<B key="x" tone={RED}>STOPPED</B>] : [])],
    },
    {
      side: "left", at: along(drainLine, 0.9).at, title: `P inlet ${Math.round(v.inlet_pressure_mmhg)} mmHg`, tone: v.chatter ? RED : "#e4e4e7",
      lines: [<>inflow SO₂ <B tone={migrated ? RED : "#fff"}>{pct(pc.inflow_saturation)}</B></>, ...(v.chatter ? [<B key="c" tone={RED}>LINE CHATTER</B>] : [])],
    },
    {
      side: "right", at: last(drain), title: `${pc.transseptal_cannula_fr} Fr transseptal`, tone: migrated ? RED : "#fca5a5",
      lines: [
        ...TIP_TEXT[pc.inflow_position].short,
        ...(pc.ra_shunt_lpm > 0 ? [<B key="s" tone={RED}>R-to-L shunt {pc.ra_shunt_lpm.toFixed(1)} L/min</B>] : []),
        ...(pc.reposition_remaining_s ? [<B key="r" tone={AMBER}>repositioning {Math.round(pc.reposition_remaining_s)} s</B>] : []),
        <>PCWP <B>{o.pcwp == null ? "--" : Math.round(o.pcwp)} mmHg</B></>,
      ],
    },
    { side: "right", at: ret.tip, title: `${pc.arterial_cannula_fr} Fr return`, lines: ["left femoral artery", <B key="f">{flow.toFixed(1)} L/min</B>], tone: "#fca5a5" },
    {
      side: "right", at: pc.distal_perfusion ? last(DPC.left) : [642, 768], title: `Left leg NIRS ${Math.round(pc.limb_nirs)}%`,
      lines: [pc.distal_perfusion ? "DPC in place" : "no DPC", ...(ischemic ? [<B key="i" tone={RED}>cool, mottled</B>] : [])], tone: ischemic ? RED : pc.limb_nirs < 55 ? AMBER : "#86efac",
    },
  ];
  if (v.oxygenator) {
    labels.push({
      side: "left", at: [OXY[0] - 24, OXY[1] + 4], title: exchanging ? `Exchange ${Math.round(v.oxygenator_exchange_remaining_s!)} s` : "Oxygenator",
      lines: [
        <>ΔP <B tone={(v.transmembrane_pressure_mmhg ?? 0) > 50 ? RED : "#fff"}>{v.transmembrane_pressure_mmhg == null ? "--" : Math.round(v.transmembrane_pressure_mmhg)}</B> · SO₂ <B>{pct(v.post_oxygenator_saturation)}</B></>,
        <>sweep <B>{v.sweep_lpm?.toFixed(1) ?? "--"}</B> · FdO₂ <B>{v.fio2?.toFixed(2) ?? "--"}</B></>,
      ],
      tone: exchanging ? AMBER : undefined,
    });
  }

  return (
    <svg viewBox={`0 0 ${VIEW.w} ${VIEW.h}`} className="h-auto w-full" role="img" aria-label="Patient connected to the percutaneous LA-FA pump" fontFamily="inherit">
      <defs>
        <radialGradient id="lafa-bg" cx="0.55" cy="0.4" r="0.75">
          <stop offset="0" stopColor="#1d2531" />
          <stop offset="1" stopColor="#0c0f14" />
        </radialGradient>
        <marker id="lafa-arrow" viewBox="0 0 10 10" refX="6" refY="5" markerWidth="4" markerHeight="4" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="#93c5fd" /></marker>
      </defs>
      <rect width={VIEW.w} height={VIEW.h} rx={10} fill="url(#lafa-bg)" />
      <image href={layer("patient")} width={VIEW.w} height={VIEW.h} />
      <ArterialColour map={{ mixing: null, upper_body_so2: o.up ?? 1, lower_body_so2: o.low ?? 1 }} ischemicLeg={ischemic ? "left" : null} />

      {/* cannulas inside the vessels */}
      <Tube pts={reversed(drain)} color={pre} width={2 + pc.transseptal_cannula_fr * 0.28} flow={flow} inside label="Transseptal inflow cannula" />
      <Tube pts={ret.pts} color={post} width={2 + pc.arterial_cannula_fr * 0.28} flow={flow} inside label="Femoral arterial cannula" />

      {/* tubing, infusate, pump */}
      <Tube pts={drainLine} color={pre} width={12.5} flow={flow} label="Inflow line" shake={v.chatter} />
      {v.oxygenator && <Tube pts={MID_TUBE} color={pre} width={12.5} flow={flow} label="Pump to oxygenator" />}
      <Tube pts={returnLine} color={post} width={12.5} flow={flow} label="Outflow line" />
      {pc.distal_perfusion && <Tube pts={DPC.left} color={post} width={4.5} flow={flow / 3} label="Distal perfusion catheter" />}
      <g aria-label="Infusate bag">
        <path d={pathD(INFUSATE_LINE)} fill="none" stroke={infusateBad ? RED : "#7dd3fc"} strokeWidth={3} strokeDasharray={pc.infusate_rate_ml_h < 2 ? "6 6" : undefined} />
        <rect x={INFUSATE_BAG.x} y={INFUSATE_BAG.y} width={INFUSATE_BAG.w} height={INFUSATE_BAG.h} rx={8} fill="#e0f2fe" fillOpacity={0.16} stroke={infusateBad ? RED : "#bae6fd"} strokeWidth={2} />
        <rect x={INFUSATE_BAG.x + 3} y={INFUSATE_BAG.y + 3 + (INFUSATE_BAG.h - 6) * (1 - bagFull)} width={INFUSATE_BAG.w - 6} height={(INFUSATE_BAG.h - 6) * bagFull} rx={5} fill="#7dd3fc" fillOpacity={0.45} />
      </g>
      {v.oxygenator && <image href={layer("oxygenator")} width={VIEW.w} height={VIEW.h} opacity={exchanging ? 0.4 : 1} />}
      <g aria-label="Centrifugal pump">
        <image href={layer("pump")} width={VIEW.w} height={VIEW.h} />
        <circle cx={PUMP[0]} cy={PUMP[1]} r={20} fill={pre} fillOpacity={0.75} />
        <g stroke="#f4f4f5" strokeWidth={2.6} strokeLinecap="round" fill="none">
          {[0, 60, 120, 180, 240, 300].map((a) => <path key={a} d={`M${PUMP[0]} ${PUMP[1] - 4}q8 -5 5 -13`} transform={`rotate(${a} ${PUMP[0]} ${PUMP[1]})`} />)}
          {spin > 0 && <animateTransform attributeName="transform" type="rotate" from={`0 ${PUMP[0]} ${PUMP[1]}`} to={`360 ${PUMP[0]} ${PUMP[1]}`} dur={`${spin.toFixed(2)}s`} repeatCount="indefinite" />}
        </g>
        {(v.chatter || stopped) && <circle cx={PUMP[0]} cy={PUMP[1]} r={40} fill="none" stroke="#ef4444" strokeWidth={5} />}
      </g>

      {/* zoomed atria, tied to the heart */}
      <path d="M308 40L528 188M308 330L528 262" stroke="#fff" strokeOpacity={0.35} strokeWidth={1.5} />
      <rect x={528} y={188} width={84} height={74} rx={6} fill="none" stroke="#fff" strokeOpacity={0.45} strokeWidth={1.5} />
      <AtriaInset pc={pc} chatter={v.chatter} flow={flow} />

      <Labels labels={labels} />
      <Tip at={last(drain)} color={pre} label="Transseptal cannula tip" />
      <Tip at={ret.tip} color={post} label="Return cannula tip" />
      <g textAnchor="end" fontSize={16} fill="rgba(255,255,255,0.75)">
        <text x={984} y={28}>SpO₂ right radial <B tone={(o.up ?? 1) < 0.9 ? RED : "#fff"}>{pct(o.up)}</B></text>
        <text x={984} y={50}>lower body <B tone={(o.low ?? 1) < 0.9 ? RED : "#fff"}>{pct(o.low)}</B></text>
      </g>
    </svg>
  );
}
