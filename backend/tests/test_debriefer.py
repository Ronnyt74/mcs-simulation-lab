"""Debrief engine: session event recorder, latency metrics, rubric, counterfactual replay,
DebriefReport schema, LLM merge/fallback and the HTTP endpoints, on VA-ECMO + microaxial pump session logs."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.ai import debriefer
from app.ai.agent_core import CareTeamAgent, LocalRoomPort
from app.ai.debriefer import classify_order, deterministic_report, generate_debrief, merge_llm, to_markdown, to_xapi
from app.engine.event_logger import compute_metrics, fmt_t
from app.engine.sim_runner import TICK_HZ, SimRunner
from app.main import app
from app.models.commands import InsertImpella
from app.models.debrief import DOMAINS, DebriefNarrative, DebriefReport
from app.models.timeline import Actor

DR = Actor(name="Dr Lee", role="attending")
RN = Actor(name="RN Kim", role="nurse")


def _act(t: float, ctype: str, actor: dict, delta: dict, **command) -> dict:
    return {"t_s": t, "t": fmt_t(t), "actor": actor, "channel": "ui", "command_type": ctype,
            "command": {"type": ctype, **command}, "delta": delta, "response": {}}


def _comm(t: float, kind: str, actor: dict, text: str) -> dict:
    return {"t_s": t, "t": fmt_t(t), "kind": kind, "actor": actor, "text": text, "channel": "voice"}


def _breach(key: str, onset: float, resolved: float | None) -> dict:
    return {"key": key, "label": key, "onset_s": onset, "onset": fmt_t(onset), "resolved_s": resolved,
            "resolved": fmt_t(resolved) if resolved is not None else None, "duration_s": None, "worst": 0}


SAMPLE_ECPELLA_LOG = {
    "session_id": "sample-1", "room_id": "sample", "scenario_id": "ecpella_shock",
    "scenario_title": "Post-AMI cardiogenic shock on VA-ECMO: worsening LV distension", "duration_s": 400.0,
    "breaches": [_breach("aortic_valve_closed", 62.0, 250.0), _breach("pcwp_high", 70.0, None),
                 _breach("impella_suction", 300.0, 330.0)],
    "actions": [
        _act(95.0, "draw_abg", RN.model_dump(), {"site": {"from": None, "to": "right_radial"}}, site="right_radial"),
        _act(120.0, "set_ecmo", DR.model_dump(), {"sweep_lpm": {"from": 3, "to": 4}}, sweep_lpm=4),  # not venting
        _act(196.0, "insert_impella", DR.model_dump(), {"model": {"from": None, "to": "CP"}, "p_level": {"from": None, "to": 4}},
             model="CP", p_level=4),
        _act(310.0, "set_impella", DR.model_dump(), {"p_level": {"from": 8, "to": 9}}, p_level=9),  # wrong way in suction
        _act(345.0, "set_impella", RN.model_dump(), {"p_level": {"from": 9, "to": 5}}, p_level=5),
    ],
    "communications": [
        _comm(80.0, "order", DR.model_dump(), "turn up the pressor"),
        _comm(80.5, "clarify", {"name": "AI Bedside RN", "role": "ai_nurse", "kind": "ai"}, "Which drip and to what rate?"),
        _comm(90.0, "order", DR.model_dump(), "norepinephrine to 0.1"),
        _comm(91.0, "order", DR.model_dump(), "yes, confirm"),
        _comm(94.0, "order", DR.model_dump(), "send a gas"),
        _comm(150.0, "callout", {"name": "AI Perfusionist", "role": "ai_perfusionist", "kind": "ai"}, "Aortic valve still not opening"),
    ],
    "diagnostics": [{"t_s": 95.0, "t": fmt_t(95.0), "type": "abg", "actor": RN.model_dump()}],
    "scenario_events": [], "trends": [],
}


# ------------------------------------------------------------------ latency metrics
def test_latency_metrics_on_sample_ecpella_log() -> None:
    m = compute_metrics(SAMPLE_ECPELLA_LOG, classify_order)
    assert m["time_to_first_diagnostic"]["seconds"] == pytest.approx(33.0)  # 62 -> ABG at 95
    assert m["time_to_lv_venting"]["seconds"] == pytest.approx(134.0)  # 62 -> Impella at 196 (sweep change ignored)
    assert m["time_to_suction_correction"]["seconds"] == pytest.approx(45.0)  # 300 -> P9->P5 at 345 (P8->P9 ignored)
    c = m["closed_loop_compliance"]
    assert (c["explicit_orders"], c["verbal_orders"]) == (2, 3)  # "yes, confirm" is an acknowledgement, not an order
    assert c["rate"] == pytest.approx(2 / 3, abs=1e-3)
    assert c["non_explicit_examples"] == ["turn up the pressor"]
    assert m["escalation_callouts"] == 1 and m["safety_pushbacks"] == 1
    assert m["unresolved_breaches"] == ["pcwp_high"]


def test_latency_not_applicable_and_missed() -> None:
    log = {**SAMPLE_ECPELLA_LOG, "breaches": [_breach("aortic_valve_closed", 10.0, None)], "actions": [], "diagnostics": []}
    m = compute_metrics(log, classify_order)
    assert m["time_to_lv_venting"] == {**m["time_to_lv_venting"], "applicable": True, "seconds": None}
    assert m["time_to_suction_correction"]["applicable"] is False


@pytest.mark.parametrize(
    ("text", "explicit"),
    [("norepinephrine to 0.1", True), ("RPM 3800", True), ("give 500 ml albumin", True), ("send a femoral gas", True),
     ("turn up the pressor", False), ("give some fluid", False), ("more flow", False)],
)
def test_closed_loop_classifier(text: str, explicit: bool) -> None:
    assert (classify_order(text) == ["tool"]) is explicit


# ------------------------------------------------------------------ rubric + schema
def test_deterministic_report_schema_and_rubric_on_sample() -> None:
    rep = deterministic_report(SAMPLE_ECPELLA_LOG)
    again = DebriefReport.model_validate_json(rep.model_dump_json())
    assert again == rep
    assert [d.domain for d in rep.domains] == list(DOMAINS)
    assert all(0 <= d.score <= 25 for d in rep.domains)
    assert rep.overall_score == pytest.approx(sum(d.score for d in rep.domains), abs=0.11)
    status = {a.id: a.status for a in rep.critical_actions}
    assert status["lv_recognise"] == "pass"  # ABG 33 s after onset
    assert status["lv_vent"] == "pass"  # 134 s <= 180 s
    assert status["lv_resolved"] == "partial"  # AV reopened, PCWP still high
    assert status["crm_alarms"] == "partial"  # one escalation
    vent = next(a for a in rep.critical_actions if a.id == "lv_vent")
    assert any(e.startswith("T+03:16") for e in vent.evidence)
    assert {r.role for r in rep.role_feedback} == {"physician", "perfusionist", "nursing"}
    badges = {b.key: b for b in rep.latencies}
    assert badges["time_to_lv_venting"].display == "02m 14s"


# ------------------------------------------------------------------ recorded ECPELLA session
@pytest.fixture(scope="module")
def ecpella_session() -> dict:
    async def run() -> dict:
        r = SimRunner("ecp", "preset_va_ecmo_lv_distension")
        agent = CareTeamAgent(LocalRoomPort(r))
        script = {30: "send an abg", 40: "turn up the pressor", 45: "norepi to 0.05"}
        for tick in range(int(170 * TICK_HZ)):
            if tick % TICK_HZ == 0 and tick // TICK_HZ in script:
                await agent.handle(script[tick // TICK_HZ], DR)
            if tick == 100 * TICK_HZ:
                await r.submit(InsertImpella(model="CP", p_level=5), DR, "ui")
            r.tick()
        return r.end_session()

    return asyncio.run(run())


def test_recorder_captures_breaches_actions_and_responses(ecpella_session: dict) -> None:
    s = ecpella_session
    keys = {b["key"] for b in s["breaches"]}
    assert {"aortic_valve_closed", "pcwp_high"} <= keys
    av = next(b for b in s["breaches"] if b["key"] == "aortic_valve_closed")
    assert av["onset_s"] < 5 and av["resolved_s"] is not None and av["resolved_s"] > 100  # vented by the Impella
    imp = next(a for a in s["actions"] if a["command_type"] == "insert_impella")
    assert imp["t"] == "T+01:40" and imp["actor"]["name"] == "Dr Lee"
    after = imp["response"]["after_60s"]
    assert after is not None and after["pcwp"] < imp["response"]["before"]["pcwp"]
    norepi = next(a for a in s["actions"] if a["command_type"] == "set_infusion")
    assert norepi["delta"]["rate"] == {"from": 0.0, "to": 0.05} and norepi["actor"]["role"] == "ai_nurse"
    assert any(c["kind"] == "clarify" for c in s["communications"])
    assert s["diagnostics"][0]["type"] == "abg" and s["diagnostics"][0]["t_s"] == pytest.approx(30.0)
    assert len(s["trends"]) >= 160 and {"map", "pcwp", "total_flow"} <= set(s["trends"][0])
    assert s["command_log"] and s["end_tick"] == 170 * TICK_HZ
    json.dumps(s)  # serialisable as session_{id}.json


def test_recorded_session_latencies(ecpella_session: dict) -> None:
    m = compute_metrics(ecpella_session, classify_order)
    assert m["time_to_first_diagnostic"]["seconds"] == pytest.approx(30.0, abs=0.1)
    assert m["time_to_lv_venting"]["seconds"] == pytest.approx(100.0, abs=0.5)
    assert m["closed_loop_compliance"]["rate"] == pytest.approx(2 / 3, abs=1e-3)


def test_counterfactual_replay_vents_earlier_and_lowers_pcwp(ecpella_session: dict) -> None:
    rep = asyncio.run(generate_debrief(ecpella_session, use_env_llm=False))
    cf = rep.counterfactual
    assert cf is not None and cf.simulated and cf.metric == "pcwp"
    assert cf.counterfactual_value < cf.observed_value
    assert cf.inflection_t == "T+00:00" and "T+00:30" in cf.alternative
    assert rep.generated_by == "deterministic"


# ------------------------------------------------------------------ LLM merge / fallback
def test_llm_output_is_validated_and_kept_grounded() -> None:
    base = deterministic_report(SAMPLE_ECPELLA_LOG)

    async def fake_llm(system: str, user: str) -> DebriefNarrative:
        payload = json.loads(user)
        assert "metrics" in payload and "ELSO" in system
        return DebriefNarrative.model_validate({
            "domains": [{"domain": d.domain, "score": 25.0, "rationale": "llm rationale"} for d in base.domains],
            "team_summary": "LLM summary.",
            "role_feedback": [r.model_dump() for r in base.role_feedback],
        })

    rep = asyncio.run(generate_debrief({**SAMPLE_ECPELLA_LOG, "command_log": None}, llm=fake_llm))
    assert rep.generated_by == "llm:custom" and rep.team_summary == "LLM summary."
    assert rep.critical_actions == base.critical_actions  # facts are not the LLM's to change
    for new, old in zip(rep.domains, base.domains):
        assert new.score <= old.score + 5.0 + 1e-9 and new.rationale == "llm rationale"
    assert rep.overall_score == pytest.approx(sum(d.score for d in rep.domains), abs=0.11)


def test_llm_failure_falls_back_to_deterministic() -> None:
    async def broken(system: str, user: str) -> DebriefNarrative:
        return {"not": "a report"}  # type: ignore[return-value]

    rep = asyncio.run(generate_debrief({**SAMPLE_ECPELLA_LOG, "command_log": None}, llm=broken))
    assert rep.generated_by.startswith("deterministic (LLM unavailable")
    assert rep.critical_actions == deterministic_report(SAMPLE_ECPELLA_LOG).critical_actions


def test_claude_path_uses_structured_output(monkeypatch: pytest.MonkeyPatch) -> None:
    base = deterministic_report(SAMPLE_ECPELLA_LOG)
    seen: dict = {}

    class FakeMessages:
        async def parse(self, **kw):  # noqa: ANN003, ANN202
            seen.update(kw)
            narrative = DebriefNarrative(domains=list(base.domains), team_summary=base.team_summary,
                                         role_feedback=list(base.role_feedback))
            return type("R", (), {"stop_reason": "end_turn", "parsed_output": narrative})()

    class FakeClient:
        def __init__(self, **kw: object) -> None:
            seen.update(kw)
            self.messages = FakeMessages()

    import anthropic

    monkeypatch.setattr(anthropic, "AsyncAnthropic", FakeClient)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    rep = asyncio.run(generate_debrief({**SAMPLE_ECPELLA_LOG, "command_log": None}))
    assert seen["output_format"] is DebriefNarrative and seen["model"] == "claude-sonnet-5-5"
    assert seen["timeout"] < 120.0, "the call must give up before the debrief page's proxy does"
    assert rep.generated_by == "llm:claude-sonnet-5-5"


def test_merge_clamps_scores() -> None:
    base = deterministic_report(SAMPLE_ECPELLA_LOG)
    low = DebriefNarrative(domains=[d.model_copy(update={"score": 0.0}) for d in base.domains],
                           team_summary=base.team_summary, role_feedback=list(base.role_feedback))
    merged = merge_llm(base, low, "llm:x")
    for m, b in zip(merged.domains, base.domains):
        assert m.score == pytest.approx(max(0.0, b.score - 5.0))


# ------------------------------------------------------------------ exports
def test_markdown_and_xapi_exports() -> None:
    rep = deterministic_report(SAMPLE_ECPELLA_LOG)
    md = to_markdown(rep, SAMPLE_ECPELLA_LOG)
    assert "# Simulation debrief" in md and "## Critical action checklist" in md and "T+03:16" in md
    x = to_xapi(rep, SAMPLE_ECPELLA_LOG)
    assert x["version"] == "1.0.3"
    team, *people = x["statements"]
    assert team["actor"]["objectType"] == "Group" and {p["actor"]["name"] for p in people} == {"Dr Lee", "RN Kim"}
    r = team["result"]
    assert r["score"]["raw"] == rep.overall_score and r["duration"] == "PT400S"
    assert team["verb"]["id"] == "http://adlnet.gov/expapi/verbs/completed"


# ------------------------------------------------------------------ HTTP
@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path) -> Iterator[TestClient]:  # noqa: ANN001
    for k in ("REDIS_URL", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SESSIONS_DIR", str(tmp_path))
    with TestClient(app) as c:
        app.state.sessions = None
        yield c


def test_end_drill_and_debrief_endpoints(client: TestClient, tmp_path) -> None:  # noqa: ANN001
    with client.websocket_connect("/ws/room/deb1?scenario=preset_va_ecmo_lv_distension") as ws:
        for _ in range(15):
            ws.receive_text()
        assert client.post("/api/rooms/deb1/orders", json={"text": "norepi to 0.05", "actor": DR.model_dump()}).status_code == 200
        ended = client.post("/api/rooms/deb1/end").json()
    sid = ended["session_id"]
    assert (tmp_path / f"session_{sid}.json").exists()
    assert client.post("/api/rooms/deb1/orders", json={"text": "x", "actor": DR.model_dump()}).status_code == 404
    log = client.get(f"/api/sessions/{sid}").json()
    assert log["actions"][0]["command_type"] == "set_infusion"
    rep = DebriefReport.model_validate(client.post(f"/api/sessions/{sid}/debrief").json())
    assert rep.session_id == sid and rep.generated_by == "deterministic"
    assert (tmp_path / f"debrief_{sid}.json").exists()
    md = client.get(f"/api/sessions/{sid}/debrief.md")
    assert md.status_code == 200 and md.text.startswith("# Simulation debrief")
    assert client.get(f"/api/sessions/{sid}/xapi").json()["statements"][0]["result"]["score"]["raw"] == rep.overall_score
    assert any(s["session_id"] == sid for s in client.get("/api/sessions").json())
    assert client.get("/api/sessions/../etc").status_code == 404


def test_tee_on_demand_is_logged_and_stop_scenario_saves_nothing(client: TestClient, tmp_path) -> None:  # noqa: ANN001
    with client.websocket_connect("/ws/room/stop1?scenario=preset_va_ecmo_lv_distension") as ws:
        for _ in range(15):
            ws.receive_text()
        tee = client.post("/api/rooms/stop1/tee", json={"actor": DR.model_dump()}).json()
        assert tee["kind"] == "result" and tee["text"].startswith("Echo:")
        runner = app.state.rooms.rooms["stop1"]
        assert any(d.get("type") == "tee" for d in runner.events.diagnostics)
        assert client.post("/api/rooms/stop1/stop").json() == {"stopped": True}
    assert "stop1" not in app.state.rooms.rooms
    assert not list(tmp_path.glob("session_*.json"))
    assert client.post("/api/rooms/stop1/stop").json() == {"stopped": False}


def test_debriefer_module_documents_keys() -> None:
    assert "ANTHROPIC_API_KEY" in debriefer.__doc__ and "GEMINI_API_KEY" in debriefer.__doc__


def test_session_log_carries_pv_loop_snapshots(ecpella_session: dict) -> None:
    """Case start, one per action (coalesced), and end of drill: with the loops that explain them."""
    snaps = ecpella_session["pv_snapshots"]
    kinds = [s["kind"] for s in snaps]
    assert kinds[0] == "start" and kinds[-1] == "end"
    assert 3 <= len(snaps) <= 10
    vent = next(s for s in snaps if "Microaxial pump" in s["label"])
    assert vent["action_s"] == pytest.approx(100.0, abs=0.5)
    assert vent["t_s"] == pytest.approx(160.0, abs=1.0)  # the loop one minute after the pump went in
    start, end = snaps[0], snaps[-1]
    assert start["lv"]["points"] and start["rv"] is not None
    # the pump unloaded the distended LV: lower end-diastolic pressure, less oxygen demand
    assert end["lv"]["edp"] < start["lv"]["edp"]
    assert end["lv"]["pva_mmhg_ml"] < start["lv"]["pva_mmhg_ml"]
    assert {"lv_edv", "lv_ea", "lv_sw_j"} <= set(ecpella_session["trends"][0])
    json.dumps(snaps)


# ------------------------------------------------------------------ nothing done, nothing earned
IDLE_CASES = ("ecpella_shock", "preset_impella_suction", "cs_va_ecmo_lv_distension",
              "lvad_acute_rv_failure_suction", "impella_trap_low_flow_underfilled",
              "shock_when_not_to_offer_a_pump", "device_selection_postcardiotomy_lv_vent")


@pytest.mark.parametrize("scenario_id", IDLE_CASES)
def test_a_drill_nobody_touched_scores_nothing(scenario_id: str) -> None:
    """Opening a case and watching it must score 0: points are for work done, not for staying still.

    Items whose trigger state never arose are reported as "n/a" (not scored) rather than passed, and
    credit for not making a harmful move goes only to a team that actually worked the case.
    """
    room = SimRunner(f"idle-{scenario_id}", scenario_id)
    for _ in range(300 * TICK_HZ):
        room.tick()
    log = room.end_session()
    report = deterministic_report(log, compute_metrics(log))
    assert report.overall_score == 0.0
    assert all(d.score == 0.0 for d in report.domains)
    assert all(a.status in ("missed", "n/a") for a in report.critical_actions)
    assert "## Critical action checklist" in to_markdown(report, log)
