"""AI care team (voice layer): order interpretation, guardrails, tool calls against the
simulator, closed-loop timeline, proactive escalation, HTTP endpoints and LiveKit tokens.

Everything here runs without LiveKit / OpenAI / Gemini keys: the offline agent uses
the same ToolBridge as the realtime voice worker."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.ai import voice_agent
from app.ai.agent_core import CareTeamAgent, LocalRoomPort
from app.ai.escalation import ESCALATE_AFTER_S
from app.ai.guardrails import review
from app.ai.livekit_token import LiveKitConfig, make_participant_token
from app.ai.orders import Clarify, Confirm, ToolIntent, interpret
from app.ai.tools import ToolBridge
from app.engine.sim_runner import TICK_HZ, SimRunner
from app.main import app
from app.models.commands import AdministerBolus, SetInfusion
from app.models.timeline import AI_NURSE, AI_PERFUSIONIST, Actor

DR = Actor(name="Dr Test", role="attending")


def _room(scenario: str, seconds: float = 2.0) -> SimRunner:
    r = SimRunner("t", scenario)
    for _ in range(int(seconds * TICK_HZ)):
        r.tick()
    return r


def _run(coro):  # noqa: ANN001, ANN202
    return asyncio.run(coro)


# ------------------------------------------------------------------ interpreter
@pytest.fixture(scope="module")
def ecpella() -> SimRunner:
    return _room("ecpella_shock")


@pytest.mark.parametrize(
    ("text", "tool", "args"),
    [
        ("norepi to 0.12", "titrate_infusion", {"drug_name": "norepinephrine", "rate": 0.12}),
        ("start dobutamine at 5", "titrate_infusion", {"drug_name": "dobutamine", "rate": 5.0}),
        ("vasopressin point zero four", "titrate_infusion", {"drug_name": "vasopressin", "rate": 0.04}),
        ("stop the epi", "titrate_infusion", {"drug_name": "epinephrine", "rate": 0.0}),
        ("give 250 ml albumin", "administer_fluid_bolus", {"volume_ml": 250.0, "fluid_type": "albumin"}),
        ("hang 1 unit of prbc", "transfuse_blood_product", {"product": "prbc", "units": 1}),
        ("give 300 ml of blood", "administer_fluid_bolus", {"volume_ml": 300.0, "fluid_type": "prbc"}),
        ("rpm 3600", "adjust_ecmo_settings", {"rpm": 3600}),
        ("sweep to 4.5", "adjust_ecmo_settings", {"sweep_gas": 4.5}),
        ("blender fdo2 to 60%", "adjust_ecmo_settings", {"fdo2": 0.6}),
        ("send a femoral gas", "request_diagnostic_update", {"type": "abg", "site": "femoral"}),
        ("is the aortic valve opening on echo", "request_diagnostic_update", {"type": "tee_status"}),
        ("circuit check please", "request_diagnostic_update", {"type": "circuit_check"}),
    ],
)
def test_interpreter_parses_clear_orders(ecpella: SimRunner, text: str, tool: str, args: dict) -> None:
    intents = interpret(text, ecpella.last_frame).intents
    assert intents == [ToolIntent(tool, args)]


@pytest.mark.parametrize(
    ("text", "who"),
    [
        ("turn up the pressor", AI_NURSE),
        ("give some fluid", AI_NURSE),
        ("increase the norepi", AI_NURSE),
        ("turn up the ecmo flow", AI_PERFUSIONIST),
        ("fio2 100%", AI_PERFUSIONIST),
        ("make it better", AI_NURSE),
    ],
)
def test_interpreter_asks_instead_of_guessing(ecpella: SimRunner, text: str, who: Actor) -> None:
    intents = interpret(text, ecpella.last_frame).intents
    assert len(intents) == 1 and isinstance(intents[0], Clarify)
    assert intents[0].actor == who


@pytest.mark.parametrize(
    ("text", "args"),
    [
        ("go to p6 on the impella", {"p_level": 6}),
        ("impella p-level 5", {"p_level": 5}),
        ("flush the purge", {"reset_purge": True}),
        ("reposition the impella", {"reposition_cannula": True}),
    ],
)
def test_interpreter_parses_impella_orders(text: str, args: dict) -> None:
    r = _room("preset_impella_suction", seconds=0.5)
    assert interpret(text, r.last_frame).intents == [ToolIntent("adjust_impella_settings", args)]


def test_interpreter_splits_combined_orders_and_routes_personas(ecpella: SimRunner) -> None:
    parsed = interpret("Perfusion, RPM 3600 and sweep to 4. Then give 500 of LR", ecpella.last_frame)
    assert parsed.addressed == AI_PERFUSIONIST
    assert parsed.intents == [
        ToolIntent("adjust_ecmo_settings", {"rpm": 3600, "sweep_gas": 4.0}),
        ToolIntent("administer_fluid_bolus", {"volume_ml": 500.0, "fluid_type": "crystalloid"}),
    ]
    assert interpret("yes, confirm", None).intents == [Confirm()]


# ------------------------------------------------------------------ guardrails
def test_guardrails_hold_fluid_in_pulmonary_oedema_and_refuse_overdose() -> None:
    r = _room("preset_va_ecmo_lv_distension")
    f = r.last_frame
    assert f.hemodynamics.pcwp > 22
    concern = review(AdministerBolus(ml=500), f)
    assert concern is not None and concern.level == "confirm" and "PCWP" in concern.text
    over = review(SetInfusion(drug="norepinephrine", rate=2.0), f)
    assert over is not None and over.level == "refuse"
    assert review(SetInfusion(drug="norepinephrine", rate=0.05), f) is None


# ------------------------------------------------------------------ agent against the simulator
def test_clear_order_is_read_back_executed_and_logged() -> None:
    r = _room("ecpella_shock")
    agent = CareTeamAgent(LocalRoomPort(r))
    replies = _run(agent.handle("norepinephrine to 0.15", DR))
    assert [x.status for x in replies] == ["done"]
    assert replies[0].actor == AI_NURSE and "0.15 mcg/kg/min" in replies[0].speech
    assert r.sim.drugs.rates()["norepinephrine"] == pytest.approx(0.15)
    kinds = [(e.kind, e.actor.name) for e in r.timeline]
    assert kinds == [("order", "Dr Test"), ("readback", "AI Bedside RN"), ("action", "AI Bedside RN")]
    assert r.timeline[-1].command == {"type": "set_infusion", "drug": "norepinephrine", "rate": 0.15, "rate_mcg_kg_min": None}
    r.tick()
    assert r.last_frame.infusions["norepinephrine"] == pytest.approx(0.15)


def test_ambiguous_order_changes_nothing() -> None:
    r = _room("ecpella_shock")
    before = dict(r.sim.drugs.rates())
    replies = _run(CareTeamAgent(LocalRoomPort(r)).handle("turn up the pressor", DR))
    assert replies[0].status == "needs_confirmation" and "Which drip" in replies[0].speech
    assert r.sim.drugs.rates() == before
    assert not any(e.kind == "action" for e in r.timeline)


def test_dangerous_order_waits_for_confirmation() -> None:
    r = _room("ecpella_shock")
    agent = CareTeamAgent(LocalRoomPort(r))
    first = _run(agent.handle("clamp the circuit", DR))
    assert first[0].status == "needs_confirmation" and first[0].actor == AI_PERFUSIONIST
    assert not r.sim.ecmo.clamped
    cancel = _run(agent.handle("no, hold off", DR))
    assert cancel[0].status == "info" and not r.sim.ecmo.clamped
    _run(agent.handle("clamp the circuit", DR))
    done = _run(agent.handle("yes, confirm", DR))
    assert done[0].status == "done" and r.sim.ecmo.clamped


def test_ecmo_order_moves_the_monitor_and_abg_reports_values() -> None:
    r = _room("ecpella_shock", seconds=4)
    agent = CareTeamAgent(LocalRoomPort(r))
    flow0 = r.last_frame.ecmo.flow_lpm
    rpm0 = r.last_frame.ecmo.rpm
    _run(agent.handle(f"perfusion, rpm {rpm0 + 500:.0f}", DR))
    for _ in range(4 * TICK_HZ):
        r.tick()
    assert r.last_frame.ecmo.rpm == rpm0 + 500
    assert r.last_frame.ecmo.flow_lpm > flow0 + 0.3
    gas = _run(agent.handle("send an abg", DR))
    assert gas[0].status == "info" and "pH 7." in gas[0].speech and "lactate" in gas[0].speech
    assert r.sim.last_abg is not None


def test_human_staffed_role_is_not_acted_on_by_ai() -> None:
    r = _room("ecpella_shock")
    r.ai_roles = {"ai_nurse"}
    replies = _run(CareTeamAgent(LocalRoomPort(r)).handle("rpm 3000", DR))
    assert replies[0].status == "not_ai"
    assert r.sim.ecmo.rpm != 3000


def test_tool_bridge_refuses_device_that_is_not_there() -> None:
    r = _room("healthy_baseline")
    res = _run(ToolBridge(LocalRoomPort(r)).adjust_ecmo_settings(rpm=3000))
    assert res.status == "refused"


# ------------------------------------------------------------------ escalation
def test_unaddressed_suction_triggers_one_callout_after_20_s() -> None:
    r = SimRunner("t", "preset_impella_suction")
    callouts = []
    for _ in range(int((ESCALATE_AFTER_S + 5) * TICK_HZ)):
        r.tick()
        callouts = [e for e in r.timeline if e.kind == "callout"]
    assert len(callouts) == 1
    c = callouts[0]
    assert c.actor == AI_NURSE and "suction" in c.text.lower()
    assert ESCALATE_AFTER_S <= c.sim_time_s <= ESCALATE_AFTER_S + 1


def test_relevant_intervention_restarts_the_escalation_clock() -> None:
    r = SimRunner("t", "preset_impella_suction")
    for _ in range(int(15 * TICK_HZ)):
        r.tick()
    _run(CareTeamAgent(LocalRoomPort(r)).handle("give 250 ml crystalloid", DR))
    for _ in range(int(10 * TICK_HZ)):
        r.tick()
    assert not any(e.kind == "callout" for e in r.timeline)


def test_escalation_respects_human_staffing() -> None:
    r = SimRunner("t", "preset_impella_suction")
    r.ai_roles = set()
    for _ in range(int((ESCALATE_AFTER_S + 2) * TICK_HZ)):
        r.tick()
    assert not any(e.kind == "callout" for e in r.timeline)


# ------------------------------------------------------------------ HTTP + WebSocket
@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    for k in ("REDIS_URL", "LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    with TestClient(app) as c:
        yield c


def _next(ws, pred, limit: int = 400) -> dict:  # noqa: ANN001
    for _ in range(limit):
        msg = json.loads(ws.receive_text())
        if pred(msg):
            return msg
    raise AssertionError("message not received")


def test_typed_order_over_http_updates_room_and_timeline(client: TestClient) -> None:
    assert client.post("/api/rooms/nope/orders", json={"text": "x", "actor": DR.model_dump()}).status_code == 404
    with client.websocket_connect("/ws/room/voice1?scenario=ecpella_shock") as ws:
        _next(ws, lambda m: m["type"] == "tick")
        res = client.post(
            "/api/rooms/voice1/orders",
            json={"text": "Dobutamine 5", "actor": {"name": "Dr Test", "role": "fellow"}, "channel": "voice"},
        )
        assert res.status_code == 200
        reply = res.json()["replies"][0]
        assert reply["status"] == "done" and reply["actor"]["role"] == "ai_nurse"
        action = _next(ws, lambda m: m["type"] == "timeline" and m["entry"]["kind"] == "action")
        assert action["entry"]["actor"]["name"] == "AI Bedside RN" and action["entry"]["channel"] == "voice"
        tick = _next(ws, lambda m: m["type"] == "tick" and "dobutamine" in m["frame"]["infusions"])
        assert tick["frame"]["infusions"]["dobutamine"] == 5
        timeline = client.get("/api/rooms/voice1/timeline").json()
        assert [e["kind"] for e in timeline][-3:] == ["order", "readback", "action"]
    with client.websocket_connect("/ws/room/voice1") as ws:
        welcome = _next(ws, lambda m: m["type"] == "welcome")
        assert any(e["kind"] == "order" for e in welcome["timeline"])


def test_ws_commands_carry_actor_and_transcripts_are_logged(client: TestClient) -> None:
    nurse = {"name": "RN Kim", "role": "nurse"}
    with client.websocket_connect("/ws/room/voice2?scenario=ecpella_shock") as ws:
        ws.send_text(json.dumps({"request_id": "a", "command": {"type": "set_ecmo", "sweep_lpm": 3}, "actor": nurse}))
        entry = _next(ws, lambda m: m["type"] == "timeline")["entry"]
        assert entry["actor"]["name"] == "RN Kim" and entry["text"] == "ECMO: sweep 3 L/min"
        ws.send_text(json.dumps({"request_id": "b", "transcript": {"kind": "speech", "text": "Echo is up", "actor": nurse}}))
        ack = _next(ws, lambda m: m["type"] == "ack" and m["request_id"] == "b")
        assert ack["command_type"] == "transcript"
    roles = client.put("/api/rooms/voice2/ai-roles", json={"ai_perfusionist": False, "ai_nurse": True}).json()
    assert roles == {"ai_perfusionist": False, "ai_nurse": True, "ai_rt": True}  # ai_rt defaults on
    assert client.get("/api/rooms/voice2/ai-roles").json() == roles


def test_worker_command_endpoint_rejects_invalid_device(client: TestClient) -> None:
    with client.websocket_connect("/ws/room/voice3?scenario=healthy_baseline") as ws:
        _next(ws, lambda m: m["type"] == "tick")
        body = {"command": {"type": "set_ecmo", "rpm": 3000}, "actor": AI_PERFUSIONIST.model_dump()}
        assert client.post("/api/rooms/voice3/commands", json=body).status_code == 409
        abg = client.post("/api/rooms/voice3/commands", json={"command": {"type": "draw_abg"}, "actor": AI_NURSE.model_dump()})
        assert abg.status_code == 200 and abg.json()["result"]["ph"] > 7.0


# ------------------------------------------------------------------ LiveKit tokens / worker
def test_token_endpoint_offline_without_keys(client: TestClient) -> None:
    res = client.post("/api/livekit/token", json={"room_id": "demo", "role": "Perfusionist"})
    assert res.status_code == 200 and res.json()["mode"] == "offline"
    assert client.get("/api/voice/config").json()["mode"] == "offline"
    assert client.post("/api/livekit/token", json={"room_id": "demo", "role": "janitor"}).status_code == 422


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def test_token_endpoint_signs_livekit_jwt(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIVEKIT_URL", "wss://example.invalid")
    monkeypatch.setenv("LIVEKIT_API_KEY", "APIkey")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "s3cret-s3cret-s3cret-s3cret-s3cret")
    body = client.post("/api/livekit/token", json={"room_id": "demo", "role": "Attending", "name": "Dr A"}).json()
    assert body["mode"] == "livekit" and body["room"] == "room_demo"
    head, claims_b64, sig = body["token"].split(".")
    expected = hmac.new(b"s3cret-s3cret-s3cret-s3cret-s3cret", f"{head}.{claims_b64}".encode(), hashlib.sha256).digest()
    assert _b64d(sig) == expected
    claims = json.loads(_b64d(claims_b64))
    assert claims["iss"] == "APIkey" and claims["video"]["room"] == "room_demo" and claims["video"]["roomJoin"]
    assert claims["attributes"]["role"] == "attending"
    assert claims["roomConfig"]["agents"][0]["agentName"] == "mcs-care-team"
    assert claims["exp"] > claims["nbf"]


def test_jwt_layout_is_stable() -> None:
    cfg = LiveKitConfig("wss://x", "k", "s")
    tok = make_participant_token(cfg, identity="id", name="n", room="room_r", metadata={"role": "app"}, now=1000)
    claims = json.loads(_b64d(tok.split(".")[1]))
    assert claims["sub"] == "id" and claims["nbf"] == 1000 and "roomConfig" not in claims


def test_voice_worker_exits_cleanly_without_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    assert voice_agent.main() == 0
    assert "OPENAI_API_KEY or GEMINI_API_KEY" in voice_agent.missing_config()
    assert voice_agent.room_id_from('{"room_id": "demo"}', "room_other") == "demo"
    assert voice_agent.room_id_from(None, "room_icu3") == "icu3"
    assert voice_agent.speaker_actor({"role": "nurse"}, "Kim").role == "nurse"
