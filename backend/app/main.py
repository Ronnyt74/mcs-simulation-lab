"""FastAPI entrypoint and WebSocket room manager.

* ``GET /health``, ``GET /scenarios`` (id + title), ``GET /api/scenarios`` (Scenario
  Selector catalogue: every valid .json in app/scenarios, including generated ones)
* ``WS /ws/room/{room_id}?scenario=<id>``: the first client creates the room from
  the scenario (default ``ecpella_shock``) and starts its 30 Hz runner. Every client
  receives a ``welcome`` message, then ``tick`` messages (``SimTick``). Clients send
  ``{"request_id": "...", "command": {...}}`` and get an ``ack`` or ``error``.
  The runner pauses when the last client leaves and resumes on the next join.
  Commands may carry an ``actor`` (timeline attribution); clients may also send
  ``{"request_id": "...", "transcript": {...}}`` lines. Timeline entries arrive as
  ``{"type": "timeline"}`` messages (the welcome carries recent history).

AI care team / voice (see ``app/ai``):

* ``POST /api/rooms/{room_id}/orders``: spoken/typed order to the AI Perfusionist /
  AI Bedside RN, handled by the offline deterministic agent (no API key needed).
* ``POST /api/rooms/{room_id}/commands`` and ``/timeline``: used by the LiveKit voice
  worker to act and log as an AI team member.
* ``GET /api/rooms/{room_id}/timeline``, ``GET|PUT /api/rooms/{room_id}/ai-roles``.
* ``POST /api/livekit/token`` and ``GET /api/voice/config``.

Debrief (see ``app/ai/debriefer.py``):

* ``POST /api/rooms/{room_id}/end``: end the drill, freeze the room and save the
  structured session log (``session_{session_id}.json`` in ``SESSIONS_DIR``).
* ``GET /api/sessions``, ``GET /api/sessions/{session_id}``.
* ``POST /api/sessions/{session_id}/debrief``: ``DebriefReport`` (LLM when
  ``ANTHROPIC_API_KEY`` / ``GEMINI_API_KEY`` is set, otherwise deterministic).
* ``GET /api/sessions/{session_id}/debrief.md`` and ``/xapi``: exports.

Continuing education (CME / CE): ``/api/cme/*``, see ``app/cme/api.py``.

Role-based permissions on commands arrive in Step 3.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import secrets
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Literal

from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.cme.api import router as cme_router
from app.ai.agent_core import CareTeamAgent, LocalRoomPort
from app.ai.cast import CareTeamCast
from app.ai.debriefer import generate_debrief, to_markdown, to_xapi
from app.ai.livekit_token import livekit_config, livekit_room_name, llm_provider, make_participant_token
from app.engine.sim_runner import NullPublisher, Publisher, RedisPublisher, SimRunner
from app.models.commands import ClientMessage, Command
from app.models.debrief import DebriefReport
from app.engine.echo_window import tte_context
from app.models.telemetry import BloodGas, CommandAck, CommandError, CXRStudy, ECGStudy, LabReportOut, PacemakerStatus, TTEContext
from app.models.team import ClientTeam, TeamAck
from app.models.timeline import SYSTEM_ACTOR as SYSTEM_ACTOR_REF
from app.models.timeline import Actor, ClientTranscript, TimelineEntry, TranscriptIn
from app.engine.scenario_loader import scenario_catalog
from app.scenarios.loader import list_scenarios

log = logging.getLogger(__name__)
DEFAULT_SCENARIO = "ecpella_shock"
MAX_CLIENTS_PER_ROOM = 8


class RoomManager:
    def __init__(self, publisher: Publisher) -> None:
        self.publisher = publisher
        self.rooms: dict[str, SimRunner] = {}
        self.care_teams: dict[str, CareTeamAgent] = {}
        self._order_locks: dict[str, asyncio.Lock] = {}
        self._lock = asyncio.Lock()

    def get(self, room_id: str) -> SimRunner:
        room = self.rooms.get(room_id)
        if room is None:
            raise HTTPException(404, f"Room '{room_id}' is not running; join it first")
        return room

    def care_team(self, room_id: str) -> tuple[CareTeamAgent, asyncio.Lock]:
        room = self.get(room_id)
        agent = self.care_teams.get(room_id)
        if agent is None or agent.port.room is not room:
            agent = self.care_teams[room_id] = CareTeamAgent(LocalRoomPort(room))
        return agent, self._order_locks.setdefault(room_id, asyncio.Lock())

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
app.include_router(cme_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "engine": "lumped-parameter"}


@app.get("/scenarios")
def scenarios() -> list[dict[str, str]]:
    return [{"id": s["id"], "title": s["title"]} for s in scenario_catalog() if s["valid"]]


@app.get("/api/scenarios")
def api_scenarios(include_invalid: bool = False) -> list[dict]:
    """Scenario Selector catalogue, re-read from disk on every call so new files appear at once."""
    return [s for s in scenario_catalog() if s["valid"] or include_invalid]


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
    room.offer(queue, room.welcome().model_dump_json())
    member_id = room.team.connect(queue)
    room.team.send_state(member_id)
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
                if _is_team(raw):
                    team_msg = ClientTeam.model_validate_json(raw)
                    request_id = team_msg.request_id
                    ref = await room.team.handle(member_id, team_msg.team)
                    if team_msg.team.type not in ("rtc", "talking"):
                        room.offer(queue, TeamAck(request_id=request_id, action=team_msg.team.type, ref=ref).model_dump_json())
                    continue
                if _is_transcript(raw):
                    line = ClientTranscript.model_validate_json(raw)
                    t = line.transcript
                    entry = await room.log(t.kind, t.actor, t.text, t.channel)
                    reply = CommandAck(request_id=line.request_id, command_type="transcript", applied_at_tick=entry.tick)
                    room.offer(queue, reply.model_dump_json())
                    continue
                msg = ClientMessage.model_validate_json(raw)
                request_id = msg.request_id
                tick = await room.submit(msg.command, msg.actor, "ui")
                result = _command_result(room, msg.command.type)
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
        await room.team.disconnect(member_id)
        await manager.leave(room)


def _is_team(raw: str) -> bool:
    try:
        data = json.loads(raw)
    except ValueError:
        return False
    return isinstance(data, dict) and "team" in data and "command" not in data


def _is_transcript(raw: str) -> bool:
    try:
        data = json.loads(raw)
    except ValueError:
        return False
    return isinstance(data, dict) and "transcript" in data and "command" not in data


# ---------------------------------------------------------------- AI care team / voice
class OrderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=500)
    actor: Actor
    channel: Literal["text", "voice"] = "text"


class OrderReply(BaseModel):
    actor: Actor
    status: str
    speech: str


class OrderOut(BaseModel):
    replies: list[OrderReply]


class CommandIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command: Command
    actor: Actor
    channel: Literal["voice", "text", "ui", "ai"] = "voice"


class AiRoles(BaseModel):
    ai_perfusionist: bool = True
    ai_nurse: bool = True
    ai_rt: bool = True


TokenRole = Literal["attending", "fellow", "resident", "perfusionist", "app", "nurse"]


class TokenRequest(BaseModel):
    room_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    role: TokenRole
    name: str = Field(default="", max_length=60)
    member_id: str | None = Field(default=None, max_length=32, pattern=r"^[A-Za-z0-9_-]+$",
                                  description="Team roster id: used as the LiveKit identity so teammates can address each other.")

    @field_validator("role", mode="before")
    @classmethod
    def _lower(cls, v: object) -> object:
        return v.lower() if isinstance(v, str) else v


@app.post("/api/rooms/{room_id}/orders")
async def post_order(room_id: str, order: OrderIn) -> OrderOut:
    """A spoken (browser speech recognition) or typed order to the AI care team."""
    if order.actor.kind != "human":
        raise HTTPException(422, "Orders come from human team members")
    agent, lock = app.state.rooms.care_team(room_id)
    async with lock:
        replies = await agent.handle(order.text, order.actor, order.channel)
    return OrderOut(replies=[OrderReply(actor=r.actor, status=r.status, speech=r.speech) for r in replies])


@app.post("/api/rooms/{room_id}/commands")
async def post_command(room_id: str, body: CommandIn) -> CommandAck:
    """Apply a command on behalf of a team member (used by the LiveKit voice worker)."""
    room: SimRunner = app.state.rooms.get(room_id)
    try:
        tick = await room.submit(body.command, body.actor, body.channel)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    result = _command_result(room, body.command.type)
    return CommandAck(request_id=None, command_type=body.command.type, applied_at_tick=tick, result=result)


def _command_result(room: SimRunner, command_type: str) -> BloodGas | LabReportOut | PacemakerStatus | None:
    if command_type == "draw_abg":
        return room.sim.last_abg
    if command_type == "pacemaker_action" and room.sim.pacemaker is not None:
        return room.sim.pacemaker.status()
    if command_type == "order_lab_panel" and room.sim.last_lab is not None:
        return room.sim.lab_report_out(room.sim.last_lab)
    return None


@app.get("/api/rooms/{room_id}/labs")
def get_labs(room_id: str) -> list[LabReportOut]:
    """Every lab ordered in the room, newest first; values appear once resulted."""
    room: SimRunner = app.state.rooms.get(room_id)
    return list(reversed(room.sim.lab_reports()))


@app.post("/api/rooms/{room_id}/timeline")
async def post_timeline(room_id: str, line: TranscriptIn) -> TimelineEntry:
    room: SimRunner = app.state.rooms.get(room_id)
    return await room.log(line.kind, line.actor, line.text, line.channel)


@app.get("/api/rooms/{room_id}/timeline")
def get_timeline(room_id: str, since_seq: int = 0) -> list[TimelineEntry]:
    room: SimRunner = app.state.rooms.get(room_id)
    return [e for e in room.timeline if e.seq > since_seq]


@app.get("/api/rooms/{room_id}")
def get_room(room_id: str) -> dict:
    room: SimRunner = app.state.rooms.get(room_id)
    return {"room_id": room_id, "scenario_id": room.scenario.id, "tick": room.tick_index, "running": room.running,
            "cast": room.cast.model_dump()}


@app.get("/api/rooms/{room_id}/cast")
def get_cast(room_id: str) -> CareTeamCast:
    """Names, genders and voices of the AI-voiced team members in this room's case."""
    room: SimRunner = app.state.rooms.get(room_id)
    return room.cast


@app.get("/api/rooms/{room_id}/ai-roles")
def get_ai_roles(room_id: str) -> AiRoles:
    room: SimRunner = app.state.rooms.get(room_id)
    return AiRoles(**{r: r in room.ai_roles for r in AiRoles.model_fields})


@app.put("/api/rooms/{room_id}/ai-roles")
async def put_ai_roles(room_id: str, roles: AiRoles) -> AiRoles:
    """Which clinical roles the AI covers (a role staffed by a person is switched off)."""
    room: SimRunner = app.state.rooms.get(room_id)
    room.ai_roles = {r for r, on in roles.model_dump().items() if on}
    return roles


@app.get("/api/voice/config")
def voice_config() -> dict:
    cfg = livekit_config()
    return {
        "mode": "livekit" if cfg else "offline",
        "livekit_url": cfg.url if cfg else None,
        "llm_provider": llm_provider(),
        "ai_roles": ["ai_perfusionist", "ai_nurse", "ai_rt"],
    }


@app.post("/api/livekit/token")
def livekit_token(body: TokenRequest) -> dict:
    """Join token for ``room_{room_id}``. Without LiveKit keys returns ``mode: offline``
    (the browser then uses its own speech recognition and the offline AI agent)."""
    cfg = livekit_config()
    if cfg is None:
        return {"mode": "offline", "reason": "LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET not set"}
    identity = body.member_id or f"{body.role}-{secrets.token_hex(4)}"
    name = body.name.strip() or body.role.capitalize()
    room = livekit_room_name(body.room_id)
    token = make_participant_token(
        cfg,
        identity=identity,
        name=name,
        room=room,
        metadata={"role": body.role, "name": name, "room_id": body.room_id},
        dispatch_metadata={"room_id": body.room_id},
    )
    return {"mode": "livekit", "url": cfg.url, "token": token, "room": room, "identity": identity}


# ---------------------------------------------------------------- debrief
_SESSION_ID = r"^[A-Za-z0-9_-]{1,100}$"


class SessionStore:
    """Finished session logs and their debriefs: in memory, mirrored to SESSIONS_DIR as JSON."""

    def __init__(self, directory: str | None = None) -> None:
        self.dir = Path(directory or os.environ.get("SESSIONS_DIR", "sessions"))
        self.sessions: dict[str, dict] = {}
        self.reports: dict[str, DebriefReport] = {}

    def _path(self, prefix: str, session_id: str) -> Path:
        return self.dir / f"{prefix}_{session_id}.json"

    def save(self, session: dict) -> None:
        self.sessions[session["session_id"]] = session
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            self._path("session", session["session_id"]).write_text(json.dumps(session))
        except OSError as exc:
            log.warning("could not write session log: %s", exc)

    def get(self, session_id: str) -> dict:
        import re

        if not re.match(_SESSION_ID, session_id):
            raise HTTPException(404, "Unknown session")
        if session_id not in self.sessions:
            p = self._path("session", session_id)
            if not p.exists():
                raise HTTPException(404, "Unknown session")
            self.sessions[session_id] = json.loads(p.read_text())
        return self.sessions[session_id]

    def save_report(self, report: DebriefReport) -> None:
        self.reports[report.session_id] = report
        try:
            self._path("debrief", report.session_id).write_text(report.model_dump_json())
        except OSError as exc:
            log.warning("could not write debrief: %s", exc)

    def report(self, session_id: str) -> DebriefReport | None:
        if session_id in self.reports:
            return self.reports[session_id]
        p = self._path("debrief", session_id)
        if p.exists():
            self.reports[session_id] = DebriefReport.model_validate_json(p.read_text())
            return self.reports[session_id]
        return None

    def list(self) -> list[dict]:
        ids = set(self.sessions)
        if self.dir.exists():
            ids |= {p.stem.removeprefix("session_") for p in self.dir.glob("session_*.json")}
        out = []
        for sid in sorted(ids):
            s = self.get(sid)
            out.append({"session_id": sid, "room_id": s["room_id"], "scenario_id": s["scenario_id"],
                        "scenario_title": s["scenario_title"], "duration_s": s["duration_s"]})
        return out


def _sessions() -> SessionStore:
    store = getattr(app.state, "sessions", None)
    if store is None:
        store = app.state.sessions = SessionStore()
    return store


@app.post("/api/rooms/{room_id}/stop")
async def stop_scenario(room_id: str) -> dict:
    """Stop the running scenario for everyone in the room without saving a debrief session."""
    manager: RoomManager = app.state.rooms
    async with manager._lock:
        room = manager.rooms.pop(room_id, None)
        manager.care_teams.pop(room_id, None)
    if room is None:
        return {"stopped": False}
    await room.log("system", SYSTEM_ACTOR_REF, "Scenario stopped (no debrief).", "ui")
    await room.stop()
    return {"stopped": True}


class CaseControlIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actor: Actor | None = None


class PauseIn(CaseControlIn):
    paused: bool


@app.post("/api/rooms/{room_id}/pause")
async def pause_case(room_id: str, body: PauseIn) -> dict:
    """Pause or resume the patient clock for everyone in the room."""
    room: SimRunner = app.state.rooms.get(room_id)
    await room.set_paused(body.paused, body.actor)
    return {"paused": room.paused}


@app.post("/api/rooms/{room_id}/restart")
async def restart_case(room_id: str, body: CaseControlIn | None = None) -> dict:
    """Restart the same case from T+00:00 for everyone in the room. No debrief is saved."""
    manager: RoomManager = app.state.rooms
    room = manager.get(room_id)
    manager.care_teams.pop(room_id, None)  # drop pending read-backs / confirmations
    await room.restart(body.actor if body else None)
    return {"restarted": True, "scenario_id": room.scenario.id}


@app.get("/api/rooms/{room_id}/ecg")
def get_ecg(room_id: str) -> list[ECGStudy]:
    """12-lead EKGs for this room, newest first (tracing and measurements once printed)."""
    room: SimRunner = app.state.rooms.get(room_id)
    sim = room.sim
    return [sim.ecg_out(e) for e in reversed(sim.ecg_studies)]


@app.get("/api/rooms/{room_id}/cxr")
def get_cxr(room_id: str) -> list[CXRStudy]:
    """Portable chest films for this room, newest first (findings once resulted)."""
    room: SimRunner = app.state.rooms.get(room_id)
    sim = room.sim
    return [sim.cxr_out(s) for s in reversed(sim.cxr_studies)]


class TeeRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actor: Actor


@app.post("/api/rooms/{room_id}/tee")
async def request_tee(room_id: str, body: TeeRequestIn) -> TimelineEntry:
    """Bring up the echo on demand. Logged as an echo diagnostic so the debrief can time it."""
    room: SimRunner = app.state.rooms.get(room_id)
    return await room.log("result", body.actor, "Echo: TEE requested, images on screen.", "ui")


@app.post("/api/rooms/{room_id}/tte")
async def request_tte(room_id: str, body: TeeRequestIn) -> TimelineEntry:
    """Bring up the transthoracic echo. Logged as an echo diagnostic (same debrief timing as a TEE)."""
    room: SimRunner = app.state.rooms.get(room_id)
    return await room.log("result", body.actor, "Echo: TTE requested, images on screen.", "ui")


@app.get("/api/rooms/{room_id}/echo-context")
def get_echo_context(room_id: str) -> TTEContext:
    """Acoustic windows, pericardial collection and effusions for the transthoracic echo renderer."""
    room: SimRunner = app.state.rooms.get(room_id)
    return tte_context(room.sim)


@app.post("/api/rooms/{room_id}/end")
async def end_drill(room_id: str) -> dict:
    """End the drill: stop the room, save its session log. The next join to this room id starts a fresh run."""
    manager: RoomManager = app.state.rooms
    room = manager.get(room_id)
    session = room.end_session()
    # Wall-clock end time: lets a CME enrollment link only drills that ended after its pre-test.
    session["ended_at"] = datetime.now(UTC).isoformat()
    await room.log("system", SYSTEM_ACTOR_REF, "Drill ended: debrief generated from this point.", "ui")
    await room.stop()
    async with manager._lock:
        manager.rooms.pop(room_id, None)
        manager.care_teams.pop(room_id, None)
    _sessions().save(session)
    return {"session_id": session["session_id"], "duration_s": session["duration_s"]}


@app.get("/api/sessions")
def list_sessions() -> list[dict]:
    return _sessions().list()


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str) -> dict:
    return _sessions().get(session_id)


@app.post("/api/sessions/{session_id}/debrief")
async def debrief(session_id: str, refresh: bool = False) -> DebriefReport:
    store = _sessions()
    session = store.get(session_id)
    report = None if refresh else store.report(session_id)
    if report is None:
        report = await generate_debrief(session)
        store.save_report(report)
    return report


async def _report(session_id: str) -> tuple[dict, DebriefReport]:
    store = _sessions()
    session = store.get(session_id)
    report = store.report(session_id) or await debrief(session_id)
    return session, report


@app.get("/api/sessions/{session_id}/debrief.md", response_class=PlainTextResponse)
async def debrief_markdown(session_id: str) -> PlainTextResponse:
    session, report = await _report(session_id)
    return PlainTextResponse(
        to_markdown(report, session),
        media_type="text/markdown; charset=utf-8",
        headers={"content-disposition": f'attachment; filename="debrief_{session_id}.md"'},
    )


@app.get("/api/sessions/{session_id}/xapi")
async def debrief_xapi(session_id: str) -> dict:
    session, report = await _report(session_id)
    return to_xapi(report, session)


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
