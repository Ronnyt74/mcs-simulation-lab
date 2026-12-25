"use client";

import { useId, type MouseEvent, type ReactNode } from "react";
import type { ECMOCircuitMap, ECMOStatus, SurgicalVentStatus, VentSite } from "@/lib/telemetry";
import {
  along, AORTA, bloodColor, CRRT_ACCESS, CRRT_BOX, CRRT_RETURN, DPC, drainTube, head, last, LEFT_ARM_HEAD, LEG_ART, MICROAXIAL,
  MID_TUBE, OXY, OXY_B, OXY_HALF, PARALLEL_IN, PARALLEL_OUT, pathD, pathLength, placeCannulae, PUMP, redness, returnTube,
  reversed, RIGHT_ARM, ventCourse, VIEW, type Pt,
} from "@/lib/ecmoPicture";

/**
 * The patient on ECMO, in the same 3D style as the Devices page: rendered body, heart, vessels, pump and
 * oxygenator (tools/device-art/case_map.py), with the parts that change during a case drawn live over them.
 * Cannulas follow the vessels to their current tip, arteries darken with their own saturation (so
 * differential hypoxaemia is visible), tubing takes the pre / post blood colour, and yellow marks flow at a
 * pace set by the pump. Labels carry the live numbers and open the bedside actions.
 */

export type PopKind = "venous" | "pump" | "oxygenator" | "dpc" | "tip-venous" | "tip-return" | "tip-drain2";
type OnPop = (k: PopKind, e: MouseEvent) => void;

const FLOW = "#fde047";
const RED = "#f87171";
const AMBER = "#fbbf24";
export const layer = (name: string) => `/devices/art/ecmo-case-${name}.webp`;
const pct = (x: number | null | undefined) => (x == null ? "--" : `${Math.round(x * 100)}%`);
const fmt = (x: number | null | undefined, d = 0) => (x == null ? "--" : x.toFixed(d));
const cm = (x: number) => (x ? ` · ${x > 0 ? "+" : ""}${x} cm` : "");

// ------------------------------------------------------------------ tubes
/** A round tube with blood in it: shadow, wall, blood, highlight, and moving flow marks. */
export function Tube({ pts, color, width, flow = 0, inside, label, onClick, shake, opacity }: {
  pts: Pt[]; color: string; width: number; flow?: number; inside?: boolean; label?: string; onClick?: (e: MouseEvent) => void; shake?: boolean; opacity?: number;
}) {
  const p = pathD(pts);
  const line = { d: p, fill: "none", strokeLinecap: "round", strokeLinejoin: "round" } as const;
  return (
    <g className={onClick ? "cursor-pointer" : undefined} onClick={onClick} role={onClick ? "button" : undefined} aria-label={label} opacity={opacity}>
      {onClick && <path {...line} stroke="transparent" strokeWidth={width + 16} />}
      <g>
        {shake && <animateTransform attributeName="transform" type="translate" values="0 0;1 2.5;-1 -2.5;0 0" dur="0.22s" repeatCount="indefinite" />}
        <path {...line} stroke="#05070a" strokeOpacity={0.5} strokeWidth={width + 4} />
        <path {...line} stroke={color} strokeWidth={width} />
        <path {...line} stroke="#05070a" strokeOpacity={0.28} strokeWidth={width} />
        <path {...line} stroke={color} strokeWidth={width * 0.72} />
        {inside && <path {...line} stroke="#fff" strokeOpacity={0.42} strokeWidth={width} />}
        <path {...line} stroke="#fff" strokeOpacity={0.4} strokeWidth={width * 0.2} transform={`translate(${-width * 0.2} ${-width * 0.2})`} />
        {flow > 0.1 && <path {...line} stroke={FLOW} strokeWidth={3.6} strokeDasharray="1 13" className="device-flow" style={{ animationDuration: `${Math.min(4, 4.5 / flow).toFixed(2)}s` }} />}
      </g>
    </g>
  );
}

export function Tip({ at, color, label, onClick }: { at: Pt; color: string; label: string; onClick?: (e: MouseEvent) => void }) {
  return (
    <g onClick={onClick} className={onClick ? "cursor-pointer" : undefined} role={onClick ? "button" : undefined} aria-label={label}>
      <circle cx={at[0]} cy={at[1]} r={16} fill="transparent" />
      <circle cx={at[0]} cy={at[1]} r={7} fill={color} stroke="#fff" strokeWidth={2.5} />
    </g>
  );
}

/** Tubing clamp across a line; open clamps stay faint. */
function Clamp({ on, t, closed }: { on: Pt[]; t: number; closed: boolean }) {
  const { at, deg } = along(on, t);
  return (
    <g transform={`translate(${at[0]} ${at[1]}) rotate(${deg})`} stroke={closed ? "#ef4444" : "#a1a1aa"} strokeOpacity={closed ? 1 : 0.6} strokeWidth={closed ? 5 : 3} strokeLinecap="round" aria-label={closed ? "Clamp closed" : "Clamp open"}>
      {closed ? <path d="M-4 -14V14M4 -14V14" /> : <path d="M-5 -12L0 -10L5 -12M-5 12L0 10L5 12" fill="none" />}
    </g>
  );
}

// ------------------------------------------------------------------ labels
export interface Label {
  side: "left" | "right";
  at: Pt;
  title: string;
  lines: ReactNode[];
  tone?: string;
  onClick?: (e: MouseEvent) => void;
}
const LX = { left: 178, right: 812 };
const TITLE_H = 21;
const LINE_H = 18;
const heightOf = (l: Label) => TITLE_H + l.lines.length * LINE_H;

/** Stack one side's labels near the parts they name, without overlaps. Returns the top of each. */
function stack(labels: Label[], gap = 13): Map<Label, number> {
  const list = [...labels].sort((a, b) => a.at[1] - b.at[1]);
  const y = new Map<Label, number>();
  let floor = 14;
  for (const l of list) {
    const top = Math.max(floor, l.at[1] - TITLE_H / 2);
    y.set(l, top);
    floor = top + heightOf(l) + gap;
  }
  let ceiling = VIEW.h - 14;
  for (const l of list.reverse()) {
    const top = Math.min(y.get(l)!, ceiling - heightOf(l));
    y.set(l, top);
    ceiling = top - gap;
  }
  return y;
}

export function Labels({ labels }: { labels: Label[] }) {
  const tops = [stack(labels.filter((l) => l.side === "left")), stack(labels.filter((l) => l.side === "right"))];
  const topOf = (l: Label) => tops[l.side === "left" ? 0 : 1].get(l)!;
  const x0 = (l: Label) => LX[l.side] + (l.side === "left" ? 8 : -8);
  return (
    <g>
      <g pointerEvents="none">
        {labels.map((l) => (
          <g key={l.title}>
            <path d={`M${x0(l)} ${topOf(l) + 11}L${l.at}`} stroke="#05070a" strokeOpacity={0.6} strokeWidth={4.5} />
            <path d={`M${x0(l)} ${topOf(l) + 11}L${l.at}`} stroke={l.tone ?? "#fff"} strokeOpacity={0.85} strokeWidth={1.6} />
            <circle cx={l.at[0]} cy={l.at[1]} r={4} fill={l.tone ?? "#fff"} stroke="#05070a" strokeWidth={1.5} />
          </g>
        ))}
      </g>
      {labels.map((l) => {
        const text = { x: LX[l.side], textAnchor: l.side === "left" ? "end" : "start", stroke: "#0c0f14", strokeWidth: 5, strokeOpacity: 0.85, paintOrder: "stroke" } as const;
        return (
          <g key={l.title} onClick={l.onClick} className={l.onClick ? "cursor-pointer" : undefined}>
            {l.onClick && <rect x={l.side === "left" ? LX.left - 180 : LX.right - 4} y={topOf(l) - 4} width={186} height={heightOf(l) + 6} fill="transparent" />}
            <text {...text} y={topOf(l) + 16} fontSize={18} fontWeight={600} fill={l.tone ?? "#fff"}>{l.title}</text>
            {l.lines.map((t, i) => (
              <text key={i} {...text} y={topOf(l) + 16 + (i + 1) * LINE_H} fontSize={15} fill="rgba(255,255,255,0.78)">{t}</text>
            ))}
          </g>
        );
      })}
    </g>
  );
}

export const B = ({ children, tone = "#fff" }: { children: ReactNode; tone?: string }) => <tspan fontWeight={700} fill={tone}>{children}</tspan>;
/** Break an engine label into short lines. */
function wrap(text: string, max = 23): string[] {
  return text.split(" ").reduce<string[]>((lines, w) => {
    const l = lines[lines.length - 1];
    if (l !== undefined && `${l} ${w}`.length <= max) lines[lines.length - 1] = `${l} ${w}`;
    else lines.push(w);
    return lines;
  }, []);
}

// ------------------------------------------------------------------ patient
/** Arteries take the colour of their own blood: a dark copy of the render shows through where saturation is low. */
export function ArterialColour({ map, ischemicLeg }: { map: Pick<ECMOCircuitMap, "mixing" | "upper_body_so2" | "lower_body_so2">; ischemicLeg: "left" | "right" | null }) {
  const maskId = useId();
  const mix = map.mixing;
  const grey = (so2: number | null | undefined) => {
    const v = Math.round(255 * (1 - redness(so2 ?? 1)));
    return `rgb(${v},${v},${v})`;
  };
  const upper = grey(map.upper_body_so2);
  const lower = grey(map.lower_body_so2);
  const circuit = grey(mix?.circuit_so2 ?? map.lower_body_so2);
  const length = pathLength(AORTA);
  const s = { fill: "none", strokeWidth: 30, strokeLinecap: "butt" } as const;
  return (
    <g pointerEvents="none">
      <mask id={maskId} maskUnits="userSpaceOnUse" x={0} y={0} width={VIEW.w} height={VIEW.h} style={{ maskType: "luminance" }}>
        <rect width={VIEW.w} height={290} fill={upper} />
        <rect y={290} width={VIEW.w} height={VIEW.h - 290} fill={lower} />
        {LEFT_ARM_HEAD.map((p, i) => <path key={i} d={pathD(p)} {...s} stroke={mix && mix.position < 0.2 ? circuit : upper} />)}
        <path d={pathD(RIGHT_ARM)} {...s} stroke={upper} />
        <path d={pathD(AORTA)} {...s} stroke={mix ? circuit : upper} />
        {mix && mix.position > 0.005 && <path d={pathD(head(AORTA, mix.position * length))} {...s} stroke={grey(mix.native_so2)} />}
        {ischemicLeg && <path d={pathD(LEG_ART[ischemicLeg])} {...s} stroke="#fff" />}
      </mask>
      <image href={layer("patient-desat")} width={VIEW.w} height={VIEW.h} mask={`url(#${maskId})`} />
    </g>
  );
}

const VENT_LABEL: Record<VentSite, string> = { lv_apex: "LV apex vent", rspv_lv: "RSPV → LV vent", la: "LA vent (RSPV)", pa: "PA vent" };
function ventState(v: SurgicalVentStatus): { text: string; tone?: string } {
  if (v.inserting_s != null) return { text: `placing ${Math.round(v.inserting_s)} s` };
  if (v.revision_s != null) return { text: `revision ${Math.round(v.revision_s)} s` };
  if (v.open_pct <= 0) return { text: "clamped" };
  return { text: `${fmt(v.flow_lpm, 2)} L/min · clamp ${v.open_pct}%`, tone: v.suction ? RED : v.flow_lpm < 0.5 ? AMBER : undefined };
}

// ------------------------------------------------------------------ picture
export default function EcmoPatientPicture({ ecmo, map, onPop }: { ecmo: ECMOStatus; map: ECMOCircuitMap; onPop: OnPop }) {
  const n = map.nodes;
  const c = map.cannulae;
  const isVV = c.configuration.startsWith("VV");
  const dual = c.configuration === "VV_Dual_Lumen";
  const { drain, ret, drain2 } = placeCannulae(c);
  const drainLine = drainTube(drain.key);
  const drainLine2 = drain2 ? drainTube(drain2.key) : null;
  const returnLine = returnTube(dual ? "rij_dual" : (ret?.key ?? "fem_art"));
  const flow = ecmo.clamped ? 0 : n.pump_flow_lpm;
  const preSo2 = n.venous_so2 ?? map.mixed_venous_so2;
  const postSo2 = n.return_so2 ?? n.post_so2;
  const pre = bloodColor(preSo2);
  const post = bloodColor(postSo2 ?? 1); // no reading while the pump is stopped: the line still holds oxygenated blood
  const recirc = ecmo.recirculation_fraction ?? 0;
  const nirs = c.limb_nirs;
  const leg = c.ret.site.toLowerCase().includes("right femoral") ? "right" : "left";
  const ischemic = nirs != null && nirs < 45;
  const exchanging = n.exchange_remaining_s > 0;
  const pumpAlert = n.air || n.cavitation;
  const twoOxys = (ecmo.oxygenator_count ?? 1) > 1;
  const perOxy = ecmo.flow_per_oxygenator_lpm ?? ecmo.flow_lpm;
  const rated = ecmo.rated_flow_lpm ?? 7;
  const vent = ecmo.surgical_vent;
  const ventAt = vent ? ventCourse(vent.site, drainLine) : null;
  const crrt = map.crrt;
  const crrtRuns = crrt?.state === "running" && crrt.blood_flow_lpm > 0;
  const mixAt = map.mixing ? last(head(AORTA, Math.max(1, map.mixing.position * pathLength(AORTA)))) : null;
  const jugularLimb = c.vent_limb === "v_av" ? returnTube("rij") : null;
  const jugularCannula = c.vent_limb === "v_av" ? placeCannulae({ ...c, configuration: "VV_Fem_Jugular", tip_separation_cm: null, ret: { site: "Right Internal Jugular Vein", size_fr: 17, tip: "SVC/RA Junction", depth_offset_cm: 0 } }).ret! : null;
  const groinArtery: Pt = leg === "right" ? [486, 706] : [636, 706];
  const dpcPath = DPC[leg];
  const spin = n.pump_rpm > 0 && !n.air ? Math.max(0.25, 900 / n.pump_rpm) : 0;

  // ---- labels: circuit on the left, patient on the right
  const labels: Label[] = [
    { side: "left", at: along(returnLine, 0.07).at, title: `P post ${fmt(n.p_post)} mmHg`, lines: [<>return line · <B>{fmt(n.pump_flow_lpm, 1)} L/min</B></>], tone: "#fca5a5", onClick: (e) => onPop("tip-return", e) },
    {
      side: "left", at: [OXY[0] - 24, OXY[1] + 4], title: twoOxys ? "2 oxygenators" : "Oxygenator",
      lines: [
        <>ΔP <B tone={n.delta_p > 50 ? RED : "#fff"}>{fmt(n.delta_p)} mmHg</B></>,
        <>SpostO₂ <B>{pct(n.post_so2)}</B></>,
        <><B tone={(perOxy ?? 0) > rated ? RED : "#fff"}>{fmt(perOxy, 1)}</B> of {fmt(rated)} L/min rated{twoOxys ? " each" : ""}</>,
        ...(exchanging ? [<B key="x" tone={FLOW}>{ecmo.exchange_kind === "splice" ? "SPLICING 2ND" : ecmo.exchange_kind === "cannula" ? "CANNULA SWITCH" : "EXCHANGE"} {fmt(n.exchange_remaining_s)} s</B>] : n.clot ? [<B key="c" tone={RED}>CLOT / FIBRIN</B>] : []),
      ],
      tone: n.clot ? RED : undefined, onClick: (e) => onPop("oxygenator", e),
    },
    { side: "left", at: [246, 398], title: `Sweep ${fmt(ecmo.sweep_lpm, 1)} L/min`, lines: [<>FdO₂ <B>{fmt(ecmo.fio2, 2)}</B></>], tone: "#bef264", onClick: (e) => onPop("oxygenator", e) },
    { side: "left", at: along(MID_TUBE, 0.35).at, title: `P int ${fmt(n.p_int)} mmHg`, lines: ["before the oxygenator"], onClick: (e) => onPop("oxygenator", e) },
    {
      side: "left", at: [PUMP[0] - 20, PUMP[1] + 6], title: "Pump",
      lines: [<B key="r">{fmt(n.pump_rpm)} rpm</B>, <B key="f">{fmt(n.pump_flow_lpm, 2)} L/min</B>, ...(pumpAlert ? [<B key="a" tone={RED}>{n.air ? "AIR IN PUMP" : "CAVITATION"}</B>] : [])],
      tone: pumpAlert ? RED : undefined, onClick: (e) => onPop("pump", e),
    },
    {
      side: "left", at: along(drainLine, 0.9).at, title: `P ven ${fmt(n.venous_p)} mmHg`,
      lines: [<>SpreO₂ <B>{pct(n.venous_so2)}</B></>, ...(n.chatter ? [<B key="c" tone={RED}>LINE CHATTER</B>] : [])],
      tone: n.chatter ? RED : "#93c5fd", onClick: (e) => onPop("venous", e),
    },
    {
      side: "right", at: drain.tip, title: dual ? `${c.drainage.size_fr} Fr dual lumen` : `${c.drainage.size_fr} Fr drainage`,
      lines: [...wrap(c.drainage.tip), <><B>{fmt(n.pump_flow_lpm, 1)} L/min</B>{cm(c.drainage.depth_offset_cm)}</>],
      tone: n.chatter ? RED : "#93c5fd", onClick: (e) => onPop("tip-venous", e),
    },
  ];
  if (ret) {
    labels.push({
      side: "right", at: ret.tip, title: `${c.ret.size_fr} Fr return`,
      lines: [...wrap(c.ret.tip), <><B>{fmt(n.pump_flow_lpm * (1 - (ecmo.venous_return_fraction ?? 0)), 1)} L/min</B>{cm(c.ret.depth_offset_cm)}</>],
      tone: "#fca5a5", onClick: (e) => onPop("tip-return", e),
    });
  }
  if (dual) labels.push({ side: "right", at: [548, 232], title: "Return jet", lines: ["toward the tricuspid valve"], tone: "#fca5a5" });
  if (drain2 && c.drainage2) {
    labels.push({ side: "right", at: drain2.tip, title: `${c.drainage2.size_fr} Fr 2nd drainage`, lines: wrap(c.drainage2.tip), tone: "#93c5fd", onClick: (e) => onPop("tip-drain2", e) });
  }
  if (map.mixing && mixAt) {
    labels.push({ side: "right", at: mixAt, title: "Mixing zone", lines: [...wrap(map.mixing.label, 24), <>native <B>{Math.round(map.mixing.native_fraction * 100)}%</B> of flow</>], tone: "#fde68a" });
  }
  if (isVV && ret) {
    labels.push({ side: "right", at: [ret.tip[0] + 24, (ret.tip[1] + drain.tip[1]) / 2], title: `Recirculation ${Math.round(recirc * 100)}%`, lines: [`tips ${fmt(c.tip_separation_cm)} cm apart`], tone: recirc > 0.2 ? RED : "#fca5a5" });
  }
  if (c.vent_limb === "impella") labels.push({ side: "right", at: MICROAXIAL[6], title: "Microaxial LV vent", lines: [<B key="f">{fmt(c.vent_limb_flow_lpm, 1)} L/min</B>], tone: "#e4e4e7" });
  if (jugularCannula) labels.push({ side: "right", at: jugularCannula.tip, title: "V-AV limb to RA", lines: [<B key="f">{fmt(c.vent_limb_flow_lpm, 1)} L/min</B>], tone: "#fca5a5" });
  if (vent && ventAt) {
    const s = ventState(vent);
    labels.push({ side: "right", at: ventAt.inside[0], title: `${VENT_LABEL[vent.site]} ${vent.size_fr} Fr`, lines: [<B key="s" tone={s.tone}>{s.text}</B>, ...(vent.suction ? [<B key="x" tone={RED}>SUCTION</B>] : [])], tone: s.tone });
  }
  if (nirs != null) {
    labels.push({
      side: "right", at: c.dpc?.present ? last(dpcPath) : [groinArtery[0] + (leg === "right" ? -4 : 6), 768], title: `${leg === "right" ? "Right" : "Left"} leg NIRS ${Math.round(nirs)}%`,
      lines: [c.dpc?.present ? `DPC ${c.dpc.size_fr} Fr ${c.dpc.patent ? "patent" : "occluded"}` : "no DPC"],
      tone: ischemic ? RED : nirs < 55 ? FLOW : "#86efac", onClick: c.dpc?.present ? (e) => onPop("dpc", e) : undefined,
    });
  }

  return (
    <svg viewBox={`0 0 ${VIEW.w} ${VIEW.h}`} className="h-full w-full" role="img" aria-label="Patient connected to the ECMO circuit" fontFamily="inherit">
      <defs>
        <radialGradient id="ecp-bg" cx="0.55" cy="0.4" r="0.75">
          <stop offset="0" stopColor="#1d2531" />
          <stop offset="1" stopColor="#0c0f14" />
        </radialGradient>
        <radialGradient id="ecp-mix">
          <stop offset="0" stopColor="#fde68a" stopOpacity="0.95" />
          <stop offset="1" stopColor="#fde68a" stopOpacity="0" />
        </radialGradient>
        <marker id="ecp-arrow" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
          <path d="M0 0L10 5L0 10z" fill="#fca5a5" />
        </marker>
      </defs>
      <rect width={VIEW.w} height={VIEW.h} rx={10} fill="url(#ecp-bg)" />
      <image href={layer("patient")} width={VIEW.w} height={VIEW.h} />
      <ArterialColour map={map} ischemicLeg={ischemic ? leg : null} />

      {/* mixing (watershed) zone */}
      {mixAt && (
        <circle cx={mixAt[0]} cy={mixAt[1]} r={20} fill="url(#ecp-mix)" pointerEvents="none">
          <animate attributeName="r" values="16;28;16" dur="1.6s" repeatCount="indefinite" />
        </circle>
      )}

      {/* vents inside the heart */}
      {c.vent_limb === "impella" && (
        <g aria-label="Microaxial pump across the aortic valve">
          <Tube pts={MICROAXIAL.slice(22)} color="#d4d4d8" width={3} />
          <Tube pts={MICROAXIAL.slice(0, 24)} color="#c9a566" width={8} flow={c.vent_limb_flow_lpm ?? 0} />
        </g>
      )}

      {/* cannulas inside the vessels */}
      {jugularCannula && <Tube pts={jugularCannula.pts} color={post} width={6.5} flow={ecmo.clamped ? 0 : (c.vent_limb_flow_lpm ?? 0)} inside label="V-AV limb cannula" />}
      {drain2 && <Tube pts={reversed(drain2.pts)} color={pre} width={2 + (c.drainage2?.size_fr ?? 21) * 0.28} flow={flow / 2} inside />}
      <Tube pts={reversed(drain.pts)} color={pre} width={2 + c.drainage.size_fr * 0.28} flow={flow} inside />
      {ret && <Tube pts={ret.pts} color={post} width={2 + c.ret.size_fr * 0.28} flow={flow} inside />}
      {dual && (
        <g aria-label="Return lumen and jet">
          <Tube pts={head(drain.pts, 178).map(([x, y]) => [x + 3, y] as Pt)} color={post} width={4.5} flow={flow} inside />
          <path d="M537 218Q560 222 566 246" stroke="#fca5a5" strokeWidth={4} fill="none" markerEnd="url(#ecp-arrow)" />
        </g>
      )}
      {isVV && ret && (
        <path d={`M${ret.tip[0] + 9} ${ret.tip[1] + 6}Q${ret.tip[0] + 40} ${(ret.tip[1] + drain.tip[1]) / 2} ${drain.tip[0] + 11} ${drain.tip[1] - 6}`} stroke="#fca5a5" strokeOpacity={Math.min(1, 0.3 + recirc * 2.2)} strokeWidth={2 + recirc * 8} fill="none" strokeDasharray="7 7" markerEnd="url(#ecp-arrow)" className="device-flow" />
      )}

      {/* tubing outside the patient */}
      {vent && ventAt && (() => {
        const v = ecmo.clamped || vent.open_pct <= 0 ? 0 : vent.flow_lpm;
        const color = bloodColor(vent.site === "pa" ? map.mixed_venous_so2 : map.upper_body_so2);
        const placing = vent.inserting_s != null ? 0.45 : 1;
        return (
          <g aria-label={`Surgical vent ${vent.site_label}`}>
            <Tube pts={ventAt.inside} color={color} width={6} flow={v} inside opacity={placing} />
            <Tube pts={ventAt.tube} color={color} width={7.5} flow={v} opacity={placing} shake={vent.suction} label="Vent line" />
            <Clamp on={ventAt.tube} t={0.55} closed={vent.open_pct <= 0 || vent.revision_s != null} />
            <circle cx={ventAt.join[0]} cy={ventAt.join[1]} r={7} fill="#e4e4e7" stroke="#52525b"><title>Vent joins the drainage line</title></circle>
          </g>
        );
      })()}
      {drainLine2 && <Tube pts={drainLine2} color={pre} width={11} flow={flow / 2} label="Second drainage line" onClick={(e) => onPop("tip-drain2", e)} shake={n.chatter} />}
      <Tube pts={drainLine} color={pre} width={12.5} flow={flow} label="Drainage line" onClick={(e) => onPop("venous", e)} shake={n.chatter} />
      {twoOxys && (
        <g>
          <Tube pts={PARALLEL_IN} color={pre} width={9} flow={flow / 2} />
          <Tube pts={PARALLEL_OUT} color={post} width={9} flow={flow / 2} />
        </g>
      )}
      <Tube pts={MID_TUBE} color={pre} width={12.5} flow={flow} label="Pump to oxygenator" />
      {jugularLimb && <Tube pts={jugularLimb} color={post} width={8.5} flow={ecmo.clamped ? 0 : (c.vent_limb_flow_lpm ?? 0)} label="V-AV limb" />}
      <Tube pts={returnLine} color={post} width={12.5} flow={flow} label="Return line" onClick={(e) => onPop("tip-return", e)} />
      <Clamp on={drainLine} t={0.8} closed={ecmo.clamped} />
      <Clamp on={returnLine} t={0.2} closed={ecmo.clamped} />
      {(() => {
        const p = along(returnLine, 0.13);
        return <rect x={-12} y={-10} width={24} height={20} rx={4} fill="#27272a" stroke="#d4d4d8" strokeWidth={1.5} transform={`translate(${p.at}) rotate(${p.deg})`}><title>Flow probe</title></rect>;
      })()}

      {/* sweep gas and heater-cooler water lines */}
      <path d="M246 398Q262 408 282 424" stroke="#bef264" strokeWidth={4} fill="none" strokeDasharray={ecmo.sweep_lpm > 0 ? "7 7" : undefined} strokeOpacity={ecmo.sweep_lpm > 0 ? 1 : 0.35} className={ecmo.sweep_lpm > 0 ? "device-flow" : undefined}><title>Sweep gas</title></path>
      <g strokeWidth={4} strokeLinecap="round"><title>Heater-cooler water lines</title><path d="M350 474L372 488" stroke="#60a5fa" /><path d="M342 483L364 497" stroke="#fb923c" /></g>

      {/* oxygenator(s) */}
      {twoOxys && (
        <g pointerEvents="none">
          <image href={layer("oxygenator-b")} width={VIEW.w} height={VIEW.h} />
          <text x={OXY_B[0]} y={OXY_B[1] + 6} fontSize={17} fontWeight={700} fill="#fff" textAnchor="middle">B</text>
        </g>
      )}
      <g className="cursor-pointer" onClick={(e) => onPop("oxygenator", e)} role="button" aria-label="Oxygenator">
        <image href={layer("oxygenator")} width={VIEW.w} height={VIEW.h} pointerEvents="none" opacity={exchanging && ecmo.exchange_kind === "exchange" ? 0.4 : 1} />
        <path d={`M${OXY[0]} ${OXY[1] - OXY_HALF}l${OXY_HALF} ${OXY_HALF}l${-OXY_HALF} ${OXY_HALF}l${-OXY_HALF} ${-OXY_HALF}z`} fill="transparent" stroke={n.clot ? "#ef4444" : "none"} strokeWidth={5} strokeLinejoin="round">
          {n.clot && <animate attributeName="stroke-opacity" values="1;0.25;1" dur="1.2s" repeatCount="indefinite" />}
        </path>
        <path d={`M${OXY[0]} ${OXY[1] - 46}l46 46l-46 46l-46 -46z`} fill="rgb(52,92,200)" opacity={0.75 * (1 - redness(n.post_so2 ?? 1))} pointerEvents="none" />
        {n.clot && [[-22, -6, 8], [-4, -26, 6], [14, -10, 9], [4, 12, 7], [-10, 22, 6], [24, 6, 5]].map(([x, y, r]) => <ellipse key={`${x}${y}`} cx={OXY[0] + x} cy={OXY[1] + y} rx={r} ry={r * 0.7} fill="#240a0a" opacity={0.85} />)}
      </g>

      {/* centrifugal pump */}
      <g className="cursor-pointer" onClick={(e) => onPop("pump", e)} role="button" aria-label="Centrifugal pump">
        <image href={layer("pump")} width={VIEW.w} height={VIEW.h} pointerEvents="none" />
        <circle cx={PUMP[0]} cy={PUMP[1]} r={40} fill="transparent" stroke={pumpAlert ? "#ef4444" : "none"} strokeWidth={5} />
        <g pointerEvents="none">
          <circle cx={PUMP[0]} cy={PUMP[1]} r={20} fill={pre} fillOpacity={0.75} />
          <g stroke="#f4f4f5" strokeWidth={2.6} strokeLinecap="round" fill="none">
            {[0, 60, 120, 180, 240, 300].map((a) => <path key={a} d={`M${PUMP[0]} ${PUMP[1] - 4}q8 -5 5 -13`} transform={`rotate(${a} ${PUMP[0]} ${PUMP[1]})`} />)}
            {spin > 0 && <animateTransform attributeName="transform" type="rotate" from={`0 ${PUMP[0]} ${PUMP[1]}`} to={`360 ${PUMP[0]} ${PUMP[1]}`} dur={`${spin.toFixed(2)}s`} repeatCount="indefinite" />}
          </g>
          {n.air && [[-9, -5], [2, -10], [9, 1], [-3, 6]].map(([x, y]) => <circle key={x} cx={PUMP[0] + x} cy={PUMP[1] + y} r={4.5} fill="#fff" fillOpacity={0.9} />)}
        </g>
      </g>

      {/* CRRT in line: access after the oxygenator, return before it */}
      {crrt && (
        <g aria-label="CRRT connected to the ECMO circuit">
          <Tube pts={CRRT_ACCESS} color={post} width={6} flow={crrtRuns ? 2 : 0} />
          <Tube pts={CRRT_RETURN} color={post} width={6} flow={crrtRuns ? 2 : 0} />
          <rect x={CRRT_BOX.x} y={CRRT_BOX.y} width={CRRT_BOX.w} height={CRRT_BOX.h} rx={8} fill="#0f2b2a" stroke={crrt.alarm ? RED : "#2dd4bf"} strokeWidth={crrt.alarm ? 3.5 : 2} />
          <g textAnchor="middle" fill="#ccfbf1" fontSize={12.5}>
            <text x={CRRT_BOX.x + 38} y={CRRT_BOX.y + 17} fontSize={14} fontWeight={700}>CRRT</text>
            <text x={CRRT_BOX.x + 38} y={CRRT_BOX.y + 32}>{crrt.modality}</text>
            <text x={CRRT_BOX.x + 38} y={CRRT_BOX.y + 47}>{crrtRuns ? `${Math.round(crrt.blood_flow_lpm * 1000)} mL/min` : crrt.state.replace("_", " ")}</text>
            <text x={CRRT_BOX.x + 38} y={CRRT_BOX.y + 63} fontSize={11.5}>{fmt(crrt.p_access)} / {fmt(crrt.p_return)}<title>Access / return pressure, mmHg</title></text>
          </g>
        </g>
      )}

      {/* distal perfusion cannula */}
      {c.dpc?.present && <Tube pts={dpcPath} color={c.dpc.patent ? post : "#52525b"} width={4.5} flow={c.dpc.patent ? flow / 3 : 0} label="Distal perfusion cannula" onClick={(e) => onPop("dpc", e)} />}

      <Labels labels={labels} />

      {drain2 && <Tip at={drain2.tip} color={pre} label="Second drainage cannula tip" onClick={(e) => onPop("tip-drain2", e)} />}
      <Tip at={drain.tip} color={pre} label="Drainage cannula tip" onClick={(e) => onPop("tip-venous", e)} />
      {ret && <Tip at={ret.tip} color={post} label="Return cannula tip" onClick={(e) => onPop("tip-return", e)} />}

      {ecmo.clamped && <text x={VIEW.w / 2 + 60} y={VIEW.h - 16} fontSize={24} fontWeight={700} fill={RED} stroke="#0c0f14" strokeWidth={6} paintOrder="stroke" textAnchor="middle">LINES CLAMPED</text>}
    </svg>
  );
}
