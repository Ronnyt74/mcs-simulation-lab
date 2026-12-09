import ScenarioPicker from "@/components/ScenarioPicker";
import SimulationRoom from "@/components/SimulationRoom";
import Landing from "@/components/site/Landing";
import { loadDevicePhotos } from "@/lib/devicePhotos";
import { loadScenarios } from "@/lib/scenarios";

/** "/" is the landing page; "/?room=<id>&scenario=<id>" is a live simulation room. */
export default async function Home({
  searchParams,
}: {
  searchParams: Promise<{ room?: string; scenario?: string }>;
}) {
  const { room, scenario } = await searchParams;
  const scenarios = await loadScenarios();
  if (!room) {
    return <Landing scenarioCount={scenarios.length} photos={await loadDevicePhotos()} />;
  }
  return (
    <main className="mx-auto max-w-[1920px] p-4">
      <header className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <a href="/cases" className="rounded border border-white/20 px-2 py-1 text-xs text-white/70 hover:bg-white/10">
            ← Main menu
          </a>
          <h1 className="text-lg font-semibold">MCS Simulation Lab · room {room}</h1>
        </div>
        <div className="flex items-center gap-4">
          <a href="/guide" target="_blank" rel="noopener" className="text-xs text-sky-300 hover:underline">
            How to use ↗
          </a>
          <ScenarioPicker scenarios={scenarios} current={scenario} />
          <span className="text-xs text-white/40">Synthetic patient · Zero-PHI</span>
        </div>
      </header>
      <SimulationRoom roomId={room} scenario={scenario} info={scenarios.find((s) => s.id === (scenario ?? "ecpella_shock"))} />
    </main>
  );
}
