"""CO / CI / SVR profile: engine-derived, conserves flow, labels native vs total flow on MCS,
and flags thermodilution where it is not valid."""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.ai.orders import interpret
from app.ai.rubrics import _shock_profiled, hemodynamic_rubric
from app.ai.tools import co_study_summary
from app.engine.hemodynamic_profile import DYN, compute_profile, shock_phenotype
from app.engine.sim_runner import SimRunner
from app.models.commands import OrderLabPanel, SetInfusion, SetPatient

from .helpers import healthy, settle


def _runner(scenario: str, seconds: float = 30.0) -> SimRunner:
    r = SimRunner(f"profile-{scenario}", scenario)
    for _ in range(int(30 * seconds)):
        r.tick()
    return r


def _profile(sim):  # noqa: ANN001, ANN202
    p = compute_profile(sim)
    assert p is not None
    return p


def test_healthy_profile_in_normal_range_and_matches_svr_parameter() -> None:
    sim = healthy()
    p = _profile(sim)
    h = sim.hemodynamics
    assert 2.5 <= p.cardiac_index <= 4.2
    assert p.flow_basis == "native" and p.device_flow_lpm == 0.0
    assert p.svr == pytest.approx(DYN * (h.mean_arterial_pressure - h.cvp) / h.total_systemic_flow, rel=0.01)
    # Derived SVR recovers the engine's vascular resistance (1 mmHg*s/mL = 1333 dyn*s*cm-5) within the bronchial shunt + variability.
    assert p.svr == pytest.approx(sim.circ.params.svr * 1333.0, rel=0.08)
    assert p.cardiac_index == pytest.approx(p.total_flow_lpm / p.bsa_m2, abs=0.01)
    assert p.svri == pytest.approx(p.svr * p.bsa_m2, rel=0.01)
    assert p.thermodilution == "reliable"
    v = sim.vitals()
    assert v is not None and v.cardiac_index == pytest.approx(p.cardiac_index, abs=0.06) and abs(v.svr - p.svr) <= 3


def test_vasoconstriction_raises_svr_and_lowers_co() -> None:
    sim = healthy()
    before = _profile(sim)
    sim.apply_command(SetPatient(svr=sim.circ.params.svr * 1.8))
    settle(sim, 20.0)
    after = _profile(sim)
    assert after.svr > before.svr * 1.5
    assert after.total_flow_lpm < before.total_flow_lpm  # more afterload, same contractility -> less flow


def test_norepinephrine_raises_svr() -> None:
    sim = healthy()
    before = _profile(sim)
    sim.apply_command(SetInfusion(drug="norepinephrine", rate=0.3))
    settle(sim, 40.0)
    assert _profile(sim).svr > before.svr * 1.1


def test_va_ecmo_total_flow_includes_pump_and_svr_uses_it() -> None:
    r = _runner("cs_va_ecmo_lv_distension")
    sim = r.sim
    p = _profile(sim)
    h = sim.hemodynamics
    assert p.flow_basis == "native_plus_devices"
    assert p.flow_sources["va_ecmo"] > 2.0
    assert p.total_flow_lpm == pytest.approx(p.native_co_lpm + p.device_flow_lpm, rel=0.08)
    assert p.native_co_lpm < p.total_flow_lpm * 0.5
    assert p.svr == pytest.approx(DYN * (h.mean_arterial_pressure - h.cvp) / p.total_flow_lpm, rel=0.02)
    assert p.thermodilution == "unreliable" and "VA-ECMO" in (p.thermodilution_note or "")
    # Pulmonary (thermodilution) flow is the small right-heart flow, not the systemic flow.
    assert p.pulmonary_flow_lpm < 0.6 * p.total_flow_lpm


def test_thermodilution_on_va_ecmo_is_flagged_and_misleading() -> None:
    r = _runner("cs_va_ecmo_lv_distension")
    r.apply(OrderLabPanel(panel="cardiac_output_study"))
    rep = r.sim.last_lab
    assert rep is not None and rep.resulted(r.sim.time)
    v = rep.values
    true_total = _profile(r.sim).total_flow_lpm
    assert v["td_reliability"] == "unreliable" and v["recommended"] == "support_total"
    assert len(v["td_runs"]) == 3
    assert v["td_co"] < 0.8 * true_total  # right-heart flow, even with indicator loss
    assert v["support_total_co"] == pytest.approx(true_total, rel=0.15)
    assert v["svr_td"] > v["svr_support"]  # SVR from thermodilution overestimates resistance
    text = co_study_summary(v)
    assert "not valid" in text and "total systemic flow" in text


def test_thermodilution_reliable_without_bypass_and_deterministic() -> None:
    r1, r2 = _runner("healthy_baseline", 20.0), _runner("healthy_baseline", 20.0)
    for r in (r1, r2):
        r.apply(OrderLabPanel(panel="cardiac_output_study"))
    v1, v2 = r1.sim.last_lab.values, r2.sim.last_lab.values
    assert v1 == v2
    true_total = _profile(r1.sim).total_flow_lpm
    assert v1["td_reliability"] == "reliable" and v1["recommended"] == "td"
    assert v1["td_co"] == pytest.approx(true_total, rel=0.15)
    assert not v1["on_support"]


def test_vv_ecmo_thermodilution_overestimates() -> None:
    r = _runner("vv_ecmo_recirculation")
    p = _profile(r.sim)
    assert p.thermodilution == "unreliable" and p.flow_basis == "native"
    r.apply(OrderLabPanel(panel="cardiac_output_study"))
    v = r.sim.last_lab.values
    assert v["td_co"] > p.total_flow_lpm * 1.05


def test_lvad_flow_counts_in_total_and_low_flow_profile() -> None:
    r = _runner("preset_hm3_low_flow")
    p = _profile(r.sim)
    assert p.flow_sources["lvad"] > 1.0 and p.flow_basis == "native_plus_devices"
    assert p.cardiac_index < 2.2  # RV failure starves the pump
    assert p.papi < 1.0  # RV failure signature
    assert p.thermodilution == "reliable"


def test_right_sided_pump_is_caution_and_counts_in_pulmonary_flow() -> None:
    r = _runner("preset_rv_failure_impella_rp")
    p = _profile(r.sim)
    if p.rv_device_flow_lpm > 0.5:
        assert p.thermodilution == "caution"
        assert p.pulmonary_flow_lpm >= p.rv_device_flow_lpm


def test_frame_carries_profile() -> None:
    sim = healthy()
    f = sim.frame()
    assert f.profile is not None and f.vitals is not None
    assert f.vitals.native_cardiac_output_lpm > 0
    assert f.profile.cpo_w == pytest.approx(f.profile.total_flow_lpm * sim.hemodynamics.mean_arterial_pressure / 451, rel=0.02)


def test_shock_phenotypes() -> None:
    assert shock_phenotype(1.6, 1600, 28, 10).startswith("cardiogenic, cold and wet")
    assert shock_phenotype(3.8, 600, 10, 6).startswith("vasodilatory")
    assert shock_phenotype(1.7, 1500, 6, 3).startswith("hypovolaemic")
    assert shock_phenotype(1.8, 1300, 8, 16).startswith("RV failure")
    assert "pump flow" in shock_phenotype(2.6, 900, 20, 8, on_support=True)


def test_voice_order_routes_to_co_study() -> None:
    assert interpret("shoot a cardiac output please", None).intents[0].args["panel"] == "cardiac_output_study"
    assert interpret("svr is low, start norepinephrine at 0.1", None).intents[0].tool == "titrate_infusion"


def test_debrief_item_when_shock_and_study_on_ecmo() -> None:
    session = {"breaches": [{"key": "map_low", "onset_s": 10.0, "onset": "00:10", "label": "MAP < 55 mmHg", "resolved_s": None}]}
    assert hemodynamic_rubric(session)
    assert not hemodynamic_rubric({"breaches": []})
    log = {
        "breaches": session["breaches"],
        "trends": [{"t_s": 12.0, "map": 52, "cvp": 8, "pcwp": 30, "total_flow": 4.5, "ci": 2.3, "svr": 780, "cpo": 0.52,
                    "papi": 0.9, "native_av_co": 0.8, "device_flow": 3.7, "td_validity": "unreliable"},
                   {"t_s": 100.0, "map": 60, "cvp": 8, "pcwp": 25, "total_flow": 4.6, "ci": 2.3, "svr": 900, "cpo": 0.6,
                    "papi": 1.0, "native_av_co": 0.9, "device_flow": 3.7, "td_validity": "unreliable"}],
        "diagnostics": [{"t_s": 90.0, "t": "01:30", "type": "hemodynamics", "actor": {"name": "Fellow"}, "panel": "cardiac_output_study"}],
    }
    status, ev = _shock_profiled(log, {})
    assert status == "pass"
    assert any("not valid" in e for e in ev) and any("CI 2.3" in e for e in ev)
    status, _ = _shock_profiled({**log, "diagnostics": []}, {})
    assert status == "missed"


def test_order_requires_heartbeat() -> None:
    from app.engine.mcs_coupling import MCSSimulation
    from app.engine.patients import healthy_adult

    pr = healthy_adult()
    sim = MCSSimulation(pr.circulation, replace(pr.respiratory))
    with pytest.raises(ValueError):
        sim.apply_command(OrderLabPanel(panel="cardiac_output_study"))
