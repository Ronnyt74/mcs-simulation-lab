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
from app.models.commands import AdministerBolus, InjectFault, SetECMO, SetImpella, SetPatient
from app.scenarios.loader import build_simulation, load_scenario

LOW_FLOW = "impella_trap_low_flow_underfilled"
RV_FAILURE = "impella_trap_rv_failure_starves_the_pump"
FLAT_LINE = "impella_trap_flat_line_good_perfusion"
HEMOLYSIS = "impella_trap_hemolysis_on_support"
TWO_PUMPS = "impella_trap_two_pumps_one_circulation"
TWO_PUMPS_ = TWO_PUMPS
SIGNAL_NORMAL = "impella_console_signal_normal"
TOO_DEEP = "impella_console_too_deep"
BACKED_OUT = "impella_console_backed_out"
SUCTION_EMPTY = "preset_impella_suction_empty_patient"
SUCTION_RV = "preset_impella_suction_rv_failure"
HIGH_WEDGE = "impella_trap_high_wedge_with_suction"
UNDER_SUPPORTED = "impella_trap_normal_pump_inadequate_support"
THROMBOSIS_OR_SPEED = "impella_trap_thrombosis_or_high_speed"
KEEP_THE_CIRCUIT = "impella_trap_ecpella_keep_the_circuit_up"
FALLING_NATIVE = "impella_trap_falling_native_contribution"
WEAN_PRICE = "impella_wean_recruitment_at_a_price"
WEAN_ARRHYTHMIA = "impella_wean_arrhythmia_at_low_support"
WEAN_MAP_FALLS = "impella_wean_map_falls_but_passes"
WEAN_RV = "impella_wean_rv_fails_the_trial"
WEAN_CONFOUNDED = "impella_wean_confounded_by_inotrope"
RP_LOAD = "impella_rp_high_pulmonary_load"
RP_UNMASKS_LV = "impella_rp_unmasks_the_left_ventricle"
RP_PRELOAD = "impella_rp_low_preload"
RP_OXYGENATION = "impella_rp_pump_not_oxygenator"
RP_INLET = "impella_rp_deceptive_cvp"
BIVENTRICULAR = "mixed_biventricular_shock_preserved_lungs"
UNMASKS_RV = "ecpella_unloading_unmasks_the_rv"
POSTCARDIOTOMY_RV = "device_selection_postcardiotomy_rv_after_root"
RVAD_PVR = "device_selection_rvad_rising_pvr"
SERIES = (LOW_FLOW, RV_FAILURE, FLAT_LINE, HEMOLYSIS, TWO_PUMPS,
          SIGNAL_NORMAL, TOO_DEEP, BACKED_OUT, SUCTION_EMPTY, SUCTION_RV,
          HIGH_WEDGE, UNDER_SUPPORTED, THROMBOSIS_OR_SPEED, KEEP_THE_CIRCUIT, FALLING_NATIVE,
          WEAN_PRICE, WEAN_ARRHYTHMIA, WEAN_MAP_FALLS, WEAN_RV, WEAN_CONFOUNDED,
          RP_LOAD, RP_UNMASKS_LV, RP_PRELOAD, RP_OXYGENATION, RP_INLET,
          BIVENTRICULAR, UNMASKS_RV, POSTCARDIOTOMY_RV, RVAD_PVR)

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


# ------------------------------------------------------------------ reading the console
def test_correct_position_shows_an_aortic_signal_with_a_pulsatile_motor_current() -> None:
    r = build_simulation(load_scenario(SIGNAL_NORMAL))
    r.run(50)
    imp, h = r.sim.impella, r.sim.hemodynamics
    assert imp is not None
    s = imp.status()
    # The placement signal is the aortic trace, well below the ventricle's systolic pressure.
    assert s.placement_signal_systolic < h.lv_peak_systolic_pressure - 5, (s.placement_signal_systolic, h.lv_peak_systolic_pressure)
    assert s.placement_signal_diastolic >= 40, s.placement_signal_diastolic
    assert s.motor_current_max_ma - s.motor_current_min_ma >= 60, "the motor current should pulse"
    assert not imp.suction
    assert 10 <= h.pulse_pressure <= 35, h.pulse_pressure


def test_too_deep_ventricularises_the_placement_signal_and_flattens_the_motor_current() -> None:
    r = build_simulation(load_scenario(TOO_DEEP))
    r.run(40)
    imp = r.sim.impella
    assert imp is not None
    before = imp.status()
    assert before.motor_current_max_ma - before.motor_current_min_ma >= 40

    r.run(60)  # the scripted turn displaces the catheter at t = 45 s
    after = imp.status()
    assert after.placement_signal_diastolic < before.placement_signal_diastolic - 10, (before, after)
    assert after.motor_current_max_ma - after.motor_current_min_ma < 10, "pulsatility should be lost"

    r.sim.apply_command(SetImpella(position="correct"))
    r.run(40)
    back = imp.status()
    assert back.placement_signal_diastolic > after.placement_signal_diastolic + 10
    assert back.motor_current_max_ma - back.motor_current_min_ma >= 40


def test_backed_out_reads_a_high_flat_flow_while_the_patient_gets_worse() -> None:
    r = build_simulation(load_scenario(BACKED_OUT))
    r.run(50)
    imp, sim = r.sim.impella, r.sim
    assert imp is not None
    before = imp.status()
    map_before = sim.hemodynamics.mean_arterial_pressure

    r.run(70)  # the catheter backs into the aorta at t = 60 s
    after = imp.status()
    assert after.flow_lpm > before.flow_lpm, "the displayed flow should read higher"
    assert after.flow_max_lpm - after.flow_min_lpm < 0.2, "and completely steady"
    assert after.motor_current_max_ma - after.motor_current_min_ma < 10
    assert sim.hemodynamics.mean_arterial_pressure < map_before, "with no useful support the pressure falls"
    assert sim.hemodynamics.pcwp > 17, "and the ventricle is no longer unloaded"


# ------------------------------------------------------------------ the two suction drills
def test_the_two_suction_drills_look_the_same_on_the_console_and_differ_in_filling_pressures() -> None:
    empty = build_simulation(load_scenario(SUCTION_EMPTY))
    rv = build_simulation(load_scenario(SUCTION_RV))
    for r in (empty, rv):
        r.run(50)
        imp = r.sim.impella
        assert imp is not None
        assert imp.suction, "both drills should be alarming at the inlet"
        assert imp.status().placement_signal_diastolic >= 35, "with a still-aortic placement signal"

    assert empty.sim.hemodynamics.cvp <= 6
    assert rv.sim.hemodynamics.cvp >= 18
    assert rv.sim.hemodynamics.cvp > rv.sim.hemodynamics.pcwp
    assert empty.sim.hemodynamics.cvp < empty.sim.hemodynamics.pcwp


def test_suction_drill_a_settles_with_less_support_and_volume() -> None:
    r = build_simulation(load_scenario(SUCTION_EMPTY))
    r.run(50)
    r.sim.apply_command(SetImpella(p_level=4))
    r.sim.apply_command(AdministerBolus(ml=500))
    r.run(90)
    assert r.sim.impella is not None and not r.sim.impella.suction


# ------------------------------------------------------------------ the harder cases
def test_high_wedge_case_suctions_with_a_congested_left_side() -> None:
    r = build_simulation(load_scenario(HIGH_WEDGE))
    r.run(50)
    imp, h = r.sim.impella, r.sim.hemodynamics
    assert imp is not None
    assert imp.suction, "the inlet should obstruct intermittently"
    assert h.pcwp >= 18, h.pcwp
    assert h.pulse_pressure >= 10, "native ejection is preserved here"
    s = imp.status()
    assert s.flow_max_lpm - s.flow_min_lpm >= 1.0, "the flow should swing"


def test_under_supported_case_improves_with_more_support() -> None:
    r = build_simulation(load_scenario(UNDER_SUPPORTED))
    r.run(50)
    imp = r.sim.impella
    assert imp is not None and not imp.suction, "the console is normal here"
    wedge_before = r.sim.hemodynamics.pcwp
    assert wedge_before >= 17, wedge_before

    r.sim.apply_command(SetImpella(p_level=9))
    r.run(120)
    assert r.sim.hemodynamics.pcwp < wedge_before, "more unloading should drop the wedge"
    assert not imp.suction, "this ventricle is full enough to take it"


def test_thrombosis_case_can_be_told_from_speed_by_the_motor_current() -> None:
    r = build_simulation(load_scenario(THROMBOSIS_OR_SPEED))
    r.run(50)
    imp = r.sim.impella
    assert imp is not None
    assert not imp.suction, "the case deliberately removes suction as the explanation"
    flow_before, excess_before = imp.flow_lpm, imp.motor_current_excess

    r.run(240)  # the scripted thrombus loads the rotor at t = 240 s
    assert imp.flow_lpm < flow_before * 0.85, (flow_before, imp.flow_lpm)
    assert imp.motor_current_excess > excess_before + 40
    assert r.sim.labs.pfhb >= 55, "with the free haemoglobin still high"


def test_second_two_pump_case_has_no_room_to_reduce_the_circuit() -> None:
    r = build_simulation(load_scenario(KEEP_THE_CIRCUIT))
    r.run(50)
    sim = r.sim
    assert sim.ecmo is not None and sim.impella is not None
    assert sim.impella.suction
    assert sim.hemodynamics.cvp > sim.hemodynamics.pcwp, "the right side is the bottleneck"
    assert sim.pa_catheter_so2 <= 0.68, sim.pa_catheter_so2
    map_before = sim.hemodynamics.mean_arterial_pressure

    r.sim.apply_command(SetECMO(rpm=2900))
    r.run(120)
    assert sim.hemodynamics.mean_arterial_pressure < map_before, "perfusion should fall when the circuit comes down"


def test_second_two_pump_case_settles_when_the_left_sided_pump_is_eased() -> None:
    r = build_simulation(load_scenario(KEEP_THE_CIRCUIT))
    r.run(50)
    rpm_before = r.sim.ecmo.rpm if r.sim.ecmo else 0.0
    r.sim.apply_command(SetImpella(p_level=4))
    r.run(120)
    assert r.sim.impella is not None and not r.sim.impella.suction
    assert r.sim.ecmo is not None and r.sim.ecmo.rpm == rpm_before, "the circuit should be untouched"
    assert r.sim.hemodynamics.mean_arterial_pressure >= 55


def test_falling_native_contribution_loses_pulsatility_with_an_aortic_signal() -> None:
    r = build_simulation(load_scenario(FALLING_NATIVE))
    r.run(45)
    imp = r.sim.impella
    assert imp is not None
    before = imp.status()
    pp_before = r.sim.hemodynamics.pulse_pressure

    r.run(90)  # native contribution falls at t = 60 s
    after = imp.status()
    assert r.sim.hemodynamics.pulse_pressure < pp_before, "the arterial pulse pressure narrows"
    assert (after.motor_current_max_ma - after.motor_current_min_ma) < (
        before.motor_current_max_ma - before.motor_current_min_ma), "the motor current loses its pulse"
    assert after.placement_signal_diastolic >= 40, "and the placement signal stays aortic"
    assert abs(after.flow_lpm - before.flow_lpm) < 0.8, "while the flow holds"
    assert not imp.suction


# ------------------------------------------------------------------ weaning
def test_wean_recruitment_costs_filling_pressure() -> None:
    r = build_simulation(load_scenario(WEAN_PRICE))
    r.run(50)
    pp_before, wedge_before = r.sim.hemodynamics.pulse_pressure, r.sim.hemodynamics.pcwp

    r.sim.apply_command(SetImpella(p_level=4))
    r.run(150)
    h = r.sim.hemodynamics
    assert h.pulse_pressure > pp_before, "the ventricle takes work back"
    assert h.pcwp > wedge_before, "and pays for it in filling pressure"


def test_wean_with_falling_map_keeps_its_perfusion() -> None:
    r = build_simulation(load_scenario(WEAN_MAP_FALLS))
    r.run(50)
    h0 = r.sim.hemodynamics
    map_before, pp_before, wedge_before = h0.mean_arterial_pressure, h0.pulse_pressure, h0.pcwp
    svo2_before = r.sim.pa_catheter_so2

    r.sim.apply_command(SetImpella(p_level=4))
    r.run(150)
    h = r.sim.hemodynamics
    assert h.mean_arterial_pressure <= map_before + 2, "the mean pressure does not have to rise"
    assert h.pulse_pressure > pp_before + 5, "the pulse pressure rises"
    assert h.pcwp < wedge_before + 6, "the wedge stays controlled"
    assert r.sim.pa_catheter_so2 > svo2_before - 0.08, "and delivery holds"


def test_wean_unmasks_the_right_ventricle() -> None:
    r = build_simulation(load_scenario(WEAN_RV))
    r.run(50)
    h0 = r.sim.hemodynamics
    cvp_before, wedge_before = h0.cvp, h0.pcwp
    svo2_before = r.sim.pa_catheter_so2

    r.sim.apply_command(SetImpella(p_level=2))
    r.run(180)
    h = r.sim.hemodynamics
    assert h.cvp > cvp_before + 1.5, "pressure accumulates on the right"
    assert h.cvp - cvp_before > h.pcwp - wedge_before, "more than on the left"
    assert r.sim.pa_catheter_so2 < svo2_before, "and delivery falls"

    flow_before = h.total_systemic_flow
    r.sim.apply_command(SetImpella(p_level=6))
    r.run(180)
    h2 = r.sim.hemodynamics
    assert h2.total_systemic_flow > flow_before, "restoring support restores the circulation"
    assert h2.cvp > cvp_before + 1.0, "but the right ventricle itself has not recovered"


# ------------------------------------------------------------------ Batch 4: the right-sided pump
def test_right_sided_pump_flow_is_limited_by_the_pulmonary_load_not_by_filling() -> None:
    """Case: low flow with a CVP of 21. Lowering the pulmonary load lifts the flow at the same setting."""
    r = build_simulation(load_scenario(RP_LOAD))
    r.run(60)
    rp = r.sim.impella_rp
    assert rp is not None
    assert r.sim.hemodynamics.cvp > 14, "the inlet has plenty to draw on"
    loaded_flow = rp.flow_lpm
    r.sim.apply_command(SetPatient(pvr=r.sim.baseline_params.pvr * 0.5))
    r.run(60)
    assert rp.flow_lpm > loaded_flow + 0.2, (loaded_flow, rp.flow_lpm)


def test_right_sided_support_raises_the_wedge_of_a_poor_left_ventricle() -> None:
    """Case: it worked, and now the lungs are wet. More right-sided flow pushes the wedge up."""
    r = build_simulation(load_scenario(RP_UNMASKS_LV))
    r.run(60)
    wedge_before = r.sim.hemodynamics.pcwp
    r.sim.apply_command(SetImpella(device="impella_rp", p_level=9))
    r.run(90)
    assert r.sim.hemodynamics.pcwp > wedge_before, (wedge_before, r.sim.hemodynamics.pcwp)


def test_the_underfilled_right_sided_pump_answers_to_volume_not_to_speed() -> None:
    """Case: low flow with a CVP of 5. Speed does little; volume restores the flow."""
    r = build_simulation(load_scenario(RP_PRELOAD))
    r.run(60)
    rp = r.sim.impella_rp
    assert rp is not None
    assert r.sim.hemodynamics.cvp < 9, "an empty inlet"
    empty_flow = rp.flow_lpm
    r.sim.apply_command(AdministerBolus(fluid="crystalloid", ml=1000))
    r.run(120)
    assert rp.flow_lpm > empty_flow + 0.2, (empty_flow, rp.flow_lpm)
    assert r.sim.hemodynamics.cvp > 5.0


def test_a_right_sided_pump_moves_blood_and_does_not_oxygenate_it() -> None:
    """Case: nearly 4 litres of flow and a saturation in the low 80s."""
    r = build_simulation(load_scenario(RP_OXYGENATION))
    r.run(60)
    rp = r.sim.impella_rp
    assert rp is not None
    spo2_before = r.sim.displayed_spo2_upper * 100.0
    assert spo2_before < 90, spo2_before
    r.sim.apply_command(SetImpella(device="impella_rp", p_level=9))
    r.run(90)
    assert r.sim.displayed_spo2_upper * 100.0 < 92, "more flow through sick lungs is not oxygenation"


def test_a_full_chamber_does_not_guarantee_an_open_inlet() -> None:
    """Case: a CVP of 17 and an inlet with nothing to draw on. More speed pulls the wall on harder."""
    r = build_simulation(load_scenario(RP_INLET))
    r.run(60)
    rp = r.sim.impella_rp
    assert rp is not None
    assert r.sim.hemodynamics.cvp > 14, "the venous compartment is full"
    before = rp.flow_lpm
    r.sim.apply_command(SetImpella(device="impella_rp", p_level=9))
    r.run(90)
    assert rp.flow_lpm < before + 0.6, (before, rp.flow_lpm)
    r.sim.apply_command(SetImpella(device="impella_rp", position="correct"))
    r.run(90)
    assert rp.flow_lpm > before + 0.5, "repositioning is what restores the flow"


# ------------------------------------------------------------------ Batch 4: device selection
def test_biventricular_shock_starts_profoundly_low_and_answers_to_full_support() -> None:
    r = build_simulation(load_scenario(BIVENTRICULAR))
    r.run(120)
    h = r.sim.hemodynamics
    assert h.cvp > 18 and h.pcwp > 14, (h.cvp, h.pcwp)
    assert h.total_systemic_flow < 2.6, h.total_systemic_flow
    r.sim.attach_ecmo(mode="VA", rpm=3600)
    r.run(120)
    h = r.sim.hemodynamics
    assert h.total_systemic_flow > 3.0, h.total_systemic_flow
    assert h.mean_arterial_pressure > 60


def test_left_sided_unloading_unmasks_the_right_ventricle() -> None:
    """Case: the wedge fell and the right atrial pressure rose."""
    r = build_simulation(load_scenario(UNMASKS_RV))
    r.run(120)
    h = r.sim.hemodynamics
    assert h.cvp > 15, h.cvp
    # Suction cycling means the pump spends part of the time obstructed, so the left side empties
    # to the low teens rather than to single figures.
    assert h.pcwp < 14, "the left side has been emptied"
    assert h.pulse_pressure < 20, "and there is almost no native ejection"


def test_right_sided_support_after_root_surgery_decompresses_the_right_ventricle() -> None:
    r = build_simulation(load_scenario(POSTCARDIOTOMY_RV))
    r.run(60)
    cvp_before = r.sim.hemodynamics.cvp
    assert cvp_before > 18, cvp_before
    r.sim.attach_temporary_vad("RVAD", speed_rpm=3400)
    r.run(180)
    h = r.sim.hemodynamics
    assert h.cvp < cvp_before - 3, (cvp_before, h.cvp)
    assert h.pcwp > 10, "and the left side starts to fill"


def test_centrifugal_right_sided_flow_follows_the_pressure_head() -> None:
    """Case: the flow fell and the speed never changed."""
    r = build_simulation(load_scenario(RVAD_PVR))
    r.run(60)
    vad = r.sim.rvad
    assert vad is not None
    loaded = vad.flow * 60.0 / 1000.0
    r.sim.apply_command(SetPatient(pvr=r.sim.baseline_params.pvr * 0.6))
    r.run(90)
    assert vad.flow * 60.0 / 1000.0 > loaded + 0.2, loaded
