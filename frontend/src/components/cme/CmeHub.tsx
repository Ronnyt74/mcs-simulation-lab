"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { CASE_LEVELS } from "@/lib/caseKinds";
import { cmeApi, CREDIT_LABEL, hours, learnerKey, type Activity, type Learner, type ProgramPublic, type TranscriptRow } from "@/lib/cme";
import { btn, btnGhost, Card, Label, LearnerForm, Notice } from "./ui";

const STEP_LABEL: Record<string, string> = {
  front_matter: "Read activity information",
  pretest: "Pre-test",
  case: "Run the case",
  posttest: "Post-test",
  evaluation: "Evaluation",
  claim: "Claim credit",
  complete: "Complete",
};

/** Programme status, accreditation and disclosure information (shown before learners begin). */
export function ProgramInfo({ info, credits }: { info: ProgramPublic; credits?: number }) {
  const p = info.program;
  // Statements may carry {credits}: replaced by this activity's designated maximum.
  const fill = (t: string) => (credits == null ? t.replaceAll("{credits}", "the designated number of") : t.replaceAll("{credits}", String(credits)));
  return (
    <div className="space-y-4 text-sm leading-relaxed text-white/80">
      {p.accredited ? (
        <div>
          <Label>Accreditation</Label>
          <p>{fill(p.accreditation_statement)}</p>
          {p.credit_offers
            .filter((o) => o.statement)
            .map((o) => (
              <p key={o.type} className="mt-2">
                <span className="font-semibold text-white">{CREDIT_LABEL[o.type]}: </span>
                {fill(o.statement)}
              </p>
            ))}
          {p.moc_boards.length > 0 && <p className="mt-2">MOC: {p.moc_boards.join(", ")} (registered through ACCME PARS).</p>}
        </div>
      ) : (
        <Notice tone="amber">
          <strong>Not yet certified for credit.</strong> These activities are built to accredited continuing-education standards, but no
          accredited provider has approved them yet. You can complete them now for a certificate of participation; credit is never
          awarded retroactively unless the provider says so.
        </Notice>
      )}
      <div>
        <Label>Disclosures</Label>
        <p>{info.disclosure_summary}</p>
        {p.people.length > 0 && (
          <ul className="mt-2 space-y-1">
            {p.people.map((x) => (
              <li key={x.name}>
                <span className="text-white">{x.name}</span>
                {x.credentials && `, ${x.credentials}`} · {x.role}
                {x.affiliation && ` · ${x.affiliation}`}:{" "}
                {x.relationships.length
                  ? x.relationships.map((r) => `${r.company} (${r.nature})${r.mitigated ? ", mitigated" : ""}`).join("; ")
                  : "nothing to disclose"}
              </li>
            ))}
          </ul>
        )}
      </div>
      <div>
        <Label>Commercial support</Label>
        <p>{p.commercial_support.length ? `This activity is supported by educational grants from ${p.commercial_support.join(", ")}.` : "No commercial support was received for this activity."}</p>
        <p className="mt-1">{p.commercial_bias_statement}</p>
      </div>
      {(p.release_date || p.expiration_date) && (
        <p>
          Release date: {p.release_date ?? "–"} · Expiration date: {p.expiration_date ?? "–"}
        </p>
      )}
      <div>
        <Label>Technical requirements</Label>
        <p>{p.hardware_requirements}</p>
      </div>
      <div>
        <Label>Privacy</Label>
        <p>{p.privacy_statement}</p>
      </div>
      {p.provider_contact && <p>Questions: {p.provider_contact}</p>}
    </div>
  );
}

export default function CmeHub() {
  const [info, setInfo] = useState<ProgramPublic | null>(null);
  const [acts, setActs] = useState<Activity[]>([]);
  const [learner, setLearner] = useState<Learner | null>(null);
  const [rows, setRows] = useState<TranscriptRow[]>([]);
  const [editing, setEditing] = useState(false);
  const [ready, setReady] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([cmeApi.program(), cmeApi.activities()])
      .then(([p, a]) => {
        setInfo(p);
        setActs(a);
      })
      .catch((e) => setErr((e as Error).message));
    const id = learnerKey.get();
    if (id) {
      cmeApi
        .learner(id)
        .then((l) => {
          setLearner(l);
          return cmeApi.transcript(id).then(setRows);
        })
        .catch(() => learnerKey.clear())
        .finally(() => setReady(true));
    } else setReady(true);
  }, []);

  const byLevel = useMemo(
    () => CASE_LEVELS.filter((l) => l.level !== "start").map((l) => ({ level: l, acts: acts.filter((a) => a.level === l.level) })),
    [acts],
  );
  const earned = rows.reduce((s, r) => s + (r.enrollment.claim?.credits ?? 0), 0);
  const totalCredits = acts.reduce((s, a) => s + a.designated_credits, 0);

  return (
    <div className="space-y-8 pt-10">
      <header className="max-w-3xl">
        <p className="text-xs font-semibold uppercase tracking-[0.2em] text-sky-300/80">Continuing education</p>
        <h1 className="mt-2 text-4xl font-semibold tracking-tight text-white">Earn credit for the cases you run</h1>
        <p className="mt-3 text-base leading-relaxed text-white/70">
          Every case is a self-contained activity: read the objectives and disclosures, take a short pre-test, run the case and its debrief,
          then a post-test and an evaluation. Your time on task is measured, and you claim only the time you spent.
        </p>
        {acts.length > 0 && (
          <p className="mt-2 text-sm text-white/50">
            {acts.length} activities · up to {totalCredits} hours in total
          </p>
        )}
      </header>
      {err && <Notice tone="red">Could not load the programme: {err}</Notice>}

      <div className="grid gap-6 lg:grid-cols-[1.1fr_1fr]">
        <Card
          title={learner ? `${learner.first_name} ${learner.last_name}` : "Your learner profile"}
          right={
            learner && !editing ? (
              <button className={btnGhost} onClick={() => setEditing(true)}>
                Edit profile
              </button>
            ) : null
          }
        >
          {!ready ? (
            <p className="text-sm text-white/50">Loading…</p>
          ) : !learner || editing ? (
            <LearnerForm
              initial={learner}
              mocBoards={info?.program.moc_boards ?? []}
              onCancel={learner ? () => setEditing(false) : undefined}
              onSave={async (b) => {
                const l = learner ? await cmeApi.updateLearner(learner.learner_id, b) : await cmeApi.createLearner(b);
                learnerKey.set(l.learner_id);
                setLearner(l);
                setEditing(false);
              }}
            />
          ) : (
            <div className="space-y-4">
              <p className="text-sm text-white/60">
                {learner.degree || learner.profession.replace("_", " ")} · {learner.email} · {earned} hours claimed
              </p>
              {rows.length === 0 ? (
                <p className="text-sm text-white/60">No activities yet. Pick a case below to begin.</p>
              ) : (
                <table className="w-full text-left text-sm">
                  <thead className="text-xs uppercase tracking-wider text-white/40">
                    <tr>
                      <th className="py-1 font-medium">Activity</th>
                      <th className="py-1 font-medium">Status</th>
                      <th className="py-1 text-right font-medium">Credit</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={r.enrollment.enrollment_id} className="border-t border-white/10 align-top">
                        <td className="py-2 pr-3">
                          <Link href={`/cme/${r.enrollment.activity_id}`} className="text-sky-200 hover:underline">
                            {r.activity_title}
                          </Link>
                        </td>
                        <td className="py-2 pr-3 text-white/70">
                          {r.enrollment.claim ? (
                            <Link href={`/cme/certificate/${r.enrollment.claim.certificate_id}`} className="text-emerald-300 hover:underline">
                              Certificate
                            </Link>
                          ) : (
                            `Next: ${STEP_LABEL[r.next_step]}`
                          )}
                          {r.followup_due && (
                            <Link href={`/cme/${r.enrollment.activity_id}`} className="ml-2 text-amber-200 hover:underline">
                              30-day follow-up
                            </Link>
                          )}
                        </td>
                        <td className="py-2 text-right text-white/70">{r.enrollment.claim ? r.enrollment.claim.credits : "–"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              <p className="text-xs text-white/40">
                Your profile is linked to this browser. To use another device, copy your learner key:{" "}
                <code className="select-all text-white/60">{learner.learner_id}</code>
              </p>
            </div>
          )}
        </Card>
        <Card title="Accreditation and disclosures">{info ? <ProgramInfo info={info} /> : <p className="text-sm text-white/50">Loading…</p>}</Card>
      </div>

      {byLevel.map(({ level, acts: list }) =>
        list.length ? (
          <section key={level.level}>
            <h2 className="text-xl font-semibold text-white">{level.label}</h2>
            <p className="mb-3 text-sm text-white/55">{level.audience}</p>
            <div className="grid gap-3 md:grid-cols-2">
              {list.map((a) => (
                <div key={a.id} className="flex flex-col justify-between rounded-xl border border-white/10 bg-white/[0.03] p-4">
                  <div>
                    <h3 className="font-semibold text-white">{a.title}</h3>
                    <p className="mt-1 text-xs text-white/50">
                      {a.device_families.join(" · ") || a.devices.join(" · ")} · {a.total_minutes} min · {hours(a.designated_credits)}
                    </p>
                    <p className="mt-2 line-clamp-2 text-sm text-white/70">{a.objectives[0]}</p>
                  </div>
                  <div className="mt-3 flex items-center justify-between gap-2">
                    <span className={`text-xs ${a.credit_available ? "text-emerald-300" : "text-white/40"}`}>
                      {a.credit_available ? "Credit available" : a.review ? "Content reviewed · participation" : "Participation certificate"}
                    </span>
                    <Link href={`/cme/${a.id}`} className={btn}>
                      {learner ? "Begin" : "View activity"}
                    </Link>
                  </div>
                </div>
              ))}
            </div>
          </section>
        ) : null,
      )}

      <p className="text-xs text-white/40">
        CME coordinators and planning committee:{" "}
        <Link href="/cme/admin" className="text-sky-300 hover:underline">
          programme settings, content review and reports
        </Link>
        .
      </p>
    </div>
  );
}
