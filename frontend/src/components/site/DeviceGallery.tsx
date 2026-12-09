"use client";

import { useEffect, useState, type ComponentType } from "react";
import { DurableLvadArt, EcmoArt, IabpArt, ImpellaArt, TemporaryVadArt } from "@/components/site/DeviceArt";

const SLIDES: { key: string; name: string; caption: string; Art: ComponentType }[] = [
  { key: "ecmo", name: "VA & VV-ECMO", caption: "Drainage, centrifugal pump, membrane oxygenator and return. Flow, sweep and FdO2 change the whole patient.", Art: EcmoArt },
  { key: "impella", name: "Impella", caption: "Microaxial pump across the aortic valve: inlet in the LV, outlet in the aorta. P-levels, placement and suction.", Art: ImpellaArt },
  { key: "iabp", name: "Intra-aortic balloon pump", caption: "Inflates in diastole and deflates before systole. Get the timing right on the arterial waveform.", Art: IabpArt },
  { key: "tvad", name: "Temporary VAD", caption: "Extracorporeal centrifugal pump as an LVAD, RVAD or BiVAD. Watch the inlet pressure and inflow chatter.", Art: TemporaryVadArt },
  { key: "lvad", name: "Durable LVAD", caption: "Centrifugal pump at the LV apex with an outflow graft and driveline. Speed, flow, PI and power.", Art: DurableLvadArt },
];

const ROTATE_MS = 6000;

/**
 * Hero gallery of original device illustrations. Rotates every few seconds, pauses on hover or focus,
 * and never auto-rotates for users who prefer reduced motion.
 */
export default function DeviceGallery() {
  const [i, setI] = useState(0);
  const [paused, setPaused] = useState(false);
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    setReduced(window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }, []);
  useEffect(() => {
    if (paused || reduced) return;
    const t = setTimeout(() => setI((n) => (n + 1) % SLIDES.length), ROTATE_MS);
    return () => clearTimeout(t);
  }, [i, paused, reduced]);
  const s = SLIDES[i];
  return (
    <figure
      className="relative rounded-2xl border border-white/10 bg-gradient-to-b from-slate-900/90 to-black/70 p-4 shadow-2xl shadow-sky-950/60 ring-1 ring-inset ring-white/5"
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      aria-roledescription="carousel"
      aria-label="Mechanical circulatory support devices"
    >
      <div className="relative aspect-[4/3] w-full">
        {SLIDES.map(({ key, Art }, n) => (
          <div
            key={key}
            aria-hidden={n !== i}
            className={`absolute inset-0 transition-opacity duration-700 ${n === i ? "opacity-100" : "pointer-events-none opacity-0"}`}
          >
            <Art />
          </div>
        ))}
      </div>
      <figcaption className="mt-2 min-h-[4.5rem] px-1" aria-live="polite">
        <div className="font-semibold text-white">{s.name}</div>
        <p className="mt-0.5 text-sm leading-relaxed text-white/60">{s.caption}</p>
      </figcaption>
      <div className="mt-3 flex flex-wrap gap-1.5" role="tablist" aria-label="Choose a device">
        {SLIDES.map((sl, n) => (
          <button
            key={sl.key}
            role="tab"
            aria-selected={n === i}
            onClick={() => setI(n)}
            className={`rounded-full border px-3 py-1 text-xs transition-colors ${
              n === i ? "border-sky-400/70 bg-sky-400/15 text-sky-100" : "border-white/10 text-white/55 hover:border-white/30 hover:text-white"
            }`}
          >
            {sl.name}
          </button>
        ))}
      </div>
      <p className="mt-3 text-[10px] uppercase tracking-wider text-white/30">Schematic illustrations · not to scale · no specific product shown</p>
    </figure>
  );
}
