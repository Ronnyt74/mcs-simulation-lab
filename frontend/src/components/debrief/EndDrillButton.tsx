"use client";

import { useEffect, useState } from "react";
import { cmeApi, learnerKey } from "@/lib/cme";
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
  // Opened from a CME activity (?cme=<enrollment>&activity=<id>): link the finished drill back to it.
  const [cme, setCme] = useState<{ enrollment: string; activity: string } | null>(null);
  const [cmeLinked, setCmeLinked] = useState(false);
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const enrollment = q.get("cme");
    const activity = q.get("activity");
    if (enrollment && activity) setCme({ enrollment, activity });
  }, []);

  const end = async () => {
    if (!window.confirm("End this drill for everyone in the room and generate the debrief?")) return;
    setBusy(true);
    setError(null);
    try {
      const { session_id } = await debriefApi.endDrill(roomId);
      setSessionId(session_id);
      setOpen(true);
      const lid = learnerKey.get();
      if (cme && lid) {
        cmeApi
          .linkSession(cme.enrollment, lid, session_id)
          .then(() => setCmeLinked(true))
          .catch(() => setCmeLinked(false)); // the learner can still link it from the activity page
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {error && <span className="self-center text-sm text-red-400">{error}</span>}
      {cme && (
        <a
          href={`/cme/${encodeURIComponent(cme.activity)}`}
          className={`self-center rounded-lg border px-3 py-1.5 text-sm font-semibold ${
            sessionId ? "border-emerald-400/60 bg-emerald-950/40 text-emerald-100 hover:bg-emerald-900/50" : "border-white/15 text-white/60 hover:bg-white/5"
          }`}
          title="This room is part of a CME activity"
        >
          {sessionId ? (cmeLinked ? "CME: case recorded · continue to post-test →" : "CME: continue activity →") : "CME activity in progress"}
        </a>
      )}
      {sessionId ? (
        <button onClick={() => setOpen(true)} className="rounded-lg border border-sky-500/60 px-3 py-1.5 text-sm font-semibold text-sky-200 hover:bg-sky-900/40">
          Drill ended · view debrief
        </button>
      ) : (
        <button
          onClick={end}
          disabled={!connected || busy}
          className="rounded-lg border border-red-500/60 bg-red-950/40 px-3 py-1.5 text-sm font-semibold text-red-100 enabled:hover:bg-red-900/60 disabled:opacity-40"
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
