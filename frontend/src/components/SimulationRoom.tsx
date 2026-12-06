"use client";

import BedsideMonitor from "@/components/monitors/BedsideMonitor";
import BedsideInfusionsPanel from "@/components/consoles/BedsideInfusionsPanel";
import EcmoConsole from "@/components/consoles/EcmoConsole";
import Hm3Console from "@/components/consoles/Hm3Console";
import IabpConsole from "@/components/consoles/IabpConsole";
import ImpellaConsole from "@/components/consoles/ImpellaConsole";
import { useTelemetrySocket } from "@/hooks/useTelemetrySocket";
import { useShallow } from "zustand/react/shallow";
import { useSimStore } from "@/store/useSimStore";

/**
 * CICU cockpit: bedside monitor + infusions on the left, the consoles for the devices in place
 * on the right. The Impella console also appears (as an escalation option) for ECMO and IABP
 * patients, where it can be inserted as an LV vent or for more support.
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
  const showImpella = has.impella || has.ecmo || has.iabp;
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
      <section aria-label="Bedside" className="min-w-0 space-y-4">
        <BedsideMonitor />
        <BedsideInfusionsPanel />
      </section>
      <section aria-label="Device consoles" className="min-w-0 space-y-4">
        {has.hm3 && <Hm3Console />}
        {has.iabp && <IabpConsole />}
        {showImpella && <ImpellaConsole />}
        {has.ecmo && <EcmoConsole />}
        {!has.hm3 && !has.iabp && !has.ecmo && !has.impella && (
          <div className="rounded-lg border border-white/10 p-4 text-sm text-white/50">No mechanical support device in place.</div>
        )}
      </section>
    </div>
  );
}
