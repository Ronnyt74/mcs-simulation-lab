"""Scenario authoring pipeline: schema, loader / physics dry run, LLM generator (mocked), API listing, debrief rubric."""

from __future__ import annotations

import asyncio
import json
import math
import statistics
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.ai.debriefer import deterministic_report
from app.ai.rubrics import condition_timeline, definition_rubric, rubric_for
from app.engine.circulation import CirculationParams, VentricleParams
from app.engine.expressions import TELEMETRY_VARIABLES, ExpressionError, compile_expression
from app.engine.mcs_coupling import MCSSimulation
from app.engine.oxygenation import RespiratoryParams
from app.engine.scenario_loader import (
    DYNES_PER_ENGINE_R,
    ScenarioPhysicsError,
    compile_definition,
    load_definition,
    lv_ees_for,
    rv_ees_for,
    save_scenario,
    scenario_catalog,
    validate_scenario_physics,
)
from app.engine.sim_runner import SimRunner
from app.main import app
from app.models.commands import InjectFault, SetPatient
from app.models.scenario import ScenarioDefinition
from app.scenarios.loader import SCENARIO_DIR, build_simulation, list_scenarios, load_scenario
from scripts import generate_scenario as gen

SAMPLE_ID = "vv_ards_membrane_failure"


def sample() -> dict:
    return json.loads((SCENARIO_DIR / f"{SAMPLE_ID}.json").read_text())


def shock_definition(**baseline: float) -> dict:
    """A small valid ScenarioDefinition (AMI shock on femoral VA-ECMO with a microaxial pump)."""
    d = {
        "scenario_id": "test_ami_shock",
        "title": "AMI shock on VA-ECMO",
        "difficulty": "senior_fellow",
        "estimated_duration_min": 15,
        "clinical_vignette": "Handoff: synthetic 60-year-old with anterior MI and cardiogenic shock on femoral VA-ECMO and a percutaneous microaxial pump at P2.",
        "learning_objectives": ["Recognise LV distension on VA-ECMO"],
        "patient_baseline": {
            "heart_rate_bpm": 95, "lvef_percent": 15, "rvef_percent": 40, "svr_dynes": 1300, "pvr_dynes": 160,
            "blood_volume_ml": 5600, "native_rhythm": "sinus", "lung_compliance_ml_cmh2o": 35, "shunt_fraction": 0.15,
            "vent_fio2": 0.5, "vent_peep_cmh2o": 8, "baseline_lactate_mmol": 6.5, "baseline_hco3_meq": 17,
        },
        "initial_devices": {
            "va_ecmo": {"rpm": 3600, "sweep_gas_lpm": 3, "fdo2": 1.0, "cannulation_site": "femoral"},
            "impella": {"model": "CP", "p_level": 2},
            "active_infusions": {"norepinephrine": 0.1, "heparin": 10},
        },
        "events": [
            {"id": "rv_fails", "description": "RV failure", "trigger_time_sec": 30,
             "changes": [{"parameter": "rvef_percent", "operation": "percent", "value": -25}],
             "callout": {"role": "nurse", "text": "CVP is climbing and the ECMO lines are chattering."}},
            {"id": "pressure_up", "description": "Pressure recovered", "trigger_condition": "map > 40 and t > 5",
             "callout": {"role": "perfusionist", "text": "Arterial line pressure looks steady on my side."}},
        ],
        "rubric": {"critical_actions": [
            {"id": "vent_lv", "description": "Unload the LV", "target_role": "fellow", "max_latency_sec": 180, "weight_points": 20,
             "success_condition": "action('set_impella', p_level__gte=4)"},
            {"id": "no_suction", "description": "Avoid microaxial pump suction", "target_role": "nurse", "max_latency_sec": 600,
             "weight_points": 5, "mode": "avoid", "success_condition": "breach('impella_suction')"},
        ]},
    }
    d["patient_baseline"].update(baseline)
    return d


# ------------------------------------------------------------------ schema
def test_sample_definition_is_valid_and_round_trips() -> None:
    defn = ScenarioDefinition.model_validate(sample())
    again = ScenarioDefinition.model_validate_json(defn.model_dump_json())
    assert again == defn
    assert defn.difficulty == "senior_fellow"
    assert load_definition(SAMPLE_ID) == defn


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("patient_baseline", "lvef_percent"), 80, "less than or equal to 75"),
        (("patient_baseline", "svr_dynes"), 100, "greater than or equal to 300"),
        (("patient_baseline", "native_rhythm"), "torsades", "sinus"),
        (("difficulty",), "attending", "junior_fellow"),
        (("scenario_id",), "Has Spaces", "pattern"),
        (("patient_baseline", "shunt_fraction"), 0.99, "0.95"),
    ],
)
def test_schema_rejects_out_of_range(path: tuple[str, ...], value: object, message: str) -> None:
    d = shock_definition()
    target = d
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(ValidationError, match=message):
        ScenarioDefinition.model_validate(d)


def test_schema_rejects_unknown_keys_and_bad_references() -> None:
    d = shock_definition()
    d["patient_baseline"]["cardiac_output"] = 4.0
    with pytest.raises(ValidationError, match="Extra inputs"):
        ScenarioDefinition.model_validate(d)

    d = shock_definition()
    d["events"][0]["changes"] = [{"parameter": "iabp_helium_leak", "value": True}]
    with pytest.raises(ValidationError, match="no iabp"):
        ScenarioDefinition.model_validate(d)

    d = shock_definition()
    d["rubric"]["critical_actions"][0]["anchor_event_id"] = "missing"
    with pytest.raises(ValidationError, match="unknown event"):
        ScenarioDefinition.model_validate(d)

    d = shock_definition()
    del d["events"][0]["trigger_time_sec"]
    with pytest.raises(ValidationError, match="needs trigger_time_sec or trigger_condition"):
        ScenarioDefinition.model_validate(d)

    d = shock_definition()
    d["initial_devices"]["vv_ecmo"] = {"rpm": 3000, "sweep_gas_lpm": 3, "fdo2": 1}
    with pytest.raises(ValidationError, match="Only one ECMO"):
        ScenarioDefinition.model_validate(d)


def test_conditions_are_parsed_by_a_whitelist() -> None:
    d = shock_definition()
    d["events"][1]["trigger_condition"] = "mean_bp > 60"
    with pytest.raises(ValidationError, match="unknown variable 'mean_bp'"):
        ScenarioDefinition.model_validate(d)
    d["events"][1]["trigger_condition"] = "__import__('os').system('x')"
    with pytest.raises(ValidationError):
        ScenarioDefinition.model_validate(d)
    d = shock_definition()
    d["rubric"]["critical_actions"][0]["success_condition"] = "action('launch_rocket')"
    with pytest.raises(ValidationError, match="unknown command type"):
        ScenarioDefinition.model_validate(d)
    d["rubric"]["critical_actions"][0]["success_condition"] = "map.real > 3"
    with pytest.raises(ValidationError, match="not allowed"):
        ScenarioDefinition.model_validate(d)

    expr = compile_expression("map > 65 and not av_closed", TELEMETRY_VARIABLES)
    assert expr.evaluate({"map": 70, "av_closed": False})
    assert not expr.evaluate({"map": 60, "av_closed": False})
    # A device variable that does not exist (None) never satisfies a comparison.
    assert not compile_expression("hm3_flow < 2.5", TELEMETRY_VARIABLES).evaluate({"hm3_flow": None})
    with pytest.raises(ExpressionError):
        compile_expression("map >", TELEMETRY_VARIABLES)


def test_flag_and_severity_values_are_typed() -> None:
    d = shock_definition()
    d["events"][0]["changes"] = [{"parameter": "impella_malpositioned", "value": 3}]
    with pytest.raises(ValidationError, match="flag"):
        ScenarioDefinition.model_validate(d)
    d["events"][0]["changes"] = [{"parameter": "native_rhythm", "value": "afib_rvr"}]
    ScenarioDefinition.model_validate(d)


# ------------------------------------------------------------------ mapping + loader
def test_clinical_units_map_to_engine_parameters() -> None:
    defn = ScenarioDefinition.model_validate(shock_definition())
    sc = compile_definition(defn)
    o = sc.overrides
    assert o.svr == pytest.approx(1300 / DYNES_PER_ENGINE_R, rel=1e-3)
    assert o.pvr == pytest.approx(160 / DYNES_PER_ENGINE_R, rel=1e-3)
    assert o.lv_v0 == 40.0  # LVEF 15% -> dilated LV
    assert lv_ees_for(15, True) < lv_ees_for(30, True) < lv_ees_for(50, True)
    assert rv_ees_for(20) < rv_ees_for(45)
    run = build_simulation(sc, warm_up=False)
    # Total blood volume equals the requested volume (drips add a negligible amount before warm-up).
    assert run.sim.circ.total_volume == pytest.approx(5600, abs=5)
    assert run.sim.ecmo is not None and run.sim.ecmo.return_site == "femoral"
    assert run.sim.drugs.rates()["norepinephrine"] == pytest.approx(0.1)
    assert sc.identity.synthetic_id.startswith("SIM-")


def test_achieved_lvef_tracks_the_request_without_devices() -> None:
    for lvef in (20, 35, 55):
        d = shock_definition(lvef_percent=lvef, svr_dynes=1333, blood_volume_ml=4800 if lvef > 35 else 5400, heart_rate_bpm=85)
        d["initial_devices"] = {}
        d["events"] = []
        d["rubric"]["critical_actions"] = [d["rubric"]["critical_actions"][1]]
        d["rubric"]["critical_actions"][0]["success_condition"] = "breach('map_low')"
        report = validate_scenario_physics(ScenarioDefinition.model_validate(d))
        assert report.at_t5["lvef"] == pytest.approx(lvef, abs=8)


def test_loader_reads_both_formats() -> None:
    ids = list_scenarios()
    assert SAMPLE_ID in ids and "ecpella_shock" in ids
    assert load_scenario("ecpella_shock").definition is None
    sc = load_scenario(SAMPLE_ID)
    assert sc.definition is not None and sc.devices.ecmo and sc.devices.ecmo.mode == "VV"


def test_timed_percent_change_and_conditional_event_fire() -> None:
    defn = ScenarioDefinition.model_validate(shock_definition())
    run = build_simulation(compile_definition(defn))
    rv_before = run.sim.baseline_params.rv.ees
    run.run(31)
    notes = [e.note for e in run.fired]
    assert notes[0] == "Handoff" and run.fired[0].callout.startswith("Handoff: synthetic")
    assert "RV failure" in notes and "Pressure recovered" in notes
    assert run.sim.baseline_params.rv.ees < rv_before  # RVEF 40% -> 30%
    cond = next(e for e in run.fired if e.note == "Pressure recovered")
    assert 5.0 <= cond.at_s <= 6.0 and cond.command is None  # checked every 0.5 s once t > 5
    timed = next(e for e in run.fired if e.note == "RV failure")
    assert timed.at_s == pytest.approx(30.0, abs=1e-3)
    assert isinstance(timed.command, SetPatient)


def test_ecmo_delta_p_event_hits_the_target() -> None:
    run = build_simulation(load_scenario(SAMPLE_ID))
    run.run(125)
    ev = next(e for e in run.fired if isinstance(e.command, InjectFault))
    assert 0 < ev.command.severity < 1
    run.run(10)
    assert run.sim.ecmo.transmembrane_pressure == pytest.approx(70, abs=4)


def test_sim_runner_voices_handoff_and_callouts() -> None:
    room = SimRunner("scen-test", SAMPLE_ID)
    for _ in range(30 * 140):  # the 120 s event, plus the pause before its line is spoken
        room.tick()
    callouts = [e for e in room.timeline if e.kind == "speech"]
    assert callouts[0].actor.role == "ai_nurse" and callouts[0].text.startswith("Handoff")
    assert any(e.actor.role == "ai_perfusionist" and "delta-P" in e.text for e in callouts)
    scen = [e for e in room.timeline if e.kind == "scenario"]
    assert scen and scen[0].command and scen[0].command["fault"] == "ecmo_membrane_clot"


# ------------------------------------------------------------------ physics dry run
def test_physics_dry_run_passes_valid_scenario() -> None:
    report = validate_scenario_physics(ScenarioDefinition.model_validate(sample()))
    assert report.ok and not report.errors
    assert 20 <= report.at_t5["spo2"] <= 100 and report.at_t5["map"] > 0
    assert "Oxygenator" not in " ".join(report.events_fired)  # first event is at 120 s


def test_physics_dry_run_rejects_impossible_hemodynamics() -> None:
    d = sample()
    d["patient_baseline"]["blood_volume_ml"] = 2500  # exsanguinated: circulation collapses
    with pytest.raises(ScenarioPhysicsError, match="MAP"):
        validate_scenario_physics(ScenarioDefinition.model_validate(d))

    d = shock_definition(shunt_fraction=0.65, vent_fio2=0.21, vent_peep_cmh2o=5, lvef_percent=5, heart_rate_bpm=30)
    d["initial_devices"] = {}
    d["events"] = []
    d["rubric"]["critical_actions"] = [d["rubric"]["critical_actions"][1]]
    d["rubric"]["critical_actions"][0]["success_condition"] = "breach('map_low')"
    with pytest.raises(ScenarioPhysicsError, match=r"SpO2 .* at T\+00:05") as exc:
        validate_scenario_physics(ScenarioDefinition.model_validate(d))
    assert exc.value.report is not None and not exc.value.report.ok


def test_physics_dry_run_rejects_non_finite_state(monkeypatch: pytest.MonkeyPatch) -> None:
    real_run = MCSSimulation.run

    def poisoned(self: MCSSimulation, seconds: float) -> None:
        real_run(self, seconds)
        if self.time > 25:
            self.circ.v[0] = math.nan

    monkeypatch.setattr(MCSSimulation, "run", poisoned)
    report = validate_scenario_physics(ScenarioDefinition.model_validate(sample()), raise_on_error=False)
    assert not report.ok and "non-finite" in report.errors[0]


def test_save_refuses_invalid_and_existing(tmp_path: Path) -> None:
    d = sample()
    d["patient_baseline"]["blood_volume_ml"] = 2500
    with pytest.raises(ScenarioPhysicsError):
        save_scenario(ScenarioDefinition.model_validate(d), tmp_path)
    assert not list(tmp_path.glob("*.json"))
    ok = ScenarioDefinition.model_validate(sample())
    path = save_scenario(ok, tmp_path)
    assert path.name == f"{SAMPLE_ID}.json"
    with pytest.raises(FileExistsError):
        save_scenario(ok, tmp_path)


# ------------------------------------------------------------------ engine additions used by the schema
def _rr_intervals(rhythm: str) -> list[float]:
    sim = MCSSimulation(CirculationParams(heart_rate=110, rhythm=rhythm), RespiratoryParams())
    last, out = sim.time, []
    while len(out) < 20:
        sim.run_beats(1)
        out.append(sim.time - last)
        last = sim.time
    return out[2:]


def test_atrial_fibrillation_makes_rr_irregular() -> None:
    assert statistics.pstdev(_rr_intervals("sinus")) < 0.002
    af = _rr_intervals("afib_rvr")
    assert statistics.pstdev(af) > 0.03
    assert statistics.mean(af) == pytest.approx(60 / 110, rel=0.15)


def test_upper_body_return_prevents_harlequin() -> None:
    def spo2s(site: str) -> tuple[float, float]:
        circ = CirculationParams(heart_rate=90, lv=VentricleParams(ees=2.0, v0=15, edpvr_a=0.45, edpvr_b=0.026))
        sim = MCSSimulation(circ, RespiratoryParams(shunt_fraction=0.7, fio2=0.6))
        sim.circ.add_volume(400)
        sim.attach_ecmo("VA", rpm=3000, return_site=site)
        sim.run(20)
        g = sim.gas
        return g.spo2_upper, g.spo2_lower

    up_fem, low_fem = spo2s("femoral")
    up_ax, low_ax = spo2s("axillary")
    assert up_fem < low_fem - 0.05  # Harlequin with femoral return
    assert up_ax >= low_ax  # upper body gets the oxygenated return first
    assert up_ax > up_fem + 0.05


# ------------------------------------------------------------------ generator (mocked LLM)
class FakeLLM:
    def __init__(self, *answers: dict | str) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, list[dict]]] = []

    async def __call__(self, system: str, messages: list[dict]) -> str:
        self.calls.append((system, [dict(m) for m in messages]))
        a = self.answers.pop(0)
        return a if isinstance(a, str) else json.dumps(a)


def bad_physics() -> dict:
    d = shock_definition(blood_volume_ml=2500)
    d["scenario_id"] = "gen_ami_shock"
    return d


def good() -> dict:
    d = shock_definition()
    d["scenario_id"] = "gen_ami_shock"
    return d


VIGNETTE = "58M with anterior STEMI, cardiogenic shock on femoral VA-ECMO 3.6k rpm and percutaneous microaxial pump P2, LV distending."


def test_generator_self_corrects_once_after_physics_failure(tmp_path: Path) -> None:
    llm = FakeLLM(bad_physics(), good())
    result = asyncio.run(gen.generate_scenario(VIGNETTE, "junior_fellow", llm, directory=tmp_path))
    assert result.attempts == 2 and len(llm.calls) == 2
    assert result.path == tmp_path / "gen_ami_shock.json" and result.path.exists()
    assert result.scenario.difficulty == "junior_fellow"  # requested difficulty wins
    second = llm.calls[1][1]
    assert [m["role"] for m in second] == ["user", "assistant", "user"]
    assert "physics: MAP" in second[2]["content"]
    assert "ScenarioDefinition" in llm.calls[0][0] and "breach('map_low')" in llm.calls[0][0]
    saved = ScenarioDefinition.model_validate_json(result.path.read_text())
    assert saved == result.scenario


def test_generator_feeds_back_schema_errors(tmp_path: Path) -> None:
    broken = good()
    broken["patient_baseline"]["lvef_percent"] = 90
    llm = FakeLLM("not json at all", good())
    asyncio.run(gen.generate_scenario(VIGNETTE, "senior_fellow", llm, directory=tmp_path))
    assert "not valid JSON" in llm.calls[1][1][2]["content"]
    llm = FakeLLM(broken, good())
    asyncio.run(gen.generate_scenario(VIGNETTE, "senior_fellow", llm, directory=tmp_path))
    assert "patient_baseline.lvef_percent" in llm.calls[1][1][2]["content"]


def test_generator_gives_up_after_one_correction(tmp_path: Path) -> None:
    llm = FakeLLM(bad_physics(), bad_physics())
    with pytest.raises(gen.ScenarioGenerationError) as exc:
        asyncio.run(gen.generate_scenario(VIGNETTE, "senior_fellow", llm, directory=tmp_path))
    assert len(llm.calls) == 2 and any("MAP" in e for e in exc.value.errors)
    assert not list(tmp_path.glob("*.json"))


def test_generator_renames_on_collision(tmp_path: Path) -> None:
    asyncio.run(gen.generate_scenario(VIGNETTE, "senior_fellow", FakeLLM(good()), directory=tmp_path))
    r2 = asyncio.run(gen.generate_scenario(VIGNETTE, "senior_fellow", FakeLLM(good()), directory=tmp_path))
    assert r2.scenario.scenario_id == "gen_ami_shock_2" and r2.path.name == "gen_ami_shock_2.json"


def test_phi_is_scrubbed_before_the_llm_sees_it(tmp_path: Path) -> None:
    vignette = ("Mr. Jonathan Whitaker, DOB 03/14/1961, MRN 00483921, admitted 2026-11-02 with STEMI and shock. "
                "Call his wife at (313) 555-0142. On VA-ECMO and percutaneous microaxial pump.")
    found = gen.detect_phi(vignette)
    assert {f.kind for f in found} >= {"name", "dob", "mrn", "date", "phone"}
    llm = FakeLLM(good())
    logs: list[str] = []
    asyncio.run(gen.generate_scenario(vignette, "senior_fellow", llm, directory=tmp_path, log=logs.append))
    sent = llm.calls[0][1][0]["content"]
    for leaked in ("Whitaker", "1961", "00483921", "2026-11-02", "555-0142"):
        assert leaked not in sent
    assert "[NAME]" in sent and "[MRN]" in sent
    assert any("possible PHI removed" in m for m in logs)
    with pytest.raises(gen.ScenarioGenerationError, match="Possible PHI"):
        asyncio.run(gen.generate_scenario(vignette, "senior_fellow", FakeLLM(good()), directory=tmp_path, strict_phi=True))
    # Clinical numbers are not PHI.
    assert gen.detect_phi("BP 82/50, HR 112, P8, 1:2 ratio, lactate 6.5, 3.6k rpm, 72-year-old") == []


def test_generated_phi_is_sent_back_for_correction(tmp_path: Path) -> None:
    leaky = good()
    leaky["clinical_vignette"] = "Handoff: Mrs. Alvarez, MRN 7712345, on femoral VA-ECMO and percutaneous microaxial pump at P2 since this morning."
    llm = FakeLLM(leaky, good())
    asyncio.run(gen.generate_scenario(VIGNETTE, "senior_fellow", llm, directory=tmp_path))
    assert "PHI-like content" in llm.calls[1][1][2]["content"]


def test_cli_with_injected_llm(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    vfile = tmp_path / "vignette.txt"
    vfile.write_text(VIGNETTE)
    code = gen.main(["--file", str(vfile), "--difficulty", "multidisciplinary_crisis", "--out-dir", str(tmp_path)], llm=FakeLLM(good()))
    assert code == 0 and (tmp_path / "gen_ami_shock.json").exists()
    assert "Physics dry run: PASS" in capsys.readouterr().err
    code = gen.main(["--vignette", VIGNETTE, "--dry-run", "--out-dir", str(tmp_path)], llm=FakeLLM(good()))
    assert code == 0 and json.loads(capsys.readouterr().out)["scenario_id"] == "gen_ami_shock"


def test_cli_without_key_explains(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    for k in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(gen, "load_dotenv", lambda *a, **k: None)
    assert gen.main(["--vignette", VIGNETTE]) == 3
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


# ------------------------------------------------------------------ listing
def test_generated_scenario_is_listed_by_api_and_playable() -> None:
    sid = "zz_test_generated_listing"
    path = SCENARIO_DIR / f"{sid}.json"
    try:
        d = good()
        llm = FakeLLM({**d, "scenario_id": sid})
        result = asyncio.run(gen.generate_scenario(VIGNETTE, "senior_fellow", llm))
        assert result.path == path
        with TestClient(app) as client:
            listed = {s["id"]: s for s in client.get("/api/scenarios").json()}
            assert listed[sid]["format"] == "definition" and listed[sid]["difficulty"] == "senior_fellow"
            assert set(listed[sid]["devices"]) == {"VA-ECMO", "Percutaneous microaxial pump"}
            assert listed["ecpella_shock"]["format"] == "legacy"
            assert sid in {s["id"] for s in client.get("/scenarios").json()}
            with client.websocket_connect(f"/ws/room/listing-test?scenario={sid}") as ws:
                welcome = ws.receive_json()
                assert welcome["scenario_id"] == sid
    finally:
        path.unlink(missing_ok=True)


def test_invalid_files_do_not_break_the_catalogue(tmp_path: Path) -> None:
    (tmp_path / "broken.json").write_text(json.dumps({"scenario_id": "broken", "title": "x"}))
    (tmp_path / f"{SAMPLE_ID}.json").write_text((SCENARIO_DIR / f"{SAMPLE_ID}.json").read_text())
    cat = {s["id"]: s for s in scenario_catalog(tmp_path)}
    assert cat["broken"]["valid"] is False and cat[SAMPLE_ID]["valid"] is True


# ------------------------------------------------------------------ debrief uses the authored rubric
def _session(actions: list[dict], breaches: list[dict] | None = None, comms: list[dict] | None = None) -> dict:
    return {
        "session_id": "s1", "room_id": "r1", "scenario_id": SAMPLE_ID, "scenario_title": "VV", "duration_s": 400.0,
        "breaches": breaches or [], "actions": actions, "communications": comms or [], "diagnostics": [],
        "scenario_events": [{"t_s": 120.0, "t": "T+02:00", "note": "Oxygenator clotting: transmembrane pressure rising"}],
        "trends": [{"t_s": float(t), "map": 95, "pcwp": 10, "total_flow": 6.0, "spo2": 96 if t < 250 else 90, "spo2_lower": 96,
                    "hr": 100, "cvp": 8, "pulse_pressure": 40} for t in range(400)],
    }


def _act(t: float, ctype: str, **cmd: object) -> dict:
    return {"t_s": t, "t": "", "actor": {"name": "Fellow", "role": "fellow", "kind": "human"}, "channel": "ui",
            "command_type": ctype, "command": {"type": ctype, **cmd}, "delta": {}, "response": {}}


def test_condition_timeline_semantics() -> None:
    s = _session([_act(150, "set_patient", ventilator_fio2=1.0)])
    assert condition_timeline("action('set_patient', ventilator_fio2__gte=0.8)", s, 120) == 150
    assert condition_timeline("action('set_patient', ventilator_fio2__gte=0.8)", s, 200) == 200  # already done
    assert condition_timeline("spo2 < 92", s, 0) == 250
    assert condition_timeline("action('set_ecmo')", s, 0) is None


def test_debrief_scores_the_authored_rubric() -> None:
    defn = load_definition(SAMPLE_ID)
    items = definition_rubric(defn)
    assert [i.id for i in items] == [a.id for a in defn.rubric.critical_actions]
    assert {i.id for i in rubric_for(SAMPLE_ID)} >= {i.id for i in items}
    s = _session(
        [_act(150, "set_patient", ventilator_fio2=1.0), _act(600, "ecmo_circuit_action", action="exchange_oxygenator")],
    )
    s["duration_s"] = 700.0
    s["diagnostics"] = [{"t_s": 170.0, "t": "T+02:50", "type": "circuit", "actor": None}]
    report = deterministic_report(s)
    by_id = {c.id: c for c in report.critical_actions}
    assert by_id["check_circuit"].status == "pass"  # 50 s after the clot event, target 90 s
    assert by_id["support_oxygenation"].status == "pass"
    assert by_id["call_for_change"].status == "partial"  # 480 s after the event, target 300 s
    assert by_id["avoid_hypotension"].status == "pass"
    assert by_id["check_circuit"].owner == "perfusionist" and by_id["check_circuit"].evidence[0].startswith("T+02:50")

    s2 = _session([], breaches=[{"key": "map_low", "label": "MAP < 55 mmHg", "onset_s": 300.0, "onset": "T+05:00",
                                 "resolved_s": None, "resolved": None, "duration_s": 100.0, "worst": 48}])
    by_id = {c.id: c for c in deterministic_report(s2).critical_actions}
    assert by_id["avoid_hypotension"].status == "missed" and by_id["support_oxygenation"].status == "missed"


def test_rubric_anchor_not_triggered_is_not_penalised() -> None:
    """An item whose triggering event never fired is left out of the score, neither passed nor missed."""
    s = _session([])
    s["scenario_events"] = []
    by_id = {c.id: c for c in deterministic_report(s).critical_actions}
    assert by_id["check_circuit"].status == "n/a" and "did not occur" in by_id["check_circuit"].evidence[0]
