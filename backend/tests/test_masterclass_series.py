"""Advanced MCS device-selection masterclass, Modules I and II (Cases 1-9, staged cases).

Engine pieces they need: a post-MI ventricular septal rupture (shunt both ways, oximetry step-up, PA sat that misleads),
structural (flail) MR, acute aortic regurgitation, dynamic LVOT obstruction (worse with inotropes, emptier LV, less
afterload), a start-ECMO command, and stage events that place or remove devices during a time jump. Each case has a
staged debrief item that walks the answer key stage by stage.
"""

from __future__ import annotations

import pytest

from app.ai.masterclass import SYNTHESIS
from app.ai.rubrics import rubric_for
from app.engine.labs_and_oxygenation import oximetry_run
from app.engine.mcs_coupling import MCSSimulation
from app.engine.scenario_loader import load_definition, validate_scenario_physics
from app.models.commands import InitiateECMO, InsertLVVent, SetECMO, SetInfusion, SetPatient
from app.models.scenario import ParameterChange
from app.scenarios.loader import build_simulation, load_scenario

CASES = (
    "device_selection_post_mi_vsd_ecpella",
    "device_selection_papillary_rupture_mr",
    "device_selection_myocarditis_wean",
    "device_selection_massive_pe",
    "device_selection_aortic_root_failure",
    "device_selection_severe_ai",
    "device_selection_lvot_obstruction",
    "device_selection_pah_rv_failure",
    "device_selection_transplant_pgd",
)

pytestmark = pytest.mark.variability


def _run(sid: str, seconds: float):  # noqa: ANN202 - ScenarioRunner
    r = build_simulation(load_scenario(sid))
    r.run(seconds)
    return r


def _mean(r, seconds: int, attr) -> float:  # noqa: ANN001
    vals = []
    for _ in range(seconds):
        r.run(1)
        vals.append(attr(r.sim))
    return sum(vals) / len(vals)


@pytest.mark.parametrize("sid", CASES)
def test_case_validates_and_has_a_staged_debrief_item(sid: str) -> None:
    defn = load_definition(sid)
    assert defn is not None
    assert validate_scenario_physics(defn).ok
    staged = [i for i in rubric_for(sid) if i.id.endswith("_staged")]
    assert len(staged) == 1
    assert any(e.description.startswith("Stage 2") for e in defn.events)


def test_vsd_shows_an_oximetry_step_up_and_a_misleading_pa_sat() -> None:
    r = _run(CASES[0], 60)
    o = oximetry_run(r.sim)
    assert r.sim.vsd_lr_lpm > 1.5
    assert o["step_up_ra_to_pa"] >= 10 and o["qp_qs"] > 1.4
    assert r.sim.pa_catheter_so2 * 100 > r.sim.gas.svo2 * 100 + 8  # the PA sat looks reassuring


def test_mitral_and_aortic_lesions_cut_forward_flow_and_raise_the_wedge() -> None:
    base = MCSSimulation()
    base.run(40)
    co0, wedge0 = base.hemodynamics.total_systemic_flow, base.hemodynamics.pcwp
    mr = MCSSimulation()
    mr.apply_command(SetPatient(structural_mr=1.0))
    mr.run(40)
    assert mr.hemodynamics.pcwp > wedge0 + 5 and mr.hemodynamics.total_systemic_flow < co0
    ai = MCSSimulation()
    ai.apply_command(SetPatient(aortic_regurgitation=1.0))
    ai.run(40)
    assert ai.ar_lpm > 1.0 and ai.hemodynamics.pulse_pressure > base.hemodynamics.pulse_pressure


def test_va_ecmo_raises_the_wedge_in_severe_ai() -> None:
    r = _run(CASES[5], 25)
    before = _mean(r, 20, lambda s: s.hemodynamics.pcwp)
    r.sim.apply_command(InitiateECMO(mode="VA", rpm=3700))
    r.run(40)
    after = _mean(r, 20, lambda s: s.hemodynamics.pcwp)
    assert after > before + 5


def _gradient(s: MCSSimulation) -> float:
    return s.hemodynamics.lvot_gradient


def test_vsd_reversal_overnight_desaturates_the_right_radial() -> None:
    r = _run(CASES[0], 1)
    t3 = next(e.trigger_time_sec for e in load_definition(CASES[0]).events if e.description.startswith("Stage 3"))
    r.run(t3 + 90 - 1)
    upper = _mean(r, 20, lambda s: 100 * s.gas.spo2_upper)
    lower = _mean(r, 20, lambda s: 100 * s.gas.spo2_lower)
    assert r.sim.vsd_rl_lpm > 1.0 and 75 < upper < 87 and lower > 92


def test_aortic_root_stage3_over_venting_drops_the_wedge_to_single_digits() -> None:
    r = _run(CASES[4], 300)
    r.sim.apply_command(InsertLVVent(site="lv_apex", size_fr=20, open_pct=50))
    r.run(330)  # Stage 3 at T+08:40 opens the vent wide overnight
    assert _mean(r, 20, lambda s: s.hemodynamics.pcwp) < 9
    assert r.sim.hemodynamics.aortic_valve_closed


def test_lvot_obstruction_inotrope_off_lowers_the_gradient_and_the_wedge() -> None:
    """Stopping the inotrope relieves the dynamic obstruction: the gradient and the filling pressure
    both fall. The mean arterial pressure is not the readout here, because relieving the obstruction
    and losing the inotropy pull it in opposite directions (and this patient's pressure oscillates
    over the following minutes); the wedge is what the bedside team sees improve."""
    r = _run(CASES[6], 60)
    pcwp = lambda s: s.hemodynamics.pcwp  # noqa: E731
    g0, map0, w0 = _mean(r, 20, _gradient), _mean(r, 20, lambda s: s.hemodynamics.mean_arterial_pressure), _mean(r, 20, pcwp)
    assert g0 > 60
    r.sim.apply_command(SetInfusion(drug="dobutamine", rate=0))
    r.run(60)
    g1, map1, w1 = _mean(r, 20, _gradient), _mean(r, 20, lambda s: s.hemodynamics.mean_arterial_pressure), _mean(r, 20, pcwp)
    assert g1 < g0 - 10
    assert w1 < w0 - 2
    assert map1 > map0 - 2  # no collapse from the lost inotropy


def test_lvot_balloon_pump_raises_the_gradient_and_wedge_and_drops_map() -> None:
    r = _run(CASES[6], 240)
    g0, map0, w0 = _mean(r, 20, _gradient), _mean(r, 20, lambda s: s.hemodynamics.mean_arterial_pressure), r.sim.hemodynamics.pcwp
    r.run(100)  # Stage 2 at T+04:40 places a balloon pump
    assert r.sim.iabp is not None
    g1, map1 = _mean(r, 20, _gradient), _mean(r, 20, lambda s: s.hemodynamics.mean_arterial_pressure)
    assert g1 > g0 + 15 and map1 < map0 - 5 and r.sim.hemodynamics.pcwp > w0 + 2


def test_lvot_ecmo_over_drainage_brings_the_gradient_back_and_easing_relieves_it() -> None:
    r = _run(CASES[6], 670)  # Stage 3 (T+08:40) on ECMO ~3.5-4 L/min
    g3 = _mean(r, 20, _gradient)
    r.run(50)  # Stage 4 (T+11:40) pushes ECMO to ~5 L/min
    g4 = _mean(r, 20, _gradient)
    assert 30 < g3 < 55 and g4 > g3 + 25
    r.sim.apply_command(SetECMO(rpm=3500))
    r.run(40)
    assert _mean(r, 20, _gradient) < g4 - 25


def test_initiate_ecmo_command_starts_va_and_refuses_a_second_circuit() -> None:
    sim = MCSSimulation()
    sim.run(5)
    sim.apply_command(InitiateECMO(mode="VA", rpm=3500, return_site="central"))
    sim.run(20)
    assert sim.ecmo is not None and sim.ecmo.flow_lpm > 2
    with pytest.raises(ValueError):
        sim.apply_command(InitiateECMO(mode="VA", rpm=3500))


def test_stage_events_place_and_remove_devices() -> None:
    r = _run(CASES[6], 300)  # Stage 2 at T+04:40 places a balloon pump
    assert r.sim.iabp is not None
    ParameterChange(parameter="start_iabp", value=True)
    with pytest.raises(ValueError):
        ParameterChange(parameter="remove_device", value="heart")


def _session(sid: str, trends: list[dict], actions: list[dict], events: list[dict]) -> dict:
    return {"scenario_id": sid, "duration_s": trends[-1]["t_s"], "trends": trends, "actions": actions, "breaches": [], "diagnostics": [],
            "communications": [], "scenario_events": events, "command_log": []}


def _act(t: float, ctype: str, **command: object) -> dict:
    return {"t_s": t, "t": f"T+{int(t // 60):02d}:{int(t % 60):02d}", "command_type": ctype, "command": {"type": ctype, **command},
            "delta": {}, "actor": {"name": "Dr Test", "role": "attending", "kind": "human"}}


def _grade(sid: str, session: dict) -> tuple[str, list[str]]:
    item = next(i for i in rubric_for(sid) if i.id.endswith("_staged"))
    return item.evaluate(session, {})


def _rows() -> list[dict]:
    return [{"t_s": t, "map": 60, "cvp": 12, "pcwp": 25, "pa_sys": 40, "pa_dia": 25, "pulse_pressure": 10, "total_flow": 3.0, "svo2": 50,
             "lactate": 5.0} for t in range(0, 1300, 5)]


def test_pe_item_flags_an_rvad_into_the_clot_and_rewards_ecmo_then_oxy_rvad() -> None:
    sid = CASES[3]
    events = [{"t_s": 240.0, "note": "Stage 2: on VA-ECMO"}, {"t_s": 540.0, "note": "Stage 3: embolectomy"},
              {"t_s": 820.0, "note": "Stage 4: reperfusion"}]
    good = [_act(120, "initiate_ecmo", mode="VA"), _act(600, "insert_temporary_vad", config="RVAD"),
            _act(900, "set_temporary_vad", vad="rvad", oxygenator=True)]
    status, ev = _grade(sid, _session(sid, _rows(), good, events))
    assert status == "pass"
    assert any(e.startswith("Stage 4") for e in ev) and ev[-1] == SYNTHESIS
    status, ev = _grade(sid, _session(sid, _rows(), [_act(120, "insert_temporary_vad", config="RVAD")], events))
    assert status == "partial" and any("78 mmHg" in e for e in ev)


def test_pgd_item_wants_heart_rate_not_more_rvad_flow() -> None:
    sid = CASES[8]
    events = [{"t_s": 260.0, "note": "Stage 2: central ECMO"}, {"t_s": 1040.0, "note": "Stage 6: bradycardia"}]
    base = [_act(120, "initiate_ecmo", mode="VA"), _act(300, "insert_lv_vent", site="rspv_lv")]
    paced = base + [_act(1080, "connect_pacemaker")]
    assert _grade(sid, _session(sid, _rows(), paced, events))[0] == "pass"
    pushed = base + [_act(1080, "set_temporary_vad", vad="rvad", speed_rpm=3800)]
    status, ev = _grade(sid, _session(sid, _rows(), pushed, events))
    assert status == "partial" and any("floods the lungs" in e for e in ev)
