"use client";

import { useState } from "react";
import { debriefApi } from "@/lib/debrief";
import { useSimStore } from "@/store/useSimStore";
import DebriefDashboard from "./DebriefDashboard";

/** "End Drill & Generate Debrief": freezes the room, saves the session log and opens the debrief. */
export default function EndDrillButton({ roomId }: { roomId: string }) {
  const connected = useSimStore((s) => s.status === "open");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const end = async () => {
    if (!window.confirm("End this drill for everyone in the room and generate the debrief?")) return;
    setBusy(true);
    setError(null);
    try {
      const { session_id } = await debriefApi.endDrill(roomId);
      setSessionId(session_id);
      setOpen(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {error && <span className="mr-3 self-center text-sm text-red-400">{error}</span>}
      {sessionId ? (
        <button onClick={() => setOpen(true)} className="rounded border border-sky-500/60 px-3 py-1.5 text-sm font-semibold text-sky-200 hover:bg-sky-900/40">
          Drill ended · view debrief
        </button>
      ) : (
        <button
          onClick={end}
          disabled={!connected || busy}
          className="rounded border border-red-500/60 bg-red-950/40 px-3 py-1.5 text-sm font-semibold text-red-100 enabled:hover:bg-red-900/60 disabled:opacity-40"
        >
          {busy ? "Ending drill…" : "End Drill & Generate Debrief"}
        </button>
      )}
      {open && sessionId && (
        <DebriefDashboard sessionId={sessionId} onClose={() => setOpen(false)} onNewDrill={() => window.location.reload()} />
      )}
    </>
  );
}
