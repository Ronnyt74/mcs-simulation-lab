"""IABP (CLAUDE.md 3.D): correct timing landmarks, the four timing errors and helium leak.
Assessed at 1:2 so assisted and unassisted beats can be compared, as at the bedside."""

from __future__ import annotations

import pytest

from app.engine.mcs_coupling import MCSSimulation
from app.models.commands import InjectFault, SetIABP
from app.models.telemetry import AlarmPriority
from tests.helpers import alarm_codes, hemo, lv_failure


def _on_iabp(inflate_ms: float = 0, deflate_ms: float = 0, ratio: int = 2) -> MCSSimulation:
    sim = lv_failure()
    sim.attach_iabp(ratio=ratio)
    sim.apply_command(SetIABP(inflate_offset_ms=inflate_ms, deflate_offset_ms=deflate_ms))
    sim.run(15)
    return sim


@pytest.fixture(scope="module")
def correct() -> MCSSimulation:
    return _on_iabp()


def _m(sim: MCSSimulation) -> dict[str, float]:
    m = sim.iabp.metrics()
    assert all(v is not None for v in m.values())
    return m  # type: ignore[return-value]


def _beats(sim: MCSSimulation, n: int = 4):
    return list(sim.history)[-n:]


def test_correct_timing_augments_diastole_and_reduces_afterload(correct) -> None:
    m = _m(correct)
    assert correct.iabp.timing_assessment == "correct"
    assert m["diastolic_augmentation"] > m["unassisted_systole"]  # augmentation exceeds systole
    assert m["assisted_aortic_end_diastolic"] < m["unassisted_aortic_end_diastolic"] - 2  # BAEDP < PAEDP
    assert m["assisted_systole"] < m["unassisted_systole"]  # afterload reduction
    assert "iabp.timing" not in alarm_codes(correct)


def test_inflation_tracks_dicrotic_notch(correct) -> None:
    h = hemo(correct)
    notch_s = correct.iabp._notch_phase
    av_close_s = h.aortic_valve_open_ms / 1000.0
    assert notch_s > av_close_s  # inflation scheduled after the valve has closed
    assert notch_s < correct.circ.period / 2


def test_early_inflation_closes_valve_prematurely_and_raises_lvedp(correct) -> None:
    """Balloon inflates during ejection: ejection is cut short (stroke volume truncated),
    the LV generates higher pressure against the balloon, and LVEDP rises."""
    sim = _on_iabp(inflate_ms=-100)
    beats, ref = _beats(sim), _beats(correct)
    assert min(b.native_stroke_volume for b in beats) < 0.75 * min(b.native_stroke_volume for b in ref)
    assert max(b.lv_peak_systolic_pressure for b in beats) > max(b.lv_peak_systolic_pressure for b in ref) + 8
    assert max(b.lvedp for b in beats) > max(b.lvedp for b in ref) + 1
    assert sim.iabp.timing_assessment == "early_inflation"
    assert "iabp.timing" in alarm_codes(sim)


def test_late_inflation_blunts_augmentation(correct) -> None:
    sim = _on_iabp(inflate_ms=100)
    assert _m(sim)["diastolic_augmentation"] < _m(correct)["diastolic_augmentation"] - 4
    assert sim.iabp.timing_assessment == "late_inflation"


def test_early_deflation_loses_afterload_reduction(correct) -> None:
    sim = _on_iabp(deflate_ms=-250)
    ok, early = _m(correct), _m(sim)
    reduction_ok = ok["unassisted_aortic_end_diastolic"] - ok["assisted_aortic_end_diastolic"]
    reduction_early = early["unassisted_aortic_end_diastolic"] - early["assisted_aortic_end_diastolic"]
    # The early dip only partly recovers before the next beat, so the loss is partial (see README limitations).
    assert reduction_early < 0.75 * reduction_ok
    assert early["assisted_systole"] >= ok["assisted_systole"]
    assert sim.iabp.retrograde_coronary_flow_risk


def test_late_deflation_increases_afterload_and_assisted_systole(correct) -> None:
    sim = _on_iabp(deflate_ms=250)
    m = _m(sim)
    assert m["assisted_aortic_end_diastolic"] > m["unassisted_aortic_end_diastolic"]  # BAEDP >= PAEDP
    assert m["assisted_systole"] > m["unassisted_systole"]
    lv_peak_late = max(b.lv_peak_systolic_pressure for b in _beats(sim))
    lv_peak_ok = max(b.lv_peak_systolic_pressure for b in _beats(correct))
    assert lv_peak_late > lv_peak_ok + 5  # LV ejects against the still-inflated balloon


def test_helium_leak_alarm_and_augmentation_plateau_drop() -> None:
    sim = _on_iabp()
    aug_before = _m(sim)["diastolic_augmentation"]
    sim.apply_command(InjectFault(fault="iabp_helium_leak", severity=0.5))
    sim.run(6)
    alarms = {a.code: a for a in sim.alarms()}
    assert alarms["iabp.helium_leak"].priority is AlarmPriority.HIGH
    assert "helium leak" in alarms["iabp.helium_leak"].message.lower() and "remove" not in alarms["iabp.helium_leak"].message.lower()
    assert sim.iabp.helium_volume < 0.9 * sim.iabp.nominal_volume
    assert _m(sim)["diastolic_augmentation"] < aug_before - 2  # partly filled balloon
    sim.run(6)
    # Console detects gas loss: stops pumping, augmentation gone, cannot be restarted.
    assert sim.iabp.gas_loss and not sim.iabp.pumping
    assert sim.iabp.metrics()["diastolic_augmentation"] is None
    assert "iabp.helium_leak" in alarm_codes(sim)
    with pytest.raises(ValueError):
        sim.apply_command(SetIABP(pumping=True))


def _balloon_trace(sim: MCSSimulation, seconds: float = 3.0) -> list[float]:
    sim.clear_waveforms()
    sim.run(seconds)
    return list(sim.frame().waveforms.iabp_balloon_pressure or [])


def test_balloon_pressure_plateau_tracks_aortic_diastole_and_drops_with_helium_leak() -> None:
    sim = _on_iabp(ratio=1)
    trace = _balloon_trace(sim)
    plateau = max(trace)
    aug = sim.iabp.metrics()["diastolic_augmentation"]
    assert aug is not None
    assert min(trace) < 0  # deflated baseline / undershoot below zero
    assert aug - 5 < plateau < aug + 40  # plateau at augmented pressure, with a short overshoot
    sim.apply_command(InjectFault(fault="iabp_helium_leak", severity=0.5))
    sim.run(10)
    assert max(_balloon_trace(sim)) < plateau - 20


def test_remove_leaking_balloon_clears_device_and_alarm() -> None:
    from app.models.commands import RemoveDevice

    sim = _on_iabp()
    sim.apply_command(InjectFault(fault="iabp_helium_leak", severity=1.0))
    sim.run(5)
    assert "iabp.helium_leak" in alarm_codes(sim)
    sim.apply_command(RemoveDevice(device="iabp"))
    sim.run(3)
    assert sim.iabp is None
    assert not any(c.startswith("iabp.") for c in alarm_codes(sim))
    assert sim.frame().waveforms.iabp_balloon_pressure is None


def test_timing_alarm_does_not_name_the_error() -> None:
    sim = _on_iabp(inflate_ms=-100)
    msg = {a.code: a.message for a in sim.alarms()}["iabp.timing"]
    assert "early" not in msg.lower() and "late" not in msg.lower()


# --- Shape of the trace: the textbook 1:3 strip Ronny supplied (one augmented beat, then two without the balloon)
@pytest.mark.morphology
def test_strip_at_1_to_3_matches_the_textbook_landmarks() -> None:
    from app.engine.scenario_loader import build_simulation
    from app.scenarios.loader import load_scenario

    sim = build_simulation(load_scenario("iabp_timing"), warm_up=False).sim
    sim.apply_command(SetIABP(ratio=3, inflate_offset_ms=0, deflate_offset_ms=0))
    sim.run(15)
    m = _m(sim)
    pulse = m["unassisted_systole"] - m["unassisted_aortic_end_diastolic"]
    # Order of the landmarks, highest to lowest
    assert m["diastolic_augmentation"] > m["unassisted_systole"] + 0.15 * pulse
    assert m["unassisted_systole"] > m["assisted_systole"]
    assert m["unassisted_aortic_end_diastolic"] - m["assisted_aortic_end_diastolic"] > 0.1 * pulse
    # The numbers on the console are the ones on the trace
    sim.clear_waveforms()
    sim.run(3 * sim.circ.period)
    abp = sim.frame().waveforms.abp
    assert max(abp) == pytest.approx(m["diastolic_augmentation"], abs=4)
    assert min(abp) == pytest.approx(m["assisted_aortic_end_diastolic"], abs=4)


def test_augmentation_peaks_early_and_slopes_down(correct) -> None:
    """The augmented wave is a peak that runs off, not a plateau."""
    sim = _on_iabp()
    sim.clear_waveforms()
    sim.run(2 * sim.circ.period)
    w = sim.frame().waveforms
    inflated = [p for p, v in zip(w.abp, w.iabp_balloon_volume, strict=True) if v > 36]
    peak = max(inflated)
    assert inflated.index(peak) < len(inflated) / 3
    assert inflated[-1] < peak - 15


@pytest.mark.morphology
def test_balloon_sensor_replaces_the_line_only_while_the_balloon_is_in() -> None:
    from app.engine.scenario_loader import build_simulation
    from app.models.commands import RemoveDevice
    from app.scenarios.loader import load_scenario

    sim = build_simulation(load_scenario("iabp_timing"), warm_up=False).sim
    case_line = sim.arterial_morphology
    assert sim.art_line.profile != case_line
    sim.apply_command(RemoveDevice(device="iabp"))
    assert sim.art_line.profile == case_line


@pytest.mark.parametrize("ratio", [2, 3])
def test_unassisted_end_diastole_is_reported_when_there_is_an_unassisted_beat(ratio: int) -> None:
    sim = _on_iabp(ratio=ratio)
    for _ in range(8):  # stays on screen on every beat of the cycle
        sim.run(sim.circ.period)
        s = sim.iabp.status()
        assert s.unassisted_aortic_end_diastolic is not None and s.assisted_aortic_end_diastolic is not None
        assert s.unassisted_aortic_end_diastolic > s.assisted_aortic_end_diastolic


def test_no_unassisted_reading_at_1_to_1() -> None:
    sim = _on_iabp(ratio=2)
    sim.apply_command(SetIABP(ratio=1))
    sim.run(8 * sim.circ.period)
    s = sim.iabp.status()
    assert s.unassisted_aortic_end_diastolic is None and s.unassisted_systole is None
    assert s.assisted_aortic_end_diastolic is not None
    sim.apply_command(SetIABP(pumping=False))
    sim.run(4 * sim.circ.period)
    s = sim.iabp.status()  # standby: every beat is unassisted
    assert s.unassisted_aortic_end_diastolic is not None and s.assisted_aortic_end_diastolic is None
