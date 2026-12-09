"""Every scenario carries a spoiler-free audience case summary, exposed in the scenario catalogue."""

from __future__ import annotations

import pytest

from app.engine.scenario_loader import scenario_catalog
from app.scenarios.loader import list_scenarios, load_scenario

# Words that would give away a scripted event or the expected fix if they appeared in a briefing.
SPOILERS = ("clot", "air in", "suction", "tamponade", "thrombus", "thrombosis", "helium", "migrat", "distend", "distension",
            "harlequin", "recirculat", "clot", "vent the", "re-explor", "speed ramp")


@pytest.mark.parametrize("sid", list_scenarios())
def test_scenario_has_case_summary_without_spoilers(sid: str) -> None:
    sc = load_scenario(sid)
    cs = sc.case_summary
    assert cs is not None, f"{sid} has no case_summary"
    assert cs.one_liner and cs.presentation and cs.situation and cs.support and cs.think_about
    text = " ".join([cs.one_liner, cs.presentation, cs.situation, *cs.history, *cs.support, *cs.think_about]).lower()
    leaked = [w for w in SPOILERS if w in text]
    assert not leaked, f"{sid} case summary gives away {leaked}"


def test_catalog_exposes_case_summary_and_patient() -> None:
    cat = {s["id"]: s for s in scenario_catalog()}
    entry = cat["preset_temporary_bivad_bleeding"]
    assert entry["case_summary"]["one_liner"]
    assert entry["patient"] == {"age_years": 57, "sex": "M", "weight_kg": 82}
    assert cat["vv_ards_membrane_failure"]["case_summary"]["situation"]  # definition-format file too
