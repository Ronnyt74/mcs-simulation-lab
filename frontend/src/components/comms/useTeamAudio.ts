"use client";

import { useEffect, useRef, useState } from "react";
import type { RtcData } from "@/lib/telemetry";
import { useSimStore } from "@/store/useSimStore";

/**
 * Person-to-person team voice without LiveKit: a small WebRTC audio mesh (up to 7 peers), signalled
 * over the room WebSocket. Audio goes browser to browser; the backend only relays offer / answer /
 * ICE messages. The microphone is opened on the first push-to-talk and sent only while
 * transmitting, and only to the people the talk target covers (everyone, or one teammate).
 *
 * The member with the smaller id makes the offer, so two browsers never offer to each other at once.
 */

const ICE: RTCConfiguration = { iceServers: [{ urls: "stun:stun.l.google.com:19302" }] };

interface Peer {
  pc: RTCPeerConnection;
  sender: RTCRtpSender | null;
  audio: HTMLAudioElement;
  pendingIce: RTCIceCandidateInit[];
}

export interface TeamAudio {
  /** Number of teammates with a live audio connection. */
  connected: number;
  micError: string | null;
}

export function useTeamAudio(enabled: boolean, transmitting: boolean): TeamAudio {
  const myId = useSimStore((s) => s.myMemberId);
  const members = useSimStore((s) => s.members);
  const target = useSimStore((s) => s.voiceTarget);
  const to = useSimStore((s) => s.voiceTo);
  const peers = useRef(new Map<string, Peer>());
  const mic = useRef<MediaStream | null>(null);
  const [connected, setConnected] = useState(0);
  const [micError, setMicError] = useState<string | null>(null);

  const countConnected = () =>
    setConnected([...peers.current.values()].filter((p) => p.pc.connectionState === "connected").length);

  // -------------------------------------------------- peer lifecycle + signalling
  useEffect(() => {
    if (!enabled || !myId || typeof RTCPeerConnection === "undefined") return;
    const map = peers.current;
    const send = (toMember: string, data: RtcData) => useSimStore.getState().sendTeam({ type: "rtc", to_member: toMember, data });

    const close = (id: string) => {
      const p = map.get(id);
      if (!p) return;
      p.pc.close();
      p.audio.remove();
      map.delete(id);
      countConnected();
    };

    const create = (id: string, offerer: boolean): Peer => {
      const pc = new RTCPeerConnection(ICE);
      const audio = document.createElement("audio");
      audio.autoplay = true;
      audio.style.display = "none";
      document.body.appendChild(audio);
      const peer: Peer = { pc, sender: null, audio, pendingIce: [] };
      pc.onicecandidate = (e) => e.candidate && send(id, { candidate: e.candidate.toJSON() });
      pc.ontrack = (e) => {
        audio.srcObject = e.streams[0] ?? new MediaStream([e.track]);
        void audio.play().catch(() => {});
      };
      pc.onconnectionstatechange = () => {
        countConnected();
        if (pc.connectionState === "failed") close(id);
      };
      if (offerer) {
        const tr = pc.addTransceiver("audio", { direction: "sendrecv" });
        peer.sender = tr.sender;
        void (async () => {
          await pc.setLocalDescription(await pc.createOffer());
          if (pc.localDescription) send(id, { sdp: pc.localDescription.toJSON() });
        })();
      }
      map.set(id, peer);
      return peer;
    };

    const onSignal = async (from: string, data: RtcData) => {
      if (data.bye) return close(from);
      if (data.ready) {
        // The teammate's audio came up after our offer went out: offer again.
        if (myId < from) {
          close(from);
          create(from, true);
        }
        return;
      }
      let peer = map.get(from);
      if (data.sdp) {
        if (data.sdp.type === "offer") {
          if (peer && peer.pc.signalingState !== "stable") close(from);
          peer = map.get(from) ?? create(from, false);
          await peer.pc.setRemoteDescription(data.sdp);
          const tr = peer.pc.getTransceivers()[0];
          if (tr) {
            tr.direction = "sendrecv";
            peer.sender = tr.sender;
          }
          await peer.pc.setLocalDescription(await peer.pc.createAnswer());
          if (peer.pc.localDescription) send(from, { sdp: peer.pc.localDescription.toJSON() });
        } else if (peer) {
          await peer.pc.setRemoteDescription(data.sdp);
        }
        if (peer) {
          for (const c of peer.pendingIce.splice(0)) await peer.pc.addIceCandidate(c).catch(() => {});
        }
        applyMic();
      } else if (data.candidate && peer) {
        if (peer.pc.remoteDescription) await peer.pc.addIceCandidate(data.candidate).catch(() => {});
        else peer.pendingIce.push(data.candidate);
      }
    };
    useSimStore.getState().setRtcListener((from, data) => void onSignal(from, data).catch(() => {}));

    const sync = (list: typeof members) => {
      const others = new Set(list.map((m) => m.member_id).filter((id) => id !== myId));
      for (const id of [...map.keys()]) if (!others.has(id)) close(id);
      for (const id of [...announced]) if (!others.has(id)) announced.delete(id);
      for (const id of others) {
        if (map.has(id) || announced.has(id)) continue;
        announced.add(id);
        if (myId < id) create(id, true);
        else send(id, { ready: true }); // ask the offerer to (re)send its offer now that we listen
      }
    };
    const announced = new Set<string>();
    sync(useSimStore.getState().members);
    const unsub = useSimStore.subscribe((s, prev) => {
      if (s.members !== prev.members) sync(s.members);
    });
    return () => {
      unsub();
      useSimStore.getState().setRtcListener(null);
      for (const id of [...map.keys()]) {
        send(id, { bye: true });
        close(id);
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, myId]);

  // -------------------------------------------------- microphone gating
  const applyMic = () => {
    const track = mic.current?.getAudioTracks()[0] ?? null;
    const { voiceTarget, voiceTo } = useSimStore.getState();
    for (const [id, p] of peers.current) {
      const hears = transmittingRef.current && (voiceTarget !== "member" || voiceTo === id);
      if (p.sender) void p.sender.replaceTrack(hears ? track : null).catch(() => {});
    }
  };
  const transmittingRef = useRef(transmitting);
  useEffect(() => {
    transmittingRef.current = transmitting;
    if (!enabled) return;
    if (transmitting && !mic.current && peers.current.size > 0) {
      navigator.mediaDevices
        ?.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
        .then((stream) => {
          mic.current = stream;
          setMicError(null);
          applyMic();
        })
        .catch(() => setMicError("Microphone blocked: allow it in the browser to talk to your team."));
    }
    applyMic();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, transmitting, target, to, members.length]);

  useEffect(
    () => () => {
      mic.current?.getTracks().forEach((t) => t.stop());
      mic.current = null;
    },
    [],
  );

  return { connected, micError };
}
