"""Every scenario file validates, uses only synthetic identities, and runs its triggers."""

from __future__ import annotations

import pytest

from app.scenarios.loader import build_simulation, list_scenarios, load_scenario


def test_scenarios_exist() -> None:
    assert len(list_scenarios()) >= 7


@pytest.mark.parametrize("scenario_id", list_scenarios())
def test_scenario_runs_and_fires_triggers(scenario_id: str) -> None:
    sc = load_scenario(scenario_id)
    assert sc.identity.synthetic_id.startswith("SIM-")
    assert "Synthetic" in sc.identity.display_name
    runner = build_simulation(sc, warm_up=True)
    if sc.definition is None:
        last = max((e.at_s for e in sc.events), default=0.0)
        runner.run(last + 5)
        assert len(runner.fired) == len(sc.events)
    else:  # ScenarioDefinition: handoff + every timed event (conditional ones depend on the run)
        timed = [e for e in sc.definition.events if e.trigger_time_sec is not None and e.trigger_condition is None]
        runner.run(max((e.trigger_time_sec or 0.0 for e in timed), default=0.0) + 5)
        notes = {e.note for e in runner.fired}
        assert "Handoff" in notes and {e.description for e in timed} <= notes
    frame = runner.sim.frame()
    assert frame.hemodynamics is not None
    assert 0 < frame.hemodynamics.mean_arterial_pressure < 200


def test_ecpella_scenario_haemorrhage_triggers_suction_alarm() -> None:
    runner = build_simulation(load_scenario("ecpella_suction"))
    runner.run(20)
    assert "impella.suction" not in {a.code for a in runner.sim.alarms()}
    runner.run(65)
    assert "impella.suction" in {a.code for a in runner.sim.alarms()}


def test_harlequin_scenario_develops_differential_hypoxaemia() -> None:
    runner = build_simulation(load_scenario("harlequin_lv_recovery"))
    runner.run(30)
    assert runner.sim.gas.spo2_upper > 0.95
    runner.run(60)
    assert runner.sim.gas.spo2_lower - runner.sim.gas.spo2_upper > 0.05
