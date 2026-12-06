"use client";

import BedsideMonitor from "@/components/monitors/BedsideMonitor";
import BedsideInfusionsPanel from "@/components/consoles/BedsideInfusionsPanel";
import ImpellaConsole from "@/components/consoles/ImpellaConsole";
import EcmoConsole from "@/components/consoles/EcmoConsole";
import { useTelemetrySocket } from "@/hooks/useTelemetrySocket";

/**
 * CICU cockpit: bedside monitor + infusions on the left, device consoles on
 * the right. Collapses to a single column on narrow screens.
 */
export default function SimulationRoom({ roomId, scenario }: { roomId: string; scenario?: string }) {
  useTelemetrySocket(roomId, scenario);
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
      <section aria-label="Bedside" className="min-w-0 space-y-4">
        <BedsideMonitor />
        <BedsideInfusionsPanel />
      </section>
      <section aria-label="Device consoles" className="min-w-0 space-y-4">
        <ImpellaConsole />
        <EcmoConsole />
      </section>
    </div>
  );
}
