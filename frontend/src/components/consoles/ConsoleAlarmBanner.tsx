"use client";

import { useState } from "react";
import { useAlarmTone } from "@/lib/alarmTone";
import type { Alarm } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

const EMPTY: Alarm[] = [];

/**
 * Device console alarm banner: red for high-priority (critical) alarms, yellow for advisories,
 * with its own audio mute toggle. The bedside monitor's "Mute alarms" (global) silences every console too.
 * `titles` maps alarm codes to the console's banner wording.
 */
export default function ConsoleAlarmBanner({ source, titles }: { source: string; titles: Record<string, string> }) {
  const [localMuted, setLocalMuted] = useState(false);
  const globalMuted = useSimStore((s) => s.muted);
  const muted = globalMuted || localMuted;
  const alarms = useSimStore((s) => s.readouts?.alarms ?? EMPTY).filter((a) => a.source === source);
  useAlarmTone(() => {
    const list = (useSimStore.getState().readouts?.alarms ?? EMPTY).filter((a) => a.source === source);
    if (list.some((a) => a.priority === "high")) return "high";
    return list.length ? "low" : null;
  }, muted);

  const sorted = [...alarms].sort((a, b) => (a.priority === "high" ? 0 : 1) - (b.priority === "high" ? 0 : 1));
  const top = sorted[0];
  const critical = top?.priority === "high";
  return (
    <div
      className={`flex min-h-14 items-center gap-3 px-3 py-2 ${
        !top ? "bg-zinc-900 text-zinc-400" : critical ? "animate-pulse bg-red-600 text-white" : "bg-yellow-400 text-black"
      }`}
      role="alert"
    >
      <div className="flex-1">
        {top ? (
          <>
            <div className="text-sm font-extrabold uppercase tracking-wide">{titles[top.code] ?? top.code}</div>
            <div className="text-xs opacity-90">{top.message}</div>
            {sorted.length > 1 && (
              <div className="mt-0.5 text-[11px] font-semibold opacity-80">
                + {sorted.slice(1).map((a) => titles[a.code] ?? a.code).join(" · ")}
              </div>
            )}
          </>
        ) : (
          <div className="text-xs font-semibold uppercase tracking-wide">No active alarms</div>
        )}
      </div>
      <button
        onClick={() => setLocalMuted((m) => !m)}
        aria-pressed={muted}
        title={globalMuted ? "All alarms are muted from the bedside monitor" : "Mute this console only"}
        className={`rounded border px-2 py-1 text-xs font-semibold ${
          top && !critical ? "border-black/40" : "border-white/40"
        }`}
      >
        {globalMuted ? "🔇 All muted" : muted ? "🔇 Audio off" : "🔊 Audio on"}
      </button>
    </div>
  );
}
