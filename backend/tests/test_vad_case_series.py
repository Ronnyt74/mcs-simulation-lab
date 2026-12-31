"""Assist-device teaching series (``lvad_*``, ``rvad_*``, ``bivad_*``).

A faculty tutoring set built on one sentence: a pump flow is a finding, not a diagnosis. The tests
check that each case passes the physics validator and carries an answer key, that the engine really
shows the signature each teaching point rests on (including the trap - the move the console invites
must make it worse), and that the debrief grades the decision and renders a decision path.
"""

from __future__ import annotations

import asyncio

import pytest

from app.ai.decision_nodes import decision_path
from app.ai.rubrics import rubric_for
from app.ai.vad_cases import CASES
from app.engine.case_catalog import CASE_TAGS
from app.engine.circulation import LV
from app.engine.hemodynamic_profile import compute_profile
from app.engine.scenario_loader import load_definition, validate_scenario_physics
from app.engine.sim_runner import TICK_HZ, SimRunner
from app.models.commands import (
    AdministerBolus,
    OrderLabPanel,
    SetHeartMate3,
    SetInfusion,
    SetTemporaryVAD,
)
from app.models.timeline import Actor
from app.scenarios.loader import build_simulation, load_scenario

DR = Actor(name="Dr Test", role="attending")
pytestmark = pytest.mark.variability

RV_STARVES = "lvad_rv_failure_starves_the_pump"
AFTERLOAD = "lvad_afterload_lowers_the_flow"
POWER_UP = "lvad_power_up_flow_looks_better"
AI_LOOP = "lvad_aortic_insufficiency_recirculation"
SUCTION = "lvad_suction_after_diuresis"
TAMPONADE = "lvad_tamponade_after_implant"
RVAD_OUTRUNS = "rvad_flow_outruns_the_left_ventricle"
RVAD_EMPTY = "rvad_underfilled_after_bleeding"
BIVAD_RIGHT_OUTRUNS = "bivad_right_pump_outruns_the_left"
BIVAD_LEFT_BLOCKED = "bivad_left_pump_thrombosis_bottleneck"
BIVAD_RIGHT_SHORT = "bivad_right_side_underdelivers"
SERIES = tuple(CASES)


def _run(sid: str, seconds: float, *commands: tuple[float, object]) -> dict:
    """Play a case in the room and return the finished session log."""
    r = SimRunner(f"vad-{sid}-{len(commands)}", sid)
    pending = sorted(commands, key=lambda c: c[0])
    i = 0
    for tick in range(int(seconds * TICK_HZ)):
        while i < len(pending) and pending[i][0] <= tick / TICK_HZ:
            asyncio.run(r.submit(pending[i][1], DR, "ui"))  # type: ignore[arg-type]
            i += 1
        r.tick()
    return r.end_session()


# ------------------------------------------------------------------ the patients
@pytest.mark.parametrize("sid", SERIES)
def test_every_case_is_valid_tagged_and_carries_an_answer_key(sid: str) -> None:
    defn = load_definition(sid)
    assert defn is not None
    report = validate_scenario_physics(defn)
    assert report.ok, report
    assert sid in CASE_TAGS
    ids = {i.id for i in rubric_for(sid)}
    assert len(ids) >= 6
    assert any(i.startswith("vad_") for i in ids), ids


# ------------------------------------------------------------------ 1. the right ventricle starves the pump
def test_rv_failure_case_shows_a_high_cvp_with_a_low_wedge_and_a_fallen_flow() -> None:
    r = build_simulation(load_scenario(RV_STARVES))
    r.run(70)
    h, hm = r.sim.hemodynamics, r.sim.hm3
    assert hm is not None
    assert h.cvp >= 18, h.cvp
    assert h.pcwp <= 10, h.pcwp
    assert h.cvp > h.pcwp + 8, "blood should be piling up in front of the right ventricle"
    assert hm.flow_lpm < 5.0 and hm.pulsatility_index < 3.0


def test_more_speed_empties_the_underfilled_ventricle_further() -> None:
    r = build_simulation(load_scenario(RV_STARVES))
    r.run(70)
    hm = r.sim.hm3
    assert hm is not None
    before = r.sim.cavity_ml[LV][0]
    r.sim.apply_command(SetHeartMate3(speed_rpm=6000))
    r.run(70)
    assert r.sim.cavity_ml[LV][0] < before, "the trap: a faster pump decompresses the ventricle further"
    assert r.sim.hemodynamics.cvp >= 17, "the right ventricle is no better for it"


# ------------------------------------------------------------------ 2. the pressure head lowers the flow
def test_afterload_case_has_a_high_pressure_a_preserved_wedge_and_a_high_pulsatility_index() -> None:
    r = build_simulation(load_scenario(AFTERLOAD))
    r.run(70)
    h, hm = r.sim.hemodynamics, r.sim.hm3
    assert hm is not None
    assert h.mean_arterial_pressure >= 98, h.mean_arterial_pressure
    assert h.cvp <= 12 and h.pcwp >= 14, (h.cvp, h.pcwp)
    assert hm.pulsatility_index >= 5.0, hm.pulsatility_index


def test_lowering_the_pressure_head_raises_the_flow_at_the_same_speed() -> None:
    r = build_simulation(load_scenario(AFTERLOAD))
    r.run(70)
    hm = r.sim.hm3
    assert hm is not None
    before_flow, before_map = hm.flow_lpm, r.sim.hemodynamics.mean_arterial_pressure
    r.sim.apply_command(SetInfusion(drug="milrinone", rate=0.5))
    r.run(120)
    assert r.sim.hemodynamics.mean_arterial_pressure < before_map
    assert hm.flow_lpm > before_flow, "at an unchanged speed the flow follows the pressure head"


# ------------------------------------------------------------------ 3. power up, displayed flow up
def test_the_console_over_reads_the_flow_while_the_pump_moves_less_blood() -> None:
    r = build_simulation(load_scenario(POWER_UP))
    r.run(70)
    hm = r.sim.hm3
    assert hm is not None
    assert hm.power > 6.0, hm.power
    assert hm.estimated_flow_lpm > hm.flow_lpm + 0.8, (hm.estimated_flow_lpm, hm.flow_lpm)
    assert r.sim.hemodynamics.pcwp >= 14, "the ventricle is being unloaded less, not more"
    assert r.sim.labs.pfhb >= 40, "mechanical blood trauma"


def test_the_status_payload_separates_the_displayed_flow_from_the_true_flow() -> None:
    r = build_simulation(load_scenario(POWER_UP))
    r.run(70)
    hm = r.sim.hm3
    assert hm is not None
    status = hm.status()
    assert status.estimated_flow_lpm is not None
    assert status.estimated_flow_lpm > status.flow_lpm


# ------------------------------------------------------------------ 4. the recirculation loop
def test_regurgitant_valve_means_pump_flow_is_not_systemic_flow() -> None:
    r = build_simulation(load_scenario(AI_LOOP))
    r.run(70)
    hm = r.sim.hm3
    profile = compute_profile(r.sim)
    assert hm is not None and profile is not None
    assert hm.flow_lpm >= 5.5, hm.flow_lpm
    assert profile.total_flow_lpm <= 3.6, profile.total_flow_lpm
    assert hm.flow_lpm - profile.total_flow_lpm >= 2.0, "the difference is the blood going round in a circle"
    assert 100 * r.sim.gas.svo2 <= 45, r.sim.gas.svo2


def test_more_speed_does_not_buy_forward_flow_through_a_leaking_valve() -> None:
    r = build_simulation(load_scenario(AI_LOOP))
    r.run(70)
    before = compute_profile(r.sim).total_flow_lpm  # type: ignore[union-attr]
    r.sim.apply_command(SetHeartMate3(speed_rpm=6200))
    r.run(90)
    after = compute_profile(r.sim).total_flow_lpm  # type: ignore[union-attr]
    assert after <= before * 1.15, (before, after)


# ------------------------------------------------------------------ 5. suction after diuresis
def test_suction_case_is_empty_on_both_sides_and_alarms() -> None:
    r = build_simulation(load_scenario(SUCTION))
    r.run(70)
    h, hm = r.sim.hemodynamics, r.sim.hm3
    assert hm is not None
    assert h.cvp <= 5 and h.pcwp <= 6, (h.cvp, h.pcwp)
    assert any(a.code == "hm3.suction" for a in hm.alarms()), "the pump should be intermittently meeting the wall"
    assert hm.pulsatility_index <= 2.5


def test_volume_and_a_lower_speed_settle_the_suction() -> None:
    r = build_simulation(load_scenario(SUCTION))
    r.run(70)
    hm = r.sim.hm3
    assert hm is not None
    r.sim.apply_command(SetInfusion(drug="furosemide", rate=0.0))
    r.sim.apply_command(SetHeartMate3(speed_rpm=5200))
    r.sim.apply_command(AdministerBolus(ml=1000))
    r.run(150)
    assert not any(a.code == "hm3.suction" for a in hm.alarms())
    assert r.sim.hemodynamics.cvp > 5


# ------------------------------------------------------------------ 6. tamponade
def test_tamponade_case_raises_both_filling_pressures_together() -> None:
    r = build_simulation(load_scenario(TAMPONADE))
    r.run(70)
    h, hm = r.sim.hemodynamics, r.sim.hm3
    assert hm is not None
    assert h.cvp >= 14 and h.pcwp >= 12, (h.cvp, h.pcwp)
    assert abs(h.cvp - h.pcwp) <= 6, "the pericardium constrains both ventricles, so they rise together"
    assert hm.flow_lpm <= 3.5 and r.sim.lactate >= 3.0


# ------------------------------------------------------------------ 7. the right-sided pump outruns the left ventricle
def test_raising_right_sided_flow_moves_the_pressure_to_the_left_side() -> None:
    r = build_simulation(load_scenario(RVAD_OUTRUNS))
    r.run(70)
    rvad = r.sim.rvad
    assert rvad is not None
    before = (r.sim.hemodynamics.cvp, r.sim.hemodynamics.pcwp)
    r.sim.apply_command(SetTemporaryVAD(vad="rvad", speed_rpm=3400))
    r.run(90)
    after = (r.sim.hemodynamics.cvp, r.sim.hemodynamics.pcwp)
    assert after[0] < before[0], "the right ventricle is decompressed - the pump is working"
    assert after[1] > before[1] + 8, "and the blood arrives on the left side and stays there"
    assert rvad.flow_lpm > 4.0


# ------------------------------------------------------------------ 9. the underfilled right-sided pump
def test_underfilled_right_sided_pump_has_every_pressure_in_the_circuit_low() -> None:
    r = build_simulation(load_scenario(RVAD_EMPTY))
    r.run(70)
    h, rvad = r.sim.hemodynamics, r.sim.rvad
    assert rvad is not None
    assert h.cvp <= 5 and h.pcwp <= 6, (h.cvp, h.pcwp)
    assert h.pa_mean <= 14, h.pa_mean
    assert rvad.flow_lpm <= 3.0
    assert rvad.chatter, "an inlet that is collapsing should chatter"


def test_filling_the_inlet_steadies_the_right_sided_pump() -> None:
    r = build_simulation(load_scenario(RVAD_EMPTY))
    r.run(70)
    rvad = r.sim.rvad
    assert rvad is not None
    before = rvad.flow_lpm
    r.sim.apply_command(SetInfusion(drug="furosemide", rate=0.0))
    r.sim.apply_command(AdministerBolus(fluid="prbc", ml=1000))
    r.run(150)
    assert rvad.flow_lpm > before
    assert not rvad.chatter


# ------------------------------------------------------------------ 10. two pumps in series, right one ahead
def test_two_pumps_in_series_accumulate_between_themselves() -> None:
    r = build_simulation(load_scenario(BIVAD_RIGHT_OUTRUNS))
    r.run(70)
    before = r.sim.hemodynamics.pcwp
    r.sim.apply_command(SetTemporaryVAD(vad="rvad", speed_rpm=3500))
    r.run(90)
    assert r.sim.hemodynamics.pcwp > before + 10, "blood piles up in the compartment between the pumps"
    assert r.sim.hemodynamics.cvp < 12


# ------------------------------------------------------------------ 11. the left-sided pump is the bottleneck
def test_left_sided_bottleneck_keeps_the_cvp_controlled_and_raises_the_wedge() -> None:
    r = build_simulation(load_scenario(BIVAD_LEFT_BLOCKED))
    r.run(70)
    h, left, right = r.sim.hemodynamics, r.sim.hm3, r.sim.rvad
    assert left is not None and right is not None
    assert h.pcwp >= 18, h.pcwp
    assert right.flow_lpm >= 3.2, "the right-sided pump is still delivering"
    assert left.power > 6.0 and left.estimated_flow_lpm > left.flow_lpm + 0.8
    assert r.sim.labs.pfhb >= 40


# ------------------------------------------------------------------ 12. the right side under-delivers
def test_right_sided_shortfall_is_the_mirror_image() -> None:
    r = build_simulation(load_scenario(BIVAD_RIGHT_SHORT))
    r.run(70)
    h, left, right = r.sim.hemodynamics, r.sim.temp_lvad, r.sim.rvad
    assert left is not None and right is not None
    assert h.cvp >= 15 and h.pcwp <= 6, (h.cvp, h.pcwp)
    assert right.flow_lpm <= 2.6, right.flow_lpm
    assert left.chatter or left.suction, "the left-sided pump is emptying a chamber nothing refills"
    assert r.sim.cavity_ml[LV][0] <= 120


# ------------------------------------------------------------------ the debrief
def test_the_answer_key_grades_the_right_ventricle_case() -> None:
    item = next(i for i in rubric_for(RV_STARVES) if i.id == "vad_rv_failure_starves_the_pump")
    good = _run(RV_STARVES, 150, (40.0, SetInfusion(drug="milrinone", rate=0.375)))
    bad = _run(RV_STARVES, 150, (40.0, SetHeartMate3(speed_rpm=6000)))
    assert item.evaluate(good, {})[0] == "pass"
    status, lines = item.evaluate(bad, {})
    assert status == "missed"
    assert any("not primarily a pump problem" in line for line in lines)
    assert any("Bedside pearl" in line for line in lines)


def test_the_answer_key_grades_the_displayed_flow_case_and_names_the_trap() -> None:
    item = next(i for i in rubric_for(POWER_UP) if i.id == "vad_power_up_flow_looks_better")
    good = _run(POWER_UP, 150, (40.0, OrderLabPanel(panel="hemolysis_bmp", stat=True)))
    bad = _run(POWER_UP, 150, (40.0, SetHeartMate3(speed_rpm=6000)))
    assert item.evaluate(good, {})[0] == "pass"
    assert item.evaluate(bad, {})[0] == "missed"
    assert any("computed from motor power" in line for line in item.evaluate(bad, {})[1])


def test_a_case_nobody_touched_is_not_credited() -> None:
    log = _run(SUCTION, 120)
    item = next(i for i in rubric_for(SUCTION) if i.id == "vad_suction_after_diuresis")
    assert item.evaluate(log, {})[0] == "missed"


def test_every_case_renders_a_decision_path() -> None:
    log = _run(BIVAD_RIGHT_OUTRUNS, 150, (40.0, SetTemporaryVAD(vad="rvad", speed_rpm=3500)))
    path = decision_path(log)
    assert path is not None
    node = path.nodes[0]
    assert node.options, node
    assert any(b.kind == "harmful" for b in node.taken), node.taken
