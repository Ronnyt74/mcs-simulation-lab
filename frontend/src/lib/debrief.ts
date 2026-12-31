/** Types for the post-drill debrief (mirror backend/app/models/debrief.py and the session log). */

import type { PVLoop } from "@/lib/telemetry";

/** "n/a" = not scored: the state this item judges never arose, so it is left out of the score. */
export type ActionStatus = "pass" | "partial" | "missed" | "n/a";
export type FeedbackRole = "physician" | "perfusionist" | "nursing";

export interface DomainScore {
  domain: string;
  score: number;
  rationale: string;
}
export interface CriticalAction {
  id: string;
  action: string;
  status: ActionStatus;
  evidence: string[];
  guideline: string;
  owner: FeedbackRole;
}
export interface LatencyBadge {
  key: string;
  label: string;
  seconds: number | null;
  display: string;
  applicable: boolean;
  target_s: number | null;
}
export interface RoleFeedback {
  role: FeedbackRole;
  headline: string;
  strengths: string[];
  improvements: string[];
}
export interface Counterfactual {
  inflection_t: string;
  observed: string;
  alternative: string;
  expected_effect: string;
  simulated: boolean;
  metric: string | null;
  observed_value: number | null;
  counterfactual_value: number | null;
}
export interface TeamParticipant {
  name: string;
  role: string;
  orders_sent: number;
  orders_received: number;
  acknowledged: number;
  done: number;
  unable: number;
  median_ack_s: number | null;
  callouts_raised: number;
  callouts_answered: number;
  messages: number;
}
/** Person-to-person communication (directed orders, callouts, team chat and voice). */
export interface TeamCommsReport {
  participants: TeamParticipant[];
  orders_sent: number;
  orders_acknowledged: number;
  orders_done: number;
  orders_unable: number;
  median_ack_s: number | null;
  median_done_s: number | null;
  late_acks: number;
  unanswered: string[];
  callouts: number;
  callouts_answered: number;
  median_callout_response_s: number | null;
  unanswered_callouts: string[];
  chat_messages: number;
  voice_lines: number;
  score: number | null;
  strengths: string[];
  improvements: string[];
}
export type ScaiStage = "A" | "B" | "C" | "D" | "E";
export interface StagePoint {
  t_s: number;
  t: string;
  stage: ScaiStage;
  why: string;
}
export interface FrameworkStep {
  key: string;
  title: string;
  status: "met" | "partial" | "not_met" | "info";
  evidence: string[];
  recommendation: string;
  grade: string | null;
  source: string;
}
/** Cardiogenic shock debrief against the SCAI stages and the society guidelines (formative). */
export interface ShockFramework {
  start_stage: ScaiStage;
  worst_stage: ScaiStage;
  end_stage: ScaiStage;
  stages: StagePoint[];
  phenotype: string;
  steps: FrameworkStep[];
  note: string;
  references: string[];
  duration: string;
}
/** A branch of a decision node the team took. */
export type BranchKind = "optimal" | "suboptimal" | "harmful" | "critical_error";
export type NodeStatus = "pass" | "partial" | "missed" | "not_reached";
export interface BranchTaken {
  kind: BranchKind;
  label: string;
  t: string;
  t_s: number;
  evidence: string;
  consequence: string;
}
/** One branch the blueprint names for a node (the answer key). */
export interface BranchOption {
  kind: BranchKind;
  label: string;
  consequence: string;
  teaching: string;
}
export interface DecisionNodeResult {
  key: string;
  title: string;
  objective: string;
  question: string;
  opens_t: string | null;
  status: NodeStatus;
  summary: string;
  taken: BranchTaken[];
  options: BranchOption[];
  key_points: string[];
  source: string;
}
export interface ObjectiveCheck {
  objective: string;
  node_keys: string[];
  status: NodeStatus;
}
export interface DebriefAnchor {
  title: string;
  text: string;
  source: string;
}
/** The case's decision nodes, the objectives they test and the structured debriefing anchors. */
export interface DecisionPath {
  nodes: DecisionNodeResult[];
  objectives: ObjectiveCheck[];
  anchors: DebriefAnchor[];
  note: string;
}
export interface DebriefReport {
  session_id: string;
  scenario_id: string;
  scenario_title: string;
  generated_by: string;
  overall_score: number;
  domains: DomainScore[];
  critical_actions: CriticalAction[];
  latencies: LatencyBadge[];
  team_summary: string;
  role_feedback: RoleFeedback[];
  counterfactual: Counterfactual | null;
  guideline_references: string[];
  team_comms?: TeamCommsReport | null;
  shock_framework?: ShockFramework | null;
  decision_path?: DecisionPath | null;
}

interface LogActor {
  name: string;
  role: string;
  kind: string;
}
export interface SessionLog {
  session_id: string;
  room_id: string;
  scenario_id: string;
  scenario_title: string;
  duration_s: number;
  breaches: { key: string; label: string; onset_s: number; resolved_s: number | null; worst: number }[];
  actions: {
    t_s: number;
    t: string;
    actor: LogActor | null;
    command_type: string;
    command: Record<string, unknown>;
    delta: Record<string, { from: unknown; to: unknown }>;
  }[];
  communications: { t_s: number; t: string; kind: string; actor: LogActor; text: string; channel: string; to?: LogActor; ref?: string }[];
  diagnostics: { t_s: number; t: string; type: string; actor: LogActor }[];
  ecg_reads?: { t_s: number; t: string; id: number; rhythm: string; impression: string[] }[];
  trends: { t_s: number; map: number; pcwp: number; total_flow: number; spo2: number }[];
  /** PV loops at case start, 60 s after each device / drug / volume action, and at the end. */
  pv_snapshots?: PVSnapshot[];
}

export interface PVSnapshot {
  t_s: number;
  t: string;
  kind: "start" | "action" | "end";
  label: string;
  lv: PVLoop | null;
  rv: PVLoop | null;
  action?: string;
  action_s?: number;
  actor?: LogActor | null;
}

export function fmtT(s: number): string {
  const v = Math.max(0, Math.round(s));
  return `T+${String(Math.floor(v / 60)).padStart(2, "0")}:${String(v % 60).padStart(2, "0")}`;
}

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail ?? `HTTP ${res.status}`);
  return res.json() as Promise<T>;
}

export const debriefApi = {
  endDrill: (roomId: string) =>
    fetch(`/api/rooms/${encodeURIComponent(roomId)}/end`, { method: "POST" }).then((r) => json<{ session_id: string }>(r)),
  session: (id: string) => fetch(`/api/sessions/${encodeURIComponent(id)}`).then((r) => json<SessionLog>(r)),
  report: (id: string, refresh = false) =>
    fetch(`/api/sessions/${encodeURIComponent(id)}/debrief${refresh ? "?refresh=true" : ""}`, { method: "POST" }).then((r) =>
      json<DebriefReport>(r),
    ),
  xapi: (id: string) => fetch(`/api/sessions/${encodeURIComponent(id)}/xapi`).then((r) => json<unknown>(r)),
  markdownUrl: (id: string) => `/api/sessions/${encodeURIComponent(id)}/debrief.md`,
};
