import type { ScenarioSummary } from "@/components/ScenarioPicker";

/**
 * Scenario catalogue from the backend (server-side fetch, so no CORS setup is needed). It is read
 * from disk on every request, so scenarios saved by the generator CLI appear on the next page load.
 */
export async function loadScenarios(): Promise<ScenarioSummary[]> {
  const base = process.env.BACKEND_HTTP_URL ?? "http://localhost:8000";
  try {
    const res = await fetch(`${base}/api/scenarios`, { cache: "no-store" });
    return res.ok ? await res.json() : [];
  } catch {
    return [];
  }
}
