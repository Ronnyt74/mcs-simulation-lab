"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { cmeApi, type Certificate } from "@/lib/cme";
import { LogoMark } from "@/components/site/SiteNav";
import { btn, btnGhost, Notice } from "./ui";

/** Printable certificate (browser Print → Save as PDF). Credit wording appears only for accredited claims. */
const PAGE = "@page { size: letter landscape; margin: 0.5in; }";

export default function CmeCertificate({ certificateId }: { certificateId: string }) {
  const [c, setC] = useState<Certificate | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [url, setUrl] = useState("");
  useEffect(() => {
    cmeApi.certificate(certificateId).then(setC).catch((e) => setErr((e as Error).message));
    setUrl(window.location.href);
  }, [certificateId]);

  if (err) return <div className="pt-10"><Notice tone="red">{err}</Notice></div>;
  if (!c) return <p className="pt-10 text-sm text-white/50">Loading certificate…</p>;
  const participation = c.credit_type === "PARTICIPATION";
  return (
    <div className="space-y-4 pt-8">
      <style>{PAGE}</style>
      <div className="flex flex-wrap items-center justify-between gap-2 print:hidden">
        <Link href="/cme" className="text-xs text-sky-300 hover:underline">
          ← Continuing education
        </Link>
        <div className="flex gap-2">
          <button className={btnGhost} onClick={() => navigator.clipboard?.writeText(url)}>
            Copy verification link
          </button>
          <button className={btn} onClick={() => window.print()}>
            Print or save as PDF
          </button>
        </div>
      </div>
      <article className="cme-certificate mx-auto max-w-4xl rounded-2xl border-4 border-double border-sky-300/40 bg-[#0e1217] p-10 text-center print:border-slate-400 print:bg-white print:text-slate-900">
        <div className="flex items-center justify-center gap-2 text-sm font-semibold tracking-tight text-white/80 print:text-slate-700">
          <LogoMark className="h-6 w-6" /> MCS Simulation Lab
        </div>
        <p className="mt-6 text-xs font-semibold uppercase tracking-[0.3em] text-sky-300/80 print:text-slate-500">
          {participation ? "Certificate of participation" : "Certificate of completion"}
        </p>
        <p className="mt-6 text-sm text-white/60 print:text-slate-600">This certifies that</p>
        <h1 className="mt-2 text-4xl font-semibold tracking-tight text-white print:text-slate-900">
          {c.learner_name}
          {c.degree && <span className="text-2xl text-white/60 print:text-slate-600">, {c.degree}</span>}
        </h1>
        <p className="mt-4 text-sm text-white/60 print:text-slate-600">completed the simulation activity</p>
        <h2 className="mx-auto mt-2 max-w-2xl text-2xl font-semibold text-sky-100 print:text-slate-900">{c.activity_title}</h2>
        <p className="mt-1 text-sm text-white/50 print:text-slate-500">
          {c.program_title} · activity {c.activity_id}
        </p>
        <p className="mt-6 text-lg text-white print:text-slate-900">
          {c.credits} {c.credit_label}
        </p>
        <p className="text-sm text-white/60 print:text-slate-600">Completed {c.completed_on}</p>
        {!participation && (
          <div className="mx-auto mt-6 max-w-2xl space-y-2 text-left text-xs leading-relaxed text-white/60 print:text-slate-600">
            {c.provider_name && <p className="font-semibold text-white/80 print:text-slate-800">Provided by {c.provider_name}</p>}
            {c.accreditation_statement && <p>{c.accreditation_statement}</p>}
            {c.credit_statement && <p>{c.credit_statement}</p>}
            {c.moc_boards.length > 0 && <p>Completion reported for Maintenance of Certification: {c.moc_boards.join(", ")}.</p>}
          </div>
        )}
        {participation && (
          <p className="mx-auto mt-6 max-w-2xl text-xs leading-relaxed text-white/50 print:text-slate-500">
            This certificate records hours of participation in a simulation-based education activity. It is not a certificate of AMA PRA
            Category 1 Credit™ or any other accredited credit.
          </p>
        )}
        <p className="mt-8 font-mono text-xs text-white/40 print:text-slate-500">
          Certificate ID {c.certificate_id} · verify at {url.replace(/^https?:\/\//, "")}
        </p>
      </article>
    </div>
  );
}
