"""Debrief answer keys for the bedside trap series (``impella_trap_*`` scenarios).

These cases are built from a faculty tutoring series: at each bedside the console looks as though it
is telling the team what to do, and it is not. The debrief item therefore does three things - it says
whether the team made the move the physiology called for, names the move that the trap invites, and
then prints the answer key and the bedside pearl, so the reasoning is in the report whether or not
the team got there.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from app.ai.masterclass import _act, _any, _first, _is, _said  # noqa: PLC2701 - shared log helpers

Result = tuple[str, list[str]]
Pred = Callable[[dict], bool]

TRAP_GUIDELINE = (
    "Bedside trap series: before acting on a pump console, ask in order - is the device where it should be; is blood "
    "reaching the chamber the pump drains; am I asking the pump for more than that chamber can give; is the ventricle "
    "unloaded appropriately; and is the support itself causing harm. With two pumps on one circulation, add: are the "
    "two pumps physiologically balanced?"
)

#: Commands that reduce left-sided microaxial support.
def _impella_at_most(p: int) -> Pred:
    return lambda a: a["command_type"] == "set_impella" and (a["command"].get("p_level") or 99) <= p


def _impella_at_least(p: int) -> Pred:
    return lambda a: a["command_type"] == "set_impella" and (a["command"].get("p_level") or 0) >= p


def _ecmo_rpm_at_most(rpm: float) -> Pred:
    return lambda a: a["command_type"] == "set_ecmo" and (a["command"].get("rpm") or 1e9) <= rpm


def _ecmo_rpm_at_least(rpm: float) -> Pred:
    return lambda a: a["command_type"] == "set_ecmo" and (a["command"].get("rpm") or 0) >= rpm


def _bolus_at_least(ml: float) -> Pred:
    return lambda a: a["command_type"] == "administer_bolus" and (a["command"].get("ml") or 0) >= ml


def _infusion_at_least(drug: str, rate: float) -> Pred:
    return lambda a: a["command_type"] == "set_infusion" and a["command"].get("drug") == drug and (a["command"].get("rate") or 0) >= rate


RV_SUPPORT: Pred = _any(_is("insert_impella", model="RP"), _is("insert_temporary_vad", config="RVAD"),
                        _infusion_at_least("dobutamine", 2.5), _infusion_at_least("milrinone", 0.125),
                        _infusion_at_least("inhaled_nitric_oxide", 5.0))


@dataclass(frozen=True)
class Trap:
    """One trap case: the move the physiology calls for, the move the console invites, and the key."""

    item_id: str
    action: str
    right: Pred
    right_text: str
    wrong: Pred
    wrong_text: str
    key: tuple[str, ...]
    pearl: str
    words: tuple[str, ...] = field(default=())
    words_text: str = ""
    missed_text: str = ""


def evaluate(trap: Trap) -> Callable[[dict, dict], Result]:
    def run(log: dict, _m: dict) -> Result:
        lines: list[str] = []
        status = "pass"
        good = _first(log, trap.right)
        bad = _first(log, trap.wrong)
        if good:
            lines.append(f"{trap.right_text} ({_act(good)})")
        else:
            lines.append(trap.missed_text or "The move the physiology called for was not made in this session.")
            status = "missed"
        if bad:
            lines.append(f"{trap.wrong_text} ({_act(bad)})")
            status = "partial" if status == "pass" else "missed"
        if trap.words:
            said = _said(log, *trap.words)
            if said:
                lines.append(f"Mechanism named out loud at {said['t']}: \"{(said.get('text') or '').strip()}\"")
            elif trap.words_text:
                lines.append(trap.words_text)
        lines.extend(trap.key)
        lines.append(f"Bedside pearl: {trap.pearl}")
        return status, lines

    return run


# ------------------------------------------------------------------ the series
TRAPS: dict[str, Trap] = {
    "impella_trap_low_flow_underfilled": Trap(
        item_id="trap_low_flow_underfilled",
        action="Low flow with inlet alarms: reduce support and restore filling rather than ask the pump for more",
        right=_any(_impella_at_most(5), _bolus_at_least(250)),
        right_text="Support reduced or filling restored",
        wrong=_impella_at_least(8),
        wrong_text="Performance level raised instead - the trap. At a higher speed the pump demands more blood than the ventricle can give, "
                   "so the inlet collapses against the wall more often, flow falls further and blood trauma rises",
        missed_text="Neither a lower performance level nor volume was given: the alarms were treated as a flow problem rather than a filling problem.",
        key=(
            "Answer key: the flow is low because the ventricle is underfilled, not because the pump is set too low. A low flow reading with a "
            "swinging flow, a low wedge and a low CVP after diuresis is the console telling you that its inlet is intermittently obstructed by "
            "an under-filled chamber. Raising the performance level increases the pump's demand on a chamber that cannot meet it.",
            "The two moves that work are to reduce the performance level so the pump asks for no more than the ventricle can deliver, and to "
            "restore preload (stop or reverse the diuresis, give volume if the filling pressures allow). Image the chamber and the inlet before "
            "or alongside, so that a malposition is not missed.",
        ),
        pearl="A suction alarm is not an instruction to give more speed, and it is not an instruction to give fluid either - it is a question about "
              "why the chamber the pump drains is empty.",
        words=("underfill", "under-fill", "preload", "hypovol", "empty", "diures", "volume"),
        words_text="The team did not voice why the chamber was empty (over-diuresis, hypovolaemia) - say the mechanism out loud so the whole bedside hears it.",
    ),
    "impella_trap_rv_failure_starves_the_pump": Trap(
        item_id="trap_rv_failure_starves_the_pump",
        action="CVP 22 with a wedge of 11: treat the right ventricle rather than fill the patient",
        right=RV_SUPPORT,
        right_text="Right ventricle supported (inotrope, pulmonary vasodilator or right-sided mechanical support)",
        wrong=_bolus_at_least(500),
        wrong_text="Large-volume fluid given into a congested right ventricle - the trap. More volume dilates a failing right ventricle further, "
                   "worsens tricuspid regurgitation and pushes the septum left, so left-sided filling gets worse rather than better",
        missed_text="The right ventricle was never supported: the left-sided pump was left to draw from a chamber the right heart cannot fill.",
        key=(
            "Answer key: the patient is not empty, the left ventricle is empty. A CVP of 22 with a wedge of 11 says blood is piling up in front of "
            "the right ventricle and not getting through the lungs. The left-sided pump can only pump what reaches the left ventricle, so its flow "
            "swings and its inlet alarms however much volume is in the venous system.",
            "The treatment is the right ventricle: afterload (pulmonary vasodilator, correct hypoxaemia and acidosis, ventilator settings), "
            "contractility (inotrope), rate and rhythm (a right-sided infarct needs atrial transport - consider pacing), and mechanical right-sided "
            "support when those are not enough. Meanwhile bring the left-sided pump down to what the filling allows.",
        ),
        pearl="Ask: is the patient empty, or is the left ventricle empty? A high CVP with a low wedge answers it.",
        words=("right ventric", "rv fail", "right heart", "septum", "tricuspid"),
        words_text="The right ventricle was not named as the cause: the CVP/wedge split is the finding to say out loud.",
    ),
    "impella_trap_flat_line_good_perfusion": Trap(
        item_id="trap_flat_line_good_perfusion",
        action="A nearly flat arterial trace with good perfusion: judge the support on perfusion, not on pulsatility",
        right=_any(_is("draw_abg"), _is("order_lab_panel", panel="oxygen_transport"),
                   _is("order_lab_panel", panel="cardiac_output_study"), _is("order_lab_panel", panel="hemolysis_bmp"),
                   _impella_at_most(6)),
        right_text="Perfusion checked (or support tested by reducing it) rather than chasing the waveform",
        wrong=_impella_at_least(9),
        wrong_text="Support raised to improve the waveform - the trap. More unloading empties the ventricle further, so the aortic valve stays shut, "
                   "pulsatility falls further and nothing about perfusion improves",
        missed_text="Perfusion was not checked and support was not tested: the decision rested on the shape of the arterial trace.",
        key=(
            "Answer key: low pulsatility is not low perfusion. Total systemic flow is native ejection plus pump flow, and a fully unloaded ventricle "
            "contributes almost nothing to the first term - so the arterial line flattens while total flow is adequate. This patient's lactate has "
            "fallen from 5.1 to 1.7, she is making 60 mL an hour and she is off pressors: the support is working.",
            "A closed aortic valve does raise two real questions - washout and anticoagulation, and whether the ventricle is being given any chance to "
            "recover. The answer to both is a controlled reduction in support with echo and filling pressures, not more support. If pulsatility returns "
            "and the pressure holds, the ventricle is taking work back.",
        ),
        pearl="Total systemic flow is native output plus pump flow. The arterial waveform tells you about the first term only.",
        words=("pulsatil", "total flow", "lactate", "perfus", "valve"),
        words_text="Nobody separated pulsatility from flow out loud - that sentence is the teaching point of this case.",
    ),
    "impella_trap_hemolysis_on_support": Trap(
        item_id="trap_hemolysis_on_support",
        action="Haemolysis on support: ask why it started now and treat the pump-patient mismatch",
        right=_impella_at_most(6),
        right_text="Support reduced to what the ventricle can feed",
        wrong=_impella_at_least(9),
        wrong_text="Performance level raised - the trap. A faster rotor in an inadequately filled chamber means more recurrent inlet obstruction and "
                   "more shear, so the free haemoglobin climbs faster",
        missed_text="Support was never reduced: the pump was left asking more of the ventricle than it could give while the free haemoglobin climbed.",
        key=(
            "Answer key: the device did not change between yesterday and today - the settings did. He haemolysed when the performance level went from "
            "P6 to P8 in a ventricle that the right heart is not filling. Recurrent inlet obstruction at a high rotor speed is a blood-trauma "
            "machine: the free haemoglobin went 18, 35, 58, 85 as the mismatch persisted.",
            "Work the differential rather than blame the device: inlet position and orientation (image it), under-filling from the right ventricle or "
            "hypovolaemia, rotor thrombosis (high motor current for the speed with a falling flow), and non-device causes of haemolysis. Here the "
            "position is acceptable and the chamber is small with a poor right ventricle, so the treatment is less speed plus right-sided support and "
            "filling - transfusion and attention to the kidneys treat the consequence, not the cause.",
        ),
        pearl="Haemolysis on a pump is a question, not a diagnosis: why now? The answer is usually the speed, the filling or the position.",
        words=("free h", "ldh", "hemoly", "haemoly", "shear", "position"),
        words_text="The haemolysis was not traced back to the speed change - that link is the point of the case.",
    ),
    "impella_trap_two_pumps_one_circulation": Trap(
        item_id="trap_two_pumps_one_circulation",
        action="Two pumps on one circulation: re-balance the pair instead of filling the patient",
        right=_any(_ecmo_rpm_at_most(3400), _impella_at_most(5)),
        right_text="The pair was re-balanced",
        wrong=_any(_impella_at_least(9), _ecmo_rpm_at_least(4500)),
        wrong_text="A pump was turned up instead - the trap. Neither flow is limited by speed here; more extracorporeal drainage leaves even less "
                   "blood to cross the lungs, and more left-sided speed asks more of a chamber that is already barely filled",
        missed_text="Neither pump was turned down: the alarms were treated with volume while the two pumps competed for the same venous return.",
        key=(
            "Answer key: both pumps draw on one circulation. High extracorporeal drainage takes blood out of the venous system before it can cross the "
            "lungs, so transpulmonary flow falls and the left ventricle - the chamber the left-sided pump has to empty - is barely filled. The left-sided "
            "pump then alarms and its flow swings. Fluid feeds both pumps for a few minutes and then the balance reasserts itself.",
            "Which pump comes down depends on the patient, not on a rule. Here the mean pressure is 76, mixed venous 75, lactate 1.6 and urine 75 mL an "
            "hour: he does not need 5 litres of extracorporeal flow, and he does need the ventricle kept unloaded on day three of a large anterior "
            "infarct - so take the circuit flow down and watch perfusion. In a patient who is only just perfusing on the circuit, the left-sided pump "
            "comes down instead and you accept a higher wedge. Either way, re-check perfusion after the change.",
        ),
        pearl="With two pumps, the sixth question is the one that matters: are my two pumps physiologically balanced?",
        words=("balanc", "drainage", "venous return", "transpulmonary", "competing", "too much flow"),
        words_text="The competition between the two pumps was not named out loud.",
    ),
}


def items(rubric_item: type) -> dict[str, list]:
    """SCENARIO_EXTRAS entries, built with rubrics.RubricItem (passed in to avoid an import cycle)."""
    return {
        scenario_id: [rubric_item(trap.item_id, trap.action, TRAP_GUIDELINE, "physician", "Hemodynamic Recognition",
                                  evaluate(trap), 1.5)]
        for scenario_id, trap in TRAPS.items()
    }
