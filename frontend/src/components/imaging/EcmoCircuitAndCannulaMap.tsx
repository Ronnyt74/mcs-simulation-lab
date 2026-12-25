"use client";

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useShallow } from "zustand/react/shallow";
import { useSimStore } from "@/store/useSimStore";
import EcmoPatientPicture, { type PopKind } from "@/components/imaging/EcmoPatientPicture";
import { bloodColor } from "@/lib/ecmoPicture";
import type { ECMOCircuitMap, ECMOStatus } from "@/lib/telemetry";
import { CannulaChangeForm, CannulaProcedureBanner } from "@/components/consoles/CannulaChangePanel";
import { CONFIG_LABEL } from "@/lib/cannulaOptions";

/**
 * ECMO patient & circuit panel: the realistic live picture (EcmoPatientPicture), a "Values" tab listing the same
 * circuit, and the bedside actions that open from a cannula tip, the tubing, the DPC, the pump or the oxygenator.
 * Docked under the ECMO console; "Expand" goes full screen. Generic (no manufacturer names, logos or trademarks).
 */

interface Pop {
  kind: PopKind;
  x: number;
  y: number;
}

const pct = (x: number | null | undefined) => (x == null ? "--" : `${Math.round(x * 100)}%`);
const fmt = (x: number | null | undefined, d = 0) => (x == null ? "--" : x.toFixed(d));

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
  const venous = bloodColor(n.venous_so2);
  const art = bloodColor(n.post_so2);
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
          <div className="text-xs text-white/50">{configLabel[map.cannulae.configuration] ?? map.cannulae.configuration} · click a cannula tip, the tubing, the pump, the oxygenator or the DPC</div>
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
            Upper body SO₂ <b style={{ color: bloodColor(map.upper_body_so2) }} className="brightness-150">{pct(map.upper_body_so2)}</b>
          </span>
          <span>
            Lower body SO₂ <b style={{ color: bloodColor(map.lower_body_so2) }} className="brightness-150">{pct(map.lower_body_so2)}</b>
          </span>
          <span>
            Mixed venous <b style={{ color: bloodColor(map.mixed_venous_so2) }} className="brightness-150">{pct(map.mixed_venous_so2)}</b>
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
          <div className={`rounded-lg bg-black/40 p-1 ${expanded ? "mx-auto h-[82vh] max-w-[1400px]" : ""}`}>
            <EcmoPatientPicture ecmo={ecmo} map={map} onPop={openPop} />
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
