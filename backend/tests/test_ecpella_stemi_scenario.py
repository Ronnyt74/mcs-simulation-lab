"""Authored scenario ecpella_stemi_lv_distension_suction: the vignette's course is produced by the engine."""

import json

from app.engine.scenario_loader import build_simulation, compile_definition, telemetry_namespace, validate_scenario_physics
from app.models.commands import AdministerBolus, InsertImpella, SetImpella
from app.models.scenario import ScenarioDefinition
from app.scenarios.loader import SCENARIO_DIR

PATH = SCENARIO_DIR / "ecpella_stemi_lv_distension_suction.json"


def _definition() -> ScenarioDefinition:
    return ScenarioDefinition.model_validate(json.loads(PATH.read_text()))


def test_passes_physics_check() -> None:
    assert validate_scenario_physics(_definition()).ok


def test_distension_vent_suction_and_rescue() -> None:
    runner = build_simulation(compile_definition(_definition()))
    sim = runner.sim
    env: dict[int, dict] = {}
    suction = False
    for s in range(1, 421):
        if s == 200:
            sim.apply_command(InsertImpella(model="CP", p_level=6))
        if s == 330:
            sim.apply_command(SetImpella(p_level=3))
        if s in (340, 360):
            sim.apply_command(AdministerBolus(fluid="prbc", ml=500))
        runner.run(1.0)
        e = telemetry_namespace(sim, s)
        suction |= bool(e["impella_suction"])
        env[s] = e
    # Unvented LV on VA-ECMO: closed aortic valve, flat line, PCWP past 32
    assert env[150]["av_closed"] and env[150]["pulse_pressure"] < 5
    assert env[180]["pcwp"] > 32
    # Impella P6 vents the LV
    assert env[240]["pcwp"] < 20
    # Access-site bleed causes suction; volume and a lower P-level clear it
    assert suction
    assert not env[420]["impella_suction"] and env[420]["map"] > 65
    notes = {e.note for e in runner.fired}
    assert "Microaxial pump suction alarm" in notes and "LV distension: PCWP 32+ and frothy pulmonary edema" in notes
