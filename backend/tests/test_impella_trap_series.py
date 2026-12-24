"""Bedside trap series for the percutaneous left-sided microaxial pump (``impella_trap_*``).

A faculty tutoring set in which the console appears to be telling the team what to do and is not:
low flow from an underfilled ventricle, a right ventricle that starves the pump, a flat arterial
trace with good perfusion, haemolysis after a speed change, and two pumps competing for one
circulation. The tests check that each case passes the physics validator, that the engine shows the
behaviour each teaching point rests on (including the trap - the wrong move must make it worse), and
that the answer-key debrief item grades the key decision.
"""

from __future__ import annotations

import pytest

from app.ai.rubrics import rubric_for
from app.engine.case_catalog import CASE_TAGS
from app.engine.scenario_loader import load_definition, validate_scenario_physics
from app.models.commands import AdministerBolus, InjectFault, SetECMO, SetImpella
from app.scenarios.loader import build_simulation, load_scenario

LOW_FLOW = "impella_trap_low_flow_underfilled"
RV_FAILURE = "impella_trap_rv_failure_starves_the_pump"
FLAT_LINE = "impella_trap_flat_line_good_perfusion"
HEMOLYSIS = "impella_trap_hemolysis_on_support"
TWO_PUMPS = "impella_trap_two_pumps_one_circulation"
SERIES = (LOW_FLOW, RV_FAILURE, FLAT_LINE, HEMOLYSIS, TWO_PUMPS)

# The cases were calibrated on the app patient, who has physiological variability switched on.
pytestmark = pytest.mark.variability


@pytest.mark.parametrize("sid", SERIES)
def test_series_cases_pass_physics_validation_and_are_tagged_with_an_answer_key(sid: str) -> None:
    defn = load_definition(sid)
    assert defn is not None
    report = validate_scenario_physics(defn)
    assert report.ok, report
    assert sid in CASE_TAGS
    ids = {i.id for i in rubric_for(sid)}
    assert len(ids) >= 6
    assert any(i.startswith("trap_") for i in ids), ids


# ------------------------------------------------------------------ Case 1: low flow, underfilled LV
def test_low_flow_case_gets_worse_with_more_speed_and_better_with_less() -> None:
    r = build_simulation(load_scenario(LOW_FLOW))
    r.run(40)
    imp = r.sim.impella
    assert imp is not None
    base_flow = imp.flow_lpm
    assert 2.2 <= base_flow <= 3.6, base_flow

    # The trap: more speed in a chamber that cannot feed the pump.
    r.sim.apply_command(SetImpella(p_level=9))
    r.run(40)
    assert imp.suction, "a higher performance level should provoke inlet obstruction"
    assert imp.flow_lpm < base_flow

    # The fix: less speed and more preload.
    r.sim.apply_command(SetImpella(p_level=4))
    r.sim.apply_command(AdministerBolus(ml=500))
    r.run(60)
    assert not imp.suction
    assert r.sim.hemodynamics.mean_arterial_pressure > 65


# ------------------------------------------------------------------ Case 2: the RV starves the pump
def test_rv_failure_case_shows_high_cvp_with_a_low_wedge() -> None:
    r = build_simulation(load_scenario(RV_FAILURE))
    r.run(45)
    h = r.sim.hemodynamics
    assert h.cvp >= 18, h.cvp
    assert h.pcwp <= 13, h.pcwp
    assert h.cvp > h.pcwp, "blood should be piling up in front of the right ventricle"
    assert r.sim.impella is not None and r.sim.impella.flow_lpm < 3.2


# ------------------------------------------------------------------ Case 3: flat trace, good perfusion
def test_flat_trace_case_perfuses_well_despite_almost_no_pulse_pressure() -> None:
    r = build_simulation(load_scenario(FLAT_LINE))
    r.run(45)
    h = r.sim.hemodynamics
    assert h.pulse_pressure <= 12, h.pulse_pressure
    assert h.mean_arterial_pressure >= 68
    assert r.sim.lactate <= 2.5
    assert r.sim.renal.urine_ml_h >= 40
    imp = r.sim.impella
    assert imp is not None and not imp.suction


def test_flat_trace_case_more_support_does_not_improve_perfusion() -> None:
    r = build_simulation(load_scenario(FLAT_LINE))
    r.run(40)
    before = (r.sim.hemodynamics.mean_arterial_pressure, r.sim.renal.urine_ml_h)
    r.sim.apply_command(SetImpella(p_level=9))
    r.run(60)
    after = (r.sim.hemodynamics.mean_arterial_pressure, r.sim.renal.urine_ml_h)
    assert r.sim.hemodynamics.pulse_pressure <= before[0] * 0.2
    assert after[1] <= before[1] * 1.25, "urine output should not improve with more unloading"


# ------------------------------------------------------------------ Case 4: haemolysis after a speed change
def test_hemolysis_case_free_hb_climbs_at_high_speed_and_settles_when_support_is_eased() -> None:
    r = build_simulation(load_scenario(HEMOLYSIS))
    r.run(60)
    start = r.sim.labs.pfhb
    assert start >= 60, start
    assert r.sim.impella is not None and r.sim.impella.suction
    r.run(120)
    climbing = r.sim.labs.pfhb
    assert climbing > start

    r.sim.apply_command(SetImpella(p_level=4))
    r.run(240)
    assert not r.sim.impella.suction
    assert r.sim.labs.pfhb < climbing


def test_rotor_thrombosis_raises_motor_current_and_drops_flow() -> None:
    r = build_simulation(load_scenario(HEMOLYSIS))
    r.sim.apply_command(SetImpella(p_level=7, inlet_proximity=0.0))
    r.run(40)
    imp = r.sim.impella
    assert imp is not None
    flow, excess = imp.flow_lpm, imp.motor_current_excess
    r.sim.apply_command(InjectFault(fault="impella_thrombosis", severity=0.6))
    r.run(60)
    assert imp.flow_lpm < flow * 0.75, (flow, imp.flow_lpm)
    assert imp.motor_current_excess > excess + 50
    assert any(a.code.endswith("motor_current_high") for a in imp.alarms())


# ------------------------------------------------------------------ Case 5: two pumps, one circulation
def test_two_pump_case_pump_flow_rises_when_circuit_flow_comes_down() -> None:
    r = build_simulation(load_scenario(TWO_PUMPS))
    r.run(45)
    imp, ecmo = r.sim.impella, r.sim.ecmo
    assert imp is not None and ecmo is not None
    assert ecmo.flow_lpm >= 4.0
    before = imp.flow_lpm

    r.sim.apply_command(SetECMO(rpm=3200))
    r.run(90)
    assert imp.flow_lpm > before, (before, imp.flow_lpm)
    assert r.sim.hemodynamics.mean_arterial_pressure >= 60, "perfusion should hold at the lower circuit flow"


def test_two_pump_case_volume_does_not_fix_the_imbalance() -> None:
    r = build_simulation(load_scenario(TWO_PUMPS))
    r.run(45)
    before_cvp = r.sim.hemodynamics.cvp
    r.sim.apply_command(AdministerBolus(ml=1000))
    r.run(180)
    assert r.sim.hemodynamics.cvp > before_cvp
    assert r.sim.impella is not None and r.sim.impella.flow_lpm < 3.4
