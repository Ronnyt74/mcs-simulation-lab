import Link from "next/link";

type Page = "home" | "devices" | "cases" | "guide" | "cme";

const LINKS: { href: string; label: string; page: Page; short?: string }[] = [
  { href: "/", label: "Home", page: "home" },
  { href: "/cases", label: "Cases", page: "cases" },
  { href: "/devices", label: "Devices", page: "devices" },
  { href: "/guide", label: "How to use", short: "Guide", page: "guide" },
  { href: "/cme", label: "CME", page: "cme" },
];

/** Pulse-line logo mark (inline SVG, no external assets). */
export function LogoMark({ className = "h-7 w-7" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden>
      <rect x="1" y="1" width="30" height="30" rx="8" className="fill-sky-500/15 stroke-sky-400/60" strokeWidth="1.5" />
      <path d="M5 17h6l2.5-6 3.5 12 3-9 1.5 3H27" fill="none" className="stroke-emerald-300" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/** Site-wide top navigation: brand, Home / Cases / How to use, and a Start a case call to action. */
export default function SiteNav({ current }: { current?: Page }) {
  return (
    <header className="sticky top-0 z-40 border-b border-white/10 bg-[#0b0d10]/80 backdrop-blur">
      <nav className="mx-auto flex max-w-6xl items-center justify-between gap-2 px-4 py-3 sm:gap-4 sm:px-5" aria-label="Main">
        <Link href="/" className="flex shrink-0 items-center gap-2.5 whitespace-nowrap font-semibold tracking-tight">
          <LogoMark />
          <span>
            <span className="sm:hidden">MCS Lab</span>
            <span className="hidden sm:inline">MCS Simulation Lab</span>
            <span className="ml-2 hidden rounded-full border border-white/15 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider text-white/50 lg:inline">
              Virtual patients
            </span>
          </span>
        </Link>
        <div className="flex items-center gap-1 text-sm">
          {LINKS.map((l) => (
            <Link
              key={l.href}
              href={l.href}
              aria-current={current === l.page ? "page" : undefined}
              className={`whitespace-nowrap rounded-lg px-2 py-1.5 transition-colors sm:px-3 ${l.page === "home" ? "hidden sm:inline-block " : ""}${
                current === l.page ? "bg-white/10 text-white" : "text-white/65 hover:bg-white/5 hover:text-white"
              }`}
            >
              {l.short ? (
                <>
                  <span className="sm:hidden">{l.short}</span>
                  <span className="hidden sm:inline">{l.label}</span>
                </>
              ) : (
                l.label
              )}
            </Link>
          ))}
          <Link
            href="/cases"
            className="ml-2 hidden rounded-lg bg-sky-500 px-3.5 py-1.5 font-semibold text-slate-950 shadow-[0_0_24px_-6px] shadow-sky-400 hover:bg-sky-400 sm:inline-block"
          >
            Start a case
          </Link>
        </div>
      </nav>
    </header>
  );
}
