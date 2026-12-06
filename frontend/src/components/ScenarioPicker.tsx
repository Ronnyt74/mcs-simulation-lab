"use client";

import { useRouter } from "next/navigation";

/**
 * Starts a fresh room for the chosen scenario. Rooms keep the scenario they were created with,
 * so a new scenario always gets a new room id.
 */
export default function ScenarioPicker({ scenarios, current }: { scenarios: { id: string; title: string }[]; current?: string }) {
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
            {s.title}
          </option>
        ))}
      </select>
    </label>
  );
}
