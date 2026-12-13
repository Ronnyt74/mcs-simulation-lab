/**
 * The three kinds of case in the library. Shared by the case library and the How to use guide so the
 * wording stays the same in both places. Kind is derived from the scenario id: preset_* files are
 * quick drills, healthy_baseline is the sandbox, everything else is an evolving scenario.
 */
export type CaseKind = "scenario" | "drill" | "sandbox";

export const CASE_KINDS: { kind: CaseKind; label: string; short: string; blurb: string; bestFor: string }[] = [
  {
    kind: "sandbox",
    label: "Sandbox",
    short: "Stable patient, no scripted problem",
    blurb: "A healthy adult with nothing going wrong. Change any setting and see what the model does.",
    bestFor: "Learning the screen, and trying 'what if' changes before a session.",
  },
  {
    kind: "drill",
    label: "Quick drills",
    short: "Starts mid-crisis",
    blurb:
      "Each drill opens with one specific device emergency already in progress (LV distension on VA-ECMO, Impella suction, Harlequin, IABP timing, HeartMate 3 low flow, Impella RP, temporary BiVAD, oliguric AKI needing CRRT, heart block on epicardial pacing wires, a failing oxygenator and a high PaCO2 on VV-ECMO, a clotting oxygenator and an oxygenator that stops clearing CO2, a clotting surgical LV vent on central VA-ECMO, a percutaneous left atrial-to-femoral artery VAD whose transseptal cannula slips into the right atrium), so you go straight to troubleshooting. Some add a second problem a few minutes in. Fix it and watch the physiology respond.",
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
];

export function caseKind(id: string): CaseKind {
  if (id.startsWith("preset_")) return "drill";
  if (id === "healthy_baseline") return "sandbox";
  return "scenario";
}

/** "Preset 3: Harlequin syndrome" -> { number: 3, title: "Harlequin syndrome" }. */
export function splitDrillTitle(title: string): { number: number | null; title: string } {
  const m = /^Preset\s+(\d+)\s*:\s*(.+)$/.exec(title);
  return m ? { number: Number(m[1]), title: m[2] } : { number: null, title };
}
