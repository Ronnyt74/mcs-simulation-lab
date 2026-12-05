"use client";

import BedsideMonitor from "@/components/monitors/BedsideMonitor";
import BedsideInfusionsPanel from "@/components/consoles/BedsideInfusionsPanel";
import { useTelemetrySocket } from "@/hooks/useTelemetrySocket";

export default function SimulationRoom({ roomId, scenario }: { roomId: string; scenario?: string }) {
  useTelemetrySocket(roomId, scenario);
  return (
    <div className="grid gap-4 xl:grid-cols-[1fr_380px]">
      <BedsideMonitor />
      <BedsideInfusionsPanel />
    </div>
  );
}
