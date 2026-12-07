"""Vertical-prototype presets (each starts in its problem state and the expected fix works),
the blood gas / lactate model, PEEP recruitment, V-AV ECMO and the echo waveform channels."""

from __future__ import annotations

import pytest

from app.engine.mcs_coupling import steady_state_lactate
from app.models.commands import AdministerBolus, DrawABG, InsertImpella, SetECMO, SetImpella, SetPatient
from app.scenarios.loader import ScenarioRunner, build_simulation, load_scenario
from tests.helpers import alarm_codes


def _preset(scenario_id: str, settle_s: float = 30.0) -> ScenarioRunner:
    runner = build_simulation(load_scenario(scenario_id))
    runner.run(settle_s)
    return runner


# ----------------------------------------------------------------------------- presets
def test_preset_lv_distension_starts_distended_and_impella_vents() -> None:
    r = _preset("preset_va_ecmo_lv_distension")
    h = r.sim.hemodynamics
    assert h.aortic_valve_closed and h.lv_stasis  # closed valve, smoke expected
    assert 28 <= h.pcwp <= 36
    assert h.pulse_pressure < 10
    assert "patient.av_closed" in alarm_codes(r.sim)
    r.sim.apply_command(InsertImpella(model="CP", p_level=5))
    r.run(45)
    h2 = r.sim.hemodynamics
    assert h2.pcwp < 26 and h2.pcwp < h.pcwp - 6  # LV decompressed
    assert h2.lvedv < h.lvedv - 5
    assert "patient.av_closed" not in alarm_codes(r.sim)  # vented: downgraded to advisory
    assert "patient.av_closed_vented" in alarm_codes(r.sim)


def test_preset_impella_suction_starts_in_suction_and_lower_p_plus_volume_fixes_it() -> None:
    r = _preset("preset_impella_suction")
    assert r.sim.impella.suction
    assert "impella.suction" in alarm_codes(r.sim)
    map_before = r.sim.hemodynamics.mean_arterial_pressure
    r.sim.apply_command(SetImpella(p_level=4))
    r.run(20)
    r.sim.apply_command(AdministerBolus(ml=500))
    r.run(40)
    assert not r.sim.impella.suction
    assert "impella.suction" not in alarm_codes(r.sim)
    assert r.sim.hemodynamics.mean_arterial_pressure > map_before + 10


def test_preset_harlequin_differential_hypoxaemia_fixed_by_ventilator() -> None:
    r = _preset("preset_harlequin")
    g = r.sim.gas
    assert g.spo2_upper < 0.88 and g.spo2_lower > 0.93
    r.sim.apply_command(SetPatient(ventilator_fio2=1.0, peep=14))
    r.run(40)
    assert r.sim.gas.spo2_upper > 0.92


def test_preset_harlequin_fixed_by_vav_conversion_with_adequate_flow() -> None:
    r = _preset("preset_harlequin")
    before = r.sim.gas.spo2_upper
    r.sim.apply_command(SetECMO(venous_return_fraction=0.5, rpm=4000))
    r.run(40)
    assert r.sim.gas.spo2_upper > 0.92 > before
    assert r.sim.frame().ecmo.venous_return_fraction == 0.5


def test_vav_needs_a_va_circuit() -> None:
    r = build_simulation(load_scenario("vv_ecmo_recirculation"))
    with pytest.raises(ValueError):
        r.sim.apply_command(SetECMO(venous_return_fraction=0.3))


# -------------------------------------------------------------------- PEEP and gases
def test_peep_recruits_shunt_and_improves_oxygenation() -> None:
    r = _preset("preset_harlequin")
    shunt_before = r.sim.gas.params.effective_shunt
    po2_before = r.sim.gas.po2_upper
    r.sim.apply_command(SetPatient(peep=15))
    r.run(30)
    assert r.sim.gas.params.effective_shunt < shunt_before
    assert r.sim.gas.po2_upper > po2_before
    assert r.sim.frame().ventilator.peep == 15


def test_lactate_steady_state_rises_with_o2_extraction() -> None:
    assert steady_state_lactate(0.25) == pytest.approx(1.0)
    assert steady_state_lactate(0.5) > 2.5
    assert steady_state_lactate(0.8) > steady_state_lactate(0.5)
    assert steady_state_lactate(5.0) <= 20.0


def test_low_flow_raises_lactate_and_causes_metabolic_acidosis() -> None:
    r = _preset("preset_va_ecmo_lv_distension", settle_s=5)
    r.sim.apply_command(SetECMO(clamped=True))
    r.run(150)
    abg = r.sim.blood_gas()
    assert abg.lactate > 5.5  # started at 4.5, rising with no ECMO flow
    assert abg.hco3 < 20 and abg.ph < 7.35
    assert abg.base_excess < -4


def test_abg_site_matters_on_femoral_va_ecmo() -> None:
    r = _preset("preset_harlequin")
    r.sim.apply_command(DrawABG(site="right_radial"))
    radial = r.sim.last_abg
    r.sim.apply_command(DrawABG(site="femoral"))
    femoral = r.sim.last_abg
    assert radial is not None and femoral is not None
    assert radial.pao2 < femoral.pao2 - 20
    assert radial.paco2 == femoral.paco2
    assert 7.0 < radial.ph < 7.6


# ---------------------------------------------------------------------- echo channels
def test_echo_waveform_channels_track_the_cardiac_cycle() -> None:
    r = _preset("healthy_baseline", settle_s=5)
    r.sim.clear_waveforms()
    r.run(2.0)
    w = r.sim.frame().waveforms
    n = len(w.ecg)
    assert n > 200
    for ch in (w.lv_volume, w.rv_volume, w.rv_pressure, w.aortic_flow, w.mitral_flow):
        assert len(ch) == n
    assert max(w.lv_volume) - min(w.lv_volume) > 40  # stroke volume visible
    assert max(w.aortic_flow) > 100 and min(w.aortic_flow) >= 0
    assert max(w.mitral_flow) > 50
