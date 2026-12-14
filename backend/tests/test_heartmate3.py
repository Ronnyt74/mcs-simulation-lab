"""Durable LVAD (CLAUDE.md 3.E): parameters in typical ranges, low-flow / suction physiology,
outflow graft obstruction and pump thrombosis."""

from __future__ import annotations

import pytest

from app.engine.mcs_coupling import MCSSimulation
from app.models.commands import GiveVolume, InjectFault, SetHeartMate3
from tests.helpers import advanced_hf, alarm_codes, hemo


def _on_hm3(speed: float = 5400) -> MCSSimulation:
    sim = advanced_hf()
    sim.attach_heartmate3(speed)
    sim.run(20)
    return sim


@pytest.fixture(scope="module")
def baseline() -> MCSSimulation:
    return _on_hm3()


def test_parameters_in_typical_ranges(baseline) -> None:
    hm = baseline.hm3
    assert 4800 <= hm.speed_set <= 6200
    assert 4.0 <= hm.flow_lpm <= 7.0
    assert 2.0 <= hm.pulsatility_index <= 6.0
    assert 3.5 <= hm.mean_power <= 6.5
    assert not {c for c in alarm_codes(baseline) if c.startswith("hm3.")}
    assert 65 <= hemo(baseline).mean_arterial_pressure <= 100


def test_higher_speed_more_flow_more_unloading() -> None:
    slow, fast = _on_hm3(5000), _on_hm3(6000)
    assert fast.hm3.flow_lpm > slow.hm3.flow_lpm
    assert fast.hm3.mean_power > slow.hm3.mean_power
    assert hemo(fast).lvedp < hemo(slow).lvedp


def test_artificial_pulse_speed_modulation(baseline) -> None:
    hm = baseline.hm3
    t0 = 100.0
    speeds = {hm._commanded_speed(t0 + dt) for dt in (0.05, 0.25, 1.0)}
    assert speeds == {hm.speed_set - 2000, hm.speed_set + 2000, hm.speed_set}


def test_low_preload_drops_flow_and_pi_with_suction_speed_drop(baseline) -> None:
    sim = _on_hm3()
    flow0, pi0 = sim.hm3.flow_lpm, sim.hm3.pulsatility_index
    sim.apply_command(GiveVolume(ml=-600))
    min_speed = sim.hm3.speed_set
    seen: set[str] = set()
    for _ in range(40):
        sim.run(0.5)
        min_speed = min(min_speed, sim.hm3.speed if sim.hm3.in_suction_response else min_speed)
        seen |= alarm_codes(sim)  # recurrent suction events: the alarm comes and goes
    assert sim.hm3.flow_lpm < flow0 - 0.5
    assert sim.hm3.pulsatility_index < pi0
    assert sim.hm3.suction_events >= 1
    assert min_speed == sim.hm3.low_speed_limit < sim.hm3.speed_set
    assert "hm3.suction" in seen


def test_severe_low_flow_alarm() -> None:
    sim = _on_hm3()
    sim.apply_command(InjectFault(fault="hm3_outflow_twist", severity=1.0))
    sim.run(20)
    assert sim.hm3.flow_lpm < 2.5
    assert "hm3.low_flow" in alarm_codes(sim)


def test_outflow_graft_twist_progressively_drops_flow_and_pi() -> None:
    sim = _on_hm3()
    flows, pis = [sim.hm3.flow_lpm], [sim.hm3.pulsatility_index]
    for sev in (0.3, 0.6, 1.0):
        sim.apply_command(InjectFault(fault="hm3_outflow_twist", severity=sev))
        sim.run(15)
        flows.append(sim.hm3.flow_lpm)
        pis.append(sim.hm3.pulsatility_index)
    assert all(b < a for a, b in zip(flows, flows[1:]))
    assert all(b < a for a, b in zip(pis, pis[1:]))


def test_pump_thrombosis_drops_flow_and_pi_with_high_erratic_power() -> None:
    sim = _on_hm3()
    flow0, pi0, power0 = sim.hm3.flow_lpm, sim.hm3.pulsatility_index, sim.hm3.mean_power
    sim.apply_command(InjectFault(fault="hm3_thrombosis", severity=0.8))
    powers = []
    for _ in range(20):
        sim.run(1.0)
        powers.append(sim.hm3.mean_power)
    assert sim.hm3.flow_lpm < flow0 - 1.0
    assert sim.hm3.pulsatility_index < pi0
    assert min(powers[5:]) > power0 + 1.0
    assert max(powers[5:]) - min(powers[5:]) > 0.3  # erratic
    assert "hm3.high_power" in alarm_codes(sim)


def test_speed_change_command(baseline) -> None:
    sim = _on_hm3()
    sim.apply_command(SetHeartMate3(speed_rpm=5800))
    assert sim.hm3.speed_set == 5800
    assert sim.hm3.low_speed_limit == 5400


def test_artificial_pulse_can_be_disabled() -> None:
    sim = _on_hm3()
    sim.apply_command(SetHeartMate3(artificial_pulse=False))
    speeds = []
    for _ in range(int(3.0 / sim.dt)):
        sim.step()
        speeds.append(sim.hm3.speed)
    assert max(speeds) == min(speeds) == sim.hm3.speed_set


def test_low_speed_limit_above_set_speed_is_rejected_without_change() -> None:
    sim = _on_hm3()
    with pytest.raises(ValueError):
        sim.apply_command(SetHeartMate3(speed_rpm=5000, low_speed_limit_rpm=5200))
    assert sim.hm3.speed_set == 5400 and sim.hm3.low_speed_limit == 5000
    sim.apply_command(SetHeartMate3(low_speed_limit_rpm=5100))
    assert sim.hm3.speed_set == 5400 and sim.hm3.low_speed_limit == 5100
