"""Optional Claude conversation layer: off without a key, tagged replies, training rules enforced, offline fallback."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.ai import claude_team
from app.ai.agent_core import CareTeamAgent, LocalRoomPort
from app.engine.sim_runner import SimRunner
from app.models.timeline import Actor

DR = Actor(name="Dr Test", role="attending")
ALL = {"ai_nurse", "ai_perfusionist", "ai_rt"}


def _room() -> tuple[SimRunner, CareTeamAgent]:
    r = SimRunner("claude-chat", "preset_impella_suction")
    r.scenario_runner.run(30.0)
    r.last_frame = r.sim.frame()
    return r, CareTeamAgent(LocalRoomPort(r))


def test_off_without_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "MCS_AI_TEAM_LLM"):
        monkeypatch.delenv(k, raising=False)
    assert not claude_team.enabled()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert claude_team.enabled()
    monkeypatch.setenv("MCS_AI_TEAM_LLM", "off")
    assert not claude_team.enabled()


def test_parse_tagged_lines_and_silence() -> None:
    out = claude_team.parse_reply("RN: Hey Dr Test. She's 88 over 54, MAP 65.\nPerfusion: Flows are 3.2.", ALL, "ai_nurse")
    assert [(c.actor.role, c.text) for c in out] == [("ai_nurse", "Hey Dr Test. She's 88 over 54, MAP 65."), ("ai_perfusionist", "Flows are 3.2.")]
    assert claude_team.parse_reply("(silent)", ALL, "ai_nurse") == []
    assert claude_team.parse_reply("Doing okay, thanks.", ALL, "ai_rt")[0].actor.role == "ai_rt"
    assert claude_team.parse_reply("RT: Peaks 30.", {"ai_nurse"}, "ai_nurse") == []  # RT is staffed by a human


@pytest.mark.parametrize("line", [
    "RN: MAP's 52. Should we give some volume?",
    "RN: MAP 52, want me to bump the norepi?",
    "Perfusion: Flows are 2.1, I'd suggest coming down on the RPM.",
    "RN: MAP 52, and the aortic valve isn't opening.",
    "RN: I'll start norepi at 0.05.",
])
def test_rule_breaking_replies_are_rejected(line: str) -> None:
    assert claude_team.parse_reply(line, ALL, "ai_nurse") is None


def test_agent_uses_claude_and_falls_back_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    r, a = _room()
    rn = r.cast.members["ai_nurse"].first_name
    calls: list[dict] = []

    class FakeMessages:
        def __init__(self, reply: str) -> None:
            self.reply = reply

        async def create(self, **kw):  # noqa: ANN003, ANN201
            calls.append(kw)
            return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=self.reply)])

    monkeypatch.setenv("MCS_AI_TEAM_LLM", "claude")
    monkeypatch.setattr(claude_team, "_client", SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages("RN: Hey, good to see you. Long night?"))))
    rep = asyncio.run(a.handle(f"hi {rn}, how are you?", DR))
    assert rep[0].speech == "Hey, good to see you. Long night?" and rep[0].actor.role == "ai_nurse"
    kw = calls[-1]
    assert kw["model"] == "claude-opus-5-5" and kw["fallbacks"] == "default"
    assert "Bedside status" in kw["messages"][0]["content"] and "Dr Test" in kw["messages"][0]["content"]

    # A leading reply is dropped and the offline teammate answers instead.
    monkeypatch.setattr(claude_team, "_client", SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages("RN: MAP's low, should we start norepi?"))))
    rep = asyncio.run(a.handle("how's she doing?", DR))
    assert "should we" not in rep[0].speech and f"MAP {r.last_frame.vitals.mean_arterial_pressure}" in rep[0].speech

    # Orders never go to Claude: the deterministic interpreter executes them with a read-back.
    n = len(calls)
    rep = asyncio.run(a.handle("start norepinephrine at 0.05", DR))
    assert len(calls) == n and "orepinephrine" in rep[-1].speech


def test_self_introductions_are_stripped_because_the_app_adds_them() -> None:
    out = claude_team.parse_reply("Perfusion: Hi, Nadia on the pump. I'm at 4300 RPM getting 3.6 litres.", ALL, "ai_nurse")
    assert out[0].text == "Hi. I'm at 4300 RPM getting 3.6 litres."
    assert claude_team.parse_reply("RN: This is Keisha, RN. MAP's 42.", ALL, "ai_nurse")[0].text == "MAP's 42."
    assert claude_team.parse_reply("RN: I'm good, thanks. Busy one.", ALL, "ai_nurse")[0].text == "I'm good, thanks. Busy one."
