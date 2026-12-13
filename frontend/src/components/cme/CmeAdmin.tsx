"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  BOARDS,
  cmeApi,
  CREDIT_LABEL,
  pct,
  type AuditRow,
  type CreditType,
  type Outcomes,
  type Person,
  type Program,
  type ReadinessItem,
} from "@/lib/cme";
import { btn, btnGhost, Card, input, Label, Notice } from "./ui";

type Tab = "readiness" | "program" | "people" | "review" | "outcomes";
const TABS: [Tab, string][] = [
  ["readiness", "Readiness"],
  ["program", "Provider & credit"],
  ["people", "Planners & disclosures"],
  ["review", "Content review"],
  ["outcomes", "Outcomes & exports"],
];
const OWNER: Record<string, string> = { platform: "Built in", owner: "You / planning committee", provider: "Accredited provider" };
const CREDIT_TYPES: CreditType[] = ["AMA_PRA_1", "AAPA_1", "ANCC", "IPCE"];

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block text-white/65">{label}</span>
      {children}
    </label>
  );
}

const blankPerson = (): Person => ({
  name: "",
  credentials: "",
  role: "planner",
  affiliation: "",
  disclosed_on: new Date().toISOString().slice(0, 10),
  relationships: [],
  owner_or_employee_of_ineligible_company: false,
});

export default function CmeAdmin() {
  const [key, setKey] = useState("");
  const [tab, setTab] = useState<Tab>("readiness");
  const [prog, setProg] = useState<Program | null>(null);
  const [ready, setReady] = useState<ReadinessItem[]>([]);
  const [audit, setAudit] = useState<AuditRow[]>([]);
  const [out, setOut] = useState<Outcomes | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [reviewer, setReviewer] = useState("");

  const load = useCallback(async (k: string) => {
    setErr(null);
    try {
      const [p, r, a, o] = await Promise.all([cmeApi.admin.program(k), cmeApi.admin.readiness(k), cmeApi.admin.audit(k), cmeApi.admin.outcomes(k)]);
      setProg(p);
      setReady(r);
      setAudit(a);
      setOut(o);
    } catch (e) {
      setErr((e as Error).message);
    }
  }, []);

  useEffect(() => {
    const k = window.sessionStorage.getItem("mcs_cme_admin") ?? "";
    setKey(k);
    load(k);
  }, [load]);

  const save = async (p: Program) => {
    try {
      setProg(await cmeApi.admin.saveProgram(key, p));
      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
      load(key);
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  const set = <K extends keyof Program>(k: K, val: Program[K]) => setProg((p) => (p ? { ...p, [k]: val } : p));
  const setPerson = (i: number, patch: Partial<Person>) => setProg((p) => (p ? { ...p, people: p.people.map((x, j) => (j === i ? { ...x, ...patch } : x)) } : p));

  return (
    <div className="space-y-6 pt-8">
      <div>
        <Link href="/cme" className="text-xs text-sky-300 hover:underline">
          ← Continuing education
        </Link>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight text-white">CME coordinator</h1>
        <p className="mt-1 text-sm text-white/55">Provider settings, disclosures, content validation and outcome reports for the accredited provider.</p>
      </div>
      {err && (
        <Notice tone="red">
          {err}
          {err.includes("Coordinator key") && (
            <div className="mt-2 flex gap-2">
              <input className={`${input} max-w-xs`} type="password" placeholder="Coordinator key" value={key} onChange={(e) => setKey(e.target.value)} />
              <button
                className={btn}
                onClick={() => {
                  window.sessionStorage.setItem("mcs_cme_admin", key);
                  load(key);
                }}
              >
                Unlock
              </button>
            </div>
          )}
        </Notice>
      )}
      <nav className="flex flex-wrap gap-1">
        {TABS.map(([t, label]) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            aria-pressed={tab === t}
            className={`rounded-lg px-3 py-1.5 text-sm ${tab === t ? "bg-white/10 text-white" : "text-white/60 hover:bg-white/5 hover:text-white"}`}
          >
            {label}
          </button>
        ))}
      </nav>

      {tab === "readiness" && (
        <Card title="What is needed before credit can be offered">
          <ul className="divide-y divide-white/10">
            {ready.map((r) => (
              <li key={r.key} className="flex items-start justify-between gap-4 py-2.5 text-sm">
                <div className="flex gap-3">
                  <span className={r.done ? "text-emerald-300" : "text-amber-300"}>{r.done ? "✓" : "○"}</span>
                  <div>
                    <p className="text-white/90">{r.label}</p>
                    {r.detail && <p className="text-xs text-white/45">{r.detail}</p>}
                  </div>
                </div>
                <span className="shrink-0 rounded-full border border-white/15 px-2 py-0.5 text-xs text-white/55">{OWNER[r.owner]}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {tab === "program" && prog && (
        <Card title="Provider and credit" right={saved ? <span className="text-xs text-emerald-300">Saved</span> : null}>
          <div className="space-y-4">
            <Notice tone="amber">
              Switch on “accredited” only when an ACCME-accredited (or jointly accredited) provider has approved the activity and given you the exact statement
              wording. Until then learners receive certificates of participation.
            </Notice>
            <div className="grid gap-3 sm:grid-cols-2">
              <Row label="Programme title">
                <input className={input} value={prog.title} onChange={(e) => set("title", e.target.value)} />
              </Row>
              <Row label="Accredited provider">
                <input className={input} value={prog.provider_name} onChange={(e) => set("provider_name", e.target.value)} />
              </Row>
              <Row label="Contact for learners">
                <input className={input} value={prog.provider_contact} onChange={(e) => set("provider_contact", e.target.value)} />
              </Row>
              <Row label="PARS activity ID (MOC)">
                <input className={input} value={prog.pars_activity_id} onChange={(e) => set("pars_activity_id", e.target.value)} />
              </Row>
              <Row label="Release date">
                <input className={input} type="date" value={prog.release_date ?? ""} onChange={(e) => set("release_date", e.target.value || null)} />
              </Row>
              <Row label="Expiration date (at most 3 years after review)">
                <input className={input} type="date" value={prog.expiration_date ?? ""} onChange={(e) => set("expiration_date", e.target.value || null)} />
              </Row>
              <Row label="MOC post-test passing score">
                <input className={input} type="number" min={0} max={100} value={Math.round(prog.passing_score * 100)} onChange={(e) => set("passing_score", Number(e.target.value) / 100)} />
              </Row>
              <Row label="Minimum case time (minutes of patient time)">
                <input className={input} type="number" min={0} value={prog.min_case_minutes} onChange={(e) => set("min_case_minutes", Number(e.target.value))} />
              </Row>
            </div>
            <div className="flex flex-wrap gap-4 text-sm text-white/80">
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={prog.accredited} onChange={(e) => set("accredited", e.target.checked)} /> Activity approved for credit by the provider
              </label>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={prog.joint_providership} onChange={(e) => set("joint_providership", e.target.checked)} /> Jointly provided
              </label>
            </div>
            <Row label="Accreditation statement (exact wording from the provider)">
              <textarea className={input} rows={3} value={prog.accreditation_statement} onChange={(e) => set("accreditation_statement", e.target.value)} />
            </Row>
            <div>
              <Label>Credit designation statements (write {"{credits}"} where the per-activity maximum goes)</Label>
              <div className="space-y-2">
                {CREDIT_TYPES.map((t) => {
                  const o = prog.credit_offers.find((x) => x.type === t);
                  return (
                    <Row key={t} label={CREDIT_LABEL[t]}>
                      <textarea
                        className={input}
                        rows={2}
                        placeholder="Leave empty if not offered"
                        value={o?.statement ?? ""}
                        onChange={(e) => {
                          const rest = prog.credit_offers.filter((x) => x.type !== t);
                          set("credit_offers", e.target.value ? [...rest, { type: t, statement: e.target.value, max_credits: o?.max_credits ?? null }] : rest);
                        }}
                      />
                    </Row>
                  );
                })}
              </div>
            </div>
            <div>
              <Label>MOC boards registered in PARS</Label>
              <div className="flex flex-wrap gap-2">
                {BOARDS.map((b) => {
                  const on = prog.moc_boards.includes(b);
                  return (
                    <button
                      key={b}
                      onClick={() => set("moc_boards", on ? prog.moc_boards.filter((x) => x !== b) : [...prog.moc_boards, b])}
                      className={`rounded-full border px-3 py-1 text-xs ${on ? "border-sky-300 bg-sky-400/20 text-sky-100" : "border-white/15 text-white/70"}`}
                    >
                      {b}
                    </button>
                  );
                })}
              </div>
            </div>
            <Row label="Commercial supporters (one per line; empty = none)">
              <textarea
                className={input}
                rows={2}
                value={prog.commercial_support.join("\n")}
                onChange={(e) => set("commercial_support", e.target.value.split("\n").map((s) => s.trim()).filter(Boolean))}
              />
            </Row>
            <Row label="Commercial bias / trade name statement">
              <textarea className={input} rows={2} value={prog.commercial_bias_statement} onChange={(e) => set("commercial_bias_statement", e.target.value)} />
            </Row>
            <button className={btn} onClick={() => save(prog)}>
              Save provider settings
            </button>
          </div>
        </Card>
      )}

      {tab === "people" && prog && (
        <Card title="Everyone in control of content" right={saved ? <span className="text-xs text-emerald-300">Saved</span> : null}>
          <p className="mb-4 text-sm text-white/60">
            Planners, authors, faculty and reviewers. Collect all financial relationships with ineligible companies over the past 24 months, with no
            minimum amount, before they take part. Owners and employees of ineligible companies cannot control content.
          </p>
          <div className="space-y-4">
            {prog.people.map((p, i) => (
              <div key={i} className="space-y-3 rounded-xl border border-white/10 p-4">
                <div className="grid gap-3 sm:grid-cols-4">
                  <Row label="Name">
                    <input className={input} value={p.name} onChange={(e) => setPerson(i, { name: e.target.value })} />
                  </Row>
                  <Row label="Credentials">
                    <input className={input} value={p.credentials} onChange={(e) => setPerson(i, { credentials: e.target.value })} />
                  </Row>
                  <Row label="Role">
                    <select className={input} value={p.role} onChange={(e) => setPerson(i, { role: e.target.value as Person["role"] })}>
                      {["planner", "author", "faculty", "reviewer", "staff"].map((r) => (
                        <option key={r}>{r}</option>
                      ))}
                    </select>
                  </Row>
                  <Row label="Disclosure collected on">
                    <input className={input} type="date" value={p.disclosed_on ?? ""} onChange={(e) => setPerson(i, { disclosed_on: e.target.value || null })} />
                  </Row>
                </div>
                <Row label="Affiliation">
                  <input className={input} value={p.affiliation} onChange={(e) => setPerson(i, { affiliation: e.target.value })} />
                </Row>
                <label className="flex items-center gap-2 text-sm text-white/75">
                  <input
                    type="checkbox"
                    checked={p.owner_or_employee_of_ineligible_company}
                    onChange={(e) => setPerson(i, { owner_or_employee_of_ineligible_company: e.target.checked })}
                  />
                  Owner or employee of an ineligible company
                </label>
                {p.relationships.map((r, j) => (
                  <div key={j} className="grid gap-2 sm:grid-cols-[1fr_1fr_auto_1.5fr_auto]">
                    <input className={input} placeholder="Company" value={r.company} onChange={(e) => setPerson(i, { relationships: p.relationships.map((x, k) => (k === j ? { ...x, company: e.target.value } : x)) })} />
                    <input className={input} placeholder="Nature (consultant, speaker…)" value={r.nature} onChange={(e) => setPerson(i, { relationships: p.relationships.map((x, k) => (k === j ? { ...x, nature: e.target.value } : x)) })} />
                    <label className="flex items-center gap-1 text-xs text-white/70">
                      <input type="checkbox" checked={r.mitigated} onChange={(e) => setPerson(i, { relationships: p.relationships.map((x, k) => (k === j ? { ...x, mitigated: e.target.checked } : x)) })} />
                      Mitigated
                    </label>
                    <input className={input} placeholder="How mitigated" value={r.mitigation} onChange={(e) => setPerson(i, { relationships: p.relationships.map((x, k) => (k === j ? { ...x, mitigation: e.target.value } : x)) })} />
                    <button className={btnGhost} onClick={() => setPerson(i, { relationships: p.relationships.filter((_, k) => k !== j) })}>
                      Remove
                    </button>
                  </div>
                ))}
                <div className="flex gap-2">
                  <button className={btnGhost} onClick={() => setPerson(i, { relationships: [...p.relationships, { company: "", nature: "", mitigated: false, mitigation: "" }] })}>
                    Add relationship
                  </button>
                  <button className={btnGhost} onClick={() => set("people", prog.people.filter((_, k) => k !== i))}>
                    Remove person
                  </button>
                </div>
              </div>
            ))}
            <div className="flex gap-2">
              <button className={btnGhost} onClick={() => set("people", [...prog.people, blankPerson()])}>
                Add person
              </button>
              <button className={btn} onClick={() => save(prog)}>
                Save disclosures
              </button>
            </div>
          </div>
        </Card>
      )}

      {tab === "review" && (
        <Card title="Content validation">
          <p className="mb-3 text-sm text-white/60">
            A non-conflicted clinician reviews each case for accuracy, balance and evidence. Enduring activities are re-reviewed at least every three years.
            Trade names in learner-facing text are listed so the reviewer can confirm a generic description is given.
          </p>
          <div className="mb-3 flex max-w-md gap-2">
            <input className={input} placeholder="Reviewer name and credentials" value={reviewer} onChange={(e) => setReviewer(e.target.value)} />
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs uppercase tracking-wider text-white/40">
                <tr>
                  <th className="py-1 pr-3 font-medium">Activity</th>
                  <th className="py-1 pr-3 font-medium">Items / refs</th>
                  <th className="py-1 pr-3 font-medium">Trade names</th>
                  <th className="py-1 pr-3 font-medium">Review</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {audit.map((a) => (
                  <tr key={a.activity_id} className="border-t border-white/10 align-top">
                    <td className="py-2 pr-3">
                      <Link href={`/cme/${a.activity_id}`} className="text-sky-200 hover:underline">
                        {a.title}
                      </Link>
                      <div className="text-xs text-white/40">
                        {a.level} · {a.designated_credits} h
                      </div>
                    </td>
                    <td className="py-2 pr-3 text-white/70">
                      {a.test_items} / {a.references}
                    </td>
                    <td className="py-2 pr-3 text-xs text-white/60">{a.trade_names.map((t) => `${t.name} (${t.generic})`).join("; ") || "–"}</td>
                    <td className={`py-2 pr-3 text-xs ${a.overdue ? "text-red-300" : a.reviewed_on ? "text-emerald-300" : "text-white/45"}`}>
                      {a.reviewed_on ? `${a.decision} ${a.reviewed_on} · ${a.reviewed_by} · due ${a.review_due}` : "Not reviewed"}
                    </td>
                    <td className="py-2">
                      <button
                        className={btnGhost}
                        disabled={!reviewer.trim()}
                        onClick={async () => {
                          try {
                            await cmeApi.admin.review(key, a.activity_id.replace(/^MCS-/, ""), {
                              reviewed_on: new Date().toISOString().slice(0, 10),
                              reviewed_by: reviewer.trim(),
                              decision: "approved",
                              notes: "",
                            });
                            load(key);
                          } catch (e) {
                            setErr((e as Error).message);
                          }
                        }}
                      >
                        Approve
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {tab === "outcomes" && out && (
        <Card
          title="Outcomes"
          right={
            <div className="flex gap-2">
              <a className={btnGhost} href={`/api/cme/admin/completions.csv?key=${encodeURIComponent(key)}`}>
                Completions CSV
              </a>
              <a className={btnGhost} href={`/api/cme/admin/pars.csv?key=${encodeURIComponent(key)}`}>
                PARS (MOC) CSV
              </a>
            </div>
          }
        >
          <div className="mb-4 grid gap-3 text-sm sm:grid-cols-5">
            {[
              ["Learners", out.learners],
              ["Completions", out.completions],
              ["Pre-test", pct(out.pre_mean)],
              ["Post-test", pct(out.post_mean)],
              ["Bias reports", out.bias_reports],
            ].map(([l, v]) => (
              <div key={l as string} className="rounded-xl border border-white/10 p-3">
                <div className="text-xs uppercase tracking-wider text-white/40">{l}</div>
                <div className="mt-1 text-xl font-semibold text-white">{v}</div>
              </div>
            ))}
          </div>
          {out.activities.length === 0 ? (
            <p className="text-sm text-white/50">No learner data yet.</p>
          ) : (
            <table className="w-full text-left text-sm">
              <thead className="text-xs uppercase tracking-wider text-white/40">
                <tr>
                  <th className="py-1 pr-3 font-medium">Activity</th>
                  <th className="py-1 pr-3 font-medium">Done</th>
                  <th className="py-1 pr-3 font-medium">Pre → post</th>
                  <th className="py-1 pr-3 font-medium">Case score</th>
                  <th className="py-1 pr-3 font-medium">Relevance</th>
                  <th className="py-1 pr-3 font-medium">Will change</th>
                  <th className="py-1 font-medium">Follow-up</th>
                </tr>
              </thead>
              <tbody>
                {out.activities.map((a) => (
                  <tr key={a.activity_id} className="border-t border-white/10 align-top">
                    <td className="py-2 pr-3 text-white/85">
                      {a.title}
                      {a.evaluation.bias_reports.length > 0 && <div className="text-xs text-amber-200">Bias: {a.evaluation.bias_reports.join(" · ")}</div>}
                      {a.evaluation.commitments.length > 0 && <div className="text-xs text-white/45">“{a.evaluation.commitments.slice(0, 2).join("” “")}”</div>}
                    </td>
                    <td className="py-2 pr-3 text-white/70">
                      {a.completed}/{a.enrolled}
                    </td>
                    <td className="py-2 pr-3 text-white/70">
                      {pct(a.pre_mean)} → {pct(a.post_mean)}
                    </td>
                    <td className="py-2 pr-3 text-white/70">{a.debrief_score_mean == null ? "–" : Math.round(a.debrief_score_mean)}</td>
                    <td className="py-2 pr-3 text-white/70">{a.evaluation.relevance ?? "–"}</td>
                    <td className="py-2 pr-3 text-white/70">{pct(a.evaluation.intends_to_change)}</td>
                    <td className="py-2 text-white/70">{a.followup.responses ? pct(a.followup.implemented) : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      )}
    </div>
  );
}
