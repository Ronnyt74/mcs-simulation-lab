"use client";

import { create } from "zustand";
import type { AbgSite, Alarm, BloodGas, Command, Drug, ImpellaPosition, TelemetryFrame } from "@/lib/telemetry";

/** Discrete readouts only. Waveform samples live in `waveforms` (src/lib/waveformBuffer.ts). */
export type Readouts = Omit<TelemetryFrame, "waveforms">;

export type ConnectionStatus = "connecting" | "open" | "closed";

export interface CommandReply {
  ok: boolean;
  text: string;
  at: number;
}

interface SimState {
  status: ConnectionStatus;
  roomId: string | null;
  scenarioTitle: string | null;
  readouts: Readouts | null;
  replies: Record<string, CommandReply>;
  lastReply: CommandReply | null;
  muted: boolean;
  /** Blood gases drawn in this room, newest first. */
  bloodGases: BloodGas[];
  /** Installed by useTelemetrySocket; returns the request id, or null if not connected. */
  sender: ((cmd: Command) => string | null) | null;

  // dispatchers
  send: (cmd: Command) => string | null;
  giveBolus: (ml?: number) => string | null;
  setInfusion: (drug: Drug, rate: number) => string | null;
  setEcmo: (changes: { rpm?: number; sweep_lpm?: number; fio2?: number }) => string | null;
  setEcmoClamp: (clamped: boolean) => string | null;
  setImpellaPLevel: (pLevel: number) => string | null;
  setImpellaPosition: (position: ImpellaPosition) => string | null;
  insertImpella: (model: "CP" | "5.5", pLevel?: number) => string | null;
  impellaPurge: (action: "flush" | "replace_cassette") => string | null;
  setPurgeDextrose: (percent: 5 | 10 | 20) => string | null;
  setIabp: (changes: { pumping?: boolean; ratio?: 1 | 2 | 3; inflate_offset_ms?: number; deflate_offset_ms?: number }) => string | null;
  setHeartMate3: (changes: { speed_rpm?: number; low_speed_limit_rpm?: number; artificial_pulse?: boolean }) => string | null;
  removeDevice: (device: "iabp" | "impella") => string | null;
  drawAbg: (site: AbgSite) => string | null;
  setVentilator: (changes: { ventilator_fio2?: number; peep?: number }) => string | null;
  setVav: (fraction: number) => string | null;
  toggleMute: () => void;

  // used by the socket hook
  _setStatus: (s: ConnectionStatus) => void;
  _setWelcome: (roomId: string, title: string) => void;
  _setReadouts: (r: Readouts) => void;
  _setReply: (requestId: string | null, reply: CommandReply) => void;
  _setSender: (fn: SimState["sender"]) => void;
  _addBloodGas: (g: BloodGas) => void;
  _clearRoomData: () => void;
}

export const useSimStore = create<SimState>()((set, get) => ({
  status: "connecting",
  roomId: null,
  scenarioTitle: null,
  readouts: null,
  replies: {},
  lastReply: null,
  muted: false,
  bloodGases: [],
  sender: null,

  send: (cmd) => get().sender?.(cmd) ?? null,
  giveBolus: (ml = 500) => get().send({ type: "administer_bolus", fluid: "crystalloid", ml }),
  setInfusion: (drug, rate) => get().send({ type: "set_infusion", drug, rate_mcg_kg_min: rate }),
  setEcmo: (changes) => get().send({ type: "set_ecmo", ...changes }),
  setEcmoClamp: (clamped) => get().send({ type: "set_ecmo", clamped }),
  setImpellaPLevel: (pLevel) => get().send({ type: "set_impella", p_level: pLevel }),
  setImpellaPosition: (position) => get().send({ type: "set_impella", position }),
  insertImpella: (model, pLevel = 2) => get().send({ type: "insert_impella", model, p_level: pLevel }),
  impellaPurge: (action) => get().send({ type: "set_impella_purge", action }),
  setPurgeDextrose: (percent) => get().send({ type: "set_impella_purge", dextrose_percent: percent }),
  setIabp: (changes) => get().send({ type: "set_iabp", ...changes }),
  setHeartMate3: (changes) => get().send({ type: "set_heartmate3", ...changes }),
  removeDevice: (device) => get().send({ type: "remove_device", device }),
  drawAbg: (site) => get().send({ type: "draw_abg", site }),
  setVentilator: (changes) => get().send({ type: "set_patient", ...changes }),
  setVav: (fraction) => get().send({ type: "set_ecmo", venous_return_fraction: fraction }),
  toggleMute: () => set((s) => ({ muted: !s.muted })),

  _setStatus: (status) => set({ status }),
  _setWelcome: (roomId, scenarioTitle) => set({ roomId, scenarioTitle }),
  _setReadouts: (readouts) => set({ readouts }),
  _setReply: (requestId, reply) =>
    set((s) => ({
      lastReply: reply,
      replies: requestId ? { ...s.replies, [requestId]: reply } : s.replies,
    })),
  _setSender: (sender) => set({ sender }),
  _addBloodGas: (g) => set((s) => ({ bloodGases: [g, ...s.bloodGases].slice(0, 20) })),
  _clearRoomData: () => set({ bloodGases: [] }),
}));

export const selectHighAlarms = (alarms: Alarm[] | undefined) => (alarms ?? []).filter((a) => a.priority === "high");
