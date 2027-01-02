"""Percutaneous microaxial pump / 5.5 (CLAUDE.md 3.C): suction events and their resolution, motor current
and placement signal behaviour, purge system alarms."""

from __future__ import annotations

from app.engine.mcs_coupling import MCSSimulation
from app.models.commands import GiveVolume, SetImpella, SetImpellaPurge, SetPatient
from app.models.telemetry import AlarmPriority
from tests.helpers import alarm_codes, healthy, hemo, settle, shock


def _shock_on_impella(p_level: int = 8) -> MCSSimulation:
    sim = shock()
    sim.attach_impella(p_level=p_level)
    sim.run(15)
    return sim


def _assert_no_suction(sim: MCSSimulation) -> None:
    assert sim.impella is not None
    assert not sim.impella.suction
    assert "impella.suction" not in alarm_codes(sim)


def _assert_suction(sim: MCSSimulation, flow_before: float) -> None:
    imp = sim.impella
    assert imp is not None
    assert imp.suction
    alarms = {a.code: a for a in sim.alarms()}
    assert alarms["impella.suction"].priority is AlarmPriority.HIGH
    assert imp.flow_lpm < flow_before - 0.5  # flow drops


# ------------------------------------------------------------------ suction
def test_hypovolaemia_causes_suction_with_flow_drop_and_motor_current_spikes() -> None:
    sim = _shock_on_impella()
    imp = sim.impella
    _assert_no_suction(sim)
    q0, wander0 = imp.flow_lpm, imp.motor_current_variation
    sim.apply_command(GiveVolume(ml=-1500))
    settle(sim, 15)
    _assert_suction(sim, q0)
    # The inlet is drawn on and let go over seconds, so the motor current wanders between beats.
    assert imp.motor_current_variation > wander0 + 40


def test_reducing_p_level_resolves_suction() -> None:
    sim = _shock_on_impella()
    sim.apply_command(GiveVolume(ml=-1500))
    settle(sim, 15)
    assert sim.impella.suction
    sim.apply_command(SetImpella(p_level=3))
    settle(sim, 10)
    _assert_no_suction(sim)
    sim.apply_command(SetImpella(p_level=8))  # cause not fixed: suction recurs
    settle(sim, 10)
    assert sim.impella.suction


def test_volume_resuscitation_resolves_suction() -> None:
    sim = _shock_on_impella()
    sim.apply_command(GiveVolume(ml=-1500))
    settle(sim, 15)
    assert sim.impella.suction
    sim.apply_command(GiveVolume(ml=1000))
    settle(sim, 15)
    _assert_no_suction(sim)


def test_rv_failure_causes_suction() -> None:
    sim = _shock_on_impella()
    q0 = sim.impella.flow_lpm
    sim.apply_command(SetPatient(rv_contractility=0.1, pvr=0.4))  # RV failure with raised PVR
    h = settle(sim, 30)  # the left atrium empties first, then the LV collapses onto the inlet
    _assert_suction(sim, q0)
    assert h.cvp > 15  # high CVP with an empty LV: the RV-failure signature
    assert h.lvedp < 3


def test_tamponade_causes_suction() -> None:
    sim = _shock_on_impella()
    q0 = sim.impella.flow_lpm
    sim.apply_command(SetPatient(pericardial_pressure=22))
    h = settle(sim, 20)
    _assert_suction(sim, q0)
    assert h.cvp > 15


def test_inlet_against_septum_causes_suction_until_repositioned() -> None:
    sim = _shock_on_impella()
    q0 = sim.impella.flow_lpm
    sim.apply_command(SetImpella(position="inlet_against_wall"))
    settle(sim, 10)
    _assert_suction(sim, q0)
    sim.apply_command(SetImpella(position="correct"))
    settle(sim, 10)
    _assert_no_suction(sim)


def test_adequate_preload_has_no_suction() -> None:
    for p in (2, 5, 9):
        _assert_no_suction(_shock_on_impella(p))


# ------------------------------------------------------- signals / waveforms
def test_motor_current_pulsatile_with_contracting_lv_flat_with_severe_failure() -> None:
    contracting = healthy()
    contracting.attach_impella(p_level=8)
    contracting.run(10)
    failing = _shock_on_impella(8)
    failing.apply_command(SetPatient(lv_contractility=0.1))
    failing.run(15)
    assert contracting.impella.motor_current_pulsatility > 100  # mA swing
    assert failing.impella.motor_current_pulsatility < 0.25 * contracting.impella.motor_current_pulsatility


def test_motor_current_flattens_with_complete_unloading_on_ecmo() -> None:
    sim = shock()
    sim.attach_ecmo("VA", rpm=3500)
    sim.attach_impella(p_level=9)
    h = settle(sim, 20)
    assert h.aortic_valve_closed
    assert sim.impella.motor_current_pulsatility < 120
    w = sim.frame().waveforms
    assert w.impella_motor_current and max(w.impella_motor_current) - min(w.impella_motor_current) < 120


def test_placement_signal_aortic_when_correct_ventricular_when_too_deep() -> None:
    sim = _shock_on_impella(4)
    imp = sim.impella
    h = hemo(sim)
    assert imp.placement_dia > 0.7 * h.diastolic_bp  # aortic waveform: high diastolic pressure
    sim.apply_command(SetImpella(position="too_deep"))
    h2 = settle(sim, 10)
    assert imp.placement_dia < h2.lvedp + 5  # ventricular waveform: diastole near LVEDP
    assert "impella.position" in alarm_codes(sim)


def test_impella_flow_rises_with_p_level_cp_and_55() -> None:
    for model, max_lpm in (("CP", 4.5), ("5.5", 6.5)):
        flows = []
        for p in (2, 5, 8):
            sim = shock()
            sim.attach_impella(model, p_level=p)
            sim.run(15)
            flows.append(sim.impella.flow_lpm)
        assert flows == sorted(flows)
        assert flows[-1] < max_lpm
    # 5.5 provides more support than CP at the same P-level
    cp, i55 = shock(), shock()
    cp.attach_impella("CP", p_level=8)
    i55.attach_impella("5.5", p_level=8)
    cp.run(15)
    i55.run(15)
    assert i55.impella.flow_lpm > cp.impella.flow_lpm + 0.5


# ------------------------------------------------------------------- purge
def test_purge_pressure_normal_range() -> None:
    sim = _shock_on_impella(4)
    imp = sim.impella
    assert 300 <= imp.purge_pressure <= 1100
    assert 2 <= imp.purge_flow <= 30
    assert not {c for c in alarm_codes(sim) if c.startswith("impella.purge")}


def test_purge_occlusion_alarm_escalates() -> None:
    sim = _shock_on_impella(4)
    sim.apply_command(SetImpellaPurge(purge_resistance=10))
    sim.run(5)
    alarm = {a.code: a for a in sim.alarms()}["impella.purge_pressure_high"]
    assert sim.impella.purge_pressure > 1100
    assert sim.impella.purge_flow == 2.0
    assert alarm.priority is AlarmPriority.MEDIUM
    sim.run(65)
    assert {a.code: a for a in sim.alarms()}["impella.purge_pressure_high"].priority is AlarmPriority.HIGH


def test_blocked_purge_is_high_priority_immediately() -> None:
    sim = _shock_on_impella(4)
    sim.apply_command(SetImpellaPurge(purge_resistance=50))
    sim.run(3)
    alarms = {a.code: a for a in sim.alarms()}
    assert alarms["impella.purge_blocked"].priority is AlarmPriority.HIGH


def test_purge_leak_low_pressure_alarm() -> None:
    sim = _shock_on_impella(4)
    sim.apply_command(SetImpellaPurge(purge_leak=True))
    sim.run(2)
    assert sim.impella.purge_pressure < 300
    assert "impella.purge_pressure_low" in alarm_codes(sim)
