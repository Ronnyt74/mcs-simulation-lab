"""Offline AI care team: AI Perfusionist + AI Bedside RN without any API key.

Takes an order (typed, or a browser speech-recognition transcript), logs it on the
timeline, interprets it deterministically (``orders.py``) and runs the tool calls
(``tools.py``) with read-back, clarification and confirmation. Flagged orders wait
for "yes / confirm" or "no / cancel" from the team.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.models.commands import Command, DrawABG
from app.models.commands import OrderLabPanel, PacemakerAction
from app.models.telemetry import BloodGas, LabReportOut, PacemakerStatus, TelemetryFrame
from app.models.timeline import AI_NURSE, Actor, Channel, EntryKind

from .orders import Cancel, Clarify, Confirm, ToolIntent, interpret
from . import claude_team
from .chat import ACK, QUESTION, respond
from .tools import TOOL_OWNER, ToolBridge, ToolResult, covering, diagnostic_owner

SHORT_NAME = {"ai_nurse": "RN", "ai_perfusionist": "perfusionist", "ai_rt": "RT"}


class LocalRoomPort:
    """In-process port onto a ``SimRunner`` (the backend's own rooms)."""

    def __init__(self, room: Any) -> None:  # SimRunner (import cycle avoided)
        self.room = room

    def frame(self) -> TelemetryFrame | None:
        return self.room.last_frame

    def ai_covers(self, actor: Actor) -> bool:
        return self.room.ai_covers(actor)

    async def submit(self, command: Command, actor: Actor, channel: Channel) -> BloodGas | LabReportOut | PacemakerStatus | None:
        await self.room.submit(command, actor, channel)
        if isinstance(command, OrderLabPanel) and self.room.sim.last_lab is not None:
            return self.room.sim.lab_report_out(self.room.sim.last_lab)
        if isinstance(command, PacemakerAction) and self.room.sim.pacemaker is not None:
            return self.room.sim.pacemaker.status()
        return self.room.sim.last_abg if isinstance(command, DrawABG) else None

    async def log(self, kind: EntryKind, actor: Actor, text: str, channel: Channel) -> None:
        await self.room.log(kind, actor, text, channel)


@dataclass
class Reply:
    actor: Actor
    status: str
    speech: str

    @classmethod
    def of(cls, r: ToolResult) -> "Reply":
        return cls(r.actor, r.status, r.speech)


def _owner(intent: ToolIntent, frame: TelemetryFrame | None = None, ai_covers=lambda a: True) -> Actor:  # noqa: ANN001
    if intent.tool == "request_diagnostic_update":
        return covering(diagnostic_owner(intent.args["type"], frame), ai_covers)
    if intent.tool == "order_lab_panel":
        return covering(TOOL_OWNER.get(f"order_lab_panel:{intent.args.get('panel')}", TOOL_OWNER["order_lab_panel"]), ai_covers)
    return TOOL_OWNER[intent.tool]


class CareTeamAgent:
    def __init__(self, port: LocalRoomPort | Any) -> None:
        self.port = port
        self.bridge = ToolBridge(port, log_speech=True)
        self.pending: dict[str, Any] | None = None
        self.pending_actor: Actor | None = None

    async def handle(self, text: str, speaker: Actor, channel: Channel = "text") -> list[Reply]:
        await self.port.log("order", speaker, text.strip(), channel)
        self.bridge.channel = channel
        cast = getattr(getattr(self.port, "room", None), "cast", None)
        names = {m.first_name.lower(): r for r, m in cast.members.items() if r.startswith("ai_")} if cast is not None else None
        parsed = interpret(text, self.port.frame(), names)
        replies: list[Reply] = []
        # A question that only produced a request for clarification ("what pressors are running?") is
        # conversation: answer it from the bedside rather than asking which drip to change.
        only_clarify = parsed.intents and all(isinstance(i, Clarify) for i in parsed.intents)
        if only_clarify and not parsed.unparsed and QUESTION.search(parsed.remainder or text.strip().lower()):
            chat = await self._chat(parsed.remainder or text, speaker, parsed.addressed, cast)
            if chat:
                return chat
        if parsed.unparsed:
            chat = await self._chat(parsed.remainder, speaker, parsed.addressed, cast)
            if chat is not None:
                return chat
        for intent in parsed.intents:
            if isinstance(intent, Confirm):
                replies.append(await self._confirm())
            elif isinstance(intent, Cancel):
                replies.append(await self._cancel())
            elif isinstance(intent, Clarify):
                if not self.port.ai_covers(intent.actor):
                    continue
                await self.port.log("clarify", intent.actor, intent.text, "ai")
                replies.append(Reply(intent.actor, "needs_confirmation", intent.text))
            else:
                owner = _owner(intent, self.port.frame(), self.port.ai_covers)
                if parsed.addressed is not None and parsed.addressed is not owner and self.port.ai_covers(parsed.addressed):
                    handoff = f"That one's for the {SHORT_NAME.get(owner.role, 'team')}."
                    await self.port.log("speech", parsed.addressed, handoff, "ai")
                    replies.append(Reply(parsed.addressed, "info", handoff))
                result = await self.bridge.call(intent.tool, intent.args)
                if result.pending is not None:
                    self.pending, self.pending_actor = result.pending, result.actor
                replies.append(Reply.of(result))
        return replies

    async def _chat(self, text: str, speaker: Actor, addressed: Actor | None, cast: Any) -> list[Reply] | None:
        """Conversation (not an order): Claude in character when configured, else the offline teammates."""
        room = getattr(self.port, "room", None)
        chat = None
        if room is not None and claude_team.enabled() and not ACK.match(text.strip().lower().rstrip(".! ")):
            chat = await claude_team.converse(text, speaker, room, addressed)
        if chat is None:
            labs = getattr(getattr(room, "sim", None), "labs", None)
            chat = respond(text, self.port.frame(), cast, addressed, len(room.timeline) if room is not None else 0,
                           sex=getattr(labs, "sex", "M"), trends=getattr(getattr(room, "events", None), "trends", None),
                           clinician=speaker.name if speaker.kind == "human" else None, memory=self.bridge.memory)
        if chat is None:
            return None
        replies: list[Reply] = []
        for c in chat:
            if not self.port.ai_covers(c.actor):
                continue
            await self.port.log("speech", c.actor, c.text, "ai")
            replies.append(Reply(c.actor, "info", c.text))
        return replies

    async def _confirm(self) -> Reply:
        if self.pending is None:
            text = "Nothing pending to confirm."
            await self.port.log("clarify", AI_NURSE, text, "ai")
            return Reply(AI_NURSE, "info", text)
        pending, self.pending = self.pending, None
        return Reply.of(await self.bridge.call(pending["tool"], pending["args"]))

    async def _cancel(self) -> Reply:
        actor = self.pending_actor or AI_NURSE
        text = "Okay, holding, nothing changed." if self.pending else "Okay."
        self.pending = None
        await self.port.log("readback", actor, text, "ai")
        return Reply(actor, "info", text)
