"""Closed-loop order and event timeline (feeds the post-session debrief).

Every voice/typed order, AI read-back or clarification, executed simulator change,
proactive callout and scenario event in a room is recorded as a ``TimelineEntry``
with the simulation time it happened at. Entries are broadcast to the room's
WebSocket clients, published to Redis (``mcs:room:{room_id}:timeline``) and kept in
memory for the room's lifetime.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

HumanRole = Literal["attending", "fellow", "resident", "perfusionist", "app", "nurse", "instructor"]
AiRole = Literal["ai_perfusionist", "ai_nurse", "ai_rt"]
EntryKind = Literal[
    "order", "readback", "clarify", "action", "callout", "result", "speech", "scenario", "system",
    # human-to-human team communication (app/comms/team.py)
    "team_order", "team_status", "team_callout", "chat",
]
Channel = Literal["voice", "text", "ui", "ai", "scenario", "monitor", "team"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Actor(_Frozen):
    name: str = Field(max_length=60)
    role: HumanRole | AiRole | Literal["system"]
    kind: Literal["human", "ai", "system"] = "human"


SYSTEM_ACTOR = Actor(name="Simulator", role="system", kind="system")
AI_PERFUSIONIST = Actor(name="AI Perfusionist", role="ai_perfusionist", kind="ai")
AI_NURSE = Actor(name="AI Bedside RN", role="ai_nurse", kind="ai")
AI_RT = Actor(name="AI Respiratory Therapist", role="ai_rt", kind="ai")
# Official imaging reports: posted for the team to read, never spoken by a teammate.
ECHO_REPORT = Actor(name="Echo report", role="system", kind="system")
RADIOLOGY_REPORT = Actor(name="Radiology report", role="system", kind="system")


class TimelineEntry(_Frozen):
    seq: int
    tick: int
    sim_time_s: float
    kind: EntryKind
    actor: Actor
    text: str
    channel: Channel = "ui"
    command: dict | None = Field(default=None, description="Executed simulator command (kind='action').")
    to: Actor | None = Field(default=None, description="Addressee of a directed team order, chat or voice line.")
    ref: str | None = Field(default=None, description="Team order / callout id this entry belongs to.")
    intro: str | None = Field(default=None, description="AI teammate's self-introduction spoken before the text, e.g. 'This is Joanna, RN.'")


class TimelineMessage(_Frozen):
    """Server -> client: one new timeline entry."""

    type: Literal["timeline"] = "timeline"
    room_id: str
    entry: TimelineEntry


class TranscriptIn(_Frozen):
    """A line spoken or typed in the room that is not itself a simulator command
    (e.g. the LiveKit worker's speech transcripts)."""

    kind: Literal["order", "readback", "clarify", "callout", "result", "speech"]
    text: str = Field(min_length=1, max_length=500)
    actor: Actor
    channel: Channel = "voice"


class ClientTranscript(BaseModel):
    """Client -> server envelope for transcript lines on /ws/room/{room_id}."""

    model_config = ConfigDict(extra="forbid")
    request_id: str | None = Field(default=None, max_length=64)
    transcript: TranscriptIn
