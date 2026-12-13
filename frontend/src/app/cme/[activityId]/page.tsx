import type { Metadata } from "next";
import CmeActivity from "@/components/cme/CmeActivity";
import SiteFooter from "@/components/site/SiteFooter";
import SiteNav from "@/components/site/SiteNav";

export const metadata: Metadata = { title: "CME activity · MCS Simulation Lab" };

/** One case as a CME activity: front matter, pre-test, case, post-test, evaluation, credit. */
export default async function CmeActivityPage({ params }: { params: Promise<{ activityId: string }> }) {
  const { activityId } = await params;
  return (
    <>
      <SiteNav current="cme" />
      <main className="mx-auto max-w-6xl px-5 pb-4">
        <CmeActivity activityId={decodeURIComponent(activityId)} />
      </main>
      <SiteFooter />
    </>
  );
}
