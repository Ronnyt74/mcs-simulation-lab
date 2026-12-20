import type { Metadata } from "next";
import CmeHub from "@/components/cme/CmeHub";
import SiteFooter from "@/components/site/SiteFooter";
import SiteNav from "@/components/site/SiteNav";

export const metadata: Metadata = { title: "Continuing education · MCS Simulation Lab" };

/** Continuing education hub: learner profile, transcript, accreditation and the activity list. */
export default function CmePage() {
  return (
    <>
      <SiteNav current="cme" />
      <main className="mx-auto max-w-6xl px-5 pb-4">
        <CmeHub />
      </main>
      <SiteFooter />
    </>
  );
}
