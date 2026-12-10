"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { fmtT, type SessionLog } from "@/lib/debrief";

/**
 * Post-run timeline: MAP + PCWP (mmHg) and total flow (L/min) as two small panels sharing one time
 * axis (never a dual y-axis), with an event lane underneath: alarms (red), diagnostic checks (blue),
 * device/drip interventions (green) and team orders (purple). Hover shows a crosshair and the values
 * and events at that time.
 *
 * Colours: dark-surface palette steps checked with the dataviz validator (series: #d28e05 / #e24d8b,
 * flow #00a888; event kinds: #eb6263 / #338ced / #0aac23 / #9887ef - all checks pass on #191919).
 */

const C = {
  map: "#d28e05",
  pcwp: "#e24d8b",
  flow: "#00a888",
  alarm: "#eb6263",
  diag: "#338ced",
  action: "#0aac23",
  order: "#9887ef",
  grid: "rgba(255,255,255,0.08)",
  axis: "rgba(255,255,255,0.45)",
};

type Lane = "alarm" | "diag" | "action" | "order";
interface Ev {
  t: number;
  end?: number | null;
  lane: Lane;
  text: string;
}
const LANES: { key: Lane; label: string; color: string }[] = [
  { key: "alarm", label: "Alarms", color: C.alarm },
  { key: "diag", label: "Diagnostics", color: C.diag },
  { key: "action", label: "Interventions", color: C.action },
  { key: "order", label: "Team orders", color: C.order },
];

function niceMax(v: number, step: number): number {
  return Math.max(step, Math.ceil(v / step) * step);
}

export default function EventTimelineChart({ session }: { session: SessionLog }) {
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(900);
  const [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(480, Math.floor(e.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const events = useMemo<Ev[]>(() => {
    const out: Ev[] = [];
    for (const b of session.breaches) out.push({ t: b.onset_s, end: b.resolved_s ?? session.duration_s, lane: "alarm", text: b.label });
    for (const d of session.diagnostics) out.push({ t: d.t_s, lane: "diag", text: `${d.type.toUpperCase()} (${d.actor?.name ?? "?"})` });
    for (const a of session.actions) {
      if (a.command_type === "draw_abg" || a.actor?.kind === "system") continue;
      const delta = Object.entries(a.delta)
        .map(([k, d]) => (d.from !== null && d.from !== undefined ? `${k} ${d.from}→${d.to}` : `${k} ${d.to}`))
        .join(", ");
      const drug = typeof a.command.drug === "string" ? ` ${a.command.drug}` : "";
      out.push({ t: a.t_s, lane: "action", text: `${a.actor?.name ?? "?"}: ${a.command_type}${drug} ${delta}` });
    }
    for (const c of session.communications)
      if (c.kind === "order" && c.actor.kind === "human") out.push({ t: c.t_s, lane: "order", text: `${c.actor.name}: “${c.text}”` });
      else if (c.kind === "team_order") out.push({ t: c.t_s, lane: "order", text: `${c.actor.name} → ${c.to?.name ?? "?"}: “${c.text}”` });
      else if (c.kind === "team_callout") out.push({ t: c.t_s, lane: "order", text: `📣 ${c.actor.name}: ${c.text}` });
    return out;
  }, [session]);

  const T = Math.max(10, session.duration_s);
  const trends = session.trends;
  const m = { l: 82, r: 64, t: 10 };
  const pw = width - m.l - m.r;
  const hP = 150;
  const hF = 80;
  const gap = 22;
  const laneH = 16;
  const yP0 = m.t;
  const yF0 = yP0 + hP + gap;
  const yE0 = yF0 + hF + gap;
  const height = yE0 + LANES.length * laneH + 26;
  const x = (t: number) => m.l + (t / T) * pw;
  const pMax = niceMax(Math.max(80, ...trends.map((p) => Math.max(p.map, p.pcwp))), 20);
  const fMax = niceMax(Math.max(4, ...trends.map((p) => p.total_flow)), 1);
  const yP = (v: number) => yP0 + hP - (v / pMax) * hP;
  const yF = (v: number) => yF0 + hF - (v / fMax) * hF;
  const path = (key: "map" | "pcwp" | "total_flow", y: (v: number) => number) =>
    trends.map((p, i) => `${i ? "L" : "M"}${x(p.t_s).toFixed(1)},${y(p[key]).toFixed(1)}`).join("");
  const last = trends[trends.length - 1];
  const tickStep = T > 600 ? 120 : T > 240 ? 60 : 30;
  const ticks = Array.from({ length: Math.floor(T / tickStep) + 1 }, (_, i) => i * tickStep);

  const at = hover === null ? null : trends.reduce((best, p) => (Math.abs(p.t_s - hover) < Math.abs(best.t_s - hover) ? p : best), trends[0]);
  const near = hover === null ? [] : events.filter((e) => (e.end ? hover >= e.t - 2 && hover <= e.end + 2 : Math.abs(e.t - hover) <= Math.max(3, T / 120)));

  return (
    <div ref={wrap} className="relative">
      <div className="mb-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-white/70" aria-label="Legend">
        {[
          ["MAP", C.map],
          ["PCWP", C.pcwp],
          ["Total flow", C.flow],
        ].map(([l, c]) => (
          <span key={l} className="flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-4 rounded" style={{ background: c }} />
            {l}
          </span>
        ))}
        <span className="text-white/30">|</span>
        {LANES.map((l) => (
          <span key={l.key} className="flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: l.color }} />
            {l.label}
          </span>
        ))}
      </div>
      <svg
        width={width}
        height={height}
        role="img"
        aria-label="Haemodynamic trends and team events over the drill"
        onPointerMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          const t = ((e.clientX - r.left - m.l) / pw) * T;
          setHover(t >= 0 && t <= T ? t : null);
        }}
        onPointerLeave={() => setHover(null)}
        className="select-none"
      >
        {/* pressure panel */}
        {[0, 0.25, 0.5, 0.75, 1].map((f) => (
          <g key={`p${f}`}>
            <line x1={m.l} x2={m.l + pw} y1={yP(f * pMax)} y2={yP(f * pMax)} stroke={C.grid} />
            <text x={m.l - 6} y={yP(f * pMax) + 3} fill={C.axis} fontSize={10} textAnchor="end">
              {Math.round(f * pMax)}
            </text>
          </g>
        ))}
        <text x={m.l} y={yP0 - 1} fill={C.axis} fontSize={10}>
          mmHg
        </text>
        {/* breach bands behind the lines */}
        {events
          .filter((e) => e.lane === "alarm")
          .map((e, i) => (
            <rect key={`band${i}`} x={x(e.t)} width={Math.max(1, x(e.end ?? T) - x(e.t))} y={yP0} height={hP} fill={C.alarm} opacity={0.06} />
          ))}
        <path d={path("map", yP)} fill="none" stroke={C.map} strokeWidth={2} strokeLinejoin="round" />
        <path d={path("pcwp", yP)} fill="none" stroke={C.pcwp} strokeWidth={2} strokeLinejoin="round" />
        {last && (
          <>
            <text x={x(last.t_s) + 6} y={yP(last.map) + 3} fill="rgba(255,255,255,0.85)" fontSize={11}>
              MAP {last.map}
            </text>
            <text x={x(last.t_s) + 6} y={yP(last.pcwp) + (Math.abs(yP(last.pcwp) - yP(last.map)) < 12 ? 14 : 3)} fill="rgba(255,255,255,0.85)" fontSize={11}>
              PCWP {last.pcwp}
            </text>
          </>
        )}
        {/* flow panel */}
        {[0, 0.5, 1].map((f) => (
          <g key={`f${f}`}>
            <line x1={m.l} x2={m.l + pw} y1={yF(f * fMax)} y2={yF(f * fMax)} stroke={C.grid} />
            <text x={m.l - 6} y={yF(f * fMax) + 3} fill={C.axis} fontSize={10} textAnchor="end">
              {(f * fMax).toFixed(f * fMax % 1 ? 1 : 0)}
            </text>
          </g>
        ))}
        <text x={m.l} y={yF0 - 3} fill={C.axis} fontSize={10}>
          L/min
        </text>
        <path d={path("total_flow", yF)} fill="none" stroke={C.flow} strokeWidth={2} strokeLinejoin="round" />
        {last && (
          <text x={x(last.t_s) + 6} y={yF(last.total_flow) + 3} fill="rgba(255,255,255,0.85)" fontSize={11}>
            Flow {last.total_flow}
          </text>
        )}
        {/* event lanes */}
        {LANES.map((l, i) => {
          const y = yE0 + i * laneH + laneH / 2;
          return (
            <g key={l.key}>
              <text x={m.l - 6} y={y + 3} fill={C.axis} fontSize={9.5} textAnchor="end">
                {l.label.split(" ")[0]}
              </text>
              <line x1={m.l} x2={m.l + pw} y1={y} y2={y} stroke={C.grid} />
              {events
                .filter((e) => e.lane === l.key)
                .map((e, j) =>
                  e.end !== undefined ? (
                    <g key={j}>
                      <rect x={x(e.t)} y={y - 4} width={Math.max(4, x(e.end ?? T) - x(e.t))} height={8} rx={4} fill={l.color} opacity={0.85} />
                    </g>
                  ) : (
                    <circle key={j} cx={x(e.t)} cy={y} r={4.5} fill={l.color} stroke="#191919" strokeWidth={2} />
                  ),
                )}
            </g>
          );
        })}
        {/* time axis */}
        {ticks.map((t) => (
          <text key={t} x={x(t)} y={height - 8} fill={C.axis} fontSize={10} textAnchor="middle">
            {fmtT(t).slice(2)}
          </text>
        ))}
        {/* crosshair */}
        {hover !== null && (
          <line x1={x(hover)} x2={x(hover)} y1={m.t} y2={yE0 + LANES.length * laneH} stroke="rgba(255,255,255,0.5)" strokeDasharray="3 3" />
        )}
        {at && hover !== null && (
          <>
            <circle cx={x(at.t_s)} cy={yP(at.map)} r={4} fill={C.map} stroke="#191919" strokeWidth={2} />
            <circle cx={x(at.t_s)} cy={yP(at.pcwp)} r={4} fill={C.pcwp} stroke="#191919" strokeWidth={2} />
            <circle cx={x(at.t_s)} cy={yF(at.total_flow)} r={4} fill={C.flow} stroke="#191919" strokeWidth={2} />
          </>
        )}
      </svg>
      {hover !== null && at && (
        <div
          className="pointer-events-none absolute z-10 max-w-xs rounded-md border border-white/20 bg-zinc-900/95 px-3 py-2 text-xs shadow-lg"
          style={{ left: Math.min(width - 260, x(hover) + 12), top: 28 }}
        >
          <div className="font-mono text-white">{fmtT(at.t_s)}</div>
          <div className="mt-1 grid grid-cols-[auto_auto] gap-x-3 text-white/85">
            <span>MAP</span>
            <span className="text-right font-mono">{at.map} mmHg</span>
            <span>PCWP</span>
            <span className="text-right font-mono">{at.pcwp} mmHg</span>
            <span>Total flow</span>
            <span className="text-right font-mono">{at.total_flow} L/min</span>
          </div>
          {near.slice(0, 5).map((e, i) => (
            <div key={i} className="mt-1 flex gap-1.5 text-white/80">
              <span className="mt-1 inline-block h-2 w-2 shrink-0 rounded-full" style={{ background: LANES.find((l) => l.key === e.lane)!.color }} />
              <span>
                {fmtT(e.t)} {e.text}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
