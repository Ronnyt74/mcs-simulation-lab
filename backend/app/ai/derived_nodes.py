"""The older answer-key series, read as decision nodes so the whole library debriefs the same way.

The bedside trap series (:mod:`app.ai.impella_traps`) and the cardiogenic shock series
(:mod:`app.ai.shock_cases`) already store exactly what a decision node holds: the move the physiology
calls for, the move the bedside invites instead, the reasoning and the pearl. This module reads those
records as :class:`~app.ai.decision_nodes.DecisionNode` objects so those cases get the same
"Decision path" section in the debrief - the decision, the branch taken with its evidence, the
branches not taken and the teaching - without a word of new clinical text.

Nothing here is scored twice. These cases keep the rubric item they already had; only the debrief
section is added, and :func:`app.ai.blueprints.items` still registers items for the hand-authored
blueprint cases alone.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Protocol

from app.ai.decision_nodes import Branch, CaseBlueprint, DecisionNode, did, never

TRAP_FRAMEWORK = (
    "Bedside trap series: is the device where it should be; is blood reaching the chamber it drains; am I asking it for "
    "more than that chamber can give; is the ventricle unloaded appropriately; is the support itself causing harm; and "
    "with two pumps on one circulation, are they physiologically balanced?"
)

#: The trap series' own framing of what a node is for, used where the record carries no objective.
_OBJECTIVE = "Make the move the physiology calls for rather than the one the console invites"


class AnswerKey(Protocol):
    """The shape shared by ``Trap`` and ``ShockCase``."""

    item_id: str
    action: str
    right: Any
    right_text: str
    wrong: Any
    wrong_text: str
    key: tuple[str, ...]
    pearl: str
    words: tuple[str, ...]
    words_text: str


def _split(text: str) -> tuple[str, str]:
    """"Speed raised instead - the trap. The pump then demands..." -> label, consequence."""
    for sep in (" - ", ": "):
        head, found, tail = text.partition(sep)
        if found and len(head) <= 90 and tail:
            return head.strip(), tail.strip()
    return (text if len(text) <= 120 else text[:117].rstrip() + "...", "" if len(text) <= 120 else text)


def node_from_answer_key(
    case: AnswerKey,
    *,
    objective: str = _OBJECTIVE,
    source: str = TRAP_FRAMEWORK,
    domain: str = "Device & Circuit Management",
    inverted: bool = False,
) -> DecisionNode:
    """One decision node built from an existing answer key: its right move, its trap and its teaching."""
    right_label, right_consequence = _split(case.right_text)
    wrong_label, wrong_consequence = _split(case.wrong_text)
    optimal = Branch(
        kind="optimal",
        label=right_label,
        detect=never(case.wrong) if inverted else did(case.right),
        consequence=right_consequence,
    )
    harmful = Branch(
        kind="harmful",
        label=wrong_label,
        detect=did(case.wrong),
        consequence=wrong_consequence,
        unless_optimal=False,
    )
    key_points = list(case.key)
    if case.pearl:
        key_points.append(f"Bedside pearl: {case.pearl}")
    if case.words_text:
        key_points.append(case.words_text)
    return DecisionNode(
        key=case.item_id,
        title=_split(case.action)[0],
        objective=objective,
        question=case.action,
        branches=(optimal, harmful),
        opens=None,
        window_s=3600.0,  # these cases are one decision from start to finish
        key_points=tuple(key_points),
        domain=domain,
        source=source,
    )


@lru_cache(maxsize=1)
def derived_blueprints() -> dict[str, CaseBlueprint]:
    """Every case whose existing answer key can be read as a decision node, keyed by scenario id."""
    from app.ai.impella_traps import TRAPS
    from app.ai.shock_cases import CASES as SHOCK_CASES

    out: dict[str, CaseBlueprint] = {}
    note = ("This case was authored as a single bedside decision with an answer key. It is read here in the same "
            "structure as the blueprint cases: the decision, the branch taken, the branch the bedside invites, and the "
            "reasoning either way. It is scored once, in the critical action checklist above.")
    for scenario_id, trap in TRAPS.items():
        node = node_from_answer_key(trap)
        out[scenario_id] = CaseBlueprint(
            scenario_id=scenario_id,
            nodes=(node,),
            anchors=(("Bedside pearl", trap.pearl, "Bedside trap series"),) if trap.pearl else (),
            note=note,
        )
    for scenario_id, case in SHOCK_CASES.items():
        source = case.source + (f" ({case.grade})" if case.grade else "")
        node = node_from_answer_key(
            case,
            objective="Stage the shock, name the phenotype and choose support by mechanism and by the evidence",
            source=source,
            domain="Hemodynamic Recognition",
            inverted=case.inverted,
        )
        out[scenario_id] = CaseBlueprint(
            scenario_id=scenario_id,
            nodes=(node,),
            anchors=(("Bedside pearl", case.pearl, source),) if case.pearl else (),
            note=note,
        )
    return out
