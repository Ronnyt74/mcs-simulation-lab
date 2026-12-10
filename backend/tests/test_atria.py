"""Atria: atrial kick, its loss in atrial fibrillation, AV dissociation and the CVP waveform (a, v, x, y)."""

from __future__ import annotations

import statistics
from dataclasses import replace

import pytest

from app.engine.circulation import LA, RA, SV, CirculationParams, atrial_activation
from app.engine.mcs_coupling import MCSSimulation
from app.engine.patients import PRESETS


def _sim(rhythm: str, hr: float, preset: str = "healthy_adult", seconds: float = 25.0) -> MCSSimulation:
    p = PRESETS[preset]()
    sim = MCSSimulation(replace(p.circulation, rhythm=rhythm, heart_rate=hr), p.respiratory)
    sim.circ.add_volume(p.extra_volume_ml)
    sim.run(seconds)
    sim.frame()
    return sim


def _mean_sv(sim: MCSSimulation, beats: int = 20) -> float:
    out = []
    for _ in range(beats):
        sim.run_beats(1)
        out.append(sim.hemodynamics.native_stroke_volume)
    return statistics.mean(out)


def test_atrial_kick_adds_stroke_volume_and_af_loses_it() -> None:
    sinus = _mean_sv(_sim("sinus", 75))
    af = _mean_sv(_sim("afib_rvr", 75))
    loss = 1 - af / sinus
    assert 0.08 < loss < 0.30  # atrial contribution to filling ~10-25 % in a normal heart


def test_atrial_contraction_precedes_the_qrs_in_sinus() -> None:
    period = 0.8
    assert atrial_activation(0.06, period) > 0.5  # 60 ms into atrial systole
    assert atrial_activation(0.25, period) == 0.0  # relaxed again
    sim = MCSSimulation()
    seen_active_before_qrs = seen_af_activation = False
    for _ in range(round(3.0 / sim.dt)):
        sim.step()
        c = sim.circ
        if c.period - 0.06 < c.t_in_beat < c.period - 0.03 and c.atrial_activation() > 0.5:
            seen_active_before_qrs = True  # end of diastole: atrial kick
        assert not (0.2 < c.t_in_beat < 0.3 and c.atrial_activation() > 0.0)  # relaxed in mid-systole
    assert seen_active_before_qrs
    af = MCSSimulation(CirculationParams(rhythm="afib_rvr"))
    for _ in range(round(3.0 / af.dt)):
        af.step()
        seen_af_activation |= af.circ.atrial_activation() > 0.0
    assert not seen_af_activation  # no organised atrial contraction in AF


def test_cvp_waveform_has_a_and_v_waves_in_sinus_and_no_a_wave_in_af() -> None:
    def waves(rhythm: str) -> tuple[float, float]:
        sim = _sim(rhythm, 75)
        ecg: list[float] = []
        cvp: list[float] = []
        for _ in range(4):  # 6 s of trace (a frame holds at most 2 s)
            sim.run(1.5)
            w = sim.frame().waveforms
            ecg += w.ecg
            cvp += w.cvp
        period_n = round(0.8 * w.sample_rate_hz)
        # Align on R waves: a wave = CVP peak in the 0.2 s before each R; v wave = peak 0.25-0.55 s after.
        r_idx = [i for i in range(1, len(ecg) - 1) if ecg[i] > 0.8 and ecg[i] >= ecg[i - 1] and ecg[i] > ecg[i + 1]]
        a, v = [], []
        for r in r_idx:
            if r >= 60 and r + 70 < len(cvp):
                q = r - 5  # the R peak is drawn ~40 ms after the ventricles start to contract
                base = min(cvp[q - 60 : q - 25])
                a.append(max(cvp[q - 25 : q + 3]) - base)
                v.append(max(cvp[q + 30 : q + 70]) - min(cvp[q : q + 40]))
        assert period_n > 0 and a and v
        return statistics.mean(a), statistics.mean(v)

    a_sinus, v_sinus = waves("sinus")
    a_af, v_af = waves("afib_rvr")
    assert a_sinus > 1.0  # visible a wave
    assert a_af < 0.5 * a_sinus  # absent a wave in AF
    assert v_sinus > 0.8 and v_af > 0.5  # v wave + y descent persist (AF: mean over irregular beats, 0.5-0.9 each)


def test_complete_heart_block_produces_cannon_a_waves() -> None:
    def peak_minus_mean(rhythm: str) -> float:
        sim = _sim(rhythm, 40)
        samples: list[float] = []
        for _ in range(4):
            sim.run(3)
            samples += sim.frame().waveforms.cvp
        return max(samples) - statistics.mean(samples)

    assert peak_minus_mean("complete_heart_block") > peak_minus_mean("sinus") + 1.5


def test_atria_conserve_volume_and_report_cvp_as_ra_pressure() -> None:
    sim = _sim("sinus", 80, seconds=5)
    total = sim.circ.total_volume
    sim.run(10)
    assert sim.circ.total_volume == pytest.approx(total, abs=1e-6)
    assert sim.circ.v[RA] > 0 and sim.circ.v[LA] > 0 and sim.circ.v[SV] > 0
    h = sim.hemodynamics
    assert 1.5 <= h.cvp <= 10 and 4 <= h.pcwp <= 14


def test_failing_ventricle_gets_less_from_the_atrium_than_the_normal_one() -> None:
    def kick(preset: str) -> float:
        return 1 - _mean_sv(_sim("afib_rvr", 90, preset)) / _mean_sv(_sim("sinus", 90, preset))

    assert kick("cardiogenic_shock") < kick("healthy_adult")
