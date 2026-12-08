"""Ventilator: respiratory mechanics, derived numerics, gas-exchange and haemodynamic coupling, voice tools."""

import asyncio

import pytest

from app.ai.orders import interpret
from app.ai.tools import ventilator_summary
from app.engine.ventilator import LungMechanics, VentSettings, ett_drop, simulate_cycle
from app.models.commands import InjectFault, SetPatient, SetVentilator
from app.scenarios.loader import build_simulation, load_scenario


def _run(sid: str = "healthy_baseline", seconds: float = 5.0, intubate: bool = True):
    r = build_simulation(load_scenario(sid))
    if intubate:
        r.sim.apply_command(SetVentilator(intubate=True))
    r.run(seconds)
    return r, r.sim


def test_volume_control_mechanics_match_the_equation_of_motion() -> None:
    c = simulate_cycle(VentSettings(tidal_volume_ml=500, rate=12, ti_s=1.0), LungMechanics(compliance_ml_cmh2o=50, airway_resistance=8), peep=5)
    assert c.vte_ml == pytest.approx(500, abs=5)
    assert c.plateau == pytest.approx(5 + 500 / 50, abs=0.3)  # PEEP + Vt / C
    assert c.static_compliance == pytest.approx(50, abs=1.5)
    assert c.dynamic_compliance < c.static_compliance  # resistive pressure adds to the peak
    assert c.peak > c.plateau > c.mean > 5
    assert c.auto_peep < 0.5
    assert c.minute_ventilation_lpm == pytest.approx(6.0, abs=0.1)
    assert 8 < c.resistance < 20  # airway + 7.5 tube


def test_stiff_lungs_raise_plateau_and_driving_pressure() -> None:
    soft = simulate_cycle(VentSettings(), LungMechanics(compliance_ml_cmh2o=50), 5)
    stiff = simulate_cycle(VentSettings(), LungMechanics(compliance_ml_cmh2o=20), 5)
    assert stiff.plateau > soft.plateau + 10
    assert stiff.driving_pressure == pytest.approx(420 / 20, abs=0.5)


def test_short_expiratory_time_and_high_resistance_trap_gas() -> None:
    c = simulate_cycle(VentSettings(rate=32, ti_s=1.1), LungMechanics(airway_resistance=25), 5)
    assert c.auto_peep > 5
    assert c.total_peep == pytest.approx(5 + c.auto_peep)
    assert c.static_compliance == pytest.approx(50, abs=2)  # measured against total PEEP


def test_smaller_tube_raises_resistance_and_atc_restores_pressure_control_volume() -> None:
    assert ett_drop(1.0, 6.0) > 3 * ett_drop(1.0, 8.0)
    big = simulate_cycle(VentSettings(mode="PC", inspiratory_pressure=15, ett_id_mm=8.0), LungMechanics(), 5)
    small = simulate_cycle(VentSettings(mode="PC", inspiratory_pressure=15, ett_id_mm=6.0), LungMechanics(), 5)
    small_atc = simulate_cycle(VentSettings(mode="PC", inspiratory_pressure=15, ett_id_mm=6.0, atc_percent=100), LungMechanics(), 5)
    assert small.vte_ml < big.vte_ml - 40
    assert small_atc.vte_ml > small.vte_ml + 40
    assert small_atc.peak > small.peak  # the ventilator adds the tube drop at the airway


def test_default_settings_leave_existing_physiology_unchanged() -> None:
    _, sim = _run()
    assert sim.gas.params.ventilation_scale == pytest.approx(1.0)
    assert sim.baseline_params.intrathoracic_pressure == pytest.approx(0.0)
    assert sim.baseline_params.pvr_lung_factor == pytest.approx(1.0)
    v = sim.frame().ventilator
    assert v.mode == "VC" and v.exhaled_tidal_volume_ml == pytest.approx(420, abs=5)


def test_rate_and_tidal_volume_drive_paco2() -> None:
    r, sim = _run()
    base = sim.gas.paco2
    sim.apply_command(SetVentilator(rate=8))
    r.run(90)
    assert sim.gas.paco2 > base + 25
    sim.apply_command(SetVentilator(rate=24, tidal_volume_ml=500))
    r.run(90)
    assert sim.gas.paco2 < base - 8


def test_high_peep_raises_cvp_and_lowers_cardiac_output() -> None:
    r, sim = _run()
    h0 = sim.hemodynamics
    sim.apply_command(SetVentilator(peep=15))
    r.run(30)
    h1 = sim.hemodynamics
    assert sim.baseline_params.intrathoracic_pressure > 1.0
    assert h1.cvp > h0.cvp + 1.0
    assert h1.total_systemic_flow < h0.total_systemic_flow - 0.3
    # The old set_patient PEEP path feeds the same model.
    sim.apply_command(SetPatient(peep=5))
    r.run(30)
    assert sim.hemodynamics.total_systemic_flow == pytest.approx(h0.total_systemic_flow, abs=0.15)


def test_disconnect_alarms_and_desaturates_then_reconnect_recovers() -> None:
    r, sim = _run()
    sim.apply_command(InjectFault(fault="vent_disconnect"))
    r.run(120)
    f = sim.frame()
    assert f.ventilator.disconnected and f.ventilator.measured_rate == 0
    assert any(a.code == "vent.disconnect" for a in f.alarms)
    assert sim.gas.paco2 > 70 and sim.gas.spo2_upper < 0.9
    sim.apply_command(SetVentilator(reconnect=True))
    r.run(60)
    assert sim.gas.spo2_upper > 0.93 and sim.gas.paco2 < 50


def test_tube_obstruction_raises_peak_not_plateau_and_suction_clears_it() -> None:
    r, sim = _run()
    v0 = sim.frame().ventilator
    sim.apply_command(InjectFault(fault="ett_obstruction", severity=1.0))
    r.run(3)
    v1 = sim.frame().ventilator
    assert v1.peak_pressure > v0.peak_pressure + 15
    # Plateau only rises by the gas trapped behind the narrowed tube: driving pressure is unchanged.
    assert v1.driving_pressure == pytest.approx(v0.driving_pressure, abs=0.5)
    assert any(a.code == "vent.high_peak" for a in sim.alarms())
    sim.apply_command(SetVentilator(suction_ett=True))
    r.run(3)
    assert sim.frame().ventilator.peak_pressure == pytest.approx(v0.peak_pressure, abs=0.5)


def test_waveforms_stream_pressure_flow_and_volume() -> None:
    r, sim = _run()
    sim.frame()
    r.run(4)
    w = sim.frame().waveforms
    assert len(w.paw) == len(w.abp) == len(w.vent_flow) == len(w.vent_volume) > 100
    assert max(w.paw) > 15 and min(w.paw) == pytest.approx(5.0, abs=0.1)
    assert max(w.vent_flow) > 0 > min(w.vent_flow)
    assert max(w.vent_volume) == pytest.approx(420, abs=10)


def test_orders_and_summary() -> None:
    _, sim = _run()
    f = sim.frame()
    assert interpret("tidal volume 400 and rate 20", f).intents[0].args == {"tidal_volume_ml": 400.0, "rate": 20.0}  # type: ignore[union-attr]
    assert interpret("switch to pressure control 18 over peep", f).intents[0].args == {"mode": "PC", "inspiratory_pressure": 18.0}  # type: ignore[union-attr]
    assert interpret("what is the plateau", f).intents[0].tool == "ventilator_check"  # type: ignore[union-attr]
    text = ventilator_summary(f)
    assert text.startswith("Vent:") and "plateau" in text and "compliance" in text


def test_spontaneously_breathing_patient_has_no_ventilator_until_intubated() -> None:
    r, sim = _run(intubate=False)
    f = sim.frame()
    assert f.ventilator.intubated is False
    assert sim.gas.params.ventilation_scale == pytest.approx(1.0)
    assert sim.baseline_params.intrathoracic_pressure == pytest.approx(0.0)
    assert not [a for a in f.alarms if a.source == "ventilator"]
    assert "not intubated" in ventilator_summary(f).lower()
    paco2 = sim.gas.paco2
    sim.apply_command(SetVentilator(intubate=True))
    r.run(5)
    f2 = sim.frame()
    assert f2.ventilator.intubated is True and f2.ventilator.exhaled_tidal_volume_ml > 300
    assert sim.gas.paco2 == pytest.approx(paco2, abs=3)  # intubating at the reference settings is neutral
    sim.apply_command(SetVentilator(intubate=False))
    r.run(1)
    assert sim.frame().ventilator.intubated is False


def test_ecmo_scenarios_start_intubated_and_orders_parse_airway() -> None:
    _, sim = _run("ecpella_shock", 1.0, intubate=False)
    f = sim.frame()
    assert f.ventilator.intubated is True
    assert interpret("intubate the patient", f).intents[0].args == {"intubate": True}  # type: ignore[union-attr]
    assert interpret("extubate", f).intents[0].args == {"intubate": False}  # type: ignore[union-attr]
