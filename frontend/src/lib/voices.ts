/**
 * Offline text-to-speech voices for the AI teammates.
 *
 * Browsers don't report a voice's gender, so it is read from the voice name (Windows, Edge natural,
 * Chrome Google, macOS / iOS voice names). Each teammate's gender comes from the case's cast; the
 * cast's browser_voice_index spreads same-gender teammates over different voices. If the browser
 * has no voice of that gender, any English voice is used with a lower or higher pitch.
 */
import type { CastMember } from "@/lib/telemetry";

const FEMALE = /\b(female|woman|zira|aria|jenny|ava|emma|nancy|sara|jane|amber|ashley|cora|elizabeth|monica|libby|maisie|michelle|emma|ava|sonia|libby|natasha|clara|molly|hazel|susan|heera|neerja|samantha|karen|moira|tessa|fiona|victoria|allison|zoe|serena|kate|nicky|martha|catherine|veena|google us english)\b/i;
const MALE = /\b(male|man|david|mark|guy|christopher|andrew|brian|davis|jason|tony|roger|steffan|ryan|eric|roger|steffan|andrew|brian|ryan|thomas|william|liam|connor|george|ravi|prabhat|alex|daniel|fred|tom|aaron|arthur|oliver|rishi|gordon|lee|reed|evan|nathan)\b/i;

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

/** Neural "Natural" / online voices sound like people; old desktop voices sound like robots. */
export function voiceQuality(v: SpeechSynthesisVoice): number {
  const n = v.name.toLowerCase();
  let q = 0;
  if (/natural|neural|online/.test(n)) q += 4; // Edge / Windows 11 neural voices
  if (/premium|enhanced|siri/.test(n)) q += 3; // macOS / iOS downloaded voices
  if (/google/.test(n)) q += 2; // Chrome's network voices
  if (/desktop|espeak|compact/.test(n)) q -= 2;
  if (v.lang.toLowerCase() === "en-us") q += 1;
  return q;
}

export function pickVoice(member: CastMember | undefined, voices: SpeechSynthesisVoice[], fallbackIndex = 0): VoicePick {
  const english = voices.filter((v) => v.lang.toLowerCase().startsWith("en") && !/\bana\b/i.test(v.name)); // "Ana" is a child voice
  const pool = (english.length ? english : voices).slice().sort((a, b) => voiceQuality(b) - voiceQuality(a));
  if (!member) return { voice: pool.length ? pool[fallbackIndex % pool.length] : null, pitch: 1, rate: 1.0 };
  // The best-sounding voices of the right gender first; same-gender teammates spread over the top tier.
  const same = pool.filter((v) => voiceGender(v) === member.gender);
  if (same.length) {
    const best = voiceQuality(same[0]);
    const top = same.filter((v) => voiceQuality(v) >= best - 1);
    const voice = top[member.browser_voice_index % top.length];
    // Pitch shifts make neural voices sound synthetic: keep them natural, vary only the pace a little.
    const natural = voiceQuality(voice) >= 3;
    return { voice, pitch: natural ? 1 : member.pitch, rate: natural ? Math.min(1.05, Math.max(0.97, member.rate)) : member.rate };
  }
  // No voice of this gender installed: shift pitch so the teammates still sound different.
  const neutral = pool.length ? pool[member.browser_voice_index % pool.length] : null;
  return { voice: neutral, pitch: member.gender === "male" ? 0.75 * member.pitch : 1.2 * member.pitch, rate: member.rate };
}
