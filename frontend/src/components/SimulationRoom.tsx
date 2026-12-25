"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import BedsideMonitor from "@/components/monitors/BedsideMonitor";
import BedsideInfusionsPanel from "@/components/consoles/BedsideInfusionsPanel";
import EcmoConsole from "@/components/consoles/EcmoConsole";
import HeartMate3Console from "@/components/consoles/HeartMate3Console";
import IabpConsole from "@/components/consoles/IabpConsole";
import ImpellaConsole from "@/components/consoles/ImpellaConsole";
import TemporaryVadConsole from "@/components/consoles/TemporaryVadConsole";
import EscalationPanel from "@/components/consoles/EscalationPanel";
import PercutaneousVadConsole from "@/components/consoles/PercutaneousVadConsole";
import VentilatorPanel from "@/components/consoles/VentilatorPanel";
import CrrtConsole from "@/components/consoles/CrrtConsole";
import PacemakerConsole from "@/components/consoles/PacemakerConsole";
import ChestXrayViewer from "@/components/imaging/ChestXrayViewer";
import EkgViewer from "@/components/imaging/EkgViewer";
import DynamicTeeViewport from "@/components/imaging/DynamicTeeViewport";
import DynamicTteViewport from "@/components/imaging/DynamicTteViewport";
import EcmoCircuitAndCannulaMap from "@/components/imaging/EcmoCircuitAndCannulaMap";
import LabsAndOxygenationDrawer from "@/components/diagnostics/LabsAndOxygenationDrawer";
import HemodynamicProfileDrawer from "@/components/diagnostics/HemodynamicProfileDrawer";
import PvLoopPanel from "@/components/diagnostics/PvLoopPanel";
import VoiceCommsBar from "@/components/comms/VoiceCommsBar";
import EndDrillButton from "@/components/debrief/EndDrillButton";
import { CaseBriefingBody, CaseBriefingModal } from "@/components/CaseBriefing";
import type { ScenarioSummary } from "@/components/ScenarioPicker";
import { useTelemetrySocket } from "@/hooks/useTelemetrySocket";
import { useShallow } from "zustand/react/shallow";
import { useSimStore } from "@/store/useSimStore";

/**
 * Wrapper: once the scenario is stopped (by this user, or by anyone in the room) the live room is
 * unmounted, which closes the telemetry socket, and an idle panel offers a restart or another scenario.
 */
export default function SimulationRoom({ roomId, scenario, info }: { roomId: string; scenario?: string; info?: ScenarioSummary }) {
  const [stopped, setStopped] = useState(false);
  // Briefing first: the room (and so the simulation clock) only starts once the team has read the case.
  const [briefed, setBriefed] = useState(!info?.case_summary);
  if (!briefed && info?.case_summary) {
    return (
      <div className="mx-auto mt-6 max-w-3xl rounded-xl border border-white/15 bg-zinc-900/80 p-6">
        <p className="mb-3 text-xs font-semibold uppercase tracking-wider text-white/45">Case briefing</p>
        <CaseBriefingBody scenario={info} summary={info.case_summary} />
        <div className="mt-6 flex justify-end gap-3">
          <a href="/cases" className="rounded-lg border border-white/30 px-4 py-2 text-sm hover:bg-white/10">
            Back to main menu
          </a>
          <button
            onClick={() => setBriefed(true)}
            className="rounded-lg border border-emerald-400/60 bg-emerald-950/60 px-5 py-2 font-semibold text-emerald-100 hover:bg-emerald-900/70"
          >
            Begin case ▸
          </button>
        </div>
      </div>
    );
  }
  if (stopped) {
    return (
      <div className="mx-auto mt-16 max-w-xl rounded-xl border border-white/15 bg-zinc-900/80 p-8 text-center">
        <h2 className="text-xl font-semibold">Scenario stopped</h2>
        <p className="mt-2 text-sm text-white/60">
          The simulation is no longer running. Go back to the main menu to pick another scenario, or restart this one from the beginning.
        </p>
        <div className="mt-5 flex justify-center gap-3">
        <a
          href="/cases"
          className="rounded-lg border border-emerald-400/60 bg-emerald-950/60 px-4 py-2 font-semibold text-emerald-100 hover:bg-emerald-900/70"
        >
          Back to main menu
        </a>
        <button
          onClick={() => window.location.reload()}
          className="rounded-lg border border-sky-400/60 bg-sky-950/60 px-4 py-2 font-semibold text-sky-100 hover:bg-sky-900/70"
        >
          Restart this scenario
        </button>
        </div>
      </div>
    );
  }
  return <ActiveRoom roomId={roomId} scenario={scenario} info={info} onStopped={() => setStopped(true)} />;
}

/** Pause / resume the patient clock and restart the case from T+00:00, for everyone in the room. */
function CaseControls({ roomId }: { roomId: string }) {
  const paused = useSimStore((s) => s.paused);
  const me = useSimStore((s) => s.me);
  const connected = useSimStore((s) => s.status === "open");
  const [busy, setBusy] = useState(false);
  const post = async (path: string, body: object) => {
    setBusy(true);
    try {
      await fetch(`/api/rooms/${encodeURIComponent(roomId)}/${path}`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ actor: me, ...body }),
      });
    } finally {
      setBusy(false);
    }
  };
  const restart = () => {
    if (!window.confirm("Restart this case from the beginning for everyone in the room? The patient, transcript and scoring start over; no debrief is saved.")) return;
    void post("restart", {});
  };
  return (
    <>
      <button
        onClick={() => void post("pause", { paused: !paused })}
        disabled={busy || !connected}
        aria-pressed={paused}
        className={`rounded-lg border px-3 py-1.5 text-sm font-semibold disabled:opacity-40 ${
          paused ? "animate-pulse border-emerald-400/70 bg-emerald-800 text-white hover:bg-emerald-700" : "border-white/30 bg-zinc-800 text-white hover:bg-zinc-700"
        }`}
      >
        {paused ? "▶ Resume" : "❚❚ Pause"}
      </button>
      <button
        onClick={restart}
        disabled={busy || !connected}
        className="rounded-lg border border-white/30 bg-zinc-800 px-3 py-1.5 text-sm font-semibold text-white hover:bg-zinc-700 disabled:opacity-40"
      >
        ↺ Restart
      </button>
    </>
  );
}

/** Case clock (T+MM:SS since the case began), frozen while paused. */
function CaseClock() {
  const t = useSimStore((s) => s.caseTimeS);
  const paused = useSimStore((s) => s.paused);
  const sec = Math.max(0, Math.floor(t));
  const hh = Math.floor(sec / 3600);
  const mm = String(Math.floor((sec % 3600) / 60)).padStart(2, "0");
  const ss = String(sec % 60).padStart(2, "0");
  return (
    <div className="flex items-baseline gap-2 rounded-lg border border-white/20 bg-black px-3 py-1.5" role="timer" aria-label="Case clock">
      <span className="text-[10px] font-semibold uppercase tracking-wider text-white/50">Case time</span>
      <span className={`font-mono text-2xl font-bold tabular-nums ${paused ? "animate-pulse text-amber-300" : "text-emerald-300"}`}>
        T+{hh > 0 ? `${hh}:` : ""}
        {mm}:{ss}
      </span>
      {paused && <span className="text-xs font-bold text-amber-300">PAUSED</span>}
    </div>
  );
}

/** Shown across the room while the case clock is frozen. */
function PausedBanner() {
  const paused = useSimStore((s) => s.paused);
  if (!paused) return null;
  return (
    <div role="status" className="sticky top-0 z-30 mb-3 rounded-lg border border-amber-300 bg-amber-400 px-4 py-2 text-center font-semibold text-black shadow-lg">
      ❚❚ Case paused: the patient clock is frozen for everyone in the room. Orders and device changes wait until you resume.
    </div>
  );
}

/** Stops the running scenario for the whole room, without a debrief. */
function StopScenarioButton({ roomId, onStopped }: { roomId: string; onStopped: () => void }) {
  const [busy, setBusy] = useState(false);
  const stop = async () => {
    if (!window.confirm("Stop this scenario for everyone in the room? No debrief is saved. Use End Drill & Generate Debrief if you want one.")) return;
    setBusy(true);
    try {
      await fetch(`/api/rooms/${encodeURIComponent(roomId)}/stop`, { method: "POST" });
    } finally {
      setBusy(false);
      onStopped();
    }
  };
  return (
    <button
      onClick={stop}
      disabled={busy}
      className="rounded-lg border border-white/30 bg-zinc-800 px-3 py-1.5 text-sm font-semibold text-white hover:bg-zinc-700 disabled:opacity-40"
    >
      {busy ? "Stopping…" : "■ Stop"}
    </button>
  );
}

/**
 * Leaves the room straight for the case library: no debrief, no confirmation. Only this user
 * leaves; anyone else in the room keeps the case running.
 */
function ExitCaseButton() {
  return (
    <a
      href="/cases"
      title="Leave this case and go back to the case library (no debrief)"
      className="rounded-lg border border-white/30 bg-zinc-800 px-3 py-1.5 text-sm font-semibold text-white hover:bg-zinc-700"
    >
      ✕ Exit
    </a>
  );
}

/**
 * CICU cockpit: case controls (clock, pause, restart, stop, end drill, exit) top left, diagnostics and the preset bar on top; bedside monitor and bedside controls on the left; echo
 * and the consoles for the devices in place on the right. The microaxial pump console also appears (as an
 * escalation option) for ECMO and IABP patients. The team panel (roster, AI teammates, transcript,
 * push-to-talk, typed orders) is docked on the far right and hides to a slim rail.
 */
function ActiveRoom({ roomId, scenario, info, onStopped }: { roomId: string; scenario?: string; info?: ScenarioSummary; onStopped: () => void }) {
  const [caseOpen, setCaseOpen] = useState(false);
  useTelemetrySocket(roomId, scenario);
  const has = useSimStore(
    useShallow((s) => ({
      ecmo: !!s.readouts?.ecmo,
      impella: !!s.readouts?.impella,
      iabp: !!s.readouts?.iabp,
      hm3: !!s.readouts?.heartmate3,
      rp: !!s.readouts?.impella_rp,
      tvad: !!(s.readouts?.rvad || (s.readouts?.temp_lvad && !s.readouts.temp_lvad.percutaneous)),
      lafa: !!s.readouts?.temp_lvad?.percutaneous,
    })),
  );
  // Keep the balloon console (with "insert") and the microaxial pump escalation option on screen after a
  // balloon is removed, e.g. after a helium leak.
  const [hadIabp, setHadIabp] = useState(false);
  useEffect(() => {
    if (has.iabp) setHadIabp(true);
  }, [has.iabp]);
  const showImpella = has.impella || has.ecmo || has.iabp || hadIabp;
  const [labsOpen, setLabsOpen] = useState(false);
  const labsPending = useSimStore((s) => s.labs.filter((l) => l.status === "pending").length);
  const profileOpen = useSimStore((s) => s.profileOpen);
  const setProfileOpen = useSimStore((s) => s.setProfileOpen);
  const pvOpen = useSimStore((s) => s.pvOpen);
  const setPvOpen = useSimStore((s) => s.setPvOpen);
  // TEE is on demand: hidden until requested here or by a spoken echo request (an "Echo:" result).
  const [teeOpen, setTeeOpen] = useState(false);
  const [tteOpen, setTteOpen] = useState(false);
  const [cxrOpen, setCxrOpen] = useState(false);
  const cxrCount = useSimStore((s) => s.cxr.filter((c) => c.resulted).length);
  const cxrPending = useSimStore((s) => s.cxr.filter((c) => !c.resulted).length);
  const [ekgOpen, setEkgOpen] = useState(false);
  const ekgCount = useSimStore((s) => s.ecg.filter((c) => c.resulted).length);
  const ekgPending = useSimStore((s) => s.ecg.filter((c) => !c.resulted).length);
  const ekgPatient = useMemo(
    () => ({ id: `SIM-${(info?.id ?? scenario ?? "patient").toUpperCase().replace(/_/g, "-").slice(0, 22)}`, age_years: info?.patient?.age_years, sex: info?.patient?.sex }),
    [info, scenario],
  );
  const me = useSimStore((s) => s.me);
  const timeline = useSimStore((s) => s.timeline);
  const seen = useRef<number | null>(null);
  useEffect(() => {
    const maxSeq = timeline.length ? timeline[timeline.length - 1].seq : 0;
    if (seen.current === null || maxSeq < seen.current) {
      // first load, or the case was restarted (sequence starts over)
      seen.current = maxSeq; // history loaded on join does not reopen anything
      return;
    }
    const fresh = timeline.filter((e) => e.seq > (seen.current ?? 0));
    seen.current = Math.max(seen.current, maxSeq);
    if (fresh.some((e) => e.kind === "result" && e.text.startsWith("Echo: TTE"))) setTteOpen(true);
    if (fresh.some((e) => e.kind === "result" && e.text.startsWith("Echo:") && !e.text.startsWith("Echo: TTE"))) setTeeOpen(true);
    if (fresh.some((e) => e.kind === "result" && e.text.startsWith("CXR #"))) setCxrOpen(true);
    if (fresh.some((e) => e.kind === "result" && e.text.startsWith("EKG #"))) setEkgOpen(true);
    if (fresh.some((e) => e.kind === "system" && e.text.startsWith("Scenario stopped"))) onStopped();
  }, [timeline, onStopped]);
  const requestTte = () => {
    setTteOpen(true);
    void fetch(`/api/rooms/${encodeURIComponent(roomId)}/tte`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ actor: me }),
    }).catch(() => {});
  };
  const requestTee = () => {
    setTeeOpen(true);
    void fetch(`/api/rooms/${encodeURIComponent(roomId)}/tee`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ actor: me }),
    }).catch(() => {});
  };
  return (
    <>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <div role="group" aria-label="Case controls" className="flex flex-wrap items-center gap-2 rounded-xl border border-white/15 bg-white/[0.04] p-1.5">
          <CaseClock />
          <CaseControls roomId={roomId} />
          <StopScenarioButton roomId={roomId} onStopped={onStopped} />
          <EndDrillButton roomId={roomId} />
          <ExitCaseButton />
        </div>
        <div role="group" aria-label="Diagnostics" className="ml-auto flex flex-wrap items-center justify-end gap-2">
        {info?.case_summary && (
          <button
            onClick={() => setCaseOpen(true)}
            className="rounded-lg border border-amber-300/50 bg-amber-950/40 px-3 py-1.5 text-sm font-semibold text-amber-100 hover:bg-amber-900/50"
          >
            Case summary
          </button>
        )}
        <button
          onClick={() => {
            setLabsOpen(false);
            setPvOpen(false);
            setProfileOpen(!profileOpen);
          }}
          aria-expanded={profileOpen}
          className="rounded-lg border border-rose-300/60 bg-rose-950/50 px-3 py-1.5 text-sm font-semibold text-rose-100 hover:bg-rose-900/60"
        >
          CO / CI / SVR
        </button>
        <button
          onClick={() => {
            setProfileOpen(false);
            setLabsOpen(false);
            setPvOpen(!pvOpen);
          }}
          aria-expanded={pvOpen}
          className="rounded-lg border border-indigo-300/60 bg-indigo-950/50 px-3 py-1.5 text-sm font-semibold text-indigo-100 hover:bg-indigo-900/60"
        >
          PV loops
        </button>
        <button
          onClick={() => {
            setProfileOpen(false);
            setPvOpen(false);
            setLabsOpen((o) => !o);
          }}
          aria-expanded={labsOpen}
          className="rounded-lg border border-sky-400/60 bg-sky-950/60 px-3 py-1.5 text-sm font-semibold text-sky-100 hover:bg-sky-900/70"
        >
          Labs &amp; DO₂{labsPending > 0 ? ` · ${labsPending} pending` : ""}
        </button>
        <button
          onClick={() => setCxrOpen(true)}
          className="rounded-lg border border-slate-300/50 bg-slate-800/70 px-3 py-1.5 text-sm font-semibold text-slate-100 hover:bg-slate-700/70"
        >
          Chest X-ray{cxrPending > 0 ? " · processing" : cxrCount > 0 ? ` · ${cxrCount}` : ""}
        </button>
        <button
          onClick={() => setEkgOpen(true)}
          className="rounded-lg border border-rose-200/50 bg-rose-950/40 px-3 py-1.5 text-sm font-semibold text-rose-50 hover:bg-rose-900/60"
        >
          12-lead EKG{ekgPending > 0 ? " · recording" : ekgCount > 0 ? ` · ${ekgCount}` : ""}
        </button>
        {!tteOpen && (
          <button
            onClick={requestTte}
            className="rounded-lg border border-teal-400/60 bg-teal-950/60 px-3 py-1.5 text-sm font-semibold text-teal-100 hover:bg-teal-900/70"
          >
            Request TTE
          </button>
        )}
        {!teeOpen && (
          <button
            onClick={requestTee}
            className="rounded-lg border border-violet-400/60 bg-violet-950/60 px-3 py-1.5 text-sm font-semibold text-violet-100 hover:bg-violet-900/70"
          >
            Request TEE
          </button>
        )}
        </div>
      </div>
      <PausedBanner />
      <LabsAndOxygenationDrawer open={labsOpen} onClose={() => setLabsOpen(false)} />
      <HemodynamicProfileDrawer open={profileOpen} onClose={() => setProfileOpen(false)} />
      <PvLoopPanel open={pvOpen} onClose={() => setPvOpen(false)} />
      <ChestXrayViewer open={cxrOpen} onClose={() => setCxrOpen(false)} />
      <EkgViewer open={ekgOpen} onClose={() => setEkgOpen(false)} patient={ekgPatient} />
      {caseOpen && info?.case_summary && <CaseBriefingModal scenario={info} summary={info.case_summary} onClose={() => setCaseOpen(false)} />}
      {/* columns follow the space left beside the team panel, not the window width */}
      <div className="grid gap-4 cockpit:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <section aria-label="Bedside" className="min-w-0 space-y-4">
          <BedsideMonitor />
          <BedsideInfusionsPanel />
          <PacemakerConsole />
          <VentilatorPanel />
          <CrrtConsole />
        </section>
        <section aria-label="Imaging and device consoles" className="min-w-0 space-y-4">
          {tteOpen && (
            <div>
              <div className="mb-1 flex items-center justify-between text-xs text-white/50">
                <span>Transthoracic echo on demand</span>
                <button
                  onClick={() => setTteOpen(false)}
                  aria-label="Close TTE"
                  className="rounded border border-white/30 px-2 py-0.5 text-white hover:bg-white/10"
                >
                  Close TTE ✕
                </button>
              </div>
              <DynamicTteViewport roomId={roomId} />
            </div>
          )}
          {teeOpen && (
            <div>
              <div className="mb-1 flex items-center justify-between text-xs text-white/50">
                <span>TEE on demand</span>
                <button
                  onClick={() => setTeeOpen(false)}
                  aria-label="Close TEE"
                  className="rounded border border-white/30 px-2 py-0.5 text-white hover:bg-white/10"
                >
                  Close TEE ✕
                </button>
              </div>
              <DynamicTeeViewport />
            </div>
          )}
          <EscalationPanel />
          {has.lafa && <PercutaneousVadConsole />}
          {has.tvad && <TemporaryVadConsole />}
          {has.rp && <ImpellaConsole device="impella_rp" />}
          {has.hm3 && <HeartMate3Console />}
          {(has.iabp || hadIabp) && <IabpConsole />}
          {showImpella && <ImpellaConsole />}
          {has.ecmo && <EcmoConsole />}
          {has.ecmo && <EcmoCircuitAndCannulaMap />}
        </section>
      </div>
      <VoiceCommsBar roomId={roomId} />
    </>
  );
}
