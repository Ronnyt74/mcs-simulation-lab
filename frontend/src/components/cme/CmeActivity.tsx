"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  cmeApi,
  CREDIT_LABEL,
  hours,
  learnerKey,
  pct,
  type Activity,
  type CandidateSession,
  type CreditType,
  type EnrollmentView,
  type Evaluation,
  type ProgramPublic,
  type TestItem,
} from "@/lib/cme";
import { ProgramInfo } from "./CmeHub";
import { btn, btnGhost, Bullets, Card, input, Label, LearnerForm, Notice } from "./ui";

const STEPS = [
  ["front_matter", "Information"],
  ["pretest", "Pre-test"],
  ["case", "Case & debrief"],
  ["posttest", "Post-test"],
  ["evaluation", "Evaluation"],
  ["claim", "Credit"],
] as const;

function Stepper({ current }: { current: string }) {
  const idx = current === "complete" ? STEPS.length : STEPS.findIndex(([k]) => k === current);
  return (
    <ol className="flex flex-wrap gap-2 text-xs">
      {STEPS.map(([k, label], i) => (
        <li
          key={k}
          className={`rounded-full border px-3 py-1 ${
            i < idx ? "border-emerald-400/40 bg-emerald-400/10 text-emerald-200" : i === idx ? "border-sky-300 bg-sky-400/20 text-sky-100" : "border-white/15 text-white/45"
          }`}
        >
          {i < idx ? "✓ " : `${i + 1}. `}
          {label}
        </li>
      ))}
    </ol>
  );
}

/** Front matter learners must see before they start (objectives, gap, audience, credit, disclosures). */
export function ActivityInfo({ act, info }: { act: Activity; info: ProgramPublic | null }) {
  return (
    <div className="grid gap-6 lg:grid-cols-[1.2fr_1fr]">
      <div className="space-y-5">
        <div>
          <Label>Learning objectives</Label>
          <p className="mb-1 text-sm text-white/60">After this activity, participants should be able to:</p>
          <Bullets items={act.objectives} />
        </div>
        <div>
          <Label>Practice gap and need</Label>
          <ul className="space-y-2 text-sm leading-relaxed text-white/80">
            {act.gaps.map((g) => (
              <li key={g.gap}>
                {g.gap} <span className="text-white/50">Need: {g.need}</span>
              </li>
            ))}
          </ul>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <Label>Target audience</Label>
            <Bullets items={act.target_audience} />
          </div>
          <div>
            <Label>Competencies</Label>
            <Bullets items={[...act.competencies.abms, ...act.competencies.ipec.map((c) => `${c} (interprofessional)`)]} />
          </div>
        </div>
        <div>
          <Label>How to complete this activity</Label>
          <p className="text-sm leading-relaxed text-white/80">
            Read this page, take the {act.items.length}-question pre-test, run the case to the end (End Drill) and review the debrief, then take
            the post-test and complete the evaluation. Estimated time {act.total_minutes} minutes (case about {act.case_minutes} minutes).
            Maximum {hours(act.designated_credits)}; claim only the time you spent.
          </p>
          <p className="mt-2 text-xs text-white/45">Outcomes measured: {act.moore_levels.join(" · ")}</p>
        </div>
        <details className="rounded-xl border border-white/10 p-3 text-sm text-white/75">
          <summary className="cursor-pointer text-white/85">References ({act.references.length})</summary>
          <ol className="mt-2 list-decimal space-y-1 pl-5 text-xs leading-relaxed text-white/65">
            {act.references.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ol>
        </details>
        <p className="text-xs text-white/45">
          {act.review ? `Content reviewed ${act.review.reviewed_on} by ${act.review.reviewed_by}.` : "Content review by the planning committee is pending."}{" "}
          {act.status_note}
        </p>
      </div>
      <div>{info && <ProgramInfo info={info} credits={act.designated_credits} />}</div>
    </div>
  );
}

function Quiz({ items, onSubmit, busy, label }: { items: TestItem[]; onSubmit: (a: Record<string, number>) => void; busy: boolean; label: string }) {
  const [a, setA] = useState<Record<string, number>>({});
  return (
    <div className="space-y-5">
      {items.map((it, n) => (
        <fieldset key={it.id} className="rounded-xl border border-white/10 p-4">
          <legend className="px-1 text-xs uppercase tracking-wider text-white/40">Question {n + 1}</legend>
          <p className="mb-3 text-sm leading-relaxed text-white">{it.stem}</p>
          <div className="space-y-1.5">
            {it.options.map((o, i) => (
              <label key={o} className={`flex cursor-pointer items-start gap-2 rounded-lg px-2 py-1.5 text-sm ${a[it.id] === i ? "bg-sky-400/15 text-sky-50" : "text-white/80 hover:bg-white/5"}`}>
                <input type="radio" className="mt-1" name={it.id} checked={a[it.id] === i} onChange={() => setA((x) => ({ ...x, [it.id]: i }))} />
                {o}
              </label>
            ))}
          </div>
        </fieldset>
      ))}
      <button className={btn} disabled={busy || Object.keys(a).length < items.length} onClick={() => onSubmit(a)}>
        {busy ? "Submitting…" : label}
      </button>
    </div>
  );
}

function Likert({ value, onChange, label }: { value: number; onChange: (v: number) => void; label: string }) {
  return (
    <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
      <span className="text-sm text-white/80">{label}</span>
      <div className="flex gap-1">
        {[1, 2, 3, 4, 5].map((v) => (
          <button
            key={v}
            type="button"
            aria-pressed={value === v}
            onClick={() => onChange(v)}
            className={`h-8 w-8 rounded-md border text-sm ${value === v ? "border-sky-300 bg-sky-400/25 text-white" : "border-white/15 text-white/60 hover:border-white/40"}`}
          >
            {v}
          </button>
        ))}
      </div>
    </div>
  );
}

function EvaluationForm({ act, onSubmit, busy }: { act: Activity; onSubmit: (e: Evaluation) => void; busy: boolean }) {
  const [e, setE] = useState<Evaluation>({
    objectives_met: act.objectives.map(() => 0),
    relevance: 0,
    quality: 0,
    realism: 0,
    debrief_value: 0,
    free_of_commercial_bias: true,
    bias_comment: "",
    intends_to_change: "yes",
    commitment_to_change: "",
    barriers: "",
    suggestions: "",
  });
  const set = <K extends keyof Evaluation>(k: K, v: Evaluation[K]) => setE((x) => ({ ...x, [k]: v }));
  const complete = e.objectives_met.every((v) => v > 0) && e.relevance && e.quality && e.realism && e.debrief_value;
  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <Label>How well did the activity meet each objective? (1 = not at all, 5 = completely)</Label>
        {act.objectives.map((o, i) => (
          <Likert key={o} label={o} value={e.objectives_met[i]} onChange={(v) => set("objectives_met", e.objectives_met.map((x, j) => (j === i ? v : x)))} />
        ))}
      </div>
      <div className="space-y-2">
        <Label>The activity (1 = poor, 5 = excellent)</Label>
        <Likert label="Relevance to my practice" value={e.relevance} onChange={(v) => set("relevance", v)} />
        <Likert label="Quality and accuracy of the content" value={e.quality} onChange={(v) => set("quality", v)} />
        <Likert label="Realism of the simulated patient and devices" value={e.realism} onChange={(v) => set("realism", v)} />
        <Likert label="Value of the debrief" value={e.debrief_value} onChange={(v) => set("debrief_value", v)} />
      </div>
      <div>
        <Label>Commercial bias</Label>
        <p className="mb-2 text-sm text-white/75">Was the content fair, balanced and free of commercial bias (no promotion of a company or product)?</p>
        <div className="flex gap-4 text-sm text-white/80">
          <label className="flex items-center gap-2">
            <input type="radio" checked={e.free_of_commercial_bias} onChange={() => set("free_of_commercial_bias", true)} /> Yes
          </label>
          <label className="flex items-center gap-2">
            <input type="radio" checked={!e.free_of_commercial_bias} onChange={() => set("free_of_commercial_bias", false)} /> No
          </label>
        </div>
        {!e.free_of_commercial_bias && (
          <textarea className={`${input} mt-2`} rows={2} placeholder="What seemed biased?" value={e.bias_comment} onChange={(x) => set("bias_comment", x.target.value)} />
        )}
      </div>
      <div>
        <Label>Commitment to change</Label>
        <select className={`${input} mb-2 max-w-xs`} value={e.intends_to_change} onChange={(x) => set("intends_to_change", x.target.value as Evaluation["intends_to_change"])}>
          <option value="yes">I will change something in my practice</option>
          <option value="already_doing">I already do this</option>
          <option value="unsure">Not sure yet</option>
          <option value="no">No change planned</option>
        </select>
        <textarea className={input} rows={2} placeholder="What will you do differently? (we will ask you about it in 30 days)" value={e.commitment_to_change} onChange={(x) => set("commitment_to_change", x.target.value)} />
        <textarea className={`${input} mt-2`} rows={2} placeholder="Barriers to making that change (optional)" value={e.barriers} onChange={(x) => set("barriers", x.target.value)} />
      </div>
      <textarea className={input} rows={2} placeholder="Suggestions for this case (optional)" value={e.suggestions} onChange={(x) => set("suggestions", x.target.value)} />
      <button className={btn} disabled={busy || !complete} onClick={() => onSubmit(e)}>
        {busy ? "Submitting…" : "Submit evaluation"}
      </button>
    </div>
  );
}

function newRoomHref(v: EnrollmentView): string {
  const room = `cme-${v.activity.scenario_id.replace(/_/g, "-")}-${Math.random().toString(36).slice(2, 6)}`;
  const q = new URLSearchParams({ room, scenario: v.activity.scenario_id, cme: v.enrollment.enrollment_id, activity: v.activity.id });
  return `/?${q.toString()}`;
}

export default function CmeActivity({ activityId }: { activityId: string }) {
  const [act, setAct] = useState<Activity | null>(null);
  const [info, setInfo] = useState<ProgramPublic | null>(null);
  const [lid, setLid] = useState<string | null>(null);
  const [v, setV] = useState<EnrollmentView | null>(null);
  const [read, setRead] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [sessions, setSessions] = useState<CandidateSession[] | null>(null);
  const [retake, setRetake] = useState(false);
  const [creditType, setCreditType] = useState<CreditType | null>(null);
  const [credits, setCredits] = useState(0);
  const [attest, setAttest] = useState(false);
  const [follow, setFollow] = useState({ implemented: "fully", comment: "" });

  const run = useCallback(async (fn: () => Promise<EnrollmentView>) => {
    setBusy(true);
    setErr(null);
    try {
      const nv = await fn();
      setV(nv);
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    cmeApi.activity(activityId).then(setAct).catch((e) => setErr((e as Error).message));
    cmeApi.program().then(setInfo).catch(() => undefined);
    const id = learnerKey.get();
    setLid(id);
    if (id) cmeApi.enroll(id, activityId).then(setV).catch((e) => setErr((e as Error).message));
  }, [activityId]);

  const step = v?.next_step;
  const refreshSessions = useCallback(() => {
    if (v && lid) cmeApi.sessions(v.enrollment.enrollment_id, lid).then(setSessions).catch((e) => setErr((e as Error).message));
  }, [v, lid]);
  useEffect(() => {
    if (step === "case") refreshSessions();
    if (v && lid && step === "posttest") cmeApi.open(v.enrollment.enrollment_id, lid, "posttest").catch(() => undefined);
    if (v && lid && step === "evaluation") cmeApi.open(v.enrollment.enrollment_id, lid, "evaluation").catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);
  useEffect(() => {
    if (v && step === "claim" && !creditType) {
      const t = v.credit_types[0];
      setCreditType(t);
      setCredits(v.max_credits[t] ?? 0);
    }
  }, [v, step, creditType]);

  if (!act) return <div className="pt-10 text-sm text-white/50">{err ? <Notice tone="red">{err}</Notice> : "Loading activity…"}</div>;
  const eid = v?.enrollment.enrollment_id ?? "";
  const best = v?.enrollment.posttests.reduce((m, t) => Math.max(m, t.score), 0) ?? 0;
  const passing = info?.program.passing_score ?? 0.7;
  const mocRequiresPass = (info?.program.moc_boards.length ?? 0) > 0;

  return (
    <div className="space-y-6 pt-8">
      <div>
        <Link href="/cme" className="text-xs text-sky-300 hover:underline">
          ← Continuing education
        </Link>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight text-white">{act.title}</h1>
        <p className="mt-1 text-sm text-white/55">
          {act.id} · {act.device_families.join(" · ")} · {act.total_minutes} min · up to {hours(act.designated_credits)}
        </p>
        {v && (
          <div className="mt-4">
            <Stepper current={v.next_step} />
          </div>
        )}
      </div>
      {err && <Notice tone="red">{err}</Notice>}

      {!lid && (
        <Card title="Step 1: your learner profile">
          <p className="mb-4 text-sm text-white/65">
            The {act.items.length}-question pre-test, the case and the post-test open as soon as you save this. It is the name printed on your
            certificate; it is kept in this browser, so you only fill it in once.
          </p>
          <LearnerForm
            mocBoards={info?.program.moc_boards ?? []}
            onSave={async (b) => {
              const l = await cmeApi.createLearner(b);
              learnerKey.set(l.learner_id);
              setLid(l.learner_id);
              setV(await cmeApi.enroll(l.learner_id, activityId));
            }}
          />
        </Card>
      )}

      {v && step === "front_matter" && (
        <Notice tone="sky">
          Next: read the activity information below, tick the box at the end and press Continue. The {act.items.length}-question pre-test
          opens then; the same questions come back as the post-test after the case.
        </Notice>
      )}

      {(!v || step === "front_matter") && (
        <Card title="Before you start">
          <ActivityInfo act={act} info={info} />
          {v && (
            <div className="mt-6 flex flex-col gap-3 border-t border-white/10 pt-4 sm:flex-row sm:items-center sm:justify-between">
              <label className="flex items-start gap-2 text-sm text-white/80">
                <input type="checkbox" className="mt-1" checked={read} onChange={(e) => setRead(e.target.checked)} />
                I have read the objectives, disclosures and credit information.
              </label>
              <button className={btn} disabled={!read || busy} onClick={() => run(() => cmeApi.acknowledge(eid, lid!))}>
                Continue to the pre-test ({act.items.length} questions)
              </button>
            </div>
          )}
        </Card>
      )}

      {v && step === "pretest" && (
        <Card title="Pre-test">
          <p className="mb-4 text-sm text-white/65">Answer from what you know now. It is not graded; the same questions come back after the case so you can see what changed.</p>
          <Quiz items={act.items} busy={busy} label="Submit pre-test" onSubmit={(a) => run(() => cmeApi.pretest(eid, lid!, a))} />
        </Card>
      )}

      {v && step === "case" && (
        <Card title="Run the case">
          <div className="space-y-4 text-sm text-white/80">
            <p>
              Open the case, manage the patient with your team (or the AI team), and press <strong>End Drill &amp; Generate Debrief</strong> when you are done. Review the
              debrief, then come back here. Team members who enrolled separately can each link the same drill.
            </p>
            <a href={newRoomHref(v)} className={btn}>
              Open the case
            </a>
            <div className="pt-2">
              <div className="mb-2 flex items-center justify-between">
                <Label>Finished drills of this case since your pre-test</Label>
                <button className={btnGhost} onClick={refreshSessions}>
                  Refresh
                </button>
              </div>
              {sessions === null ? (
                <p className="text-white/50">Loading…</p>
              ) : sessions.length === 0 ? (
                <p className="text-white/50">None yet. End the drill in the case room and it appears here.</p>
              ) : (
                <ul className="space-y-2">
                  {sessions.map((s) => (
                    <li key={s.session_id} className="flex items-center justify-between rounded-lg border border-white/10 px-3 py-2">
                      <span>
                        Room {s.room_id} · {Math.round(s.duration_s / 60)} min patient time{s.ended_at ? ` · ended ${new Date(s.ended_at).toLocaleTimeString()}` : ""}
                      </span>
                      <button className={btn} disabled={busy} onClick={() => run(() => cmeApi.linkSession(eid, lid!, s.session_id))}>
                        This was my case
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </Card>
      )}

      {v && (step === "posttest" || (retake && step !== "complete")) && (
        <Card title={retake ? "Post-test (retake)" : "Post-test"}>
          <p className="mb-4 text-sm text-white/65">
            Your simulated-case score was {v.enrollment.debrief_score != null ? `${Math.round(v.enrollment.debrief_score)}/100` : "recorded"}. Now the same questions as the pre-test.
            {mocRequiresPass && ` A score of ${Math.round(passing * 100)}% or more is needed for MOC; you can retake it.`}
          </p>
          <Quiz
            items={act.items}
            busy={busy}
            label="Submit post-test"
            onSubmit={(a) =>
              run(async () => {
                const nv = await cmeApi.posttest(eid, lid!, a);
                setRetake(false);
                return nv;
              })
            }
          />
        </Card>
      )}

      {v && v.answer_key && !retake && step !== "posttest" && step !== "complete" && (
        <Card title="Your results">
          <p className="mb-3 text-sm text-white/75">
            Pre-test {pct(v.enrollment.pretest?.score)} → best post-test {pct(best)}.
            {mocRequiresPass && best < passing && " Below the MOC threshold: review the explanations and retake."}
          </p>
          <ol className="space-y-3 text-sm">
            {v.answer_key.map((k, n) => {
              const last = v.enrollment.posttests[v.enrollment.posttests.length - 1];
              const ok = last?.answers[k.id] === k.answer;
              return (
                <li key={k.id} className="rounded-lg border border-white/10 p-3">
                  <p className="text-white/90">
                    {n + 1}. {k.stem}
                  </p>
                  <p className={`mt-1 ${ok ? "text-emerald-300" : "text-amber-200"}`}>
                    {ok ? "Correct" : "Answer"}: {k.options[k.answer]}
                  </p>
                  <p className="mt-1 text-white/65">{k.explanation}</p>
                  <p className="mt-1 text-xs text-white/40">{k.references.join(" ")}</p>
                </li>
              );
            })}
          </ol>
          {mocRequiresPass && (
            <button className={`${btnGhost} mt-4`} onClick={() => setRetake(true)}>
              Retake the post-test
            </button>
          )}
        </Card>
      )}

      {v && step === "evaluation" && !retake && (
        <Card title="Activity evaluation">
          <EvaluationForm act={act} busy={busy} onSubmit={(e) => run(() => cmeApi.evaluation(eid, lid!, e))} />
        </Card>
      )}

      {v && step === "claim" && !retake && (
        <Card title="Claim your credit">
          {v.problems.length > 0 ? (
            <Notice tone="amber">
              <Bullets items={v.problems} />
            </Notice>
          ) : (
            <div className="space-y-4 text-sm text-white/80">
              {!act.credit_available && <Notice tone="amber">{act.status_note}</Notice>}
              <p>
                Measured time on task: {Math.round(v.measured_minutes)} minutes (case time plus the steps on this page). You can claim up to the smaller of that and the
                designated maximum.
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <label>
                  <span className="mb-1 block text-white/60">Credit type</span>
                  <select
                    className={input}
                    value={creditType ?? ""}
                    onChange={(e) => {
                      const t = e.target.value as CreditType;
                      setCreditType(t);
                      setCredits(v.max_credits[t] ?? 0);
                    }}
                  >
                    {v.credit_types.map((t) => (
                      <option key={t} value={t}>
                        {CREDIT_LABEL[t]} (up to {v.max_credits[t]})
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  <span className="mb-1 block text-white/60">Hours (quarter-hour steps)</span>
                  <input
                    className={input}
                    type="number"
                    step={0.25}
                    min={0.25}
                    max={creditType ? v.max_credits[creditType] : 0}
                    value={credits}
                    onChange={(e) => setCredits(Number(e.target.value))}
                  />
                </label>
              </div>
              <label className="flex items-start gap-2">
                <input type="checkbox" className="mt-1" checked={attest} onChange={(e) => setAttest(e.target.checked)} />I attest that I completed this activity
                and claim only credit commensurate with the extent of my participation.
              </label>
              {creditType && (v.max_credits[creditType] ?? 0) < 0.25 && (
                <Notice tone="amber">Less than 15 minutes of time on task has been measured, so there is nothing to claim yet.</Notice>
              )}
              <button
                className={btn}
                disabled={busy || !attest || !creditType || credits < 0.25 || credits > (v.max_credits[creditType] ?? 0)}
                onClick={() => run(() => cmeApi.claim(eid, lid!, creditType!, credits, attest))}
              >
                Claim and get my certificate
              </button>
            </div>
          )}
        </Card>
      )}

      {v && step === "complete" && v.enrollment.claim && (
        <Card title="Activity complete">
          <div className="space-y-4 text-sm text-white/80">
            <p>
              {v.enrollment.claim.credits} × {CREDIT_LABEL[v.enrollment.claim.credit_type]} claimed on {new Date(v.enrollment.claim.claimed_at).toLocaleDateString()}.
            </p>
            <Link href={`/cme/certificate/${v.enrollment.claim.certificate_id}`} className={btn}>
              View and print certificate
            </Link>
            {v.enrollment.followup ? (
              <p className="text-white/55">Thank you for completing the follow-up.</p>
            ) : (
              <div className="rounded-xl border border-white/10 p-4">
                <Label>Practice change follow-up</Label>
                <p className="mb-2 text-white/65">
                  You planned: “{v.enrollment.evaluation?.commitment_to_change || "no specific change"}”. About 30 days from now, tell us whether you made the change.
                </p>
                <div className="flex flex-col gap-2 sm:flex-row">
                  <select className={`${input} sm:max-w-xs`} value={follow.implemented} onChange={(e) => setFollow((f) => ({ ...f, implemented: e.target.value }))}>
                    <option value="fully">I made the change</option>
                    <option value="partly">Partly</option>
                    <option value="not_yet">Not yet</option>
                    <option value="not_applicable">No opportunity yet</option>
                  </select>
                  <input className={input} placeholder="Comment (optional)" value={follow.comment} onChange={(e) => setFollow((f) => ({ ...f, comment: e.target.value }))} />
                  <button className={btnGhost} disabled={busy} onClick={() => run(() => cmeApi.followup(eid, lid!, follow.implemented, follow.comment))}>
                    Send
                  </button>
                </div>
              </div>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}
