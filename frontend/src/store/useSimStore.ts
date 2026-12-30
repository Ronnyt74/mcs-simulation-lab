"use client";

import { create } from "zustand";
import type {
  CareTeamCast,
  EcmoCircuitActionName,
  ChangeCannulaArgs,
  BedsideCareAction,
  DecompressionMethod,
  AbgSite,
  Actor,
  Alarm,
  BloodGas,
  BloodProduct,
  CXRStudy,
  ECGStudy,
  Command,
  Drug,
  DoseDrug,
  Hm3Changes,
  HumanRole,
  IabpChanges,
  ImpellaDevice,
  ImpellaPosition,
  TemporaryVadChanges,
  TeamCallout,
  TeamMember,
  TeamMessage,
  TeamOrder,
  VoiceTarget,
  RtcData,
  LabPanel,
  RemovableDevice,
  LabReport,
  PacemakerActionName,
  PacemakerChanges,
  PVLoopSet,
  TelemetryFrame,
  TimelineEntry,
  VentChanges,
  VentSite,
} from "@/lib/telemetry";

const TIMELINE_KEEP = 500;

export const ROLE_LABEL: Record<Exclude<HumanRole, "instructor">, string> = {
  attending: "Attending",
  fellow: "Fellow",
  resident: "Resident",
  app: "APP",
  perfusionist: "Perfusionist",
  nurse: "Nurse",
};

export function roleLabel(role: string): string {
  return (ROLE_LABEL as Record<string, string>)[role] ?? (role === "instructor" ? "Instructor" : role);
}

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
  /** Names, genders and voices of the AI-voiced team for this case. */
  cast: CareTeamCast | null;
  /** Case clock frozen for the whole room (Pause). */
  paused: boolean;
  /** Case clock, seconds since T+00:00 (room tick / tick rate). */
  caseTimeS: number;
  readouts: Readouts | null;
  replies: Record<string, CommandReply>;
  lastReply: CommandReply | null;
  muted: boolean;
  /** Hemodynamic profile (CO / CI / SVR) drawer open. */
  profileOpen: boolean;
  /** Pressure-volume loop panel open (teaching view). */
  pvOpen: boolean;
  /** Newest closed-beat PV loops (LV, RV, ghosts). Updated once per beat, not per tick. */
  pvLoop: PVLoopSet | null;
  /** A loop the learner pinned for comparison. */
  pvPinned: { label: string; loops: PVLoopSet } | null;
  /** Blood gases drawn in this room, newest first. */
  bloodGases: BloodGas[];
  labs: LabReport[];
  /** Portable chest films, newest first. */
  cxr: CXRStudy[];
  ecg: ECGStudy[];
  /** Closed-loop order / event timeline for this room (oldest first). */
  timeline: TimelineEntry[];
  /** Who is at this browser (timeline attribution, LiveKit identity). */
  me: Actor;
  setMe: (name: string, role: Exclude<HumanRole, "instructor">) => void;
  /** Installed by useTelemetrySocket; returns the request id, or null if not connected. */
  sender: ((cmd: Command) => string | null) | null;

  // ---- person-to-person team communication
  /** This browser's id on the room roster (null until the socket is open). */
  myMemberId: string | null;
  members: TeamMember[];
  teamOrders: TeamOrder[];
  teamCallouts: TeamCallout[];
  /** Who push-to-talk goes to: everyone incl. the AI team, the human team only, or one person. */
  voiceTarget: VoiceTarget;
  voiceTo: string | null;
  setVoiceTarget: (target: VoiceTarget, to?: string | null) => void;
  teamSender: ((msg: TeamMessage) => string | null) | null;
  sendTeam: (msg: TeamMessage) => string | null;
  /** WebRTC signalling listener installed by the team-audio hook. */
  rtcListener: ((from: string, data: RtcData) => void) | null;
  setRtcListener: (fn: SimState["rtcListener"]) => void;

  // dispatchers
  send: (cmd: Command) => string | null;
  giveBolus: (ml?: number) => string | null;
  setInfusion: (drug: Drug, rate: number) => string | null;
  giveDrugDose: (drug: DoseDrug, dose?: number) => string | null;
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
  removeDevice: (device: RemovableDevice) => string | null;
  initiateEcmo: (mode: "VA" | "VV", rpm: number, returnSite?: "femoral" | "axillary" | "central", distalPerfusion?: boolean) => string | null;
  insertTemporaryVad: (config: "RVAD" | "LVAD", speedRpm: number, inflowSite?: "ra" | "la" | "lv", cannula?: "surgical" | "LA_FA_Transseptal") => string | null;
  insertLvVent: (site: VentSite, sizeFr?: number, openPct?: number) => string | null;
  setLvVent: (changes: { open_pct?: number; action?: "flush" | "revise" }) => string | null;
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
  ecmoCircuitAction: (action: EcmoCircuitActionName) => string | null;
  changeCannula: (args: ChangeCannulaArgs) => string | null;
  bedsideCare: (action: BedsideCareAction, method?: DecompressionMethod) => string | null;
  toggleMute: () => void;
  setProfileOpen: (open: boolean) => void;
  setPvOpen: (open: boolean) => void;
  pinPvLoop: (label: string) => void;
  clearPvPin: () => void;

  // used by the socket hook
  _setStatus: (s: ConnectionStatus) => void;
  _setWelcome: (roomId: string, title: string, cast?: CareTeamCast | null) => void;
  _setPaused: (paused: boolean) => void;
  _setCaseTime: (t: number) => void;
  _setReadouts: (r: Readouts) => void;
  _setPvLoop: (loops: PVLoopSet) => void;
  _setReply: (requestId: string | null, reply: CommandReply) => void;
  _setSender: (fn: SimState["sender"]) => void;
  _setTeamSender: (fn: SimState["teamSender"]) => void;
  _setTeamState: (s: { members: TeamMember[]; orders: TeamOrder[]; callouts: TeamCallout[]; you: string | null }) => void;
  _addBloodGas: (g: BloodGas) => void;
  _upsertLab: (r: LabReport) => void;
  _setLabs: (labs: LabReport[]) => void;
  _setCxr: (cxr: CXRStudy[]) => void;
  _setEcg: (ecg: ECGStudy[]) => void;
  _clearRoomData: () => void;
  _setTimeline: (entries: TimelineEntry[]) => void;
  _addTimeline: (entry: TimelineEntry) => void;
}

export const useSimStore = create<SimState>()((set, get) => ({
  status: "connecting",
  roomId: null,
  scenarioTitle: null,
  cast: null,
  paused: false,
  caseTimeS: 0,
  readouts: null,
  replies: {},
  lastReply: null,
  muted: false,
  profileOpen: false,
  pvOpen: false,
  pvLoop: null,
  pvPinned: null,
  bloodGases: [],
  labs: [],
  cxr: [],
  ecg: [],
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

  myMemberId: null,
  members: [],
  teamOrders: [],
  teamCallouts: [],
  voiceTarget: "everyone",
  voiceTo: null,
  setVoiceTarget: (voiceTarget, voiceTo = null) => set({ voiceTarget, voiceTo: voiceTarget === "member" ? voiceTo : null }),
  teamSender: null,
  sendTeam: (msg) => get().teamSender?.(msg) ?? null,
  rtcListener: null,
  setRtcListener: (rtcListener) => set({ rtcListener }),

  send: (cmd) => get().sender?.(cmd) ?? null,
  giveBolus: (ml = 500) => get().send({ type: "administer_bolus", fluid: "crystalloid", ml }),
  setInfusion: (drug, rate) => get().send({ type: "set_infusion", drug, rate }),
  giveDrugDose: (drug, dose) => get().send({ type: "administer_drug_dose", drug, dose }),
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
  initiateEcmo: (mode, rpm, returnSite = "femoral", distalPerfusion = true) =>
    get().send({ type: "initiate_ecmo", mode, rpm, return_site: returnSite, distal_perfusion: distalPerfusion }),
  insertTemporaryVad: (config, speedRpm, inflowSite, cannula) =>
    get().send({ type: "insert_temporary_vad", config, speed_rpm: speedRpm, ...(inflowSite ? { inflow_site: inflowSite } : {}), ...(cannula ? { cannula } : {}) }),
  insertLvVent: (site, sizeFr = 20, openPct = 50) => get().send({ type: "insert_lv_vent", site, size_fr: sizeFr, open_pct: openPct }),
  setLvVent: (changes) => get().send({ type: "set_lv_vent", ...changes }),
  drawAbg: (site) => get().send({ type: "draw_abg", site }),
  orderLab: (panel, stat = false) => get().send({ type: "order_lab_panel", panel, stat }),
  transfuse: (product, units = 1) => get().send({ type: "transfuse_blood_product", product, units }),
  setVentilator: (changes) => get().send({ type: "set_patient", ...changes }),
  setVent: (changes) => get().send({ type: "set_ventilator", ...changes }),
  setVav: (fraction) => get().send({ type: "set_ecmo", venous_return_fraction: fraction }),
  adjustCannula: (cannula, action) => get().send({ type: "adjust_cannula", cannula, action }),
  ecmoCircuitAction: (action) => get().send({ type: "ecmo_circuit_action", action }),
  changeCannula: (args) => get().send({ type: "change_cannula", ...args }),
  bedsideCare: (action, method) => get().send(method ? { type: "bedside_care", action, method } : { type: "bedside_care", action }),
  toggleMute: () => set((s) => ({ muted: !s.muted })),
  setProfileOpen: (profileOpen) => set({ profileOpen }),
  setPvOpen: (pvOpen) => set({ pvOpen }),
  pinPvLoop: (label) => set((s) => (s.pvLoop ? { pvPinned: { label, loops: s.pvLoop } } : s)),
  clearPvPin: () => set({ pvPinned: null }),

  _setStatus: (status) => set({ status }),
  _setWelcome: (roomId, scenarioTitle, cast) => set({ roomId, scenarioTitle, cast: cast ?? null }),
  _setPaused: (paused) => set({ paused }),
  _setCaseTime: (caseTimeS) => set({ caseTimeS }),
  _setReadouts: (readouts) => set({ readouts }),
  _setPvLoop: (pvLoop) => set({ pvLoop }),
  _setReply: (requestId, reply) =>
    set((s) => ({
      lastReply: reply,
      replies: requestId ? { ...s.replies, [requestId]: reply } : s.replies,
    })),
  _setSender: (sender) => set({ sender }),
  _setTeamSender: (teamSender) => set({ teamSender }),
  _setTeamState: ({ members, orders, callouts, you }) =>
    set((s) => {
      const voiceGone = s.voiceTarget === "member" && !members.some((m) => m.member_id === s.voiceTo);
      return {
        members,
        teamOrders: orders,
        teamCallouts: callouts,
        myMemberId: you ?? s.myMemberId,
        ...(voiceGone ? { voiceTarget: "everyone" as VoiceTarget, voiceTo: null } : {}),
      };
    }),
  _addBloodGas: (g) => set((s) => ({ bloodGases: [g, ...s.bloodGases].slice(0, 20) })),
  _upsertLab: (r) => set((s) => ({ labs: [r, ...s.labs.filter((x) => x.id !== r.id)].sort((a, b) => b.id - a.id).slice(0, 60) })),
  _setLabs: (labs) => set({ labs: [...labs].sort((a, b) => b.id - a.id).slice(0, 60) }),
  _setCxr: (cxr) => set({ cxr }),
  _setEcg: (ecg) => set({ ecg }),
  _clearRoomData: () => set({ bloodGases: [], labs: [], cxr: [], ecg: [], timeline: [], pvLoop: null, pvPinned: null }),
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
