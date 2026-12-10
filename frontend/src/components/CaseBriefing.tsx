"use client";

import type { ReactNode } from "react";
import type { CaseSummary, ScenarioSummary } from "@/components/ScenarioPicker";

const SEX: Record<string, string> = { M: "male", F: "female" };

export function patientLine(s: ScenarioSummary): string | null {
  const p = s.patient;
  if (!p) return null;
  return `Synthetic patient · ${p.age_years} y · ${SEX[p.sex] ?? p.sex} · ${Math.round(p.weight_kg)} kg`;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="mb-1 text-xs font-semibold uppercase tracking-wider text-sky-300/80">{title}</h3>
      {children}
    </section>
  );
}

function Bullets({ items }: { items: string[] }) {
  return (
    <ul className="list-disc space-y-0.5 pl-5 text-sm text-white/85">
      {items.map((x) => (
        <li key={x}>{x}</li>
      ))}
    </ul>
  );
}

/**
 * Audience case briefing: who the patient is, how they got here, what is running and what is happening
 * right now. Spoiler-free by design (authored in the scenario's `case_summary`).
 */
export function CaseBriefingBody({ scenario, summary }: { scenario: ScenarioSummary; summary: CaseSummary }) {
  const who = patientLine(scenario);
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-xl font-semibold">{scenario.title}</h2>
        {who && <p className="mt-0.5 text-xs text-white/50">{who}</p>}
        <p className="mt-2 text-base text-white/90">{summary.one_liner}</p>
      </div>
      <Section title="Presentation">
        <p className="text-sm leading-relaxed text-white/85">{summary.presentation}</p>
      </Section>
      <div className="grid gap-4 md:grid-cols-2">
        {summary.history.length > 0 && (
          <Section title="Background">
            <Bullets items={summary.history} />
          </Section>
        )}
        {summary.support.length > 0 && (
          <Section title="Support in place">
            <Bullets items={summary.support} />
          </Section>
        )}
      </div>
      <Section title="Right now">
        <p className="rounded-lg border border-amber-300/30 bg-amber-400/10 p-3 text-sm leading-relaxed text-amber-50">{summary.situation}</p>
      </Section>
      {summary.think_about.length > 0 && (
        <Section title="Think about">
          <Bullets items={summary.think_about} />
        </Section>
      )}
      {scenario.learning_objectives && scenario.learning_objectives.length > 0 && (
        <details className="text-sm text-white/70">
          <summary className="cursor-pointer text-xs uppercase tracking-wider text-white/45">Learning objectives (facilitator)</summary>
          <Bullets items={scenario.learning_objectives} />
        </details>
      )}
    </div>
  );
}

/** Modal wrapper used on the main menu and from the room's "Case summary" button. */
export function CaseBriefingModal({
  scenario,
  summary,
  onClose,
  actions,
}: {
  scenario: ScenarioSummary;
  summary: CaseSummary;
  onClose: () => void;
  actions?: ReactNode;
}) {
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Case summary"
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/70 p-4 pt-12"
      onClick={onClose}
    >
      <div className="w-full max-w-3xl rounded-xl border border-white/15 bg-zinc-900 p-6 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <CaseBriefingBody scenario={scenario} summary={summary} />
        <div className="mt-6 flex justify-end gap-3">
          {actions}
          <button onClick={onClose} className="rounded-lg border border-white/30 px-4 py-2 text-sm hover:bg-white/10">
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
