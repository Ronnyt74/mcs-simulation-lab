"""Kidney surrogate (urine output) and CRRT: perfusion dependence, diuretics, clearance, fluid removal,
ECMO connection, filter clotting, voice orders, guardrails and the CRRT drill rubric."""

from __future__ import annotations

import asyncio

import pytest

from app.ai.debriefer import generate_debrief
from app.ai.guardrails import review
from app.ai.orders import ToolIntent, interpret
from app.ai.rubrics import SCENARIO_RUBRICS
from app.engine.sim_runner import TICK_HZ, SimRunner
from app.models.commands import (
    AdministerDiuretic,
    CRRTAction,
    InjectFault,
    SetCRRT,
    SetPatient,
    StartCRRT,
)
from app.models.timeline import Actor
from app.scenarios.loader import build_simulation, load_scenario

DR = Actor(name="Dr Lee", role="attending", kind="human")


def _run(sid: str, seconds: float = 5.0):
    r = build_simulation(load_scenario(sid))
    r.run(seconds)
    return r, r.sim


def test_healthy_baseline_makes_normal_urine_and_stays_balanced() -> None:
    r, sim = _run("healthy_baseline", 5)
    uo0 = sim.frame().renal.urine_ml_h
    assert 50 <= uo0 <= 120
    v0 = sim.circ.total_volume
    r.run(120)
    renal = sim.frame().renal
    assert renal.urine_ml_h == pytest.approx(uo0, rel=0.15)  # maintenance matches urine: no drift
    assert abs(renal.net_balance_ml) < 150
    assert abs(sim.circ.total_volume - v0) < 100


def test_urine_falls_with_injury_and_diuretic_needs_working_nephrons() -> None:
    r, sim = _run("healthy_baseline", 5)
    base = sim.frame().renal.urine_ml_h
    sim.apply_command(AdministerDiuretic(drug="furosemide", dose_mg=80))
    r.run(90)
    assert sim.frame().renal.urine_ml_h > base * 1.5  # brisk response with healthy kidneys

    r2, sim2 = _run("healthy_baseline", 5)
    sim2.apply_command(SetPatient(renal_injury=0.9))
    r2.run(300)
    injured = sim2.frame().renal.urine_ml_h
    assert injured < base * 0.3
    sim2.apply_command(AdministerDiuretic(drug="furosemide", dose_mg=80))
    r2.run(90)
    assert sim2.frame().renal.urine_ml_h < base  # little response once the tubules are injured


def test_cardiogenic_shock_is_oliguric() -> None:
    _, sim = _run("preset_crrt_aki_overload", 10)
    f = sim.frame()
    assert f.renal.urine_ml_kg_h < 0.3
    assert any(a.code == "patient.oliguria" for a in f.alarms)
    assert sim.labs.potassium > 6.0


def test_crrt_through_ecmo_clears_potassium_and_removes_fluid() -> None:
    r, sim = _run("preset_crrt_aki_overload", 5)
    cvp0 = sim.frame().vitals.cvp
    k0 = sim.labs.potassium
    sim.apply_command(StartCRRT(access="ecmo", modality="CVVHDF", blood_flow_ml_min=200, dialysate_ml_h=1200, replacement_ml_h=1000, net_uf_ml_h=300))
    r.run(40)
    c = sim.frame().crrt
    assert c is not None and c.state == "running"
    assert c.p_access > 0  # drawn after the oxygenator: positive access pressure
    assert any(a.code == "crrt.ecmo_positive_access" for a in sim.frame().alarms)
    assert 20 <= c.dose_ml_kg_h <= 35
    r.run(240)  # before the scripted filter problem
    f = sim.frame()
    assert sim.labs.potassium < k0 - 0.4
    assert f.vitals.cvp < cvp0
    assert f.crrt.net_removed_ml > 100
    assert f.renal.net_balance_ml < 0


def test_crrt_needs_ecmo_for_ecmo_access() -> None:
    _, sim = _run("healthy_baseline", 1)
    with pytest.raises(ValueError):
        sim.apply_command(StartCRRT(access="ecmo"))
    sim.apply_command(StartCRRT(access="catheter"))
    assert sim.crrt is not None and sim.crrt.state == "priming"


def test_filter_clotting_alarms_then_clots_and_change_filter_recovers() -> None:
    r, sim = _run("healthy_baseline", 1)
    sim.apply_command(StartCRRT(access="catheter", anticoagulation="none"))
    r.run(40)
    sim.apply_command(InjectFault(fault="crrt_filter_clotting", severity=1.0))
    codes: set[str] = set()
    tmp_max = 0
    for _ in range(80):
        r.run(5)
        codes |= {a.code for a in sim.frame().alarms if a.source == "crrt"}
        tmp_max = max(tmp_max, sim.frame().crrt.tmp)
        if sim.crrt.state == "clotted":
            break
    assert "crrt.filter_clotting" in codes
    assert sim.crrt.state == "clotted"
    assert tmp_max > 100
    sim.apply_command(CRRTAction(action="change_filter"))
    r.run(100)
    assert sim.crrt.state == "running" and sim.crrt.clot < 0.1


def test_change_filter_before_clot_returns_the_blood() -> None:
    r, sim = _run("healthy_baseline", 1)
    sim.apply_command(StartCRRT(access="catheter"))
    r.run(40)
    hb_before = sim.labs.hemoglobin
    sim.apply_command(CRRTAction(action="change_filter"))
    r.run(100)
    assert sim.crrt.state == "running"
    assert sim.labs.hemoglobin == pytest.approx(hb_before, abs=0.4)


def test_crrt_scripted_fault_is_harmless_without_crrt() -> None:
    _, sim = _run("healthy_baseline", 1)
    sim.apply_command(InjectFault(fault="crrt_filter_clotting", severity=1.0))  # no-op, no exception


def test_orders_parse_crrt_and_diuretics() -> None:
    _, sim = _run("preset_crrt_aki_overload", 2)
    frame = sim.frame()
    assert interpret("Lasix 80", frame).intents == [ToolIntent("administer_diuretic", {"drug": "furosemide", "dose_mg": 80.0})]
    assert interpret("What's the urine output?", frame).intents == [ToolIntent("request_diagnostic_update", {"type": "renal_check"})]
    start = interpret("Start CRRT through the ECMO circuit, net UF 150", frame).intents
    assert start == [ToolIntent("adjust_crrt", {"start": True, "access": "ecmo", "net_uf_ml_h": 150.0})]
    sim.apply_command(StartCRRT(access="ecmo"))
    frame = sim.frame()
    flow = interpret("CRRT blood flow 200", frame).intents
    assert isinstance(flow[0], ToolIntent) and flow[0].args.get("blood_flow_ml_min") == 200
    change = interpret("change the filter", frame).intents
    assert isinstance(change[0], ToolIntent) and change[0].args.get("action") == "change_filter"


def test_guardrails_question_risky_crrt_orders() -> None:
    _, sim = _run("healthy_baseline", 2)
    frame = sim.frame()
    assert review(StartCRRT(access="catheter", net_uf_ml_h=450), frame) is not None
    assert review(StartCRRT(access="catheter", anticoagulation="none"), frame) is not None
    assert review(StartCRRT(access="catheter"), frame) is None
    assert review(AdministerDiuretic(drug="furosemide", dose_mg=250), frame) is not None
    assert review(CRRTAction(action="stop_no_return"), frame) is not None
    assert review(SetCRRT(net_uf_ml_h=100), frame) is None


def test_crrt_drill_rubric_scores_a_good_run() -> None:
    assert "preset_crrt_aki_overload" in SCENARIO_RUBRICS

    async def run() -> dict:
        r = SimRunner("crrt", "preset_crrt_aki_overload")
        for tick in range(int(260 * TICK_HZ)):
            if tick == 20 * TICK_HZ:
                await r.submit(StartCRRT(access="ecmo", net_uf_ml_h=150, blood_flow_ml_min=200, dialysate_ml_h=1000, replacement_ml_h=1000), DR, "ui")
            r.tick()
        return r.end_session()

    session = asyncio.run(run())
    rep = asyncio.run(generate_debrief(session, use_env_llm=False))
    items = {a.id: a for a in rep.critical_actions}
    assert items["crrt_started"].status == "pass"
    assert items["crrt_dose"].status == "pass"


def test_priming_is_not_charted_but_a_lost_circuit_is() -> None:
    r, sim = _run("healthy_baseline", 1)
    sim.apply_command(StartCRRT(access="catheter"))
    r.run(40)
    assert sim.frame().renal.net_balance_ml == pytest.approx(0, abs=40)  # prime held in the circuit
    sim.apply_command(CRRTAction(action="stop_no_return"))
    r.run(2)
    assert sim.frame().renal.net_balance_ml < -150  # circuit blood discarded
