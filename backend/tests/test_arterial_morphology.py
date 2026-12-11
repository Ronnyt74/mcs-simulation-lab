"""Per-case arterial-line morphology: seeded, patient-driven, MAP-preserving, device-aware."""

from __future__ import annotations

import pytest

from app.engine.arterial_waveform import NEUTRAL, ArterialMorphology, morphology_for_patient
from app.engine.mcs_coupling import MCSSimulation
from app.scenarios.loader import build_simulation, load_scenario


def _run(profile: ArterialMorphology, seconds: float = 6.0, **attach: object) -> MCSSimulation:
    sim = MCSSimulation()
    if attach.get("ecmo_rpm"):
        sim.attach_ecmo("VA", rpm=attach["ecmo_rpm"])  # type: ignore[arg-type]
    sim.set_arterial_morphology(profile)
    sim.run(seconds)
    return sim


def test_profile_is_deterministic_per_case_and_differs_between_cases() -> None:
    a1 = morphology_for_patient("case_a", age_years=60)
    a2 = morphology_for_patient("case_a", age_years=60)
    b = morphology_for_patient("case_b", age_years=60)
    assert a1 == a2
    assert a1 != b


def test_older_patient_has_earlier_stronger_reflection() -> None:
    young = [morphology_for_patient(f"c{i}", age_years=28) for i in range(20)]
    old = [morphology_for_patient(f"c{i}", age_years=82) for i in range(20)]
    assert sum(p.reflection_gain for p in old) > 2 * sum(p.reflection_gain for p in young)
    assert max(p.reflection_delay_s for p in old) < min(p.reflection_delay_s for p in young)


def test_vasoplegia_weakens_reflection() -> None:
    normal = morphology_for_patient("x", age_years=70, svr=0.95)
    vasoplegic = morphology_for_patient("x", age_years=70, svr=0.5)
    assert vasoplegic.reflection_gain < 0.6 * normal.reflection_gain
    assert "vasoplegic" in vasoplegic.label


def test_aortic_stenosis_slows_upstroke_and_regurgitation_is_bisferiens() -> None:
    assert morphology_for_patient("x", aortic_stenosis=True).upstroke_tau_s >= 0.035
    ar = morphology_for_patient("x", aortic_regurgitation=True)
    assert ar.reflection_gain >= 0.32 and ar.reflection_delay_s <= 0.11


def test_neutral_profile_leaves_trace_unchanged() -> None:
    plain = MCSSimulation()
    plain.run(4.0)
    shaped = _run(NEUTRAL, 4.0)
    assert list(plain._wave["abp"]) == list(shaped._wave["abp"])


def test_stiff_vessels_widen_pulse_pressure_without_changing_map() -> None:
    base = _run(NEUTRAL)
    stiff = _run(morphology_for_patient("stiff", age_years=85, damping="optimal"))
    v0, v1 = base.vitals(), stiff.vitals()
    assert v0 and v1
    assert (v1.systolic_bp - v1.diastolic_bp) > (v0.systolic_bp - v0.diastolic_bp) + 4
    assert abs(v1.mean_arterial_pressure - v0.mean_arterial_pressure) <= 1
    # displayed trace mean still matches the modelled MAP
    trace = list(stiff._wave["abp"])[-int(2 * stiff.waveform_rate_hz):]
    assert abs(sum(trace) / len(trace) - v1.mean_arterial_pressure) < 3


def test_underdamped_line_over_reads_systolic_and_overdamped_under_reads() -> None:
    p = morphology_for_patient("damp", age_years=50, damping="optimal")
    sbp = {}
    for kind in ("optimal", "underdamped", "overdamped"):
        prof = morphology_for_patient("damp", age_years=50, damping=kind)  # type: ignore[arg-type]
        assert prof.damping == kind
        sim = _run(prof)
        v = sim.vitals()
        assert v
        sbp[kind] = v.systolic_bp
        assert abs(v.mean_arterial_pressure - _run(p).vitals().mean_arterial_pressure) <= 1  # type: ignore[union-attr]
    assert sbp["underdamped"] > sbp["optimal"] > sbp["overdamped"]


def test_full_va_ecmo_stays_flat() -> None:
    """No ejection on full VA-ECMO: the shaped line keeps the narrow pulse pressure."""
    base = _run(NEUTRAL, 15.0, ecmo_rpm=4500)
    stiff = _run(morphology_for_patient("ecmo", age_years=80, damping="underdamped"), 15.0, ecmo_rpm=4500)
    v0, v1 = base.vitals(), stiff.vitals()
    assert v0 and v1
    pp0, pp1 = v0.systolic_bp - v0.diastolic_bp, v1.systolic_bp - v1.diastolic_bp
    assert pp1 <= max(pp0 * 1.4, pp0 + 3)


@pytest.mark.morphology
def test_cases_get_their_own_line() -> None:
    profiles = {sid: build_simulation(load_scenario(sid), warm_up=False).sim.arterial_morphology
                for sid in ("healthy_baseline", "iabp_timing", "preset_harlequin")}
    assert len({p.reflection_gain for p in profiles.values()}) == 3
    assert "stiff vessels" in profiles["iabp_timing"].label  # 70-year-old
    again = build_simulation(load_scenario("iabp_timing"), warm_up=False).sim.arterial_morphology
    assert again == profiles["iabp_timing"]


def test_morphology_off_in_tests_by_default() -> None:
    sim = build_simulation(load_scenario("iabp_timing"), warm_up=False).sim
    assert sim.arterial_morphology == NEUTRAL
