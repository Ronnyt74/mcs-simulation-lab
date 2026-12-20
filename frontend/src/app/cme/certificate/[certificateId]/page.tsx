import type { Metadata } from "next";
import CmeCertificate from "@/components/cme/CmeCertificate";
import SiteNav from "@/components/site/SiteNav";

export const metadata: Metadata = { title: "Certificate · MCS Simulation Lab" };

/** Printable certificate; the same URL verifies it. */
export default async function CertificatePage({ params }: { params: Promise<{ certificateId: string }> }) {
  const { certificateId } = await params;
  return (
    <>
      <div className="print:hidden">
        <SiteNav current="cme" />
      </div>
      <main className="mx-auto max-w-6xl px-5 pb-10">
        <CmeCertificate certificateId={decodeURIComponent(certificateId)} />
      </main>
    </>
  );
}
