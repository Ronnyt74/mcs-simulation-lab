"""Decision nodes: the branch structure a scenario blueprint describes, graded from the session log.

A clinical scenario blueprint describes a case as a small state machine: at each **decision node** the
team faces one question, and every answer is one of a named set of **branches** - optimal, suboptimal,
harmful or a critical error - each with the physiological consequence it produces. This module turns
that description into something the simulator can grade:

* :class:`DecisionNode` holds the node's question, the learning objective it tests, when it opens
  (T+00:00 or a scenario event) and how long the team has;
* :class:`Branch` holds one answer, how to detect it in the session log (an action, a diagnostic or
  something said), and the consequence the engine produces when it is taken;
* :func:`evaluate` grades a node: optimal with nothing harmful = pass, optimal alongside a harmful or
  suboptimal move = partial, only a suboptimal branch = partial, harmful / critical only or nothing
  at all = missed. The branches the team did *not* take are printed as the answer key either way;
* :func:`decision_path` builds the debrief section: every node with the branch taken, the objectives
  each node tests, and the case's structured debriefing anchors.

Nothing here scripts physiology. The consequence text explains what the engine did; the numbers the
learner sees come from the engine, and the status comes from the log.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from app.engine.event_logger import fmt_t
from app.models.debrief import (
    BranchKind,
    BranchOption,
    BranchTaken,
    DebriefAnchor,
    DecisionNodeResult,
    DecisionPath,
    ObjectiveCheck,
)

Result = tuple[str, list[str]]
Pred = Callable[[dict], bool]
#: Finds the record (action, diagnostic or spoken line) that shows a branch was taken, in [start, end).
Finder = Callable[[dict, float, float], dict | None]

#: Branch kinds, worst last. ``critical_error`` is a harmful move that also stops the case progressing.
KIND_LABEL: dict[BranchKind, str] = {
    "optimal": "Optimal",
    "suboptimal": "Suboptimal",
    "harmful": "Harmful",
    "critical_error": "Critical error",
}
GOOD = ("optimal",)

NODE_GUIDELINE = (
    "Scenario blueprint decision node: each node tests one learning objective, and every answer is graded against the "
    "named branches for that node (optimal, suboptimal, harmful, critical error) with the physiological consequence the "
    "engine produced."
)


# ------------------------------------------------------------------ finders
def _fmt_action(a: dict) -> str:
    bits = [f"{k} {v}" for k, v in a["command"].items() if k != "type" and v is not None]
    return f"{a['t']} {a['command_type']}" + (f" ({', '.join(bits)})" if bits else "")


def did(pred: Pred, human_only: bool = True) -> Finder:
    """The first action in the window matching ``pred``."""

    def find(log: dict, start: float, end: float) -> dict | None:
        for a in log["actions"]:
            if not (start - 0.01 <= a["t_s"] < end):
                continue
            if human_only and (a.get("actor") or {}).get("kind") == "system":
                continue
            if pred(a):
                return {"t_s": a["t_s"], "t": a["t"], "how": _fmt_action(a)}
        return None

    return find


def diagnosed(*types: str) -> Finder:
    """The first echo / gas / circuit check / lab panel of these kinds in the window."""

    def find(log: dict, start: float, end: float) -> dict | None:
        for d in log.get("diagnostics", []):
            if start - 0.01 <= d["t_s"] < end and d["type"] in types:
                what = d["type"].upper() + (f" ({d['panel']})" if d.get("panel") else "")
                return {"t_s": d["t_s"], "t": d["t"], "how": f"{d['t']} {what} by {(d.get('actor') or {}).get('name', '?')}"}
        return None

    return find


def spoke(*words: str) -> Finder:
    """The first thing a person said in the window containing one of these words."""

    def find(log: dict, start: float, end: float) -> dict | None:
        for c in log.get("communications", []):
            if not (start - 0.01 <= c["t_s"] < end):
                continue
            if (c.get("actor") or {}).get("kind") not in (None, "human"):
                continue
            text = (c.get("text") or "").lower()
            if any(w in text for w in words):
                return {"t_s": c["t_s"], "t": c["t"], "how": f'{c["t"]} "{(c.get("text") or "").strip()}"'}
        return None

    return find


def never(pred: Pred, human_only: bool = True) -> Finder:
    """Restraint as a branch: matches when nothing in the window did ``pred``.

    Some cases are passed by *not* acting (offering no device to a patient who cannot benefit). The
    hit is recorded at the end of the window, because that is when the absence is established.
    """

    def find(log: dict, start: float, end: float) -> dict | None:
        if did(pred, human_only)(log, start, end) is not None:
            return None
        return {"t_s": end, "t": fmt_t(end), "how": "nothing of the kind was done in this window"}

    return find


def either(*finders: Finder) -> Finder:
    """The earliest record any of these finders returns."""

    def find(log: dict, start: float, end: float) -> dict | None:
        hits = [h for h in (f(log, start, end) for f in finders) if h is not None]
        return min(hits, key=lambda h: h["t_s"]) if hits else None

    return find


def is_cmd(command_type: str, **fields: object) -> Pred:
    def pred(a: dict) -> bool:
        return a["command_type"] == command_type and all(a["command"].get(k) == v for k, v in fields.items())

    return pred


def any_of(*preds: Pred) -> Pred:
    return lambda a: any(p(a) for p in preds)


def field_at_least(command_type: str, field_name: str, value: float, **fields: object) -> Pred:
    base = is_cmd(command_type, **fields)
    return lambda a: base(a) and (a["command"].get(field_name) or 0) >= value


def field_at_most(command_type: str, field_name: str, value: float, **fields: object) -> Pred:
    base = is_cmd(command_type, **fields)
    return lambda a: base(a) and (a["command"].get(field_name) is not None) and a["command"][field_name] <= value


def dropped(command_type: str, field_name: str, by: float = 0.0) -> Pred:
    """A setting the team turned down by at least ``by`` (uses the recorded parameter delta)."""

    def pred(a: dict) -> bool:
        if a["command_type"] != command_type:
            return False
        d = a["delta"].get(field_name) or {}
        f, t = d.get("from"), d.get("to")
        return f is not None and t is not None and f - t >= by

    return pred


def raised(command_type: str, field_name: str, by: float = 0.0) -> Pred:
    def pred(a: dict) -> bool:
        if a["command_type"] != command_type:
            return False
        d = a["delta"].get(field_name) or {}
        f, t = d.get("from"), d.get("to")
        return f is not None and t is not None and t - f >= by

    return pred


def infusion_at_least(drug: str, rate: float) -> Pred:
    return lambda a: (a["command_type"] == "set_infusion" and a["command"].get("drug") == drug
                      and (a["command"].get("rate") or a["command"].get("rate_mcg_kg_min") or 0) >= rate)


def infusion_raised(drug: str) -> Pred:
    def pred(a: dict) -> bool:
        if a["command_type"] != "set_infusion" or a["command"].get("drug") != drug:
            return False
        d = a["delta"].get("rate") or {}
        return (d.get("to") or 0) > (d.get("from") or 0)

    return pred


# ------------------------------------------------------------------ the structure
@dataclass(frozen=True)
class Branch:
    """One answer to a node's question."""

    kind: BranchKind
    label: str
    #: How the session log shows this branch was taken.
    detect: Finder
    #: What the simulated patient does on this branch (the engine produces the numbers). May be empty
    #: where the reasoning lives in the node's key points instead.
    consequence: str = ""
    #: Why, in one or two sentences. Printed whether or not the branch was taken.
    teaching: str = ""
    #: Only count this branch when no optimal branch was taken (e.g. "diuresis *instead of* venting").
    unless_optimal: bool = False


@dataclass(frozen=True)
class DecisionNode:
    key: str
    title: str
    #: The learning objective this node tests, in the blueprint's words.
    objective: str
    #: The decision the team has to make.
    question: str
    branches: tuple[Branch, ...]
    #: Scenario-event description prefix that opens the node; None = the case start.
    opens: str | None = None
    #: How long after the node opens a decision still counts.
    window_s: float = 600.0
    #: Answer key: the reasoning, printed either way.
    key_points: tuple[str, ...] = field(default=())
    owner: Literal["physician", "perfusionist", "nursing"] = "physician"
    domain: str = "Device & Circuit Management"
    weight: float = 1.5
    source: str = ""
    #: How a node that never opened is scored. Nodes that only open while the patient is still in
    #: trouble ("still in shock two hours on") are "n/a": a team whose earlier moves worked never
    #: faces the decision, so the node is left out of the score rather than passed for free.
    not_reached_status: Literal["n/a", "partial"] = "n/a"


@dataclass(frozen=True)
class CaseBlueprint:
    """A case authored as decision nodes, with the structured debriefing anchors for the discussion."""

    scenario_id: str
    nodes: tuple[DecisionNode, ...]
    anchors: tuple[tuple[str, str, str], ...] = field(default=())  # (title, text, source)
    note: str = ""


# ------------------------------------------------------------------ evaluation
def node_opened_at(log: dict, node: DecisionNode) -> float | None:
    if node.opens is None:
        return 0.0
    ev = next((e for e in log.get("scenario_events", []) if e["note"].startswith(node.opens)), None)
    return ev["t_s"] if ev else None


def _taken(log: dict, node: DecisionNode, t0: float) -> list[BranchTaken]:
    end = t0 + node.window_s
    hits = [(b, b.detect(log, t0, end)) for b in node.branches]
    took_optimal = any(h is not None and b.kind in GOOD for b, h in hits)
    out = [BranchTaken(kind=b.kind, label=b.label, t=h["t"], t_s=h["t_s"], evidence=h["how"], consequence=b.consequence)
           for b, h in hits if h is not None and not (b.unless_optimal and took_optimal)]
    return sorted(out, key=lambda b: b.t_s)


def _status(taken: list[BranchTaken]) -> str:
    kinds = {b.kind for b in taken}
    if not kinds:
        return "missed"
    good = bool(kinds & set(GOOD))
    bad = bool(kinds & {"harmful", "critical_error"})
    if good and not bad and "suboptimal" not in kinds:
        return "pass"
    if good:
        return "partial"
    if "suboptimal" in kinds and not bad:
        return "partial"
    return "missed"


def evaluate_node(log: dict, node: DecisionNode) -> DecisionNodeResult:
    t0 = node_opened_at(log, node)
    options = [BranchOption(kind=b.kind, label=b.label, consequence=b.consequence, teaching=b.teaching) for b in node.branches]
    if t0 is None:
        return DecisionNodeResult(
            key=node.key, title=node.title, objective=node.objective, question=node.question, opens_t=None,
            status="not_reached", taken=[], options=options, key_points=list(node.key_points), source=node.source,
            summary=("This decision point was not reached in this session; the answer key is below."
                     + (" The earlier management kept the patient out of this situation, so it is not counted against the team."
                        if node.not_reached_status == "n/a" else "")))
    taken = _taken(log, node, t0)
    status = _status(taken)
    if taken:
        first = taken[0]
        summary = f"{KIND_LABEL[first.kind].lower()} branch: {first.label} ({first.evidence})"
        if len(taken) > 1:
            summary += f", then {len(taken) - 1} more branch(es) on the same decision"
    else:
        summary = f"No decision was recorded in the {int(node.window_s / 60)} min after this node opened at {fmt_t(t0)}."
    return DecisionNodeResult(
        key=node.key, title=node.title, objective=node.objective, question=node.question, opens_t=fmt_t(t0),
        status=status, taken=taken, options=options, key_points=list(node.key_points), source=node.source, summary=summary)  # type: ignore[arg-type]


def evaluate(node: DecisionNode) -> Callable[[dict, dict], Result]:
    """Rubric evaluator for one node: status plus the branch taken, its consequence and the answer key."""

    def run(log: dict, _m: dict) -> Result:
        r = evaluate_node(log, node)
        lines = [f"Objective: {r.objective}", r.summary]
        for b in r.taken:
            lines.append(f"{KIND_LABEL[b.kind]} - {b.label} at {b.t}" + (f": {b.consequence}" if b.consequence else ""))
        for o in r.options:
            if o.kind in GOOD and not any(b.label == o.label for b in r.taken):
                lines.append(f"Answer key, the {KIND_LABEL[o.kind].lower()} branch - {o.label}"
                             + (f": {o.consequence}" if o.consequence else "")
                             + (f" {o.teaching}" if o.teaching else ""))
        lines.extend(r.key_points)
        if r.source:
            lines.append(f"Guidance: {r.source}")
        return (node.not_reached_status if r.status == "not_reached" else r.status), lines

    return run


# ------------------------------------------------------------------ debrief section
def decision_path(log: dict) -> DecisionPath | None:
    """The decision-path section of the debrief, or None for a case that is not authored as nodes."""
    from app.ai.blueprints import BLUEPRINTS
    from app.ai.derived_nodes import derived_blueprints
    from app.ai.family_nodes import family_blueprints
    from app.ai.drill_nodes import drill_blueprints
    from app.ai.ecmo_circuit_cases import circuit_blueprints
    from app.ai.iabp_nodes import iabp_blueprints
    from app.ai.masterclass_nodes import masterclass_blueprints
    from app.ai.vad_cases import vad_blueprints

    scenario_id = log.get("scenario_id", "")
    bp = (BLUEPRINTS.get(scenario_id) or iabp_blueprints().get(scenario_id) or family_blueprints().get(scenario_id)
          or masterclass_blueprints().get(scenario_id) or drill_blueprints().get(scenario_id)
          or derived_blueprints().get(scenario_id) or vad_blueprints().get(scenario_id)
          or circuit_blueprints().get(scenario_id))
    if bp is None or not log.get("trends"):
        return None
    results = [evaluate_node(log, n) for n in bp.nodes]
    by_key = {n.key: r for n, r in zip(bp.nodes, results)}
    objectives: list[ObjectiveCheck] = []
    for node in bp.nodes:
        r = by_key[node.key]
        existing = next((o for o in objectives if o.objective == node.objective), None)
        if existing is None:
            objectives.append(ObjectiveCheck(objective=node.objective, node_keys=[node.key], status=r.status))
        else:
            existing.node_keys.append(node.key)
            order = ["pass", "partial", "not_reached", "missed"]
            existing.status = max(existing.status, r.status, key=lambda s: order.index(s))  # type: ignore[arg-type]
    return DecisionPath(
        nodes=results,
        objectives=objectives,
        anchors=[DebriefAnchor(title=t, text=x, source=s) for t, x, s in bp.anchors],
        note=bp.note or "Each node is scored in the critical action checklist; the branches not taken are printed as the answer key.",
    )
