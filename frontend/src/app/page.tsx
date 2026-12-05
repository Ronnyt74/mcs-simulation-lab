import SimulationRoom from "@/components/SimulationRoom";

export default async function Home({
  searchParams,
}: {
  searchParams: Promise<{ room?: string; scenario?: string }>;
}) {
  const { room = "demo", scenario } = await searchParams;
  return (
    <main className="mx-auto max-w-[1600px] p-4">
      <header className="mb-3 flex items-baseline justify-between">
        <h1 className="text-lg font-semibold">MCS Simulation Lab · room {room}</h1>
        <span className="text-xs text-white/40">Synthetic patient · Zero-PHI</span>
      </header>
      <SimulationRoom roomId={room} scenario={scenario} />
    </main>
  );
}
