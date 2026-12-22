import Link from "next/link";
import { LogoMark } from "@/components/site/SiteNav";

export default function SiteFooter() {
  return (
    <footer className="mt-24 border-t border-white/10">
      <div className="mx-auto flex max-w-6xl flex-col gap-4 px-5 py-8 text-sm text-white/50 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2">
          <LogoMark className="h-5 w-5" />
          <span>MCS Simulation Lab · for education and team training only, not for clinical decisions.</span>
        </div>
        <div className="flex gap-4">
          <Link href="/cases" className="hover:text-white">Cases</Link>
          <Link href="/devices" className="hover:text-white">Device physiology</Link>
          <Link href="/guide" className="hover:text-white">How to use</Link>
          <Link href="/cme" className="hover:text-white">Continuing education</Link>
          <span>Zero-PHI · virtual patients</span>
        </div>
      </div>
    </footer>
  );
}
