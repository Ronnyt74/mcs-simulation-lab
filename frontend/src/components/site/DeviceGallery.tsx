"use client";

import { useEffect, useState } from "react";
import type { DevicePhoto } from "@/lib/devicePhotos";

const ROTATE_MS = 6000;

/**
 * Hero gallery of openly licensed device photographs (credits under each photo, as the licenses
 * require). Rotates every few seconds, pauses on hover or focus, and does not auto-rotate for
 * users who prefer reduced motion.
 */
export default function DeviceGallery({ photos }: { photos: DevicePhoto[] }) {
  const [i, setI] = useState(0);
  const [paused, setPaused] = useState(false);
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    setReduced(window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }, []);
  useEffect(() => {
    if (paused || reduced || photos.length < 2) return;
    const t = setTimeout(() => setI((n) => (n + 1) % photos.length), ROTATE_MS);
    return () => clearTimeout(t);
  }, [i, paused, reduced, photos.length]);
  if (!photos.length) return null;
  const p = photos[i];
  return (
    <figure
      className="relative overflow-hidden rounded-2xl border border-white/10 bg-black/60 shadow-2xl shadow-sky-950/60 ring-1 ring-inset ring-white/5"
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      aria-roledescription="carousel"
      aria-label="Mechanical circulatory support devices"
    >
      <div className="relative aspect-[4/3] w-full bg-[#111418]">
        {photos.map((ph, n) => (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            key={ph.key}
            src={ph.src}
            alt={ph.name}
            aria-hidden={n !== i}
            loading={n === 0 ? "eager" : "lazy"}
            className={`absolute inset-0 h-full w-full transition-opacity duration-700 ${ph.key === "durable-lvad" ? "object-contain" : "object-cover"} ${
              n === i ? "opacity-100" : "opacity-0"
            }`}
          />
        ))}
        <div className="pointer-events-none absolute inset-x-0 bottom-0 h-1/3 bg-gradient-to-t from-black/85 to-transparent" />
        <div className="absolute inset-x-0 bottom-0 px-5 pb-4" aria-live="polite">
          <div className="text-lg font-semibold text-white">{p.name}</div>
          <p className="mt-0.5 max-w-lg text-sm leading-relaxed text-white/75">{p.caption}</p>
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
        <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Choose a device">
          {photos.map((ph, n) => (
            <button
              key={ph.key}
              role="tab"
              aria-selected={n === i}
              onClick={() => setI(n)}
              className={`rounded-full border px-3 py-1 text-xs transition-colors ${
                n === i ? "border-sky-400/70 bg-sky-400/15 text-sky-100" : "border-white/10 text-white/55 hover:border-white/30 hover:text-white"
              }`}
            >
              {ph.name}
            </button>
          ))}
        </div>
      </div>
      <figcaption className="border-t border-white/5 px-4 py-2 text-[11px] text-white/45">
        Photo:{" "}
        <a href={p.pageUrl} target="_blank" rel="noopener" className="underline-offset-2 hover:text-white hover:underline">
          {p.author}
        </a>
        {", "}
        {p.licenseUrl ? (
          <a href={p.licenseUrl} target="_blank" rel="noopener" className="underline-offset-2 hover:text-white hover:underline">
            {p.license}
          </a>
        ) : (
          p.license
        )}
        , via Wikimedia Commons. Shown for illustration only; no endorsement implied.
      </figcaption>
    </figure>
  );
}
