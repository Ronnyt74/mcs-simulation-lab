"""VA-ECMO (CLAUDE.md 3.A.1): retrograde flow raises MAP and LV afterload; without
venting the failing LV distends (LVEDP/PCWP up), pulse pressure narrows and the
aortic valve opens less until it stays shut (stasis / TEE smoke). Plus circuit
behaviour (H-Q curve, drainage pressure, Harlequin syndrome in 3.A.3)."""

from __future__ import annotations

import pytest

from app.engine.mcs_coupling import MCSSimulation
from app.models.commands import GiveVolume, SetECMO, SetPatient
from app.models.telemetry import Hemodynamics
from tests.helpers import alarm_codes, build, hemo, settle, shock
from app.engine.patients import cardiogenic_shock

RPM_STEPS = (0, 2500, 3000, 3500, 4000, 4500)


@pytest.fixture(scope="module")
def flow_escalation() -> list[tuple[float, Hemodynamics, float]]:
    """Cardiogenic shock patient, VA-ECMO RPM escalated stepwise (rpm, hemodynamics, ECMO L/min)."""
    sim = shock()
    ecmo = sim.attach_ecmo("VA", rpm=0)
    ecmo.clamped = True
    out = []
    for rpm in RPM_STEPS:
        sim.apply_command(SetECMO(rpm=rpm, clamped=rpm == 0))
        h = settle(sim, 15)
        out.append((rpm, h, ecmo.flow_lpm))
    return out


def _series(data: list[tuple[float, Hemodynamics, float]], attr: str) -> list[float]:
    return [getattr(h, attr) for _, h, _ in data]


def test_ecmo_flow_increases_with_rpm(flow_escalation) -> None:
    flows = [q for _, _, q in flow_escalation]
    assert flows == sorted(flows)
    assert flows[3] == pytest.approx(3.8, abs=0.7)  # ~3.5-4.5 L/min at 3500 rpm


def test_increasing_ecmo_flow_raises_map(flow_escalation) -> None:
    maps = _series(flow_escalation, "mean_arterial_pressure")
    assert all(b > a for a, b in zip(maps, maps[1:]))
    assert maps[-1] - maps[0] > 20


def test_unvented_lv_distends_lvedp_and_pcwp_rise(flow_escalation) -> None:
    lvedp = _series(flow_escalation, "lvedp")
    pcwp = _series(flow_escalation, "pcwp")
    edv = _series(flow_escalation, "lvedv")
    assert all(b > a for a, b in zip(lvedp, lvedp[1:]))
    assert all(b > a for a, b in zip(pcwp, pcwp[1:]))
    assert lvedp[-1] - lvedp[0] > 10
    assert edv[-1] > edv[0]


def test_pulse_pressure_narrows_below_15_then_10(flow_escalation) -> None:
    pp = _series(flow_escalation, "pulse_pressure")
    assert all(b < a for a, b in zip(pp, pp[1:]))
    assert pp[0] > 15
    assert pp[RPM_STEPS.index(3500)] < 15
    assert pp[-1] < 10


def test_aortic_valve_opening_shortens_with_flow(flow_escalation) -> None:
    av = _series(flow_escalation, "aortic_valve_open_ms")
    assert all(b < a for a, b in zip(av, av[1:]))
    native_co = _series(flow_escalation, "native_cardiac_output")
    assert native_co[-1] < 0.3 * native_co[0]


def test_aortic_valve_closes_with_stasis_when_lv_cannot_eject() -> None:
    sim = shock()
    sim.apply_command(SetPatient(lv_contractility=0.2))  # profound LV failure (e.g. post-arrest)
    sim.attach_ecmo("VA", rpm=4000)
    h = settle(sim, 20)
    assert h.aortic_valve_closed
    assert h.aortic_valve_open_ms == 0
    assert h.lv_stasis  # TEE: spontaneous echo contrast / smoke
    assert h.pulse_pressure < 5
    assert "patient.av_closed" in alarm_codes(sim)


def test_circuit_pressures_have_correct_signs() -> None:
    sim = shock()
    ecmo = sim.attach_ecmo("VA", rpm=3500)
    settle(sim, 10)
    assert ecmo.mean_inlet < 0  # negative drainage pressure
    assert ecmo.mean_pre > ecmo.mean_post > hemo(sim).mean_arterial_pressure
    assert 5 < ecmo.transmembrane_pressure < 50


def test_flow_falls_when_afterload_rises_at_fixed_rpm() -> None:
    sim = shock()
    ecmo = sim.attach_ecmo("VA", rpm=3500)
    settle(sim, 10)
    q_before = ecmo.flow_lpm
    sim.apply_command(SetPatient(svr=1.5))
    settle(sim, 15)
    assert ecmo.flow_lpm < q_before - 0.2  # centrifugal pumps are afterload-sensitive


def test_retrograde_flow_when_rpm_too_low_for_arterial_pressure() -> None:
    sim = build(cardiogenic_shock(), warmup_s=5)
    ecmo = sim.attach_ecmo("VA", rpm=1000)
    settle(sim, 5)
    assert ecmo.flow_lpm < 0
    assert "ecmo.retrograde_flow" in alarm_codes(sim)


def test_hypovolaemia_limits_drainage_and_causes_chatter() -> None:
    sim = shock()
    ecmo = sim.attach_ecmo("VA", rpm=4000)
    settle(sim, 10)
    q_before = ecmo.flow_lpm
    sim.apply_command(GiveVolume(ml=-1500))
    settle(sim, 15)
    assert ecmo.flow_lpm < q_before - 0.5
    assert "ecmo.low_venous_pressure" in alarm_codes(sim)


# ------------------------------------------------------------- Harlequin
def _harlequin_patient(lv_ees: float) -> MCSSimulation:
    sim = shock()
    sim.apply_command(SetPatient(lv_contractility=lv_ees, shunt_fraction=0.75, ventilator_fio2=1.0, alveolar_ventilation_lpm=2.0))
    sim.attach_ecmo("VA", rpm=3500, sweep_lpm=4.0)
    sim.run(25)
    return sim


def test_harlequin_upper_body_desaturates_when_lv_recovers_with_bad_lungs() -> None:
    stunned = _harlequin_patient(0.2)
    recovered = _harlequin_patient(1.0)
    # Stunned LV: aortic root perfused by oxygenated ECMO blood.
    assert stunned.gas.spo2_upper > 0.97
    # Recovered LV ejects deoxygenated blood from injured lungs into the arch.
    assert recovered.gas.spo2_upper < 0.88
    assert recovered.gas.spo2_lower - recovered.gas.spo2_upper > 0.08
    assert recovered.gas.po2_upper < recovered.gas.po2_lower - 15
    assert "patient.spo2_low" in alarm_codes(recovered)


def test_no_harlequin_when_lungs_are_healthy() -> None:
    sim = shock()
    sim.apply_command(SetPatient(lv_contractility=1.0))
    sim.attach_ecmo("VA", rpm=3500)
    sim.run(25)
    assert sim.gas.spo2_upper > 0.94
    assert abs(sim.gas.spo2_lower - sim.gas.spo2_upper) < 0.05
