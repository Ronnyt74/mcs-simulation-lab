"""Debrief answer keys for the assist-device teaching series (``lvad_*``, ``rvad_*``, ``bivad_*``).

A faculty tutoring set that works through one sentence: **a low pump flow is a finding, not a
diagnosis**. Each case puts the same number - a flow that has fallen, or a flow the console says has
risen - in front of a different mechanism: a right ventricle that cannot deliver, a systemic pressure
that raises the pump's pressure head, a thrombosed rotor whose power is read as flow, a regurgitant
aortic valve that recirculates the output, a diuresed patient whose ventricle collapses onto the
inflow, a pericardium that stops both ventricles filling, and then the same questions asked of a
right-sided pump and of two pumps in series.

Each entry grades the single decision the case turns on, names the move the console invites instead,
and prints the reasoning either way - the same shape as the other answer-key series, so
:mod:`app.ai.vad_cases` also reads as decision nodes for the debrief's decision path.

Device names stay generic for learners (ACCME Standard 1/2): "durable LVAD", "temporary centrifugal
right-sided pump", never a trade name.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache

from app.ai.masterclass import _act, _any, _first, _is, _said  # noqa: PLC2701 - shared log helpers

Result = tuple[str, list[str]]
Pred = Callable[[dict], bool]

VAD_GUIDELINE = (
    "Assist-device series: a flow number is a finding, not a diagnosis. Before changing a setting, ask in order - is blood "
    "reaching the chamber this pump drains; what pressure head is the pump working against; is the number on the console "
    "measured or computed; is the output recirculating instead of perfusing; and, with two pumps in series, which of them "
    "is the limiting step and where is blood accumulating?"
)

ISHLT = "2023 ISHLT guidelines for mechanical circulatory support"
TMCS = "2025 EACTS/STS/AATS guidelines on temporary mechanical circulatory support in adult cardiac surgery"


# ------------------------------------------------------------------ predicates
def _hm3_at_least(rpm: float) -> Pred:
    return lambda a: a["command_type"] == "set_heartmate3" and (a["command"].get("speed_rpm") or 0) >= rpm


def _hm3_at_most(rpm: float) -> Pred:
    return lambda a: (a["command_type"] == "set_heartmate3" and a["command"].get("speed_rpm") is not None
                      and a["command"]["speed_rpm"] <= rpm)


def _vad_at_least(vad: str, rpm: float) -> Pred:
    return lambda a: (a["command_type"] == "set_temporary_vad" and a["command"].get("vad") == vad
                      and (a["command"].get("speed_rpm") or 0) >= rpm)


def _vad_at_most(vad: str, rpm: float) -> Pred:
    return lambda a: (a["command_type"] == "set_temporary_vad" and a["command"].get("vad") == vad
                      and a["command"].get("speed_rpm") is not None and a["command"]["speed_rpm"] <= rpm)


def _bolus_at_least(ml: float) -> Pred:
    return lambda a: a["command_type"] == "administer_bolus" and (a["command"].get("ml") or 0) >= ml


def _infusion_at_least(drug: str, rate: float) -> Pred:
    return lambda a: (a["command_type"] == "set_infusion" and a["command"].get("drug") == drug
                      and (a["command"].get("rate") or a["command"].get("rate_mcg_kg_min") or 0) >= rate)


def _infusion_at_most(drug: str, rate: float) -> Pred:
    return lambda a: (a["command_type"] == "set_infusion" and a["command"].get("drug") == drug
                      and (a["command"].get("rate") if a["command"].get("rate") is not None
                           else a["command"].get("rate_mcg_kg_min", 99)) <= rate)


RV_SUPPORT: Pred = _any(_infusion_at_least("milrinone", 0.125), _infusion_at_least("dobutamine", 2.5),
                        _infusion_at_least("inhaled_nitric_oxide", 5.0), _is("insert_temporary_vad", config="RVAD"),
                        _is("insert_impella", model="RP"))
LEFT_SUPPORT: Pred = _any(_is("insert_temporary_vad", config="LVAD"), _is("insert_impella", model="5.5"),
                          _is("insert_impella", model="CP"), _is("insert_iabp"))
DECONGEST: Pred = _any(_is("administer_diuretic"), _infusion_at_least("furosemide", 5.0), _is("start_crrt"),
                       _is("set_crrt"), _is("crrt_action"))
#: An echo-guided speed ramp study on the durable pump console.
RAMP: Pred = _is("set_heartmate3", speed_ramp="start")
#: Looking rather than adjusting: haemolysis / chemistry panel, output study, film, gases, ramp study.
DIAGNOSE: Pred = _any(_is("order_lab_panel"), _is("order_cxr"), _is("draw_abg"), RAMP)


@dataclass(frozen=True)
class VadCase:
    """One case: the move the physiology calls for, the move the console invites, and the key."""

    item_id: str
    action: str
    right: Pred
    right_text: str
    wrong: Pred
    wrong_text: str
    key: tuple[str, ...]
    pearl: str
    source: str = ISHLT
    words: tuple[str, ...] = field(default=())
    words_text: str = ""
    missed_text: str = ""


def evaluate(case: VadCase) -> Callable[[dict, dict], Result]:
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


# ================================================================== the series
CASES: dict[str, VadCase] = {
    # -------------------------------------------------------------- 1. the right ventricle starves the pump
    "lvad_rv_failure_starves_the_pump": VadCase(
        item_id="vad_rv_failure_starves_the_pump",
        action="A durable pump flow that has fallen with a central venous pressure of 22: treat the right ventricle, do not raise the speed",
        right=RV_SUPPORT,
        right_text="The right ventricle was supported (inodilator, pulmonary vasodilator or right-sided mechanical support)",
        wrong=_any(_hm3_at_least(5400), _bolus_at_least(500)),
        wrong_text="The speed was raised, or a large bolus was given - the trap. More speed asks a chamber nothing is filling for more "
                   "blood, so the ventricle empties further, the septum shifts further left and ectopy follows; volume into a congested "
                   "right ventricle raises its pressure much more than its output",
        missed_text="The right ventricle was never supported: the pump was left drawing on a chamber the right heart cannot fill.",
        key=(
            "Answer key: this is not primarily a pump problem. It is a right-sided supply problem presenting as low pump flow. Follow the "
            "circulation: right atrium, a failing right ventricle, less flow across the lungs, less pulmonary venous return, an underfilled "
            "left ventricle, and therefore less to the pump - so the displayed flow falls at an unchanged speed.",
            "The pressures make the diagnosis. A central venous pressure of 22 says blood is piling up in front of the right ventricle; a "
            "wedge of 4 says the left side is underfilled; the two together, with a dilated right ventricle, severe tricuspid regurgitation, "
            "a small left ventricle and a septum shifted leftwards, is right ventricular failure, not inadequate support.",
            "The pulsatility index falls here, because less blood arrives for the native ventricle to add its systolic contribution to. That "
            "is the opposite of what happens when a high systemic pressure lowers the flow, where the index rises - the two mechanisms are "
            "separated by the filling pressures and by which way the index moves.",
            "Raising the speed makes every other problem worse: the ventricle is decompressed further, the septum is pulled further to the "
            "left, right ventricular geometry and tricuspid regurgitation worsen, right-sided output falls again, and inflow suction with "
            "ventricular ectopy follows. The treatment is the right ventricle - afterload (pulmonary vasodilator, correct hypoxaemia, "
            "hypercapnia and acidosis, lower PEEP as oxygenation allows), contractility (inodilator), rate and rhythm - and temporary "
            "right-sided mechanical support when that is not enough.",
        ),
        pearl="A low pump flow does not necessarily mean inadequate support. It can mean inadequate delivery to the pump.",
        words=("right ventric", "rv fail", "right heart", "preload", "underfill", "under-fill", "septum"),
        words_text="Nobody named the right ventricle out loud: the high central venous pressure with a low wedge is the sentence to say.",
    ),
    # -------------------------------------------------------------- 2. afterload lowers the flow
    "lvad_afterload_lowers_the_flow": VadCase(
        item_id="vad_afterload_lowers_the_flow",
        action="Flow down and pulsatility index up with a mean pressure of 107: lower the afterload, do not raise the speed",
        right=_any(_infusion_at_least("nicardipine", 2.5), _infusion_at_least("milrinone", 0.125),
                   _infusion_at_most("norepinephrine", 0.0),
                   _infusion_at_most("vasopressin", 0.0), _is("order_lab_panel"), _is("draw_abg")),
        right_text="Systemic afterload was addressed, or perfusion was checked rather than the flow number chased",
        wrong=_hm3_at_least(5400),
        wrong_text="The speed was raised instead - the trap. It buys a little flow at the cost of more pump work against the same "
                   "pressure, and it does nothing about the reason the flow fell",
        missed_text="Neither the afterload nor the patient's perfusion was addressed: the decision rested on the flow reading alone.",
        key=(
            "Answer key: the problem here is afterload, not preload. At a fixed speed a continuous-flow pump delivers less blood the larger "
            "the pressure difference it has to work across, so a mean pressure of 107 lowers the flow without anything changing inside the "
            "pump. The left ventricle is not small, the septum is midline, right ventricular function is unchanged and there are no suction "
            "events: nothing points at supply.",
            "Why the pulsatility index rises rather than falls: as less blood leaves through the pump, the ventricle holds more, so the native "
            "contraction contributes more to each cycle. Systolic pressure in the ventricle rises higher, the pressure difference across the "
            "pump swings more widely through the beat, and pump flow becomes more pulsatile - the index goes up. The echo confirms it from the "
            "other side: the aortic valve is opening on most beats again, because the ventricle is now generating enough pressure to open it "
            "even against the higher aortic pressure.",
            "Compare the two cases directly. Right ventricular failure: flow down, wedge down, central venous pressure up, ventricle small, "
            "index down, raising the speed is harmful. High afterload: flow down, wedge preserved or up, central venous pressure normal, "
            "ventricle normal or larger, index up, raising the speed does not treat the cause.",
            "Treatment is blood pressure control: an arterial vasodilator (nicardipine here, which dilates resistance vessels without "
            "dropping preload or contractility), or an inodilator where the ventricle also needs support, together with a review of every "
            "vasoconstrictor the patient is on and, at the bedside, an oral or intravenous antihypertensive. The mean pressure target for a "
            "continuous-flow pump is roughly 70-90 mmHg.",
        ),
        pearl="At a fixed speed, flow is set by the pressure head. A rising pulsatility index with a falling flow points at the aorta, not at the right heart.",
        words=("afterload", "pressure head", "hypertens", "blood pressure", "gradient", "resistance"),
        words_text="The pressure head was never named as the reason the flow fell.",
    ),
    # -------------------------------------------------------------- 3. power up, displayed flow up
    "lvad_power_up_flow_looks_better": VadCase(
        item_id="vad_power_up_flow_looks_better",
        action="Displayed flow up, power up, wedge up: test the number against the patient rather than believe it",
        right=_any(DIAGNOSE, _infusion_at_least("heparin", 12.0), _is("set_infusion", drug="bivalirudin")),
        right_text="The displayed flow was tested against the patient (imaging, haemolysis panel, circuit interrogation) or the "
                   "anticoagulation was addressed",
        wrong=_hm3_at_least(5700),
        wrong_text="The speed was raised - the trap. A rotor already drawing excess power is asked to do more work, which adds shear "
                   "and haemolysis without adding effective unloading",
        missed_text="Nothing was checked: the controller's flow number was accepted while the ventricle distended and the haemoglobin fell.",
        key=(
            "Answer key: the flow on the controller is not measured. It is computed from motor power and speed, assuming a clean rotor. "
            "Thrombus adds friction, the motor draws more power to hold the same speed, and the algorithm reads that extra work as extra "
            "flow - so the display rises while the pump is in fact moving less blood. In this case the displayed 6.0 L/min sits above a true "
            "pump output in the low fours.",
            "The patient tells the truth the console cannot. If the pump really were moving 6 litres a minute the ventricle would be smaller "
            "and the wedge lower; instead the ventricle is larger than baseline, the mitral regurgitation is worse, the wedge is up and the "
            "aortic valve is opening more often - all signs of a ventricle that is being unloaded less, not more.",
            "The haemolysis panel completes the picture: a markedly raised LDH, a raised plasma-free haemoglobin, an undetectable haptoglobin, "
            "a falling haemoglobin and dark urine are mechanical blood trauma, and the two missed anticoagulant doses give a reason for it.",
            "Work the differential rather than diagnose from the display: inflow cannula position and orientation, under-filling from the "
            "right ventricle or hypovolaemia, outflow graft obstruction or twist, rotor thrombosis, and non-device causes of haemolysis. Then "
            "escalate - imaging of the pump and graft, anticoagulation review, and early involvement of the surgical and device team. One "
            "nuance worth saying out loud: with current durable pumps classic rotor thrombosis is much less common than it was, so the whole "
            "circuit and the alternatives are evaluated systematically rather than the diagnosis being assumed from these findings alone.",
        ),
        pearl="Ask of every device number: is this measured, or computed? A flow derived from power rises when the rotor gets harder to turn.",
        words=("estimat", "derived", "comput", "power", "not measured", "thrombo", "haemoly", "hemoly"),
        words_text="Nobody questioned where the flow number comes from - that question is the whole case.",
    ),
    # -------------------------------------------------------------- 4. aortic insufficiency
    "lvad_aortic_insufficiency_recirculation": VadCase(
        item_id="vad_ai_recirculation",
        action="High pump flow with a low cardiac index: name the recirculation loop and treat the valve",
        right=_any(DECONGEST, _hm3_at_most(5000), _is("order_lab_panel", panel="cardiac_output_study"), RAMP),
        right_text="The loop was worked up or the congestion treated rather than the pump driven harder",
        wrong=_hm3_at_least(5300),
        wrong_text="The speed was raised - the trap. A higher speed raises aortic pressure and so the diastolic driving force back across "
                   "the incompetent valve, and it keeps the valve shut for longer: more recirculation, no more forward flow",
        missed_text="Neither the loop nor the congestion was addressed; the pump's flow reading was treated as systemic output.",
        key=(
            "Answer key: pump flow and effective systemic flow are not the same number. With severe aortic regurgitation the circuit becomes "
            "a closed loop - left ventricle to pump to aorta, back across the incompetent valve into the left ventricle, and round again. Part "
            "of everything the pump moves never reaches the body.",
            "Do the arithmetic at the bedside. Here the console reads about 6.6 L/min while the measured cardiac output is 2.9 L/min, an index "
            "of roughly 1.4: the difference is the regurgitant volume cycling between the aorta and the ventricle. A patient with a pump flow "
            "of 5.6 L/min and 2.5 L/min of regurgitation has about 3.1 L/min of net forward flow, which is the same calculation.",
            "Raising the speed worsens it. More pump output raises aortic pressure, which raises the pressure difference driving blood back "
            "through the leaking valve in diastole, and it keeps the valve closed more persistently, which over time is itself bad for the "
            "root and the valve. The result is a higher number on the console with no improvement - often a worsening - in forward flow and "
            "filling pressures.",
            "The definitive treatment is the valve: surgical replacement, or a transcatheter valve or occluder in a patient who cannot have "
            "surgery, decided with the surgical and structural team. Until then, manage speed and afterload deliberately rather than maximally, "
            "decongest, and keep asking what the support is a bridge to.",
        ),
        pearl="Pump flow is not systemic flow. If the valve leaks, some of the pump's work is spent moving the same blood in a circle.",
        words=("regurgit", "recirculat", "aortic insufficiency", "forward flow", "effective flow", "leak", "valve"),
        words_text="The recirculation loop was never named: that sentence is the point of the case.",
    ),
    # -------------------------------------------------------------- 5. suction after diuresis
    "lvad_suction_after_diuresis": VadCase(
        item_id="vad_suction_after_diuresis",
        action="Suction alarms with a central venous pressure of 2: reduce pump demand and restore preload",
        right=_any(_hm3_at_most(5600), _bolus_at_least(250), _infusion_at_most("furosemide", 2.0),
                   _is("transfuse_blood_product")),
        right_text="Pump demand was reduced or preload restored",
        wrong=_any(_hm3_at_least(5950), _infusion_at_least("furosemide", 15.0)),
        wrong_text="The speed was raised, or the diuresis pushed further - the trap. A faster pump empties an already small ventricle "
                   "onto its own inflow cannula, so the episodes get more frequent and the ectopy worse",
        missed_text="Neither the speed nor the volume status was addressed: the alarms were left to repeat.",
        key=(
            "Answer key: this is true preload depletion, and the central venous pressure is the discriminator. Aggressive diuresis has taken "
            "about four litres out: venous return falls, right atrial and right ventricular filling fall, less blood crosses the lungs, and the "
            "left ventricle - the chamber the pump has to empty - is underfilled. Both filling pressures are low (central venous pressure 2, "
            "wedge 2), the right ventricle is not dilated and there is no significant tricuspid regurgitation.",
            "That is what separates it from the right ventricular failure case, where the central venous pressure was 22 with a wedge of 4. "
            "Both produce an underfilled left ventricle and the same console picture; the upstream pressures say why. A useful bedside rule: "
            "small ventricle with low flow and a high central venous pressure means think right ventricular failure; small ventricle with low "
            "flow and a low central venous pressure means think hypovolaemia.",
            "The mechanism of the alarm is pump demand exceeding ventricular filling. The cavity empties until the inflow cannula intermittently "
            "meets the wall, the hydraulic load becomes unstable, the flow swings and the pulsatility index collapses. The ectopy belongs to the "
            "same mechanism: mechanical contact and abrupt changes in ventricular geometry provoke ventricular ectopy, which is one reason not "
            "to leave a pump sucking.",
            "So: stop the diuresis, replace what is needed, and bring the speed down to what the filling allows - then look for anything else "
            "taking volume out (bleeding, a tight abdomen, vasodilatation). Raising the speed to clear a low-flow alarm in this patient is the "
            "one move guaranteed to make it worse.",
        ),
        pearl="Small ventricle with a low central venous pressure is an empty patient; small ventricle with a high one is a failing right ventricle.",
        words=("hypovol", "suction", "underfill", "under-fill", "empty", "preload", "diures", "volume"),
        words_text="Nobody said why the ventricle was empty - naming the diuresis is what separates this from right ventricular failure.",
    ),
    # -------------------------------------------------------------- 6. tamponade
    "lvad_tamponade_after_implant": VadCase(
        item_id="vad_tamponade_after_implant",
        action="Day three, low flow with both filling pressures up: decompress the pericardium",
        right=_any(_is("relieve_tamponade"), _is("order_cxr"), _is("chest_tube")),
        right_text="Tamponade was looked for and treated",
        wrong=_hm3_at_least(5600),
        wrong_text="The speed was raised - the trap. Pump speed cannot overcome a pericardium that is stopping both ventricles from "
                   "filling, and a faster pump against a constrained, underfilled ventricle brings on suction",
        missed_text="The pericardium was never imaged or decompressed, three days after a sternotomy with drains that had stopped.",
        key=(
            "Answer key: postoperative tamponade restricts the filling of both ventricles, so it starves the pump of preload. The giveaway is "
            "the relationship between the two filling pressures rather than either on its own: here the central venous pressure is 17 and the "
            "wedge 16 - they have risen together. In the isolated right ventricular failure case they were 22 and 4, a striking dissociation, "
            "because a failing right ventricle cannot pass blood across the lungs to fill the left side at all.",
            "One piece of terminology worth getting right, because it matters once right-sided pumps are in the conversation: the difference "
            "between the central venous pressure and the wedge is not the transpulmonary gradient. The transpulmonary gradient is the mean "
            "pulmonary artery pressure minus the wedge. What the two filling pressures describe is the right-to-left filling relationship, "
            "usually expressed as the ratio of right atrial pressure to wedge.",
            "Do not demand textbook tamponade physiology here. On continuous-flow support, after a sternotomy, the classic echo signs are "
            "muted: there may be no dramatic diastolic collapse, the windows are poor, and a loculated posterior haematoma can compress one "
            "chamber selectively. A drain that has suddenly stopped draining, a rising heart rate, falling urine and both pressures rising "
            "together carry more weight than the absence of a classic sign.",
            "The treatment is to relieve the constraint - surgical re-exploration, with the surgeon called early. Volume and vasoactive support "
            "are a bridge to the operating room, not a treatment, and more pump speed is neither.",
        ),
        pearl="Filling pressures that rise together point at the pericardium; filling pressures that separate point at the right ventricle.",
        words=("tamponade", "pericard", "collection", "effusion", "clot", "re-explor", "reexplor"),
        words_text="Tamponade was never named, three days after a sternotomy with drains that stopped.",
        source=f"{ISHLT}; {TMCS}",
    ),
    # -------------------------------------------------------------- 7. the right-sided pump outruns the left ventricle
    "rvad_flow_outruns_the_left_ventricle": VadCase(
        item_id="vad_rvad_outruns_the_lv",
        action="More right-sided flow with a rising wedge: titrate to what the left ventricle can clear",
        right=_any(_vad_at_most("rvad", 2900), DECONGEST, LEFT_SUPPORT),
        right_text="Right-sided flow was matched to the left ventricle, or the left side was unloaded or supported",
        wrong=_any(_vad_at_least("rvad", 3400), _bolus_at_least(500)),
        wrong_text="Right-sided flow was pushed up, or volume was given for the falling central venous pressure - the trap. The "
                   "right-sided pump delivers more blood across the lungs than a ventricle with an ejection fraction near 15% can "
                   "accept and eject, so it accumulates on the left side",
        missed_text="Nothing was done about the left-sided limit: the right-sided pump was judged on its own numbers.",
        key=(
            "Answer key: an assist device on the right side is a mechanical generator of transpulmonary blood flow, and everything it pumps "
            "into the pulmonary artery becomes left ventricular preload. It can only help if the left ventricle can pass that blood on.",
            "Watch the two pressures move in opposite directions and you can almost see the blood being transferred from one side of the "
            "circulation to the other: the central venous pressure falls (the right atrium and right ventricle are being decompressed - the "
            "pump is working) while the wedge climbs (the blood is arriving on the left side and staying there). The rising wedge, the "
            "dilating left ventricle, the worsening mitral regurgitation and the pulmonary oedema are all one finding: a new bottleneck "
            "downstream of the pump.",
            "That is also why giving volume because the central venous pressure fell to 10 is a mistake. The patient has not become volume "
            "depleted; volume has been redistributed from the venous compartment into the pulmonary and left-sided compartment.",
            "So right-sided flow is not titrated to the central venous pressure or to right ventricular decompression alone. It is titrated to "
            "what the left ventricle can clear, and when the left ventricle cannot clear enough to perfuse the patient, the answer is to unload "
            "or support the left side - decongestion, afterload reduction, a left-sided pump - not more right-sided flow.",
            "Note the mirror image with the durable pump cases: excessive left-sided support relative to right-sided delivery empties the left "
            "ventricle and causes suction; excessive right-sided support relative to left-sided capacity fills it and floods the lungs. Both are "
            "the same question about balance.",
        ),
        pearl="Whatever a right-sided pump moves becomes left ventricular preload. Titrate it to what the left ventricle can clear.",
        words=("left ventric", "the lv", "left heart", "wedge", "pcwp", "bottleneck", "balance"),
        words_text="The left-sided limit was never named: the wedge is the number that says it.",
        source=TMCS,
    ),
    # -------------------------------------------------------------- 9. the underfilled right-sided pump
    "rvad_underfilled_after_bleeding": VadCase(
        item_id="vad_rvad_underfilled",
        action="Right-sided flow falling with every pressure in the circuit low: fill the inlet, do not raise the speed",
        right=_any(_is("transfuse_blood_product"), _bolus_at_least(250), _vad_at_most("rvad", 3200),
                   _infusion_at_most("furosemide", 2.0)),
        right_text="The losses were replaced or pump demand reduced",
        wrong=_any(_vad_at_least("rvad", 3800), _infusion_at_least("furosemide", 15.0)),
        wrong_text="The speed was raised, or the diuresis continued - the trap. A faster centrifugal pump against an inlet that is "
                   "already collapsing drags the inlet pressure further negative, chatters harder and delivers no more blood",
        missed_text="The inlet was never filled: the falling flow was treated as a pump setting rather than as a volume problem.",
        key=(
            "Answer key: the whole filling-pressure profile has fallen together - central venous pressure 15 to 1, mean pulmonary artery "
            "pressure 25 to 9, wedge 14 to 2. That is reduced circulating volume and reduced venous return, not an obstruction and not a "
            "pulmonary vascular problem: chest drain losses plus a diuretic infusion, in a patient whose haemoglobin is 7.6.",
            "Contrast it with the case where the same pump's flow fell because pulmonary vascular resistance rose. There the central venous "
            "pressure and the pulmonary artery pressure both climbed, because the pump was working against a restricted pulmonary vascular "
            "bed. Here the downstream pressure is lower, not higher. The bedside rule: low flow with a high central venous pressure and a high "
            "pulmonary artery pressure means think afterload; low flow with a low central venous pressure, a low pulmonary artery pressure and "
            "a low wedge means think preload.",
            "The sequence is blood loss and diuresis, less venous return, less right atrial filling, less pump preload, less flow, less "
            "pulmonary flow and therefore an underfilled left side as well - which is why the wedge is low too.",
            "Treatment is the inlet: replace the losses (blood products here, not crystalloid alone), stop the diuretic, find and stop the "
            "bleeding, and bring the speed down until the inlet pressure settles. Raising the revolutions into an inlet that is already "
            "collapsing worsens the chatter, worsens the haemolysis and can make the flow less stable, not more.",
        ),
        pearl="Low flow with every pressure in the circuit low is a pump with nothing arriving at its inlet.",
        words=("preload", "inlet", "hypovol", "volume", "bleed", "underfill", "chatter"),
        words_text="Nobody named the inlet: say out loud whether the pump is short of supply or fighting its outlet.",
        source=TMCS,
    ),
    # -------------------------------------------------------------- 10. the right pump outruns the left pump
    "bivad_right_pump_outruns_the_left": VadCase(
        item_id="vad_bivad_right_outruns_left",
        action="Two pumps in series: rebalance the pair rather than drive the right one for the oedema",
        right=_any(_vad_at_most("rvad", 2800), _vad_at_least("lvad", 3400), DECONGEST),
        right_text="The pair was rebalanced, or the fluid overload treated with fluid removal",
        wrong=_any(_vad_at_least("rvad", 3300), _bolus_at_least(500)),
        wrong_text="Right-sided flow was driven up instead - the trap. Blood then arrives on the left side faster than the left-sided "
                   "pump removes it and accumulates between the two pumps",
        missed_text="The pair was never rebalanced and the overload was never treated at its own level.",
        key=(
            "Answer key: the two pumps are in series, coupled through the pulmonary circulation. The right-sided pump sets delivery - right "
            "atrium to pulmonary artery to the lungs to the left atrium - and the left-sided pump sets clearance, from the left heart to the "
            "aorta. Think of it as one pump controlling how much blood arrives and the other controlling how much leaves.",
            "So when right-sided flow exceeds left-sided flow, blood accumulates in the compartment between them: the pulmonary circulation, "
            "the left atrium and the left ventricle. The wedge is the pressure in that compartment, which is why it climbs from 11 towards 40 "
            "while the central venous pressure falls from 14 to 7, the left ventricle dilates, the mitral regurgitation worsens and the lungs "
            "fill. Run the imbalance the other way and the left-sided pump empties a chamber the right side is not refilling: a small ventricle, "
            "a leftward septum and suction.",
            "Management is therefore balance, not maximum. Bring right-sided flow back to what the left-sided pump is clearing, or raise "
            "left-sided clearance to match - which one depends on the patient, and the wedge and the left ventricle tell you whether you have "
            "it right. The displayed flows do not have to be numerically identical: native ejection, valvular regurgitation, bronchial flow and "
            "the fact that both numbers are estimates all come into it. What matters is the physiological balance.",
            "And peripheral oedema is not an indication for more right-sided pump flow. It is total body salt and water, treated by removing "
            "fluid - a diuretic or ultrafiltration - at a rate the circulation tolerates.",
        ),
        pearl="With two pumps in series, the right one controls filling and the left one controls emptying. Manage the pressure between them.",
        words=("balance", "series", "wedge", "pcwp", "between the", "left-sided pump"),
        words_text="Nobody described the two pumps as a series circuit - that is the model the whole case rests on.",
        source=TMCS,
    ),
    # -------------------------------------------------------------- 11. the left-sided pump is the bottleneck
    "bivad_left_pump_thrombosis_bottleneck": VadCase(
        item_id="vad_bivad_left_bottleneck",
        action="Right-sided delivery maintained and the wedge climbing: the left-sided pump is the bottleneck",
        right=_any(DIAGNOSE, _infusion_at_least("heparin", 12.0),
                   _is("set_infusion", drug="bivalirudin"), DECONGEST),
        right_text="The left-sided device was interrogated and its problem addressed",
        wrong=_any(_vad_at_least("rvad", 3400), _bolus_at_least(500)),
        wrong_text="Right-sided flow was raised instead - the trap. The right side is already delivering what the left side cannot "
                   "clear, so more of it goes straight into a congested pulmonary circulation",
        missed_text="The left-sided pump was never interrogated while the wedge climbed and the haemoglobin fell.",
        key=(
            "Answer key: a controlled central venous pressure does not mean the circulation is supported. The right-sided pump is doing its job "
            "- about 3.8 L/min, a central venous pressure of 15 and a well decompressed right ventricle - and it is still delivering that blood "
            "across the lungs. The wedge of 21, rising from 13, says it is not being removed from the other side. In a series circuit, the "
            "pressure between the two pumps is the number that tells you the pair is unbalanced, and here it points at the left-sided device.",
            "The sequence is explicit: right-sided delivery maintained, transpulmonary flow maintained, pulmonary venous return continuing, "
            "effective left-sided output falling, left ventricular volume and end-diastolic pressure rising, left atrial pressure rising, the "
            "wedge rising, the mitral regurgitation worsening and the lungs congesting.",
            "The controller says what is wrong with the pump, as long as the power is read rather than the flow: the same speed, the power up "
            "from 4.1 to 7.6 W with spikes between readings, a displayed flow that has gone up while the ventricle has dilated, and new "
            "haemolysis. Excess motor work being read as flow is the signature of friction inside the pump, and the interrupted anticoagulation "
            "gives it a reason.",
            "So the escalation is on the left side: anticoagulation review, imaging of the pump and outflow graft, and early surgical and device "
            "review for a possible pump exchange - alongside decongestion to protect the lungs. Raising right-sided flow while the left side "
            "cannot clear what it already receives only moves the problem further into the lungs.",
        ),
        pearl="Low or normal central venous pressure does not mean the circulation is supported. Look at the pressure between the two pumps.",
        words=("bottleneck", "left", "wedge", "thrombo", "power", "balance"),
        words_text="The bottleneck was never named: with a maintained right side, the wedge tells you which pump has failed.",
        source=f"{ISHLT}; {TMCS}",
    ),
    # -------------------------------------------------------------- 12. the right side under-delivers
    "bivad_right_side_underdelivers": VadCase(
        item_id="vad_bivad_right_underdelivers",
        action="Central venous pressure 19 with a wedge of 2: the right-sided pathway is the limiting step",
        right=_any(_vad_at_most("lvad", 3200), _is("set_temporary_vad", vad="rvad", reposition=True),
                   _is("order_cxr"), _vad_at_least("rvad", 3200)),
        right_text="The right-sided circuit was interrogated, or the left-sided pump was eased off the chamber it was emptying",
        wrong=_bolus_at_least(500),
        wrong_text="A litre of fluid was given for the low wedge and the suction - the trap. The patient is congested, not empty: the "
                   "volume raises the pressure in an already dilated right ventricle, worsens tricuspid regurgitation and pushes the "
                   "septum further into a tiny left ventricle",
        missed_text="Neither the right-sided circuit nor the left-sided pump's demand was addressed while the suction episodes continued.",
        key=(
            "Answer key: this is the mirror image of the case where the left-sided pump was the bottleneck. Here the right-sided pathway is the "
            "limiting step: less delivery across the lungs, less pulmonary venous return, less left ventricular filling, and a left-sided pump "
            "running hard on a chamber that is not being refilled.",
            "The pattern says it in two numbers. A central venous pressure of 19 means blood is piling up upstream of the right-sided pathway; a "
            "wedge of 2 means very little is reaching the left side. The small left ventricle with a leftward septum and the suction episodes "
            "are the consequence, not the cause. In the previous case the right side was adequate and the left-sided pump was not, so the "
            "central venous pressure was controlled and the wedge was high. The useful question in either direction is: where is blood "
            "accumulating, and which pump is failing to move it downstream?",
            "The pulmonary artery pressure of 18 over 13 earns its place in the vignette: it is not markedly elevated, which makes a rise in "
            "pulmonary vascular resistance an unlikely explanation for the fall in right-sided flow and moves an inflow or mechanical delivery "
            "problem up the list. That differential is preload, inflow obstruction or cannula position, circuit thrombus, and pump or console "
            "failure - and it is worked through with the circuit pressures, the chest film and echo rather than with the speed dial.",
            "Meanwhile the left-sided pump is eased back so that it stops emptying a chamber nothing is refilling, which protects against "
            "suction, ventricular ectopy and blood trauma while the right-sided problem is found and fixed.",
        ),
        pearl="Ask where blood is accumulating. Venous side: the right-sided pathway is the limiting step. Pulmonary side: the left-sided one is.",
        words=("right", "delivery", "inflow", "transpulmonary", "cvp", "bottleneck"),
        words_text="The right-sided pathway was never named as the limiting step.",
        source=TMCS,
    ),
}


def items(rubric_item: type) -> dict[str, list]:
    """SCENARIO_EXTRAS entries, built with rubrics.RubricItem (passed in to avoid an import cycle)."""
    return {
        scenario_id: [rubric_item(case.item_id, case.action, VAD_GUIDELINE, "physician", "Hemodynamic Recognition",
                                  evaluate(case), 1.5)]
        for scenario_id, case in CASES.items()
    }


@lru_cache(maxsize=1)
def vad_blueprints() -> dict:
    """These cases read as decision nodes, so the debrief shows the same decision path as the rest."""
    from app.ai.derived_nodes import node_from_answer_key
    from app.ai.decision_nodes import CaseBlueprint

    note = ("This case was authored as a single bedside decision with an answer key. It is read here in the same structure as the "
            "blueprint cases: the decision, the branch taken, the branch the bedside invites, and the reasoning either way. It is "
            "scored once, in the critical action checklist above.")
    out: dict[str, CaseBlueprint] = {}
    for scenario_id, case in CASES.items():
        node = node_from_answer_key(
            case,
            objective="Read the pump's numbers against the patient's physiology before changing a setting",
            source=f"{VAD_GUIDELINE} Source: {case.source}.",
            domain="Device & Circuit Management",
        )
        out[scenario_id] = CaseBlueprint(
            scenario_id=scenario_id,
            nodes=(node,),
            anchors=(("Bedside pearl", case.pearl, case.source),),
            note=note,
        )
    return out
