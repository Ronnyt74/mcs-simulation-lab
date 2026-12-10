"""Closed-loop lab engine: O2 transport equations, anaemia / low flow, transfusion, coags, haemolysis."""

import math

import pytest

from app.engine.labs_and_oxygenation import DO2I_CRITICAL, O2ER_CRITICAL, bsa_mosteller, oxygen_transport
from app.models.commands import (
    AdministerBolus,
    GiveVolume,
    InsertImpella,
    InjectFault,
    OrderLabPanel,
    SetECMO,
    SetInfusion,
    TransfuseBloodProduct,
)
from app.scenarios.loader import build_simulation, load_scenario


def _run(sid: str, seconds: float = 5.0):
    r = build_simulation(load_scenario(sid))
    r.run(seconds)
    return r, r.sim


def test_bedside_equations() -> None:
    # Hb 10, SaO2 98% / PaO2 90, SvO2 65% / PvO2 35, 5 L/min, BSA 2.0
    o = oxygen_transport(5.0, 10.0, 0.98, 90.0, 0.65, 35.0, 2.0)
    cao2 = 1.34 * 10 * 0.98 + 0.0031 * 90
    cvo2 = 1.34 * 10 * 0.65 + 0.0031 * 35
    assert math.isclose(o["cao2"], cao2)
    assert math.isclose(o["do2i"], 5.0 * cao2 * 10 / 2.0)
    assert math.isclose(o["vo2i"], 5.0 * (cao2 - cvo2) * 10 / 2.0)
    assert math.isclose(o["o2er"], (cao2 - cvo2) / cao2 * 100)
    assert math.isclose(bsa_mosteller(180, 80), 2.0)


def test_healthy_baseline_delivery_is_adequate() -> None:
    _, sim = _run("healthy_baseline")
    tr = sim.labs.transport
    assert tr is not None
    assert 450 < tr.do2i < 700 and tr.o2er < 35
    assert tr.q_total == pytest.approx(tr.q_native)
    assert tr.do2_vo2_ratio > 3


def test_severe_anaemia_drops_do2_raises_extraction_and_lactate_and_prbc_restores() -> None:
    r, sim = _run("healthy_baseline")
    # Haemodilution to Hb ~5 at a preserved circulating volume (isovolaemic exchange).
    sim.apply_command(GiveVolume(ml=-2900))
    sim.apply_command(AdministerBolus(fluid="albumin", ml=1000))
    for _ in range(2):
        sim.apply_command(AdministerBolus(fluid="albumin", ml=950))
    r.run(240)
    tr = sim.labs.transport
    assert sim.labs.hemoglobin < 6.0
    assert tr.do2i < DO2I_CRITICAL
    assert tr.o2er > O2ER_CRITICAL
    lactate_low_hb = sim.lactate
    assert lactate_low_hb > 2.0
    assert sim.hemodynamics.mean_arterial_pressure > 60  # occult: the pressure looks acceptable
    # pRBC: each unit raises Hb ~1 g/dL and restores delivery
    hb_before = sim.labs.hemoglobin
    sim.apply_command(TransfuseBloodProduct(product="prbc", units=4))
    r.run(5)
    assert sim.labs.hemoglobin - hb_before > 2.2  # ~0.6-1 g/dL per unit at this blood volume
    sim.apply_command(TransfuseBloodProduct(product="prbc", units=2))
    r.run(120)
    assert sim.labs.transport.do2i > DO2I_CRITICAL
    assert sim.labs.transport.o2er < O2ER_CRITICAL
    assert sim.lactate < lactate_low_hb + 0.5  # rise halted, clearing


def test_low_total_flow_drops_do2_and_flow_escalation_restores() -> None:
    r, sim = _run("ecpella_stemi_lv_distension_suction")  # akinetic LV: total flow is mostly pump flow
    sim.apply_command(SetECMO(rpm=2000))
    r.run(120)
    low = sim.labs.transport
    assert low.do2i < DO2I_CRITICAL and low.o2er > O2ER_CRITICAL
    lactate_low = sim.lactate
    sim.apply_command(SetECMO(rpm=4000))
    sim.apply_command(InsertImpella(model="CP", p_level=4))
    r.run(60)
    high = sim.labs.transport
    assert high.q_total > low.q_total + 1.5
    assert high.do2i > DO2I_CRITICAL and high.o2er < O2ER_CRITICAL
    assert high.q_total == pytest.approx(high.q_native + high.q_va_ecmo + high.q_impella + high.q_lvad)
    assert sim.lactate <= lactate_low + 0.2


def test_bleeding_and_crystalloid_dilute_haemoglobin_and_factors() -> None:
    r, sim = _run("healthy_baseline")
    hb0, plt0, fib0, inr0 = sim.labs.hemoglobin, sim.labs.platelets, sim.labs.fibrinogen, sim.labs.inr
    sim.apply_command(GiveVolume(ml=-1000))
    assert sim.labs.hemoglobin == pytest.approx(hb0, abs=0.05)  # acute bleed: concentration unchanged
    sim.apply_command(AdministerBolus(fluid="crystalloid", ml=1000))
    r.run(20)
    assert sim.labs.hemoglobin < hb0 - 1.5
    assert sim.labs.platelets < plt0 - 30 and sim.labs.fibrinogen < fib0 - 40 and sim.labs.inr > inr0 + 0.15
    fib = sim.labs.fibrinogen
    plt = sim.labs.platelets
    sim.apply_command(TransfuseBloodProduct(product="cryo", units=1))
    sim.apply_command(TransfuseBloodProduct(product="platelets", units=1))
    r.run(2)
    assert sim.labs.fibrinogen > fib + 15 and sim.labs.platelets > plt + 20


def test_heparin_and_bivalirudin_move_the_coagulation_panel() -> None:
    r, sim = _run("healthy_baseline")
    sim.apply_command(SetInfusion(drug="heparin", rate=18))
    r.run(1200)
    xa = sim.labs.anti_xa
    assert 0.3 <= xa <= 0.7
    assert 170 < sim.labs.act < 240 and sim.labs.aptt > 60
    sim.apply_command(SetInfusion(drug="heparin", rate=0))
    sim.apply_command(SetInfusion(drug="bivalirudin", rate=0.15))
    r.run(1500)
    assert sim.labs.anti_xa < 0.1  # direct thrombin inhibitor: anti-Xa does not see it
    assert sim.labs.aptt > 60 and sim.labs.act > 160


def test_impella_suction_causes_haemolysis() -> None:
    r, sim = _run("preset_impella_suction")
    pfhb0 = sim.labs.pfhb
    suction_s = 0.0
    for _ in range(180):
        r.run(1.0)
        suction_s += 1.0 if sim.impella.suction else 0.0
    assert suction_s > 100
    assert sim.labs.pfhb > 40 > pfhb0
    report = sim.labs.order(sim, "hemolysis_bmp", stat=True)
    assert report.values["pfhb"] > 40 and report.values["ldh"] > 280 and report.values["k"] > sim.labs.potassium - 0.5


def test_hit_drops_platelets() -> None:
    r, sim = _run("ecpella_shock")
    plt0 = sim.labs.platelets
    sim.apply_command(InjectFault(fault="hit"))
    r.run(900)
    assert sim.labs.platelets < 0.6 * plt0


def test_orders_turnaround_and_sites() -> None:
    r, sim = _run("harlequin_lv_recovery", 30)
    sim.apply_command(OrderLabPanel(panel="cbc"))
    cbc = sim.last_lab
    assert not cbc.resulted(sim.time) and sim.lab_report_out(cbc).values is None
    sim.apply_command(OrderLabPanel(panel="abg_radial"))
    right = sim.last_lab
    sim.apply_command(OrderLabPanel(panel="abg_left_radial"))
    left = sim.last_lab
    sim.apply_command(OrderLabPanel(panel="abg_femoral"))
    fem = sim.last_lab
    assert right.resulted(sim.time)
    assert right.values["pao2"] <= left.values["pao2"] <= fem.values["pao2"]
    sim.apply_command(OrderLabPanel(panel="ecmo_circuit_gas"))
    circ = sim.last_lab.values
    assert circ["post_po2"] > circ["pre_po2"] and circ["o2_transfer_ml_min"] > 0 and circ["post_pco2"] < circ["pre_pco2"]
    r.run(61)
    assert sim.lab_report_out(cbc).status == "resulted" and sim.lab_report_out(cbc).values["hgb"] > 5
    sim.apply_command(OrderLabPanel(panel="coags_act", stat=True))
    assert sim.last_lab.resulted(sim.time)


def test_no_circuit_gas_without_ecmo() -> None:
    _, sim = _run("healthy_baseline")
    with pytest.raises(ValueError):
        sim.apply_command(OrderLabPanel(panel="ecmo_circuit_gas"))


# ------------------------------------------------------------------ voice tools, timeline, debrief
import asyncio  # noqa: E402

from app.ai.agent_core import LocalRoomPort  # noqa: E402
from app.ai.debriefer import deterministic_report  # noqa: E402
from app.ai.orders import ToolIntent, interpret  # noqa: E402
from app.ai.tools import TOOL_SPECS, ToolBridge  # noqa: E402
from app.engine.sim_runner import TICK_HZ, SimRunner  # noqa: E402


def _room(scenario: str, seconds: float = 2.0) -> SimRunner:
    room = SimRunner("labs", scenario)
    for _ in range(int(seconds * TICK_HZ)):
        room.tick()
    return room


@pytest.mark.parametrize(
    ("text", "tool", "args"),
    [
        ("send a cbc", "order_lab_panel", {"panel": "cbc", "stat": False}),
        ("stat coags please", "order_lab_panel", {"panel": "coags_act", "stat": True}),
        ("check an LDH and free hemoglobin", "order_lab_panel", {"panel": "hemolysis_bmp", "stat": False}),
        ("calculate the DO2", "order_lab_panel", {"panel": "oxygen_transport", "stat": False}),
        ("pre and post oxygenator gases", "order_lab_panel", {"panel": "ecmo_circuit_gas", "stat": False}),
        ("transfuse 2 units of prbc", "transfuse_blood_product", {"product": "prbc", "units": 2}),
        ("give a pool of cryo", "transfuse_blood_product", {"product": "cryo", "units": 1}),
    ],
)
def test_lab_and_transfusion_orders_are_understood(text: str, tool: str, args: dict) -> None:
    intents = interpret(text, None).intents
    assert intents == [ToolIntent(tool, args)]


def test_voice_tools_order_labs_and_transfuse() -> None:
    assert {"order_lab_panel", "transfuse_blood_product"} <= set(TOOL_SPECS)
    room = _room("ecpella_shock")
    bridge = ToolBridge(LocalRoomPort(room), channel="voice")
    res = asyncio.run(bridge.order_lab_panel("oxygen_transport"))
    assert res.status == "info" and "DO2 index" in res.speech
    res = asyncio.run(bridge.order_lab_panel("ecmo_circuit_gas"))
    assert res.actor.role == "ai_perfusionist" and "oxygen transfer" in res.speech
    res = asyncio.run(bridge.order_lab_panel("cbc"))
    assert "results in about" in res.speech
    # pRBC with a normal Hb needs the clinician's confirmation
    res = asyncio.run(bridge.transfuse_blood_product("prbc", 1))
    assert res.status == "needs_confirmation"
    res = asyncio.run(bridge.transfuse_blood_product("prbc", 1, confirmed=True))
    assert res.status == "done" and room.sim.labs.transfused["prbc"] == 1
    # the CBC result lands on the timeline when it is back from the lab
    for _ in range(65 * TICK_HZ):
        room.tick()
    results = [e.text for e in room.timeline if e.kind == "result"]
    assert any(t.startswith("CBC: hemoglobin") for t in results)


def test_debrief_grades_occult_hypoxia_and_anaemia() -> None:
    room = _room("healthy_baseline")
    sim = room.sim
    room.apply(GiveVolume(ml=-2900))
    for ml in (1000, 950, 950):
        room.apply(AdministerBolus(fluid="albumin", ml=ml))
    for _ in range(90 * TICK_HZ):
        room.tick()
    assert sim.labs.transport.do2i < DO2I_CRITICAL and sim.hemodynamics.mean_arterial_pressure > 60
    doc = {"name": "Dr Test", "role": "attending", "kind": "human"}
    from app.models.timeline import Actor

    room.apply(OrderLabPanel(panel="oxygen_transport"), Actor(**doc))
    for _ in range(30 * TICK_HZ):
        room.tick()
    room.apply(TransfuseBloodProduct(product="prbc", units=4), Actor(**doc))
    for _ in range(60 * TICK_HZ):
        room.tick()
    report = deterministic_report(room.end_session())
    items = {a.id: a for a in report.critical_actions}
    assert items["o2_occult_hypoxia"].status == "pass"
    assert any("occult" in e for e in items["o2_occult_hypoxia"].evidence)
    assert items["anemia_corrected"].status == "pass"
    assert "o2_delivery_restored" in items
