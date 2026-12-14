"""Pydantic models for continuing-education (CME / CE) activities, learners and enrollments."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- programme (provider) settings
CreditType = Literal["AMA_PRA_1", "AAPA_1", "ANCC", "IPCE", "PARTICIPATION"]
Board = Literal["ABIM", "ABA", "ABP", "ABS", "ABTS", "ABPath", "ABOS", "ABOHNS", "ABPM", "ABPMR"]
Profession = Literal["physician", "resident_fellow", "pa", "np", "rn", "perfusionist", "rt", "other"]

#: Boards whose PARS record needs the month and day of birth (ACCME CME for MOC Program Guide, 2026).
BOARDS_NEED_DOB: frozenset[str] = frozenset({"ABIM", "ABPMR", "ABS", "ABTS"})
#: Boards whose PARS record needs the learner's board ID.
BOARDS_NEED_ID: frozenset[str] = frozenset({"ABA", "ABIM", "ABOHNS", "ABOS", "ABP", "ABPath", "ABPM"})


class FinancialRelationship(_M):
    company: str = Field(description="Ineligible company name only: no logos, trade names or product messages.")
    nature: str = Field(description="e.g. consultant, speaker, research funding to institution, stock ownership.")
    mitigated: bool = False
    mitigation: str = Field(default="", description="How it was mitigated, e.g. peer review of content by a non-conflicted planner.")


class Person(_M):
    name: str
    credentials: str = ""
    role: Literal["planner", "faculty", "author", "reviewer", "staff"] = "author"
    affiliation: str = ""
    #: When the disclosure was collected. Disclosures cover the prior 24 months and are re-collected yearly.
    disclosed_on: date | None = None
    relationships: list[FinancialRelationship] = Field(default_factory=list)
    #: Owners/employees of ineligible companies may not control content (ACCME Standard 3.2).
    owner_or_employee_of_ineligible_company: bool = False


class CreditOffer(_M):
    type: CreditType
    max_credits: float | None = Field(default=None, description="Overrides the per-case designated credit when set.")
    #: Statement wording given by the accredited provider. Shown only when ``Program.accredited``.
    #: ``{credits}`` is replaced by each activity's designated maximum.
    statement: str = ""


class ContentReview(_M):
    reviewed_on: date
    reviewed_by: str
    decision: Literal["approved", "changes_requested"] = "approved"
    notes: str = ""


class Program(_M):
    """Provider-level settings. Edited by the CME coordinator; saved to ``SESSIONS_DIR/cme/program.json``."""

    title: str = "Mechanical Circulatory Support Team Simulation Series"
    #: False until an ACCME/Joint Accreditation provider has approved the activity. While False the
    #: platform issues certificates of participation only and never shows credit statements.
    accredited: bool = False
    provider_name: str = ""
    provider_contact: str = ""
    joint_providership: bool = Field(default=False, description="Platform owner is not accredited and partners with a provider.")
    accreditation_statement: str = ""
    credit_offers: list[CreditOffer] = Field(default_factory=list)
    moc_boards: list[Board] = Field(default_factory=list, description="Boards for which MOC is registered in PARS.")
    pars_activity_id: str = ""
    release_date: date | None = None
    #: Enduring activities are reviewed at least every three years; set by the provider.
    expiration_date: date | None = None
    commercial_support: list[str] = Field(default_factory=list, description="Grantors, if any. Empty = no commercial support.")
    people: list[Person] = Field(default_factory=list)
    content_reviews: dict[str, ContentReview] = Field(default_factory=dict, description="scenario_id -> latest review.")
    passing_score: float = Field(default=0.7, ge=0, le=1, description="Post-test threshold for MOC participation.")
    min_case_minutes: float = Field(default=5, ge=0, description="Minimum simulated-patient time for a completed case.")
    hardware_requirements: str = (
        "A current desktop browser (Chrome, Edge, Firefox or Safari), a screen at least 1280 px wide, speakers "
        "or a headset for alarms, and a microphone for voice orders (optional)."
    )
    privacy_statement: str = (
        "The lab uses virtual patients only; no patient health information is used. Learner records (name, "
        "profession, email and, if you opt in to MOC, board ID and month/day of birth) are kept to issue "
        "certificates and are shared with the accredited provider, ACCME and your certifying board only with "
        "your consent."
    )
    commercial_bias_statement: str = (
        "Device names are used for education only. Where only one product exists in a device class the "
        "product name is used with its generic description. No company had any role in planning, content or "
        "delivery, and the lab carries no advertising."
    )


# ---------------------------------------------------------------- activities (one per case)
class TestItemOut(_M):
    id: str
    stem: str
    options: list[str]


class TestItemKey(TestItemOut):
    answer: int
    explanation: str
    references: list[str]


class GapOut(_M):
    gap: str
    need: str


class Activity(_M):
    id: str
    scenario_id: str
    title: str
    level: str
    case_format: str
    devices: list[str]
    device_families: list[str]
    topics: list[str]
    target_audience: list[str]
    objectives: list[str]
    gaps: list[GapOut]
    competencies: dict[str, list[str]]
    moore_levels: list[str]
    references: list[str]
    case_minutes: int
    total_minutes: int
    designated_credits: float
    items: list[TestItemOut]
    review: ContentReview | None
    #: True when the provider has accredited the programme, the activity is in date and its content
    #: was approved: only then can credit be claimed.
    credit_available: bool
    status_note: str


# ---------------------------------------------------------------- learners
class LearnerIn(_M):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    email: str = Field(min_length=3, max_length=200)
    profession: Profession
    degree: str = Field(default="", max_length=40, description="MD, DO, PA-C, NP, RN, CCP, RRT ...")
    specialty: str = Field(default="", max_length=120)
    npi: str = Field(default="", max_length=10)
    #: MOC: boards the learner wants reported, with the identifiers PARS needs.
    moc_boards: list[Board] = Field(default_factory=list)
    board_ids: dict[str, str] = Field(default_factory=dict)
    dob_month_day: str = Field(default="", pattern=r"^(|(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01]))$", description="MM-DD, no year.")
    moc_consent: bool = False


class Learner(LearnerIn):
    learner_id: str
    created_at: datetime


# ---------------------------------------------------------------- enrollments
Step = Literal["registered", "front_matter", "pretest", "case", "posttest", "evaluation", "claimed"]


class StepTime(_M):
    step: str
    at: datetime


class TestAttempt(_M):
    answers: dict[str, int]
    score: float
    submitted_at: datetime
    seconds: float


class Evaluation(_M):
    objectives_met: list[int] = Field(description="1-5 per objective, same order as the activity objectives.")
    relevance: int = Field(ge=1, le=5)
    quality: int = Field(ge=1, le=5)
    realism: int = Field(ge=1, le=5)
    debrief_value: int = Field(ge=1, le=5)
    free_of_commercial_bias: bool
    bias_comment: str = Field(default="", max_length=1000)
    intends_to_change: Literal["yes", "no", "already_doing", "unsure"]
    commitment_to_change: str = Field(default="", max_length=1000, description="What will you do differently?")
    barriers: str = Field(default="", max_length=1000)
    suggestions: str = Field(default="", max_length=1000)
    submitted_at: datetime | None = None


class FollowUp(_M):
    implemented: Literal["fully", "partly", "not_yet", "not_applicable"]
    comment: str = Field(default="", max_length=1000)
    submitted_at: datetime | None = None


class Claim(_M):
    credit_type: CreditType
    credits: float
    attested: bool
    claimed_at: datetime
    certificate_id: str


class Enrollment(_M):
    enrollment_id: str
    learner_id: str
    activity_id: str
    scenario_id: str
    started_at: datetime
    steps: list[StepTime] = Field(default_factory=list)
    disclosures_acknowledged_at: datetime | None = None
    pretest: TestAttempt | None = None
    session_id: str | None = None
    session_duration_s: float | None = None
    debrief_score: float | None = None
    posttests: list[TestAttempt] = Field(default_factory=list)
    evaluation: Evaluation | None = None
    claim: Claim | None = None
    followup: FollowUp | None = None
    active_seconds: float = Field(default=0, description="Time on task outside the case (front matter, tests, evaluation).")

    @property
    def best_post(self) -> TestAttempt | None:
        return max(self.posttests, key=lambda t: t.score) if self.posttests else None
