"""Guideline-framework cardiogenic shock series: the five cases, the SCAI staging and the debrief panel."""

from __future__ import annotations

import asyncio

import pytest

from app.ai.debriefer import deterministic_report, to_markdown
from app.ai.rubrics import rubric_for
from app.ai.shock_cases import CASES
from app.ai.shock_framework import FRAMEWORK_CASES, NEW_CASES, shock_framework, stage_rows
from app.engine.event_logger import vis_score
from app.engine.scenario_loader import load_definition, validate_scenario_physics
from app.engine.sim_runner import TICK_HZ, SimRunner
from app.models.commands import (
    AdministerBolus,
    InitiateECMO,
    InsertIABP,
    InsertImpella,
    OrderLabPanel,
    SetInfusion,
)
from app.models.timeline import Actor
from app.scenarios.loader import build_simulation, load_scenario

DR = Actor(name="Dr Test", role="attending")
pytestmark = pytest.mark.variability


def _run(sid: str, seconds: float, *commands: tuple[float, object]) -> dict:
    """Play a case in the room and return the finished session log."""
    r = SimRunner(f"shock-{sid}-{len(commands)}", sid)
    pending = sorted(commands, key=lambda c: c[0])
    i = 0
    for tick in range(int(seconds * TICK_HZ)):
        while i < len(pending) and pending[i][0] <= tick / TICK_HZ:
            asyncio.run(r.submit(pending[i][1], DR, "ui"))  # type: ignore[arg-type]
            i += 1
        r.tick()
    return r.end_session()


# ------------------------------------------------------------------ the patients
@pytest.mark.parametrize("sid", NEW_CASES)
def test_every_case_loads_and_is_physiologically_valid(sid: str) -> None:
    defn = load_definition(sid)
    assert defn is not None
    assert validate_scenario_physics(defn).ok
    assert load_scenario(sid).case_summary is not None
    assert sid in CASES


def test_infarct_shock_is_hypoperfused_at_a_respectable_pressure() -> None:
    r = build_simulation(load_scenario("shock_ami_before_the_pump"))
    r.run(60)
    h = r.sim.hemodynamics
    assert 55 <= h.mean_arterial_pressure <= 70, "the pressure is not the alarming part"
    assert r.sim.lactate >= 3.0 and h.pcwp > 25 and h.cvp < 10
    assert r.sim.renal.urine_ml_h < 45


def test_normotensive_shock_looks_well_and_is_not() -> None:
    r = build_simulation(load_scenario("shock_normal_blood_pressure"))
    r.run(60)
    h, p = r.sim.hemodynamics, r.sim.frame().profile
    assert h.systolic_bp >= 90 and h.mean_arterial_pressure >= 75, "the cuff looks reassuring"
    assert p.cardiac_index < 1.6 and p.svr > 1800 and p.cpo_w < 0.6
    assert r.sim.lactate >= 3.0


def test_a_vasopressor_raises_the_pressure_and_lowers_the_flow() -> None:
    def play(pressor: bool) -> tuple[float, float]:
        r = build_simulation(load_scenario("shock_normal_blood_pressure"))
        r.run(60)
        r.sim.apply_command(SetInfusion(drug="norepinephrine", rate=0.15) if pressor
                            else SetInfusion(drug="milrinone", rate=0.375))
        r.run(240)
        return r.sim.hemodynamics.mean_arterial_pressure, r.sim.frame().profile.cardiac_index

    (map_p, ci_p), (map_i, ci_i) = play(True), play(False)
    assert map_p > 90 and ci_p < 1.3, "pressure up, flow down"
    assert ci_i > ci_p + 0.4, "the inodilator buys flow"


def test_right_ventricular_infarct_answers_to_the_right_sided_pump_only() -> None:
    def play(cmd: object | None) -> tuple[float, float]:
        r = build_simulation(load_scenario("shock_rv_infarct_clear_lungs"))
        r.run(60)
        if cmd is not None:
            r.sim.apply_command(cmd)  # type: ignore[arg-type]
        r.run(240)
        return r.sim.hemodynamics.mean_arterial_pressure, r.sim.frame().profile.cardiac_index

    none, right, left = play(None), play(InsertImpella(model="RP", p_level=7)), play(InsertImpella(model="CP", p_level=8))
    r0 = build_simulation(load_scenario("shock_rv_infarct_clear_lungs"))
    r0.run(60)
    h = r0.sim.hemodynamics
    assert h.cvp > 14 and h.pcwp < 8, "high CVP, low wedge"
    assert (h.pa_systolic - h.pa_diastolic) / max(h.cvp, 1) < 0.6, "PAPi well under 1"
    assert right[1] > none[1] + 0.3 and right[0] > none[0] + 5
    assert left[0] <= none[0] + 2, "a left-sided pump has nothing to draw on"


def test_post_cardiotomy_low_output_improves_on_support_and_not_on_more_epinephrine() -> None:
    def play(cmd: object) -> tuple[float, float]:
        r = build_simulation(load_scenario("shock_low_output_after_cabg"))
        r.run(60)
        r.sim.apply_command(cmd)  # type: ignore[arg-type]
        r.run(240)
        return r.sim.frame().profile.cardiac_index, r.sim.hemodynamics.heart_rate

    pump, epi = play(InsertImpella(model="CP", p_level=8)), play(SetInfusion(drug="epinephrine", rate=0.15))
    assert pump[0] > epi[0] + 0.2
    assert epi[1] > pump[1], "more epinephrine buys heart rate"


def test_circuit_without_unloading_raises_the_wedge_in_the_post_cardiotomy_case() -> None:
    def play(unload: bool) -> float:
        r = build_simulation(load_scenario("shock_low_output_after_cabg"))
        r.run(60)
        r.sim.apply_command(InitiateECMO(mode="VA", rpm=3600))
        if unload:
            r.sim.apply_command(InsertImpella(model="CP", p_level=6))
        r.run(300)
        return r.sim.hemodynamics.pcwp

    bare, unloaded = play(False), play(True)
    assert bare > unloaded + 4


# ------------------------------------------------------------------ SCAI staging
def test_vasoactive_score_matches_the_published_formula() -> None:
    assert vis_score({"norepinephrine": 0.12, "epinephrine": 0.05, "milrinone": 0.25}) == pytest.approx(19.5, abs=0.2)
    assert vis_score({"dopamine": 5, "dobutamine": 5}) == pytest.approx(10.0)
    assert vis_score({"vasopressin": 0.04}) == pytest.approx(5.0, abs=0.1)


def test_staging_follows_perfusion_not_pressure() -> None:
    log = _run("shock_normal_blood_pressure", 200)
    stages = {s for _, s, _ in stage_rows(log)}
    assert stages <= {"C", "D", "E"}
    assert "C" in stages, "normotensive hypoperfusion is classic shock, not stage B"
    f = shock_framework(log)
    assert f is not None and f.start_stage in ("C", "D")
    assert "wedge" in f.phenotype and "LV-dominant" in f.phenotype


def test_stage_rises_when_the_drug_burden_rises() -> None:
    log = _run("shock_ami_before_the_pump", 420, (90.0, SetInfusion(drug="norepinephrine", rate=0.4)))
    f = shock_framework(log)
    assert f is not None
    assert f.worst_stage == "D", [p.model_dump() for p in f.stages]
    assert any("vasoactive score up" in p.why for p in f.stages if p.stage == "D")


def test_right_ventricular_case_is_phenotyped_as_right_sided() -> None:
    f = shock_framework(_run("shock_rv_infarct_clear_lungs", 120))
    assert f is not None and f.phenotype.startswith("RV-dominant")


# ------------------------------------------------------------------ the framework panel
def test_framework_panel_grades_the_seven_steps_and_cites_the_guidance() -> None:
    log = _run(
        "shock_ami_before_the_pump", 540,
        (40.0, OrderLabPanel(panel="cardiac_output_study")),
        (120.0, InsertImpella(model="CP", p_level=8)),
        (300.0, OrderLabPanel(panel="abg_radial")),
    )
    f = shock_framework(log)
    assert f is not None
    steps = {s.key: s for s in f.steps}
    assert set(steps) >= {"stage", "profile", "team", "drugs", "support", "reassess"}
    assert steps["support"].status in ("met", "partial")
    assert "Class 2a" in (steps["support"].grade or "")
    assert steps["team"].status == "not_met" and steps["team"].grade == "Class I, level B"
    assert steps["reassess"].status == "met"
    assert any("microaxial" in s.evidence[0] for s in [steps["support"]])
    assert len(f.references) >= 4 and any("SCAI SHOCK Stage Classification" in r for r in f.references)


def test_framework_names_the_unloading_step_only_when_a_circuit_is_running() -> None:
    with_ecmo = shock_framework(_run("shock_low_output_after_cabg", 420, (60.0, InitiateECMO(mode="VA", rpm=3600))))
    without = shock_framework(_run("shock_low_output_after_cabg", 200))
    assert with_ecmo is not None and without is not None
    assert "unload" in {s.key for s in with_ecmo.steps}
    assert "unload" not in {s.key for s in without.steps}
    assert next(s for s in with_ecmo.steps if s.key == "unload").status == "not_met"


def test_futility_case_passes_by_placing_nothing_and_fails_on_a_device() -> None:
    untouched = _run("shock_when_not_to_offer_a_pump", 200)
    quiet = _run("shock_when_not_to_offer_a_pump", 200, (60.0, SetInfusion(drug="norepinephrine", rate=0.2)))
    placed = _run("shock_when_not_to_offer_a_pump", 200, (60.0, InsertIABP()))
    item = next(i for i in rubric_for("shock_when_not_to_offer_a_pump") if i.id == "shock_contraindications")
    # A team that worked the case and still declined a pump passes; a drill nobody touched is not scored at all.
    assert item.evaluate(quiet, {})[0] == "pass"
    assert item.evaluate(untouched, {})[0] == "n/a"
    status, lines = item.evaluate(placed, {})
    assert status == "missed" and any("class III" in line for line in lines)
    f = shock_framework(placed)
    assert f is not None
    support = next(s for s in f.steps if s.key == "support")
    assert support.status == "not_met" and "not recommended" in support.recommendation


def test_answer_key_grades_the_device_choice_in_the_right_sided_case() -> None:
    item = next(i for i in rubric_for("shock_rv_infarct_clear_lungs") if i.id == "shock_rv_dominant_device_choice")
    good = _run("shock_rv_infarct_clear_lungs", 200, (60.0, InsertImpella(model="RP", p_level=7)))
    bad = _run("shock_rv_infarct_clear_lungs", 200, (60.0, InsertImpella(model="CP", p_level=8)),
               (90.0, AdministerBolus(ml=1000)))
    assert item.evaluate(good, {})[0] == "pass"
    assert item.evaluate(bad, {})[0] == "missed"


def test_debrief_report_and_markdown_carry_the_framework() -> None:
    log = _run("shock_ami_before_the_pump", 300, (60.0, InsertImpella(model="CP", p_level=8)))
    report = deterministic_report(log)
    assert report.shock_framework is not None
    md = to_markdown(report, log)
    assert "Cardiogenic shock framework" in md and "SCAI stage at the start" in md
    assert "class 2a" in md.lower()


def test_framework_is_only_built_for_shock_cases() -> None:
    assert shock_framework(_run("preset_vv_hypercapnia_sweep", 90)) is None
    assert FRAMEWORK_CASES >= set(NEW_CASES)
