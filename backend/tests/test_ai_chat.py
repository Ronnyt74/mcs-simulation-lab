"""Offline AI teammates hold a brief, descriptive conversation and avoid redundant wording."""

from __future__ import annotations

import asyncio
import re

from app.ai import escalation
from app.ai.agent_core import CareTeamAgent, LocalRoomPort
from app.ai.chat import drips
from app.engine.sim_runner import SimRunner
from app.models.timeline import Actor

DR = Actor(name="Dr Test", role="attending")
LEADING = re.compile(r"\b(should we|do you want|i suggest|consider|we could|try)\b", re.I)


def _room(scenario: str = "preset_impella_suction") -> tuple[SimRunner, CareTeamAgent]:
    r = SimRunner("chat", scenario)
    r.scenario_runner.run(30.0)
    r.last_frame = r.sim.frame()
    return r, CareTeamAgent(LocalRoomPort(r))


def _say(agent: CareTeamAgent, text: str) -> list:
    return asyncio.run(agent.handle(text, DR))


def test_small_talk_gets_a_human_answer_not_an_order_prompt() -> None:
    r, a = _room()
    for text in ("hi everyone", "thanks", "how are you?", "who's here?"):
        rep = _say(a, text)
        assert rep and "how much" not in rep[0].speech.lower() and "drug or device" not in rep[0].speech, text
    assert _say(a, "ok") == []  # nothing to add
    names = [m.first_name for k, m in r.cast.members.items() if k.startswith("ai_")]
    assert all(n in _say(a, "who's here?")[0].speech for n in names)


def test_bedside_questions_are_answered_from_the_monitor_without_leading() -> None:
    r, a = _room()
    v = r.last_frame.vitals
    assert str(v.mean_arterial_pressure) in _say(a, "what's the MAP?")[0].speech
    status = _say(a, "how's she doing?")[0].speech
    assert f"MAP {v.mean_arterial_pressure}" in status
    for text in ("what do you think is going on?", "how does she look?", "any alarms?", "perfusion, how's it going?"):
        rep = _say(a, text)[0]
        assert not LEADING.search(rep.speech) and "aortic valve" not in rep.speech.lower(), (text, rep.speech)
    assert _say(a, "perfusion, how's it going?")[0].actor.role == "ai_perfusionist"


def test_unclear_order_still_asks_back() -> None:
    _, a = _room()
    rep = _say(a, "blah blah")
    assert rep[0].status == "needs_confirmation" and rep[0].speech.startswith("Sorry")


def test_no_redundant_none_lists() -> None:
    r, a = _room()
    f = r.last_frame
    assert drips(f) == "" or "0 " not in drips(f)
    line = escalation._map_msg(f)
    assert "Running:" not in line and "no pressors running" not in line
    assert "isn't running" in _say(a, "increase dobutamine")[0].speech


def test_repeat_callouts_are_worded_differently_and_not_reintroduced() -> None:
    esc = escalation.AlarmEscalator(escalate_after_s=1.0, repeat_s=1.0)
    r, _ = _room()
    f = r.last_frame
    texts = []
    for i in range(6):
        frame = f.model_copy(update={"sim_time_s": f.sim_time_s + i * 1.1})
        texts += [(c.text, c.repeat) for c in esc.observe(frame) if c.key == "impella_suction"]
    assert len(texts) == 3 and texts[1][0].startswith("Still the same") and texts[2][0].startswith("Again")
    assert [rep for _, rep in texts] == [False, True, True]


def test_questions_are_answered_not_treated_as_orders() -> None:
    r, a = _room("preset_va_ecmo_lv_distension")
    rn = r.cast.members["ai_nurse"].first_name
    rep = _say(a, f"{rn}, what pressors are running?")
    assert rep[0].status == "info" and "which drip" not in rep[0].speech.lower()
    assert "which drip" in _say(a, "turn up the pressor")[0].speech.lower()  # a vague order still asks back


def test_greeting_with_a_question_gets_the_update() -> None:
    r, a = _room("preset_va_ecmo_lv_distension")
    rep = _say(a, "Hi team, how's he doing?")[0].speech
    assert f"MAP {r.last_frame.vitals.mean_arterial_pressure}" in rep


def test_circuit_check_sounds_spoken_and_still_counts_for_the_debrief() -> None:
    r, a = _room("preset_va_ecmo_lv_distension")
    perf = r.cast.members["ai_perfusionist"].first_name
    line = _say(a, f"{perf}, how's the circuit looking?")[0].speech
    assert line.startswith("Circuit's running") and "RPM" in line and len(line) < 220
    assert any(d["type"] == "circuit" for d in r.events.diagnostics)


def test_status_says_how_things_moved() -> None:
    from app.ai.chat import respond

    r, _ = _room()
    f = r.last_frame
    m = f.vitals.mean_arterial_pressure
    falling = [{"t_s": float(t), "map": m + 12 - t // 10, "hr": 90, "spo2": 97, "cvp": 8} for t in range(0, 121)]
    line = respond("how's she doing now?", f, r.cast, None, 0, sex="F", trends=falling)[0].text
    assert "from" in line and "minute" in line, line
    flat = [{"t_s": float(t), "map": m, "hr": 90, "spo2": 97, "cvp": 8} for t in range(0, 121)]
    assert "same" in respond("how's she doing now?", f, r.cast, None, 0, trends=flat)[0].text.lower() or \
        "not much change" in respond("how's she doing now?", f, r.cast, None, 0, trends=flat)[0].text.lower()
    assert not respond("hi team, how's she doing?", f, r.cast, None, 4)[0].text.startswith("Hi there. Okay")


def test_asking_again_gets_what_changed_not_the_full_readout() -> None:
    r, a = _room("preset_va_ecmo_lv_distension")
    first = _say(a, "how's he doing?")[0].speech
    assert "CVP" in first
    again = _say(a, "how's he doing now?")[0].speech
    assert ("same" in again.lower() or "change" in again.lower() or "last" in again) and "CVP" not in again, again
    # The patient moves: the nurse says what moved, from what, and since when.
    f = r.last_frame
    r.last_frame = f.model_copy(update={"sim_time_s": f.sim_time_s + 60, "vitals": f.vitals.model_copy(update={"mean_arterial_pressure": f.vitals.mean_arterial_pressure + 6})})
    moved = _say(a, "how's he doing?")[0].speech
    assert f"from {f.vitals.mean_arterial_pressure} to {f.vitals.mean_arterial_pressure + 6}" in moved and "over the last minute" in moved, moved
    perf = r.cast.members["ai_perfusionist"].first_name
    assert _say(a, f"{perf}, how's the circuit?")[0].speech.startswith("Circuit's running")
    assert _say(a, f"{perf}, how's the circuit?")[0].speech.startswith("Circuit's the same")
    assert sum(d["type"] == "circuit" for d in r.events.diagnostics) == 2  # both count as circuit checks
