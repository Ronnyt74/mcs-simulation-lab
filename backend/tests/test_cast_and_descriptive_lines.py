"""AI teammates' cast (gender mix, names, voices fixed per case) and descriptive, non-leading lines."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from app.ai import escalation
from app.ai.cast import FEMALE_SHARE, build_cast, cast_role_for, prompt_roster, split_speaker
from app.ai.orders import interpret
from app.ai.prompts import SYSTEM_PROMPT
from app.engine.sim_runner import SimRunner
from app.scenarios.loader import list_scenarios

SCENARIO_DIR = Path(__file__).resolve().parents[1] / "app" / "scenarios"
LEADING = re.compile(
    r"\b(do you want|should we|should i|shall i|i suggest|we could|we need to|need to (change|come)|i'?d like to|"
    r"i want to|i think we should|okay to turn|what do you want for|please advise|consider)\b",
    re.I,
)


def test_cast_is_deterministic_per_case_and_varies_between_cases() -> None:
    a, b = build_cast("ecpella_shock"), build_cast("ecpella_shock")
    assert a == b
    ids = list_scenarios()
    casts = [build_cast(str(i)) for i in ids]
    assert len({c.members["ai_nurse"].name for c in casts}) > 5
    for c in casts:
        names = [m.first_name for m in c.members.values()]
        assert len(names) == len(set(names)), "no two teammates share a first name in one case"
        same_gender_voices = Counter((m.gender, m.openai_voice) for r, m in c.members.items() if r.startswith("ai_"))
        assert max(same_gender_voices.values()) == 1, "AI teammates of the same gender get different voices"
        for m in c.members.values():
            assert m.openai_voice in (("marin", "coral", "shimmer", "sage") if m.gender == "female" else ("cedar", "ash", "verse", "ballad"))


def test_gender_mix_tracks_the_cicu_workforce() -> None:
    n = 400
    female = Counter()
    for i in range(n):
        for role, m in build_cast(f"case_{i}").members.items():
            female[role] += m.gender == "female"
    for role, share in FEMALE_SHARE.items():
        assert abs(female[role] / n - share) < 0.08, role
    assert female["ai_nurse"] > female["ai_rt"] > female["ai_perfusionist"] > female["attending"]
    assert female["ai_nurse"] < n, "mostly, but not only, women at the bedside"


def test_physicians_are_doctors_and_handoff_actors_map_to_cast() -> None:
    c = build_cast("harlequin_lv_recovery")
    assert all(c.members[r].name.startswith("Dr ") for r in ("attending", "fellow", "resident"))
    assert cast_role_for("system", "AI Fellow (handoff)") == "fellow"
    assert cast_role_for("system", "AI APP (handoff)") == "app"
    assert cast_role_for("ai_rt", "AI Respiratory Therapist") == "ai_rt"
    assert cast_role_for("attending", "Dr Lee") is None
    assert "RN is " + c.members["ai_nurse"].name in prompt_roster(c)


def test_role_tag_picks_the_voice_and_is_not_spoken() -> None:
    assert split_speaker("RN: Norepinephrine to 0.15.") == ("ai_nurse", "Norepinephrine to 0.15.")
    assert split_speaker("  Perfusion: 3800 RPM.") == ("ai_perfusionist", "3800 RPM.")
    assert split_speaker("RT: peak 32.") == ("ai_rt", "peak 32.")
    assert split_speaker("MAP is 60.") == (None, "MAP is 60.")


def test_teammate_addressed_by_first_name() -> None:
    p = interpret("Maria, norepi to 0.1", None, {"maria": "ai_rt"})
    assert p.addressed is not None and p.addressed.role == "ai_rt"
    assert interpret("Maria, norepi to 0.1", None).addressed is None


def test_room_carries_the_cast() -> None:
    room = SimRunner("cast-room", "ecpella_shock")
    assert room.cast == build_cast("ecpella_shock")
    assert room.welcome().cast == room.cast


def test_escalation_callouts_describe_and_do_not_lead() -> None:
    for name in ("_suction_msg", "_av_msg", "_helium_msg", "_map_msg", "_disconnect_msg", "_high_peak_msg", "_plateau_msg", "_auto_peep_msg"):
        src = getattr(escalation, name).__code__.co_consts
        text = " ".join(c for c in src if isinstance(c, str))
        assert "?" not in text and not LEADING.search(text), name


def test_escalation_lines_on_live_frames_have_no_questions() -> None:
    room = SimRunner("esc-room", "preset_va_ecmo_lv_distension")
    room.scenario_runner.run(60.0)
    f = room.sim.frame()
    for w in escalation.WATCHES:
        line = w.message(f)
        assert "?" not in line and not LEADING.search(line), (w.key, line)


def test_prompt_tells_the_voice_team_to_describe_not_lead() -> None:
    assert "DESCRIBE, DON'T LEAD" in SYSTEM_PROMPT
    assert "suggest a direction" not in SYSTEM_PROMPT and "offers the fix" not in SYSTEM_PROMPT


def test_scripted_teammate_lines_do_not_lead() -> None:
    """RN / perfusionist / RT scenario callouts report what they see; physician teaching prompts may ask."""
    bad = []
    for path in sorted(SCENARIO_DIR.glob("*.json")):
        def walk(o: object) -> None:
            if isinstance(o, dict):
                c = o.get("callout")
                role, text = (c.get("role"), c.get("text")) if isinstance(c, dict) else (o.get("callout_role"), c)
                if isinstance(text, str) and role in ("nurse", "perfusionist", "respiratory_therapist", None) and LEADING.search(text):
                    bad.append((path.name, text))
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(json.loads(path.read_text()))
    assert not bad, bad


ECHO_ONLY = re.compile(r"\b(aortic valve|valve (is |barely )?open|TEE|echo|ballooning|smoke)\b", re.I)


def test_teammates_introduce_themselves_first_and_on_unprompted_reports() -> None:
    from app.models.timeline import AI_NURSE, AI_PERFUSIONIST

    room = SimRunner("intro-room", "ecpella_shock")
    rn, perf = room.cast.members["ai_nurse"], room.cast.members["ai_perfusionist"]
    first = room.record("readback", AI_NURSE, "Norepinephrine to 0.1.", "ai")
    assert first.intro == f"This is {rn.name}, RN."
    assert first.text == "Norepinephrine to 0.1."  # intro kept apart: debrief prefixes intact
    assert room.record("readback", AI_NURSE, "Dobutamine to 5.", "ai").intro is None
    assert room.record("callout", AI_NURSE, "MAP has been 48 for over 20 seconds.", "ai", unprompted=True).intro == f"This is {rn.name}, RN."
    assert room.record("result", AI_PERFUSIONIST, "Circuit: 3500 RPM.", "ai").intro == f"This is {perf.name}, perfusionist."
    assert room.record("speech", AI_PERFUSIONIST, "This is me already.", "ai", unprompted=True).intro is None
    # Restart: everyone introduces themselves again.
    room._reset("ecpella_shock")
    assert room.record("readback", AI_NURSE, "Okay.", "ai").intro is not None


def test_bedside_teammates_do_not_report_echo_findings() -> None:
    room = SimRunner("echo-room", "preset_va_ecmo_lv_distension")
    room.scenario_runner.run(60.0)
    f = room.sim.frame()
    for w in escalation.WATCHES:
        assert not ECHO_ONLY.search(w.message(f)), w.key
    assert "Aortic valve" not in __import__("app.ai.prompts", fromlist=["telemetry_summary"]).telemetry_summary(f)
    bad = []
    for path in sorted(SCENARIO_DIR.glob("*.json")):
        def walk(o: object) -> None:
            if isinstance(o, dict):
                c = o.get("callout")
                if isinstance(c, dict) and c.get("role") in ("nurse", "perfusionist", "respiratory_therapist") and ECHO_ONLY.search(c.get("text", "")):
                    bad.append((path.name, c["text"]))
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(json.loads(path.read_text()))
    assert not bad, bad


def test_alarm_messages_name_the_alarm_without_suggesting_a_fix() -> None:
    import ast

    advice = re.compile(r"\b(consider|check|reduce|give|replace|reconnect|restore|reposition|escalate|assess|evaluate|plan|"
                        r"remove|clamp,|de-air|change the|raise|lower|connect to|risk|will clot|look for)\b", re.I)
    bad = []
    for path in (Path(__file__).resolve().parents[1] / "app" / "engine").rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg == "message":
                text = ast.unparse(node.value)
                if advice.search(text):
                    bad.append((path.name, text))
    assert not bad, bad


def test_imaging_reports_are_posted_not_spoken() -> None:
    import asyncio

    from app.ai.agent_core import CareTeamAgent, LocalRoomPort
    from app.models.timeline import Actor

    room = SimRunner("report-room", "preset_va_ecmo_lv_distension")
    room.scenario_runner.run(20.0)
    room.last_frame = room.sim.frame()
    asyncio.run(CareTeamAgent(LocalRoomPort(room)).handle("let's get an echo", Actor(name="Dr T", role="attending")))
    echo = [e for e in room.timeline if e.text.startswith("Echo:")]
    assert echo and all(e.actor.kind == "system" and e.actor.name == "Echo report" for e in echo)
    assert any(d["type"] == "tee" for d in room.events.diagnostics)  # still counts for the debrief
