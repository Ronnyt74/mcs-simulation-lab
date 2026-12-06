"""FastAPI entrypoint and WebSocket room manager.

* ``GET /health``, ``GET /scenarios``
* ``WS /ws/room/{room_id}?scenario=<id>``: the first client creates the room from
  the scenario (default ``ecpella_shock``) and starts its 30 Hz runner. Every client
  receives a ``welcome`` message, then ``tick`` messages (``SimTick``). Clients send
  ``{"request_id": "...", "command": {...}}`` and get an ``ack`` or ``error``.
  The runner pauses when the last client leaves and resumes on the next join.

Role-based permissions on commands arrive in Step 3.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
from collections.abc import AsyncIterator

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.engine.sim_runner import TICK_HZ, NullPublisher, Publisher, RedisPublisher, SimRunner
from app.models.commands import ClientMessage
from app.models.telemetry import CommandAck, CommandError, RoomWelcome
from app.scenarios.loader import list_scenarios, load_scenario

log = logging.getLogger(__name__)
DEFAULT_SCENARIO = "ecpella_shock"
MAX_CLIENTS_PER_ROOM = 8


class RoomManager:
    def __init__(self, publisher: Publisher) -> None:
        self.publisher = publisher
        self.rooms: dict[str, SimRunner] = {}
        self._lock = asyncio.Lock()

    async def join(self, room_id: str, scenario_id: str) -> SimRunner:
        async with self._lock:
            room = self.rooms.get(room_id)
            if room is None:
                room = SimRunner(room_id, scenario_id, self.publisher)
                self.rooms[room_id] = room
            return room

    async def leave(self, room: SimRunner) -> None:
        async with self._lock:
            if room.subscriber_count == 0:
                await room.stop()

    async def shutdown(self) -> None:
        for room in self.rooms.values():
            await room.stop()
        await self.publisher.close()


def _make_publisher() -> Publisher:
    url = os.environ.get("REDIS_URL")
    if url:
        log.info("Publishing room ticks to Redis at %s", url)
        return RedisPublisher(url)
    log.info("REDIS_URL not set: running without Redis Pub/Sub")
    return NullPublisher()


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.rooms = RoomManager(_make_publisher())
    yield
    await app.state.rooms.shutdown()


app = FastAPI(title="MCS Simulation Lab", version="0.2.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "engine": "lumped-parameter"}


@app.get("/scenarios")
def scenarios() -> list[dict[str, str]]:
    return [{"id": s, "title": load_scenario(s).title} for s in list_scenarios()]


@app.websocket("/ws/room/{room_id}")
async def room_socket(websocket: WebSocket, room_id: str, scenario: str = DEFAULT_SCENARIO) -> None:
    await websocket.accept()
    if scenario not in list_scenarios():
        await websocket.close(code=4404, reason=f"Unknown scenario '{scenario}'")
        return
    manager: RoomManager = websocket.app.state.rooms
    room = await manager.join(room_id, scenario)
    if room.subscriber_count >= MAX_CLIENTS_PER_ROOM:
        await websocket.close(code=4409, reason="Room full (8 users)")
        return

    queue = room.subscribe()
    room.offer(
        queue,
        RoomWelcome(
            room_id=room_id,
            scenario_id=room.scenario.id,
            scenario_title=room.scenario.title,
            tick_hz=TICK_HZ,
            tick=room.tick_index,
        ).model_dump_json(),
    )
    room.start()

    async def sender() -> None:
        while True:
            await websocket.send_text(await queue.get())

    send_task = asyncio.create_task(sender())
    try:
        while True:
            raw = await websocket.receive_text()
            request_id = _peek_request_id(raw)
            try:
                msg = ClientMessage.model_validate_json(raw)
                request_id = msg.request_id
                tick = await room.submit(msg.command)
                result = room.sim.last_abg if msg.command.type == "draw_abg" else None
                reply = CommandAck(request_id=request_id, command_type=msg.command.type, applied_at_tick=tick, result=result)
            except ValidationError as exc:
                reply = CommandError(request_id=request_id, detail=_short_validation_error(exc))
            except ValueError as exc:
                reply = CommandError(request_id=request_id, detail=str(exc))
            room.offer(queue, reply.model_dump_json())
    except WebSocketDisconnect:
        pass
    finally:
        send_task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await send_task
        room.unsubscribe(queue)
        await manager.leave(room)


def _peek_request_id(raw: str) -> str | None:
    """Best-effort request_id so even an invalid command's error can be matched by the client."""
    try:
        rid = json.loads(raw).get("request_id")
    except (ValueError, AttributeError):
        return None
    return rid if isinstance(rid, str) and len(rid) <= 64 else None


def _short_validation_error(exc: ValidationError) -> str:
    errs = exc.errors()
    parts = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in errs[:3]]
    return "Invalid command: " + "; ".join(parts)
