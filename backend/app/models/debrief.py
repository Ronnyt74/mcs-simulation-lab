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
ActionStatus = Literal["pass", "partial", "missed", "n/a"]
"""n/a = not scored: the state the item judges never arose, so it is left out of the domain average."""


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


BranchKind = Literal["optimal", "suboptimal", "harmful", "critical_error"]
NodeStatus = Literal["pass", "partial", "missed", "not_reached"]


class BranchTaken(BaseModel):
    """A branch of a decision node the team actually took."""

    kind: BranchKind
    label: str
    t: str = Field(description="T+MM:SS of the action, diagnostic or line that shows it.")
    t_s: float
    evidence: str
    consequence: str = Field(description="What the simulated patient did on this branch.")


class BranchOption(BaseModel):
    """One of the branches the blueprint names for a node (printed as the answer key)."""

    kind: BranchKind
    label: str
    consequence: str
    teaching: str = ""


class DecisionNodeResult(BaseModel):
    key: str
    title: str
    objective: str = Field(description="The learning objective this node tests.")
    question: str
    opens_t: str | None = Field(description="T+MM:SS the node opened, or None when the case never reached it.")
    status: NodeStatus
    summary: str
    taken: list[BranchTaken]
    options: list[BranchOption]
    key_points: list[str]
    source: str = ""


class ObjectiveCheck(BaseModel):
    """A learning objective and how the decisions that test it went."""

    objective: str
    node_keys: list[str]
    status: NodeStatus


class DebriefAnchor(BaseModel):
    """One structured debriefing anchor for the facilitated discussion."""

    title: str
    text: str
    source: str = ""


class DecisionPath(BaseModel):
    """The case's decision nodes, the objectives they test and the debriefing anchors."""

    nodes: list[DecisionNodeResult]
    objectives: list[ObjectiveCheck]
    anchors: list[DebriefAnchor]
    note: str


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


class CounterfactualNarrative(BaseModel):
    """The words of the counterfactual. Its numbers stay the simulator's."""

    observed: str
    alternative: str
    expected_effect: str


class DebriefNarrative(BaseModel):
    """What an LLM is asked for: the writing and bounded score adjustments, nothing the simulator computed.

    Asking a model for the whole :class:`DebriefReport` made the structured-output grammar too large to
    compile, so every AI debrief was rejected and fell back to the rule-based report.
    """

    domains: list[DomainScore]
    team_summary: str
    role_feedback: list[RoleFeedback]
    counterfactual: CounterfactualNarrative | None = None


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
    decision_path: DecisionPath | None = Field(default=None, description="Blueprint decision nodes; computed by the simulator, copy unchanged.")
