"use client";

import { useState } from "react";
import ConsoleAlarmBanner from "@/components/consoles/ConsoleAlarmBanner";
import Readout from "@/components/consoles/ConsoleReadout";
import ScrollingTrace from "@/components/consoles/ScrollingTrace";
import type { ImpellaDevice } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

function alarmTitles(device: ImpellaDevice): Record<string, string> {
  const name = device === "impella_rp" ? "Right-sided microaxial pump" : "Microaxial pump";
  return {
    [`${device}.suction`]: "Suction",
    [`${device}.position`]: `${name} position wrong`,
    [`${device}.purge_pressure_high`]: "High purge pressure",
    [`${device}.purge_blocked`]: "Purge system blocked",
    [`${device}.purge_pressure_low`]: "Low purge pressure",
    [`${device}.p0`]: `${name} at P0`,
  };
}

const P_LEVELS = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9];


function PLevelSelector({ current, device }: { current: number; device: ImpellaDevice }) {
  const [pending, setPending] = useState<number | null>(null);
  const setImpellaPLevel = useSimStore((s) => s.setImpellaPLevel);
  return (
    <div>
      <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-white/50">Performance level</div>
      <div className="grid grid-cols-10 gap-1">
        {P_LEVELS.map((p) => (
          <button
            key={p}
            onClick={() => setPending(p === current ? null : p)}
            className={`rounded py-1 font-mono text-sm font-bold ${
              p === current
                ? "bg-sky-500 text-black"
                : p === pending
                  ? "bg-amber-400 text-black ring-2 ring-amber-200"
                  : "bg-white/10 text-white hover:bg-white/20"
            }`}
          >
            P{p}
          </button>
        ))}
      </div>
      {pending !== null && (
        <div className="mt-2 flex items-center gap-2 rounded border border-amber-400/60 bg-amber-400/10 px-2 py-1.5 text-sm">
          <span className="flex-1">
            Change <b>P{current}</b> → <b>P{pending}</b>?
          </span>
          <button
            onClick={() => {
              setImpellaPLevel(pending, device);
              setPending(null);
            }}
            className="rounded bg-amber-400 px-3 py-1 font-semibold text-black"
          >
            Confirm
          </button>
          <button onClick={() => setPending(null)} className="rounded border border-white/30 px-3 py-1">
            Cancel
          </button>
        </div>
      )}
    </div>
  );
}

function QuickActions({ device }: { device: ImpellaDevice }) {
  const [open, setOpen] = useState(false);
  const setPosition = useSimStore((s) => s.setImpellaPosition);
  const purge = useSimStore((s) => s.impellaPurge);
  const setDextrose = useSimStore((s) => s.setPurgeDextrose);
  const dextrose = useSimStore((s) => s.readouts?.[device]?.purge_dextrose_percent);
  const lastReply = useSimStore((s) => s.lastReply);
  return (
    <div className="border-t border-white/10">
      <button onClick={() => setOpen((o) => !o)} className="flex w-full justify-between px-3 py-2 text-sm font-semibold" aria-expanded={open}>
        <span>Quick actions</span>
        <span className="text-white/50">{open ? "▾" : "▸"}</span>
      </button>
      {open && (
        <div className="space-y-2 px-3 pb-3 text-sm">
          <div className="flex flex-wrap gap-2">
            <button onClick={() => setPosition("correct", device)} className="rounded bg-sky-700 px-3 py-1.5 font-semibold hover:bg-sky-600">
              Reposition cannula (under imaging)
            </button>
            <button onClick={() => purge("flush", device)} className="rounded bg-zinc-700 px-3 py-1.5 font-semibold hover:bg-zinc-600">
              Reset purge (flush)
            </button>
            <button onClick={() => purge("replace_cassette", device)} className="rounded bg-zinc-700 px-3 py-1.5 font-semibold hover:bg-zinc-600">
              Replace purge cassette
            </button>
          </div>
          <div className="flex items-center gap-2">
            <span className="text-white/60">Purge solution</span>
            {([5, 10, 20] as const).map((d) => (
              <button
                key={d}
                onClick={() => setDextrose(d, device)}
                className={`rounded px-2 py-1 font-mono text-xs ${dextrose === d ? "bg-sky-500 text-black" : "bg-white/10"}`}
              >
                D{d}
              </button>
            ))}
          </div>
          {lastReply && <p className={`text-xs ${lastReply.ok ? "text-emerald-400" : "text-red-400"}`}>{lastReply.text}</p>}
        </div>
      )}
    </div>
  );
}

/** microaxial pump controller. device="impella_rp" shows the right-sided pump (RA -> PA): its placement signal is PA
 * pressure (RV-shaped if the outlet falls back into the RV), drawn against the CVP. */
export default function ImpellaConsole({ device = "impella" }: { device?: ImpellaDevice }) {
  const imp = useSimStore((s) => s.readouts?.[device]);
  const rp = device === "impella_rp";
  const insert = useSimStore((s) => s.insertImpella);
  const connected = useSimStore((s) => s.status === "open");

  return (
    <section className="overflow-hidden rounded-lg border border-white/20 bg-zinc-950 text-white">
      <header className="flex items-center justify-between border-b border-white/10 px-3 py-2">
        <span className="text-sm font-bold tracking-wide">Microaxial pump controller {imp && !rp ? `· ${imp.model === "5.5" ? "surgical" : "percutaneous"}` : ""}{rp ? " (right side, RA → PA)" : ""}</span>
        {imp && <span className="font-mono text-xs text-white/60">{Math.round(imp.rpm).toLocaleString()} rpm</span>}
      </header>
      {!imp ? (
        <div className="flex flex-col items-start gap-3 p-4 text-sm">
          <p className="text-white/70">No microaxial pump in place.</p>
          <div className="flex gap-2">
            <button disabled={!connected} onClick={() => insert("CP")} className="rounded bg-sky-600 px-3 py-1.5 font-semibold disabled:opacity-40">
              Insert percutaneous microaxial pump (P2)
            </button>
            <button disabled={!connected} onClick={() => insert("5.5")} className="rounded bg-sky-800 px-3 py-1.5 font-semibold disabled:opacity-40">
              Insert surgical microaxial pump (P2)
            </button>
          </div>
        </div>
      ) : (
        <>
          <ConsoleAlarmBanner source={device} titles={alarmTitles(device)} />
          <div className="grid grid-cols-[1fr_150px]">
            <div className="divide-y divide-white/10">
              <ScrollingTrace
                title="Placement signal"
                traces={
                  rp
                    ? [
                        { channel: "rpplace", color: "#facc15", label: "PA" },
                        { channel: "cvp", color: "#60a5fa", label: "RA" },
                      ]
                    : [
                        { channel: "placement", color: "#ff4d4d", label: "Ao" },
                        { channel: "lvp", color: "#d4d4d8", label: "LV" },
                      ]
                }
                unit="mmHg"
                autoStep={rp ? 10 : 20}
                minSpan={rp ? 30 : 60}
                className="h-32"
              />
              <ScrollingTrace
                title="Motor current"
                traces={[{ channel: rp ? "rpmotor" : "motor", color: "#3ee07a", label: "mA" }]}
                unit="mA"
                autoStep={100}
                minSpan={200}
                className="h-32"
              />
            </div>
            <div className="space-y-1.5 border-l border-white/10 p-2">
              <Readout
                label="Flow"
                value={imp.flow_lpm.toFixed(1)}
                unit="L/min"
                sub={`min ${imp.flow_min_lpm.toFixed(1)} · max ${imp.flow_max_lpm.toFixed(1)}`}
                tone={imp.suction ? "text-red-400" : "text-white"}
              />
              <Readout label="Purge pressure" value={String(Math.round(imp.purge_pressure_mmhg))} unit="mmHg" tone={imp.purge_pressure_mmhg > 1100 ? "text-yellow-300" : "text-white"} />
              <Readout label="Purge flow" value={imp.purge_flow_ml_hr.toFixed(1)} unit="mL/hr" sub={`D${imp.purge_dextrose_percent}`} />
              <Readout label="Motor current" value={String(Math.round(imp.motor_current_ma))} unit="mA" />
            </div>
          </div>
          <div className="border-t border-white/10 p-3">
            <PLevelSelector current={imp.p_level} device={device} />
          </div>
          <QuickActions device={device} />
        </>
      )}
    </section>
  );
}
