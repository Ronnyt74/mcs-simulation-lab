/**
 * What an AI teammate's line sounds like when spoken by the browser voice.
 *
 * The timeline keeps the exact closed-loop text ("Norepinephrine from 0.1 to 0.15 mcg/kg/min."); the voice
 * says it the way people at the bedside do: "Okay, norepinephrine from point 1 to point 15 mics per kilo.",
 * "88 over 54", "sats", "wedge". Read-backs get a short, varied acknowledgement in front.
 */
import type { TimelineEntry } from "@/lib/telemetry";

const ACKS = ["Okay,", "Copy,", "", "Got it,", "", "Alright,"];

const RULES: Array<[RegExp, string]> = [
  [/\bmcg\/kg\/min\b/g, "mics per kilo"],
  [/\bmcg\/min\b/g, "mics"],
  [/\bunits\/min\b/g, "units"],
  [/\bunits\/h\b/g, "units an hour"],
  [/\bmg\/h\b/g, "milligrams an hour"],
  [/\bmL\/h\b/g, "mils an hour"],
  [/\bmL\/kg\b/g, "mils per kilo"],
  [/\bL\/min\b/g, "litres"],
  [/(\d)\s?mL\b/g, "$1 mils"],
  [/\s?(mmHg|cmH2O)\b/g, ""],
  [/\bppm\b/g, "parts per million"],
  [/\bFiO2\b/g, "F I O 2"],
  [/\bFdO2\b/g, "F D O 2"],
  [/\bSpO2\b/g, "sats"],
  [/\bSvO2\b/g, "mixed venous"],
  [/\bPaO2\b/g, "P A O 2"],
  [/\bPaCO2\b/g, "P A C O 2"],
  [/\bPCWP\b/g, "wedge"],
  [/\bPEEP\b/g, "peep"],
  [/\bECMO\b/g, "ecmo"],
  [/\bRPM\b/g, "R P M"],
  [/\bMAP\b/g, "map"],
  [/\bP(\d)\b/g, "P $1"],
  [/\b(\d{2,3})\/(\d{2,3})\b/g, "$1 over $2"],
  [/(^|[\s(])0\.(\d+)\b/g, "$1point $2"],
  [/(\d):(\d)\b/g, "$1 to $2"],
  [/\s?→\s?/g, " to "],
  [/;/g, ","],
];

export function speakable(text: string): string {
  let out = text;
  for (const [re, rep] of RULES) out = out.replace(re, rep);
  return out.replace(/\s{2,}/g, " ").trim();
}

/** The words the browser voice says for a timeline entry (intro, a natural acknowledgement, the line). */
export function speechFor(e: Pick<TimelineEntry, "text" | "intro" | "kind" | "seq">): string {
  let line = e.text;
  if (e.kind === "readback") {
    const ack = ACKS[e.seq % ACKS.length];
    if (ack) line = `${ack} ${/^[A-Z][a-z]/.test(line) ? line.charAt(0).toLowerCase() + line.slice(1) : line}`;
  }
  return speakable(e.intro ? `${e.intro} ${line}` : line);
}
