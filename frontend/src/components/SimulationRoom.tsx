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
import AbgDrawer from "@/components/labs/AbgDrawer";
import ScenarioPresetBar from "@/components/ScenarioPresetBar";
import VoiceCommsBar from "@/components/comms/VoiceCommsBar";
import EndDrillButton from "@/components/debrief/EndDrillButton";
import { useTelemetrySocket } from "@/hooks/useTelemetrySocket";
import { useShallow } from "zustand/react/shallow";
import { useSimStore } from "@/store/useSimStore";

/**
 * CICU cockpit: preset bar on top; bedside monitor, labs and bedside controls on the left; echo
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
  return (
    <>
      <div className="mb-2 flex justify-end">
        <EndDrillButton roomId={roomId} />
      </div>
      <ScenarioPresetBar currentScenario={scenario} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <section aria-label="Bedside" className="min-w-0 space-y-4">
          <BedsideMonitor />
          <AbgDrawer />
          <BedsideInfusionsPanel />
          <VentilatorPanel />
        </section>
        <section aria-label="Imaging and device consoles" className="min-w-0 space-y-4">
          <DynamicTeeViewport />
          {has.hm3 && <HeartMate3Console />}
          {(has.iabp || hadIabp) && <IabpConsole />}
          {showImpella && <ImpellaConsole />}
          {has.ecmo && <EcmoConsole />}
        </section>
      </div>
      {/* room for the docked comms bar + transcript */}
      <div className="h-72" aria-hidden />
      <VoiceCommsBar roomId={roomId} />
    </>
  );
}
