"""VV-ECMO (CLAUDE.md 3.B): oxygenation governed by ECMO flow vs native cardiac output,
PaCO2 inversely related to sweep, recirculation, membrane failure."""

from __future__ import annotations

import pytest

from app.engine.mcs_coupling import MCSSimulation
from app.engine.patients import severe_ards
from app.models.commands import InjectFault, SetECMO
from tests.helpers import alarm_codes, build, hemo


def _ards_on_vv(rpm: float = 3000, sweep: float = 4.0) -> MCSSimulation:
    sim = build(severe_ards(), warmup_s=5)
    sim.attach_ecmo("VV", rpm=rpm, sweep_lpm=sweep)
    sim.run(25)
    return sim


def test_vv_ecmo_is_hemodynamically_neutral() -> None:
    sim = build(severe_ards(), warmup_s=15)
    before = hemo(sim)
    sim.attach_ecmo("VV", rpm=3000)
    sim.run(15)
    after = hemo(sim)
    assert after.mean_arterial_pressure == pytest.approx(before.mean_arterial_pressure, abs=1.0)
    assert after.native_cardiac_output == pytest.approx(before.native_cardiac_output, rel=0.02)


def test_sao2_rises_with_ecmo_to_native_flow_ratio() -> None:
    sats, ratios = [], []
    sim = build(severe_ards(), warmup_s=5)
    ecmo = sim.attach_ecmo("VV", rpm=0)
    for rpm in (2000, 2500, 3000):
        sim.apply_command(SetECMO(rpm=rpm))
        sim.run(20)
        sats.append(sim.gas.spo2_upper)
        ratios.append(ecmo.flow_lpm / hemo(sim).native_cardiac_output)
    assert ratios == sorted(ratios)
    assert sats == sorted(sats)
    assert sats[0] < 0.85 and sats[-1] > 0.95


def test_paco2_inversely_proportional_to_sweep() -> None:
    sim = _ards_on_vv(sweep=1.0)
    values = {}
    for sweep in (1.0, 2.0, 4.0, 8.0):
        sim.apply_command(SetECMO(sweep_lpm=sweep))
        sim.run(60)
        values[sweep] = sim.gas.paco2
    assert values[1.0] > values[2.0] > values[4.0] > values[8.0]
    # Doubling sweep roughly halves PaCO2 when the lungs contribute little.
    assert values[1.0] / values[2.0] == pytest.approx(2.0, rel=0.25)
    assert values[4.0] / values[8.0] == pytest.approx(2.0, rel=0.25)


def test_excess_rpm_relative_to_venous_return_causes_recirculation() -> None:
    sim = _ards_on_vv(rpm=3500)
    pre_ok, sat_ok = sim.oxygenation().pre_oxygenator_saturation, sim.gas.spo2_upper
    sim.apply_command(SetECMO(rpm=4200))
    sim.run(25)
    assert sim.ecmo.recirculation > 0.3
    assert sim.oxygenation().pre_oxygenator_saturation > pre_ok
    assert sim.gas.spo2_upper < sat_ok


def test_malpositioned_cannulae_cause_recirculation() -> None:
    sim = _ards_on_vv()
    pre_ok, sat_ok = sim.oxygenation().pre_oxygenator_saturation, sim.gas.spo2_upper
    sim.apply_command(InjectFault(fault="vv_cannula_malposition"))
    sim.run(25)
    assert sim.oxygenation().pre_oxygenator_saturation > pre_ok + 0.02
    assert sim.gas.spo2_upper < sat_ok - 0.05


def test_membrane_failure_raises_delta_p_and_degrades_gas_transfer() -> None:
    sim = _ards_on_vv()
    ecmo = sim.ecmo
    assert ecmo.transmembrane_pressure < 50
    post_ok, sat_ok, co2_ok = sim.gas.post_oxy_po2, sim.gas.spo2_upper, sim.gas.paco2
    sim.apply_command(InjectFault(fault="ecmo_membrane_clot", severity=1.0))
    sim.run(40)
    assert ecmo.mean_pre - ecmo.mean_post > 50
    assert ecmo.oxygenator_efficiency < 0.5
    assert sim.gas.post_oxy_po2 < post_ok - 100
    assert sim.gas.spo2_upper < sat_ok - 0.1
    assert sim.gas.paco2 > co2_ok + 20
    assert "ecmo.high_delta_p" in alarm_codes(sim)
