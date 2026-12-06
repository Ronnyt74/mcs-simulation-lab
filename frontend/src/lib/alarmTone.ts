"use client";

import { useEffect, useRef } from "react";

let sharedCtx: AudioContext | null = null;

function ensureAudio(): AudioContext {
  sharedCtx ??= new AudioContext();
  void sharedCtx.resume();
  return sharedCtx;
}

/**
 * Plays an alarm tone while `isActive()` returns a priority, unless `muted`.
 * High priority: triple 960 Hz beep every 2.5 s. Medium/advisory: double 660 Hz beep every 5 s.
 * Browsers only allow audio after a user gesture, so the context starts on the first click.
 */
export function useAlarmTone(isActive: () => "high" | "low" | null, muted: boolean): void {
  const mutedRef = useRef(muted);
  mutedRef.current = muted;
  useEffect(() => {
    const unlock = () => ensureAudio();
    window.addEventListener("pointerdown", unlock);
    let tick = 0;
    const timer = setInterval(() => {
      tick++;
      const level = isActive();
      const ctx = sharedCtx;
      if (mutedRef.current || !level || !ctx || ctx.state !== "running") return;
      if (level === "low" && tick % 2 === 1) return;
      const beeps = level === "high" ? [0, 0.2, 0.4] : [0, 0.25];
      for (const offset of beeps) {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.frequency.value = level === "high" ? 960 : 660;
        gain.gain.value = 0.05;
        osc.connect(gain).connect(ctx.destination);
        osc.start(ctx.currentTime + offset);
        osc.stop(ctx.currentTime + offset + 0.12);
      }
    }, 2500);
    return () => {
      window.removeEventListener("pointerdown", unlock);
      clearInterval(timer);
    };
    // isActive reads from the store imperatively; it must be stable per component.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
}
