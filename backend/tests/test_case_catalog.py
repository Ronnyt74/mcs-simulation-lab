"""Case library tags: every scenario is placed in a training level with topics and device filters."""

from __future__ import annotations

from app.engine.case_catalog import CASE_TAGS, DEVICE_FAMILIES, LEVELS, TOPICS, library_tags
from app.engine.scenario_loader import list_scenarios, scenario_catalog


def test_every_scenario_has_library_tags() -> None:
    missing = sorted(set(list_scenarios()) - set(CASE_TAGS))
    assert not missing, f"Add these scenarios to CASE_TAGS in app/engine/case_catalog.py: {missing}"


def test_no_stale_tags() -> None:
    stale = sorted(set(CASE_TAGS) - set(list_scenarios()))
    assert not stale, f"CASE_TAGS names scenarios that no longer exist: {stale}"


def test_tags_use_known_vocabulary() -> None:
    for sid, tags in CASE_TAGS.items():
        assert tags.level in LEVELS, sid
        assert tags.topics, f"{sid} needs at least one topic"
        assert set(tags.topics) <= set(TOPICS), sid
        assert set(tags.extra_devices) <= set(DEVICE_FAMILIES), sid


def test_catalogue_carries_level_format_devices_topics() -> None:
    by_id = {s["id"]: s for s in scenario_catalog()}
    assert by_id["healthy_baseline"]["level"] == "start"
    assert by_id["healthy_baseline"]["case_format"] == "sandbox"
    drill = by_id["preset_impella_suction"]
    assert drill["case_format"] == "drill" and drill["level"] == "foundations"
    assert drill["device_families"] == ["VA-ECMO", "Microaxial pump"]
    assert by_id["preset_la_fa_vad_shock"]["device_families"] == ["LA-FA VAD"]
    assert by_id["preset_temporary_bivad_bleeding"]["device_families"] == ["Temporary VAD / BiVAD"]
    mc = by_id["device_selection_post_mi_vsd_ecpella"]
    assert mc["level"] == "masterclass" and "Microaxial pump" in mc["device_families"]
    # Every MCS case except the sandbox, the pacing drill and the PV loop lab (no device) is on the device filter.
    no_device = sorted(s["id"] for s in by_id.values() if not s["device_families"])
    assert no_device == ["healthy_baseline", "preset_pacing_post_cardiotomy", "pv_loop_lab"]


def test_untagged_generated_case_falls_back_to_difficulty() -> None:
    t = library_tags("generated_case", ["VV-ECMO", "Surgical microaxial pump"], "junior_fellow")
    assert t["level"] == "foundations"
    assert t["case_format"] == "scenario"
    assert t["device_families"] == ["VV-ECMO", "Microaxial pump"]
    assert library_tags("generated_case", [], None)["level"] == "advanced"
