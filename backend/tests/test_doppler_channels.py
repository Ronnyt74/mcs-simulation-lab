"""Waveform channels behind the Doppler echo (color flow, PW/CW, tissue Doppler).

The browser computes Doppler velocities from these live channels: valve flows / orifice area, and
regurgitant jets by the simplified Bernoulli equation on the model's own pressures (v = sqrt(dP/4)).
These tests check that the channels are streamed and carry the physiology the echo relies on.
"""

from __future__ import annotations

import math

from app.models.commands import SetPatient
from tests.helpers import healthy, settle, shock

NEW = ("la_pressure", "aortic_root_pressure", "mitral_regurgitant_flow", "pulmonary_vein_flow", "systemic_vein_flow", "vsd_flow", "lv_device_flow")


def bernoulli_mps(dp: float) -> float:
    return math.sqrt(max(0.0, dp) / 4)


def test_doppler_channels_are_streamed_sample_for_sample() -> None:
    sim = healthy(5)
    sim.run(1.0)
    w = sim.frame().waveforms
    n = len(w.ecg)
    assert n > 50
    for k in NEW:
        assert len(getattr(w, k)) == n, k


def test_competent_heart_has_no_mitral_regurgitation_and_forward_venous_flow() -> None:
    sim = healthy(10)
    sim.run(2.0)
    w = sim.frame().waveforms
    assert max(w.mitral_regurgitant_flow) == 0
    assert max(w.lv_device_flow) == 0
    # pulmonary venous S/D forward waves dominate the small atrial reversal
    assert sum(w.pulmonary_vein_flow) > 0
    assert max(w.pulmonary_vein_flow) > 3 * -min(w.pulmonary_vein_flow)


def test_mitral_regurgitation_jet_is_a_high_velocity_systolic_signal() -> None:
    sim = shock(10)
    sim.apply_command(SetPatient(structural_mr=1.0))
    settle(sim, 10)
    sim.run(2.0)
    w = sim.frame().waveforms
    assert max(w.mitral_regurgitant_flow) > 50
    # MR flows only while LV pressure exceeds LA pressure; the jet velocity is that gradient by Bernoulli
    peak = max(lv - la for lv, la, q in zip(w.lvp, w.la_pressure, w.mitral_regurgitant_flow) if q > 5)
    assert bernoulli_mps(peak) > 2.5


def test_aortic_root_pressure_exceeds_lv_in_diastole_so_ar_would_be_high_velocity() -> None:
    sim = healthy(10)
    sim.run(2.0)
    w = sim.frame().waveforms
    diastolic = [ao - lv for ao, lv, q in zip(w.aortic_root_pressure, w.lvp, w.aortic_flow) if q <= 0]
    assert max(diastolic) > 60  # a regurgitant orifice would show a ~4 m/s AR jet


def test_microaxial_pump_flow_is_streamed_for_the_lvot_doppler() -> None:
    sim = shock(10)
    sim.attach_impella(p_level=6)
    settle(sim, 10)
    sim.run(2.0)
    w = sim.frame().waveforms
    assert min(w.lv_device_flow) > 10  # continuous
    assert sum(w.lv_device_flow) / len(w.lv_device_flow) * 0.06 > 1.5  # mean > 1.5 L/min


def test_pulmonary_hypertension_raises_the_tr_gradient() -> None:
    a = healthy(10)
    a.run(2.0)
    wa = a.frame().waveforms
    b = shock(10)
    b.run(2.0)
    wb = b.frame().waveforms
    ga = max(rv - ra for rv, ra in zip(wa.rv_pressure, wa.cvp))
    gb = max(rv - ra for rv, ra in zip(wb.rv_pressure, wb.cvp))
    assert gb > ga + 10
