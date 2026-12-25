"""Surgical microaxial pump, day 6: one suction alarm, two causes (moved inlet, then a bleeding axillary site)."""

from __future__ import annotations

import asyncio

import pytest

from app.ai.agent_core import CareTeamAgent, LocalRoomPort
from app.ai.debriefer import deterministic_report
from app.ai.rubrics import rubric_for
from app.engine.scenario_loader import load_definition, validate_scenario_physics
from app.engine.sim_runner import TICK_HZ, SimRunner
from app.models.commands import AdministerBolus, OrderLabPanel, SetImpella, SetInfusion, TransfuseBloodProduct
from app.models.timeline import Actor
from app.scenarios.loader import ScenarioRunner, build_simulation, load_scenario

SID = "surgical_microaxial_day_six"
DR = Actor(name="Dr Test", role="attending")

# Calibrated on the app patient, who has physiological variability switched on.
pytestmark = pytest.mark.variability


def _start(seconds: float) -> ScenarioRunner:
    r = build_simulation(load_scenario(SID))
    r.run(seconds)
    return r


def _means(r: ScenarioRunner, seconds: int) -> dict[str, float]:
    """Averages over a window, because suction comes and goes beat to beat."""
    rows = []
    for _ in range(seconds):
        r.run(1)
        h, imp = r.sim.hemodynamics, r.sim.impella
        assert imp is not None
        rows.append((h.mean_arterial_pressure, h.cvp, h.pcwp, imp.flow_lpm, float(imp.suction)))
    return dict(zip(("map", "cvp", "pcwp", "flow", "suction"), (sum(c) / len(c) for c in zip(*rows, strict=True)), strict=True))


def test_starts_on_the_surgical_pump_with_a_flat_line_and_good_perfusion() -> None:
    defn = load_definition(SID)
    assert defn is not None and validate_scenario_physics(defn).ok
    assert defn.initial_devices.impella is not None and defn.initial_devices.impella.model == "5.5"
    r = _start(60)
    h = r.sim.hemodynamics
    assert h.pulse_pressure < 5 and h.mean_arterial_pressure >= 65
    assert r.sim.lactate < 1.5
    assert r.sim.impella is not None and not r.sim.impella.suction


def test_first_alarm_is_position_and_second_is_an_empty_ventricle() -> None:
    r = _start(60)
    before = _means(r, 20)
    r.run(100)
    walk = _means(r, 30)
    assert walk["suction"] > 0.5
    assert abs(walk["cvp"] - before["cvp"]) < 2.5 and walk["pcwp"] > 14, "after the walk the ventricle is still full"
    r.sim.apply_command(SetImpella(position="correct"))
    r.run(20)
    assert _means(r, 20)["suction"] < 0.1
    r.run(330)
    bleed = _means(r, 60)
    assert bleed["suction"] > 0.1
    assert bleed["cvp"] < 5 and bleed["pcwp"] < 8, "the bleed empties both sides"
    assert r.sim.labs.hemoglobin < 9


def test_more_speed_does_not_rescue_the_bleed_and_blood_does() -> None:
    def play(rescue: bool) -> dict[str, float]:
        r = _start(200)
        r.sim.apply_command(SetImpella(position="correct"))
        r.run(400)
        if rescue:
            r.sim.apply_command(SetImpella(p_level=6))
            r.sim.apply_command(SetInfusion(drug="heparin", rate=0))
            r.sim.apply_command(TransfuseBloodProduct(product="prbc", units=2))
            r.run(200)
            r.sim.apply_command(TransfuseBloodProduct(product="prbc", units=2))
        else:
            r.sim.apply_command(SetImpella(p_level=9))
            r.run(200)
        r.run(120)
        return _means(r, 30)

    wrong, right = play(False), play(True)
    assert wrong["map"] < 60 and wrong["suction"] > 0.3
    assert right["map"] > wrong["map"] + 8 and right["suction"] < 0.1


def _log(actions: list[tuple[float, dict]], said: str | None = None) -> dict:
    events = [{"t_s": 120.0, "t": "T+02:00", "note": "The pump shifted during the walk"},
              {"t_s": 540.0, "t": "T+09:00", "note": "Time jump. Position has been corrected."}]
    return {"scenario_events": events, "trends": [],
            "actions": [{"t_s": t, "t": f"T+{t:.0f}s", "command_type": c["type"], "command": c} for t, c in actions],
            "communications": [{"t_s": 620.0, "t": "T+10:20", "text": said, "actor": {"kind": "human"}}] if said else []}


def test_answer_key_grades_the_two_alarms() -> None:
    item = next(i for i in rubric_for(SID) if i.id == "same_alarm_two_causes")
    good = [(200.0, {"type": "set_impella", "position": "correct"}), (600.0, {"type": "set_infusion", "drug": "heparin", "rate": 0.0}),
            (620.0, {"type": "transfuse_blood_product", "product": "prbc", "units": 2})]
    assert item.evaluate(_log(good, "He is bleeding into the shoulder"), {})[0] == "pass"
    assert item.evaluate(_log([*good, (610.0, {"type": "set_impella", "p_level": 9})]), {})[0] == "partial"
    status, lines = item.evaluate(_log([]), {})
    assert status == "missed" and any("Bedside pearl" in line for line in lines)


def _session(good: bool) -> dict[str, str]:
    """Play the whole case through the room, then read the debrief."""
    async def run() -> dict:
        r = SimRunner(f"surgical_{good}", SID)
        agent = CareTeamAgent(LocalRoomPort(r))
        orders: dict[int, list] = {
            150: ["echo please"], 200: [SetImpella(position="correct")],
            580: [OrderLabPanel(panel="cbc")], 600: [SetInfusion(drug="heparin", rate=0), SetImpella(p_level=6)],
            640: ["he is bleeding at the axillary site, call the surgeon", TransfuseBloodProduct(product="prbc", units=2)],
        } if good else {60: [SetImpella(p_level=9)], 170: [AdministerBolus(ml=1000)]}
        for tick in range(int(900 * TICK_HZ)):
            for order in orders.get(tick // TICK_HZ, []) if tick % TICK_HZ == 0 else []:
                if isinstance(order, str):
                    await agent.handle(order, DR)
                else:
                    await r.submit(order, DR, "ui")
            r.tick()
        return r.end_session()

    return {c.id: c.status for c in deterministic_report(asyncio.run(run())).critical_actions}


def test_debrief_scores_a_good_and_a_bad_session() -> None:
    good, bad = _session(True), _session(False)
    for item in (a.id for a in load_definition(SID).rubric.critical_actions):  # type: ignore[union-attr]
        assert good[item] == "pass", (item, good[item])
    assert good["same_alarm_two_causes"] == "pass"
    for item in ("avoid_raising_the_pump", "avoid_fluid_for_position", "reposition_the_pump", "hold_heparin", "replace_blood", "same_alarm_two_causes"):
        assert bad[item] != "pass", (item, bad[item])
