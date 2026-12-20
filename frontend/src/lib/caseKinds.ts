/**
 * How the case library is organised. Shared by the case library, the room's scenario picker and the
 * How to use guide so the wording stays the same everywhere.
 *
 * - Level (who the case is for) is the main grouping. Tags come from the backend
 *   (app/engine/case_catalog.py) on every catalogue entry.
 * - Format (how the case starts) is a secondary filter: quick drill, evolving scenario or sandbox.
 */
export type CaseKind = "scenario" | "drill" | "sandbox";
export type CaseLevel = "start" | "foundations" | "advanced" | "team_crisis" | "masterclass";

export const CASE_LEVELS: {
  level: CaseLevel;
  label: string;
  audience: string;
  blurb: string;
  /** Tailwind classes for the level's pill and accent. */
  pill: string;
  accent: string;
}[] = [
  {
    level: "start",
    label: "Start here",
    audience: "Everyone, first session",
    blurb: "A stable patient with nothing going wrong. Learn the monitor and consoles and try 'what if' changes.",
    pill: "border-white/25 bg-white/10 text-white/80",
    accent: "border-white/20",
  },
  {
    level: "foundations",
    label: "Foundations",
    audience: "Residents, APPs and junior fellows",
    blurb:
      "One device and one problem with a classic presentation. Learn what the console is telling you, recognise the alarm and fix it.",
    pill: "border-emerald-400/50 bg-emerald-950/60 text-emerald-200",
    accent: "border-emerald-400/40",
  },
  {
    level: "advanced",
    label: "Advanced",
    audience: "Senior fellows",
    blurb:
      "Less common devices, two problems at once, or a diagnosis that needs circuit numbers and oxygen math. Most have a trap that looks like the right answer.",
    pill: "border-sky-400/50 bg-sky-950/60 text-sky-200",
    accent: "border-sky-400/40",
  },
  {
    level: "team_crisis",
    label: "Team crisis",
    audience: "The whole CICU team, led by a fellow or attending",
    blurb:
      "Evolving cases built for a team. The patient deteriorates on a timeline, so noticing, escalating and closed-loop communication matter as much as the fix. Scored in the debrief.",
    pill: "border-amber-400/50 bg-amber-950/60 text-amber-200",
    accent: "border-amber-400/40",
  },
  {
    level: "masterclass",
    label: "Masterclass",
    audience: "Attendings and senior fellows",
    blurb:
      "Device strategy. The right support is often not in place yet: choose it, place it, titrate it and defend the choice against the alternatives, stage by stage.",
    pill: "border-violet-400/50 bg-violet-950/60 text-violet-200",
    accent: "border-violet-400/40",
  },
];

export function levelInfo(level: CaseLevel | undefined | null) {
  return CASE_LEVELS.find((l) => l.level === level) ?? CASE_LEVELS[2];
}

/** Device families for the library filter, in display order (same as the backend). */
export const DEVICE_FAMILIES = ["VA-ECMO", "VV-ECMO", "Microaxial pump", "IABP", "Durable LVAD", "Temporary VAD / BiVAD", "LA-FA VAD"];

export const CASE_KINDS: { kind: CaseKind; label: string; short: string; blurb: string; bestFor: string }[] = [
  {
    kind: "drill",
    label: "Quick drills",
    short: "Starts mid-crisis",
    blurb:
      "Each drill opens with one specific device emergency already in progress, so you go straight to troubleshooting. Some add a second problem a few minutes in. Fix it and watch the physiology respond.",
    bestFor: "Warm-ups, device skills, repeat practice and demos. About 5 to 10 minutes each.",
  },
  {
    kind: "scenario",
    label: "Evolving scenarios",
    short: "Starts before things go wrong",
    blurb:
      "The patient starts on support and looks manageable, then changes over time on a scripted timeline: deterioration, a new complication, a handoff or a call from the team. Recognising the problem is part of the test, so your team has to notice, diagnose and escalate before it fixes anything.",
    bestFor: "Full team training with a structured debrief. Allow 15 to 30 minutes plus the debrief.",
  },
  {
    kind: "sandbox",
    label: "Sandbox",
    short: "Stable patient, no scripted problem",
    blurb: "A healthy adult with nothing going wrong. Change any setting and see what the model does.",
    bestFor: "Learning the screen, and trying 'what if' changes before a session.",
  },
];

export function caseKind(id: string): CaseKind {
  if (id.startsWith("preset_")) return "drill";
  if (id === "healthy_baseline") return "sandbox";
  return "scenario";
}

/**
 * "Preset 3: Harlequin syndrome" -> { series: "Drill", number: 3, title: "Harlequin syndrome" };
 * "Masterclass 4: massive PE" -> { series: "Masterclass", number: 4, ... }.
 */
export function splitDrillTitle(title: string): { series: string | null; number: number | null; title: string } {
  const m = /^(Preset|Masterclass)\s+(\d+)\s*:\s*(.+)$/.exec(title);
  if (!m) return { series: null, number: null, title };
  const t = m[3].charAt(0).toUpperCase() + m[3].slice(1);
  return { series: m[1] === "Preset" ? "Drill" : "Masterclass", number: Number(m[2]), title: t };
}
