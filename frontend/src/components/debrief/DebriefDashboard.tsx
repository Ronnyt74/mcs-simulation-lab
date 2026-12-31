"use client";

import { useEffect, useState } from "react";
import {
  debriefApi,
  type ActionStatus,
  type BranchKind,
  type DebriefReport,
  type DecisionPath,
  type NodeStatus,
  type FeedbackRole,
  type ScaiStage,
  type SessionLog,
  type ShockFramework,
  type TeamCommsReport,
} from "@/lib/debrief";
import PvLoopStrip from "@/components/debrief/PvLoopStrip";
import EventTimelineChart from "./EventTimelineChart";

/**
 * Post-drill debrief: overall score with the four-domain breakdown, response-time badges, the
 * interactive event timeline, the critical action checklist with T+MM:SS evidence, role-tabbed
 * coaching, the simulated "what if", and exports (Markdown, PDF via print, xAPI JSON).
 */

const STATUS: Record<ActionStatus, { label: string; icon: string; cls: string }> = {
  pass: { label: "Pass", icon: "✓", cls: "bg-emerald-900/60 text-emerald-200 border-emerald-600/50" },
  partial: { label: "Partial", icon: "◐", cls: "bg-amber-900/50 text-amber-200 border-amber-600/50" },
  missed: { label: "Missed", icon: "✗", cls: "bg-red-900/50 text-red-200 border-red-600/50" },
  "n/a": { label: "Not scored", icon: "–", cls: "bg-white/10 text-white/60 border-white/20" },
};
const TABS: { key: "team" | FeedbackRole; label: string }[] = [
  { key: "team", label: "Team summary" },
  { key: "physician", label: "Physician" },
  { key: "perfusionist", label: "Perfusionist" },
  { key: "nursing", label: "Nursing / APP" },
];

function download(name: string, text: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function LatencyBadges({ report }: { report: DebriefReport }) {
  return (
    <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
      {report.latencies.map((b) => {
        const late = b.applicable && b.target_s !== null && (b.seconds === null || b.seconds > b.target_s);
        const tone = !b.applicable ? "border-white/10 text-white/50" : late ? "border-amber-500/60" : "border-emerald-500/50";
        return (
          <div key={b.key} className={`rounded-lg border bg-white/5 px-3 py-2 ${tone}`}>
            <div className="text-xs text-white/60">{b.label}</div>
            <div className="mt-0.5 font-mono text-xl text-white">{b.display}</div>
            {b.applicable && b.target_s !== null && (
              <div className="text-[11px] text-white/50">
                {late ? "▲ slower than" : "✓ within"} target {Math.round(b.target_s / 60)} min
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

function fmtS(s: number | null): string {
  return s === null ? "n/a" : `${Math.round(s)} s`;
}

/** Person-to-person communication: directed orders, callouts, chat and team voice, per person. */
function TeamCommunication({ team }: { team: TeamCommsReport }) {
  const tiles = [
    { label: "Directed orders acknowledged", value: `${team.orders_acknowledged}/${team.orders_sent}`, good: team.orders_sent > 0 && team.orders_acknowledged === team.orders_sent },
    { label: "Median time to acknowledge", value: fmtS(team.median_ack_s), good: team.median_ack_s !== null && team.median_ack_s <= 15 },
    { label: "Callouts answered", value: `${team.callouts_answered}/${team.callouts}`, good: team.callouts > 0 && team.callouts_answered === team.callouts },
    { label: "Median callout response", value: fmtS(team.median_callout_response_s), good: team.median_callout_response_s !== null && team.median_callout_response_s <= 10 },
  ];
  return (
    <div className="space-y-3">
      <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
        {tiles.map((t) => (
          <div key={t.label} className={`rounded-lg border bg-white/5 px-3 py-2 ${t.good ? "border-emerald-500/50" : "border-amber-500/50"}`}>
            <div className="text-xs text-white/60">{t.label}</div>
            <div className="mt-0.5 font-mono text-xl text-white">{t.value}</div>
          </div>
        ))}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="text-xs text-white/50">
            <tr>
              <th className="py-1 pr-3 font-normal">Person</th>
              <th className="py-1 pr-3 font-normal">Role</th>
              <th className="py-1 pr-3 font-normal">Orders sent</th>
              <th className="py-1 pr-3 font-normal">Received</th>
              <th className="py-1 pr-3 font-normal">Acknowledged</th>
              <th className="py-1 pr-3 font-normal">Done</th>
              <th className="py-1 pr-3 font-normal">Median ack</th>
              <th className="py-1 pr-3 font-normal">Callouts raised / answered</th>
              <th className="py-1 pr-3 font-normal">Messages</th>
            </tr>
          </thead>
          <tbody>
            {team.participants.map((p) => (
              <tr key={p.name + p.role} className="border-t border-white/10">
                <td className="py-1 pr-3 font-semibold text-white">{p.name}</td>
                <td className="py-1 pr-3 text-white/70">{p.role}</td>
                <td className="py-1 pr-3 font-mono">{p.orders_sent}</td>
                <td className="py-1 pr-3 font-mono">{p.orders_received}</td>
                <td className={`py-1 pr-3 font-mono ${p.acknowledged < p.orders_received ? "text-amber-300" : ""}`}>{p.acknowledged}</td>
                <td className="py-1 pr-3 font-mono">{p.done}</td>
                <td className="py-1 pr-3 font-mono">{fmtS(p.median_ack_s)}</td>
                <td className="py-1 pr-3 font-mono">
                  {p.callouts_raised} / {p.callouts_answered}
                </td>
                <td className="py-1 pr-3 font-mono">{p.messages}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="space-y-1 text-sm">
        {team.strengths.map((x) => (
          <li key={x} className="text-emerald-200">✓ {x}</li>
        ))}
        {team.improvements.map((x) => (
          <li key={x} className="text-amber-200">▲ {x}</li>
        ))}
        {[...team.unanswered, ...team.unanswered_callouts].map((x) => (
          <li key={x} className="text-red-300">✗ {x}</li>
        ))}
      </ul>
    </div>
  );
}

const STAGE_TONE: Record<ScaiStage, string> = {
  A: "bg-emerald-900/60 text-emerald-100 border-emerald-500/50",
  B: "bg-sky-900/60 text-sky-100 border-sky-500/50",
  C: "bg-amber-900/60 text-amber-100 border-amber-500/50",
  D: "bg-orange-900/60 text-orange-100 border-orange-500/50",
  E: "bg-red-900/70 text-red-100 border-red-500/60",
};
const STAGE_NAME: Record<ScaiStage, string> = {
  A: "At risk",
  B: "Beginning",
  C: "Classic",
  D: "Deteriorating",
  E: "Extremis",
};
const STEP_TONE: Record<ShockFramework["steps"][number]["status"], { label: string; cls: string }> = {
  met: { label: "✓ Done", cls: "border-emerald-500/50 bg-emerald-950/20" },
  partial: { label: "◐ Partly", cls: "border-amber-500/50 bg-amber-950/20" },
  not_met: { label: "✗ Not seen", cls: "border-red-500/50 bg-red-950/20" },
  info: { label: "ℹ For discussion", cls: "border-white/15 bg-white/[0.03]" },
};

/** SCAI stage over time, the phenotype, and each step of the guideline framework with its grade. */
function ShockFrameworkPanel({ f }: { f: ShockFramework }) {
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {(["start_stage", "worst_stage", "end_stage"] as const).map((k) => (
          <span key={k} className={`rounded border px-2 py-1 ${STAGE_TONE[f[k]]}`}>
            {k === "start_stage" ? "Start" : k === "worst_stage" ? "Worst" : "End"} · stage {f[k]} ({STAGE_NAME[f[k]]})
          </span>
        ))}
        <span className="text-white/60">{f.duration}</span>
      </div>
      <p className="text-sm text-white/80">
        <span className="text-white/50">Phenotype at the start: </span>
        {f.phenotype}
      </p>
      <ol className="space-y-1 font-mono text-xs text-white/75">
        {f.stages.map((p) => (
          <li key={p.t_s}>
            <span className="text-white/50">{p.t}</span> stage {p.stage}: {p.why}
          </li>
        ))}
      </ol>
      <ul className="space-y-2">
        {f.steps.map((s) => (
          <li key={s.key} className={`rounded-lg border p-3 ${STEP_TONE[s.status].cls}`}>
            <div className="flex flex-wrap items-baseline gap-2">
              <span className="text-xs font-semibold text-white/90">{STEP_TONE[s.status].label}</span>
              <span className="flex-1 font-medium text-white">{s.title}</span>
              {s.grade && <span className="rounded bg-white/10 px-1.5 py-0.5 text-[11px] text-white/80">{s.grade}</span>}
            </div>
            <ul className="mt-1.5 space-y-0.5 text-xs text-white/75">
              {s.evidence.map((e, i) => (
                <li key={i}>{e}</li>
              ))}
            </ul>
            <p className="mt-1.5 text-[11px] text-white/55">
              {s.recommendation} <span className="text-white/40">({s.source})</span>
            </p>
          </li>
        ))}
      </ul>
      <p className="text-[11px] text-white/40">{f.note}</p>
      <ul className="list-disc space-y-0.5 pl-4 text-[11px] text-white/40">
        {f.references.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>
    </div>
  );
}

const NODE_TONE: Record<NodeStatus, { label: string; icon: string; cls: string }> = {
  pass: { label: "Optimal", icon: "✅", cls: "border-emerald-600/50 bg-emerald-900/30" },
  partial: { label: "Partly", icon: "◐", cls: "border-amber-600/50 bg-amber-900/25" },
  missed: { label: "Not taken", icon: "❌", cls: "border-red-600/50 bg-red-900/25" },
  not_reached: { label: "Not reached", icon: "⏭", cls: "border-white/15 bg-white/[0.03]" },
};
const BRANCH_TONE: Record<BranchKind, { label: string; cls: string }> = {
  optimal: { label: "Optimal", cls: "text-emerald-200" },
  suboptimal: { label: "Suboptimal", cls: "text-amber-200" },
  harmful: { label: "Harmful", cls: "text-orange-200" },
  critical_error: { label: "Critical error", cls: "text-red-200" },
};

/** The case's decision nodes: the branch the team took, the branches they did not, and the anchors. */
function DecisionPathPanel({ path }: { path: DecisionPath }) {
  return (
    <div className="space-y-3">
      <ul className="space-y-1 text-sm" role="list" aria-label="Learning objectives">
        {path.objectives.map((o) => (
          <li key={o.objective} className="flex gap-2">
            <span aria-hidden>{NODE_TONE[o.status].icon}</span>
            <span className="text-white/80">
              {o.objective} <span className="text-white/40">({NODE_TONE[o.status].label})</span>
            </span>
          </li>
        ))}
      </ul>
      <ul className="space-y-2">
        {path.nodes.map((n) => (
          <li key={n.key} className={`rounded-lg border p-3 ${NODE_TONE[n.status].cls}`}>
            <div className="flex flex-wrap items-baseline gap-2">
              <span className="text-xs font-semibold text-white/90">
                {NODE_TONE[n.status].icon} {NODE_TONE[n.status].label}
              </span>
              <span className="flex-1 font-medium text-white">{n.title}</span>
              {n.opens_t && <span className="font-mono text-[11px] text-white/50">opened {n.opens_t}</span>}
            </div>
            <p className="mt-1 text-xs text-white/60">{n.question}</p>
            <p className="mt-1.5 text-sm text-white/85">{n.summary}</p>
            {n.taken.length > 0 && (
              <ul className="mt-1.5 space-y-1 text-xs">
                {n.taken.map((b, i) => (
                  <li key={i}>
                    <span className={`font-semibold ${BRANCH_TONE[b.kind].cls}`}>{BRANCH_TONE[b.kind].label}</span>
                    <span className="text-white/80">
                      {" "}
                      — {b.label} <span className="font-mono text-white/50">{b.t}</span>
                      {b.consequence ? `: ${b.consequence}` : ""}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            <details className="mt-2">
              <summary className="cursor-pointer text-xs text-white/55">Answer key: every branch for this decision</summary>
              <ul className="mt-1 space-y-1 text-xs text-white/70">
                {n.options.map((o, i) => (
                  <li key={i}>
                    <span className={`font-semibold ${BRANCH_TONE[o.kind].cls}`}>{BRANCH_TONE[o.kind].label}</span> — {o.label}
                    {o.consequence ? `: ${o.consequence}` : ""}
                    {o.teaching && <span className="text-white/50"> {o.teaching}</span>}
                  </li>
                ))}
              </ul>
              {n.key_points.length > 0 && (
                <ul className="mt-1.5 list-disc space-y-0.5 pl-4 text-xs text-white/70">
                  {n.key_points.map((k, i) => (
                    <li key={i}>{k}</li>
                  ))}
                </ul>
              )}
            </details>
            {n.source && <p className="mt-1.5 text-[11px] text-white/40">Guidance: {n.source}</p>}
          </li>
        ))}
      </ul>
      {path.anchors.length > 0 && (
        <div>
          <h4 className="mb-1 text-sm font-semibold text-white/90">Structured debriefing points</h4>
          <ul className="space-y-2">
            {path.anchors.map((a) => (
              <li key={a.title} className="rounded-lg border border-white/10 bg-white/[0.03] p-3">
                <div className="font-medium text-white">{a.title}</div>
                <p className="mt-1 text-sm text-white/75">{a.text}</p>
                {a.source && <p className="mt-1 text-[11px] text-white/40">{a.source}</p>}
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className="text-[11px] text-white/40">{path.note}</p>
    </div>
  );
}

function ScoreBreakdown({ report }: { report: DebriefReport }) {
  return (
    <div className="flex flex-wrap items-center gap-6">
      <div className="text-center">
        <div className="text-xs uppercase tracking-wide text-white/50">Overall</div>
        <div className="font-mono text-5xl font-semibold text-white">{Math.round(report.overall_score)}</div>
        <div className="text-xs text-white/50">of 100</div>
      </div>
      <div className="min-w-[18rem] flex-1 space-y-2" role="list" aria-label="Domain scores">
        {report.domains.map((d) => (
          <div key={d.domain} role="listitem" title={d.rationale}>
            <div className="flex justify-between text-sm">
              <span className="text-white/85">{d.domain}</span>
              <span className="font-mono text-white">{d.score.toFixed(1)} / 25</span>
            </div>
            <div className="mt-1 h-2 rounded bg-white/10">
              <div className="h-2 rounded bg-sky-500" style={{ width: `${(d.score / 25) * 100}%` }} />
            </div>
            <div className="mt-0.5 text-[11px] text-white/45">{d.rationale}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

function Checklist({ report }: { report: DebriefReport }) {
  // Scored items first; the ones that never applied sit at the end, greyed out.
  const ordered = [
    ...report.critical_actions.filter((a) => a.status !== "n/a"),
    ...report.critical_actions.filter((a) => a.status === "n/a"),
  ];
  const skipped = report.critical_actions.length - ordered.filter((a) => a.status !== "n/a").length;
  return (
    <ul className="space-y-2">
      {skipped > 0 && (
        <li className="text-[11px] text-white/45">
          {skipped} item{skipped === 1 ? "" : "s"} marked “Not scored” never applied in this run, so they are left out of
          the score rather than passed.
        </li>
      )}
      {ordered.map((a) => {
        const s = STATUS[a.status];
        return (
          <li key={a.id} className="rounded-lg border border-white/10 bg-white/5 p-3">
            <div className="flex flex-wrap items-start gap-2">
              <span className={`rounded border px-2 py-0.5 text-xs font-semibold ${s.cls}`}>
                {s.icon} {s.label}
              </span>
              <span className="flex-1 font-medium text-white">{a.action}</span>
              <span className="text-xs capitalize text-white/45">{a.owner}</span>
            </div>
            <ul className="mt-1.5 space-y-0.5 font-mono text-xs text-white/75">
              {a.evidence.map((e, i) => (
                <li key={i}>{e}</li>
              ))}
            </ul>
            <p className="mt-1.5 text-[11px] text-white/45">{a.guideline}</p>
          </li>
        );
      })}
    </ul>
  );
}

function Coaching({ report }: { report: DebriefReport }) {
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("team");
  const card = report.role_feedback.find((r) => r.role === tab);
  return (
    <div>
      <div role="tablist" className="no-print flex flex-wrap gap-1 border-b border-white/10">
        {TABS.map((t) => (
          <button
            key={t.key}
            role="tab"
            aria-selected={tab === t.key}
            onClick={() => setTab(t.key)}
            className={`rounded-t px-3 py-1.5 text-sm ${tab === t.key ? "bg-white/10 font-semibold text-white" : "text-white/60 hover:text-white"}`}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div className="pt-3 print:hidden" role="tabpanel">
        {tab === "team" || !card ? (
          <div className="space-y-3">
            <p className="text-white/90">{report.team_summary}</p>
            {report.counterfactual && (
              <div className="rounded-lg border border-violet-500/40 bg-violet-950/30 p-3">
                <div className="text-xs font-semibold uppercase tracking-wide text-violet-200">
                  What if? · highest-leverage moment {report.counterfactual.inflection_t}
                  {report.counterfactual.simulated && <span className="ml-2 rounded bg-violet-800/60 px-1.5 py-0.5 normal-case">re-simulated in the engine</span>}
                </div>
                <dl className="mt-2 grid grid-cols-[7rem_1fr] gap-x-3 gap-y-1 text-sm">
                  <dt className="text-white/50">Observed</dt>
                  <dd className="text-white/90">{report.counterfactual.observed}</dd>
                  <dt className="text-white/50">Alternative</dt>
                  <dd className="text-white/90">{report.counterfactual.alternative}</dd>
                  <dt className="text-white/50">Effect</dt>
                  <dd className="text-white/90">{report.counterfactual.expected_effect}</dd>
                </dl>
              </div>
            )}
          </div>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            <div className="md:col-span-2 text-sm font-semibold text-white">{card.headline}</div>
            <div className="rounded-lg border border-emerald-600/30 bg-emerald-950/20 p-3">
              <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-emerald-200">Strengths</div>
              <ul className="list-disc space-y-1 pl-4 text-sm text-white/85">
                {card.strengths.map((s, i) => (
                  <li key={i}>{s}</li>
                ))}
              </ul>
            </div>
            <div className="rounded-lg border border-amber-600/30 bg-amber-950/20 p-3">
              <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-amber-200">To improve</div>
              <ul className="list-disc space-y-1 pl-4 text-sm text-white/85">
                {card.improvements.map((s, i) => (
                  <li key={i}>{s}</li>
                ))}
              </ul>
            </div>
          </div>
        )}
      </div>
      {/* PDF / print: every role card, not only the open tab */}
      <div className="hidden print:block">
        {report.role_feedback.map((r) => (
          <div key={r.role} className="mt-3">
            <div className="font-semibold">
              {TABS.find((t) => t.key === r.role)?.label}: {r.headline}
            </div>
            <ul className="list-disc pl-4 text-sm">
              {r.strengths.map((x, i) => (
                <li key={`s${i}`}>Strength: {x}</li>
              ))}
              {r.improvements.map((x, i) => (
                <li key={`i${i}`}>To improve: {x}</li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function DebriefDashboard({
  sessionId,
  onClose,
  onNewDrill,
}: {
  sessionId: string;
  onClose: () => void;
  onNewDrill: () => void;
}) {
  const [session, setSession] = useState<SessionLog | null>(null);
  const [report, setReport] = useState<DebriefReport | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    Promise.all([debriefApi.session(sessionId), debriefApi.report(sessionId)])
      .then(([s, r]) => live && (setSession(s), setReport(r)))
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [sessionId]);

  return (
    <div className="debrief-overlay fixed inset-0 z-50 overflow-y-auto bg-black/80 p-4 backdrop-blur-sm" role="dialog" aria-modal="true" aria-label="Simulation debrief">
      <div className="debrief-print mx-auto max-w-[1400px] rounded-xl border border-white/15 bg-[#191919] p-5 text-white shadow-2xl">
        <header className="flex flex-wrap items-start justify-between gap-3 border-b border-white/10 pb-3">
          <div>
            <div className="text-xs uppercase tracking-wide text-white/50">Simulation debrief</div>
            <h2 className="text-xl font-semibold">{report?.scenario_title ?? session?.scenario_title ?? "Generating debrief…"}</h2>
            {report && session && (
              <div className="text-xs text-white/45">
                Session {report.session_id} · {Math.round(session.duration_s / 60)} min · {report.generated_by} · virtual patient
              </div>
            )}
          </div>
          <div className="no-print flex flex-wrap gap-2">
            <a
              href={debriefApi.markdownUrl(sessionId)}
              download={`debrief_${sessionId}.md`}
              className={`rounded bg-zinc-700 px-3 py-1.5 text-sm hover:bg-zinc-600 ${report ? "" : "pointer-events-none opacity-40"}`}
            >
              Download Markdown
            </a>
            <button disabled={!report} onClick={() => window.print()} className="rounded bg-zinc-700 px-3 py-1.5 text-sm hover:bg-zinc-600 disabled:opacity-40">
              Download PDF
            </button>
            <button
              disabled={!report}
              onClick={async () => download(`xapi_${sessionId}.json`, JSON.stringify(await debriefApi.xapi(sessionId), null, 2), "application/json")}
              className="rounded bg-zinc-700 px-3 py-1.5 text-sm hover:bg-zinc-600 disabled:opacity-40"
            >
              xAPI / JSON
            </button>
            <button onClick={onNewDrill} className="rounded bg-sky-600 px-3 py-1.5 text-sm font-semibold hover:bg-sky-500">
              New drill
            </button>
            <button onClick={onClose} className="rounded px-2 py-1.5 text-sm text-white/60 hover:text-white" aria-label="Close debrief">
              ✕
            </button>
          </div>
        </header>

        {error && <p className="mt-4 text-red-400">Debrief failed: {error}</p>}
        {!report && !error && (
          <p className="mt-6 animate-pulse text-white/60">Scoring the drill and re-running the key moment through the physiology engine…</p>
        )}
        {report && session && (
          <div className="mt-4 space-y-6">
            <section aria-label="Scores" className="grid gap-4 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
              <ScoreBreakdown report={report} />
              <LatencyBadges report={report} />
            </section>
            {report.team_comms && (
              <section aria-label="Team communication">
                <h3 className="mb-2 font-semibold">Team communication (person to person)</h3>
                <TeamCommunication team={report.team_comms} />
              </section>
            )}
            {report.shock_framework && (
              <section aria-label="Cardiogenic shock framework">
                <h3 className="mb-2 font-semibold">Cardiogenic shock framework: SCAI stages and the society guidelines</h3>
                <ShockFrameworkPanel f={report.shock_framework} />
              </section>
            )}
            {report.decision_path && (
              <section aria-label="Decision path">
                <h3 className="mb-2 font-semibold">Decision path: the branches this case names, and the ones you took</h3>
                <DecisionPathPanel path={report.decision_path} />
              </section>
            )}
            <section aria-label="Event timeline">
              <h3 className="mb-2 font-semibold">Event timeline</h3>
              <EventTimelineChart session={session} />
            </section>
            {session.ecg_reads && session.ecg_reads.length > 0 && (
              <section aria-label="12-lead EKGs">
                <h3 className="mb-2 font-semibold">12-lead EKGs: what the tracing showed</h3>
                <ul className="space-y-2 text-sm">
                  {session.ecg_reads.map((e) => (
                    <li key={e.id} className="rounded-lg border border-white/10 bg-white/[0.03] px-3 py-2">
                      <span className="font-mono text-white/60">{e.t}</span> <span className="font-semibold">EKG #{e.id}</span>
                      <span className="text-white/80">: {e.impression.join("; ")}</span>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {session.pv_snapshots && session.pv_snapshots.length > 1 && (
              <section aria-label="Pressure-volume loops">
                <h3 className="mb-2 font-semibold">Pressure-volume loops: what your actions did to the ventricle</h3>
                <PvLoopStrip snapshots={session.pv_snapshots} />
              </section>
            )}
            <section aria-label="Coaching" className="grid gap-6 xl:grid-cols-2">
              <div>
                <h3 className="mb-2 font-semibold">Critical action checklist</h3>
                <Checklist report={report} />
              </div>
              <div>
                <h3 className="mb-2 font-semibold">Coaching</h3>
                <Coaching report={report} />
                <div className="mt-4 text-[11px] text-white/40">
                  <div className="mb-1 uppercase tracking-wide">References</div>
                  <ul className="list-disc space-y-0.5 pl-4">
                    {report.guideline_references.map((r) => (
                      <li key={r}>{r}</li>
                    ))}
                  </ul>
                </div>
              </div>
            </section>
          </div>
        )}
      </div>
    </div>
  );
}
