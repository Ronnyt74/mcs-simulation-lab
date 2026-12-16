"""AI Respiratory Therapist (vent orders, gases, airway procedures, callouts, follow-ups) and the
oxygenator change (console control, RT off-pump line, debrief credit). Runs without any voice keys."""

from __future__ import annotations

import asyncio

import pytest

from app.ai.agent_core import CareTeamAgent, LocalRoomPort
from app.ai.debriefer import deterministic_report
from app.ai.escalation import AlarmEscalator
from app.ai.guardrails import review
from app.ai.orders import interpret
from app.engine.sim_runner import TICK_HZ, SimRunner
from app.models.commands import EcmoCircuitAction, InjectFault, OrderLabPanel, SetVentilator
from app.models.timeline import AI_NURSE, AI_RT, Actor

DR = Actor(name="Dr Test", role="attending")
FAILURE = "preset_vv_oxygenator_failure"


def _room(scenario: str, seconds: float = 2.0) -> SimRunner:
    r = SimRunner("rt", scenario)
    _ticks(r, seconds)
    return r


def _ticks(r: SimRunner, seconds: float) -> None:
    for _ in range(int(seconds * TICK_HZ)):
        r.tick()


def _say(r: SimRunner, text: str):  # noqa: ANN202
    return asyncio.run(CareTeamAgent(LocalRoomPort(r)).handle(text, DR, "text"))


def _rt_lines(r: SimRunner, kind: str | None = None) -> list[str]:
    return [e.text for e in r.timeline if e.actor.role == "ai_rt" and (kind is None or e.kind == kind)]


# ------------------------------------------------------------------ orders and ownership
@pytest.mark.parametrize(
    ("text", "tool", "args"),
    [
        ("RT, FiO2 100%", "adjust_ventilator", {"fio2": 1.0}),
        ("respiratory therapist, PEEP 12", "adjust_ventilator", {"peep": 12.0}),
        ("RT, rate 24", "adjust_ventilator", {"rate": 24.0}),
        ("suction the tube", "airway_procedure", {"action": "suction_ett"}),
        ("give albuterol through the vent", "airway_procedure", {"action": "inline_bronchodilator"}),
        ("reconnect the vent", "airway_procedure", {"action": "reconnect_circuit"}),
    ],
)
def test_rt_orders_are_understood(text: str, tool: str, args: dict) -> None:
    intent = interpret(text, None).intents[0]
    assert intent.tool == tool and intent.args == args  # type: ignore[union-attr]


def test_impella_suction_is_not_an_airway_order() -> None:
    assert all(getattr(i, "tool", None) != "airway_procedure" for i in interpret("impella suction, drop the p-level to 4", None).intents)


def test_rt_on_ecmo_owns_ventilator_fio2_when_addressed() -> None:
    r = _room(FAILURE)
    replies = _say(r, "RT, FiO2 100%")
    assert replies[-1].actor == AI_RT and replies[-1].status == "done"
    assert r.sim.gas.params.fio2 == pytest.approx(1.0)
    assert r.timeline[-1].kind == "action" and r.timeline[-1].actor == AI_RT


def test_vent_order_and_gas_are_the_rt_with_vent_context() -> None:
    r = _room(FAILURE)
    replies = _say(r, "PEEP 12")
    assert replies[-1].actor == AI_RT and r.sim.gas.params.peep == pytest.approx(12.0)
    gas = _say(r, "draw an ABG")[-1]
    assert gas.actor == AI_RT and "pH" in gas.speech and "That's on volume control" in gas.speech and "minute ventilation" in gas.speech


def test_when_a_person_staffs_rt_the_ai_rn_draws_gases_and_vent_orders_go_to_the_person() -> None:
    r = _room(FAILURE)
    r.ai_roles.discard("ai_rt")
    gas = _say(r, "draw an ABG")[-1]
    assert gas.actor == AI_NURSE and "That's on" not in gas.speech
    vent = _say(r, "PEEP 12")[-1]
    assert vent.status == "not_ai" and r.sim.gas.params.peep != pytest.approx(12.0)


def test_bronchodilator_refused_when_not_intubated() -> None:
    r = _room("healthy_baseline")
    assert r.last_frame.ventilator is not None and not r.last_frame.ventilator.intubated
    concern = review(SetVentilator(bronchodilator=True), r.last_frame)
    assert concern is not None and concern.level == "refuse"


# ------------------------------------------------------------------ engine: inline bronchodilator
def test_bronchodilator_eases_bronchospasm_and_peak_pressure() -> None:
    r = _room(FAILURE, 5)
    base_peak = r.last_frame.ventilator.peak_pressure
    r.apply(InjectFault(fault="bronchospasm", severity=1.0))
    _ticks(r, 5)
    spasm = r.last_frame.ventilator
    assert spasm.airway_resistance == pytest.approx(40.0) and spasm.peak_pressure > base_peak + 8
    r.apply(SetVentilator(bronchodilator=True))
    _ticks(r, 180)
    after = r.last_frame.ventilator
    # one dose relieves ~65% of the spasm (target 8 + 0.35 * 32 = 19.2), over a couple of minutes
    assert 18.5 <= after.airway_resistance <= 21.0
    assert after.peak_pressure < spasm.peak_pressure - 4 and after.bronchodilator_remaining_s > 0
    assert any(t.startswith("After the bronchodilator") and "resistance" in t for t in _rt_lines(r, "result"))


def test_bronchodilator_does_nothing_without_bronchospasm() -> None:
    r = _room(FAILURE, 5)
    before = r.last_frame.ventilator.airway_resistance
    r.apply(SetVentilator(bronchodilator=True))
    _ticks(r, 60)
    assert r.last_frame.ventilator.airway_resistance == pytest.approx(before)


# ------------------------------------------------------------------ proactive RT
def test_rt_calls_out_a_disconnect_quickly_and_reconnect_fixes_it() -> None:
    r = _room(FAILURE)
    r.apply(InjectFault(fault="vent_disconnect", severity=1.0))
    _ticks(r, 12)
    callouts = _rt_lines(r, "callout")
    assert callouts and "disconnect" in callouts[0].lower()
    replies = _say(r, "reconnect the vent")
    assert replies[-1].actor == AI_RT and replies[-1].status == "done"
    _ticks(r, 2)
    assert not r.last_frame.ventilator.disconnected


def test_rt_reports_high_peak_with_numbers_not_a_diagnosis() -> None:
    r = _room(FAILURE)
    r.apply(InjectFault(fault="bronchospasm", severity=1.0))
    _ticks(r, 20)
    callouts = [c for c in _rt_lines(r, "callout") if "airway pressure" in c]
    assert callouts and "peak" in callouts[0] and "resistance" in callouts[0]
    assert "bronchospasm" not in callouts[0].lower()


def test_rt_callouts_stay_quiet_when_the_role_is_staffed() -> None:
    r = _room(FAILURE)
    r.ai_roles.discard("ai_rt")
    r.apply(InjectFault(fault="vent_disconnect", severity=1.0))
    _ticks(r, 15)
    assert not _rt_lines(r)


def test_rt_reads_back_mechanics_after_a_vent_change() -> None:
    r = _room(FAILURE)
    r.apply(SetVentilator(tidal_volume_ml=450), DR)
    _ticks(r, 12)
    lines = _rt_lines(r, "result")
    assert any(t.startswith("Vent change is in") and "plateau" in t and "minute ventilation" in t for t in lines)


def test_escalator_honours_per_watch_delay() -> None:
    esc = AlarmEscalator()
    keys = {w.key: w.after_s for w in esc.watches}
    assert keys["vent_disconnect"] < 20 and keys["impella_suction"] is None


# ------------------------------------------------------------------ oxygenator change
def test_rt_speaks_up_when_the_pump_stops_for_an_oxygenator_change() -> None:
    r = _room(FAILURE)
    r.apply(EcmoCircuitAction(action="exchange_oxygenator"), DR)
    line = _rt_lines(r, "speech")[-1]
    assert line.startswith("Pump's off. Vent is on") and "FiO2" in line
    assert "?" not in line  # reports the settings; choosing FiO2 is the team's call


def _drill(script: dict[int, object], seconds: int, sid: str = FAILURE) -> dict:
    room = SimRunner(f"t-{sid}", sid)
    for tick in range(seconds * TICK_HZ):
        if tick % TICK_HZ == 0 and tick // TICK_HZ in script:
            room.apply(script[tick // TICK_HZ], DR)  # type: ignore[arg-type]
        room.tick()
    return room.end_session()


def test_safe_oxygenator_change_gets_full_credit() -> None:
    log = _drill({30: SetVentilator(fio2=1.0), 40: EcmoCircuitAction(action="exchange_oxygenator"),
                  100: OrderLabPanel(panel="ecmo_circuit_gas")}, 160)
    items = {c.id: c for c in deterministic_report(log).critical_actions}
    assert items["oxy_change_safe"].status == "pass"
    assert any("FiO2 100%" in e for e in items["oxy_change_safe"].evidence)
    assert items["change_oxygenator"].status == "pass"  # authored Preset 10 item


def test_unprepared_oxygenator_change_is_partial_and_no_change_adds_no_item() -> None:
    log = _drill({40: EcmoCircuitAction(action="exchange_oxygenator")}, 120)
    items = {c.id: c for c in deterministic_report(log).critical_actions}
    if log["trends"][0].get("vent_fio2", 1.0) < 0.9:
        assert items["oxy_change_safe"].status in ("partial", "missed")
    none = _drill({}, 30)
    assert "oxy_change_safe" not in {c.id for c in deterministic_report(none).critical_actions}


def test_membrane_failure_scenario_credits_the_actual_change() -> None:
    from app.ai.rubrics import rubric_for

    items = {i.id: i for i in rubric_for("vv_ards_membrane_failure")}
    assert "call_for_change" in items and "Change the clotted oxygenator" in items["call_for_change"].action
