"use client";

import { useState } from "react";
import type { CannulaRole, CannulaSiteKey, ECMOStatus } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";
import { CONFIG_LABEL, SITES, describeTiming, fits, siteKeyOf, sizeRange, timing, usedSites } from "@/lib/cannulaOptions";

type Choice =
  | "exchange_drainage"
  | "exchange_return"
  | "add_second_drainage"
  | "remove_second_drainage"
  | "dual_lumen"
  | "add_dpc"
  | "remove_dpc";

const CHOICE_LABEL: Record<Choice, string> = {
  exchange_drainage: "Exchange / move the drainage cannula",
  exchange_return: "Exchange / move the return cannula",
  add_second_drainage: "Add a second drainage cannula",
  remove_second_drainage: "Remove the second drainage cannula",
  dual_lumen: "Dual-lumen jugular cannula",
  add_dpc: "Place a distal perfusion cannula",
  remove_dpc: "Remove the distal perfusion cannula",
};

const range = (lo: number, hi: number) => Array.from({ length: hi - lo + 1 }, (_, i) => lo + i);

/** The current cannulae, one line each. */
export function CannulaList({ ecmo }: { ecmo: ECMOStatus }) {
  const c = ecmo.circuit?.cannulae;
  if (!c) return null;
  const dual = c.configuration === "VV_Dual_Lumen";
  return (
    <ul className="space-y-0.5 font-mono text-[11px] text-white/80">
      <li>
        <span className="text-sky-300">{dual ? "Dual-lumen" : "Drainage"}</span> {c.drainage.size_fr} Fr · {c.drainage.site} → {c.drainage.tip}
      </li>
      {c.drainage2 && (
        <li>
          <span className="text-sky-300">2nd drainage</span> {c.drainage2.size_fr} Fr · {c.drainage2.site} → {c.drainage2.tip}
        </li>
      )}
      {!dual && (
        <li>
          <span className="text-red-300">Return</span> {c.ret.size_fr} Fr · {c.ret.site} → {c.ret.tip}
        </li>
      )}
      {c.dpc?.present && (
        <li>
          <span className="text-red-300">DPC</span> {c.dpc.size_fr} Fr · {c.dpc.patent ? "patent" : "occluded"}
        </li>
      )}
      <li className="text-white/50">drainage ceiling ≈ {c.drainage_max_flow_lpm.toFixed(1)} L/min</li>
    </ul>
  );
}

/**
 * Change the cannula configuration during a case: exchange a cannula (size and/or site), add a second drainage
 * cannula, convert to or resize a dual-lumen VV cannula, place or remove the DPC. Shows only the facts (current
 * sites, sizes, the expected time off pump); it never suggests which change to make.
 */
export function CannulaChangeForm({ ecmo, initial, onDone }: { ecmo: ECMOStatus; initial?: Choice; onDone?: () => void }) {
  const changeCannula = useSimStore((s) => s.changeCannula);
  const connected = useSimStore((s) => s.status === "open");
  const c = ecmo.circuit?.cannulae;
  const mode = ecmo.mode as "VA" | "VV";
  const dual = c?.configuration === "VV_Dual_Lumen";
  const femoralReturn = mode === "VA" && ecmo.return_site === "femoral";
  const vav = (ecmo.venous_return_fraction ?? 0) > 0;
  const choices: Choice[] = [];
  if (!dual) choices.push("exchange_drainage", "exchange_return");
  if (c?.drainage2) choices.push("remove_second_drainage");
  else choices.push("add_second_drainage");
  if (mode === "VV") choices.push("dual_lumen");
  if (femoralReturn) choices.push(c?.dpc?.present ? "remove_dpc" : "add_dpc");
  const [choice, setChoice] = useState<Choice>(initial && choices.includes(initial) ? initial : choices[0]);
  const [site, setSite] = useState<CannulaSiteKey | null>(null);
  const [size, setSize] = useState<number | null>(null);
  const [withDpc, setWithDpc] = useState(true);
  if (!c) return null;

  const role: CannulaRole =
    choice === "exchange_drainage" ? "drainage" : choice === "exchange_return" ? "return" : choice.includes("second") ? "second_drainage" : choice === "dual_lumen" ? "dual_lumen" : "dpc";
  const action = choice.startsWith("remove") ? "remove" : choice.startsWith("add") ? "add" : "exchange";
  const siteRole = role === "drainage" || role === "return" || role === "second_drainage" ? role : null;
  const current = role === "drainage" ? c.drainage : role === "return" ? c.ret : role === "dual_lumen" && dual ? c.drainage : null;
  const curKey = current && siteRole ? siteKeyOf(current.site, siteRole) : null;
  const used = usedSites(c, role === "drainage" ? "drainage" : role === "return" ? "return" : undefined);
  const siteOpts = siteRole
    ? SITES.filter((s) => fits(s, siteRole, mode)).map((s) => {
        const busy = s.key !== curKey && (used.has(s.site) || (dual && s.key === "rij") || (vav && s.key === "rij"));
        const needsChest = s.key === "ra" && ecmo.return_site !== "central";
        return { ...s, disabled: busy || needsChest, note: busy ? "in use" : needsChest ? "needs open chest" : s.key === curKey ? "current" : "" };
      })
    : [];
  const chosenSite = site ?? curKey ?? siteOpts.find((s) => !s.disabled)?.key ?? null;
  const [lo, hi] = sizeRange(role, mode);
  const defSize = current ? current.size_fr : role === "dual_lumen" ? 27 : role === "dpc" ? 7 : 19;
  const chosenSize = size ?? Math.min(hi, Math.max(lo, defSize));
  const newFemArt = role === "return" && mode === "VA" && (chosenSite === "l_fem_art" || chosenSite === "r_fem_art") && chosenSite !== curKey;
  const t = timing(c, role, action, chosenSite);

  const start = () => {
    changeCannula({
      action,
      cannula: role,
      site: action !== "remove" && siteRole ? chosenSite : null,
      size_fr: action !== "remove" ? chosenSize : null,
      ...(newFemArt ? { with_dpc: withDpc } : {}),
    });
    onDone?.();
  };

  return (
    <div className="space-y-1.5 text-xs" aria-label="Change cannula">
      <label className="block">
        <span className="text-white/50">Change</span>
        <select
          value={choice}
          onChange={(e) => { setChoice(e.target.value as Choice); setSite(null); setSize(null); }}
          className="mt-0.5 w-full rounded border border-white/20 bg-zinc-900 px-1.5 py-1 text-white"
        >
          {choices.map((ch) => (
            <option key={ch} value={ch}>
              {ch === "dual_lumen" ? (dual ? "Resize the dual-lumen jugular cannula" : "Convert to a dual-lumen jugular cannula") : CHOICE_LABEL[ch]}
            </option>
          ))}
        </select>
      </label>
      {current && action === "exchange" && (
        <div className="font-mono text-white/60">
          now {current.size_fr} Fr · {current.site}
        </div>
      )}
      {action !== "remove" && siteOpts.length > 0 && (
        <label className="block">
          <span className="text-white/50">Site</span>
          <select
            value={chosenSite ?? ""}
            onChange={(e) => setSite(e.target.value as CannulaSiteKey)}
            className="mt-0.5 w-full rounded border border-white/20 bg-zinc-900 px-1.5 py-1 text-white"
          >
            {siteOpts.map((s) => (
              <option key={s.key} value={s.key} disabled={s.disabled}>
                {s.label}
                {s.note ? ` (${s.note})` : ""}
                {mode === "VV" && role === "return" ? ` → ${s.vvConfig === "VV_Fem_Fem" ? "femoro-femoral" : "femoral-jugular"}` : ""}
              </option>
            ))}
          </select>
        </label>
      )}
      {action !== "remove" && (
        <label className="block">
          <span className="text-white/50">Size ({lo}-{hi} Fr)</span>
          <select
            value={chosenSize}
            onChange={(e) => setSize(Number(e.target.value))}
            className="mt-0.5 w-full rounded border border-white/20 bg-zinc-900 px-1.5 py-1 font-mono text-white"
          >
            {range(lo, hi).map((fr) => (
              <option key={fr} value={fr}>
                {fr} Fr{current && fr === current.size_fr ? " (current)" : ""}
              </option>
            ))}
          </select>
        </label>
      )}
      {newFemArt && (
        <label className="flex items-center gap-2 text-white/80">
          <input type="checkbox" checked={withDpc} onChange={(e) => setWithDpc(e.target.checked)} className="accent-red-500" />
          Place a distal perfusion cannula with it
        </label>
      )}
      <div className="rounded bg-white/5 px-2 py-1 text-white/70">{describeTiming(t)}</div>
      <div className="grid grid-cols-[1fr_2fr] gap-1 pt-0.5">
        <button onClick={() => onDone?.()} className="rounded bg-white/10 py-1 hover:bg-white/20">
          Cancel
        </button>
        <button
          disabled={!connected}
          onClick={start}
          className={`rounded py-1 font-bold text-white disabled:opacity-40 ${t[1] > 0 ? "bg-red-700 enabled:hover:bg-red-600" : "bg-sky-700 enabled:hover:bg-sky-600"}`}
        >
          {t[1] > 0 ? `Start (${t[1]} s off pump)` : "Start"}
        </button>
      </div>
    </div>
  );
}

/** Running procedure: placing (pump on) or switch-over (off pump), with a stop while still placing. */
export function CannulaProcedureBanner({ ecmo }: { ecmo: ECMOStatus }) {
  const changeCannula = useSimStore((s) => s.changeCannula);
  const p = ecmo.circuit?.cannulae.procedure;
  if (!p) return null;
  const off = p.phase === "off_pump";
  return (
    <div
      role="status"
      className={`flex items-center justify-between gap-2 rounded border px-2 py-1.5 text-xs ${off ? "border-red-500/60 bg-red-950/40" : "border-amber-400/50 bg-amber-950/30"}`}
    >
      <span className={off ? "animate-pulse font-bold text-red-300" : "font-semibold text-amber-200"}>
        {p.label} · {off ? "LINES CLAMPED, OFF PUMP" : "placing, pump running"}
      </span>
      <span className="flex items-center gap-2">
        <span className={`font-mono text-base font-bold tabular-nums ${off ? "text-red-200" : "text-amber-100"}`}>{Math.ceil(p.remaining_s)} s</span>
        {!off && (
          <button onClick={() => changeCannula({ action: "cancel" })} className="rounded border border-white/30 px-1.5 hover:bg-white/10">
            Stop
          </button>
        )}
      </span>
    </div>
  );
}

/** ECMO console section: configuration, current cannulae, change form. */
export default function CannulaChangePanel({ ecmo }: { ecmo: ECMOStatus }) {
  const [open, setOpen] = useState(false);
  const c = ecmo.circuit?.cannulae;
  if (!c) return null;
  const busy = !!c.procedure || !!ecmo.exchange_kind;
  const config = ecmo.mode === "VA" && (ecmo.venous_return_fraction ?? 0) > 0 ? "V_AV_Hybrid" : c.configuration;
  return (
    <div className="mx-3 mb-3 space-y-1.5 rounded border border-white/10 bg-black/30 p-2 text-sm" aria-label="Cannulae">
      <div className="flex justify-between text-[10px] font-semibold uppercase tracking-wider text-white/50">
        <span>Cannulae</span>
        <span>{CONFIG_LABEL[config] ?? config}</span>
      </div>
      <CannulaList ecmo={ecmo} />
      <CannulaProcedureBanner ecmo={ecmo} />
      {!c.procedure &&
        (open ? (
          <CannulaChangeForm ecmo={ecmo} onDone={() => setOpen(false)} />
        ) : (
          <button disabled={busy} onClick={() => setOpen(true)} className="w-full rounded bg-white/10 py-1 text-xs font-semibold enabled:hover:bg-white/20 disabled:opacity-40">
            Change cannulae…
          </button>
        ))}
    </div>
  );
}
