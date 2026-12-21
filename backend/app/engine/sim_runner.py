"""Deterministic 30 Hz simulation runner for one room.

* ``tick()`` advances simulated time by exactly 1/30 s (no wall-clock input), so a
  room's state depends only on its scenario and the ordered command log. Replaying
  the log reproduces every tick bit-for-bit.
* Commands are applied between ticks, in arrival order, and recorded with the tick
  index at which they took effect.
* ``run()`` paces ticks against the wall clock, pushes each serialised tick to the
  room's WebSocket subscribers, and publishes it to Redis Pub/Sub
  (``mcs:room:{room_id}:tick``) for other backend instances / recorders. Applied
  commands go to ``mcs:room:{room_id}:events``.
* Every order, read-back, executed command, proactive AI callout and scenario event
  is kept on the room's closed-loop *timeline* (debrief source), fanned out to the
  room's clients as ``{"type": "timeline"}`` messages and published to
  ``mcs:room:{room_id}:timeline``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from dataclasses import dataclass
from typing import Protocol

from pydantic import TypeAdapter

from app.ai.describe import describe
from app.ai.escalation import AlarmEscalator
from app.ai.respiratory import RespiratoryTherapist
from app.engine.event_logger import SessionEventLogger, fmt_t
from app.models.commands import Command
from app.models.telemetry import RoomState, RoomWelcome, SimTick
from app.models.timeline import (
    AI_NURSE,
    AI_PERFUSIONIST,
    AI_RT,
    RADIOLOGY_REPORT,
    SYSTEM_ACTOR,
    Actor,
    Channel,
    EntryKind,
    TimelineEntry,
    TimelineMessage,
)
from app.scenarios.loader import ScenarioRunner, build_simulation, load_scenario
from app.ai.cast import build_cast, cast_role_for, introduction

log = logging.getLogger(__name__)

TICK_HZ = 30
TICK_S = 1.0 / TICK_HZ
SUBSCRIBER_QUEUE_SIZE = 90  # ~3 s of ticks; slow clients drop the oldest
TIMELINE_MAX = 2000

_command_adapter: TypeAdapter[Command] = TypeAdapter(Command)  # type: ignore[arg-type]


def tick_channel(room_id: str) -> str:
    return f"mcs:room:{room_id}:tick"


def events_channel(room_id: str) -> str:
    return f"mcs:room:{room_id}:events"


def timeline_channel(room_id: str) -> str:
    return f"mcs:room:{room_id}:timeline"


def callout_actor(role: str | None) -> Actor:
    """Who voices a scenario callout: AI RN / perfusionist, or an AI-voiced physician handoff."""
    if role == "perfusionist":
        return AI_PERFUSIONIST
    if role == "respiratory_therapist":
        return AI_RT
    if role in ("attending", "fellow", "resident", "app"):
        return Actor(name=f"AI {role.capitalize() if role != 'app' else 'APP'} (handoff)", role="system", kind="ai")
    return AI_NURSE


class Publisher(Protocol):
    async def publish(self, channel: str, message: str) -> None: ...

    async def close(self) -> None: ...


class NullPublisher:
    async def publish(self, channel: str, message: str) -> None:
        return None

    async def close(self) -> None:
        return None


class RedisPublisher:
    """Publishes to Redis. Connection problems are logged and retried, never fatal to the room."""

    def __init__(self, url: str, retry_after_s: float = 5.0) -> None:
        import redis.asyncio as aioredis

        self._client = aioredis.from_url(url)
        self._retry_after = retry_after_s
        self._down_until = 0.0

    async def publish(self, channel: str, message: str) -> None:
        now = time.monotonic()
        if now < self._down_until:
            return
        try:
            await self._client.publish(channel, message)
        except Exception as exc:  # noqa: BLE001 - keep the simulation running
            log.warning("Redis publish failed (%s); retrying in %.0f s", exc, self._retry_after)
            self._down_until = now + self._retry_after

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            await self._client.aclose()


@dataclass(frozen=True)
class LoggedCommand:
    tick: int
    command: Command
    actor: Actor | None = None


class SimRunner:
    def __init__(self, room_id: str, scenario_id: str, publisher: Publisher | None = None) -> None:
        self.room_id = room_id
        self.publisher: Publisher = publisher or NullPublisher()
        self._subscribers: set[asyncio.Queue[str]] = set()
        self._task: asyncio.Task[None] | None = None
        self.ai_roles: set[str] = {"ai_perfusionist", "ai_nurse", "ai_rt"}  # roles the AI covers (unstaffed)
        from app.comms.team import TeamComms

        self.team = TeamComms(self)  # people in the room talking to each other
        self._reset(scenario_id)

    def _reset(self, scenario_id: str) -> None:
        """Fresh patient and logs for the scenario (construction and Restart)."""
        self.paused = False
        self.scenario = load_scenario(scenario_id)
        self.scenario_runner: ScenarioRunner = build_simulation(self.scenario)
        self.cast = build_cast(self.scenario.id)  # AI teammates' names, genders and voices for this case
        self._introduced: set[str] = set()  # cast roles that have already said who they are
        self.scenario_runner.sim.clear_waveforms()
        self.last_frame = self.sim.frame()  # latest telemetry, read by the in-process AI team
        self.tick_index = 0
        self.command_log: list[LoggedCommand] = []
        self.timeline: list[TimelineEntry] = []
        self._seq = 0
        self._unpublished: list[str] = []
        self.escalator = AlarmEscalator()
        self.rt = RespiratoryTherapist()
        self._events_logged = 0
        self.session_id = f"{self.room_id}-{int(time.time())}"
        self.events = SessionEventLogger(self.session_id, self.room_id, self.scenario.id, self.scenario.title)
        self.ended = False
        self._labs_announced: set[int] = set()
        self._cxr_announced: set[int] = set()
        self._ecg_announced: set[int] = set()
        self.team.reset()

    @property
    def sim(self):  # noqa: ANN201 - MCSSimulation
        return self.scenario_runner.sim

    # ------------------------------------------------------------ deterministic core
    def apply(self, command: Command, actor: Actor | None = None, channel: Channel = "ui") -> int:
        """Apply a command before the next tick. Raises ValueError if it cannot be applied."""
        if self.ended:
            raise ValueError("This drill has ended; start a new room for the next run")
        if self.paused:
            raise ValueError("The case is paused: resume it to act")
        self.sim.apply_command(command)
        self.command_log.append(LoggedCommand(self.tick_index, command, actor))
        self.escalator.note_command(command)
        rt_line = self.rt.note_command(command, self.last_frame)
        dumped = _command_adapter.dump_python(command, mode="json")
        who = actor or SYSTEM_ACTOR
        self.events.on_action(self.tick_index * TICK_S, dumped, who.model_dump(), channel, self.last_frame)
        self.record("action", who, describe(command), channel, command=dumped)
        while self.sim.pending_results:
            self.record("result", who, self.sim.pending_results.pop(0), channel)
        if rt_line is not None and self.ai_covers(AI_RT):
            self.record("speech", AI_RT, rt_line, "ai", unprompted=True)
        return self.tick_index

    def _intro(self, kind: EntryKind, actor: Actor, text: str, unprompted: bool) -> str | None:
        """AI teammates say who they are the first time they speak in a case, and when they start a report
        nobody asked for. Kept apart from the text so result prefixes the debrief reads stay intact."""
        if actor.kind != "ai" or kind not in ("readback", "clarify", "callout", "result", "speech"):
            return None
        role = cast_role_for(actor.role, actor.name)
        member = self.cast.get(role) if role else None
        if member is None:
            return None
        if text.lstrip().lower().startswith("this is "):
            self._introduced.add(role)  # the voice model introduced itself
            return None
        if role in self._introduced and not unprompted:
            return None
        self._introduced.add(role)
        return introduction(member)

    def record(
        self, kind: EntryKind, actor: Actor, text: str, channel: Channel = "ui", command: dict | None = None,
        to: Actor | None = None, ref: str | None = None, unprompted: bool = False,
    ) -> TimelineEntry:
        """Append a timeline entry and push it to the room's clients (Redis on the next flush)."""
        intro = self._intro(kind, actor, text, unprompted)
        self._seq += 1
        entry = TimelineEntry(
            seq=self._seq,
            tick=self.tick_index,
            sim_time_s=round(self.tick_index * TICK_S, 2),
            kind=kind,
            actor=actor,
            text=text,
            channel=channel,
            command=command,
            to=to,
            ref=ref,
            intro=intro,
        )
        self.timeline.append(entry)
        self.events.on_timeline(entry)
        if len(self.timeline) > TIMELINE_MAX:
            del self.timeline[: len(self.timeline) - TIMELINE_MAX]
        message = TimelineMessage(room_id=self.room_id, entry=entry).model_dump_json()
        self._fan_out(message)
        self._unpublished.append(message)
        return entry

    async def flush_timeline(self) -> None:
        pending, self._unpublished = self._unpublished, []
        for message in pending:
            await self.publisher.publish(timeline_channel(self.room_id), message)

    def ai_covers(self, actor: Actor) -> bool:
        return actor.role in self.ai_roles

    def tick(self) -> SimTick:
        self.tick_index += 1
        target = self.tick_index * TICK_S
        self.scenario_runner.run(target - self.scenario_runner.elapsed)
        fired = self.scenario_runner.fired
        while self._events_logged < len(fired):
            ev = fired[self._events_logged]
            self._events_logged += 1
            if ev.command is not None or not ev.callout:
                cmd = _command_adapter.dump_python(ev.command, mode="json") if ev.command is not None else None
                self.record("scenario", SYSTEM_ACTOR, ev.note, "scenario", cmd)
            if ev.callout:
                self.record("speech", callout_actor(ev.callout_role), ev.callout, "ai", unprompted=True)
        while self.sim.cannula_events:
            actor = AI_PERFUSIONIST if self.ai_covers(AI_PERFUSIONIST) else SYSTEM_ACTOR
            self.record("result", actor, self.sim.cannula_events.pop(0), "ai" if actor is AI_PERFUSIONIST else "scenario")
        self._announce_lab_results()
        self._announce_cxr()
        self._announce_ecg()
        frame = self.sim.frame()
        self.last_frame = frame
        self.events.on_frame(self.tick_index * TICK_S, frame)
        for callout in self.escalator.observe(frame, self.ai_covers):
            self.record("callout", callout.actor, callout.text, "ai", unprompted=not callout.repeat)
        for line in self.rt.observe(frame):
            if self.ai_covers(AI_RT):
                self.record("result", AI_RT, line, "ai", unprompted=True)
        return SimTick(room_id=self.room_id, tick=self.tick_index, frame=frame)

    def _announce_lab_results(self) -> None:
        """Central-lab results land on the timeline (read out by the AI RN when the RN role is AI-covered)."""
        from app.ai.tools import lab_summary

        sim = self.sim
        now = sim.time
        for r in sim.labs.reports:
            if r.id in self._labs_announced or not r.resulted(now):
                continue
            self._labs_announced.add(r.id)
            if r.result_at_s <= r.ordered_at_s + 1e-6:
                continue  # point-of-care: reported to whoever drew it
            actor = AI_NURSE if self.ai_covers(AI_NURSE) else SYSTEM_ACTOR
            self.record("result", actor, lab_summary(sim.lab_report_out(r)), "ai" if actor is AI_NURSE else "scenario")

    def _announce_cxr(self) -> None:
        """A resulted portable film lands on the timeline with the read (wet read by the AI RN when covered)."""
        sim = self.sim
        for study in sim.cxr_studies:
            sid, _, ready, findings = study
            if sid in self._cxr_announced or ready > sim.time:
                continue
            self._cxr_announced.add(sid)
            # Official radiology read, posted for the team to review (not read out by a teammate).
            self.record("result", RADIOLOGY_REPORT, f"CXR #{sid} report: " + " ".join(findings.impression[:3]), "scenario")

    def _announce_ecg(self) -> None:
        """A printed 12-lead lands on the timeline with rhythm and rate only: the team reads the tracing.
        The cart's full read goes to the session log for the debrief."""
        sim = self.sim
        for e in sim.ecg_studies:
            if e["id"] in self._ecg_announced or e["data"] is None or e["result_at"] > sim.time:
                continue
            self._ecg_announced.add(e["id"])
            d = e["data"]
            actor = AI_NURSE if self.ai_covers(AI_NURSE) else SYSTEM_ACTOR
            rate = d["measurements"].vent_rate
            self.record("result", actor, f"EKG #{e['id']}: 12-lead printed, ventricular rate {rate}. Tracing is up for review.",
                        "ai" if actor is AI_NURSE else "scenario")
            t = self.tick_index * TICK_S
            self.events.ecg_reads.append({"t_s": round(t, 2), "t": fmt_t(t), "id": e["id"], "rhythm": d["rhythm"],
                                          "impression": list(d["impression"])})

    def end_session(self) -> dict:
        """Freeze the drill and return its structured session log (with the replayable command log)."""
        self.ended = True
        log = self.events.finalize(self.tick_index * TICK_S)
        log["end_tick"] = self.tick_index
        log["team"] = self.team.session_summary()
        log["command_log"] = [
            {"tick": c.tick, "command": _command_adapter.dump_python(c.command, mode="json"),
             "actor": c.actor.model_dump() if c.actor else None}
            for c in self.command_log
        ]
        return log

    @classmethod
    def replay(cls, room_id: str, scenario_id: str, log_: list[LoggedCommand], ticks: int) -> "SimRunner":
        """Rebuild a room from its command log (debrief, crash recovery, determinism checks)."""
        runner = cls(room_id, scenario_id)
        pending = list(log_)
        for _ in range(ticks):
            while pending and pending[0].tick == runner.tick_index:
                logged = pending.pop(0)
                runner.apply(logged.command, logged.actor)
            runner.tick()
        return runner

    # ------------------------------------------------------------ fan-out
    def subscribe(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=SUBSCRIBER_QUEUE_SIZE)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[str]) -> None:
        self._subscribers.discard(q)

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    @staticmethod
    def offer(q: asyncio.Queue[str], message: str) -> None:
        if q.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                q.get_nowait()
        q.put_nowait(message)

    # ------------------------------------------------------------ case controls
    def welcome(self) -> RoomWelcome:
        return RoomWelcome(
            room_id=self.room_id,
            scenario_id=self.scenario.id,
            scenario_title=self.scenario.title,
            tick_hz=TICK_HZ,
            tick=self.tick_index,
            timeline=self.timeline[-200:],
            paused=self.paused,
            cast=self.cast,
        )

    async def set_paused(self, paused: bool, actor: Actor | None = None) -> None:
        """Freeze or release the patient clock for everyone in the room."""
        if paused == self.paused or self.ended:
            return
        who = actor or SYSTEM_ACTOR
        if paused:
            self.record("system", who, "Case paused: patient clock frozen.", "ui")
            self.paused = True
        else:
            self.paused = False
            self.record("system", who, "Case resumed.", "ui")
        self._fan_out(RoomState(paused=self.paused).model_dump_json())
        await self.flush_timeline()

    async def restart(self, actor: Actor | None = None) -> None:
        """Start the same case again from T+00:00 for everyone in the room (logs and patient reset)."""
        self._reset(self.scenario.id)
        self.record("system", actor or SYSTEM_ACTOR, "Case restarted from the beginning.", "ui")
        self._fan_out(self.welcome().model_dump_json())
        for member_id in list(self.team.members):
            self.team.send_state(member_id)
        await self.flush_timeline()

    def _fan_out(self, message: str) -> None:
        for q in list(self._subscribers):
            self.offer(q, message)

    async def submit(self, command: Command, actor: Actor | None = None, channel: Channel = "ui") -> int:
        tick = self.apply(command, actor, channel)
        event = json.dumps({"tick": tick, "command": _command_adapter.dump_python(command, mode="json")})
        await self.publisher.publish(events_channel(self.room_id), event)
        await self.flush_timeline()
        return tick

    async def log(self, kind: EntryKind, actor: Actor, text: str, channel: Channel = "ui") -> TimelineEntry:
        entry = self.record(kind, actor, text, channel)
        await self.flush_timeline()
        return entry

    # ------------------------------------------------------------ real-time loop
    async def run(self) -> None:
        next_at = time.monotonic()
        while True:
            if self.paused:  # clock frozen: no ticks, nothing advances
                await asyncio.sleep(0.1)
                next_at = time.monotonic()
                continue
            message = self.tick().model_dump_json()
            self._fan_out(message)
            await self.publisher.publish(tick_channel(self.room_id), message)
            if self._unpublished:
                await self.flush_timeline()
            next_at += TICK_S
            delay = next_at - time.monotonic()
            if delay < -1.0:  # fell far behind (e.g. debugger pause): resync instead of bursting
                next_at = time.monotonic()
                delay = 0.0
            await asyncio.sleep(max(0.0, delay))

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self.run(), name=f"sim-room-{self.room_id}")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()
