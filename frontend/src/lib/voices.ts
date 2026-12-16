/**
 * Offline text-to-speech voices for the AI teammates.
 *
 * Browsers don't report a voice's gender, so it is read from the voice name (Windows, Edge natural,
 * Chrome Google, macOS / iOS voice names). Each teammate's gender comes from the case's cast; the
 * cast's browser_voice_index spreads same-gender teammates over different voices. If the browser
 * has no voice of that gender, any English voice is used with a lower or higher pitch.
 */
import type { CastMember } from "@/lib/telemetry";

const FEMALE = /\b(female|woman|zira|aria|jenny|michelle|ana|emma|ava|sonia|libby|natasha|clara|molly|hazel|susan|heera|neerja|samantha|karen|moira|tessa|fiona|victoria|allison|zoe|serena|kate|nicky|martha|catherine|veena|google us english)\b/i;
const MALE = /\b(male|man|david|mark|guy|christopher|eric|roger|steffan|andrew|brian|ryan|thomas|william|liam|connor|george|ravi|prabhat|alex|daniel|fred|tom|aaron|arthur|oliver|rishi|gordon|lee|reed|evan|nathan)\b/i;

export function voiceGender(v: SpeechSynthesisVoice): "female" | "male" | null {
  // "Google UK English Female" contains both "female" and "male": test female first.
  if (FEMALE.test(v.name)) return "female";
  if (MALE.test(v.name)) return "male";
  return null;
}

export interface VoicePick {
  voice: SpeechSynthesisVoice | null;
  pitch: number;
  rate: number;
}

export function pickVoice(member: CastMember | undefined, voices: SpeechSynthesisVoice[], fallbackIndex = 0): VoicePick {
  const english = voices.filter((v) => v.lang.toLowerCase().startsWith("en"));
  const pool = english.length ? english : voices;
  if (!member) return { voice: pool.length ? pool[fallbackIndex % pool.length] : null, pitch: 1, rate: 1.05 };
  // Prefer US English, then any English voice of the right gender.
  const same = pool.filter((v) => voiceGender(v) === member.gender);
  const us = same.filter((v) => v.lang.toLowerCase() === "en-us");
  const ordered = [...us, ...same.filter((v) => !us.includes(v))];
  if (ordered.length) return { voice: ordered[member.browser_voice_index % ordered.length], pitch: member.pitch, rate: member.rate };
  // No voice of this gender installed: shift pitch so the teammates still sound different.
  const neutral = pool.length ? pool[member.browser_voice_index % pool.length] : null;
  return { voice: neutral, pitch: member.gender === "male" ? 0.75 * member.pitch : 1.2 * member.pitch, rate: member.rate };
}
