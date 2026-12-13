import Link from "next/link";
import type { ReactNode } from "react";
import BedsideMonitor from "@/components/site/hero/BedsideMonitor";
import DeviceOrbit from "@/components/site/hero/DeviceOrbit";

/**
 * Landing hero: devices around the heart (left), the bedside with the team (centre), what the lab
 * gives you (right), and a navy banner with the tagline, a live ECG trace and the calls to action.
 */

const BENEFITS: { title: string; text: string; icon: ReactNode }[] = [
  {
    title: "Team crisis training",
    text: "Attendings, fellows, residents and APPs run the crisis together, with AI teammates at the consoles.",
    icon: (
      <g fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
        <circle cx="12" cy="8" r="3" />
        <circle cx="5" cy="10" r="2.2" />
        <circle cx="19" cy="10" r="2.2" />
        <path d="M6.5 19c0-3 2.5-5.5 5.5-5.5s5.5 2.5 5.5 5.5M1.5 18c0-2.2 1.6-4 3.5-4M22.5 18c0-2.2-1.6-4-3.5-4" />
      </g>
    ),
  },
  {
    title: "Closed-loop physiology",
    text: "Every pressure, flow and alarm comes from a live model coupled to the devices.",
    icon: (
      <g fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M20 12a8 8 0 0 1-13.7 5.6M4 12a8 8 0 0 1 13.7-5.6" />
        <path d="M18 2.5v4h-4M6 21.5v-4h4" />
        <path d="M8 12h2l1-2.5 2 5 1-2.5h2" />
      </g>
    ),
  },
  {
    title: "Multiplayer rooms",
    text: "Up to 8 people per room. AI team members answer spoken orders for any empty role.",
    icon: (
      <g fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <rect x="3" y="4" width="18" height="12" rx="2" />
        <path d="M8 20h8M12 16v4" />
        <path d="M7 11h2l1.2-3 2 6 1.3-3H17" />
      </g>
    ),
  },
  {
    title: "Debrief that teaches",
    text: "Timeline, critical actions and coaching tied to published guidance after every drill.",
    icon: (
      <g fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M12 2.5 4 5.5v6c0 5 3.4 8.6 8 10 4.6-1.4 8-5 8-10v-6Z" />
        <path d="m8.5 12 2.5 2.5 4.5-5" />
      </g>
    ),
  },
];

const TEAM = ["Attending", "Fellow", "Resident", "APP"];

/** One ECG beat (PQRST) 120 units wide; repeated across the banner. */
const BEAT = "h22 q4 -5 8 0 h6 l3 4 l5 -34 l5 42 l4 -12 h12 q8 -10 16 0 h35";

export default function HeroMcs({ scenarioCount }: { scenarioCount: number }) {
  const ecgPath = `M0 40 ${Array.from({ length: 10 }, () => BEAT).join(" ")}`;
  return (
    <section className="mx-auto max-w-[1320px] px-3 pt-6 sm:px-5 lg:pt-8">
      <div className="relative overflow-hidden rounded-[28px] bg-[linear-gradient(120deg,#f4f8fd_0%,#e6eff9_45%,#d9e7f6_100%)] text-[#0b2a55] shadow-[0_40px_80px_-40px_rgba(56,189,248,0.35)] ring-1 ring-white/20 max-lg:flex max-lg:flex-col">
        {/* Soft light blooms */}
        <div aria-hidden className="pointer-events-none absolute -left-24 -top-24 max-lg:hidden h-96 w-96 rounded-full bg-white/80 blur-3xl" />
        <div aria-hidden className="pointer-events-none absolute right-[22%] top-10 max-lg:hidden h-80 w-80 rounded-full bg-sky-200/60 blur-3xl" />

        <div className="relative px-5 pt-7 max-lg:order-first max-lg:pb-5 sm:px-8 lg:pt-8">
          <h1 className="max-w-[1100px] text-[28px] font-semibold leading-[1.12] tracking-tight text-[#0b2a55] sm:text-4xl lg:text-[40px]">
            Train your CICU team on mechanical circulatory support,{" "}
            <span className="bg-gradient-to-r from-[#1d5fb8] to-[#0f8f8a] bg-clip-text text-transparent">before it happens at the bedside.</span>
          </h1>
        </div>

        <div className="relative grid items-center gap-8 px-5 pb-8 pt-4 sm:px-8 lg:grid-cols-[1.12fr_0.9fr_0.86fr] lg:gap-6 lg:pb-10">
          {/* Left: devices around the heart */}
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-[#2f6fb8]">Every device. One patient.</p>
            <div className="mx-auto mt-2 max-w-[520px]">
              <DeviceOrbit />
            </div>
          </div>

          {/* Centre: the bedside and the team */}
          <div className="flex flex-col items-center">
            <p className="mb-4 text-center text-[11px] font-semibold uppercase tracking-[0.22em] text-[#2f6fb8]">At the bedside, live</p>
            <div className="w-full max-w-[400px]">
              <BedsideMonitor />
            </div>
            <ul className="mt-6 flex max-w-[400px] flex-wrap justify-center gap-2" aria-label="Team roles in a room">
              {TEAM.map((r) => (
                <li key={r} className="flex items-center gap-1.5 rounded-full bg-white/85 px-3 py-1 text-xs font-medium text-[#123f7a] shadow-sm ring-1 ring-[#b9d3ee]">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                  {r}
                </li>
              ))}
              <li className="flex items-center gap-1.5 rounded-full border border-dashed border-[#7fa9d6] px-3 py-1 text-xs font-medium text-[#2f6fb8]">
                <span className="h-1.5 w-1.5 rounded-full bg-sky-500" />
                AI teammates
              </li>
            </ul>
          </div>

          {/* Right: benefits */}
          <ul className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-1">
            {BENEFITS.map((b) => (
              <li key={b.title} className="flex gap-4 rounded-2xl bg-white/60 p-4 shadow-[0_8px_24px_-16px_rgba(11,42,85,0.45)] ring-1 ring-white backdrop-blur-sm">
                <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-gradient-to-b from-white to-[#dce9f7] text-[#123f7a] shadow-[inset_0_0_0_1.5px_#a9c9ea,0_4px_10px_-4px_rgba(11,42,85,0.4)]">
                  <svg viewBox="0 0 24 24" className="h-6 w-6" aria-hidden>
                    {b.icon}
                  </svg>
                </span>
                <div>
                  <h3 className="text-[13px] font-bold uppercase leading-tight tracking-wide text-[#0b2a55]">{b.title}</h3>
                  <p className="mt-1 text-[13px] leading-snug text-[#3e5674]">{b.text}</p>
                </div>
              </li>
            ))}
          </ul>
        </div>

        {/* Navy banner */}
        <div className="relative z-10 overflow-hidden max-lg:order-first bg-[linear-gradient(100deg,#0a2350_0%,#0d3170_55%,#11408c_100%)] text-white">
          <svg aria-hidden viewBox="0 0 1200 80" preserveAspectRatio="none" className="pointer-events-none absolute inset-y-0 left-[47%] h-full w-[22%] opacity-90 max-lg:left-0 max-lg:w-full max-lg:opacity-25">
            <defs>
              <linearGradient id="ecgFade" x1="0" x2="1">
                <stop offset="0" stopColor="#7cc4ff" stopOpacity="0" />
                <stop offset="0.25" stopColor="#7cc4ff" stopOpacity="0.55" />
                <stop offset="0.85" stopColor="#7cc4ff" stopOpacity="0.55" />
                <stop offset="1" stopColor="#7cc4ff" stopOpacity="0" />
              </linearGradient>
            </defs>
            <path d={ecgPath} fill="none" stroke="url(#ecgFade)" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
            <path d={ecgPath} pathLength={1000} fill="none" stroke="#e6f4ff" strokeWidth="2.5" strokeLinecap="round" vectorEffect="non-scaling-stroke" className="hero-ecg-pen" />
          </svg>
          <div className="relative flex flex-col gap-5 px-6 py-6 sm:px-8 lg:flex-row lg:items-center lg:justify-between">
            <div className="flex items-center gap-5">
              <svg viewBox="0 0 40 40" className="hidden h-11 w-11 shrink-0 sm:block" aria-hidden>
                <path d="M20 34S5 25 5 14.5A7.5 7.5 0 0 1 20 10a7.5 7.5 0 0 1 15 4.5C35 25 20 34 20 34Z" fill="none" stroke="#7cc4ff" strokeWidth="2" />
                <path d="M9 20h6l2-4 3 8 2-4h9" fill="none" stroke="#e6f4ff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
              <div>
                <p className="text-2xl leading-tight sm:text-[28px]">
                  <span className="font-light">Real physiology.</span> <span className="font-bold">Ready teams.</span>
                </p>
                <p className="mt-1 max-w-xl text-sm text-white/70">
                  Multiplayer MCS crisis simulation · {scenarioCount || "40+"} cases, Foundations to Masterclass.
                </p>
              </div>
            </div>
            <div className="flex shrink-0 flex-wrap gap-3">
              <Link href="/cases" className="rounded-xl bg-white px-5 py-2.5 font-semibold text-[#0b2a55] shadow-[0_8px_30px_-8px_rgba(124,196,255,0.8)] hover:bg-sky-50">
                Browse cases →
              </Link>
              <Link href="/guide" className="rounded-xl border border-white/35 px-5 py-2.5 font-semibold text-white hover:bg-white/10">
                How to use the lab
              </Link>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
