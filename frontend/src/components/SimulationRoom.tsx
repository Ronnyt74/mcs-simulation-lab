"use client";

import { useEffect, useState } from "react";
import BedsideMonitor from "@/components/monitors/BedsideMonitor";
import BedsideInfusionsPanel from "@/components/consoles/BedsideInfusionsPanel";
import EcmoConsole from "@/components/consoles/EcmoConsole";
import HeartMate3Console from "@/components/consoles/HeartMate3Console";
import IabpConsole from "@/components/consoles/IabpConsole";
import ImpellaConsole from "@/components/consoles/ImpellaConsole";
import VentilatorPanel from "@/components/consoles/VentilatorPanel";
import DynamicTeeViewport from "@/components/imaging/DynamicTeeViewport";
import EcmoCircuitAndCannulaMap from "@/components/imaging/EcmoCircuitAndCannulaMap";
import LabsAndOxygenationDrawer from "@/components/diagnostics/LabsAndOxygenationDrawer";
import ScenarioPresetBar from "@/components/ScenarioPresetBar";
import VoiceCommsBar from "@/components/comms/VoiceCommsBar";
import EndDrillButton from "@/components/debrief/EndDrillButton";
import { useTelemetrySocket } from "@/hooks/useTelemetrySocket";
import { useShallow } from "zustand/react/shallow";
import { useSimStore } from "@/store/useSimStore";

/**
 * CICU cockpit: labs drawer and end-drill buttons and the preset bar on top; bedside monitor and bedside controls on the left; echo
 * and the consoles for the devices in place on the right. The Impella console also appears (as an
 * escalation option) for ECMO and IABP patients. The voice comms bar (AI Perfusionist / AI Bedside RN,
 * push-to-talk, transcript) is docked at the bottom.
 */
export default function SimulationRoom({ roomId, scenario }: { roomId: string; scenario?: string }) {
  useTelemetrySocket(roomId, scenario);
  const has = useSimStore(
    useShallow((s) => ({
      ecmo: !!s.readouts?.ecmo,
      impella: !!s.readouts?.impella,
      iabp: !!s.readouts?.iabp,
      hm3: !!s.readouts?.heartmate3,
    })),
  );
  // Keep the balloon console (with "insert") and the Impella escalation option on screen after a
  // balloon is removed, e.g. after a helium leak.
  const [hadIabp, setHadIabp] = useState(false);
  useEffect(() => {
    if (has.iabp) setHadIabp(true);
  }, [has.iabp]);
  const showImpella = has.impella || has.ecmo || has.iabp || hadIabp;
  const [labsOpen, setLabsOpen] = useState(false);
  const labsPending = useSimStore((s) => s.labs.filter((l) => l.status === "pending").length);
  return (
    <>
      <div className="mb-2 flex items-center justify-end gap-2">
        <button
          onClick={() => setLabsOpen((o) => !o)}
          aria-expanded={labsOpen}
          className="rounded-lg border border-sky-400/60 bg-sky-950/60 px-4 py-2 font-semibold text-sky-100 hover:bg-sky-900/70"
        >
          Labs &amp; DO₂{labsPending > 0 ? ` · ${labsPending} pending` : ""}
        </button>
        <EndDrillButton roomId={roomId} />
      </div>
      <LabsAndOxygenationDrawer open={labsOpen} onClose={() => setLabsOpen(false)} />
      <ScenarioPresetBar currentScenario={scenario} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <section aria-label="Bedside" className="min-w-0 space-y-4">
          <BedsideMonitor />
          <BedsideInfusionsPanel />
          <VentilatorPanel />
        </section>
        <section aria-label="Imaging and device consoles" className="min-w-0 space-y-4">
          <DynamicTeeViewport />
          {has.hm3 && <HeartMate3Console />}
          {(has.iabp || hadIabp) && <IabpConsole />}
          {showImpella && <ImpellaConsole />}
          {has.ecmo && <EcmoConsole />}
          {has.ecmo && <EcmoCircuitAndCannulaMap />}
        </section>
      </div>
      {/* room for the docked comms bar + transcript */}
      <div className="h-72" aria-hidden />
      <VoiceCommsBar roomId={roomId} />
    </>
  );
}
