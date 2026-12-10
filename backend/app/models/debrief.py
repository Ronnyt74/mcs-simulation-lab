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
