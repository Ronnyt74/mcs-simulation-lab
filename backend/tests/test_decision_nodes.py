"""Decision-node cases: the branch structure, how it is graded, and the physiology behind each branch.

The two blueprint cases are played headless, one branch per test, and the node statuses are read back
out of the debrief. Marked ``variability`` with the rest of the engine-trajectory suites: the numbers
come from the physiology engine, not from a script.
"""

from __future__ import annotations

import asyncio

import pytest

from app.ai.blueprints import BLUEPRINTS
from app.ai.debriefer import compute_metrics, deterministic_report, to_markdown
from app.ai.decision_nodes import DecisionNode, _status, decision_path, evaluate_node
from app.engine.scenario_loader import load_definition
from app.engine.sim_runner import TICK_HZ, SimRunner
from app.models.commands import (
    AdministerBolus,
    InitiateECMO,
    InsertImpella,
    InsertTemporaryVAD,
    SetECMO,
    SetHeartMate3,
    SetInfusion,
    SetVentilator,
)
from app.models.timeline import Actor

pytestmark = pytest.mark.variability

#: Event parameters that mutate the simulation directly and produce no command, so an event carrying
#: only these never reaches the session log and can never open a node.
SILENT_PARAMETERS = {"lactate_mmol", "lv_edv_ml", "rv_edv_ml", "renal_injury", "intra_abdominal_pressure_mmhg"}

DOCTOR = Actor(name="Dr Vega", role="attending")
CASE_1 = "va_ecmo_cannulation_lv_distension"
CASE_2 = "lvad_acute_rv_failure_suction"


def play(scenario_id: str, seconds: float, *commands: tuple[float, object]) -> dict:
    """Run the case headless, submitting each (t_s, command), and return the session log."""
    runner = SimRunner(f"test-{scenario_id}-{seconds}-{len(commands)}", scenario_id)
    pending = sorted(commands, key=lambda c: c[0])
    i = 0
    for tick in range(int(seconds * TICK_HZ)):
        while i < len(pending) and pending[i][0] <= tick / TICK_HZ:
            asyncio.run(runner.submit(pending[i][1], DOCTOR, "ui"))  # type: ignore[arg-type]
            i += 1
        runner.tick()
    return runner.end_session()


def statuses(log: dict) -> dict[str, str]:
    path = decision_path(log)
    assert path is not None
    return {n.key: n.status for n in path.nodes}


def trend(log: dict, t_s: float) -> dict:
    return next(row for row in log["trends"] if row["t_s"] >= t_s)


# ------------------------------------------------------------------ the structure itself
def test_every_blueprint_case_exists_and_registers_one_item_per_node() -> None:
    from app.ai.rubrics import SCENARIO_EXTRAS

    for scenario_id, blueprint in BLUEPRINTS.items():
        assert load_definition(scenario_id) is not None, scenario_id
        assert blueprint.scenario_id == scenario_id
        keys = {item.id for item in SCENARIO_EXTRAS[scenario_id]}
        for node in blueprint.nodes:
            assert node.key in keys, f"{scenario_id}: {node.key} is not scored"
        assert blueprint.anchors, f"{scenario_id} has no structured debriefing anchors"


def test_every_node_names_one_objective_and_an_optimal_branch() -> None:
    for scenario_id, blueprint in BLUEPRINTS.items():
        for node in blueprint.nodes:
            assert node.objective.strip(), f"{scenario_id}/{node.key}"
            kinds = [b.kind for b in node.branches]
            assert "optimal" in kinds, f"{scenario_id}/{node.key} has no optimal branch"
            assert len(set(b.label for b in node.branches)) == len(node.branches)


def test_a_node_opening_event_actually_reaches_the_session_log() -> None:
    """``opens`` must name an event with a change that produces an engine command.

    Scenario events only reach ``scenario_events`` when they produce a command, so a node whose
    opening event only moves the lactate or the chamber size would never open.
    """
    for scenario_id, blueprint in BLUEPRINTS.items():
        defn = load_definition(scenario_id)
        assert defn is not None
        for node in blueprint.nodes:
            if node.opens is None:
                continue
            events = [e for e in defn.events if e.description.startswith(node.opens)]
            assert len(events) == 1, f"{scenario_id}/{node.key}: {node.opens!r} matches {len(events)} events"
            commands = [c for c in events[0].changes if c.parameter not in SILENT_PARAMETERS]
            assert commands, (
                f"{scenario_id}/{node.key}: the event {node.opens!r} produces no engine command, "
                "so it never reaches the session log and the node could never open"
            )


def test_status_matrix() -> None:
    class _B:
        def __init__(self, kind: str) -> None:
            self.kind = kind
            self.t_s = 0.0

    def taken(*kinds: str) -> list:
        return [_B(k) for k in kinds]  # type: ignore[arg-type]

    assert _status(taken("optimal")) == "pass"
    assert _status(taken("optimal", "harmful")) == "partial"
    assert _status(taken("optimal", "suboptimal")) == "partial"
    assert _status(taken("suboptimal")) == "partial"
    assert _status(taken("harmful")) == "missed"
    assert _status(taken("critical_error")) == "missed"
    assert _status(taken()) == "missed"


def test_a_node_that_never_opened_is_not_scored_against_a_team_that_prevented_it() -> None:
    node = next(n for n in BLUEPRINTS[CASE_2].nodes if n.key == "node3_right_sided_support")
    assert node.not_reached_status == "n/a"
    result = evaluate_node({"actions": [], "scenario_events": [], "trends": []}, node)
    assert result.status == "not_reached"
    status, lines = evaluate(node)({"actions": [], "scenario_events": [], "trends": []}, {})
    assert status == "n/a"  # left out of the score, neither credited nor held against the team
    assert any("not counted against the team" in line for line in lines)


def evaluate(node: DecisionNode):  # noqa: ANN201 - thin alias so the test above reads in order
    from app.ai.decision_nodes import evaluate as _evaluate

    return _evaluate(node)


# ------------------------------------------------------------------ case 1: cannulate, then unload
def test_case1_optimal_path_unloads_and_then_shows_the_differential() -> None:
    log = play(
        CASE_1, 420,
        (120, InitiateECMO(mode="VA", rpm=3600, distal_perfusion=True)),
        (240, InsertImpella(model="CP", p_level=5)),
        (250, SetECMO(rpm=2800)),
        (260, SetInfusion(drug="dobutamine", rate=12)),
    )
    s = statuses(log)
    assert s["node1_escalate"] == "pass"
    assert s["node2_unload"] == "pass"
    notes = " ".join(e["note"] for e in log["scenario_events"])
    assert "Node 2:" in notes
    early, late = trend(log, 150), trend(log, 400)
    assert late["pcwp"] < early["pcwp"] - 3, (early["pcwp"], late["pcwp"])  # the wedge comes down
    assert late["lactate"] < early["lactate"]


def test_case1_raising_the_flow_into_a_shut_valve_is_graded_harmful() -> None:
    log = play(CASE_1, 360, (120, InitiateECMO(mode="VA", rpm=3600)), (240, SetECMO(rpm=4600)))
    assert statuses(log)["node2_unload"] == "missed"
    late = trend(log, 340)
    assert late["pcwp"] > 45, late["pcwp"]  # the undrained ventricle floods the lungs
    assert late["pulse_pressure"] < 15, late["pulse_pressure"]


def test_case1_femoral_cannulation_without_a_distal_cannula_costs_the_leg() -> None:
    log = play(CASE_1, 240, (60, InitiateECMO(mode="VA", rpm=3600, distal_perfusion=False)))
    assert "limb_ischemia" in {b["key"] for b in log["breaches"]}
    assert statuses(log)["node1_escalate"] == "missed"


def test_case1_balloon_pump_alone_is_graded_suboptimal() -> None:
    from app.models.commands import InsertIABP

    log = play(CASE_1, 240, (60, InsertIABP(balloon_volume_ml=40)))
    assert statuses(log)["node1_escalate"] == "partial"


# ------------------------------------------------------------------ case 2: the preload-dependent trap
def test_case2_a_fluid_bolus_congests_the_right_ventricle_without_fixing_the_flow() -> None:
    log = play(CASE_2, 420, (90, AdministerBolus(fluid="crystalloid", ml=1000)))
    s = statuses(log)
    assert s["node1_read_the_alarm"] == "missed"
    before, after = trend(log, 60), trend(log, 400)
    assert after["cvp"] > before["cvp"] + 6, (before["cvp"], after["cvp"])  # congestion
    assert after["total_flow"] < 4.0, after["total_flow"]  # and still short of target
    assert after["lactate"] >= before["lactate"]


def test_case2_more_speed_into_an_empty_ventricle_buys_nothing() -> None:
    log = play(CASE_2, 420, (90, SetHeartMate3(speed_rpm=6000)))
    assert statuses(log)["node1_read_the_alarm"] == "missed"
    before, after = trend(log, 60), trend(log, 400)
    assert after["total_flow"] < before["total_flow"] + 0.4, (before["total_flow"], after["total_flow"])
    assert after["lactate"] > before["lactate"]


def test_case2_stepping_the_speed_down_recouples_the_septum() -> None:
    log = play(
        CASE_2, 600,
        (120, SetHeartMate3(speed_rpm=5400)),
        (180, SetHeartMate3(speed_rpm=5200)),
        (200, SetInfusion(drug="inhaled_nitric_oxide", rate=20)),
        (220, SetInfusion(drug="milrinone", rate=0.5)),
        (240, SetVentilator(peep=6)),
    )
    s = statuses(log)
    assert s["node2_unload_the_rv"] == "pass"
    assert s["node3_right_sided_support"] == "not_reached"  # the patient never became refractory
    before, after = trend(log, 60), trend(log, 560)
    assert after["total_flow"] > before["total_flow"] + 0.8, (before["total_flow"], after["total_flow"])
    assert "Node 2:" in " ".join(e["note"] for e in log["scenario_events"])


def test_case2_temporary_right_sided_support_decompresses_the_right_ventricle() -> None:
    log = play(
        CASE_2, 600,
        (120, SetHeartMate3(speed_rpm=5200)),
        (150, InsertTemporaryVAD(config="RVAD", speed_rpm=3600, inflow_site="ra")),
    )
    before, after = trend(log, 60), trend(log, 560)
    assert after["cvp"] < before["cvp"] - 3, (before["cvp"], after["cvp"])
    assert after["total_flow"] > before["total_flow"] + 1.5
    assert after["lactate"] < before["lactate"]


def test_case2_doing_nothing_decompensates_and_opens_the_escalation_node() -> None:
    log = play(CASE_2, 600)
    s = statuses(log)
    assert s["node1_read_the_alarm"] == "missed"
    assert s["node3_right_sided_support"] == "missed"  # it opened and nobody escalated
    assert trend(log, 560)["lactate"] > trend(log, 60)["lactate"]


# ------------------------------------------------------------------ the debrief carries the path
def test_the_decision_path_reaches_the_report_the_markdown_and_the_xapi() -> None:
    from app.ai.debriefer import to_xapi

    log = play(
        CASE_2, 480,
        (120, SetHeartMate3(speed_rpm=5400)),
        (180, SetInfusion(drug="inhaled_nitric_oxide", rate=20)),
    )
    report = deterministic_report(log, compute_metrics(log))
    assert report.decision_path is not None
    assert [n.key for n in report.decision_path.nodes] == [n.key for n in BLUEPRINTS[CASE_2].nodes]
    assert len(report.decision_path.objectives) == 3
    assert len(report.decision_path.anchors) == 4

    markdown = to_markdown(report, log)
    assert "## Decision path" in markdown
    assert "Structured debriefing points" in markdown
    assert "The preload-dependent trap" in markdown

    xapi = to_xapi(report, log)
    extensions = xapi["statements"][0]["result"]["extensions"]
    assert any(key.endswith("decision-nodes") for key in extensions)
    assert any(key.endswith("objectives") for key in extensions)


def test_blueprint_text_stays_device_neutral() -> None:
    trade_names = ("impella", "heartmate", "cardiohelp", "centrimag", "protek", "tandemheart", "abiomed", "rotaflow")
    for scenario_id, blueprint in BLUEPRINTS.items():
        text = " ".join(
            [blueprint.note, *(a[0] + a[1] + a[2] for a in blueprint.anchors)]
            + [
                node.title + node.objective + node.question + " ".join(node.key_points)
                + " ".join(b.label + b.consequence + b.teaching for b in node.branches)
                for node in blueprint.nodes
            ]
        ).lower()
        for name in trade_names:
            assert name not in text, f"{scenario_id} names {name}"


# ------------------------------------------------------------------ the converted library
def test_the_whole_decision_library_is_consistent() -> None:
    """Every case carrying nodes: unique keys, an optimal branch, a real scenario, no double scoring."""
    from app.ai.blueprints import BLUEPRINTS as HAND
    from app.ai.derived_nodes import derived_blueprints
    from app.ai.drill_nodes import drill_blueprints
    from app.ai.ecmo_circuit_cases import circuit_blueprints
    from app.ai.family_nodes import family_blueprints
    from app.ai.masterclass_nodes import masterclass_blueprints
    from app.ai.vad_cases import vad_blueprints
    from app.scenarios.loader import list_scenarios

    scenarios = set(list_scenarios())
    sources = {"derived": derived_blueprints(), "family": family_blueprints(),
               "masterclass": masterclass_blueprints(), "drill": drill_blueprints(),
               "vad": vad_blueprints(), "circuit": circuit_blueprints()}
    seen: set[str] = set()
    for name, cases in sources.items():
        clash = seen & set(cases)
        assert not clash, f"{name}: {clash} are authored twice"
        seen |= set(cases)
    for source, cases in sources.items():
        for scenario_id, bp in cases.items():
            assert scenario_id in scenarios, f"{source}: {scenario_id} is not a scenario"
            assert scenario_id not in HAND, f"{source}: {scenario_id} is also hand-authored"
            keys = [n.key for n in bp.nodes]
            assert len(keys) == len(set(keys)), f"{scenario_id}: duplicate node keys"
            for node in bp.nodes:
                assert node.objective.strip() and node.question.strip()
                assert "optimal" in [b.kind for b in node.branches], f"{scenario_id}/{node.key}: no optimal branch"
                if node.opens is not None:
                    # A node that opens on a scenario event needs an event that produces an engine command,
                    # otherwise it never reaches the session log and the node could never open.
                    defn = load_definition(scenario_id)
                    assert defn is not None, f"{scenario_id} is not in the authoring format"
                    opening = [e for e in defn.events if e.description.startswith(node.opens)]
                    assert opening, f"{scenario_id}/{node.key}: nothing opens with {node.opens!r}"
                    assert any(c.parameter not in SILENT_PARAMETERS for c in opening[0].changes), (
                        f"{scenario_id}/{node.key}: the event {node.opens!r} only changes parameters that produce no engine "
                        "command, so it never reaches the session log")


def test_the_converted_library_covers_the_cases_with_decisions() -> None:
    from app.ai.blueprints import BLUEPRINTS as HAND
    from app.ai.derived_nodes import derived_blueprints
    from app.ai.family_nodes import family_blueprints
    from app.engine.case_catalog import CASE_TAGS

    from app.ai.drill_nodes import drill_blueprints
    from app.ai.iabp_nodes import iabp_blueprints
    from app.ai.masterclass_nodes import masterclass_blueprints
    from app.ai.vad_cases import vad_blueprints

    from app.ai.ecmo_circuit_cases import circuit_blueprints

    covered = (set(HAND) | set(derived_blueprints()) | set(family_blueprints())
               | set(masterclass_blueprints()) | set(drill_blueprints()) | set(iabp_blueprints())
               | set(vad_blueprints()) | set(circuit_blueprints()))
    # Free-play cases have no decision to grade and are deliberately left out.
    free_play = {"healthy_baseline", "pv_loop_lab", "preset_pv_loops_va_ecmo"}
    assert not covered & free_play
    assert covered <= set(CASE_TAGS)
    assert covered == set(CASE_TAGS) - free_play, sorted(set(CASE_TAGS) - free_play - covered)


def test_a_family_case_grades_the_branch_the_team_took() -> None:
    from app.models.commands import SetECMO

    harmful = play("cs_va_ecmo_lv_distension", 240, (60, SetECMO(rpm=4600)))
    assert statuses(harmful)["family_lv_distension"] == "missed"

    good = play("cs_va_ecmo_lv_distension", 240, (60, InsertImpella(model="CP", p_level=6)))
    assert statuses(good)["family_lv_distension"] == "pass"


def test_a_trap_case_keeps_one_score_and_gains_the_section() -> None:
    from app.models.commands import SetImpella

    log = play("impella_trap_low_flow_underfilled", 180, (60, SetImpella(p_level=4)))
    report = deterministic_report(log, compute_metrics(log))
    assert report.decision_path is not None
    assert [n.status for n in report.decision_path.nodes] == ["pass"]
    ids = [a.id for a in report.critical_actions]
    assert ids.count("trap_low_flow_underfilled") == 1
    assert "## Decision path" in to_markdown(report, log)
