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

from app.models.commands import Command
from app.models.telemetry import SimTick
from app.scenarios.loader import ScenarioRunner, build_simulation, load_scenario

log = logging.getLogger(__name__)

TICK_HZ = 30
TICK_S = 1.0 / TICK_HZ
SUBSCRIBER_QUEUE_SIZE = 90  # ~3 s of ticks; slow clients drop the oldest

_command_adapter: TypeAdapter[Command] = TypeAdapter(Command)  # type: ignore[arg-type]


def tick_channel(room_id: str) -> str:
    return f"mcs:room:{room_id}:tick"


def events_channel(room_id: str) -> str:
    return f"mcs:room:{room_id}:events"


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


class SimRunner:
    def __init__(self, room_id: str, scenario_id: str, publisher: Publisher | None = None) -> None:
        self.room_id = room_id
        self.scenario = load_scenario(scenario_id)
        self.scenario_runner: ScenarioRunner = build_simulation(self.scenario)
        self.scenario_runner.sim.clear_waveforms()
        self.publisher: Publisher = publisher or NullPublisher()
        self.tick_index = 0
        self.command_log: list[LoggedCommand] = []
        self._subscribers: set[asyncio.Queue[str]] = set()
        self._task: asyncio.Task[None] | None = None

    @property
    def sim(self):  # noqa: ANN201 - MCSSimulation
        return self.scenario_runner.sim

    # ------------------------------------------------------------ deterministic core
    def apply(self, command: Command) -> int:
        """Apply a command before the next tick. Raises ValueError if it cannot be applied."""
        self.sim.apply_command(command)
        self.command_log.append(LoggedCommand(self.tick_index, command))
        return self.tick_index

    def tick(self) -> SimTick:
        self.tick_index += 1
        target = self.tick_index * TICK_S
        self.scenario_runner.run(target - self.scenario_runner.elapsed)
        return SimTick(room_id=self.room_id, tick=self.tick_index, frame=self.sim.frame())

    @classmethod
    def replay(cls, room_id: str, scenario_id: str, log_: list[LoggedCommand], ticks: int) -> "SimRunner":
        """Rebuild a room from its command log (debrief, crash recovery, determinism checks)."""
        runner = cls(room_id, scenario_id)
        pending = list(log_)
        for _ in range(ticks):
            while pending and pending[0].tick == runner.tick_index:
                runner.apply(pending.pop(0).command)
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

    def _fan_out(self, message: str) -> None:
        for q in list(self._subscribers):
            self.offer(q, message)

    async def submit(self, command: Command) -> int:
        tick = self.apply(command)
        event = json.dumps({"tick": tick, "command": _command_adapter.dump_python(command, mode="json")})
        await self.publisher.publish(events_channel(self.room_id), event)
        return tick

    # ------------------------------------------------------------ real-time loop
    async def run(self) -> None:
        next_at = time.monotonic()
        while True:
            message = self.tick().model_dump_json()
            self._fan_out(message)
            await self.publisher.publish(tick_channel(self.room_id), message)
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
