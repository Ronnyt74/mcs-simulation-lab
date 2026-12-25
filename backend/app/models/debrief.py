"""Structured debrief report (the LLM must produce exactly this shape)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Domain = Literal[
    "Hemodynamic Recognition",
    "Device & Circuit Management",
    "Crisis Resource Management & Closed-Loop Communication",
    "Safety & Complications Avoidance",
]
DOMAINS: tuple[str, ...] = Domain.__args__  # type: ignore[attr-defined]
FeedbackRole = Literal["physician", "perfusionist", "nursing"]
ActionStatus = Literal["pass", "partial", "missed"]


class DomainScore(BaseModel):
    domain: Domain
    score: float = Field(description="0-25 points for this domain.")
    rationale: str


class CriticalAction(BaseModel):
    id: str
    action: str
    status: ActionStatus
    evidence: list[str] = Field(description="Facts from the session log, each starting with a T+MM:SS citation.")
    guideline: str = Field(description="ELSO / ISHLT / AHA-ACC principle the item is grounded in.")
    owner: FeedbackRole


class LatencyBadge(BaseModel):
    key: str
    label: str
    seconds: float | None
    display: str
    applicable: bool
    target_s: float | None = None


class RoleFeedback(BaseModel):
    role: FeedbackRole
    headline: str
    strengths: list[str]
    improvements: list[str]


class Counterfactual(BaseModel):
    inflection_t: str = Field(description="T+MM:SS of the highest-leverage moment.")
    observed: str
    alternative: str
    expected_effect: str
    simulated: bool = Field(description="True when the alternative was re-run through the physiology engine.")
    metric: str | None = None
    observed_value: float | None = None
    counterfactual_value: float | None = None


class TeamParticipant(BaseModel):
    name: str
    role: str
    orders_sent: int = 0
    orders_received: int = 0
    acknowledged: int = 0
    done: int = 0
    unable: int = 0
    median_ack_s: float | None = None
    callouts_raised: int = 0
    callouts_answered: int = 0
    messages: int = Field(default=0, description="Team chat messages and team voice lines.")


class TeamCommsReport(BaseModel):
    """Human-to-human communication in the room (directed orders, callouts, chat, team voice)."""

    participants: list[TeamParticipant]
    orders_sent: int
    orders_acknowledged: int
    orders_done: int
    orders_unable: int
    median_ack_s: float | None
    median_done_s: float | None
    late_acks: int = Field(description="Orders acknowledged after the 15 s target.")
    unanswered: list[str] = Field(description="Orders nobody acknowledged, each starting with T+MM:SS.")
    callouts: int
    callouts_answered: int
    median_callout_response_s: float | None
    unanswered_callouts: list[str]
    chat_messages: int
    voice_lines: int
    score: float | None = Field(description="0-1 timeliness of acknowledgements and callout responses (None when unused).")
    strengths: list[str]
    improvements: list[str]


ScaiStage = Literal["A", "B", "C", "D", "E"]


class StagePoint(BaseModel):
    t_s: float
    t: str
    stage: ScaiStage
    why: str


class FrameworkStep(BaseModel):
    key: str
    title: str
    status: Literal["met", "partial", "not_met", "info"]
    evidence: list[str]
    recommendation: str
    grade: str | None = Field(default=None, description="Class and level of evidence, when the source states one.")
    source: str


class ShockFramework(BaseModel):
    """Cardiogenic shock debrief against the SCAI stages and society guidelines (formative, not scored)."""

    start_stage: ScaiStage
    worst_stage: ScaiStage
    end_stage: ScaiStage
    stages: list[StagePoint]
    phenotype: str
    steps: list[FrameworkStep]
    note: str
    references: list[str]
    duration: str


class DebriefReport(BaseModel):
    session_id: str
    scenario_id: str
    scenario_title: str
    generated_by: str = Field(description="'deterministic' or 'llm:<model>'.")
    overall_score: float = Field(description="0-100, the sum of the four domain scores.")
    domains: list[DomainScore]
    critical_actions: list[CriticalAction]
    latencies: list[LatencyBadge]
    team_summary: str
    role_feedback: list[RoleFeedback]
    counterfactual: Counterfactual | None
    guideline_references: list[str]
    team_comms: TeamCommsReport | None = Field(default=None, description="Computed by the simulator; copy unchanged.")
    shock_framework: ShockFramework | None = Field(default=None, description="Computed by the simulator; copy unchanged.")
