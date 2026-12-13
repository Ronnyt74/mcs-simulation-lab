"""ECMO teaching case series (six cases from a clinician's tutoring set).

Case 1 VV drainage chatter (hypovolaemia vs intra-abdominal hypertension), Case 2 oxygenator thrombosis with
preserved post-membrane PO2, Case 3 recirculation vs high-output hypoxaemia, Case 4 CO2-clearance failure with
preserved O2 transfer, Case 5 post-cardiotomy VA-ECMO persistent shock, Case 6 VA-ECMO weaning unmasking RV failure.

The tests check that each file passes the physics validator and that the engine shows the behaviour each
teaching point depends on, then that the computed debrief items grade the key decisions.
"""

from __future__ import annotations

import pytest

from app.ai.rubrics import rubric_for
from app.engine.oxygenation import saturation
from app.engine.scenario_loader import load_definition, validate_scenario_physics
from app.models.commands import (
    AdministerBolus,
    BedsideCare,
    EcmoCircuitAction,
    InsertImpella,
    SetECMO,
)
from app.scenarios.loader import build_simulation, load_scenario

THROMBOSIS = "preset_vv_oxygenator_thrombosis"
CO2_FAIL = "preset_vv_co2_clearance_failure"
CHATTER = "vv_drainage_chatter_volume_vs_abdomen"
RECIRC = "vv_recirculation_or_high_output"
POSTCARD = "va_ecmo_postcardiotomy_persistent_shock"
WEAN = "va_ecmo_weaning_rv_failure"
SERIES = (THROMBOSIS, CO2_FAIL, CHATTER, RECIRC, POSTCARD, WEAN)

# The cases were calibrated on the app patient, who has physiological variability switched on.
pytestmark = pytest.mark.variability


def _papi(h) -> float:  # noqa: ANN001 - HemodynamicState
    return (h.pa_systolic - h.pa_diastolic) / max(h.cvp, 1.0)


@pytest.mark.parametrize("sid", SERIES)
def test_series_cases_pass_physics_validation_and_have_debrief_items(sid: str) -> None:
    defn = load_definition(sid)
    assert defn is not None
    report = validate_scenario_physics(defn)
    assert report.ok, report
    ids = {i.id for i in rubric_for(sid)}
    assert len(ids) >= 6


# ------------------------------------------------------------------ Case 2: oxygenator thrombosis
def test_thrombosis_raises_resistance_and_haemolysis_while_post_po2_still_adequate() -> None:
    r = build_simulation(load_scenario(THROMBOSIS))
    r.run(30)
    e, sim = r.sim.ecmo, r.sim
    assert e is not None
    assert 100 <= e.transmembrane_pressure <= 120
    assert 4.5 <= e.flow_lpm <= 5.2
    assert e.transmembrane_pressure / e.flow_lpm > 18  # resistance ~23 mmHg per L/min vs ~6 clean
    post_po2 = sim.gas.post_oxy_po2
    assert 250 < post_po2 < 420 and saturation(post_po2) > 0.98  # PO2 down from ~480, saturation still full
    assert sim.labs.pfhb >= 55 and sim.labs.platelets < 100
    rpm, flow_before = e.rpm, e.flow_lpm
    sim.apply_command(EcmoCircuitAction(action="exchange_oxygenator"))
    r.run(120)
    assert r.sim.ecmo.rpm == rpm
    assert r.sim.ecmo.flow_lpm > flow_before + 0.8  # same RPM, more flow through a clean membrane
    assert r.sim.ecmo.transmembrane_pressure < 40
    assert r.sim.gas.post_oxy_po2 > post_po2 + 40


# ------------------------------------------------------------------ Case 4: CO2-clearance failure
def test_co2_failure_keeps_oxygenating_but_not_clearing_and_new_membrane_fixes_it() -> None:
    r = build_simulation(load_scenario(CO2_FAIL))
    r.run(40)
    sim = r.sim
    assert 65 <= sim.gas.paco2 <= 82
    assert sim.gas.post_oxy_po2 > 300  # O2 transfer preserved
    gas = sim.labs.sample(sim, "ecmo_circuit_gas")
    assert gas["post_pco2"] > 45 and gas["pre_pco2"] - gas["post_pco2"] < 35
    sim.apply_command(EcmoCircuitAction(action="check_gas_supply"))
    assert sim.pending_results and "gas" in sim.pending_results[0].lower()
    sim.pending_results.clear()
    sim.apply_command(EcmoCircuitAction(action="exchange_oxygenator"))
    r.run(150)
    assert r.sim.gas.paco2 < 50


# ------------------------------------------------------------------ Case 1: drainage chatter
def _window(r, seconds: int = 30) -> tuple[float, float]:  # noqa: ANN001 - ScenarioRunner
    """Mean (flow, drainage pressure) over a window: a chattering line oscillates beat to beat."""
    flows, inlets = [], []
    for _ in range(seconds):
        r.run(1)
        flows.append(r.sim.ecmo.flow_lpm)
        inlets.append(r.sim.ecmo.mean_inlet)
    return sum(flows) / len(flows), sum(inlets) / len(inlets)


def test_chatter_more_rpm_pulls_harder_without_more_flow() -> None:
    r = build_simulation(load_scenario(CHATTER))
    r.run(10)
    flow0, inlet0 = _window(r)
    rpm0 = r.sim.ecmo.rpm
    assert inlet0 < -140
    r.sim.apply_command(SetECMO(rpm=rpm0 + 400))
    r.run(10)
    flow1, inlet1 = _window(r)
    assert flow1 < flow0 + 0.4
    assert inlet1 < inlet0 - 10
    r.sim.apply_command(SetECMO(rpm=rpm0 - 400))
    r.run(10)
    _, inlet2 = _window(r)
    assert inlet2 > inlet0 + 30


def test_intra_abdominal_hypertension_squeezes_drainage_and_fluid_makes_the_abdomen_tighter() -> None:
    r = build_simulation(load_scenario(CHATTER))
    r.run(20)
    sim = r.sim
    sim.intra_abdominal_pressure = 22.0
    r.run(40)
    squeezed = sim.ecmo.flow_lpm
    iap0 = sim.intra_abdominal_pressure
    sim.apply_command(AdministerBolus(ml=1000))
    r.run(60)
    assert sim.intra_abdominal_pressure > iap0 + 3
    sim.apply_command(BedsideCare(action="neuromuscular_blockade"))
    sim.apply_command(BedsideCare(action="abdominal_decompression", method="paracentesis"))
    r.run(60)
    assert sim.intra_abdominal_pressure < iap0
    assert sim.ecmo.flow_lpm > squeezed


# ------------------------------------------------------------------ Case 3: recirculation vs high output
def test_more_rpm_raises_recirculation_and_pre_oxygenator_sat_while_sao2_falls() -> None:
    r = build_simulation(load_scenario(RECIRC))
    r.run(100)
    sim = r.sim
    base_recirc, base_spo2 = sim.ecmo.recirculation, sim.gas.spo2_upper
    base_pre = saturation(sim.gas.pre_oxy_po2)
    r.run(200)  # fever + pump turned up
    assert sim.ecmo.recirculation > base_recirc + 0.2
    assert saturation(sim.gas.pre_oxy_po2) > base_pre + 0.05
    assert sim.gas.spo2_upper < base_spo2 - 0.08
    spo2_now = sim.gas.spo2_upper
    sim.apply_command(SetECMO(rpm=3300))
    r.run(60)
    assert sim.ecmo.recirculation < 0.4
    assert abs(sim.gas.spo2_upper - spo2_now) < 0.04  # displayed flow falls, SaO2 barely moves


# ------------------------------------------------------------------ Case 5: post-cardiotomy persistent shock
def test_postcardiotomy_distends_the_lv_and_lv_unloading_lowers_the_wedge() -> None:
    r = build_simulation(load_scenario(POSTCARD))
    r.run(200)
    h = r.sim.hemodynamics
    assert h.pcwp > 30 and h.pulse_pressure < 12
    assert r.sim.labs.hemoglobin < 7.8
    pcwp = h.pcwp
    r.sim.apply_command(InsertImpella(model="CP", p_level=8))
    r.run(120)
    assert r.sim.hemodynamics.pcwp < pcwp - 6


# ------------------------------------------------------------------ Case 6: weaning unmasks RV failure
def test_weaning_trial_drives_cvp_up_papi_down_with_a_low_wedge_and_recovers_on_full_flow() -> None:
    r = build_simulation(load_scenario(WEAN))
    r.run(25)
    h = r.sim.hemodynamics
    assert h.cvp < 11 and _papi(h) > 0.9
    map_full = h.mean_arterial_pressure
    r.sim.apply_command(SetECMO(rpm=3300))
    r.run(90)
    r.sim.apply_command(SetECMO(rpm=2500))
    r.run(120)
    h = r.sim.hemodynamics
    assert r.sim.ecmo.flow_lpm < 2.3
    assert h.cvp > 17 and _papi(h) < 0.5 and h.pcwp < 12
    assert h.cvp / max(h.pcwp, 1.0) > 0.63
    assert h.heart_rate > 105 and h.mean_arterial_pressure < map_full - 8
    r.sim.apply_command(SetECMO(rpm=3900))
    r.run(90)
    assert r.sim.hemodynamics.cvp < 11


# ------------------------------------------------------------------ computed debrief items
def _session(sid: str, trends: list[dict], actions: list[dict], events: list[dict] | None = None) -> dict:
    return {"scenario_id": sid, "duration_s": trends[-1]["t_s"], "trends": trends, "actions": actions, "breaches": [], "diagnostics": [],
            "communications": [], "scenario_events": events or [], "command_log": []}


def _act(t: float, ctype: str, **command: object) -> dict:
    return {"t_s": t, "t": f"T+{int(t // 60):02d}:{int(t % 60):02d}", "command_type": ctype, "command": {"type": ctype, **command},
            "delta": {k: {"from": None, "to": v} for k, v in command.items()}, "actor": {"name": "Dr Test", "role": "attending", "kind": "human"}}


def _item(sid: str, item_id: str):  # noqa: ANN202
    return next(i for i in rubric_for(sid) if i.id == item_id)


def _grade(sid: str, item_id: str, session: dict) -> tuple[str, list[str]]:
    return _item(sid, item_id).evaluate(session, {})


def test_wean_item_passes_when_support_is_restored_and_shows_the_rv_indices() -> None:
    full = [{"t_s": t, "ecmo_flow": 4.6, "cvp": 9, "pcwp": 11, "map": 86, "hr": 91, "pa_sys": 31, "pa_dia": 21, "papi": 1.1} for t in range(0, 100)]
    low = [{"t_s": t, "ecmo_flow": 1.6, "cvp": 20, "pcwp": 4, "map": 70, "hr": 117, "pa_sys": 25, "pa_dia": 22, "papi": 0.15} for t in range(100, 250)]
    back = [{"t_s": t, "ecmo_flow": 4.6, "cvp": 9, "pcwp": 10, "map": 88, "hr": 95, "pa_sys": 32, "pa_dia": 22, "papi": 1.1} for t in range(250, 300)]
    status, ev = _grade(WEAN, "wean_rv_indices", _session(WEAN, full + low + back, []))
    assert status == "pass" and any("PAPi 0.15" in e for e in ev) and any("CVP/PCWP 5.00" in e for e in ev)
    status, _ = _grade(WEAN, "wean_rv_indices", _session(WEAN, full + low, []))
    assert status == "missed"


def test_chatter_item_flags_more_rpm_and_fluid_item_flags_bolus_into_tight_abdomen() -> None:
    trends = [{"t_s": t, "p_ven": -170, "ecmo_rpm": 3800, "ecmo_flow": 3.3} for t in range(0, 60)]
    status, _ = _grade(CHATTER, "chatter_no_more_rpm", _session(CHATTER, trends, [_act(30, "set_ecmo", rpm=4200)]))
    assert status == "partial"
    status, _ = _grade(CHATTER, "chatter_no_more_rpm", _session(CHATTER, trends, [_act(30, "set_ecmo", rpm=3400)]))
    assert status == "pass"
    phase2 = [{"t_s": t, "iap": 22, "map": 70, "ecmo_flow": 3.4, "urine_ml_h": 20} for t in range(540, 800)]
    ev2 = [{"t_s": 540.0, "t": "T+09:00", "note": "Phase 2 (Patient B), two days later"}]
    status, _ = _grade(CHATTER, "no_fluid_tight_abdomen", _session(CHATTER, phase2, [_act(600, "administer_bolus", fluid="crystalloid", ml=500)], ev2))
    assert status == "missed"
    status, _ = _grade(CHATTER, "no_fluid_tight_abdomen", _session(CHATTER, phase2, [], ev2))
    assert status == "pass"


def test_co2_item_wants_sweep_down_after_a_new_membrane() -> None:
    trends = [{"t_s": t, "paco2": 75 if t < 100 else 40, "ecmo_sweep": 10} for t in range(0, 400)]
    keep = _session(CO2_FAIL, trends, [_act(60, "ecmo_circuit_action", action="exchange_oxygenator")])
    assert _grade(CO2_FAIL, "co2_sweep_after_membrane", keep)[0] == "partial"
    lowered = _session(CO2_FAIL, trends, [_act(60, "ecmo_circuit_action", action="exchange_oxygenator"), _act(150, "set_ecmo", sweep_lpm=5.0)])
    assert _grade(CO2_FAIL, "co2_sweep_after_membrane", lowered)[0] == "pass"


def test_esmolol_item_shows_the_delivery_cost() -> None:
    trends = [{"t_s": t, "spo2": 85 if t < 100 else 92, "total_flow": 10.5 if t < 100 else 7.5, "do2i": 590 if t < 100 else 470,
               "o2er": 30 if t < 100 else 40} for t in range(0, 400)]
    status, ev = _grade(RECIRC, "esmolol_do2_cost", _session(RECIRC, trends, [_act(99, "set_infusion", drug="esmolol", rate=100)]))
    assert status == "partial" and any("DO2I 590 -> 470" in e for e in ev)


def test_thrombosis_item_reports_resistance_and_times_the_exchange() -> None:
    trends = [{"t_s": t, "delta_p": 110, "ecmo_flow": 4.8, "post_sat": 99.5} for t in range(0, 200)]
    status, ev = _grade(THROMBOSIS, "oxy_thrombus_resistance", _session(THROMBOSIS, trends, [_act(150, "ecmo_circuit_action", action="exchange_oxygenator")]))
    assert status == "pass" and any("22.9 mmHg per L/min" in e for e in ev)
    assert _grade(THROMBOSIS, "oxy_thrombus_resistance", _session(THROMBOSIS, trends, []))[0] == "missed"


def test_worsening_hypercapnic_acidosis_raises_heart_rate_and_correction_brings_it_back() -> None:
    """Preset 14: the nurse reports rising tachycardia as the acidosis worsens; the monitor must show it."""
    r = build_simulation(load_scenario(CO2_FAIL))
    r.run(10)
    hr0 = r.sim.hemodynamics.heart_rate
    r.run(320)  # CO2 failure worsens at T+05:00
    hr_acid = r.sim.hemodynamics.heart_rate
    ph, _ = r.sim.acid_base()
    assert ph < 7.15 and hr_acid > hr0 + 15
    r.sim.apply_command(EcmoCircuitAction(action="exchange_oxygenator"))
    r.sim.apply_command(SetECMO(sweep_lpm=5.0))
    r.run(300)
    assert r.sim.hemodynamics.heart_rate < hr_acid - 10
