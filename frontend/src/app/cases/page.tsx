import type { Metadata } from "next";
import MainMenu from "@/components/MainMenu";
import SiteFooter from "@/components/site/SiteFooter";
import SiteNav from "@/components/site/SiteNav";
import { loadScenarios } from "@/lib/scenarios";

export const metadata: Metadata = { title: "Cases · MCS Simulation Lab" };

/** Main menu: the case library. */
export default async function CasesPage() {
  const scenarios = await loadScenarios();
  return (
    <>
      <SiteNav current="cases" />
      <main className="mx-auto max-w-6xl px-5 pb-4">
        <MainMenu scenarios={scenarios} />
      </main>
      <SiteFooter />
    </>
  );
}
