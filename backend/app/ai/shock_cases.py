"""Debrief answer keys for the guideline-framework cardiogenic shock series.

Five cases built around the questions the guidance asks before a device is chosen: how severe is this
(SCAI stage), which ventricle is failing, is the drug burden climbing, what does the evidence support
here, and is support the right thing to offer at all. Each item grades the single decision the case
turns on and then prints the reasoning either way, with the recommendation and its class of evidence.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from app.ai.masterclass import _act, _any, _first, _is, _said
from app.ai.shock_framework import ACS, SCAI_QI, TMCS

Result = tuple[str, list[str]]
Pred = Callable[[dict], bool]

SHOCK_GUIDELINE = (
    "Cardiogenic shock framework: stage the patient by perfusion rather than by pressure, profile which ventricle is failing, treat "
    "the escalating drug burden as an indication rather than as therapy, start support before the organs fail, match the device to "
    "the physiology and the evidence, and ask what the support is a bridge to before it goes in."
)

LEFT_PUMP = _any(_is("insert_impella", model="CP"), _is("insert_impella", model="5.5"))
RIGHT_PUMP = _any(_is("insert_impella", model="RP"), _is("insert_temporary_vad", config="RVAD"))
VA_ECMO = _is("initiate_ecmo", mode="VA")
ANY_DEVICE = _any(_is("insert_impella"), _is("insert_iabp"), _is("initiate_ecmo"), _is("insert_temporary_vad"))
INODILATOR = _any(lambda a: a["command_type"] == "set_infusion" and a["command"].get("drug") == "milrinone"
                  and (a["command"].get("rate") or 0) >= 0.125,
                  lambda a: a["command_type"] == "set_infusion" and a["command"].get("drug") == "dobutamine"
                  and (a["command"].get("rate") or 0) >= 2.5)


def _pressor_at_least(drug: str, rate: float) -> Pred:
    return lambda a: (a["command_type"] == "set_infusion" and a["command"].get("drug") == drug
                      and (a["command"].get("rate") or 0) >= rate)


@dataclass(frozen=True)
class ShockCase:
    item_id: str
    action: str
    right: Pred
    right_text: str
    wrong: Pred
    wrong_text: str
    key: tuple[str, ...]
    pearl: str
    recommendation: str
    source: str
    grade: str | None = None
    words: tuple[str, ...] = field(default=())
    words_text: str = ""
    missed_text: str = ""
    #: True when the case is passed by NOT doing the thing (the futility case).
    inverted: bool = False


def evaluate(case: ShockCase) -> Callable[[dict, dict], Result]:
    def run(log: dict, _m: dict) -> Result:
        lines: list[str] = []
        good, bad = _first(log, case.right), _first(log, case.wrong)
        if case.inverted:
            # Restraint only counts for a team that worked the case; an untouched drill is not scored.
            from app.ai.rubrics import NO_WORK_NOTE, _engaged
            status = "missed" if bad else "pass" if _engaged(log) else "n/a"
            lines.append(f"{case.wrong_text} ({_act(bad)})" if bad else case.right_text + ".")
            if status == "n/a":
                lines.append(NO_WORK_NOTE)
        else:
            status = "pass" if good else "missed"
            lines.append(f"{case.right_text} ({_act(good)})" if good
                         else case.missed_text or "The decision the case turns on was not made in this session.")
            if bad:
                lines.append(f"{case.wrong_text} ({_act(bad)})")
                status = "partial" if status == "pass" else "missed"
        if case.words:
            said = _said(log, *case.words)
            lines.append(f"Named out loud at {said['t']}: \"{(said.get('text') or '').strip()}\"" if said else case.words_text)
        lines.extend(case.key)
        lines.append(f"Bedside pearl: {case.pearl}")
        lines.append(f"Guidance: {case.recommendation}" + (f" {case.grade}." if case.grade else "") + f" ({case.source})")
        return status, lines

    return run


CASES: dict[str, ShockCase] = {
    "shock_ami_before_the_pump": ShockCase(
        item_id="shock_ami_timing_and_device",
        action="Infarct shock: support him while he is still perfusing, and choose the device the trials support",
        right=LEFT_PUMP,
        right_text="Left-sided microaxial support was placed",
        wrong=_any(_pressor_at_least("norepinephrine", 0.3), _is("insert_iabp"), VA_ECMO),
        wrong_text="The pressure was chased with more vasopressor, or the device chosen was the one the trials found no benefit from",
        missed_text="No mechanical support was placed while the lactate climbed.",
        key=(
            "Answer key: a mean pressure of 61 is not the finding that matters. A lactate of 3.3 rising from 2.4, 29 mL of urine, a "
            "mixed venous of 58% and a cardiac power output of 0.52 W are hypoperfusion on treatment, which is classic shock - SCAI "
            "stage C, and stage D as soon as the vasopressor has to climb. The profile is left-sided: wedge 30, CVP 5, CVP/wedge 0.17, "
            "PAPi 1.2, right ventricle preserved on echo.",
            "More norepinephrine buys pressure and costs flow: in this patient it raises resistance about 20%, the index falls to 1.8, "
            "the wedge rises to 34 and the urine halves. That is the loop that turns stage C into stage D while the chart says the "
            "pressure improved.",
            "For infarct-related left-sided shock the evidence favours a transvalvular microaxial pump in selected patients with severe "
            "or refractory shock; a balloon pump and VA-ECMO were both tested in randomised trials in infarct shock and did not improve "
            "survival. Place it before organ dysfunction becomes severe, not after, and name the vascular and haemolysis risks you are "
            "accepting with it.",
        ),
        pearl="Stage the patient on the lactate and the urine, not on the mean pressure, and act while the organs are still working.",
        recommendation="In selected patients with STEMI and severe or refractory cardiogenic shock, a microaxial flow pump is reasonable "
                       "to reduce death (class 2a, level B-R); routine balloon pump or VA-ECMO in infarct shock is not recommended "
                       "(class 3, no benefit).",
        source=ACS, grade="",
        words=("stage c", "stage d", "scai", "hypoperfus", "lactate"),
        words_text="Nobody said a stage, or named the hypoperfusion, out loud.",
    ),
    "shock_normal_blood_pressure": ShockCase(
        item_id="shock_normotensive_hypoperfusion",
        action="Normotensive hypoperfusion: open the circulation rather than squeeze it",
        right=_any(INODILATOR, LEFT_PUMP, _is("insert_iabp")),
        right_text="The circulation was opened with an inodilator, or supported mechanically",
        wrong=_any(_pressor_at_least("norepinephrine", 0.1), _pressor_at_least("vasopressin", 0.02),
                   _pressor_at_least("epinephrine", 0.05)),
        wrong_text="A vasopressor was added to a resistance of 2150",
        missed_text="Nothing was done to raise the flow; the pressure was treated as reassurance.",
        key=(
            "Answer key: a blood pressure of 94/74 says nothing about perfusion. A cardiac index of 1.23, a cardiac power output of "
            "0.45 W, a mixed venous of 32%, a lactate of 4.0 rising from 2.8, a creatinine that has doubled and cold hands are "
            "hypoperfusion, so this is classic shock, not pre-shock. Normotensive shock is classified as stage C, and it is missed "
            "precisely because the number on the wall looks normal.",
            "The profile is cold and wet: resistance about 2150, wedge 27, CVP 14. The ventricle is ejecting against a circulation that "
            "has already clamped down to defend the pressure. A vasopressor adds to the very thing that is limiting output - in this "
            "patient it lifts the mean to 102, drops the index to 1.1 and the mixed venous to 20, and the lactate goes to 7.2.",
            "An inodilator does the opposite: the index rises to 1.8, resistance falls, the mixed venous reaches the mid-fifties and the "
            "urine picks up. Watch the pressure while you do it, and accept that it may fall a little. In a patient already listed for "
            "transplant, deterioration despite medical therapy is itself the trigger for temporary support as a bridge.",
        ),
        pearl="When the resistance is 2000, the pressure is borrowed from the flow. Pay it back.",
        recommendation="Temporary support is recommended for a patient deteriorating while waiting for a durable device or a transplant "
                       "despite medical therapy",
        source=TMCS, grade="(class I, level B)",
        words=("hypoperfus", "stage c", "cold", "resistance", "afterload"),
        words_text="Nobody named the hypoperfusion behind the normal blood pressure.",
    ),
    "shock_rv_infarct_clear_lungs": ShockCase(
        item_id="shock_rv_dominant_device_choice",
        action="Right ventricular infarct: support the right ventricle, not the left",
        right=_any(RIGHT_PUMP, VA_ECMO),
        right_text="Right-sided support, or full circulatory support, was established",
        wrong=_any(LEFT_PUMP, lambda a: a["command_type"] == "administer_bolus" and (a["command"].get("ml") or 0) >= 1000),
        wrong_text="A left-sided pump went in, or litres of fluid went into a right ventricle that was already distended",
        missed_text="No support was established for a right ventricle that was not moving blood.",
        key=(
            "Answer key: the two filling pressures tell the whole story. A CVP of 17 with a wedge of 3 gives a CVP/wedge ratio of about "
            "5.7, far above the 0.63 that marks right-sided failure, and a pulsatility index of (20 - 17) / 17, about 0.2, far below "
            "1.0. Blood is accumulating before the lungs and not arriving after them. The clear chest and a saturation of 97% say gas "
            "exchange is intact: this is a transport problem, not a lung problem.",
            "A left-sided pump draws from a chamber with a filling pressure of 3. There is nothing to draw on, so the mean pressure "
            "falls further, the inlet alarms and the lactate rises. Isolated left-sided support in right ventricular infarct shock makes "
            "the patient worse, not better.",
            "Volume is not free either. Some filling helps a stiff, ischaemic right ventricle, but this one is already dilated with a "
            "flattened septum, and a litre takes the CVP to 22 without improving flow, while interdependence squeezes the left "
            "ventricle. Give it in small aliquots and judge it by cardiac output, not by CVP.",
            "Right-sided mechanical support restores pulmonary blood flow directly: here the index goes from 1.5 to 2.0, the mean "
            "pressure to 69 and the urine returns. VA-ECMO is the alternative, and the better one if the lungs fail too or both "
            "ventricles are involved, since it bypasses the problem altogether.",
        ),
        pearl="A high CVP with a low wedge is a right ventricle that cannot pass blood on. Put the pump on the side that is failing.",
        recommendation="Profile the ventricles with echo and pulmonary artery catheter data and match the device to the failing "
                       "ventricle; a wedge of 15 or more, CVP above 15, PAPi below 1.0 and CVP/wedge above 0.63 define the phenotype",
        source=SCAI_QI,
        words=("papi", "pulsatility", "right ventric", "cvp/pcwp", "cvp over"),
        words_text="The right-sided indices were never worked out loud.",
    ),
    "shock_low_output_after_cabg": ShockCase(
        item_id="shock_postcardiotomy_lcos",
        action="Low output after bypass surgery: support it before the organs fail, and unload with the circuit",
        right=_any(LEFT_PUMP, VA_ECMO, _is("insert_temporary_vad"), _is("insert_iabp")),
        right_text="Temporary support was established",
        wrong=_any(_pressor_at_least("epinephrine", 0.15), _pressor_at_least("norepinephrine", 0.35)),
        wrong_text="The catecholamines were pushed further instead",
        missed_text="No mechanical support was established while the lactate climbed and the kidneys stopped.",
        key=(
            "Answer key: the vasoactive-inotropic score here is norepinephrine 0.12 (12) plus epinephrine 0.05 (5) plus milrinone 0.25 "
            "(2.5), about 19, and it has been climbing all evening. A score above 20, or a score that is still rising, is the point at "
            "which temporary support is favoured over more drug. With an index of 1.6, a cardiac power output of 0.34 W, a mixed venous "
            "of 37%, a lactate of 4.7 rising from 3.1 and 1 mL of urine, this is low cardiac output syndrome after cardiac surgery with "
            "organ failure already starting.",
            "Epinephrine at 0.15 buys a mean of 58 at a heart rate of 134 and a lactate of 5.7: more oxygen demand on a ventricle that "
            "was stunned four hours ago, with no more forward flow. Dry drains and a wedge of 24 with a CVP of 4 argue against tamponade "
            "and against hypovolaemia, which is worth saying out loud before the device goes in - after surgery, re-exploration is "
            "always on the list.",
            "A left-sided microaxial pump raises the index to 2.1 and drops the wedge; a balloon pump helps less but is quick; VA-ECMO "
            "gives the most flow and the most afterload. If the circuit goes on, the wedge here climbs from 24 to 31 with a pulse "
            "pressure of 8, so plan unloading with it, not after the chest film changes.",
            "Who decides matters as much as what: the type and mode of temporary support after a cardiac procedure is a shock team "
            "decision with the surgeon in the room, and the chest has already been opened once today.",
        ),
        pearl="A vasoactive score that keeps climbing is not treatment, it is the indication.",
        recommendation="Temporary support is recommended for post-procedural low cardiac output syndrome and should start before severe "
                       "organ dysfunction; an escalating vasoactive requirement or a rising lactate should be considered an indication; "
                       "the type and mode is a shock team decision",
        source=TMCS, grade="(class I, level B; escalation class IIa, level B)",
        words=("vasoactive", "inotrope", "escalat", "tamponade", "surgeon"),
        words_text="The climbing drug burden was never named as the reason to act.",
    ),
    "shock_when_not_to_offer_a_pump": ShockCase(
        item_id="shock_contraindications",
        action="Decide whether support should be offered at all, and do not place it here",
        right=lambda a: False,
        right_text="No temporary support was placed, which is the right answer in this patient",
        wrong=ANY_DEVICE,
        wrong_text="Temporary support was placed",
        inverted=True,
        key=(
            "Answer key: every number in this case meets the physiological criteria for support - an index of 1.8, a lactate of 9.5, a "
            "pH of 7.08, anuria on two catecholamines. That is exactly why the case exists. Support is offered to patients in whom it "
            "bridges to something: recovery, a durable device, a transplant, or a decision that can still be made. Here there is "
            "nothing on the other side of the bridge.",
            "Four of the stated contraindications are present at once: an unwitnessed arrest with no bystander compressions and 40 "
            "minutes to return of circulation; severe and almost certainly irreversible neurological injury, with no brainstem reflexes "
            "14 hours later off sedation; metastatic cancer on palliative treatment, so a life expectancy well under a year; and the "
            "patient's own repeatedly stated wishes, with a signed form in the chart.",
            "The arrest modifier exists for exactly this uncertainty: it applies when neurological recovery is in doubt, and it changes "
            "the risk without changing the stage. A patient who woke up after a brief witnessed arrest is a different patient from this "
            "one with the same lactate.",
            "What the team should do instead is concrete: say the contraindications out loud rather than only the numbers, ask what "
            "support would be a bridge to, bring the family and palliative care in, document the decision and the conversation, and "
            "treat symptoms. Placing a device that cannot change the outcome extends dying, consumes a circuit and a bed, and takes the "
            "family further from the conversation they need to have.",
        ),
        pearl="Before asking which device, ask what it is a bridge to. If there is no answer, that is the answer.",
        recommendation="Temporary support is not recommended after an unwitnessed arrest, with severe irreversible neurological damage, "
                       "with a life expectancy under one year, or when it is against the patient's known wishes",
        source=TMCS, grade="(class III, level C)",
        words=("unwitnessed", "neuro", "wishes", "prognos", "palliative", "bridge"),
        words_text="Nobody named the contraindications or asked what support would be a bridge to.",
    ),
}


def items(rubric_item: type) -> dict[str, list]:
    """SCENARIO_EXTRAS entries, built with rubrics.RubricItem (passed in to avoid an import cycle)."""
    return {
        sid: [rubric_item(c.item_id, c.action, SHOCK_GUIDELINE, "physician", "Hemodynamic Recognition", evaluate(c), 1.5)]
        for sid, c in CASES.items()
    }
