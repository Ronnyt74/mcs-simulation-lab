"""VV-ECMO oxygenation teaching cases: oxygenator rated flow, parallel oxygenators, mixing (Qecmo/CO),
haemoglobin, membrane failure below rated flow, and sweep vs blood flow for CO2.

The numbers in the case files come from a clinician's worked examples; these tests check the engine
reproduces them closely and that the physics behind each teaching point holds.
"""

from __future__ import annotations

import pytest

from app.ai.debriefer import deterministic_report
from app.ai.rubrics import rubric_for
from app.engine.devices.va_vv_ecmo import CONDUCTANCE_PER_RATED_LPM, ECMOCircuit, ECMOMode, exchanger_outlet_po2
from app.engine.oxygenation import content, saturation
from app.engine.scenario_loader import load_definition, validate_scenario_physics
from app.engine.sim_runner import TICK_HZ, SimRunner
from app.models.commands import EcmoCircuitAction, SetECMO, SetPatient, TransfuseBloodProduct
from app.models.timeline import Actor
from app.scenarios.loader import build_simulation, load_scenario

EVOLVING = "vv_ecmo_oxygenation_limits"
FAILURE = "preset_vv_oxygenator_failure"
HYPERCAPNIA = "preset_vv_hypercapnia_sweep"


def _po2_for_sat(sat: float) -> float:
    lo, hi = 1.0, 200.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if saturation(mid) < sat else (lo, mid)
    return 0.5 * (lo + hi)


def _post_sat(flow: float, hb: float, sat_in: float, rated: float = 7.0) -> float:
    out = exchanger_outlet_po2(_po2_for_sat(sat_in), hb, flow, CONDUCTANCE_PER_RATED_LPM * rated, 450.0)
    return saturation(out)


def _circuit(flow_lpm: float, n_oxygenators: int = 1) -> ECMOCircuit:
    e = ECMOCircuit(ECMOMode.VV, rpm=3000, sweep_lpm=4.0)
    if n_oxygenators == 2:
        e.add_parallel_oxygenator()
        e.exchange_remaining_s = 0.0
    e.mean_flow = flow_lpm * 1000.0 / 60.0
    return e


# ------------------------------------------------------------------ oxygenator rated flow
def test_rated_flow_is_the_iso_reference_point() -> None:
    """Rated flow = the flow at which a clean membrane takes Hb 12 g/dL blood from 65% to 95%."""
    assert _post_sat(7.0, 12.0, 0.65) == pytest.approx(0.95, abs=0.003)
    assert _post_sat(3.5, 12.0, 0.65, rated=3.5) == pytest.approx(0.95, abs=0.003)


def test_post_oxygenator_saturation_falls_above_rated_flow() -> None:
    """Case 3: pre-oxygenator 65%, Hb 10, rated ~7 L/min: 5 -> ~100%, 6 -> ~99%, 7 -> 96-99%, beyond it keeps falling."""
    sats = {q: _post_sat(q, 10.0, 0.65) for q in (4.5, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0)}
    assert sats[4.5] > 0.999 and sats[5.0] > 0.998
    assert sats[6.0] > 0.99
    assert 0.96 <= sats[7.0] <= 0.995
    assert sats[8.0] < sats[7.0] < sats[6.0]
    assert sats[10.0] < 0.93
    # Post-oxygenator PO2 falls before the saturation does (transit time).
    po2 = [exchanger_outlet_po2(_po2_for_sat(0.65), 10.0, q, CONDUCTANCE_PER_RATED_LPM * 7.0, 450.0) for q in (4.5, 6.0, 7.0, 9.0)]
    assert po2 == sorted(po2, reverse=True) and po2[0] > 350 and po2[-1] < 100


def test_parallel_oxygenators_split_flow_and_restore_saturation_above_rated() -> None:
    hb, pre = 10.0, _po2_for_sat(0.65)
    one, two = _circuit(9.0), _circuit(9.0, 2)
    assert two.flow_per_oxygenator_lpm == pytest.approx(4.5, abs=0.01)
    assert two.membrane_resistance == pytest.approx(one.membrane_resistance / 2.0)
    assert saturation(one.post_oxygenator_po2(pre, hb)) < 0.95
    assert saturation(two.post_oxygenator_po2(pre, hb)) > 0.999


def test_second_oxygenator_adds_little_when_post_saturation_is_already_100() -> None:
    """Case 4 trap: at 6 L/min through a 7 L/min membrane, a second one cannot saturate Hb beyond 100%."""
    hb, pre = 10.0, _po2_for_sat(0.70)
    c1 = content(_circuit(6.0).post_oxygenator_po2(pre, hb), hb)
    c2 = content(_circuit(6.0, 2).post_oxygenator_po2(pre, hb), hb)
    assert saturation(_circuit(6.0).post_oxygenator_po2(pre, hb)) > 0.998
    assert 0.0 <= c2 - c1 < 0.5  # mL O2/dL: dissolved O2 only
    # ...whereas above rated flow the second oxygenator adds real oxygen content.
    pre_low = _po2_for_sat(0.65)
    assert content(_circuit(9.0, 2).post_oxygenator_po2(pre_low, hb), hb) - content(_circuit(9.0).post_oxygenator_po2(pre_low, hb), hb) > 0.8


def test_hb_sets_membrane_o2_transfer_at_the_same_flow_and_saturations() -> None:
    """Case 5: 4.5 L/min, pre 70%, post 100%: ~217 mL/min at Hb 10 and ~181 at Hb 8 (dissolved O2 at PO2 40 / 300)."""
    def transfer(hb: float) -> float:
        return 4.5 * (content(300.0, hb) - (1.34 * hb * 0.70 + 0.003 * 40.0)) * 10.0

    assert transfer(10.0) == pytest.approx(217, abs=6)
    assert transfer(8.0) == pytest.approx(181, abs=6)


# ------------------------------------------------------------------ the three case files
@pytest.mark.parametrize("sid", [EVOLVING, FAILURE, HYPERCAPNIA])
def test_case_files_pass_the_physics_validator(sid: str) -> None:
    report = validate_scenario_physics(load_definition(sid))
    assert report.ok, report.errors


def _sample(sim) -> dict:  # noqa: ANN001
    g, e, h = sim.gas, sim.ecmo, sim.hemodynamics
    gas = sim.labs.sample(sim, "ecmo_circuit_gas")
    return {"flow": e.flow_lpm, "co": h.total_systemic_flow, "sao2": 100 * g.spo2_upper, "pao2": g.po2_upper,
            "pre": 100 * saturation(g.pre_oxy_po2), "post": 100 * saturation(g.post_oxy_po2), "post_po2": g.post_oxy_po2,
            "pre_po2": g.pre_oxy_po2, "paco2": g.paco2, "transfer": gas["o2_transfer_ml_min"], "delta_p": e.transmembrane_pressure}


@pytest.fixture(scope="module")
def evolving_run() -> dict:
    """An 'ideal' team: flow up early, more flow after the septic surge, second oxygenator once above rated flow, then blood."""
    r = build_simulation(load_scenario(EVOLVING))
    sim = r.sim
    out: dict = {}
    r.run(60)
    out["stage1"] = _sample(sim)
    sim.apply_command(SetECMO(rpm=3900))
    r.run(200)
    out["flow_up"] = _sample(sim)
    r.run(60)  # septic surge at T+05:00
    out["sepsis"] = _sample(sim)
    sim.apply_command(SetECMO(rpm=5000))
    r.run(60)
    out["above_rated"] = _sample(sim)
    sim.apply_command(EcmoCircuitAction(action="add_parallel_oxygenator"))
    r.run(80)
    out["two_oxygenators"] = _sample(sim)
    r.run(900 - r.elapsed - 2)
    out["before_hb"] = {**_sample(sim), "do2i": sim.labs.transport.do2i, "hb": sim.labs.hemoglobin}
    r.run(60)
    out["after_hb"] = {**_sample(sim), "do2i": sim.labs.transport.do2i, "hb": sim.labs.hemoglobin}
    sim.apply_command(TransfuseBloodProduct(product="prbc", units=2))
    r.run(90)
    out["transfused"] = {**_sample(sim), "do2i": sim.labs.transport.do2i, "hb": sim.labs.hemoglobin}
    out["fired"] = [f.note for f in r.fired]
    return out


def test_case1_mixing_problem_numbers(evolving_run: dict) -> None:
    """4.5 L/min, Hb 10, pre ~70%, post 100% / PO2 ~300-420, patient SaO2 ~85%, PaO2 ~55: the membrane is fine."""
    s = evolving_run["stage1"]
    assert s["flow"] == pytest.approx(4.5, abs=0.15)
    assert 67 <= s["pre"] <= 74 and s["post"] >= 99.9 and 300 <= s["post_po2"] <= 440
    assert 83 <= s["sao2"] <= 88.5 and 48 <= s["pao2"] <= 58
    assert 200 <= s["transfer"] <= 245  # ~217 mL/min in the worked example
    assert s["flow"] / s["co"] < 0.5


def test_more_blood_flow_not_more_gas_fixes_mixing(evolving_run: dict) -> None:
    s1, s2 = evolving_run["stage1"], evolving_run["flow_up"]
    assert s2["flow"] / s2["co"] >= 0.6 and s2["sao2"] > s1["sao2"] + 6


def test_case2_hyperdynamic_sepsis_outruns_the_flow_ratio(evolving_run: dict) -> None:
    s = evolving_run["sepsis"]
    assert s["co"] >= 11.5 and 0.5 <= s["flow"] / s["co"] <= 0.58  # ~6.5 / 12 = 0.54
    assert 79 <= s["sao2"] <= 86 and s["post"] >= 99


def test_case3_and_4_above_rated_flow_then_parallel_oxygenator(evolving_run: dict) -> None:
    over, two = evolving_run["above_rated"], evolving_run["two_oxygenators"]
    assert over["flow"] > 8.0 and over["post"] < 98.8 and over["post_po2"] < 150
    assert any(n.startswith("ECMO flow above the oxygenator's rated flow") for n in evolving_run["fired"])
    assert two["post"] > 99.8 and two["post_po2"] > 400
    assert two["sao2"] > over["sao2"] + 3


def test_case5_hb_drop_cuts_delivery_at_unchanged_flow(evolving_run: dict) -> None:
    b, a, t = evolving_run["before_hb"], evolving_run["after_hb"], evolving_run["transfused"]
    assert b["hb"] == pytest.approx(10.0, abs=0.3) and a["hb"] == pytest.approx(7.9, abs=0.2)
    assert a["flow"] == pytest.approx(b["flow"], abs=0.1) and a["post"] >= 99.5
    assert a["do2i"] < 0.85 * b["do2i"]
    assert a["pre"] < b["pre"] - 2  # the body extracts more from less haemoglobin
    assert t["hb"] > a["hb"] + 1.0 and t["do2i"] > a["do2i"] + 40


def test_case6_membrane_failing_well_below_rated_flow() -> None:
    r = build_simulation(load_scenario(FAILURE))
    r.run(40)
    s = _sample(r.sim)
    assert s["flow"] == pytest.approx(4.5, abs=0.3) and s["flow"] / r.sim.ecmo.rated_flow_lpm < 0.7  # ~64% of rated
    assert 30 <= s["pre_po2"] <= 42 and 80 <= s["post_po2"] <= 170  # was 40 / 420 three days ago; now 38 / 120
    assert s["delta_p"] > 80
    r.run(160)  # further clotting at T+03:00
    worse = _sample(r.sim)
    assert worse["post"] < 95 and worse["sao2"] < s["sao2"] - 5
    r.sim.apply_command(EcmoCircuitAction(action="exchange_oxygenator"))
    r.run(90)
    fixed = _sample(r.sim)
    assert fixed["post_po2"] > 380 and fixed["delta_p"] < 40 and fixed["sao2"] > 95


def test_case7_sweep_moves_co2_and_blood_flow_does_not() -> None:
    r = build_simulation(load_scenario(HYPERCAPNIA))
    r.run(40)
    s = _sample(r.sim)
    assert s["flow"] == pytest.approx(4.5, abs=0.15) and s["post"] >= 99.9
    assert 89.5 <= s["sao2"] <= 92.5 and 57 <= s["paco2"] <= 63
    r.sim.apply_command(SetECMO(rpm=3800))  # more blood flow, same sweep
    r.run(40)
    flow_up = _sample(r.sim)
    assert flow_up["flow"] > s["flow"] + 0.7 and abs(flow_up["paco2"] - s["paco2"]) < 3
    assert flow_up["sao2"] > s["sao2"]  # ...it is the oxygen lever
    r.sim.apply_command(SetECMO(rpm=3350, sweep_lpm=5.0))
    r.run(40)
    sweep5 = _sample(r.sim)
    r.sim.apply_command(SetECMO(sweep_lpm=7.0))
    r.run(40)
    sweep7 = _sample(r.sim)
    assert s["paco2"] - sweep5["paco2"] > 15 and sweep5["paco2"] - sweep7["paco2"] > 6
    assert abs(sweep7["sao2"] - s["sao2"]) < 1.5


def test_fever_raises_o2_use_and_co2_production() -> None:
    r = build_simulation(load_scenario(HYPERCAPNIA))
    r.run(30)
    s = _sample(r.sim)
    r.sim.apply_command(SetPatient(metabolic_rate=1.5))
    r.run(40)
    hot = _sample(r.sim)
    assert hot["paco2"] > s["paco2"] + 15 and hot["sao2"] < s["sao2"] - 3


# ------------------------------------------------------------------ debrief items
def _drill_session(sid: str, script: dict[int, object], seconds: int) -> dict:
    room = SimRunner(f"t-{sid}", sid)
    # A named clinician, not the system actor: the debrief only credits work a human (or the AI covering a role) did.
    actor = Actor(name="Dr Vega", role="attending")
    for tick in range(seconds * TICK_HZ):
        if tick % TICK_HZ == 0 and tick // TICK_HZ in script:
            room.apply(script[tick // TICK_HZ], actor)  # type: ignore[arg-type]
        room.tick()
    return room.end_session()


def test_hypercapnia_drill_debrief_rewards_sweep_and_flags_needless_oxygenator() -> None:
    good = _drill_session(HYPERCAPNIA, {20: SetECMO(sweep_lpm=4.0), 50: SetECMO(sweep_lpm=5.0)}, 200)
    items = {c.id: c for c in deterministic_report(good).critical_actions}
    assert items["raise_sweep"].status == "pass" and items["paco2_corrected"].status == "pass"
    assert items["no_overcorrection"].status == "pass" and items["vv_co2_sweep_first"].status == "pass"
    assert items["no_needless_second_oxygenator"].status == "pass"

    bad = _drill_session(HYPERCAPNIA, {20: SetECMO(rpm=3700), 60: EcmoCircuitAction(action="add_parallel_oxygenator"),
                                       120: SetECMO(sweep_lpm=10.0)}, 200)
    items = {c.id: c for c in deterministic_report(bad).critical_actions}
    assert items["vv_co2_sweep_first"].status == "partial"
    assert items["no_needless_second_oxygenator"].status == "missed"
    assert items["no_overcorrection"].status == "missed"


def _trend(t: float, **kw: float) -> dict:
    return {"t_s": t, "spo2": 85, "rated_flow": 7.0, "oxygenators": 1, **kw}


def _session(sid: str, trends: list[dict], actions: list[dict], events: list[dict] | None = None) -> dict:
    return {"scenario_id": sid, "duration_s": trends[-1]["t_s"], "trends": trends, "actions": actions, "breaches": [], "diagnostics": [],
            "communications": [], "scenario_events": events or [], "command_log": []}


def _act(t: float, ctype: str, **command: object) -> dict:
    return {"t_s": t, "t": f"T+{int(t // 60):02d}:{int(t % 60):02d}", "command_type": ctype, "command": {"type": ctype, **command},
            "delta": {k: {"from": None, "to": v} for k, v in command.items()}, "actor": {"name": "Dr Test", "role": "attending", "kind": "human"}}


def test_second_oxygenator_item_tells_right_reason_from_the_trap() -> None:
    item = next(i for i in rubric_for(EVOLVING) if i.id == "vv_second_oxygenator")
    trap = _session(EVOLVING, [_trend(t, ecmo_flow=6.0, flow_per_oxygenator=6.0, post_sat=100.0) for t in range(0, 200, 10)],
                    [_act(100, "ecmo_circuit_action", action="add_parallel_oxygenator")])
    status, ev = item.evaluate(trap, {})
    assert status == "missed" and any("already saturated" in e for e in ev)
    right = _session(EVOLVING, [_trend(t, ecmo_flow=8.8, flow_per_oxygenator=8.8, post_sat=97.9) for t in range(0, 200, 10)],
                     [_act(100, "ecmo_circuit_action", action="add_parallel_oxygenator")])
    assert item.evaluate(right, {})[0] == "pass"
    never = _session(EVOLVING, [_trend(t, ecmo_flow=8.8, flow_per_oxygenator=8.8, post_sat=97.9) for t in range(0, 400)], [])
    assert item.evaluate(never, {})[0] == "partial"


def test_hb_item_shows_the_o2_transfer_arithmetic() -> None:
    item = next(i for i in rubric_for(EVOLVING) if i.id == "vv_hb_transfusion")
    trends = [_trend(t, ecmo_flow=4.5, pre_sat=70.0 if t < 900 else 62.0, post_sat=100.0, hgb=10.0 if t < 900 else 7.9,
                     do2i=520 if t < 900 else 420, o2er=28 if t < 900 else 35) for t in range(800, 1200, 5)]
    ev_hb = [{"t_s": 900.0, "t": "T+15:00", "note": "Haemoglobin falls from 10 to about 8 (cannula-site oozing)"}]
    s = _session(EVOLVING, trends, [_act(1000, "transfuse_blood_product", product="prbc", units=2)], ev_hb)
    status, ev = item.evaluate(s, {})
    assert status == "pass"
    text = " ".join(ev)
    assert "about 181 to 143 mL/min" in text  # 4.5 x 1.34 x Hb x 0.30 x 10: Hb-bound share; dissolved O2 cancels
    # ...and why the loss hides: transfer recovers as venous saturation falls; the cost is DO2 / SvO2 / extraction.
    assert "climbed back to about 181 mL/min" in text and "VO2" in text  # 4.5 x 1.34 x 7.9 x 0.38 x 10 = 181
    assert "DO2I 520 -> 420" in text and "extraction 28% -> 35%" in text
