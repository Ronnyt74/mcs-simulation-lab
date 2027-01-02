"""Debrief answer keys for the circuit-pressure and haemolysis cases (``vv_ecmo_more_speed_no_more_flow``,
``va_ecmo_hemolysis_not_the_drainage``).

A faculty tutoring pair built on four numbers that are only meaningful together: **speed, flow,
pressures, haemolysis**. One case puts a large speed rise that bought almost no flow next to a
drainage pressure of minus 160 and a climbing plasma-free haemoglobin; the other puts an equally
high plasma-free haemoglobin next to a perfectly normal drainage pressure, so the shear has to be
looked for somewhere else - across an oxygenator whose resistance has quadrupled at an unchanged
flow.

Both cases are graded on one bedside decision, with the move the console invites printed beside it,
in the same shape as the other answer-key series, so this module also reads as decision nodes for the
debrief's decision path.

Device names stay generic for learners (ACCME Standard 1/2).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache

from app.ai.masterclass import _act, _any, _first, _is, _said  # noqa: PLC2701 - shared log helpers

Result = tuple[str, list[str]]
Pred = Callable[[dict], bool]

CIRCUIT_FRAMEWORK = (
    "Circuit series: read speed, flow, pressures and haemolysis together, never one alone. A speed rise that buys flow is one "
    "situation; a large speed rise that buys almost none, with a drainage pressure far more negative, is drainage limitation; a "
    "rising pressure gradient across the oxygenator at the same or a falling flow is a rising resistance. Then walk the circuit "
    "from the patient to the drainage cannula, the drainage pressure, the pump, the oxygenator and the return cannula, and ask at "
    "each step whether blood is being sheared there."
)

WALK_THE_CIRCUIT = (
    "A plasma-free haemoglobin is not a diagnosis; it is a question about where the mechanical stress is. Walk the circuit: the "
    "patient (is there enough venous return?), the drainage cannula (position, kink, size, chatter), the drainage pressure (is the "
    "suction excessive?), the pump (is the speed disproportionate to the flow achieved? pump-head thrombus?), the oxygenator (is the "
    "gradient rising at a comparable flow? visible clot? deteriorating gas transfer?) and the return cannula (is the downstream "
    "resistance high?)."
)

RESISTANCE_NOT_GRADIENT = (
    "A pressure gradient cannot be read without the flow it was measured at: resistance is roughly the gradient divided by the "
    "flow, so a gradient normally rises as flow rises. Sixty mmHg at 6 L/min can be less worrying than 60 mmHg at 2 L/min. What "
    "matters is a gradient rising at the same or a falling blood flow."
)

ELSO_CIRCUIT = ("ELSO circuit guidance: drainage-limited flow (chatter, drainage pressure beyond about -100 mmHg) is treated by "
                "lowering pump speed and fixing the cause - volume, cannula position and size, intra-abdominal or intrathoracic "
                "pressure - never by more speed; excessive negative inlet pressure causes haemolysis and cavitation.")
ELSO_HAEMOLYSIS = ("ELSO anticoagulation and haemolysis guidance: a rising plasma-free haemoglobin and LDH with falling platelets "
                   "localise to a mechanical source - excessive suction, pump-head thrombus or a thrombosing oxygenator; trend "
                   "membrane resistance (gradient / flow), review anticoagulation, and change the component on the trend rather "
                   "than waiting for gas transfer to fail.")


# ------------------------------------------------------------------ predicates
def _ecmo_at_most(rpm: float) -> Pred:
    return lambda a: (a["command_type"] == "set_ecmo" and a["command"].get("rpm") is not None
                      and a["command"]["rpm"] <= rpm)


def _ecmo_at_least(rpm: float) -> Pred:
    return lambda a: a["command_type"] == "set_ecmo" and (a["command"].get("rpm") or 0) >= rpm


def _bolus_at_least(ml: float) -> Pred:
    return lambda a: a["command_type"] == "administer_bolus" and (a["command"].get("ml") or 0) >= ml


def _infusion_at_least(drug: str, rate: float) -> Pred:
    return lambda a: (a["command_type"] == "set_infusion" and a["command"].get("drug") == drug
                      and (a["command"].get("rate") or a["command"].get("rate_mcg_kg_min") or 0) >= rate)


def _infusion_stopped(drug: str) -> Pred:
    return lambda a: (a["command_type"] == "set_infusion" and a["command"].get("drug") == drug
                      and (a["command"].get("rate") if a["command"].get("rate") is not None else 99) <= 0)


@dataclass(frozen=True)
class CircuitCase:
    """One case: the move the physiology calls for, the move the console invites, and the key."""

    item_id: str
    action: str
    right: Pred
    right_text: str
    wrong: Pred
    wrong_text: str
    key: tuple[str, ...]
    pearl: str
    source: str = ELSO_CIRCUIT
    words: tuple[str, ...] = field(default=())
    words_text: str = ""
    missed_text: str = ""


def evaluate(case: CircuitCase) -> Callable[[dict, dict], Result]:
    def run(log: dict, _m: dict) -> Result:
        lines: list[str] = []
        status = "pass"
        good, bad = _first(log, case.right), _first(log, case.wrong)
        if good:
            lines.append(f"{case.right_text} ({_act(good)})")
        else:
            lines.append(case.missed_text or "The move the physiology called for was not made in this session.")
            status = "missed"
        if bad:
            lines.append(f"{case.wrong_text} ({_act(bad)})")
            status = "partial" if status == "pass" else "missed"
        if case.words:
            said = _said(log, *case.words)
            if said:
                lines.append(f"Mechanism named out loud at {said['t']}: \"{(said.get('text') or '').strip()}\"")
            elif case.words_text:
                lines.append(case.words_text)
        lines.extend(case.key)
        lines.append(f"Bedside pearl: {case.pearl}")
        lines.append(f"Guidance: {case.source}")
        return status, lines

    return run


# ================================================================== the pair
CASES: dict[str, CircuitCase] = {
    # ------------------------------------------------- 1. the speed went up, the flow did not
    "vv_ecmo_more_speed_no_more_flow": CircuitCase(
        item_id="circuit_speed_without_flow",
        action="A speed rise that bought no flow, with a drainage pressure of about -160 and a rising plasma-free haemoglobin: "
               "lower the speed and restore the venous volume, do not go up again",
        right=_any(_ecmo_at_most(3600), _bolus_at_least(250), _is("transfuse_blood_product", product="prbc"),
                   _infusion_stopped("furosemide")),
        right_text="The suction was relieved - pump speed brought down, volume restored, or the overnight diuretic stopped",
        wrong=_ecmo_at_least(4600),
        wrong_text="The speed was taken up again - the trap. The vein is already being pulled onto the cannula, so the extra "
                   "revolutions go into a more negative drainage pressure and more red-cell destruction, not into flow",
        missed_text="Nothing was done about the suction: the pump was left pulling at about -160 mmHg on a patient who is three "
                    "and a half litres down.",
        key=(
            "Answer key: the three numbers answer the question before the patient is touched. Speed went from 3200 to 4300, a very "
            "large increase. Flow went from 4.5 to about 5 litres, almost nothing for it. The drainage pressure went from -45 to "
            "about -160. A pump pulling far harder and receiving barely more blood is not short of power; it is short of blood. The "
            "limiting step is drainage.",
            "The fourth number tells you what that suction is costing. Plasma-free haemoglobin is 78 and climbing, LDH is up and "
            "the urine is dark: red cells are being destroyed in the negative-pressure zone between the vein and the pump inlet, "
            "where the vein is being sucked intermittently onto the cannula holes. Free haemoglobin is nephrotoxic, so the kidney "
            "is the second casualty.",
            "The cause is upstream of the circuit entirely: about three and a half litres of diuresis overnight, a fallen central "
            "venous pressure and a collapsing inferior vena cava. Less volume in the venous capacitance means less blood presented "
            "to the drainage cannula, so flow fell; flow falling lowered the circuit's share of the cardiac output and with it the "
            "arterial saturation; the falling saturation is what invited the speed increase. The speed increase then produced the "
            "suction and the haemolysis.",
            "So: bring the speed down until the drainage pressure is tolerable, give volume back (and stop taking it away), and "
            "only then ask how much flow this cannula can carry at an acceptable drainage pressure. If the answer is less than the "
            "patient needs, the next move is a bigger or a second drainage cannula - not more revolutions through the one that is "
            "already at its ceiling.",
            "Taking the speed to 4600 is the one move guaranteed to make every number worse: the drainage pressure falls further, "
            "the flow does not move, and the free haemoglobin keeps rising.",
        ),
        pearl="When a large speed rise buys almost no flow and a much more negative drainage pressure, the limit is drainage, not pump power.",
        words=("drainage", "preload", "venous return", "volume", "hypovol", "diure", "suction"),
        words_text="Nobody named the limiting step out loud: the flow is limited by what reaches the drainage cannula, not by the pump.",
        source=f"{ELSO_CIRCUIT} {ELSO_HAEMOLYSIS}",
    ),
    # ------------------------------------------------- 2. haemolysis with a normal drainage pressure
    "va_ecmo_hemolysis_not_the_drainage": CircuitCase(
        item_id="circuit_shear_at_the_oxygenator",
        action="Plasma-free haemoglobin 110 with a drainage pressure of only -50 and a gradient that has more than doubled at a "
               "lower flow: change the oxygenator and repair the anticoagulation",
        right=_any(_is("ecmo_circuit_action", action="exchange_oxygenator"), _infusion_at_least("heparin", 10.0),
                   _infusion_at_least("bivalirudin", 0.05), _is("order_lab_panel", panel="hemolysis_bmp"),
                   _is("order_lab_panel", panel="coags_act")),
        right_text="The search moved downstream of the pump: the circuit and the haematology were interrogated, the oxygenator "
                   "changed and the anticoagulation repaired",
        wrong=_ecmo_at_least(4400),
        wrong_text="Pump speed was raised to hold the flow across the thrombosing bundle - the trap. It buys a little flow at the "
                   "price of a higher gradient, more pressure on the inlet side and more shear through the same clot, and the clot "
                   "goes on growing",
        missed_text="Neither the circuit nor the anticoagulation was addressed while the gradient climbed.",
        key=(
            "Answer key: start by using the normal number. A drainage pressure of about -50 at an unchanged flow says the pump is "
            "not pulling excessively on the patient, so the suction mechanism that explains most ECMO haemolysis is not this one. "
            "That moves the search downstream of the pump inlet.",
            "The abnormal number is the oxygenator gradient. Yesterday it was 35 mmHg at 4.2 L/min - about 8 mmHg per litre of "
            "flow. Today it is in the high seventies at closer to 3 L/min - about 25 mmHg per litre. The resistance across the "
            "bundle has roughly tripled, and it has done so at a lower flow, which is the part that makes it convincing.",
            "The haematological domain fits the same story: plasma-free haemoglobin 18 to 110, LDH up, platelets 190 to 96, and "
            "twelve hours without heparin with an anti-Xa of 0.12 to explain why. Blood is being destroyed and platelets consumed "
            "as they are forced through a clotting blood path.",
            "Gas transfer is the last thing to fail and must not be waited for. The post-oxygenator gases in this case are still "
            "excellent, because the fibres downstream of the clot go on working; the membrane has failed hydraulically long before "
            "it fails at exchange. The decision is made on the resistance trend, the haemolysis and the platelets: change the "
            "oxygenator, repair the anticoagulation that allowed the thrombus, and look at the rest of the circuit and the pump "
            "head while the component is off.",
            "Raising the speed treats the flow display rather than the patient. The clot is the resistance; pushing more blood "
            "through it raises the inlet-side pressure and the shear and leaves the cause untouched.",
        ),
        pearl="A normal drainage pressure does not exclude haemolysis. It only tells you where not to look.",
        words=("oxygenator", "membrane", "resistance", "gradient", "thromb", "clot", "anticoag", "anti-xa", "heparin"),
        words_text="The shear was never localised out loud: with a normal drainage pressure, the gradient across the oxygenator is "
                   "the number that names the site.",
        source=f"{ELSO_HAEMOLYSIS} {RESISTANCE_NOT_GRADIENT}",
    ),
}


def items(rubric_item: type) -> dict[str, list]:
    """SCENARIO_EXTRAS entries, built with rubrics.RubricItem (passed in to avoid an import cycle)."""
    return {
        scenario_id: [rubric_item(case.item_id, case.action, CIRCUIT_FRAMEWORK, "physician", "Hemodynamic Recognition",
                                  evaluate(case), 1.5)]
        for scenario_id, case in CASES.items()
    }


@lru_cache(maxsize=1)
def circuit_blueprints() -> dict:
    """These cases read as decision nodes, so the debrief shows the same decision path as the rest."""
    from app.ai.decision_nodes import CaseBlueprint
    from app.ai.derived_nodes import node_from_answer_key

    note = ("This case was authored as a single bedside decision with an answer key. It is read here in the same structure as the "
            "blueprint cases: the decision, the branch taken, the branch the console invites, and the reasoning either way. It is "
            "scored once, in the critical action checklist above.")
    out: dict[str, CaseBlueprint] = {}
    for scenario_id, case in CASES.items():
        node = node_from_answer_key(
            case,
            objective="Read speed, flow, circuit pressures and haemolysis together, and localise the shear before changing a setting",
            source=f"{CIRCUIT_FRAMEWORK} Source: {case.source}",
            domain="Device & Circuit Management",
        )
        out[scenario_id] = CaseBlueprint(
            scenario_id=scenario_id,
            nodes=(node,),
            anchors=(
                ("Walk the circuit", WALK_THE_CIRCUIT, ELSO_HAEMOLYSIS),
                ("A gradient needs its flow", RESISTANCE_NOT_GRADIENT, ELSO_HAEMOLYSIS),
                ("Bedside pearl", case.pearl, case.source),
            ),
            note=note,
        )
    return out
