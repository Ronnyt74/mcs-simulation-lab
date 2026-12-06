"""30 Hz runner determinism, the ecpella_shock starter scenario, and bedside command effects."""

from __future__ import annotations

import pytest

from app.engine.sim_runner import TICK_S, SimRunner
from app.models.commands import (
    AdministerBolus,
    InsertImpella,
    SetECMO,
    SetImpella,
    SetImpellaPurge,
    SetInfusion,
)
from app.models.telemetry import SimTick


def _runner() -> SimRunner:
    return SimRunner("test", "ecpella_shock")


def _advance(r: SimRunner, seconds: float) -> SimTick:
    tick = None
    for _ in range(round(seconds / TICK_S)):
        tick = r.tick()
    assert tick is not None
    return tick


def _with_control(seconds: float, *commands) -> tuple[SimTick, SimTick]:
    """Run treated and untreated copies of the scenario side by side (scenario events included)."""
    treated, control = _runner(), _runner()
    for c in commands:
        treated.apply(c)
    return _advance(treated, seconds), _advance(control, seconds)


# ------------------------------------------------------------------ scenario
def test_ecpella_shock_starting_state_matches_brief() -> None:
    f = _runner().tick().frame
    v, ecmo = f.vitals, f.ecmo
    assert v is not None and ecmo is not None
    assert v.mean_arterial_pressure == pytest.approx(52, abs=3)
    assert v.pcwp == pytest.approx(28, abs=3)
    assert v.lvef_percent == pytest.approx(15, abs=3)
    assert ecmo.rpm == 3800
    assert ecmo.flow_lpm == pytest.approx(4.2, abs=0.2)
    assert ecmo.mode == "VA"


def test_ecpella_shock_lv_distension_worsens_without_intervention() -> None:
    r = _runner()
    start = r.tick().frame
    end = _advance(r, 200).frame
    assert end.vitals.pcwp > start.vitals.pcwp + 3
    assert end.hemodynamics.pulse_pressure < start.hemodynamics.pulse_pressure - 4
    assert end.vitals.lvef_percent < start.vitals.lvef_percent


# ------------------------------------------------------------------ tick content
def test_tick_carries_waveforms_vitals_and_console_readouts() -> None:
    r = _runner()
    r.apply(InsertImpella(p_level=2))
    _advance(r, 2)
    t = r.tick()
    assert t.tick == r.tick_index
    assert r.scenario_runner.elapsed == pytest.approx(r.tick_index * TICK_S, abs=0.001)
    w = t.frame.waveforms
    for series in (w.ecg, w.abp, w.pap, w.cvp, w.impella_placement_signal, w.impella_motor_current):
        assert series is not None and 3 <= len(series) <= 5  # 125 Hz samples per 1/30 s tick
    e, i = t.frame.ecmo, t.frame.impella
    assert e.p_ven < 0 < e.p_art and e.sweep_lpm == 3.5 and e.fio2 == 1.0
    assert i.p_level == 2 and i.purge_pressure_mmhg > 0 and i.purge_flow_ml_hr > 0
    assert i.flow_min_lpm <= i.flow_lpm <= i.flow_max_lpm
    o = t.frame.oxygenation
    assert o.pre_oxygenator_saturation < o.post_oxygenator_saturation
    SimTick.model_validate_json(t.model_dump_json())


def test_synthetic_ecg_has_one_qrs_per_beat() -> None:
    r = _runner()
    samples: list[float] = []
    for _ in range(round(6 / TICK_S)):
        samples.extend(r.tick().frame.waveforms.ecg)
    peaks = sum(1 for a, b, c in zip(samples, samples[1:], samples[2:]) if b > 0.6 and b >= a and b > c)
    beats = 6 * r.sim.hemodynamics.heart_rate / 60
    assert abs(peaks - beats) <= 1


# ------------------------------------------------------------------ determinism
def test_ticks_are_deterministic_and_replayable() -> None:
    live = _runner()
    script = {10: SetECMO(rpm=3400), 40: InsertImpella(p_level=4), 70: SetInfusion(drug="norepinephrine", rate_mcg_kg_min=0.1)}
    for i in range(120):
        if i in script:
            live.apply(script[i])
        last_live = live.tick()
    replayed = SimRunner.replay("test", "ecpella_shock", live.command_log, 120)
    assert replayed.sim.circ.v == live.sim.circ.v
    assert replayed.sim.frame().model_dump(exclude={"waveforms"}) == live.sim.frame().model_dump(exclude={"waveforms"})
    assert last_live.tick == replayed.tick_index == 120
    assert [c.tick for c in live.command_log] == [10, 40, 70]


# ------------------------------------------------------------------ controls
def test_ecmo_rpm_sweep_fio2_controls() -> None:
    r = _runner()
    q0 = _advance(r, 1).frame.ecmo.flow_lpm
    r.apply(SetECMO(rpm=3000, sweep_lpm=5.0, fio2=0.6))
    f = _advance(r, 5).frame
    assert f.ecmo.rpm == 3000 and f.ecmo.sweep_lpm == 5.0 and f.ecmo.fio2 == 0.6
    assert f.ecmo.flow_lpm < q0 - 0.5


def test_emergency_clamp_stops_ecmo_flow_and_unclamp_restores_it() -> None:
    r = _runner()
    q0 = _advance(r, 1).frame.ecmo.flow_lpm
    r.apply(SetECMO(clamped=True))
    f = _advance(r, 3).frame
    assert f.ecmo.clamped and f.ecmo.flow_lpm == 0
    r.apply(SetECMO(clamped=False))
    assert _advance(r, 3).frame.ecmo.flow_lpm == pytest.approx(q0, abs=0.3)


def test_insert_impella_vents_the_distended_lv() -> None:
    treated, control = _with_control(20, InsertImpella(model="CP", p_level=8))
    assert treated.frame.impella.p_level == 8
    assert treated.frame.vitals.pcwp <= control.frame.vitals.pcwp - 4
    r = _runner()
    r.apply(InsertImpella())
    with pytest.raises(ValueError):
        r.apply(InsertImpella())


def test_impella_reposition_and_purge_management() -> None:
    r = _runner()
    r.apply(InsertImpella(p_level=4))
    r.apply(SetImpella(position="too_deep"))
    f = _advance(r, 3).frame
    assert f.impella.position == "too_deep"
    assert any(a.code == "impella.position" for a in f.alarms)
    r.apply(SetImpella(position="correct"))
    # partial occlusion -> flush clears it
    r.apply(SetImpellaPurge(purge_resistance=10))
    assert _advance(r, 2).frame.impella.purge_pressure_mmhg > 1100
    r.apply(SetImpellaPurge(action="flush"))
    assert _advance(r, 2).frame.impella.purge_pressure_mmhg < 1100
    # complete block -> flush fails, cassette replacement fixes it
    r.apply(SetImpellaPurge(purge_resistance=50))
    with pytest.raises(ValueError, match="replace"):
        r.apply(SetImpellaPurge(action="flush"))
    r.apply(SetImpellaPurge(action="replace_cassette"))
    assert _advance(r, 2).frame.impella.purge_pressure_mmhg < 1100
    # lower dextrose concentration lowers purge pressure
    p20 = r.sim.impella.purge_pressure
    r.apply(SetImpellaPurge(dextrose_percent=5))
    f = _advance(r, 2).frame
    assert f.impella.purge_dextrose_percent == 5
    assert f.impella.purge_pressure_mmhg < p20


def test_crystalloid_bolus_raises_filling_pressures_then_partly_redistributes() -> None:
    r = _runner()
    v0 = r.sim.circ.total_volume
    cvp0 = _advance(r, 1).frame.hemodynamics.cvp
    r.apply(AdministerBolus(fluid="crystalloid", ml=500))
    assert r.sim.circ.total_volume == pytest.approx(v0 + 500, abs=1)
    assert _advance(r, 10).frame.hemodynamics.cvp > cvp0 + 1
    _advance(r, 600)
    retained = r.sim.circ.total_volume - v0
    assert 150 < retained < 450  # most crystalloid leaves the vessels over ~10-20 min


def test_norepinephrine_raises_map_and_svr_with_gradual_onset() -> None:
    r = _runner()
    base = r.tick().frame.vitals
    r.apply(SetInfusion(drug="norepinephrine", rate_mcg_kg_min=0.15))
    early = _advance(r, 5).frame.vitals
    later = _advance(r, 40).frame.vitals
    assert early.mean_arterial_pressure < later.mean_arterial_pressure  # onset over ~1 min
    assert later.mean_arterial_pressure > base.mean_arterial_pressure + 10
    assert r.sim.circ.params.svr > r.sim.baseline_params.svr * 1.3
    assert later.pcwp >= base.pcwp  # more afterload on the unvented LV
    assert r.tick().frame.infusions == {"norepinephrine": 0.15}


def test_dobutamine_raises_contractility_ef_and_heart_rate() -> None:
    treated, control = _with_control(120, SetInfusion(drug="dobutamine", rate_mcg_kg_min=7.5))
    t, c = treated.frame.vitals, control.frame.vitals
    assert t.lvef_percent > c.lvef_percent + 5
    assert t.heart_rate > c.heart_rate + 5
    assert t.cardiac_output_lpm > c.cardiac_output_lpm
    assert treated.frame.hemodynamics.pulse_pressure > control.frame.hemodynamics.pulse_pressure


def test_stopping_an_infusion_returns_towards_baseline() -> None:
    r = _runner()
    hr0 = r.tick().frame.vitals.heart_rate
    r.apply(SetInfusion(drug="dobutamine", rate_mcg_kg_min=10))
    assert _advance(r, 40).frame.vitals.heart_rate > hr0 + 5
    r.apply(SetInfusion(drug="dobutamine", rate_mcg_kg_min=0))
    assert _advance(r, 300).frame.vitals.heart_rate == pytest.approx(hr0, abs=2)
    assert r.tick().frame.infusions == {}


def test_infusion_dose_limits_enforced() -> None:
    with pytest.raises(ValueError):
        _runner().apply(SetInfusion(drug="norepinephrine", rate_mcg_kg_min=5))
