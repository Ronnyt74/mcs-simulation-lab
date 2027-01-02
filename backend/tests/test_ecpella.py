"""VA-ECMO + microaxial pump (CLAUDE.md 3.A.2): adding / escalating a microaxial pump on top of VA-ECMO unloads
the LV (LVEDP and PCWP fall), restores pulmonary flow, increases total systemic
flow, and removes native pulsatility once the LV is fully unloaded."""

from __future__ import annotations

import pytest

from app.models.commands import SetImpella
from app.models.telemetry import Hemodynamics
from tests.helpers import settle, shock

P_LEVELS = (2, 4, 6, 8, 9)


@pytest.fixture(scope="module")
def ecpella() -> tuple[Hemodynamics, list[tuple[int, Hemodynamics, float]]]:
    sim = shock()
    sim.attach_ecmo("VA", rpm=3500)
    va_only = settle(sim, 20)
    imp = sim.attach_impella(p_level=0)
    steps = []
    for p in P_LEVELS:
        sim.apply_command(SetImpella(p_level=p))
        steps.append((p, settle(sim, 15), imp.flow_lpm))
    return va_only, steps


def test_impella_vent_lowers_lvedp_and_pcwp(ecpella) -> None:
    va_only, steps = ecpella
    _, at_p8, _ = steps[P_LEVELS.index(8)]
    assert at_p8.lvedp < va_only.lvedp - 7
    assert at_p8.pcwp < va_only.pcwp - 7
    assert at_p8.lvedv < va_only.lvedv


def test_higher_p_level_unloads_progressively(ecpella) -> None:
    _, steps = ecpella
    lvedp = [h.lvedp for _, h, _ in steps]
    pcwp = [h.pcwp for _, h, _ in steps]
    flows = [q for _, _, q in steps]
    assert all(b < a for a, b in zip(lvedp, lvedp[1:]))
    assert all(b < a for a, b in zip(pcwp, pcwp[1:]))
    assert all(b > a for a, b in zip(flows, flows[1:]))


def test_total_systemic_flow_increases(ecpella) -> None:
    va_only, steps = ecpella
    totals = [h.total_systemic_flow for _, h, _ in steps]
    assert totals[0] > va_only.total_systemic_flow
    assert all(b > a for a, b in zip(totals, totals[1:]))


def test_pulmonary_venous_drainage_restored(ecpella) -> None:
    """Unloading the left heart lets the RV eject more blood through the lungs."""
    va_only, steps = ecpella
    _, at_p9, _ = steps[-1]
    assert at_p9.rv_output > va_only.rv_output + 1.0


def test_complete_unloading_abolishes_native_pulsatility(ecpella) -> None:
    va_only, steps = ecpella
    _, at_p9, _ = steps[-1]
    assert at_p9.aortic_valve_closed
    assert at_p9.native_cardiac_output == 0
    assert at_p9.pulse_pressure < va_only.pulse_pressure
    assert at_p9.pulse_pressure < 5


def test_venting_plus_flow_reduction_relieves_lv_distension() -> None:
    """Typical bedside sequence: vent the LV, then wean ECMO flow. The LV ejects again."""
    sim = shock()
    sim.attach_ecmo("VA", rpm=4500)
    before = settle(sim, 20)
    sim.attach_impella(p_level=4)
    sim.ecmo.rpm = 2600  # wean the circuit to about 2 L/min
    after = settle(sim, 20)
    assert after.lvedp < before.lvedp - 10
    assert after.pcwp < before.pcwp - 10
    assert after.aortic_valve_open_ms > before.aortic_valve_open_ms
    assert not after.lv_stasis
