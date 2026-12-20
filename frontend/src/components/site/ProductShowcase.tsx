"use client";

import { useEffect, useState } from "react";

/**
 * Hero showcase: real screens captured from the lab itself (public/screens/), shown in a browser
 * frame. Rotates every few seconds, pauses on hover or focus, and does not auto-rotate for users who
 * prefer reduced motion. To refresh a screen, recapture it at 1600x1000 and overwrite the file.
 */
type Screen = { key: string; src: string; tab: string; title: string; caption: string; fit: "cover" | "contain"; url: string };

const SCREENS: Screen[] = [
  {
    key: "cockpit",
    src: "/screens/cockpit.jpg",
    tab: "Cockpit",
    title: "The bedside, live",
    caption: "Monitor, TEE, microaxial pump and the closed-loop order log update together from one hemodynamic model.",
    fit: "cover",
    url: "room/cicu-bed",
  },
  {
    key: "impella",
    src: "/screens/impella.jpg",
    tab: "Microaxial pump",
    title: "Microaxial pump controller",
    caption: "Placement signal and motor current respond to the LV, P-level and position.",
    fit: "contain",
    url: "room/cicu-bed#impella",
  },
  {
    key: "circuit",
    src: "/screens/circuit-map.jpg",
    tab: "ECMO circuit",
    title: "ECMO patient and circuit",
    caption: "Cannulae, tubing and the integrated pump-oxygenator in one connected picture, with pressures, flow and gradient live.",
    fit: "contain",
    url: "room/cicu-bed#ecmo",
  },
  {
    key: "vent",
    src: "/screens/ventilator.jpg",
    tab: "Ventilator",
    title: "Ventilator",
    caption: "Pressure, flow and volume traces with mechanics that feed back into the heart.",
    fit: "contain",
    url: "room/cicu-bed#ventilator",
  },
  {
    key: "labs",
    src: "/screens/labs.jpg",
    tab: "Labs & DO₂",
    title: "Labs and oxygen delivery",
    caption: "Native and pump flow add up to total DO₂, calculated from the gas you just drew.",
    fit: "cover",
    url: "room/cicu-bed#labs",
  },
  {
    key: "debrief",
    src: "/screens/debrief.jpg",
    tab: "Debrief",
    title: "Automatic debrief",
    caption: "Scores, response times and an event timeline built from what the team actually did.",
    fit: "cover",
    url: "debrief/cicu-bed",
  },
];

const ROTATE_MS = 6000;

export default function ProductShowcase() {
  const [i, setI] = useState(0);
  const [paused, setPaused] = useState(false);
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    setReduced(window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }, []);
  useEffect(() => {
    if (paused || reduced) return;
    const t = setTimeout(() => setI((n) => (n + 1) % SCREENS.length), ROTATE_MS);
    return () => clearTimeout(t);
  }, [i, paused, reduced]);
  const s = SCREENS[i];
  return (
    <figure
      className="relative"
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      aria-roledescription="carousel"
      aria-label="Screens from the simulation lab"
    >
      <div className="pointer-events-none absolute -inset-6 -z-10 rounded-[2rem] bg-gradient-to-tr from-sky-500/20 via-cyan-400/10 to-emerald-400/20 blur-2xl" />
      <div className="overflow-hidden rounded-xl border border-white/10 bg-[#0b0d10] shadow-2xl shadow-sky-950/70 ring-1 ring-inset ring-white/5">
        {/* Browser chrome */}
        <div className="flex items-center gap-3 border-b border-white/10 bg-white/[0.03] px-3 py-2">
          <div className="flex gap-1.5" aria-hidden>
            <span className="h-2.5 w-2.5 rounded-full bg-red-400/70" />
            <span className="h-2.5 w-2.5 rounded-full bg-amber-300/70" />
            <span className="h-2.5 w-2.5 rounded-full bg-emerald-400/70" />
          </div>
          <div className="flex-1 truncate rounded-md bg-black/40 px-3 py-1 text-center font-mono text-[11px] text-white/45">
            mcs-sim-lab / {s.url}
          </div>
          <span className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-emerald-300/80">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400 motion-reduce:animate-none" />
            Live
          </span>
        </div>
        <div className="relative aspect-[16/10] w-full">
          {SCREENS.map((sc, n) => (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              key={sc.key}
              src={sc.src}
              alt={`${sc.title}: ${sc.caption}`}
              aria-hidden={n !== i}
              loading={n === 0 ? "eager" : "lazy"}
              className={`absolute inset-0 h-full w-full transition-all duration-700 ${
                sc.fit === "cover" ? "object-cover object-left-top" : "object-contain p-3"
              } ${n === i ? "scale-100 opacity-100" : "scale-[1.02] opacity-0"}`}
            />
          ))}
        </div>
        <div className="border-t border-white/10 px-5 py-3" aria-live="polite">
          <div className="text-base font-semibold text-white">{s.title}</div>
          <p className="mt-0.5 text-sm leading-relaxed text-white/65">{s.caption}</p>
        </div>
      </div>
      <div className="mt-4 flex flex-wrap gap-1.5" role="tablist" aria-label="Choose a screen">
        {SCREENS.map((sc, n) => (
          <button
            key={sc.key}
            role="tab"
            aria-selected={n === i}
            onClick={() => setI(n)}
            className={`rounded-full border px-3 py-1 text-xs transition-colors ${
              n === i ? "border-sky-400/70 bg-sky-400/15 text-sky-100" : "border-white/10 text-white/55 hover:border-white/30 hover:text-white"
            }`}
          >
            {sc.tab}
          </button>
        ))}
      </div>
      <figcaption className="sr-only">Real screens captured from a virtual-patient session in the lab.</figcaption>
    </figure>
  );
}
