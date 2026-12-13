/** Continuing education (CME / CE): types mirroring backend/app/cme/models.py and the /api/cme client. */

export type CreditType = "AMA_PRA_1" | "AAPA_1" | "ANCC" | "IPCE" | "PARTICIPATION";
export type Profession = "physician" | "resident_fellow" | "pa" | "np" | "rn" | "perfusionist" | "rt" | "other";

export const PROFESSIONS: { value: Profession; label: string }[] = [
  { value: "physician", label: "Physician (attending)" },
  { value: "resident_fellow", label: "Resident or fellow" },
  { value: "pa", label: "Physician associate / assistant" },
  { value: "np", label: "Nurse practitioner" },
  { value: "rn", label: "Registered nurse" },
  { value: "perfusionist", label: "Perfusionist" },
  { value: "rt", label: "Respiratory therapist" },
  { value: "other", label: "Other" },
];

export const BOARDS = ["ABIM", "ABA", "ABP", "ABS", "ABTS", "ABPath", "ABOS", "ABOHNS", "ABPM", "ABPMR"] as const;
export const BOARDS_NEED_DOB = new Set(["ABIM", "ABPMR", "ABS", "ABTS"]);
export const BOARDS_NEED_ID = new Set(["ABA", "ABIM", "ABOHNS", "ABOS", "ABP", "ABPath", "ABPM"]);

export interface FinancialRelationship {
  company: string;
  nature: string;
  mitigated: boolean;
  mitigation: string;
}
export interface Person {
  name: string;
  credentials: string;
  role: "planner" | "faculty" | "author" | "reviewer" | "staff";
  affiliation: string;
  disclosed_on: string | null;
  relationships: FinancialRelationship[];
  owner_or_employee_of_ineligible_company: boolean;
}
export interface CreditOffer {
  type: CreditType;
  max_credits: number | null;
  statement: string;
}
export interface ContentReview {
  reviewed_on: string;
  reviewed_by: string;
  decision: "approved" | "changes_requested";
  notes: string;
}
export interface Program {
  title: string;
  accredited: boolean;
  provider_name: string;
  provider_contact: string;
  joint_providership: boolean;
  accreditation_statement: string;
  credit_offers: CreditOffer[];
  moc_boards: string[];
  pars_activity_id: string;
  release_date: string | null;
  expiration_date: string | null;
  commercial_support: string[];
  people: Person[];
  content_reviews: Record<string, ContentReview>;
  passing_score: number;
  min_case_minutes: number;
  hardware_requirements: string;
  privacy_statement: string;
  commercial_bias_statement: string;
}
export interface ProgramPublic {
  program: Program;
  disclosure_summary: string;
  credit_labels: Record<CreditType, string>;
}

export interface TestItem {
  id: string;
  stem: string;
  options: string[];
}
export interface TestItemKey extends TestItem {
  answer: number;
  explanation: string;
  references: string[];
}
export interface Activity {
  id: string;
  scenario_id: string;
  title: string;
  level: string;
  case_format: string;
  devices: string[];
  device_families: string[];
  topics: string[];
  target_audience: string[];
  objectives: string[];
  gaps: { gap: string; need: string }[];
  competencies: { abms: string[]; ipec: string[] };
  moore_levels: string[];
  references: string[];
  case_minutes: number;
  total_minutes: number;
  designated_credits: number;
  items: TestItem[];
  review: ContentReview | null;
  credit_available: boolean;
  status_note: string;
}

export interface LearnerIn {
  first_name: string;
  last_name: string;
  email: string;
  profession: Profession;
  degree: string;
  specialty: string;
  npi: string;
  moc_boards: string[];
  board_ids: Record<string, string>;
  dob_month_day: string;
  moc_consent: boolean;
}
export interface Learner extends LearnerIn {
  learner_id: string;
  created_at: string;
}

export interface TestAttempt {
  answers: Record<string, number>;
  score: number;
  submitted_at: string;
  seconds: number;
}
export interface Evaluation {
  objectives_met: number[];
  relevance: number;
  quality: number;
  realism: number;
  debrief_value: number;
  free_of_commercial_bias: boolean;
  bias_comment: string;
  intends_to_change: "yes" | "no" | "already_doing" | "unsure";
  commitment_to_change: string;
  barriers: string;
  suggestions: string;
}
export interface Enrollment {
  enrollment_id: string;
  learner_id: string;
  activity_id: string;
  scenario_id: string;
  started_at: string;
  disclosures_acknowledged_at: string | null;
  pretest: TestAttempt | null;
  session_id: string | null;
  session_duration_s: number | null;
  debrief_score: number | null;
  posttests: TestAttempt[];
  evaluation: (Evaluation & { submitted_at: string | null }) | null;
  claim: { credit_type: CreditType; credits: number; attested: boolean; claimed_at: string; certificate_id: string } | null;
  followup: { implemented: string; comment: string; submitted_at: string | null } | null;
  active_seconds: number;
}
export type NextStep = "front_matter" | "pretest" | "case" | "posttest" | "evaluation" | "claim" | "complete";
export interface EnrollmentView {
  enrollment: Enrollment;
  activity: Activity;
  next_step: NextStep;
  problems: string[];
  credit_types: CreditType[];
  max_credits: Record<string, number>;
  measured_minutes: number;
  answer_key: TestItemKey[] | null;
}
export interface TranscriptRow {
  enrollment: Enrollment;
  activity_title: string;
  designated_credits: number;
  next_step: NextStep;
  followup_due: boolean;
}
export interface Certificate {
  certificate_id: string;
  learner_name: string;
  degree: string;
  activity_id: string;
  activity_title: string;
  completed_on: string;
  credit_type: CreditType;
  credit_label: string;
  credits: number;
  program_title: string;
  provider_name: string;
  accreditation_statement: string;
  credit_statement: string;
  moc_boards: string[];
}
export interface CandidateSession {
  session_id: string;
  room_id: string;
  scenario_title: string;
  duration_s: number;
  ended_at: string | null;
}
export interface ReadinessItem {
  key: string;
  label: string;
  done: boolean;
  owner: "platform" | "owner" | "provider";
  detail: string;
}

export const CREDIT_LABEL: Record<CreditType, string> = {
  AMA_PRA_1: "AMA PRA Category 1 Credit™",
  AAPA_1: "AAPA Category 1 CME credit",
  ANCC: "ANCC nursing contact hours",
  IPCE: "IPCE credit™",
  PARTICIPATION: "Hours of participation",
};

// ---------------------------------------------------------------- learner key (kept in this browser)
const KEY = "mcs_cme_learner";
export const learnerKey = {
  get: (): string | null => (typeof window === "undefined" ? null : window.localStorage.getItem(KEY)),
  set: (id: string) => window.localStorage.setItem(KEY, id),
  clear: () => window.localStorage.removeItem(KEY),
};

// ---------------------------------------------------------------- HTTP
async function json<T>(r: Response): Promise<T> {
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try {
      const body = await r.json();
      msg = typeof body.detail === "string" ? body.detail : Array.isArray(body.detail) ? body.detail.map((d: { msg: string }) => d.msg).join("; ") : msg;
    } catch {
      /* keep status text */
    }
    throw new Error(msg);
  }
  return r.json() as Promise<T>;
}
const post = (url: string, body: unknown, headers: Record<string, string> = {}) =>
  fetch(url, { method: "POST", headers: { "content-type": "application/json", ...headers }, body: JSON.stringify(body) });
const put = (url: string, body: unknown, headers: Record<string, string> = {}) =>
  fetch(url, { method: "PUT", headers: { "content-type": "application/json", ...headers }, body: JSON.stringify(body) });
const E = (id: string) => `/api/cme/enrollments/${encodeURIComponent(id)}`;

export const cmeApi = {
  program: () => fetch("/api/cme/program").then((r) => json<ProgramPublic>(r)),
  activities: () => fetch("/api/cme/activities").then((r) => json<Activity[]>(r)),
  activity: (id: string) => fetch(`/api/cme/activities/${encodeURIComponent(id)}`).then((r) => json<Activity>(r)),
  createLearner: (b: LearnerIn) => post("/api/cme/learners", b).then((r) => json<Learner>(r)),
  updateLearner: (id: string, b: LearnerIn) => put(`/api/cme/learners/${encodeURIComponent(id)}`, b).then((r) => json<Learner>(r)),
  learner: (id: string) => fetch(`/api/cme/learners/${encodeURIComponent(id)}`).then((r) => json<Learner>(r)),
  transcript: (id: string) => fetch(`/api/cme/learners/${encodeURIComponent(id)}/transcript`).then((r) => json<TranscriptRow[]>(r)),
  enroll: (learner_id: string, activity_id: string) => post("/api/cme/enrollments", { learner_id, activity_id }).then((r) => json<EnrollmentView>(r)),
  enrollment: (id: string, learner_id: string) =>
    fetch(`${E(id)}?learner_id=${encodeURIComponent(learner_id)}`).then((r) => json<EnrollmentView>(r)),
  acknowledge: (id: string, learner_id: string) => post(`${E(id)}/acknowledge`, { learner_id }).then((r) => json<EnrollmentView>(r)),
  pretest: (id: string, learner_id: string, answers: Record<string, number>) =>
    post(`${E(id)}/pretest`, { learner_id, answers }).then((r) => json<EnrollmentView>(r)),
  sessions: (id: string, learner_id: string) =>
    fetch(`${E(id)}/sessions?learner_id=${encodeURIComponent(learner_id)}`).then((r) => json<CandidateSession[]>(r)),
  linkSession: (id: string, learner_id: string, session_id: string) =>
    post(`${E(id)}/session`, { learner_id, session_id }).then((r) => json<EnrollmentView>(r)),
  open: (id: string, learner_id: string, step: "posttest" | "evaluation") =>
    post(`${E(id)}/open/${step}`, { learner_id }).then((r) => json<EnrollmentView>(r)),
  posttest: (id: string, learner_id: string, answers: Record<string, number>) =>
    post(`${E(id)}/posttest`, { learner_id, answers }).then((r) => json<EnrollmentView>(r)),
  evaluation: (id: string, learner_id: string, evaluation: Evaluation) =>
    post(`${E(id)}/evaluation`, { learner_id, evaluation }).then((r) => json<EnrollmentView>(r)),
  claim: (id: string, learner_id: string, credit_type: CreditType, credits: number, attest: boolean) =>
    post(`${E(id)}/claim`, { learner_id, credit_type, credits, attest }).then((r) => json<EnrollmentView>(r)),
  followup: (id: string, learner_id: string, implemented: string, comment: string) =>
    post(`${E(id)}/followup`, { learner_id, followup: { implemented, comment } }).then((r) => json<EnrollmentView>(r)),
  certificate: (id: string) => fetch(`/api/cme/certificates/${encodeURIComponent(id)}`).then((r) => json<Certificate>(r)),
  admin: {
    program: (key: string) => fetch("/api/cme/admin/program", { headers: { "X-CME-Admin": key } }).then((r) => json<Program>(r)),
    saveProgram: (key: string, p: Program) => put("/api/cme/admin/program", p, { "X-CME-Admin": key }).then((r) => json<Program>(r)),
    review: (key: string, scenarioId: string, r: ContentReview) =>
      put(`/api/cme/admin/reviews/${encodeURIComponent(scenarioId)}`, r, { "X-CME-Admin": key }).then((x) => json<Program>(x)),
    readiness: (key: string) => fetch("/api/cme/admin/readiness", { headers: { "X-CME-Admin": key } }).then((r) => json<ReadinessItem[]>(r)),
    audit: (key: string) => fetch("/api/cme/admin/audit", { headers: { "X-CME-Admin": key } }).then((r) => json<AuditRow[]>(r)),
    outcomes: (key: string) => fetch("/api/cme/admin/outcomes", { headers: { "X-CME-Admin": key } }).then((r) => json<Outcomes>(r)),
  },
};

export interface AuditRow {
  activity_id: string;
  title: string;
  level: string;
  reviewed_on: string | null;
  reviewed_by: string | null;
  decision: string | null;
  review_due: string | null;
  overdue: boolean;
  objectives: number;
  references: number;
  test_items: number;
  trade_names: { name: string; generic: string }[];
  designated_credits: number;
  credit_available: boolean;
}
export interface OutcomeActivity {
  activity_id: string;
  title: string;
  enrolled: number;
  completed: number;
  credits_awarded: number;
  pre_mean: number | null;
  post_mean: number | null;
  knowledge_change: number | null;
  debrief_score_mean: number | null;
  evaluation: {
    responses: number;
    relevance: number | null;
    quality: number | null;
    realism: number | null;
    debrief_value: number | null;
    bias_reports: string[];
    intends_to_change: number | null;
    commitments: string[];
  };
  followup: { responses: number; implemented: number | null };
}
export interface Outcomes {
  generated: string;
  learners: number;
  enrollments: number;
  completions: number;
  pre_mean: number | null;
  post_mean: number | null;
  knowledge_change: number | null;
  bias_reports: number;
  activities: OutcomeActivity[];
}

export const pct = (x: number | null | undefined) => (x == null ? "–" : `${Math.round(x * 100)}%`);
export const hours = (x: number) => (x === 1 ? "1 hour" : `${x} hours`);
