"use client";

import { useRouter } from "next/navigation";
import { CASE_LEVELS, type CaseKind, type CaseLevel } from "@/lib/caseKinds";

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
  /** Case library tags (backend app/engine/case_catalog.py). */
  level?: CaseLevel;
  case_format?: CaseKind;
  device_families?: string[];
  topics?: string[];
};

function label(s: ScenarioSummary): string {
  const extra = [s.estimated_duration_min ? `${s.estimated_duration_min} min` : null]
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
        className="w-full min-w-0 max-w-[26rem] rounded border border-white/20 bg-zinc-900 px-2 py-1 text-sm text-white"
      >
        <option value="">Default (cardiogenic shock on VA-ECMO + microaxial pump)</option>
        {CASE_LEVELS.map((lv) => {
          const group = scenarios.filter((s) => (s.level ?? "advanced") === lv.level);
          return group.length ? (
            <optgroup key={lv.level} label={lv.label}>
              {group.map((s) => (
                <option key={s.id} value={s.id}>
                  {label(s)}
                </option>
              ))}
            </optgroup>
          ) : null;
        })}
      </select>
    </label>
  );
}
