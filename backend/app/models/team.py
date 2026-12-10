"""Human-to-human team communication in a multiplayer room (no AI in the loop).

* **Roster / presence**: every WebSocket client says ``hello`` with its name and role and
  becomes a ``TeamMember``; the room broadcasts ``team_state`` whenever someone joins,
  leaves, changes role or starts / stops talking.
* **Directed orders**: one person sends an order to a named teammate, who answers
  Acknowledge, Done or Can't. Latencies feed the debrief.
* **Quick callouts and team chat**: one-tap alerts any teammate can answer with "On it",
  and a free-text chat to everyone or to one person.
* **Team voice signalling**: WebRTC offer / answer / ICE messages are relayed between two
  members (the audio itself goes browser to browser); ``talking`` marks who is speaking and
  to whom.

Client -> server envelope on ``/ws/room/{room_id}``: ``{"request_id": ..., "team": {...}}``.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.timeline import Actor

TeamRole = Literal["attending", "fellow", "resident", "app", "perfusionist", "nurse", "instructor"]
OrderStatus = Literal["sent", "acknowledged", "done", "unable"]
VoiceTarget = Literal["everyone", "team", "member"]

CALLOUTS: dict[str, str] = {
    "map_low": "MAP below 60",
    "suction": "Suction alarm",
    "flow_drop": "Device flow dropping",
    "arrhythmia": "New arrhythmia",
    "desat": "Desaturating",
    "bleeding": "Bleeding",
    "need_help": "I need help at the bedside",
    "cpr": "Pulseless: starting CPR",
}
CalloutCode = Literal["map_low", "suction", "flow_drop", "arrhythmia", "desat", "bleeding", "need_help", "cpr"]

ACK_TARGET_S = 15.0
"""An order nobody acknowledges within this many seconds turns red (overdue)."""


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Hello(_In):
    type: Literal["hello"] = "hello"
    name: str = Field(min_length=1, max_length=60)
    role: TeamRole


class Talking(_In):
    type: Literal["talking"] = "talking"
    on: bool
    target: VoiceTarget = "everyone"
    to_member: str | None = Field(default=None, max_length=32)


class SendOrder(_In):
    type: Literal["order"] = "order"
    to_member: str = Field(max_length=32)
    text: str = Field(min_length=1, max_length=300)


class OrderUpdate(_In):
    type: Literal["order_status"] = "order_status"
    order_id: str = Field(max_length=32)
    status: Literal["acknowledged", "done", "unable"]
    note: str | None = Field(default=None, max_length=200)


class Chat(_In):
    type: Literal["chat"] = "chat"
    text: str = Field(min_length=1, max_length=300)
    to_member: str | None = Field(default=None, max_length=32)


class Callout(_In):
    type: Literal["callout"] = "callout"
    code: CalloutCode


class CalloutAck(_In):
    type: Literal["callout_ack"] = "callout_ack"
    callout_id: str = Field(max_length=32)


class VoiceLine(_In):
    """What a person said on team voice (browser speech recognition), for the transcript."""

    type: Literal["voice_line"] = "voice_line"
    text: str = Field(min_length=1, max_length=500)
    target: VoiceTarget = "team"
    to_member: str | None = Field(default=None, max_length=32)


class RtcSignal(_In):
    type: Literal["rtc"] = "rtc"
    to_member: str = Field(max_length=32)
    data: dict


TeamIn = Annotated[
    Hello | Talking | SendOrder | OrderUpdate | Chat | Callout | CalloutAck | VoiceLine | RtcSignal,
    Field(discriminator="type"),
]


class ClientTeam(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str | None = Field(default=None, max_length=64)
    team: TeamIn


# ------------------------------------------------------------------ server -> client
class TeamMember(BaseModel):
    member_id: str
    name: str
    role: TeamRole
    joined_s: float
    talking: bool = False
    talk_target: VoiceTarget = "everyone"
    talk_to: str | None = None


class TeamOrder(BaseModel):
    order_id: str
    from_member: str
    from_actor: Actor
    to_member: str
    to_actor: Actor
    text: str
    status: OrderStatus = "sent"
    sent_s: float
    acknowledged_s: float | None = None
    done_s: float | None = None
    unable_s: float | None = None
    note: str | None = None


class TeamCallout(BaseModel):
    callout_id: str
    code: CalloutCode
    label: str
    from_member: str
    from_actor: Actor
    sent_s: float
    answered_by: Actor | None = None
    answered_s: float | None = None


class TeamState(BaseModel):
    type: Literal["team_state"] = "team_state"
    room_id: str
    members: list[TeamMember]
    orders: list[TeamOrder]
    callouts: list[TeamCallout]
    you: str | None = Field(default=None, description="The receiving client's own member id.")


class RtcRelay(BaseModel):
    type: Literal["rtc"] = "rtc"
    from_member: str
    data: dict


class TeamAck(BaseModel):
    type: Literal["team_ack"] = "team_ack"
    request_id: str | None
    action: str
    ref: str | None = None
