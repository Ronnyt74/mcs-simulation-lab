"use client";

import { useRouter } from "next/navigation";

export type CaseSummary = {
  one_liner: string;
  presentation: string;
  history: string[];
  support: string[];
  situation: string;
  think_about: string[];
};

export type ScenarioSummary = {
  id: string;
  title: string;
  learning_objectives?: string[];
  patient?: { age_years: number; sex: string; weight_kg: number } | null;
  case_summary?: CaseSummary | null;
  format?: "definition" | "legacy";
  difficulty?: "junior_fellow" | "senior_fellow" | "multidisciplinary_crisis" | null;
  estimated_duration_min?: number | null;
  devices?: string[];
};

const DIFFICULTY: Record<string, string> = {
  junior_fellow: "junior fellow",
  senior_fellow: "senior fellow",
  multidisciplinary_crisis: "team crisis",
};

function label(s: ScenarioSummary): string {
  const extra = [s.difficulty ? DIFFICULTY[s.difficulty] : null, s.estimated_duration_min ? `${s.estimated_duration_min} min` : null]
    .filter(Boolean)
    .join(", ");
  return extra ? `${s.title} (${extra})` : s.title;
}

/**
 * Starts a fresh room for the chosen scenario. Rooms keep the scenario they were created with,
 * so a new scenario always gets a new room id.
 */
export default function ScenarioPicker({ scenarios, current }: { scenarios: ScenarioSummary[]; current?: string }) {
  const router = useRouter();
  if (scenarios.length === 0) return null;
  return (
    <label className="flex items-center gap-2 text-xs text-white/60">
      Scenario
      <select
        value={current ?? ""}
        onChange={(e) => {
          const id = e.target.value;
          if (!id) return;
          const room = `${id.replace(/_/g, "-")}-${Date.now().toString(36).slice(-4)}`;
          router.push(`/?room=${room}&scenario=${id}`);
        }}
        className="rounded border border-white/20 bg-zinc-900 px-2 py-1 text-sm text-white"
      >
        <option value="">Default (ECPELLA shock)</option>
        {scenarios.map((s) => (
          <option key={s.id} value={s.id}>
            {label(s)}
          </option>
        ))}
      </select>
    </label>
  );
}
