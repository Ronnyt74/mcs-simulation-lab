"""Device-selection teaching series (from a clinician's tutoring answer keys).

Case A: post-cardiotomy central VA-ECMO after a new bioprosthetic AVR with LV distension; the right unloading choice is a
surgical LA/LV vent into the venous line (not a transvalvular pump across the fresh valve, not an IABP, not a second
transseptal pump), titrated to adequate rather than total decompression.
Case B: temporary RVAD at ~4 L/min with a failing LV; device flow is not systemic flow, more RVAD flow floods the lungs,
and a temporary LVAD (BiVAD) fixes the bottleneck with the CVP roughly unchanged.
Case C: VV-ECMO O2 content vs oxygenator O2 transfer vs systemic DO2 vs VO2; a hyperdynamic septic phase lowers SaO2
(smaller Q_ECMO / CO) while DO2 rises.

The tests check that each file passes the physics validator, that the engine shows the numbers the callouts quote, and
that the computed debrief item grades the key decision.
"""

from __future__ import annotations

import pytest

from app.ai.rubrics import rubric_for
from app.engine.circulation import CirculationParams
from app.engine.scenario_loader import load_definition, validate_scenario_physics
from app.models.commands import (
    InsertLVVent,
    InsertTemporaryVAD,
    OrderLabPanel,
    SetECMO,
    SetInfusion,
    SetLVVent,
    SetTemporaryVAD,
)
from app.scenarios.loader import build_simulation, load_scenario

VENT = "device_selection_postcardiotomy_lv_vent"
BIVAD = "device_selection_rvad_failing_lv_bivad"
O2 = "vv_ecmo_oxygen_content_transfer_delivery"
SERIES = (VENT, BIVAD, O2)

# Calibrated on the app patient, who has physiological variability switched on.
pytestmark = pytest.mark.variability


def _mean(r, seconds: int, attr) -> float:  # noqa: ANN001 - ScenarioRunner, callable
    vals = []
    for _ in range(seconds):
        r.run(1)
        vals.append(attr(r.sim))
    return sum(vals) / len(vals)


def _av_open_fraction(r, seconds: int) -> float:  # noqa: ANN001
    return _mean(r, seconds, lambda s: 0.0 if s.hemodynamics.aortic_valve_closed else 1.0)


@pytest.mark.parametrize("sid", SERIES)
def test_series_cases_pass_physics_validation_and_have_debrief_items(sid: str) -> None:
    defn = load_definition(sid)
    assert defn is not None
    report = validate_scenario_physics(defn)
    assert report.ok, report
    ids = {i.id for i in rubric_for(sid)}
    assert len(ids) >= 6


def test_functional_mr_is_off_by_default() -> None:
    assert CirculationParams().functional_mr == 0.0


# ------------------------------------------------------------------ Case A: surgical vent after a new AVR
def test_postcardiotomy_lv_distends_on_good_ecmo_flow() -> None:
    r = build_simulation(load_scenario(VENT))
    r.run(90)
    h, s = r.sim.hemodynamics, r.sim
    pcwp = _mean(r, 20, lambda x: x.hemodynamics.pcwp)
    assert pcwp > 26
    assert 4.2 < s.ecmo.flow_lpm < 5.0 and 64 < h.mean_arterial_pressure < 85
    assert 63 < 100 * s.gas.svo2 < 72 and s.lactate < 5.8  # perfused: lactate already falling
    assert _av_open_fraction(r, 20) < 0.9  # the valve does not open every beat


def test_la_vent_lowers_wedge_and_lv_size_and_over_venting_shuts_the_valve() -> None:
    r = build_simulation(load_scenario(VENT))
    r.run(60)
    # The valve opens on only a minority of beats while the LV is distended. Beat-to-beat variability makes a short
    # window noisy, so both windows here are 40 s.
    open_distended = _av_open_fraction(r, 40)
    lvedv0 = r.sim.hemodynamics.lvedv
    r.sim.apply_command(InsertLVVent(site="la", size_fr=28, open_pct=40))
    r.run(100)
    pcwp = _mean(r, 20, lambda x: x.hemodynamics.pcwp)
    assert pcwp < 20
    assert r.sim.hemodynamics.lvedv < lvedv0 - 20  # LA vent: less LV preload and less functional MR
    open_vented = _av_open_fraction(r, 40)  # decompressed LV recovers and ejects again
    assert open_vented > open_distended + 0.2 and open_vented > 0.4
    r.sim.apply_command(SetLVVent(open_pct=100))
    r.sim.apply_command(SetECMO(rpm=4300))
    r.run(60)
    assert _mean(r, 30, lambda x: x.hemodynamics.pcwp) < 9  # over-vented: wedge in single digits
    assert _av_open_fraction(r, 30) < 0.1
    r.sim.apply_command(SetLVVent(open_pct=40))
    r.sim.apply_command(SetECMO(rpm=3800))
    r.run(60)
    assert _mean(r, 20, lambda x: x.hemodynamics.pcwp) > 12  # easing off lets the LA refill


# ------------------------------------------------------------------ Case B: RVAD with a failing LV
def test_rvad_alone_leaves_shock_and_more_rvad_flow_floods_the_lungs() -> None:
    r = build_simulation(load_scenario(BIVAD))
    r.run(60)
    h = r.sim.hemodynamics
    assert 3.6 < r.sim.rvad.flow_lpm < 4.3
    assert h.mean_arterial_pressure < 64 and 8 < h.cvp < 12
    assert _mean(r, 20, lambda x: x.hemodynamics.pcwp) > 24
    assert 100 * r.sim.gas.svo2 < 55
    r.sim.apply_command(SetTemporaryVAD(vad="rvad", speed_rpm=3800))
    r.run(80)
    assert r.sim.hemodynamics.pcwp > 40
    assert r.sim.gas.spo2_upper < 0.95  # pulmonary oedema event


def test_adding_a_temporary_lvad_unloads_the_left_heart_with_cvp_controlled() -> None:
    r = build_simulation(load_scenario(BIVAD))
    r.run(60)
    cvp0 = r.sim.hemodynamics.cvp
    map0 = r.sim.hemodynamics.mean_arterial_pressure
    svo2_0 = r.sim.gas.svo2
    r.sim.apply_command(InsertTemporaryVAD(config="LVAD", speed_rpm=3000, inflow_site="la"))
    r.run(120)
    assert _mean(r, 30, lambda x: x.hemodynamics.pcwp) < 17
    h = r.sim.hemodynamics
    assert h.mean_arterial_pressure > map0 + 5 and r.sim.gas.svo2 > svo2_0 + 0.04
    assert h.cvp < cvp0 + 4.5 and h.cvp < 15


# ------------------------------------------------------------------ Case C: VV-ECMO oxygen math
def _o2(sim) -> dict:  # noqa: ANN001
    gas = sim.labs.sample(sim, "ecmo_circuit_gas")
    ot = sim.labs.sample(sim, "oxygen_transport")
    return {"xfer": gas["o2_transfer_ml_min"], "do2": ot["do2i"] * ot["bsa"], "q": ot["q_total"], "sao2": ot["sao2"]}


def test_oxygenator_transfer_is_a_fraction_of_delivery_and_sepsis_drops_sao2_not_do2() -> None:
    r = build_simulation(load_scenario(O2))
    r.run(100)
    sim = r.sim
    b = _o2(sim)
    assert 0.6 < sim.ecmo.flow_lpm / b["q"] < 0.75
    assert b["sao2"] > 0.9 and 215 < b["xfer"] < 265
    assert 650 < b["do2"] < 850
    r.run(100)  # septic, hyperdynamic at T+02:30
    a = _o2(sim)
    assert a["q"] > 8.5 and sim.ecmo.flow_lpm / a["q"] < 0.5
    assert a["sao2"] < 0.84
    assert a["do2"] > b["do2"] + 100


# ------------------------------------------------------------------ computed debrief items
def _session(sid: str, trends: list[dict], actions: list[dict], events: list[dict] | None = None) -> dict:
    return {"scenario_id": sid, "duration_s": trends[-1]["t_s"], "trends": trends, "actions": actions, "breaches": [], "diagnostics": [],
            "communications": [], "scenario_events": events or [], "command_log": []}


def _act(t: float, ctype: str, **command: object) -> dict:
    return {"t_s": t, "t": f"T+{int(t // 60):02d}:{int(t % 60):02d}", "command_type": ctype, "command": {"type": ctype, **command},
            "delta": {k: {"from": None, "to": v} for k, v in command.items()}, "actor": {"name": "Dr Test", "role": "attending", "kind": "human"}}


def _grade(sid: str, item_id: str, session: dict) -> tuple[str, list[str]]:
    return next(i for i in rubric_for(sid) if i.id == item_id).evaluate(session, {})


def _vent_rows(pcwp_after: float, av_open: bool) -> list[dict]:
    pre = [{"t_s": t, "map": 74, "svo2": 68, "lactate": 5.3, "ecmo_flow": 4.5, "pcwp": 33, "pulse_pressure": 1, "native_av_co": 0.2}
           for t in range(0, 120)]
    post = [{"t_s": t, "map": 85, "svo2": 78, "lactate": 4.8, "ecmo_flow": 4.9, "pcwp": pcwp_after, "pulse_pressure": 5 if av_open else 0,
             "native_av_co": 1.0 if av_open else 0.0} for t in range(120, 400)]
    return pre + post


def test_vent_item_rewards_a_titrated_vent_and_flags_over_venting_and_the_wrong_device() -> None:
    vent = [_act(110, "insert_lv_vent", site="la", size_fr=24, open_pct=40)]
    status, ev = _grade(VENT, "lv_vent_choice_titration", _session(VENT, _vent_rows(17, True), vent))
    assert status == "pass" and any("Dial 2" in e for e in ev)
    status, ev = _grade(VENT, "lv_vent_choice_titration", _session(VENT, _vent_rows(6, False), vent))
    assert status == "partial" and any("Over-vented" in e for e in ev)
    status, ev = _grade(VENT, "lv_vent_choice_titration", _session(VENT, _vent_rows(17, True), [_act(110, "insert_impella", model="CP", p_level=6)]))
    assert status == "missed" and any("bioprosthesis" in e for e in ev)
    status, _ = _grade(VENT, "lv_vent_choice_titration",
                       _session(VENT, _vent_rows(17, True), [_act(110, "insert_temporary_vad", config="LVAD", cannula="LA_FA_Transseptal")]))
    assert status == "partial"


def test_bivad_item_flags_rvad_speed_up_and_a_climbing_cvp() -> None:
    base = [{"t_s": t, "cvp": 10, "pcwp": 28, "map": 61, "total_flow": 4.0, "svo2": 51, "lactate": 2.5} for t in range(0, 200)]
    good = [{"t_s": t, "cvp": 11, "pcwp": 13, "map": 72, "total_flow": 4.5, "svo2": 60, "lactate": 2.3} for t in range(200, 500)]
    bad = [{"t_s": t, "cvp": 20, "pcwp": 13, "map": 68, "total_flow": 4.4, "svo2": 58, "lactate": 2.4} for t in range(200, 500)]
    lvad = _act(190, "insert_temporary_vad", config="LVAD", speed_rpm=3000, inflow_site="la")
    status, ev = _grade(BIVAD, "bivad_bottleneck", _session(BIVAD, base + good, [lvad]))
    assert status == "pass" and any("CVP 10 -> 11" in e for e in ev)
    assert _grade(BIVAD, "bivad_bottleneck", _session(BIVAD, base + bad, [lvad]))[0] == "partial"
    up = _act(60, "set_temporary_vad", vad="rvad", speed_rpm=3800)
    assert _grade(BIVAD, "bivad_bottleneck", _session(BIVAD, base + good, [up, lvad]))[0] == "partial"
    assert _grade(BIVAD, "bivad_bottleneck", _session(BIVAD, base, []))[0] == "missed"


def test_vv_item_shows_the_three_numbers_and_the_esmolol_cost() -> None:
    def row(t: float, q: float, spo2: float, svo2: float) -> dict:
        return {"t_s": t, "total_flow": q, "ecmo_flow": 4.0, "spo2": spo2, "svo2": svo2, "hgb": 10.0, "pre_sat": 64.0, "post_sat": 100.0,
                "lactate": 1.4, "recirculation": 0.05}
    trends = [row(t, 6.0, 92, 62) for t in range(0, 150)] + [row(t, 9.5, 79, 55) for t in range(150, 300)]
    trends += [row(t, 7.0, 84, 52) for t in range(300, 500)]
    ev_list = [{"t_s": 150.0, "t": "T+02:30", "note": "Septic, hyperdynamic: fever"}]
    status, ev = _grade(O2, "vv_o2_three_numbers", _session(O2, trends[:300], [], ev_list))
    assert status == "pass"
    assert any("oxygenator transfer ~193 mL/min" in e and "DO2 740" in e for e in ev)
    status, ev = _grade(O2, "vv_o2_three_numbers", _session(O2, trends, [_act(299, "set_infusion", drug="esmolol", rate=100)], ev_list))
    assert status == "partial" and any("DO2" in e and "->" in e for e in ev)


def test_orders_used_by_the_cases_validate() -> None:
    OrderLabPanel(panel="oxygen_transport")
    SetInfusion(drug="esmolol", rate=50)
