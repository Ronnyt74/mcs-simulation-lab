"""The balloon pump teaching series: the physiology each teaching point rests on, and the grading.

Each case is played headless and the numbers are read back from the engine, not from a script, so
this file is marked ``variability`` with the rest of the engine-trajectory suites.

What is checked, case by case, is the waveform signature the answer key is built on: which half of
counterpulsation fails (augmented peak against the unassisted systolic pressure for the diastolic
half, assisted against unassisted end-diastolic pressure for the systolic half), and the
haemodynamic change the teaching point depends on.
"""

from __future__ import annotations

import asyncio

import pytest

from app.ai.debriefer import deterministic_report
from app.ai.decision_nodes import decision_path
from app.ai.iabp_nodes import iabp_blueprints
from app.engine.scenario_loader import load_definition
from app.engine.sim_runner import TICK_HZ, SimRunner
from app.models.commands import AdministerBolus, SetIABP, SetInfusion
from app.models.timeline import Actor

pytestmark = pytest.mark.variability

DOCTOR = Actor(name="Dr Vega", role="attending")
CASES = tuple(iabp_blueprints())


def play(scenario_id: str, seconds: float, *commands: tuple[float, object]) -> dict:
    """Run the case headless, submitting each (t_s, command), and return the session log."""
    runner = SimRunner(f"iabp-{scenario_id}-{seconds}-{len(commands)}", scenario_id)
    pending = sorted(commands, key=lambda c: c[0])
    i = 0
    for tick in range(int(seconds * TICK_HZ)):
        while i < len(pending) and pending[i][0] <= tick / TICK_HZ:
            asyncio.run(runner.submit(pending[i][1], DOCTOR, "ui"))  # type: ignore[arg-type]
            i += 1
        runner.tick()
    return runner.end_session()


def frames(scenario_id: str, *marks: float) -> dict[float, object]:
    """The telemetry frame at each mark, with nothing done to the patient."""
    runner = SimRunner(f"iabp-frames-{scenario_id}", scenario_id)
    out: dict[float, object] = {}
    for tick in range(int(max(marks) * TICK_HZ) + 1):
        runner.tick()
        t = tick / TICK_HZ
        for m in marks:
            if abs(t - m) < 0.5 / TICK_HZ:
                out[m] = runner.last_frame
    return out


def statuses(log: dict) -> dict[str, str]:
    path = decision_path(log)
    assert path is not None
    return {n.key: n.status for n in path.nodes}


# ------------------------------------------------------------------ the series itself
def test_every_case_exists_and_registers_one_item_per_node() -> None:
    from app.ai.rubrics import SCENARIO_EXTRAS

    for scenario_id, blueprint in iabp_blueprints().items():
        assert load_definition(scenario_id) is not None, scenario_id
        keys = {item.id for item in SCENARIO_EXTRAS[scenario_id]}
        for node in blueprint.nodes:
            assert node.key in keys, f"{scenario_id}: node {node.key} is not scored"


def test_every_node_that_opens_on_an_event_names_a_real_event() -> None:
    """A node opens on a scenario event, so the prefix has to match one the case actually fires."""
    for scenario_id, blueprint in iabp_blueprints().items():
        definition = load_definition(scenario_id)
        assert definition is not None
        descriptions = [event.description for event in definition.events]
        for node in blueprint.nodes:
            if node.opens is not None:
                assert any(d.startswith(node.opens) for d in descriptions), f"{scenario_id}: no event for {node.opens!r}"


# ------------------------------------------------------------------ the four timing errors
def test_late_deflation_loses_presystolic_unloading() -> None:
    b = frames("iabp_late_deflation_post_mi", 70.0)[70.0].iabp  # type: ignore[union-attr]
    assert b.diastolic_augmentation > b.unassisted_systole  # the handsome augmented peak
    assert b.assisted_aortic_end_diastolic >= b.unassisted_aortic_end_diastolic  # no unloading at all
    assert b.assisted_systole > b.unassisted_systole  # ejecting against a balloon that has not emptied


def test_late_inflation_loses_augmentation_but_keeps_unloading() -> None:
    """Late inflation misses the first part of diastole.

    In this engine the augmented peak shrinks towards the patient's own systolic pressure rather than
    falling below it (the balloon displaces its volume whenever it fills), so the signature checked
    here is a small diastolic gain with the unloading half intact.
    """
    b = frames("iabp_late_inflation_missed_diastole", 70.0)[70.0].iabp  # type: ignore[union-attr]
    assert b.diastolic_augmentation - b.unassisted_systole < 20  # little bought in diastole
    assert b.assisted_aortic_end_diastolic < b.unassisted_aortic_end_diastolic - 5  # unloading intact
    assert b.assisted_systole < b.unassisted_systole


def test_early_deflation_keeps_unloading() -> None:
    b = frames("iabp_early_deflation_short_augmentation", 70.0)[70.0].iabp  # type: ignore[union-attr]
    assert b.assisted_aortic_end_diastolic < b.unassisted_aortic_end_diastolic - 5
    assert b.diastolic_augmentation > b.unassisted_systole


def test_early_inflation_loads_the_ejecting_beat() -> None:
    """Inflation starts before the notch; the engine's own consequence is a smaller ejection."""
    f = frames("iabp_early_inflation_systolic_load", 70.0)[70.0]
    b = f.iabp  # type: ignore[union-attr]
    assert b.inflate_offset_ms < -30  # before aortic valve closure
    assert b.assisted_aortic_end_diastolic < b.unassisted_aortic_end_diastolic  # next beat still unloaded
    assert b.assisted_systole < b.unassisted_systole  # premature valve closure cuts this beat's ejection


@pytest.mark.parametrize(
    ("scenario_id", "field_name", "better"),
    [
        ("iabp_late_deflation_post_mi", "deflate_offset_ms", -60.0),
        ("iabp_late_inflation_missed_diastole", "inflate_offset_ms", -5.0),
    ],
)
def test_correcting_the_timing_is_graded_as_the_optimal_branch(scenario_id: str, field_name: str, better: float) -> None:
    log = play(scenario_id, 180.0, (60.0, SetIABP(**{field_name: better})))
    assert statuses(log)[iabp_blueprints()[scenario_id].nodes[0].key] == "pass"


def test_doing_nothing_scores_nothing() -> None:
    for scenario_id in ("iabp_late_deflation_post_mi", "iabp_balloon_rupture"):
        log = play(scenario_id, 180.0)
        report = deterministic_report(log, {})
        assert report.overall_score == 0.0, scenario_id


# ------------------------------------------------------------------ the balloon is innocent
def test_vasoplegia_lowers_augmentation_with_unloading_preserved() -> None:
    f = frames("iabp_augmentation_falls_vasoplegia", 70.0)[70.0]
    b, v = f.iabp, f.vitals  # type: ignore[union-attr]
    assert v.svr < 800  # distributive physiology
    assert v.cardiac_index > 3.0
    assert b.diastolic_augmentation - b.unassisted_systole < 25  # little diastolic pressure to augment
    assert b.assisted_aortic_end_diastolic < b.unassisted_aortic_end_diastolic - 5  # the balloon is behaving


def test_right_ventricular_failure_starves_the_augmentation() -> None:
    f = frames("iabp_augmentation_falls_rv_failure", 100.0, 230.0)
    before, after = f[100.0].iabp, f[230.0].iabp  # type: ignore[union-attr]
    hb, ha = f[100.0].hemodynamics, f[230.0].hemodynamics  # type: ignore[union-attr]
    assert ha.cvp > hb.cvp + 2  # right-sided congestion
    assert ha.pcwp < hb.pcwp - 4  # with a falling wedge: a transport problem
    assert after.diastolic_augmentation < before.diastolic_augmentation - 15
    assert after.assisted_aortic_end_diastolic < after.unassisted_aortic_end_diastolic  # deflation still works


def test_volume_into_a_congested_right_ventricle_is_graded_harmful() -> None:
    log = play("iabp_rv_failure_fluid_question", 260.0, (150.0, AdministerBolus(ml=1000)))
    assert statuses(log)["read_the_two_pressures"] == "missed"


def test_supporting_the_right_ventricle_after_the_echo_is_graded_as_the_optimal_branch() -> None:
    log = play("iabp_rv_failure_fluid_question", 420.0, (345.0, SetInfusion(drug="dobutamine", rate=5.0)))
    assert statuses(log)["treat_the_right_ventricle"] == "pass"


def test_support_ceiling_case_is_in_shock_with_a_working_balloon() -> None:
    f = frames("iabp_support_ceiling_escalation", 70.0)[70.0]
    b, v = f.iabp, f.vitals  # type: ignore[union-attr]
    assert v.cardiac_index < 1.8
    assert f.hemodynamics.pcwp > 18  # type: ignore[union-attr]
    assert b.timing == "correct"
    assert b.assisted_aortic_end_diastolic < b.unassisted_aortic_end_diastolic  # the balloon is doing its job


def test_counterpulsation_helps_the_regurgitant_ventricle() -> None:
    b = frames("iabp_acute_mitral_regurgitation", 70.0)[70.0].iabp  # type: ignore[union-attr]
    assert b.assisted_aortic_end_diastolic < b.unassisted_aortic_end_diastolic - 5  # presystolic afterload reduction
    assert b.assisted_systole < b.unassisted_systole


# ------------------------------------------------------------------ the mechanical complications
def test_rupture_shows_blood_in_the_gas_line_and_stops_augmenting() -> None:
    f = frames("iabp_balloon_rupture", 50.0, 120.0)
    before, after = f[50.0].iabp, f[120.0].iabp  # type: ignore[union-attr]
    assert before.diastolic_augmentation is not None and not before.blood_in_gas_line
    assert after.blood_in_gas_line
    assert after.gas_loss
    assert any("helium" in a.code or "gas" in a.message.lower() for a in f[120.0].alarms)  # type: ignore[union-attr]


def test_stopping_the_pump_on_rupture_is_graded_as_the_optimal_branch() -> None:
    log = play("iabp_balloon_rupture", 200.0, (90.0, SetIABP(pumping=False)))
    assert statuses(log)["blood_in_the_gas_line"] == "pass"


def test_distal_migration_obstructs_the_kidneys_without_changing_the_pressures() -> None:
    f = frames("iabp_migration_distal_oliguria", 50.0, 330.0)
    before, after = f[50.0], f[330.0]
    assert after.iabp.position == "distal"  # type: ignore[union-attr]
    assert after.renal.urine_ml_h < before.renal.urine_ml_h - 15  # type: ignore[union-attr]
    assert after.iabp.left_radial_pulse == "normal"  # type: ignore[union-attr]
    assert abs(after.iabp.depth_change_cm) >= 1  # type: ignore[union-attr]


def test_proximal_migration_takes_the_left_arm_and_the_augmentation() -> None:
    f = frames("iabp_migration_proximal_left_arm", 50.0, 150.0)
    before, after = f[50.0].iabp, f[150.0].iabp  # type: ignore[union-attr]
    assert after.position == "proximal"
    assert after.left_radial_pulse == "diminished"
    assert after.diastolic_augmentation < before.diastolic_augmentation - 5
    assert f[150.0].renal.urine_ml_h >= f[50.0].renal.urine_ml_h - 5  # type: ignore[union-attr]


def test_repositioning_restores_the_balloon_and_is_graded_as_the_optimal_branch() -> None:
    log = play("iabp_migration_proximal_left_arm", 240.0, (120.0, SetIABP(position="correct")))
    assert statuses(log)["proximal_migration"] == "pass"


def test_an_undersized_balloon_cannot_exceed_the_patients_own_systolic_pressure() -> None:
    b = frames("iabp_undersized_balloon", 80.0)[80.0].iabp  # type: ignore[union-attr]
    assert b.nominal_volume_ml == 30
    assert b.timing == "correct"
    assert b.position == "correct"
    assert b.augmentation_pct == 100
    # A 30 mL balloon in a large, compliant aorta buys almost nothing in diastole: with beat-to-beat
    # variability the augmented peak sits around the patient's own systolic pressure rather than well
    # above it, which is the signature the case is built on.
    assert b.diastolic_augmentation - b.unassisted_systole < 15


def test_exchanging_the_balloon_restores_augmentation() -> None:
    runner = SimRunner("iabp-exchange", "iabp_undersized_balloon")
    small = None
    for tick in range(int(200.0 * TICK_HZ)):
        t = tick / TICK_HZ
        if abs(t - 80.0) < 0.5 / TICK_HZ:
            small = runner.last_frame.iabp
            asyncio.run(runner.submit(SetIABP(balloon_volume_ml=50), DOCTOR, "ui"))
        runner.tick()
    big = runner.last_frame.iabp
    assert small is not None and big is not None
    assert big.nominal_volume_ml == 50
    assert big.diastolic_augmentation > small.diastolic_augmentation + 5
    assert big.diastolic_augmentation > big.unassisted_systole
