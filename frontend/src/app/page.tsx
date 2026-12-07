import ScenarioPicker, { type ScenarioSummary } from "@/components/ScenarioPicker";
import SimulationRoom from "@/components/SimulationRoom";

/**
 * Scenario catalogue from the backend (server-side fetch, so no CORS setup is needed). It is read
 * from disk on every request, so scenarios saved by the generator CLI appear on the next page load.
 */
async function loadScenarios(): Promise<ScenarioSummary[]> {
  const base = process.env.BACKEND_HTTP_URL ?? "http://localhost:8000";
  try {
    const res = await fetch(`${base}/api/scenarios`, { cache: "no-store" });
    return res.ok ? await res.json() : [];
  } catch {
    return [];
  }
}

export default async function Home({
  searchParams,
}: {
  searchParams: Promise<{ room?: string; scenario?: string }>;
}) {
  const { room = "demo", scenario } = await searchParams;
  const scenarios = await loadScenarios();
  return (
    <main className="mx-auto max-w-[1920px] p-4">
      <header className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-lg font-semibold">MCS Simulation Lab · room {room}</h1>
        <div className="flex items-center gap-4">
          <ScenarioPicker scenarios={scenarios} current={scenario} />
          <span className="text-xs text-white/40">Synthetic patient · Zero-PHI</span>
        </div>
      </header>
      <SimulationRoom roomId={room} scenario={scenario} />
    </main>
  );
}
