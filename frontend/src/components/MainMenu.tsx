import type { ScenarioSummary } from "@/components/ScenarioPicker";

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

/** Landing page: every scenario the backend serves, each with a Start button. */
export default function MainMenu({ scenarios }: { scenarios: ScenarioSummary[] }) {
  const items = scenarios.length ? scenarios : [{ id: "ecpella_shock", title: "ECPELLA cardiogenic shock" } as ScenarioSummary];
  return (
    <div className="mx-auto mt-6 max-w-5xl">
      <h2 className="text-2xl font-semibold">Main menu</h2>
      <p className="mt-1 text-sm text-white/60">Choose a scenario to start a new simulation room. Synthetic patients only.</p>
      <ul className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {items.map((s) => (
          <li key={s.id} className="flex flex-col rounded-xl border border-white/15 bg-zinc-900/80 p-4">
            <span className="font-semibold">{s.title}</span>
            <span className="mt-1 text-xs text-white/55">
              {[s.difficulty ? DIFFICULTY[s.difficulty] : null, s.estimated_duration_min ? `${s.estimated_duration_min} min` : null, s.devices?.length ? s.devices.join(", ") : null]
                .filter(Boolean)
                .join(" · ") || " "}
            </span>
            <a
              href={startHref(s.id)}
              className="mt-3 self-start rounded-lg border border-sky-400/60 bg-sky-950/60 px-4 py-1.5 text-sm font-semibold text-sky-100 hover:bg-sky-900/70"
            >
              Start
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
}
