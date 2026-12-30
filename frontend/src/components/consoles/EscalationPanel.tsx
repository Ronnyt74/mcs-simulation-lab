"use client";

import { useState } from "react";
import { useShallow } from "zustand/react/shallow";
import { useSimStore } from "@/store/useSimStore";
import type { RemovableDevice, VentSite } from "@/lib/telemetry";

/**
 * Escalate / de-escalate mechanical support from the bedside: cannulate for ECMO, place a pump or balloon,
 * add a surgical vent, or take a device out. Device-selection cases start with no support (or the wrong
 * support) and the team decides here. Placing a device is the attending's call; the device's own console
 * appears once it is in.
 */
export default function EscalationPanel() {
  const d = useSimStore(
    useShallow((s) => ({
      ecmo: s.readouts?.ecmo ? (s.readouts.ecmo.mode as string) : null,
      impella: !!s.readouts?.impella,
      rp: !!s.readouts?.impella_rp,
      iabp: !!s.readouts?.iabp,
      hm3: !!s.readouts?.heartmate3,
      rvad: !!s.readouts?.rvad,
      lvad: !!s.readouts?.temp_lvad,
      vent: !!s.readouts?.ecmo?.surgical_vent,
    })),
  );
  const connected = useSimStore((s) => s.status === "open");
  const lastReply = useSimStore((s) => s.lastReply);
  const initiateEcmo = useSimStore((s) => s.initiateEcmo);
  const insertImpella = useSimStore((s) => s.insertImpella);
  const insertIabp = useSimStore((s) => s.insertIabp);
  const insertTemporaryVad = useSimStore((s) => s.insertTemporaryVad);
  const insertLvVent = useSimStore((s) => s.insertLvVent);
  const removeDevice = useSimStore((s) => s.removeDevice);
  const [open, setOpen] = useState(false);
  const [confirm, setConfirm] = useState<RemovableDevice | null>(null);

  const btn = "rounded border border-white/15 bg-white/5 px-2.5 py-1.5 text-left text-xs hover:bg-white/10 disabled:opacity-35";
  const group = (title: string, children: React.ReactNode) => (
    <div className="space-y-1.5">
      <h4 className="text-[11px] font-semibold uppercase tracking-wider text-white/45">{title}</h4>
      <div className="flex flex-wrap gap-1.5">{children}</div>
    </div>
  );
  const option = (label: string, hint: string, onClick: () => void, disabled = false) => (
    <button key={label} disabled={!connected || disabled} onClick={onClick} className={btn} title={hint}>
      <span className="block font-semibold text-white">{label}</span>
      <span className="text-[10px] text-white/50">{hint}</span>
    </button>
  );
  const present: [RemovableDevice, string][] = [
    ...(d.ecmo ? [["ecmo", `${d.ecmo}-ECMO (decannulate)`] as [RemovableDevice, string]] : []),
    ...(d.vent ? [["lv_vent", "Surgical vent"] as [RemovableDevice, string]] : []),
    ...(d.impella ? [["impella", "Microaxial pump"] as [RemovableDevice, string]] : []),
    ...(d.rp ? [["impella_rp", "Right-sided microaxial pump"] as [RemovableDevice, string]] : []),
    ...(d.iabp ? [["iabp", "IABP"] as [RemovableDevice, string]] : []),
    ...(d.rvad ? [["rvad", "Temporary RVAD"] as [RemovableDevice, string]] : []),
    ...(d.lvad ? [["temp_lvad", "Temporary LVAD"] as [RemovableDevice, string]] : []),
  ];
  const vent = (site: VentSite, label: string, hint: string) => option(label, hint, () => insertLvVent(site, 20, 40), !d.ecmo || d.ecmo !== "VA" || d.vent);

  return (
    <section className="overflow-hidden rounded-lg border border-amber-400/30 bg-zinc-950 text-white" aria-label="Escalate support">
      <header className="flex items-center justify-between border-b border-white/10 px-3 py-2">
        <span className="text-sm font-bold tracking-wide">Escalate / change support</span>
        <button onClick={() => setOpen((o) => !o)} className="rounded px-2 py-0.5 text-xs text-white/70 hover:bg-white/10" aria-expanded={open}>
          {open ? "Hide ▲" : "Show options ▼"}
        </button>
      </header>
      {open && (
        <div className="space-y-3 p-3">
          {group(
            "Extracorporeal",
            <>
              {option("Peripheral VA-ECMO", "femoral vein → femoral artery, antegrade distal perfusion cannula", () => initiateEcmo("VA", 3400, "femoral", true), !!d.ecmo || d.lvad)}
              {option("Peripheral VA-ECMO, no distal cannula", "femoral vein → femoral artery, leg left unprotected", () => initiateEcmo("VA", 3400, "femoral", false), !!d.ecmo || d.lvad)}
              {option("Central VA-ECMO", "RA → ascending aorta (open chest)", () => initiateEcmo("VA", 3400, "central"), !!d.ecmo || d.lvad)}
              {option("Axillary VA-ECMO", "femoral vein → axillary artery", () => initiateEcmo("VA", 3400, "axillary"), !!d.ecmo || d.lvad)}
              {option("VV-ECMO", "femoral drainage → jugular return", () => initiateEcmo("VV", 3000), !!d.ecmo)}
            </>,
          )}
          {group(
            "Left-sided",
            <>
              {option("Percutaneous microaxial pump", "transvalvular LV → aorta", () => insertImpella("CP", 2), d.impella || d.hm3)}
              {option("Surgical microaxial pump", "surgical axillary, transvalvular", () => insertImpella("5.5", 2), d.impella || d.hm3)}
              {option("IABP 40 mL", "counterpulsation 1:1", () => insertIabp(40), d.iabp)}
              {option("Surgical LVAD (LA)", "LA → aorta, centrifugal", () => insertTemporaryVad("LVAD", 3000, "la", "surgical"), d.lvad || d.hm3)}
              {option("Surgical LVAD (LV apex)", "LV apex → aorta, centrifugal", () => insertTemporaryVad("LVAD", 3000, "lv", "surgical"), d.lvad || d.hm3)}
              {option("Percutaneous LA → FA VAD", "transseptal LA → femoral artery", () => insertTemporaryVad("LVAD", 4500, "la", "LA_FA_Transseptal"), d.lvad || !!d.ecmo || d.hm3)}
            </>,
          )}
          {group(
            "Right-sided",
            <>
              {option("Right-sided microaxial pump", "IVC/RA → PA, axial", () => insertImpella("RP", 4), d.rp || d.rvad)}
              {option("Temporary RVAD", "RA → PA, dual-lumen centrifugal", () => insertTemporaryVad("RVAD", 3000), d.rp || d.rvad)}
            </>,
          )}
          {group(
            "Vent on VA-ECMO (into the venous limb)",
            <>
              {vent("lv_apex", "LV apex vent", "surgical, direct LV")}
              {vent("rspv_lv", "RSPV → LV vent", "via right superior pulmonary vein")}
              {vent("la", "LA vent / transseptal LA drainage", "LA decompression (LAVA-type)")}
              {vent("pa", "PA vent", "main pulmonary artery")}
            </>,
          )}
          {present.length > 0 &&
            group(
              "Remove / decannulate",
              present.map(([dev, label]) =>
                confirm === dev ? (
                  <span key={dev} className="flex items-center gap-1 text-xs">
                    <button disabled={!connected} onClick={() => { removeDevice(dev); setConfirm(null); }} className="rounded bg-red-700 px-2 py-1 font-semibold">
                      Confirm remove {label}
                    </button>
                    <button onClick={() => setConfirm(null)} className="rounded px-2 py-1 text-white/60 hover:bg-white/10">Cancel</button>
                  </span>
                ) : (
                  <button key={dev} disabled={!connected} onClick={() => setConfirm(dev)} className={`${btn} border-red-400/30`}>
                    <span className="block font-semibold text-red-200">Remove {label}</span>
                  </button>
                ),
              ),
            )}
          {lastReply && <p className={`text-xs ${lastReply.ok ? "text-emerald-400" : "text-red-400"}`}>{lastReply.text}</p>}
          <p className="text-[10px] text-white/40">Devices start at low support: titrate them on their console once they are in.</p>
        </div>
      )}
    </section>
  );
}
