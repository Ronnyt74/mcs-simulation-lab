/** Types for the post-drill debrief (mirror backend/app/models/debrief.py and the session log). */

export type ActionStatus = "pass" | "partial" | "missed";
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
  communications: { t_s: number; t: string; kind: string; actor: LogActor; text: string; channel: string }[];
  diagnostics: { t_s: number; t: string; type: string; actor: LogActor }[];
  trends: { t_s: number; map: number; pcwp: number; total_flow: number; spo2: number }[];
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
