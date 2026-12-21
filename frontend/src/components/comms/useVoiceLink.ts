"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { castRoleFor } from "@/lib/telemetry";
import { speechFor } from "@/lib/speech";
import type { AiRole, TimelineEntry } from "@/lib/telemetry";
import { pickVoice } from "@/lib/voices";
import { useSimStore } from "@/store/useSimStore";

/**
 * Voice link for the cockpit's comms bar.
 *
 * - "livekit": the backend signed a LiveKit token (keys configured). The browser joins
 *   `room_{roomId}` with livekit-client; the AI care-team worker (realtime voice model) hears the
 *   team and answers with its own audio. Push-to-talk / open mic switch the published microphone.
 * - "offline": no LiveKit keys. Speech is recognised in the browser (Web Speech API) and sent as
 *   orders to the backend's deterministic AI care team; AI replies are spoken with the browser's
 *   text-to-speech.
 *
 * Typed orders always go to the deterministic agent (POST /api/rooms/{room}/orders).
 */

export type VoiceMode = "connecting" | "offline" | "livekit";
export type Levels = Record<AiRole, number>;

const SPOKEN_KINDS = new Set(["readback", "clarify", "callout", "result", "speech"]);
const ECHO_GUARD_MS = 400;

/* ---------- minimal Web Speech typings (not in lib.dom for all TS versions) ---------- */
interface SpeechRecognitionAlternativeLike {
  transcript: string;
}
interface SpeechRecognitionResultLike {
  isFinal: boolean;
  0: SpeechRecognitionAlternativeLike;
}
interface SpeechRecognitionEventLike {
  resultIndex: number;
  results: ArrayLike<SpeechRecognitionResultLike>;
}
interface SpeechRecognitionLike {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((e: SpeechRecognitionEventLike) => void) | null;
  onend: (() => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}
type RecognitionCtor = new () => SpeechRecognitionLike;

function recognitionCtor(): RecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export async function postOrder(roomId: string, text: string, channel: "text" | "voice"): Promise<void> {
  const actor = useSimStore.getState().me;
  const res = await fetch(`/api/rooms/${encodeURIComponent(roomId)}/orders`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ text, actor, channel }),
  });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail ?? `HTTP ${res.status}`);
}

export interface VoiceLink {
  mode: VoiceMode;
  note: string | null;
  speechSupported: boolean;
  transmitting: boolean;
  openMic: boolean;
  setOpenMic: (on: boolean) => void;
  pttDown: () => void;
  pttUp: () => void;
  interim: string;
  speaking: Record<AiRole, boolean>;
  /** 0..1 speech level per AI persona, read every animation frame by the visualisers. */
  levels: React.RefObject<Levels>;
  ttsOn: boolean;
  setTtsOn: (on: boolean) => void;
  sendTyped: (text: string) => Promise<void>;
}

export function useVoiceLink(roomId: string): VoiceLink {
  const [mode, setMode] = useState<VoiceMode>("connecting");
  const [note, setNote] = useState<string | null>(null);
  const [transmitting, setTransmitting] = useState(false);
  const [openMic, setOpenMicState] = useState(false);
  const [interim, setInterim] = useState("");
  const [speaking, setSpeaking] = useState<Record<AiRole, boolean>>({ ai_perfusionist: false, ai_nurse: false, ai_rt: false });
  const [ttsOn, setTtsOn] = useState(true);
  const [speechSupported, setSpeechSupported] = useState(false);
  const levels = useRef<Levels>({ ai_perfusionist: 0, ai_nurse: 0, ai_rt: 0 });
  // Roster id doubles as the LiveKit identity, so teammates can address each other's audio.
  const memberId = useSimStore((s) => s.myMemberId);

  const recRef = useRef<SpeechRecognitionLike | null>(null);
  const finalsRef = useRef<string[]>([]);
  const pttRef = useRef(false);
  const openMicRef = useRef(false);
  const ttsBusyUntil = useRef(0);
  // LiveKit handles (typed loosely so livekit-client is only loaded in livekit mode)
  const lkRoom = useRef<{ localParticipant: { setMicrophoneEnabled: (on: boolean) => Promise<unknown> }; disconnect: () => Promise<void> } | null>(null);
  const lastAiRole = useRef<AiRole>("ai_nurse");
  const modeRef = useRef(mode);
  const ttsRef = useRef(ttsOn);
  useEffect(() => {
    modeRef.current = mode;
    ttsRef.current = ttsOn;
  }, [mode, ttsOn]);

  /* ------------------------------------------------ connect: LiveKit if configured, else offline */
  useEffect(() => {
    setSpeechSupported(!!recognitionCtor());
    if (!memberId) return;
    let cancelled = false;
    let raf = 0;
    let audioCtx: AudioContext | null = null;
    const attached: HTMLMediaElement[] = [];

    (async () => {
      await Promise.resolve(); // let the saved name/role be restored first
      const me = useSimStore.getState().me;
      let tok: { mode: string; url?: string; token?: string; reason?: string };
      try {
        const res = await fetch("/api/livekit/token", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ room_id: roomId, role: me.role, name: me.name, member_id: memberId }),
        });
        tok = await res.json();
      } catch {
        tok = { mode: "offline", reason: "backend unreachable" };
      }
      if (cancelled) return;
      if (tok.mode !== "livekit" || !tok.url || !tok.token) {
        setMode("offline");
        setNote("Offline voice: browser speech recognition + AI team on the simulator. Add LiveKit keys for realtime AI voices.");
        return;
      }
      try {
        const { Room, RoomEvent, Track } = await import("livekit-client");
        const room = new Room({ adaptiveStream: true, dynacast: true });
        const analysers: AnalyserNode[] = [];
        room.on(RoomEvent.TrackSubscribed, (track) => {
          if (track.kind !== Track.Kind.Audio) return;
          const el = track.attach();
          el.style.display = "none";
          document.body.appendChild(el);
          attached.push(el);
          audioCtx ??= new AudioContext();
          const src = audioCtx.createMediaStreamSource(new MediaStream([track.mediaStreamTrack]));
          const an = audioCtx.createAnalyser();
          an.fftSize = 512;
          src.connect(an);
          analysers.push(an);
        });
        room.on(RoomEvent.ActiveSpeakersChanged, (speakers) => {
          const agentTalking = speakers.some((p) => p.isAgent);
          const role = lastAiRole.current;
          setSpeaking({ ai_perfusionist: agentTalking && role === "ai_perfusionist", ai_nurse: agentTalking && role === "ai_nurse", ai_rt: agentTalking && role === "ai_rt" });
        });
        await room.connect(tok.url, tok.token);
        await room.localParticipant.setMicrophoneEnabled(false);
        if (cancelled) {
          await room.disconnect();
          return;
        }
        lkRoom.current = room;
        setMode("livekit");
        setNote("LiveKit voice: realtime AI Perfusionist / Bedside RN / Respiratory Therapist in this room.");
        const buf = new Float32Array(512);
        const loop = () => {
          let peak = 0;
          for (const an of analysers) {
            an.getFloatTimeDomainData(buf);
            let sum = 0;
            for (const v of buf) sum += v * v;
            peak = Math.max(peak, Math.min(1, Math.sqrt(sum / buf.length) * 4));
          }
          const role = lastAiRole.current;
          levels.current = { ai_perfusionist: role === "ai_perfusionist" ? peak : 0, ai_nurse: role === "ai_nurse" ? peak : 0, ai_rt: role === "ai_rt" ? peak : 0 };
          raf = requestAnimationFrame(loop);
        };
        raf = requestAnimationFrame(loop);
      } catch (err) {
        setMode("offline");
        setNote(`LiveKit unavailable (${(err as Error).message}); using offline voice.`);
      }
    })();

    return () => {
      cancelled = true;
      cancelAnimationFrame(raf);
      attached.forEach((el) => el.remove());
      void lkRoom.current?.disconnect();
      lkRoom.current = null;
      void audioCtx?.close();
    };
  }, [roomId, memberId]);

  /* ------------------------------------------------ LiveKit: who hears my mic (team-only / one person) */
  useEffect(() => {
    if (mode !== "livekit") return;
    const apply = () => {
      const room = lkRoom.current as unknown as {
        localParticipant: { setTrackSubscriptionPermissions: (all: boolean, perms?: { participantIdentity: string; allowAll: boolean }[]) => void };
      } | null;
      if (!room) return;
      const { voiceTarget, voiceTo, members, myMemberId } = useSimStore.getState();
      if (voiceTarget === "everyone") room.localParticipant.setTrackSubscriptionPermissions(true);
      else {
        const ids = voiceTarget === "member" ? [voiceTo ?? ""] : members.map((m) => m.member_id).filter((id) => id !== myMemberId);
        room.localParticipant.setTrackSubscriptionPermissions(false, ids.filter(Boolean).map((participantIdentity) => ({ participantIdentity, allowAll: true })));
      }
    };
    apply();
    return useSimStore.subscribe((s, prev) => {
      if (s.voiceTarget !== prev.voiceTarget || s.voiceTo !== prev.voiceTo || s.members !== prev.members) apply();
    });
  }, [mode]);

  /* ------------------------------------------------ offline speech recognition */
  const sendVoice = useCallback(
    (text: string) => {
      const t = text.trim();
      if (!t) return;
      const { voiceTarget, voiceTo, sendTeam } = useSimStore.getState();
      if (voiceTarget !== "everyone") {
        // Team-only / one teammate: the AI team does not hear it; the line goes on the transcript.
        sendTeam({ type: "voice_line", text: t, target: voiceTarget, to_member: voiceTo });
        return;
      }
      postOrder(roomId, t, "voice").catch((e: Error) => setNote(`Order not delivered: ${e.message}`));
    },
    [roomId],
  );

  const ensureRecognition = useCallback((): SpeechRecognitionLike | null => {
    if (recRef.current) return recRef.current;
    const Ctor = recognitionCtor();
    if (!Ctor) return null;
    const rec = new Ctor();
    rec.continuous = true;
    rec.interimResults = true;
    rec.lang = "en-US";
    rec.onresult = (e) => {
      if (performance.now() < ttsBusyUntil.current) return; // don't transcribe our own TTS
      let live = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) {
          if (openMicRef.current && !pttRef.current) sendVoice(r[0].transcript);
          else finalsRef.current.push(r[0].transcript);
        } else live += r[0].transcript;
      }
      setInterim(live);
    };
    rec.onerror = (e) => {
      if (e.error === "not-allowed") setNote("Microphone blocked: allow it in the browser to talk to the team.");
    };
    rec.onend = () => {
      setInterim("");
      if (pttRef.current || openMicRef.current) {
        try {
          rec.start(); // Chrome ends sessions after silence; keep listening while keyed
        } catch {}
        return;
      }
      const text = finalsRef.current.join(" ");
      finalsRef.current = [];
      sendVoice(text);
    };
    recRef.current = rec;
    return rec;
  }, [sendVoice]);

  const startListening = useCallback(() => {
    if (lkRoom.current) {
      void lkRoom.current.localParticipant.setMicrophoneEnabled(true);
      return;
    }
    const rec = ensureRecognition();
    if (!rec) {
      setNote("This browser has no speech recognition: type orders instead (Chrome or Edge support voice).");
      return;
    }
    try {
      rec.start();
    } catch {}
  }, [ensureRecognition]);

  const stopListening = useCallback(() => {
    if (lkRoom.current) {
      void lkRoom.current.localParticipant.setMicrophoneEnabled(false);
      return;
    }
    recRef.current?.stop();
  }, []);

  const announceTalking = useCallback((on: boolean) => {
    const { voiceTarget, voiceTo, sendTeam } = useSimStore.getState();
    sendTeam({ type: "talking", on, target: voiceTarget, to_member: voiceTo });
  }, []);

  const pttDown = useCallback(() => {
    if (pttRef.current) return;
    pttRef.current = true;
    setTransmitting(true);
    if (!openMicRef.current) announceTalking(true);
    if (!openMicRef.current) startListening();
  }, [startListening, announceTalking]);

  const pttUp = useCallback(() => {
    if (!pttRef.current) return;
    pttRef.current = false;
    setTransmitting(openMicRef.current);
    if (!openMicRef.current) announceTalking(false);
    if (!openMicRef.current) stopListening();
    else if (finalsRef.current.length) {
      sendVoice(finalsRef.current.join(" "));
      finalsRef.current = [];
    }
  }, [stopListening, sendVoice, announceTalking]);

  const setOpenMic = useCallback(
    (on: boolean) => {
      openMicRef.current = on;
      setOpenMicState(on);
      setTransmitting(on || pttRef.current);
      if (!pttRef.current) announceTalking(on);
      if (on) startListening();
      else if (!pttRef.current) stopListening();
    },
    [startListening, stopListening, announceTalking],
  );

  /* ------------------------------------------------ AI replies: track speaker, speak offline */
  useEffect(() => {
    let lastSeq = useSimStore.getState().timeline.at(-1)?.seq ?? 0;
    let raf = 0;
    const speakingRef = { current: { ai_perfusionist: false, ai_nurse: false, ai_rt: false } as Record<AiRole, boolean> };
    const synthLevel = () => {
      // Offline TTS has no audio tap: animate a speech-like envelope while an utterance plays.
      const t = performance.now() / 1000;
      const sp = speakingRef.current;
      levels.current = {
        ai_perfusionist: sp.ai_perfusionist ? 0.35 + 0.35 * Math.abs(Math.sin(t * 7.3) * Math.sin(t * 2.1 + 1)) : 0,
        ai_nurse: sp.ai_nurse ? 0.35 + 0.35 * Math.abs(Math.sin(t * 8.1) * Math.sin(t * 1.7)) : 0,
        ai_rt: sp.ai_rt ? 0.35 + 0.35 * Math.abs(Math.sin(t * 6.4) * Math.sin(t * 2.6 + 0.5)) : 0,
      };
      raf = requestAnimationFrame(synthLevel);
    };

    const speak = (e: TimelineEntry) => {
      const role = e.actor.role as AiRole;
      if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
      const u = new SpeechSynthesisUtterance(speechFor(e));
      // Each teammate speaks in the voice of their gender from the case's cast (same character, same voice).
      const { cast } = useSimStore.getState();
      const key = castRoleFor(e.actor);
      const pick = pickVoice(key && cast ? cast.members[key] : undefined, window.speechSynthesis.getVoices(),
        role === "ai_perfusionist" ? 0 : role === "ai_rt" ? 2 : 1);
      if (pick.voice) u.voice = pick.voice;
      u.pitch = pick.pitch;
      u.rate = pick.rate;
      u.onstart = () => {
        speakingRef.current = { ...speakingRef.current, [role]: true };
        setSpeaking({ ...speakingRef.current });
      };
      u.onend = u.onerror = () => {
        speakingRef.current = { ...speakingRef.current, [role]: false };
        setSpeaking({ ...speakingRef.current });
        ttsBusyUntil.current = performance.now() + ECHO_GUARD_MS;
      };
      ttsBusyUntil.current = performance.now() + 60_000;
      window.speechSynthesis.speak(u);
    };

    const unsub = useSimStore.subscribe((s) => {
      const fresh = s.timeline.filter((e) => e.seq > lastSeq);
      if (!fresh.length) return;
      lastSeq = fresh[fresh.length - 1].seq;
      for (const e of fresh) {
        if (e.actor.kind !== "ai" || !SPOKEN_KINDS.has(e.kind)) continue;
        lastAiRole.current = e.actor.role as AiRole;
        if (modeRef.current === "offline" && ttsRef.current && !s.muted) speak(e);
      }
    });
    if (modeRef.current !== "livekit") raf = requestAnimationFrame(synthLevel);
    return () => {
      unsub();
      cancelAnimationFrame(raf);
      if (typeof window !== "undefined" && "speechSynthesis" in window) window.speechSynthesis.cancel();
    };
  }, [mode]);

  /* ------------------------------------------------ Spacebar push-to-talk */
  useEffect(() => {
    const typing = (t: EventTarget | null) => {
      const el = t as HTMLElement | null;
      return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
    };
    const down = (e: KeyboardEvent) => {
      if (e.code !== "Space" || typing(e.target)) return;
      e.preventDefault();
      if (!e.repeat) pttDown();
    };
    const up = (e: KeyboardEvent) => {
      if (e.code !== "Space" || typing(e.target)) return;
      e.preventDefault();
      pttUp();
    };
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", pttUp);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", pttUp);
    };
  }, [pttDown, pttUp]);

  const sendTyped = useCallback((text: string) => postOrder(roomId, text, "text"), [roomId]);

  return {
    mode,
    note,
    speechSupported,
    transmitting,
    openMic,
    setOpenMic,
    pttDown,
    pttUp,
    interim,
    speaking,
    levels,
    ttsOn,
    setTtsOn,
    sendTyped,
  };
}
