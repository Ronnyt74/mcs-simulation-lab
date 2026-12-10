"use client";

import { useState } from "react";
import { CaseBriefingModal } from "@/components/CaseBriefing";
import type { ScenarioSummary } from "@/components/ScenarioPicker";
import { CASE_KINDS, caseKind, splitDrillTitle } from "@/lib/caseKinds";

const DIFFICULTY: Record<string, string> = {
  junior_fellow: "Junior fellow",
  senior_fellow: "Senior fellow",
  multidisciplinary_crisis: "Team crisis",
};

/** A new room per launch: rooms keep the scenario they were created with. */
function startHref(id: string): string {
  const room = `${id.replace(/_/g, "-")}-${Math.random().toString(36).slice(2, 6)}`;
  return `/?room=${room}&scenario=${id}`;
}

function StartLink({ id }: { id: string }) {
  return (
    <a
      href={`/?room=${id.replace(/_/g, "-")}&scenario=${id}`}
      onClick={(e) => {
        // Room id generated on click (not during render), so server and client markup match.
        e.preventDefault();
        window.location.href = startHref(id);
      }}
      className="rounded-lg border border-sky-400/60 bg-sky-950/60 px-4 py-1.5 text-sm font-semibold text-sky-100 hover:bg-sky-900/70"
    >
      Start
    </a>
  );
}

/** Landing page: every scenario the backend serves, each with its case summary and a Start button. */
export default function MainMenu({ scenarios }: { scenarios: ScenarioSummary[] }) {
  const items = scenarios.length ? scenarios : [{ id: "ecpella_shock", title: "ECPELLA cardiogenic shock" } as ScenarioSummary];
  const [open, setOpen] = useState<ScenarioSummary | null>(null);
  return (
    <div className="mx-auto mt-10 max-w-6xl">
      <p className="text-xs font-semibold uppercase tracking-[0.2em] text-sky-300/80">Main menu</p>
      <h1 className="mt-2 text-3xl font-semibold tracking-tight">Case library</h1>
      <p className="mt-2 max-w-3xl text-sm text-white/60">
        Choose a scenario to open a new simulation room. Read the case summary first to set the scene for your team, then share the room
        link so up to eight people can join. Cases come in three kinds, explained below and in <a href="/guide#kinds" className="text-sky-300 hover:underline">How to use</a>. Synthetic patients only.
      </p>
      {CASE_KINDS.map((k) => {
        const group = items
          .filter((s) => caseKind(s.id) === k.kind)
          .sort((a, b) => (splitDrillTitle(a.title).number ?? 0) - (splitDrillTitle(b.title).number ?? 0));
        if (!group.length) return null;
        return (
          <section key={k.kind} aria-labelledby={`kind-${k.kind}`} className="mt-10">
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <h2 id={`kind-${k.kind}`} className="text-xl font-semibold tracking-tight">{k.label}</h2>
              <span className="rounded-full border border-white/15 px-2.5 py-0.5 text-xs text-white/60">{k.short}</span>
            </div>
            <p className="mt-2 max-w-3xl text-sm text-white/65">{k.blurb}</p>
            <p className="mt-1 max-w-3xl text-sm text-white/50">Best for: {k.bestFor}</p>
            <ul className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {group.map((s) => {
                const d = k.kind === "drill" ? splitDrillTitle(s.title) : { number: null, title: s.title };
                return (
                  <li key={s.id} className="flex flex-col rounded-xl border border-white/15 bg-zinc-900/80 p-4">
                    {d.number !== null && <span className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-amber-200/80">Drill {d.number}</span>}
                    <span className="font-semibold">{d.title}</span>
                    <span className="mt-1 text-xs text-white/55">
                      {[s.difficulty ? DIFFICULTY[s.difficulty] : null, s.estimated_duration_min ? `${s.estimated_duration_min} min` : null, s.devices?.length ? s.devices.join(", ") : null]
                        .filter(Boolean)
                        .join(" · ") || " "}
                    </span>
                    {s.case_summary && <p className="mt-2 flex-1 text-sm text-white/80">{s.case_summary.one_liner}</p>}
                    <div className="mt-3 flex items-center gap-2">
                      <StartLink id={s.id} />
                      {s.case_summary && (
                        <button onClick={() => setOpen(s)} className="rounded-lg border border-white/25 px-3 py-1.5 text-sm text-white/85 hover:bg-white/10">
                          Case summary
                        </button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
      {open?.case_summary && (
        <CaseBriefingModal scenario={open} summary={open.case_summary} onClose={() => setOpen(null)} actions={<StartLink id={open.id} />} />
      )}
    </div>
  );
}
