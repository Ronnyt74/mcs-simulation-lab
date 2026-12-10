"use client";

import { create } from "zustand";
import type {
  AbgSite,
  Actor,
  Alarm,
  BloodGas,
  BloodProduct,
  CXRStudy,
  Command,
  Drug,
  Hm3Changes,
  HumanRole,
  IabpChanges,
  ImpellaDevice,
  ImpellaPosition,
  TemporaryVadChanges,
  LabPanel,
  LabReport,
  PacemakerActionName,
  PacemakerChanges,
  TelemetryFrame,
  TimelineEntry,
  VentChanges,
} from "@/lib/telemetry";

const TIMELINE_KEEP = 500;

export const ROLE_LABEL: Record<Exclude<HumanRole, "instructor">, string> = {
  attending: "Attending",
  fellow: "Fellow",
  perfusionist: "Perfusionist",
  app: "APP",
  nurse: "Nurse",
};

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
  /** Case clock frozen for the whole room (Pause). */
  paused: boolean;
  /** Case clock, seconds since T+00:00 (room tick / tick rate). */
  caseTimeS: number;
  readouts: Readouts | null;
  replies: Record<string, CommandReply>;
  lastReply: CommandReply | null;
  muted: boolean;
  /** Blood gases drawn in this room, newest first. */
  bloodGases: BloodGas[];
  labs: LabReport[];
  /** Portable chest films, newest first. */
  cxr: CXRStudy[];
  /** Closed-loop order / event timeline for this room (oldest first). */
  timeline: TimelineEntry[];
  /** Who is at this browser (timeline attribution, LiveKit identity). */
  me: Actor;
  setMe: (name: string, role: Exclude<HumanRole, "instructor">) => void;
  /** Installed by useTelemetrySocket; returns the request id, or null if not connected. */
  sender: ((cmd: Command) => string | null) | null;

  // dispatchers
  send: (cmd: Command) => string | null;
  giveBolus: (ml?: number) => string | null;
  setInfusion: (drug: Drug, rate: number) => string | null;
  setEcmo: (changes: { rpm?: number; sweep_lpm?: number; fio2?: number }) => string | null;
  setEcmoClamp: (clamped: boolean) => string | null;
  setImpellaPLevel: (pLevel: number, device?: ImpellaDevice) => string | null;
  setImpellaPosition: (position: ImpellaPosition, device?: ImpellaDevice) => string | null;
  insertImpella: (model: "CP" | "5.5" | "RP", pLevel?: number) => string | null;
  impellaPurge: (action: "flush" | "replace_cassette", device?: ImpellaDevice) => string | null;
  setPurgeDextrose: (percent: 5 | 10 | 20, device?: ImpellaDevice) => string | null;
  setTemporaryVad: (vad: "rvad" | "lvad", changes: TemporaryVadChanges) => string | null;
  relieveTamponade: (method?: "surgical_reexploration" | "pericardiocentesis") => string | null;
  setIabp: (changes: IabpChanges) => string | null;
  insertIabp: (balloonMl?: 30 | 40 | 50) => string | null;
  setHeartMate3: (changes: Hm3Changes) => string | null;
  removeDevice: (device: "iabp" | "impella" | "pacemaker") => string | null;
  setPacemaker: (changes: PacemakerChanges) => string | null;
  pacemakerAction: (action: PacemakerActionName, chamber?: "A" | "V") => string | null;
  connectPacemaker: (leadType: "epicardial" | "transvenous") => string | null;
  drawAbg: (site: AbgSite) => string | null;
  orderLab: (panel: LabPanel, stat?: boolean) => string | null;
  transfuse: (product: BloodProduct, units?: number) => string | null;
  setVentilator: (changes: { ventilator_fio2?: number; peep?: number }) => string | null;
  setVent: (changes: VentChanges) => string | null;
  setVav: (fraction: number) => string | null;
  adjustCannula: (cannula: "venous" | "return" | "dpc", action: "advance_2cm" | "pullback_2cm" | "flush_dpc") => string | null;
  ecmoCircuitAction: (action: "exchange_oxygenator" | "deair_circuit") => string | null;
  toggleMute: () => void;

  // used by the socket hook
  _setStatus: (s: ConnectionStatus) => void;
  _setWelcome: (roomId: string, title: string) => void;
  _setPaused: (paused: boolean) => void;
  _setCaseTime: (t: number) => void;
  _setReadouts: (r: Readouts) => void;
  _setReply: (requestId: string | null, reply: CommandReply) => void;
  _setSender: (fn: SimState["sender"]) => void;
  _addBloodGas: (g: BloodGas) => void;
  _upsertLab: (r: LabReport) => void;
  _setLabs: (labs: LabReport[]) => void;
  _setCxr: (cxr: CXRStudy[]) => void;
  _clearRoomData: () => void;
  _setTimeline: (entries: TimelineEntry[]) => void;
  _addTimeline: (entry: TimelineEntry) => void;
}

export const useSimStore = create<SimState>()((set, get) => ({
  status: "connecting",
  roomId: null,
  scenarioTitle: null,
  paused: false,
  caseTimeS: 0,
  readouts: null,
  replies: {},
  lastReply: null,
  muted: false,
  bloodGases: [],
  labs: [],
  cxr: [],
  timeline: [],
  me: { name: "Attending", role: "attending", kind: "human" },
  setMe: (name, role) => {
    const me: Actor = { name: name.trim().slice(0, 60) || ROLE_LABEL[role], role, kind: "human" };
    set({ me });
    try {
      localStorage.setItem("mcs.me", JSON.stringify(me));
    } catch {}
  },
  sender: null,

  send: (cmd) => get().sender?.(cmd) ?? null,
  giveBolus: (ml = 500) => get().send({ type: "administer_bolus", fluid: "crystalloid", ml }),
  setInfusion: (drug, rate) => get().send({ type: "set_infusion", drug, rate }),
  setEcmo: (changes) => get().send({ type: "set_ecmo", ...changes }),
  setPacemaker: (changes) => get().send({ type: "set_pacemaker", ...changes }),
  pacemakerAction: (action, chamber = "V") => get().send({ type: "pacemaker_action", action, chamber }),
  connectPacemaker: (leadType) => get().send({ type: "connect_pacemaker", lead_type: leadType }),
  setEcmoClamp: (clamped) => get().send({ type: "set_ecmo", clamped }),
  setImpellaPLevel: (pLevel, device = "impella") => get().send({ type: "set_impella", device, p_level: pLevel }),
  setImpellaPosition: (position, device = "impella") => get().send({ type: "set_impella", device, position }),
  insertImpella: (model, pLevel = 2) => get().send({ type: "insert_impella", model, p_level: pLevel }),
  impellaPurge: (action, device = "impella") => get().send({ type: "set_impella_purge", device, action }),
  setPurgeDextrose: (percent, device = "impella") => get().send({ type: "set_impella_purge", device, dextrose_percent: percent }),
  setTemporaryVad: (vad, changes) => get().send({ type: "set_temporary_vad", vad, ...changes }),
  relieveTamponade: (method = "surgical_reexploration") => get().send({ type: "relieve_tamponade", method }),
  setIabp: (changes) => get().send({ type: "set_iabp", ...changes }),
  insertIabp: (balloonMl = 40) => get().send({ type: "insert_iabp", balloon_volume_ml: balloonMl, ratio: 1 }),
  setHeartMate3: (changes) => get().send({ type: "set_heartmate3", ...changes }),
  removeDevice: (device) => get().send({ type: "remove_device", device }),
  drawAbg: (site) => get().send({ type: "draw_abg", site }),
  orderLab: (panel, stat = false) => get().send({ type: "order_lab_panel", panel, stat }),
  transfuse: (product, units = 1) => get().send({ type: "transfuse_blood_product", product, units }),
  setVentilator: (changes) => get().send({ type: "set_patient", ...changes }),
  setVent: (changes) => get().send({ type: "set_ventilator", ...changes }),
  setVav: (fraction) => get().send({ type: "set_ecmo", venous_return_fraction: fraction }),
  adjustCannula: (cannula, action) => get().send({ type: "adjust_cannula", cannula, action }),
  ecmoCircuitAction: (action) => get().send({ type: "ecmo_circuit_action", action }),
  toggleMute: () => set((s) => ({ muted: !s.muted })),

  _setStatus: (status) => set({ status }),
  _setWelcome: (roomId, scenarioTitle) => set({ roomId, scenarioTitle }),
  _setPaused: (paused) => set({ paused }),
  _setCaseTime: (caseTimeS) => set({ caseTimeS }),
  _setReadouts: (readouts) => set({ readouts }),
  _setReply: (requestId, reply) =>
    set((s) => ({
      lastReply: reply,
      replies: requestId ? { ...s.replies, [requestId]: reply } : s.replies,
    })),
  _setSender: (sender) => set({ sender }),
  _addBloodGas: (g) => set((s) => ({ bloodGases: [g, ...s.bloodGases].slice(0, 20) })),
  _upsertLab: (r) => set((s) => ({ labs: [r, ...s.labs.filter((x) => x.id !== r.id)].sort((a, b) => b.id - a.id).slice(0, 60) })),
  _setLabs: (labs) => set({ labs: [...labs].sort((a, b) => b.id - a.id).slice(0, 60) }),
  _setCxr: (cxr) => set({ cxr }),
  _clearRoomData: () => set({ bloodGases: [], labs: [], cxr: [], timeline: [] }),
  _setTimeline: (timeline) => set({ timeline: timeline.slice(-TIMELINE_KEEP) }),
  _addTimeline: (entry) =>
    set((s) => {
      const last = s.timeline[s.timeline.length - 1];
      if (last && entry.seq <= last.seq) return s; // duplicate after reconnect
      return { timeline: [...s.timeline, entry].slice(-TIMELINE_KEEP) };
    }),
}));

/** Restore the saved name/role (call once on the client). */
export function restoreMe(): void {
  try {
    const raw = localStorage.getItem("mcs.me");
    if (!raw) return;
    const me = JSON.parse(raw) as Actor;
    if (me && typeof me.name === "string" && me.role in ROLE_LABEL) {
      useSimStore.setState({ me: { name: me.name, role: me.role, kind: "human" } });
    }
  } catch {}
}

export const selectHighAlarms = (alarms: Alarm[] | undefined) => (alarms ?? []).filter((a) => a.priority === "high");
