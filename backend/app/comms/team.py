"""Team roster, directed orders, quick callouts, team chat and voice signalling for one room.

Lives beside the room's ``SimRunner`` and writes every exchange to the room's closed-loop
timeline (so it reaches every client, Redis and the debrief). Times are simulation seconds,
so latencies line up with alarms and actions in the debrief and stop while the case is paused.
"""

from __future__ import annotations

import asyncio
import secrets
from typing import TYPE_CHECKING

from app.models.team import (
    CALLOUTS,
    Callout,
    CalloutAck,
    Chat,
    Hello,
    OrderUpdate,
    RtcRelay,
    RtcSignal,
    SendOrder,
    Talking,
    TeamCallout,
    TeamIn,
    TeamMember,
    TeamOrder,
    TeamState,
    VoiceLine,
)
from app.models.timeline import Actor

if TYPE_CHECKING:
    from app.engine.sim_runner import SimRunner

ROLE_LABEL = {"attending": "Attending", "fellow": "Fellow", "resident": "Resident", "app": "APP",
              "perfusionist": "Perfusionist", "nurse": "ICU RN", "instructor": "Instructor"}
STATUS_WORD = {"acknowledged": "Acknowledged", "done": "Done", "unable": "Can't do"}


def _new_id(prefix: str) -> str:
    return f"{prefix}{secrets.token_hex(4)}"


class TeamComms:
    def __init__(self, room: SimRunner) -> None:
        self.room = room
        self._queues: dict[str, asyncio.Queue[str]] = {}
        self.members: dict[str, TeamMember] = {}
        self.roster_log: dict[str, dict] = {}  # everyone who joined this run (debrief)
        self.orders: list[TeamOrder] = []
        self.callouts: list[TeamCallout] = []
        self.chat_count = 0
        self.voice_lines = 0

    # ------------------------------------------------------------ helpers
    @property
    def now(self) -> float:
        from app.engine.sim_runner import TICK_S

        return round(self.room.tick_index * TICK_S, 2)

    def actor(self, member_id: str) -> Actor:
        m = self.members.get(member_id)
        if m is None:
            raise ValueError("Say hello (name and role) before talking to the team")
        return Actor(name=m.name, role=m.role, kind="human")

    def _member(self, member_id: str | None, what: str) -> TeamMember:
        m = self.members.get(member_id or "")
        if m is None:
            raise ValueError(f"{what} is not in this room")
        return m

    def reset(self) -> None:
        """Restart: a fresh run keeps the people but clears orders, callouts and counts."""
        self.orders.clear()
        self.callouts.clear()
        self.chat_count = 0
        self.voice_lines = 0
        self.roster_log = {mid: {"member_id": mid, "name": m.name, "role": m.role, "joined_s": 0.0}
                           for mid, m in self.members.items()}
        for m in self.members.values():
            m.joined_s = 0.0

    # ------------------------------------------------------------ connections
    def connect(self, queue: asyncio.Queue[str]) -> str:
        member_id = _new_id("m")
        self._queues[member_id] = queue
        return member_id

    async def disconnect(self, member_id: str) -> None:
        self._queues.pop(member_id, None)
        m = self.members.pop(member_id, None)
        if m is not None:
            self.room.record("system", Actor(name=m.name, role=m.role, kind="human"), f"{self.label_of(m)} left the room.", "team")
            await self._publish()

    @staticmethod
    def label_of(m: TeamMember) -> str:
        return f"{m.name} ({ROLE_LABEL.get(m.role, m.role)})"

    # ------------------------------------------------------------ state fan-out
    def state(self, you: str | None = None) -> TeamState:
        return TeamState(room_id=self.room.room_id, members=list(self.members.values()),
                         orders=self.orders[-100:], callouts=self.callouts[-50:], you=you)

    def send_state(self, member_id: str) -> None:
        q = self._queues.get(member_id)
        if q is not None:
            self.room.offer(q, self.state(member_id).model_dump_json())

    async def _publish(self) -> None:
        for mid in list(self._queues):
            self.send_state(mid)
        await self.room.flush_timeline()

    # ------------------------------------------------------------ messages
    async def handle(self, member_id: str, msg: TeamIn) -> str | None:
        """Apply one team message from ``member_id``. Returns the order / callout id it touched."""
        if isinstance(msg, Hello):
            return await self._hello(member_id, msg)
        if isinstance(msg, RtcSignal):
            self._relay(member_id, msg)
            return None
        if isinstance(msg, Talking):
            return await self._talking(member_id, msg)
        actor = self.actor(member_id)
        if isinstance(msg, SendOrder):
            return await self._order(member_id, actor, msg)
        if isinstance(msg, OrderUpdate):
            return await self._order_status(member_id, actor, msg)
        if isinstance(msg, Chat):
            to = self._member(msg.to_member, "That teammate") if msg.to_member else None
            self.chat_count += 1
            self.room.record("chat", actor, msg.text.strip(), "team",
                             to=Actor(name=to.name, role=to.role, kind="human") if to else None)
            await self.room.flush_timeline()
            return None
        if isinstance(msg, Callout):
            return await self._callout(member_id, actor, msg)
        if isinstance(msg, CalloutAck):
            return await self._callout_ack(member_id, actor, msg)
        if isinstance(msg, VoiceLine):
            to = self._member(msg.to_member, "That teammate") if msg.target == "member" else None
            self.voice_lines += 1
            self.room.record("speech", actor, msg.text.strip(), "team",
                             to=Actor(name=to.name, role=to.role, kind="human") if to else None)
            await self.room.flush_timeline()
            return None
        raise ValueError("Unknown team message")

    async def _hello(self, member_id: str, msg: Hello) -> None:
        name = msg.name.strip()[:60] or ROLE_LABEL[msg.role]
        old = self.members.get(member_id)
        if old is not None and old.name == name and old.role == msg.role:
            self.send_state(member_id)
            return None
        if old is None:
            self.members[member_id] = TeamMember(member_id=member_id, name=name, role=msg.role, joined_s=self.now)
            text = f"{name} ({ROLE_LABEL[msg.role]}) joined the room."
        else:
            old.name, old.role = name, msg.role
            text = f"{name} is now {ROLE_LABEL[msg.role]}."
        self.roster_log.setdefault(member_id, {"member_id": member_id, "joined_s": self.now})
        self.roster_log[member_id].update(name=name, role=msg.role)
        self.room.record("system", Actor(name=name, role=msg.role, kind="human"), text, "team")
        await self._publish()
        return None

    def _relay(self, member_id: str, msg: RtcSignal) -> None:
        if member_id not in self.members:
            raise ValueError("Say hello before starting team voice")
        q = self._queues.get(msg.to_member)
        if q is None:
            raise ValueError("That teammate is not in this room")
        self.room.offer(q, RtcRelay(from_member=member_id, data=msg.data).model_dump_json())

    async def _talking(self, member_id: str, msg: Talking) -> None:
        m = self._member(member_id, "You")
        if msg.on and msg.target == "member":
            self._member(msg.to_member, "That teammate")
        m.talking, m.talk_target = msg.on, msg.target
        m.talk_to = msg.to_member if msg.on and msg.target == "member" else None
        await self._publish()
        return None

    async def _order(self, member_id: str, actor: Actor, msg: SendOrder) -> str:
        if msg.to_member == member_id:
            raise ValueError("Send the order to a teammate, not to yourself")
        to = self._member(msg.to_member, "That teammate")
        to_actor = Actor(name=to.name, role=to.role, kind="human")
        order = TeamOrder(order_id=_new_id("o"), from_member=member_id, from_actor=actor, to_member=to.member_id,
                          to_actor=to_actor, text=msg.text.strip(), sent_s=self.now)
        self.orders.append(order)
        self.room.record("team_order", actor, order.text, "team", to=to_actor, ref=order.order_id)
        await self._publish()
        return order.order_id

    async def _order_status(self, member_id: str, actor: Actor, msg: OrderUpdate) -> str:
        order = next((o for o in self.orders if o.order_id == msg.order_id), None)
        if order is None:
            raise ValueError("Unknown order")
        if order.to_member != member_id:
            raise ValueError("Only the person the order was sent to can answer it")
        if order.status in ("done", "unable"):
            raise ValueError("This order is already closed")
        now = self.now
        if msg.status == "acknowledged" and order.status != "sent":
            raise ValueError("Already acknowledged")
        if order.acknowledged_s is None:
            order.acknowledged_s = now  # Done / Can't also count as the acknowledgement
        if msg.status == "done":
            order.done_s = now
        elif msg.status == "unable":
            order.unable_s = now
        order.status = msg.status
        order.note = (msg.note or "").strip() or None
        text = f"{STATUS_WORD[msg.status]}: {order.text}" + (f" ({order.note})" if order.note else "")
        self.room.record("team_status", actor, text, "team", to=order.from_actor, ref=order.order_id)
        await self._publish()
        return order.order_id

    async def _callout(self, member_id: str, actor: Actor, msg: Callout) -> str:
        call = TeamCallout(callout_id=_new_id("c"), code=msg.code, label=CALLOUTS[msg.code], from_member=member_id,
                           from_actor=actor, sent_s=self.now)
        self.callouts.append(call)
        self.room.record("team_callout", actor, call.label, "team", ref=call.callout_id)
        await self._publish()
        return call.callout_id

    async def _callout_ack(self, member_id: str, actor: Actor, msg: CalloutAck) -> str:
        call = next((c for c in self.callouts if c.callout_id == msg.callout_id), None)
        if call is None:
            raise ValueError("Unknown callout")
        if call.from_member == member_id:
            raise ValueError("A teammate has to answer your callout")
        if call.answered_s is not None:
            raise ValueError(f"{call.answered_by.name if call.answered_by else 'Someone'} is already on it")
        call.answered_by, call.answered_s = actor, self.now
        self.room.record("team_status", actor, f"On it: {call.label}", "team", to=call.from_actor, ref=call.callout_id)
        await self._publish()
        return call.callout_id

    # ------------------------------------------------------------ debrief
    def session_summary(self) -> dict:
        return {
            "members": list(self.roster_log.values()),
            "orders": [o.model_dump() for o in self.orders],
            "callouts": [c.model_dump() for c in self.callouts],
            "chat_messages": self.chat_count,
            "voice_lines": self.voice_lines,
        }
