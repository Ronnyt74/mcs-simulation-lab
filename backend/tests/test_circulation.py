"""Native circulation: physiological ranges, conservation and the basic laws the device
models depend on (Frank-Starling, afterload, contractility)."""

from __future__ import annotations

import pytest

from app.engine.mcs_coupling import MCSSimulation
from app.engine.pulse_wrapper import PulseUnavailableError, create_physiology_backend
from app.models.commands import GiveVolume, SetPatient
from app.models.telemetry import TelemetryFrame
from tests.helpers import hemo, healthy, settle, shock


def test_healthy_adult_vitals_in_normal_range() -> None:
    h = hemo(healthy())
    assert 70 <= h.mean_arterial_pressure <= 105
    assert 95 <= h.systolic_bp <= 140
    assert 55 <= h.diastolic_bp <= 90
    assert 4.0 <= h.native_cardiac_output <= 7.0
    assert 0.50 <= h.lv_ejection_fraction <= 0.70
    assert 2 <= h.cvp <= 10
    assert 6 <= h.pcwp <= 14
    assert 15 <= h.pa_systolic <= 35
    assert not h.aortic_valve_closed


def test_cardiogenic_shock_profile() -> None:
    h = hemo(shock())
    assert h.mean_arterial_pressure < 65
    assert h.native_cardiac_output / 1.9 < 2.2  # cardiac index < 2.2 L/min/m2 (BSA ~1.9)
    assert h.pcwp > 18
    assert h.cvp > 8
    assert h.lv_ejection_fraction < 0.25


def test_right_and_left_outputs_balance_at_steady_state() -> None:
    h = hemo(healthy(warmup_s=30))
    assert h.rv_output == pytest.approx(h.native_cardiac_output, rel=0.05)


def test_blood_volume_conserved_with_all_devices_running() -> None:
    sim = shock(warmup_s=0)
    sim.attach_ecmo("VA", rpm=3500)
    sim.attach_impella(p_level=6)
    sim.attach_iabp()
    v_start = sim.circ.total_volume
    sim.run(20)
    sim.apply_command(GiveVolume(ml=250))
    sim.run(5)
    rn = sim.renal  # urine output and maintenance fluid also change the volume, and are charted
    charted = rn.intake_ml - rn.urine_ml - rn.uf_ml - rn.other_out_ml
    assert sim.circ.total_volume == pytest.approx(v_start + charted, abs=1e-6)
    assert charted == pytest.approx(250, abs=1.0)


def test_increasing_afterload_without_contractility_change_decreases_stroke_volume() -> None:
    sim = healthy()
    base = hemo(sim)
    sim.apply_command(SetPatient(svr=1.6))
    high = settle(sim)
    assert high.mean_arterial_pressure > base.mean_arterial_pressure + 10
    assert high.native_stroke_volume < base.native_stroke_volume - 5
    assert high.lvedp > base.lvedp  # ventricle operates at a larger volume


def test_increasing_contractility_raises_stroke_volume_and_lowers_lvedp() -> None:
    sim = shock()
    base = hemo(sim)
    sim.apply_command(SetPatient(lv_contractility=0.8))
    better = settle(sim, 20)
    assert better.native_stroke_volume > base.native_stroke_volume
    assert better.lvedp < base.lvedp
    assert better.lv_ejection_fraction > base.lv_ejection_fraction


def test_frank_starling_volume_loading_raises_stroke_volume() -> None:
    sim = healthy()
    base = hemo(sim)
    sim.apply_command(GiveVolume(ml=500))
    loaded = settle(sim)
    assert loaded.lvedv > base.lvedv
    assert loaded.native_stroke_volume > base.native_stroke_volume
    assert loaded.cvp > base.cvp


def test_engine_is_deterministic() -> None:
    a, b = shock(warmup_s=0), shock(warmup_s=0)
    for sim in (a, b):
        sim.attach_ecmo("VA", rpm=3800)
        sim.attach_impella(p_level=7)
        sim.attach_heartmate3()
        sim.run(12)
    assert a.circ.v == b.circ.v
    assert hemo(a) == hemo(b)


def test_telemetry_frame_is_valid_pydantic_and_carries_waveforms() -> None:
    sim = shock(warmup_s=5)
    assert len(sim.frame().waveforms.abp) == 250  # undrained buffer is capped at 2 s
    sim.attach_impella(p_level=4)
    frame = sim.advance(1 / 30)
    assert isinstance(frame, TelemetryFrame)
    TelemetryFrame.model_validate_json(frame.model_dump_json())
    # 1/30 s at 125 Hz -> ~4 samples per frame
    assert 3 <= len(frame.waveforms.abp) <= 5
    assert frame.waveforms.impella_motor_current is not None
    assert frame.impella is not None
    sim.run(2)
    assert len(sim.frame().waveforms.abp) == pytest.approx(250, abs=2)


def test_pulse_backend_requests_fail_clearly_when_not_installed() -> None:
    assert isinstance(create_physiology_backend(), object)
    with pytest.raises(PulseUnavailableError):
        create_physiology_backend(backend="pulse")


def test_simulation_runs_faster_than_real_time() -> None:
    import time

    sim = MCSSimulation()
    sim.attach_ecmo("VA", rpm=3000)
    sim.attach_impella(p_level=5)
    start = time.perf_counter()
    sim.run(5.0)
    assert time.perf_counter() - start < 5.0 / 4  # at least 4x real time
