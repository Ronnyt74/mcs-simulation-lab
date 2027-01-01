"""Circuit pressure and haemolysis pair (``vv_ecmo_more_speed_no_more_flow``, ``va_ecmo_hemolysis_not_the_drainage``).

Two cases on reading pump speed, flow, circuit pressures and plasma-free haemoglobin together. The tests check that
each case passes the physics validator and carries an answer key, that the engine really shows the signature the
teaching rests on - a large speed rise that buys no flow, and a tripled membrane resistance behind a normal drainage
pressure - that the move the console invites makes it worse, and that the debrief grades the decision.
"""

from __future__ import annotations

import asyncio

import pytest

from app.ai.decision_nodes import decision_path
from app.ai.ecmo_circuit_cases import CASES
from app.ai.rubrics import rubric_for
from app.engine.case_catalog import CASE_TAGS
from app.engine.oxygenation import saturation
from app.engine.renal import RenalModel
from app.engine.scenario_loader import load_definition, validate_scenario_physics
from app.engine.sim_runner import TICK_HZ, SimRunner
from app.models.commands import AdministerBolus, EcmoCircuitAction, OrderLabPanel, SetECMO, SetInfusion
from app.models.timeline import Actor
from app.scenarios.loader import build_simulation, load_scenario

DR = Actor(name="Dr Test", role="attending")
pytestmark = pytest.mark.variability

DRAINAGE = "vv_ecmo_more_speed_no_more_flow"
OXYGENATOR = "va_ecmo_hemolysis_not_the_drainage"
SERIES = tuple(CASES)


def _run(sid: str, seconds: float, *commands: tuple[float, object]) -> dict:
    """Play a case in the room and return the finished session log."""
    r = SimRunner(f"circuit-{sid}-{len(commands)}", sid)
    pending = sorted(commands, key=lambda c: c[0])
    i = 0
    for tick in range(int(seconds * TICK_HZ)):
        while i < len(pending) and pending[i][0] <= tick / TICK_HZ:
            asyncio.run(r.submit(pending[i][1], DR, "ui"))  # type: ignore[arg-type]
            i += 1
        r.tick()
    return r.end_session()


def _resistance(sim) -> float:  # noqa: ANN001 - MCSSimulation
    e = sim.ecmo
    return e.transmembrane_pressure / max(e.flow_lpm, 0.1)


# ------------------------------------------------------------------ the patients
@pytest.mark.parametrize("sid", SERIES)
def test_both_cases_are_valid_tagged_and_carry_an_answer_key(sid: str) -> None:
    defn = load_definition(sid)
    assert defn is not None
    report = validate_scenario_physics(defn)
    assert report.ok, report
    assert sid in CASE_TAGS
    ids = {i.id for i in rubric_for(sid)}
    assert len(ids) >= 6
    assert any(i.startswith("circuit_") for i in ids), ids


# ------------------------------------------------------------------ 1. the speed went up, the flow did not
def test_the_pump_is_pulling_hard_and_receiving_little() -> None:
    r = build_simulation(load_scenario(DRAINAGE))
    r.run(70)
    e = r.sim.ecmo
    assert e is not None
    assert e.rpm == 4300
    assert e.mean_inlet < -140, e.mean_inlet
    assert e.flow_lpm < e.max_drainage_flow_lpm() + 0.05, "the drainage cannula is at its ceiling"
    assert r.sim.labs.pfhb > 85, "red cells are being destroyed in the suction zone"
    assert r.sim.hemodynamics.cvp < 6, "three and a half litres down overnight"


def test_more_speed_buys_no_flow_and_more_haemolysis() -> None:
    r = build_simulation(load_scenario(DRAINAGE))
    r.run(70)
    flow, inlet, pfhb = r.sim.ecmo.flow_lpm, r.sim.ecmo.mean_inlet, r.sim.labs.pfhb
    r.sim.apply_command(SetECMO(rpm=4600))
    r.run(120)
    assert r.sim.ecmo.flow_lpm <= flow + 0.15, (flow, r.sim.ecmo.flow_lpm)
    assert r.sim.ecmo.mean_inlet < inlet - 20, "the extra revolutions go into suction"
    assert r.sim.labs.pfhb > pfhb + 10, "and into haemolysis"


def test_lowering_the_speed_and_giving_volume_relieves_the_suction() -> None:
    r = build_simulation(load_scenario(DRAINAGE))
    r.run(70)
    pfhb = r.sim.labs.pfhb
    r.sim.apply_command(SetECMO(rpm=3400))
    r.sim.apply_command(SetInfusion(drug="furosemide", rate=0.0))
    r.sim.apply_command(AdministerBolus(ml=500))
    r.run(180)
    assert r.sim.ecmo.mean_inlet > -110, r.sim.ecmo.mean_inlet
    assert r.sim.labs.pfhb <= pfhb, "the haemolysis stops climbing once the suction is relieved"
    assert r.sim.ecmo.flow_lpm > 3.5, "most of the flow is kept at the lower speed"


# ------------------------------------------------------------------ 2. haemolysis with a normal drainage pressure
def test_the_drainage_pressure_is_normal_while_the_membrane_resistance_has_tripled() -> None:
    r = build_simulation(load_scenario(OXYGENATOR))
    r.run(70)
    e, labs = r.sim.ecmo, r.sim.labs
    assert e is not None
    assert e.mean_inlet > -65, ("the pump is not pulling excessively on the patient", e.mean_inlet)
    assert e.transmembrane_pressure > 120, e.transmembrane_pressure
    assert _resistance(r.sim) > 25, _resistance(r.sim)  # a clean membrane runs about 4-7 mmHg per L/min
    assert labs.pfhb > 95 and labs.platelets < 110
    assert r.sim.gas.post_oxy_po2 is not None
    assert saturation(r.sim.gas.post_oxy_po2) > 0.97, "gas transfer is the last thing to fail"


def test_changing_the_oxygenator_restores_the_resistance_and_the_flow() -> None:
    r = build_simulation(load_scenario(OXYGENATOR))
    r.run(70)
    flow = r.sim.ecmo.flow_lpm
    r.sim.apply_command(EcmoCircuitAction(action="exchange_oxygenator"))
    r.run(240)
    assert r.sim.ecmo.transmembrane_pressure < 30, r.sim.ecmo.transmembrane_pressure
    assert _resistance(r.sim) < 10
    assert r.sim.ecmo.flow_lpm > flow + 0.2, "the same speed moves more blood through a clean bundle"


def test_chasing_the_flow_with_speed_is_a_poor_trade() -> None:
    left = build_simulation(load_scenario(OXYGENATOR))
    left.run(70)
    dp, flow, pre = left.sim.ecmo.transmembrane_pressure, left.sim.ecmo.flow_lpm, left.sim.ecmo.mean_pre
    control = build_simulation(load_scenario(OXYGENATOR))
    control.run(70)
    left.sim.apply_command(SetECMO(rpm=5000))
    for _ in range(2):
        left.run(120)
        control.run(120)
    e = left.sim.ecmo
    assert e.transmembrane_pressure > dp + 10, "more blood forced through the same clot costs gradient"
    assert e.mean_pre > pre + 20, "and builds pressure on the inlet side of the bundle"
    assert e.flow_lpm < flow + 0.6, "for very little flow"
    assert left.sim.labs.pfhb > control.sim.labs.pfhb + 1.5, "and shears more red cells than leaving the speed alone"


def test_shear_across_a_clot_follows_the_pressure_drop_and_the_flow() -> None:
    """The same clot haemolyses harder when more blood is forced through it at a higher gradient."""
    r = build_simulation(load_scenario(OXYGENATOR))
    r.run(70)
    e = r.sim.ecmo
    assert e.thrombus_pressure_drop > 0.8 * e.transmembrane_pressure, "this membrane's gradient is thrombus, not fibrin"
    slow, fast = r.sim.labs.pfhb, None
    r.sim.apply_command(SetECMO(rpm=3600))
    r.run(120)
    at_low_speed = r.sim.labs.pfhb
    assert at_low_speed < slow, "less blood through the clot at a lower gradient destroys fewer cells"
    r.sim.apply_command(SetECMO(rpm=5000))
    r.run(120)
    fast = r.sim.labs.pfhb
    assert fast > at_low_speed, (at_low_speed, fast)


# ------------------------------------------------------------------ haemoglobinuria
def test_free_haemoglobin_darkens_the_urine() -> None:
    assert RenalModel._pigment(10.0) is None
    assert "tea" in (RenalModel._pigment(50.0) or "")
    assert "dark" in (RenalModel._pigment(120.0) or "")


@pytest.mark.parametrize("sid", SERIES)
def test_the_bedside_sees_pigmented_urine(sid: str) -> None:
    r = build_simulation(load_scenario(sid))
    r.run(70)
    assert "pigmented" in (r.sim.renal.urine_appearance or ""), r.sim.renal.urine_appearance


# ------------------------------------------------------------------ the debrief
def test_the_drainage_case_grades_the_decision_and_renders_a_path() -> None:
    log = _run(DRAINAGE, 200, (30.0, SetECMO(rpm=3400)), (40.0, AdministerBolus(ml=500)),
               (50.0, OrderLabPanel(panel="hemolysis_bmp")))
    report = decision_path(log)
    assert report is not None and report.nodes
    assert report.nodes[0].status == "pass", report.nodes[0].lines
    item = next(i for i in rubric_for(DRAINAGE) if i.id == "circuit_speed_without_flow")
    status, lines = item.evaluate(log, {})
    assert status == "pass"
    assert any("limiting step is drainage" in line for line in lines)


def test_the_oxygenator_case_marks_the_speed_chase() -> None:
    log = _run(OXYGENATOR, 200, (30.0, SetECMO(rpm=4600)))
    item = next(i for i in rubric_for(OXYGENATOR) if i.id == "circuit_shear_at_the_oxygenator")
    status, lines = item.evaluate(log, {})
    assert status == "missed", lines
    assert any("thrombosing bundle" in line for line in lines)
    report = decision_path(log)
    assert report is not None
    assert any("Walk the circuit" == a.title for a in report.anchors)
