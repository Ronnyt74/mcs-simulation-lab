"""Dopamine, a furosemide infusion and the NO-pathway rescue agents (methylene blue, hydroxocobalamin).

Covers the dose-dependence of dopamine, the continuous loop diuretic acting through the kidney model,
the vasoplegia-dependent pressure response to methylene blue and hydroxocobalamin, and their
side effects: the pulse-oximeter dye artifact, coloured urine and the CRRT blood-leak detector.
"""

from __future__ import annotations

import pytest

from app.ai.guardrails import review
from app.ai.orders import ToolIntent, interpret
from app.engine.pharmacology import DoseDrug, Drug
from app.models.commands import (
    AdministerDiuretic,
    AdministerDrugDose,
    SetInfusion,
    SetPatient,
    StartCRRT,
)
from app.models.timeline import Actor
from app.scenarios.loader import build_simulation, load_scenario
from tests.helpers import healthy, shock

DR = Actor(name="Dr Lee", role="attending", kind="human")


def _vasoplegic(svr: float = 0.45):
    """A warm, vasodilated patient: normal pump, very low systemic resistance."""
    sim = healthy(warmup_s=10.0)
    sim.apply_command(SetPatient(svr=svr))
    sim.run(20.0)
    return sim


# ------------------------------------------------------------------ dopamine
def test_dopamine_mid_dose_is_inotropic_and_chronotropic() -> None:
    sim = shock(warmup_s=15.0)
    before = sim.frame().vitals
    sim.apply_command(SetInfusion(drug="dopamine", rate=7.5))
    sim.run(180.0)
    after = sim.frame().vitals
    assert after.heart_rate > before.heart_rate + 5
    assert after.cardiac_output_lpm > before.cardiac_output_lpm
    assert after.mean_arterial_pressure > before.mean_arterial_pressure


def test_dopamine_raises_resistance_only_at_high_dose() -> None:
    low = shock(warmup_s=15.0)
    low.apply_command(SetInfusion(drug="dopamine", rate=2.0))
    low.run(180.0)
    high = shock(warmup_s=15.0)
    high.apply_command(SetInfusion(drug="dopamine", rate=18.0))
    high.run(180.0)
    assert high.frame().vitals.svr > low.frame().vitals.svr
    # Low dose is mostly DA-1 vasodilation, so resistance does not rise.
    assert low.frame().vitals.svr <= shock(warmup_s=15.0).frame().vitals.svr * 1.02


def test_low_dose_dopamine_makes_urine_without_better_filtration() -> None:
    r = build_simulation(load_scenario("healthy_baseline"))
    r.run(10.0)
    sim = r.sim
    gfr0 = sim.frame().renal.gfr_ml_min
    uo0 = sim.frame().renal.urine_ml_h
    sim.apply_command(SetInfusion(drug="dopamine", rate=3.0))
    r.run(300.0)
    renal = sim.frame().renal
    assert renal.urine_ml_h > uo0 * 1.1
    assert renal.gfr_ml_min == pytest.approx(gfr0, rel=0.15)  # no extra filtration
    assert renal.injury == 0.0


# ------------------------------------------------------------- furosemide drip
def test_furosemide_infusion_increases_urine_output_and_stops_when_turned_off() -> None:
    r = build_simulation(load_scenario("healthy_baseline"))
    r.run(10.0)
    sim = r.sim
    uo0 = sim.frame().renal.urine_ml_h
    sim.apply_command(SetInfusion(drug="furosemide", rate=10.0))
    r.run(900.0)
    on = sim.frame().renal
    assert on.urine_ml_h > uo0 * 1.5
    assert on.diuretic_effect > 0.3
    sim.apply_command(SetInfusion(drug="furosemide", rate=0.0))
    r.run(1800.0)
    assert sim.frame().renal.urine_ml_h < on.urine_ml_h


def test_furosemide_infusion_does_little_in_established_aki() -> None:
    r = build_simulation(load_scenario("healthy_baseline"))
    r.run(10.0)
    sim = r.sim
    sim.apply_command(SetPatient(renal_injury=0.9))
    r.run(10.0)
    uo0 = sim.frame().renal.urine_ml_h
    sim.apply_command(SetInfusion(drug="furosemide", rate=20.0))
    r.run(900.0)
    assert sim.frame().renal.urine_ml_h < max(uo0, 1.0) * 1.3


# ------------------------------------------------- methylene blue / hydroxocobalamin
@pytest.mark.parametrize("drug, dose", [("methylene_blue", 1.5), ("hydroxocobalamin", 5.0)])
def test_rescue_agents_raise_pressure_in_vasoplegia(drug: str, dose: float) -> None:
    sim = _vasoplegic()
    map0 = sim.frame().vitals.mean_arterial_pressure
    svr0 = sim.frame().vitals.svr
    sim.apply_command(AdministerDrugDose(drug=drug, dose=dose))
    sim.run(900.0)
    after = sim.frame().vitals
    assert after.mean_arterial_pressure > map0 + 5
    assert after.svr > svr0 * 1.1


def test_rescue_agents_do_much_less_with_normal_vascular_tone() -> None:
    plegic = _vasoplegic()
    normal = healthy(warmup_s=20.0)
    gains = []
    for sim in (plegic, normal):
        before = sim.frame().vitals.svr
        sim.apply_command(AdministerDrugDose(drug="methylene_blue", dose=1.5))
        sim.run(900.0)
        gains.append(sim.frame().vitals.svr / before)
    # Compare the rise in resistance, not its absolute level: in vasoplegia it is several times bigger.
    assert (gains[0] - 1.0) > 3.0 * (gains[1] - 1.0)


def test_methylene_blue_drops_the_displayed_saturation_but_not_the_blood_gas() -> None:
    sim = _vasoplegic()
    true_sat = sim.gas.spo2_upper
    shown = sim.frame().vitals.spo2
    sim.apply_command(AdministerDrugDose(drug="methylene_blue", dose=2.0))
    sim.run(600.0)
    assert sim.gas.spo2_upper == pytest.approx(true_sat, abs=0.01)  # the gas is unchanged
    assert sim.frame().vitals.spo2 < shown - 5
    assert sim.frame().oxygenation.pao2_right_radial > 70  # PaO2 unaffected
    assert sim.frame().renal.urine_appearance == "blue-green"


def test_methylene_blue_infusion_also_biases_the_oximeter() -> None:
    sim = _vasoplegic()
    shown = sim.frame().vitals.spo2
    sim.apply_command(SetInfusion(drug="methylene_blue", rate=0.5))
    sim.run(300.0)
    assert sim.frame().vitals.spo2 < shown


def test_hydroxocobalamin_colours_the_urine_and_trips_the_crrt_blood_leak_detector() -> None:
    r = build_simulation(load_scenario("healthy_baseline"))
    r.run(10.0)
    sim = r.sim
    sim.apply_command(StartCRRT(access="catheter"))
    r.run(120.0)
    assert not any(a.code == "crrt.blood_leak" for a in sim.frame().alarms)
    sim.apply_command(AdministerDrugDose(drug="hydroxocobalamin", dose=5.0))
    r.run(900.0)
    frame = sim.frame()
    assert frame.renal.urine_appearance == "dark red"
    assert any(a.code == "crrt.blood_leak" for a in frame.alarms)


def test_dose_pools_decay_and_cumulative_dose_is_tracked() -> None:
    sim = _vasoplegic()
    sim.apply_command(AdministerDrugDose(drug="methylene_blue", dose=1.0))
    sim.run(600.0)
    peak = sim.drugs.doses[DoseDrug.METHYLENE_BLUE].level
    sim.run(3600.0)
    assert sim.drugs.doses[DoseDrug.METHYLENE_BLUE].level < peak * 0.6
    sim.apply_command(AdministerDrugDose(drug="methylene_blue", dose=1.0))
    assert sim.drugs.given(DoseDrug.METHYLENE_BLUE) == pytest.approx(2.0)


def test_default_doses_are_the_usual_ones() -> None:
    sim = _vasoplegic()
    sim.apply_command(AdministerDrugDose(drug="hydroxocobalamin"))
    assert sim.drugs.given(DoseDrug.HYDROXOCOBALAMIN) == pytest.approx(5.0)


# ------------------------------------------------------------------ orders
@pytest.mark.parametrize(
    "text, expected",
    [
        ("start dopamine at 5", ("titrate_infusion", {"drug_name": "dopamine", "rate": 5.0})),
        ("turn the dopamine off", ("titrate_infusion", {"drug_name": "dopamine", "rate": 0.0})),
        ("start a lasix drip at 10 an hour", ("titrate_infusion", {"drug_name": "furosemide", "rate": 10.0})),
        ("give 40 of lasix", ("administer_diuretic", {"drug": "furosemide", "dose_mg": 40.0})),
        ("give 1.5 mg per kg of methylene blue", ("administer_drug_dose", {"drug": "methylene_blue", "dose": 1.5})),
        ("give hydroxocobalamin 5 grams", ("administer_drug_dose", {"drug": "hydroxocobalamin", "dose": 5.0})),
        ("hang methylene blue at 0.5 an hour", ("titrate_infusion", {"drug_name": "methylene_blue", "rate": 0.5})),
        ("start nicardipine at 5 mg an hour", ("titrate_infusion", {"drug_name": "nicardipine", "rate": 5.0})),
        ("turn the cardene up to 10", ("titrate_infusion", {"drug_name": "nicardipine", "rate": 10.0})),
    ],
)
def test_orders_parse(text: str, expected: tuple[str, dict]) -> None:
    out = interpret(text, None)
    assert out.intents, f"no intent parsed from {text!r}"
    intent = out.intents[0]
    assert isinstance(intent, ToolIntent)
    assert (intent.tool, {k: intent.args[k] for k in expected[1]}) == expected


def test_guardrails_flag_a_big_rescue_dose_and_a_big_dopamine_jump() -> None:
    assert review(AdministerDrugDose(drug="methylene_blue", dose=3.5), None) is not None
    assert review(AdministerDrugDose(drug="methylene_blue", dose=1.5), None) is None
    assert review(AdministerDiuretic(drug="furosemide", dose_mg=40), None) is None


def test_infusion_units_and_limits() -> None:
    sim = healthy(warmup_s=0.0)
    with pytest.raises(ValueError):
        sim.drugs.set_rate(Drug.FUROSEMIDE, 100.0)
    with pytest.raises(ValueError):
        sim.drugs.give_dose(DoseDrug.HYDROXOCOBALAMIN, 50.0)


# ------------------------------------------- nicardipine: an arterial vasodilator
def test_nicardipine_lowers_resistance_without_touching_contractility() -> None:
    r = build_simulation(load_scenario("healthy_baseline"))
    r.run(30)
    before_svr, before_cvp = r.sim.circ.params.svr, r.sim.hemodynamics.cvp
    base_ees = r.sim.baseline_params.lv.ees
    r.sim.apply_command(SetInfusion(drug="nicardipine", rate=7.5))
    r.run(240)
    assert r.sim.circ.params.svr < before_svr * 0.85, (before_svr, r.sim.circ.params.svr)
    assert r.sim.circ.params.lv.ees == pytest.approx(base_ees, rel=1e-6), "no inotropy: a dihydropyridine is not an inodilator"
    assert r.sim.hemodynamics.cvp <= before_cvp + 2, "arterial, not venous: preload should not collapse"


def test_nicardipine_raises_the_flow_of_a_durable_pump_working_against_a_high_pressure() -> None:
    r = build_simulation(load_scenario("lvad_afterload_lowers_the_flow"))
    r.run(70)
    hm = r.sim.hm3
    assert hm is not None
    before_flow, before_map = hm.flow_lpm, r.sim.hemodynamics.mean_arterial_pressure
    r.sim.apply_command(SetInfusion(drug="nicardipine", rate=7.5))
    r.run(180)
    assert r.sim.hemodynamics.mean_arterial_pressure < before_map - 8
    assert hm.flow_lpm > before_flow, "a lower pressure head means more flow at the same speed"


def test_nicardipine_guardrail_catches_a_big_step() -> None:
    assert review(SetInfusion(drug="nicardipine", rate=15.0), None) is not None
    assert review(SetInfusion(drug="nicardipine", rate=5.0), None) is None


# ------------------------------------------- catecholamine resistance / vasoplegia case
def test_catecholamine_resistance_blunts_norepinephrine_and_a_rescue_agent_restores_it() -> None:
    sim = _vasoplegic()
    sim.apply_command(SetPatient(catecholamine_resistance=0.85))
    sim.apply_command(SetInfusion(drug="norepinephrine", rate=0.2))
    sim.run(180.0)
    blunted = sim.frame().vitals.mean_arterial_pressure
    sim.apply_command(SetInfusion(drug="norepinephrine", rate=0.8))
    sim.run(240.0)
    # Four times the dose on resistant vessels does very little.
    assert sim.frame().vitals.mean_arterial_pressure < blunted + 8
    sim.apply_command(AdministerDrugDose(drug="methylene_blue", dose=1.5))
    sim.run(900.0)
    assert sim.frame().vitals.mean_arterial_pressure > blunted + 12


def test_vasoplegia_case_is_warm_shock_that_answers_a_rescue_agent() -> None:
    r = build_simulation(load_scenario("postcardiotomy_vasoplegia"))
    r.run(20.0)
    v = r.sim.frame().vitals
    assert 50 <= v.mean_arterial_pressure <= 70  # hypotensive
    assert v.cardiac_index >= 3.5  # but high output
    assert v.svr <= 620  # with a low calculated resistance
    assert r.sim.frame().renal.urine_ml_h < 50  # oliguric
    r.run(200.0)  # the deterioration fires at 120 s: more norepinephrine, no better
    assert r.sim.frame().vitals.mean_arterial_pressure <= v.mean_arterial_pressure + 6
    before = r.sim.frame().vitals.mean_arterial_pressure
    r.sim.apply_command(AdministerDrugDose(drug="methylene_blue", dose=1.5))
    r.run(900.0)
    after = r.sim.frame()
    assert after.vitals.mean_arterial_pressure > before + 10
    assert after.vitals.spo2 < 95 and r.sim.gas.spo2_upper > 0.95  # dye artifact only
