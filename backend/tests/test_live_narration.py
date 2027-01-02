"""Every number a teammate says must be a number that is on a screen.

A scripted line used to carry typed-in readings ("flow 1.8 to 3.6 with a suction alarm"), so a learner
could hear a figure the console never showed. Scenario text now carries placeholders that are filled from
the running simulation when the line is spoken. These tests keep it that way.
"""

from __future__ import annotations

import json
import re

import pytest

from app.engine.devices.impella import Impella
from app.engine.narration import READINGS, flow_phrase, render, tokens
from app.engine.scenario_loader import speaking_delay
from app.models.scenario import ScenarioDefinition
from app.scenarios.loader import SCENARIO_DIR, build_simulation, list_scenarios, load_scenario

pytestmark = pytest.mark.variability

# Words a reading is reported by, followed by a figure: "mean pressure 58", "wedge of 21", "flow is 3.4".
READING_WORDS = (
    "mean pressure|mean|map|cvp|wedge|pcwp|pa pressure|index|cardiac index|lactate|"
    "saturation|sats|mixed venous|pulse pressure|augmented peak|flow|power|pulsatility index|"
    "delta-p|gradient|drainage pressure|purge pressure|motor current|speed"
)
SAYS_A_NUMBER = re.compile(rf"\b({READING_WORDS})\b(\s+(is|of|at|reads?|was))?\s+(minus\s+)?\d", re.I)
# A figure that belongs to the history rather than to a screen now.
HISTORY = re.compile(
    r"\b(was|were|had|yesterday|overnight|ago|before|last (night|week|clinic|study|visit)|baseline|"
    r"earlier|this morning|last month|on arrival|pre-|prior|at implant|in clinic|admission|"
    r"hours?|days?|minutes?|weeks?|months?|years?|, it was|he ran|she ran|they ran|used to)\b", re.I)
SENTENCE = re.compile(r"(?<=[.;])\s+")


def _definitions() -> list[ScenarioDefinition]:
    out = []
    for path in sorted(SCENARIO_DIR.glob("*.json")):
        data = json.loads(path.read_text())
        if "scenario_id" in data:
            out.append(ScenarioDefinition.model_validate(data))
    return out


def _spoken(defn: ScenarioDefinition) -> list[tuple[str, str]]:
    lines = [("clinical_vignette", defn.clinical_vignette)]
    lines += [(e.id, e.callout.text) for e in defn.events if e.callout]
    return lines


def test_no_scripted_line_types_in_a_current_reading() -> None:
    offenders: list[str] = []
    for defn in _definitions():
        for where, text in _spoken(defn):
            for sentence in SENTENCE.split(text):
                if SAYS_A_NUMBER.search(sentence) and not HISTORY.search(sentence):
                    offenders.append(f"{defn.scenario_id} / {where}: {sentence.strip()}")
    assert not offenders, "these lines state a reading that the engine did not produce:\n" + "\n".join(offenders)


def test_every_case_reads_at_least_one_live_value() -> None:
    thin = [d.scenario_id for d in _definitions()
            if not any(tokens(text) for _, text in _spoken(d))]
    assert not thin, f"no live readings anywhere in: {thin}"


def test_rendered_values_are_the_values_on_the_monitor() -> None:
    r = build_simulation(load_scenario("impella_trap_high_wedge_with_suction"))
    r.run(40)
    sim = r.sim
    text = render("Mean pressure {map}, CVP {cvp}, wedge {pcwp}, the flow is {imp_flow}.", sim)
    v = sim.vitals()
    assert text is not None
    assert f"Mean pressure {v.mean_arterial_pressure}" in text
    assert f"CVP {v.cvp}" in text and f"wedge {v.pcwp}" in text
    assert READINGS["imp_flow"](sim) in text


def test_the_flow_a_teammate_reads_is_the_flow_the_console_showed() -> None:
    """The low-CVP suction drill: the nurse's range has to be the range on the console."""
    r = build_simulation(load_scenario("preset_impella_suction_empty_patient"))
    r.run(30)
    imp: Impella = r.sim.impella
    assert imp.suction, "this drill opens in suction"
    said = READINGS["imp_flow"](r.sim)
    low, high = imp.recent_flow.low, imp.recent_flow.high
    assert said == flow_phrase(low, high)
    assert high - low > 0.5, "the console itself must swing, not just the words"
    seen = []
    for _ in range(24):
        r.run(0.5)
        seen.append(imp.flow_lpm)
    # Everything the console displayed over the next seconds sits inside the range that was read out
    # (widened only by what a fresh episode can add).
    assert min(seen) > low - 1.0 and max(seen) < high + 1.0, (low, high, min(seen), max(seen))


def test_a_sentence_about_a_device_that_is_gone_is_dropped() -> None:
    r = build_simulation(load_scenario("preset_impella_suction_empty_patient"))
    r.run(20)
    text = "Mean pressure {map}. The pump flow is {imp_flow}."
    assert "pump flow" in (render(text, r.sim) or "")
    r.sim.impella = None
    out = render(text, r.sim)
    assert out is not None and "pump flow" not in out and "Mean pressure" in out


def test_a_line_about_a_change_is_spoken_after_the_change_has_acted() -> None:
    defns = {d.scenario_id: d for d in _definitions()}
    rp = defns["impella_rp_high_pulmonary_load"]
    worsens = next(e for e in rp.events if e.id == "load_worsens")
    assert worsens.changes and tokens(worsens.callout.text)
    assert speaking_delay(worsens) >= 10.0, "the nurse must not read the numbers before the change acts"
    plain = next(e for e in rp.events if e.id == "echo_rv")
    assert speaking_delay(plain) == 0.0


def test_the_rendered_line_reads_as_a_sentence() -> None:
    for scenario_id in ("preset_impella_suction_empty_patient", "iabp_late_deflation_post_mi",
                        "lvad_rv_failure_starves_the_pump", "vv_ards_membrane_failure"):
        r = build_simulation(load_scenario(scenario_id))
        r.run(30)
        defn = load_scenario(scenario_id).definition
        for _, text in _spoken(defn):
            out = render(text, r.sim)
            if out is None:
                continue
            assert "{" not in out and "}" not in out
            assert "  " not in out, out
            assert not re.search(r"\s[,.;]", out), out
