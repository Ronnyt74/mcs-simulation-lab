import type { Metadata } from "next";
import CmeAdmin from "@/components/cme/CmeAdmin";
import SiteFooter from "@/components/site/SiteFooter";
import SiteNav from "@/components/site/SiteNav";

export const metadata: Metadata = { title: "CME coordinator · MCS Simulation Lab" };

export default function CmeAdminPage() {
  return (
    <>
      <SiteNav current="cme" />
      <main className="mx-auto max-w-6xl px-5 pb-4">
        <CmeAdmin />
      </main>
      <SiteFooter />
    </>
  );
}
