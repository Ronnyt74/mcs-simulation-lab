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



# ------------------------------------------------------------------ reading the console
REPOSITION: Pred = lambda a: a["command_type"] == "set_impella" and a["command"].get("position") == "correct"  # noqa: E731

TRAPS.update({
    "impella_console_signal_normal": Trap(
        item_id="trap_console_signal_normal",
        action="Recognise a normal console: aortic placement signal, separate ventricular pressure, pulsatile motor current",
        right=lambda a: a["command_type"] in ("draw_abg", "order_lab_panel", "perform_echo"),
        right_text="Perfusion or imaging used to confirm what the console was already saying",
        wrong=_impella_at_least(9),
        wrong_text="The performance level was raised for a narrow pulse pressure - the trap. Nothing on this console was abnormal, and more "
                   "unloading only narrows the pulse pressure further",
        missed_text="Nothing was checked: a good opportunity to confirm the reading against perfusion was missed, though no harm was done.",
        key=(
            "Answer key: this is what correct position and good unloading look like. The placement signal stays an aortic waveform (84/60) while "
            "the ventricular pressure is displayed separately (96/3): during systole the ventricle generates pressure, and in diastole ventricular "
            "pressure falls away while aortic pressure stays up. The pressure difference across the pump therefore changes through the cardiac "
            "cycle, and that changing hydraulic load is what makes the motor current pulsatile.",
            "The narrow arterial pulse pressure is the expected consequence of unloading a poor ventricle, not evidence of malfunction - and the "
            "lactate (5.1 to 2.0) and the urine (55 mL an hour) say the support is adequate. The right action here is to leave the settings alone.",
        ),
        pearl="A pulsatile motor current with an aortic placement signal is the picture you want. Do not mistake low arterial pulsatility for a device problem.",
        words=("position", "pulsatil", "motor current", "normal", "unload"),
        words_text="The console findings were not read out loud - naming them is how a team learns what normal looks like.",
    ),
    "impella_console_too_deep": Trap(
        item_id="trap_console_too_deep",
        action="A ventricularised placement signal after a turn: confirm position and reposition, do not change the speed",
        right=REPOSITION,
        right_text="Device repositioned",
        wrong=_impella_at_least(8),
        wrong_text="The performance level was raised instead - the trap. A speed change does nothing about where the catheter is sitting, and a "
                   "device that is too deep can obstruct its own inlet against the subvalvular apparatus",
        missed_text="The device was never repositioned: the ventricularised signal and the flat motor current persisted.",
        key=(
            "Answer key: the pressure sensor normally sits on the aortic side of the valve, so correct position gives an aortic-looking placement "
            "signal. If the catheter advances, the sensor and outlet move towards the ventricle and the placement signal ventricularises; at the same "
            "time the pressure difference across the pump stops changing much through the cycle, so motor-current pulsatility is lost. That "
            "combination - a ventricularised signal with a flat motor current - is the published picture of a device that is too deep.",
            "The response is to confirm position (bedside echo, and the chest film for the catheter course) and reposition it, by someone trained to "
            "do so. Suspect it whenever the signal changes after turning, transport, mobilisation, line handling, coughing or agitation.",
        ),
        pearl="When the placement waveform changes shape, the first question is where the device is - not what the speed should be.",
        words=("too deep", "deep", "position", "ventriculari", "migrat", "reposition"),
        words_text="The position was not questioned out loud, even though the waveform had changed shape after a turn.",
    ),
    "impella_console_backed_out": Trap(
        item_id="trap_console_backed_out",
        action="High, flat displayed flow with a flat motor current: the pump has backed into the aorta - reposition it",
        right=REPOSITION,
        right_text="Device repositioned across the valve",
        wrong=_any(_impella_at_least(8), _infusion_at_least("norepinephrine", 0.3)),
        wrong_text="Escalation instead of repositioning - the trap. More speed or more vasopressor cannot restore support from a pump whose inlet "
                   "and outlet sit in the same compartment",
        missed_text="The device was never repositioned: the ventricle went unsupported while the console displayed a reassuring flow.",
        key=(
            "Answer key: if the pump backs out far enough, the inlet and the outlet end up on the same side of the aortic valve. The pump then moves "
            "blood from the aorta back into the aorta: the pressure difference across it collapses, so the motor current loses its cyclic variation "
            "and goes flat, and the flow estimate - which is derived from motor current and speed against an assumed pressure head - reads "
            "misleadingly high and very steady. The patient gets no ventricular unloading and no useful forward flow, which is why the pressure falls "
            "and the wedge climbs.",
            "A reassuring flow number does not prove useful ventricle-to-aorta flow. Confirm with echo (and the catheter course on the film) and "
            "reposition across the valve; escalating speed or pressors treats neither the mechanism nor the patient.",
        ),
        pearl="Flat motor current with a high, steady flow number means the inlet and outlet are probably in the same cavity.",
        words=("backed out", "migrat", "in the aorta", "same compartment", "same cavity", "position"),
        words_text="Nobody named the mechanism: a flat motor current is the clue that both ends of the pump share one compartment.",
    ),
    "preset_impella_suction_empty_patient": Trap(
        item_id="trap_suction_empty_patient",
        action="Inlet alarms with a CVP of 3 and a wedge of 6: reduce support and restore preload",
        right=_any(_impella_at_most(5), _bolus_at_least(250)),
        right_text="Support reduced or preload restored",
        wrong=_impella_at_least(9),
        wrong_text="The performance level was raised - the trap. More speed means more emptying of a chamber that is already too small, so the inlet "
                   "obstructs more often and the flow falls further",
        missed_text="Neither support reduction nor volume was given: the alarm was left to repeat.",
        key=(
            "Answer key: position is fine and the placement signal is still aortic, so this is haemodynamics, not a device problem. A CVP of 3 with a "
            "wedge of 6 and a very small ventricle on echo says the whole circulation is underfilled, and at P8 the pump's demand exceeds what the "
            "ventricle can deliver. The chamber empties until the inlet intermittently meets wall or valve apparatus, the hydraulic load becomes "
            "unstable, the motor current goes erratic and the flow oscillates.",
            "Reduce the unloading to what the filling allows and correct the reason for the under-filling. Run this drill against suction drill B: the "
            "console looks the same there and the treatment is the opposite.",
        ),
        pearl="Pump demand greater than ventricular filling is the mechanism. Lower the demand, raise the filling.",
        words=("hypovol", "underfill", "under-fill", "empty", "preload", "volume"),
        words_text="The mechanism was not named: say pump demand against ventricular filling out loud.",
    ),
    "preset_impella_suction_rv_failure": Trap(
        item_id="trap_suction_rv_failure",
        action="The same alarm with a CVP of 23: treat the right ventricle, do not fill the patient",
        right=RV_SUPPORT,
        right_text="Right ventricle supported",
        wrong=_bolus_at_least(500),
        wrong_text="Volume given with a CVP of 23 - the trap. It dilates the failing right ventricle further, worsens tricuspid regurgitation and "
                   "pushes the septum into an already tiny left ventricle",
        missed_text="The right ventricle was never supported: the left-sided pump was left drawing on a chamber nothing could fill.",
        key=(
            "Answer key: the console looks like suction drill A - oscillating flow, erratic motor current, aortic placement signal - because the final "
            "common pathway is the same: the left ventricle is not filling. The upstream physiology is completely different. There the CVP was 3 and "
            "the whole circulation was empty; here the CVP is 23 with a wedge of 10, so blood is piling up in front of a right ventricle that cannot "
            "move it through the lungs: right atrium, failing right ventricle, blocked; lungs, left atrium, an empty left ventricle, pump.",
            "Litres of fluid given because \"suction means low preload\" make this patient worse. Treat right ventricular afterload, contractility, "
            "rate and rhythm, and add right-sided mechanical support when those are not enough; meanwhile ease the left-sided pump to what the filling "
            "allows.",
        ),
        pearl="Never diagnose the patient from the waveform alone. Two opposite problems make the same console picture; the filling pressures separate them.",
        words=("right ventric", "rv fail", "right heart", "tricuspid", "septum"),
        words_text="The right ventricle was not named, even though the CVP/wedge split pointed straight at it.",
    ),
})



# ------------------------------------------------------------------ the harder cases
REMOVE: Pred = lambda a: a["command_type"] == "remove_device" and a["command"].get("device") == "impella"  # noqa: E731

TRAPS.update({
    "impella_trap_high_wedge_with_suction": Trap(
        item_id="trap_high_wedge_with_suction",
        action="Inlet alarms with a wedge in the 20s: local inlet obstruction, not low preload",
        right=_impella_at_most(6),
        right_text="Demand on the inlet reduced",
        wrong=_any(_impella_at_least(9), _bolus_at_least(500)),
        wrong_text="More speed or more volume - both traps here. A faster rotor pulls nearby tissue towards the inlet, and the left side is "
                   "already congested",
        missed_text="The performance level was never reduced, so the inlet went on obstructing against moving myocardium.",
        key=(
            "Answer key: a wedge of 24 says mean left atrial pressure is high. It does not say that the inlet has an unobstructed column of blood "
            "around it through the whole cardiac cycle. Here the inlet sits at a reasonable depth but points at the inferolateral wall, and in systole "
            "that wall comes up to meet it: global chamber filling and local inlet conditions are not the same thing.",
            "That is why raising the speed makes it worse - higher rotor speed draws tissue towards the inlet. Reduce the demand, then correct the "
            "orientation under imaging. Position has a depth and an orientation, and only the first is visible on the placement signal.",
        ),
        pearl="A high wedge does not protect a pump from suction. Ask what is happening at the inlet, not only in the chamber.",
        words=("inlet", "wall", "orientation", "papillary", "local"),
        words_text="The distinction between chamber filling and inlet conditions was not voiced - that sentence is the case.",
    ),
    "impella_trap_normal_pump_inadequate_support": Trap(
        item_id="trap_normal_pump_inadequate_support",
        action="A normal console with a deteriorating patient: the support is not enough",
        right=_impella_at_least(8),
        right_text="Support escalated",
        wrong=_any(_impella_at_most(5), _bolus_at_least(500)),
        wrong_text="Support reduced, or volume given, in a congested and under-supported ventricle - both make the congestion worse",
        missed_text="Support was never escalated: the normal console was allowed to stand in for an adequate circulation.",
        key=(
            "Answer key: the console tells you the pump is in the right place and running stably. The patient tells you the support is inadequate - a "
            "wedge of 20 with a CVP of 20, a markedly dilated ventricle, a valve that opens only intermittently, lactate up from 2.2 to 4.0 and almost "
            "no urine. This is not a pump problem; it is a pump-capacity-against-patient-demand problem, and this is the one case in the series where "
            "the answer is more support, not less.",
            "Escalate a step at a time and reassess - chamber size, wedge, inlet alarms, haemolysis markers, arrhythmia - rather than jumping to the "
            "top. If a step up does not fix it, this ventricle needs a larger or additional device, not a higher number on the same one.",
        ),
        pearl="Normal pump function does not guarantee adequate mechanical support. A device can simply be undersized for the failure in front of you.",
        words=("not enough", "inadequate", "more support", "capacity", "unload"),
        words_text="Nobody said that the support itself was inadequate, which is the whole reading of this case.",
    ),
    "impella_trap_thrombosis_or_high_speed": Trap(
        item_id="trap_thrombosis_or_high_speed",
        action="Rising haemolysis with a climbing motor current and no suction: consider abnormal rotor loading",
        right=_impella_at_most(7),
        right_text="Speed brought down while the cause was worked up",
        wrong=lambda a: a["command_type"] == "set_impella" and (a["command"].get("p_level") or 0) >= 9 and a["t_s"] > 600,
        wrong_text="The speed was left at maximum on the assumption that speed alone explains the haemolysis",
        missed_text="The speed was never reduced while the haemolysis climbed.",
        key=(
            "Answer key: haemolysis alone does not tell you the mechanism, and this case deliberately removes the usual explanations - the ventricle is "
            "neither tiny nor dilated, there is no inlet-wall interaction, the right ventricle is fine and there are no recurrent inlet alarms. What is "
            "left is the motor-current trend: a current that climbs above its own baseline at the same speed, and becomes less smooth, points to "
            "increased mechanical resistance at the rotor.",
            "Compare the two mechanisms. Preload-related: under-filling, suction, unstable loading, haemolysis. Rotor thrombosis: thrombus interferes "
            "with the rotor, motor workload rises, the current goes up and the flow falls, shear rises and the blood is destroyed. Do not diagnose "
            "thrombosis from the current alone - exclude position, preload and other causes, check anticoagulation, follow the panel, and bring the "
            "speed down while you do it.",
        ),
        pearl="When haemolysis rises and the motor current climbs without suction, think about the rotor, not only the speed.",
        words=("thrombos", "thrombus", "rotor", "resistance", "motor current"),
        words_text="Abnormal rotor loading was never raised as the alternative to speed-related haemolysis.",
    ),
    "impella_trap_ecpella_keep_the_circuit_up": Trap(
        item_id="trap_ecpella_keep_the_circuit_up",
        action="Two pumps with marginal perfusion: ease the left-sided pump and keep the circuit where it is",
        right=_impella_at_most(5),
        right_text="Left-sided demand reduced",
        wrong=_any(_ecmo_rpm_at_most(3100), _impella_at_least(9), _bolus_at_least(1000)),
        wrong_text="The circuit was turned down (or the left-sided pump turned up) - the trap. Perfusion here is extracorporeal-dependent, and a right "
                   "ventricle this poor cannot move the blood the circuit stops taking",
        missed_text="The left-sided pump was never eased, so the inlet went on obstructing while perfusion stayed marginal.",
        key=(
            "Answer key: the inlet alarms have the same mechanism as the earlier two-pump case, and the answer is the opposite. There, perfusion was "
            "excellent and the circuit was carrying more flow than the patient needed. Here the mean is in the low 60s on high-dose norepinephrine with "
            "a low mixed venous, a rising lactate and almost no urine: oxygen delivery is already inadequate at this circuit flow, so there is no "
            "reserve for an empirical reduction.",
            "At the same time the CVP is 20 against a wedge of 8 with a markedly dilated, severely hypokinetic right ventricle and a septum pushed "
            "left: the reason the left ventricle cannot feed the pump is the right ventricle, not the circuit alone. Reducing circuit flow assumes the "
            "right ventricle can move that extra preload forward, and this one cannot. So reduce the adjustable mismatch - the left-sided pump's "
            "demand - keep the circuit where perfusion needs it, and treat the right ventricle.",
        ),
        pearl="The question is never 'which pump do you turn down for suction' but 'which pump can this patient afford to have turned down'.",
        words=("depend", "no room", "cannot reduce", "perfusion", "right ventric"),
        words_text="Nobody compared this patient's perfusion with the earlier two-pump patient's, which is what decides the answer.",
    ),
    "impella_trap_falling_native_contribution": Trap(
        item_id="trap_falling_native_contribution",
        action="Lost pulsatility with a preserved aortic signal: declining native contribution, so find out why",
        right=lambda a: a["command_type"] in ("draw_abg", "order_lab_panel", "order_ecg", "order_cxr"),
        right_text="The cause was investigated rather than the setting changed",
        wrong=_any(_impella_at_most(4), _bolus_at_least(500)),
        wrong_text="Support was turned down (or volume given) for the lost pulsatility - the trap. The ventricle is contributing less, and taking "
                   "support away loads it further",
        missed_text="Nothing was checked: the change in the waveform was not investigated.",
        key=(
            "Answer key: read the four together. The placement signal keeps its aortic shape, which argues against migration. The calculated "
            "ventricular systolic pressure has fallen (103 to 91) and the arterial pulse pressure has narrowed, so the ventricle is ejecting less. The "
            "motor current has lost its pulse because what makes it pulsatile is the cyclic variation in the pressure difference across the pump - and "
            "that variation shrinks as native ejection falls. The flow is stable and perfusion is actually better than it was (lactate 3.1 to 2.4, warm, "
            "55 mL of urine an hour).",
            "Note the nuance on the gradient: when ventricular systolic pressure falls relative to aortic pressure, the instantaneous difference during "
            "systole does not get smaller - during peak systole the ventricle used to exceed aortic pressure. What changes is how much the gradient "
            "varies through the cycle. So: declining native contribution with a device still in position and still doing its job. Find out why the "
            "ventricle is contributing less - ischaemia, rhythm, sedation, a new mechanical problem - before you change the level of support.",
        ),
        pearl="Do not reflexively turn the pump down because pulsatility fell. Ask why the ventricle stopped contributing.",
        words=("native", "contribution", "still aortic", "position", "gradient"),
        words_text="The combination was not read out loud; naming it is what separates this from migration.",
    ),
})

# ------------------------------------------------------------------ weaning
TRAPS.update({
    "impella_wean_recruitment_at_a_price": Trap(
        item_id="trap_wean_recruitment_at_a_price",
        action="Hold the step: the ventricle is recruiting, but paying for it in filling pressure",
        right=lambda a: a["command_type"] == "set_impella" and 3 <= (a["command"].get("p_level") or 0) <= 5,
        right_text="Held at the middle step",
        wrong=_any(_impella_at_most(2), _infusion_at_least("dobutamine", 5.0)),
        wrong_text="A further reduction (or more inotrope to allow one) on the strength of the pulse pressure",
        missed_text="The trial was not held at the middle step for reassessment.",
        key=(
            "Answer key: the pump has given up about 0.9 L/min and the ventricle has clearly taken some of it back - the pulse pressure almost doubles, "
            "the valve opens every beat and the index barely falls. But the price is a wedge that goes from the mid teens into the low 20s with mitral "
            "regurgitation worsening from mild to moderate. The ventricle needs substantially more filling pressure to produce that output.",
            "So this is recruitment, not yet efficient recruitment. Hold at this step, reassess after an appropriate interval and look at the trajectory "
            "rather than chain another reduction onto it. Native ejection is not the same thing as adequate native performance.",
        ),
        pearl="More pulse pressure is not a pass. Ask what the filling pressure did while the ventricle produced it.",
        words=("wedge", "filling pressure", "efficien", "hold", "price"),
        words_text="The rise in filling pressure was not weighed against the better pulse pressure.",
    ),
    "impella_wean_arrhythmia_at_low_support": Trap(
        item_id="trap_wean_arrhythmia",
        action="New ventricular arrhythmia at the lowest step: not a pass, whatever the haemodynamics say",
        right=_impella_at_least(5),
        right_text="Support restored",
        wrong=_any(REMOVE, _infusion_at_least("milrinone", 0.4)),
        wrong_text="Removal planned, or the inotrope increased to suppress the ectopy, on the strength of the haemodynamic numbers",
        missed_text="Support was not restored while the ventricle was electrically unstable.",
        key=(
            "Answer key: the haemodynamic response is excellent and that is not the whole test. When support comes down the ventricle takes back both "
            "pressure and volume work: end-diastolic volume and pressure rise, and by Laplace wall stress rises with pressure and radius, so myocardial "
            "oxygen demand rises. A recovering myocardium can have the mechanical reserve to hold the mean pressure, the index and the wedge, and not "
            "the metabolic or electrical reserve to tolerate that extra work.",
            "New frequent ectopy and runs of non-sustained ventricular tachycardia are telling you something the pressures are not. Restore support, "
            "then look for the triggers - ischaemia, potassium and magnesium, catheter irritation, catecholamines - before declaring the trial a pass.",
        ),
        pearl="Mechanically competent and electrically stable are two different questions. A wean has to pass both.",
        words=("ectop", "arrhythmi", "ventricular tach", "wall stress", "demand"),
        words_text="The arrhythmia was not treated as part of the trial's result.",
    ),
    "impella_wean_map_falls_but_passes": Trap(
        item_id="trap_wean_map_falls_but_passes",
        action="A modest fall in mean pressure with everything else improving: continue, and do not add a vasopressor",
        right=lambda a: a["command_type"] in ("draw_abg", "order_lab_panel", "perform_echo") or (
            a["command_type"] == "set_impella" and (a["command"].get("p_level") or 9) <= 4),
        right_text="The step was judged on perfusion rather than on the mean pressure",
        wrong=_any(_infusion_at_least("norepinephrine", 0.05), _impella_at_least(6)),
        wrong_text="A vasopressor was added, or support put back up, to restore the original mean pressure - which destroys the test",
        missed_text="The step was neither confirmed with perfusion data nor carried forward.",
        key=(
            "Answer key: this is a good weaning response. The pulse pressure has gone from 17 to 37, the valve opens every beat with clearly larger "
            "native stroke volume, the index is essentially unchanged, the wedge has moved two points, the mixed venous two points, and the lactate and "
            "urine are unchanged. The ventricle is saying: give me less mechanical help and I can take the missing work without much more filling "
            "pressure and without compromising delivery.",
            "A modest fall in mean pressure is expected when relatively continuous pump flow is replaced by more native pulsatile ejection, along with "
            "the change in loading and total mechanical contribution - so do not read it in isolation. And do not give norepinephrine to put the number "
            "back: that hides the very physiology you are testing.",
        ),
        pearl="During a wean, ask where the flow you removed went - not whether the mean pressure stayed the same.",
        words=("pulsatil", "continuous", "pulse pressure", "perfusion", "index"),
        words_text="The fall in mean pressure was not put in context out loud.",
    ),
    "impella_wean_rv_fails_the_trial": Trap(
        item_id="trap_wean_rv_fails",
        action="The left ventricle passes and the circulation fails: restore support and treat the right ventricle",
        right=_impella_at_least(5),
        right_text="Support restored",
        wrong=_any(REMOVE, _bolus_at_least(500)),
        wrong_text="Removal, or volume for the falling index, in a patient whose CVP is climbing - both read the left side only",
        missed_text="Support was not restored while the right side decompensated.",
        key=(
            "Answer key: the signature is the right-left divergence. The CVP climbs from the mid teens into the 20s while the wedge barely moves - if "
            "this were left-sided weaning failure, the left-sided pressure would be the one rising. Pressure is accumulating on the right, the right "
            "ventricle is enlarging and the septum is flattening.",
            "Two effects interact. Interdependence: a dilating right ventricle pushes the septum towards the left ventricle and reduces its compliance "
            "and filling. And transport: a right ventricle with marginal reserve cannot deliver the forward flow that an increasingly native circulation "
            "needs, so pulmonary blood flow falls, left ventricular preload falls, the index falls and the mixed venous falls from the high 60s to the "
            "mid 50s. Left ventricular recovery is not the same thing as circulatory recovery, and the device does not come out on an ejection fraction "
            "of 40% alone.",
        ),
        pearl="When a wean fails, look at which side the filling pressure is rising on. A left-sided device can unmask a right-sided problem.",
        words=("right ventric", "interdependen", "septum", "cvp", "divergen"),
        words_text="Nobody named the right-left divergence, which is the finding that makes this case.",
    ),
    "impella_wean_confounded_by_inotrope": Trap(
        item_id="trap_wean_confounded_by_inotrope",
        action="An inotrope changed mid-trial: the trial is confounded, so repeat it on a stable regimen",
        right=lambda a: a["command_type"] == "set_infusion" and a["command"].get("drug") == "milrinone" and (
            a["command"].get("rate") is not None and a["command"]["rate"] <= 0.3),
        right_text="The inotrope was returned to the dose the trial started on",
        wrong=_any(REMOVE, _infusion_at_least("milrinone", 0.6)),
        wrong_text="Removal planned on the confounded trial, or the inotrope pushed further up",
        missed_text="The inotrope was left at the higher dose, so the trial never tested what it was meant to test.",
        key=(
            "Answer key: we are not trying to show that the ventricle can hold a mean pressure. We are trying to show adequate native output at "
            "acceptable filling pressures with adequate end-organ perfusion and without escalating drug support. Doubling the milrinone mid-trial "
            "changes contractility and loading, so the excellent numbers at the lowest step may be pharmacologically augmented rather than recovered. "
            "Return to the regimen the trial started on and repeat the assessment.",
            "The nuance: a patient does not have to be free of inotropes before explantation - stable, low-dose support is acceptable. What should worry "
            "you is needing to escalate it as mechanical support comes down. Track three trajectories at every step: mechanical support down, native "
            "contribution up, drug support stable or down. If the first falls while the third rises, you have changed the kind of support, not removed it.",
        ),
        pearl="Do not trade mechanical support for pharmacological support and call it recovery.",
        words=("confound", "milrinone", "inotrope", "repeat", "baseline"),
        words_text="The inotrope change was not named as a confounder of the trial.",
    ),
})
def _rp_at_most(p: int) -> Pred:
    return lambda a: (a["command_type"] == "set_impella" and a["command"].get("device") == "impella_rp"
                      and (a["command"].get("p_level") or 99) <= p)


def _rp_at_least(p: int) -> Pred:
    return lambda a: (a["command_type"] == "set_impella" and a["command"].get("device") == "impella_rp"
                      and (a["command"].get("p_level") or 0) >= p)


def _rvad_at_least(rpm: float) -> Pred:
    return lambda a: a["command_type"] == "set_temporary_vad" and (a["command"].get("speed_rpm") or 0) >= rpm


def _rvad_at_most(rpm: float) -> Pred:
    return lambda a: a["command_type"] == "set_temporary_vad" and (a["command"].get("speed_rpm") or 1e9) <= rpm


#: Anything that lowers the pulmonary vascular load the right-sided pump works against.
UNLOAD_THE_LUNGS: Pred = _any(_is("set_ventilator"), _infusion_at_least("inhaled_nitric_oxide", 5.0),
                              _is("set_crrt"), _is("administer_drug_dose"))

#: Anything that adds extracorporeal gas exchange.
ADD_GAS_EXCHANGE: Pred = _any(_is("initiate_ecmo", mode="VV"), _is("initiate_ecmo", mode="VA"),
                              _is("set_temporary_vad", oxygenator=True), _is("change_oxygenator"),
                              _is("add_oxygenator"))

#: Anything that unloads the left ventricle.
UNLOAD_THE_LEFT: Pred = _any(_is("insert_impella", model="CP"), _is("insert_impella", model="5.5"),
                             _is("insert_lv_vent"), _is("insert_temporary_vad", config="LVAD"),
                             _is("insert_iabp"), _impella_at_least(4))

RP_REPOSITION: Pred = lambda a: (a["command_type"] == "set_impella"  # noqa: E731
                                 and a["command"].get("device") == "impella_rp"
                                 and a["command"].get("position") == "correct")

TRAPS.update({
    "impella_rp_high_pulmonary_load": Trap(
        item_id="trap_rp_high_pulmonary_load",
        action="Low flow with a high CVP and a high PA pressure: lower the pulmonary load, do not raise the speed",
        right=UNLOAD_THE_LUNGS,
        right_text="The reversible pulmonary load was treated",
        wrong=_any(_rp_at_least(8), _bolus_at_least(500)),
        wrong_text="More speed, or volume on a CVP of 21 - both read the CVP as the problem",
        missed_text="Nothing was done about the hypoxaemia, hypercapnia, acidaemia or airway pressure.",
        key=(
            "Answer key: the pressure head a right-sided pump works against is pulmonary artery pressure minus right atrial pressure. A CVP of 21 says "
            "the inlet has plenty to draw on, and the low wedge says the left side is not the bottleneck; the high PA pressure says the outlet is. The "
            "pump is not underfilled, it is working against a pulmonary bed that will not accept the flow.",
            "Four reversible pulmonary vasoconstrictors are running at once here: a PaO2 of 64, a PaCO2 of 58, a pH of 7.23 and a PEEP of 14 in a "
            "poorly compliant lung. Correct them - recruit and oxygenate, ventilate the carbon dioxide down, treat the acidaemia, revisit the PEEP, and "
            "consider an inhaled pulmonary vasodilator - and the same speed will deliver more flow. More revolutions into a hostile bed buys little flow "
            "and more haemolysis.",
        ),
        pearl="A right-sided pump has two reasons to under-deliver: nothing to pump, or too much to pump against. The CVP tells you which.",
        words=("afterload", "pulmonary vascular", "pvr", "pressure head", "acidos", "hypercapn", "nitric"),
        words_text="The pulmonary load was never named as the reason the flow is low.",
    ),
    "impella_rp_unmasks_the_left_ventricle": Trap(
        item_id="trap_rp_unmasks_the_left",
        action="Right-sided support worked and the left ventricle cannot take the returning blood: unload the left side",
        right=_any(UNLOAD_THE_LEFT, _rp_at_most(5), _rvad_at_most(2800)),
        right_text="The left side was unloaded, or right-sided flow eased back",
        wrong=_any(_rp_at_least(8), _rvad_at_least(4200), _bolus_at_least(500)),
        wrong_text="More right-sided flow for the pulmonary oedema, or volume on a falling CVP",
        missed_text="Right-sided flow was left high while the wedge climbed from 10 to 25.",
        key=(
            "Answer key: the CVP has fallen from 24 to 13 and the index has risen to 2.6 - the right-sided pump is doing exactly what it was put in to "
            "do. The wedge climbing from 10 to 25 with new oedema and new mitral regurgitation is the bottleneck moving from right to left: a left "
            "ventricle with an ejection fraction of 30-35% is now receiving a preload it never had. This is successful right-sided support meeting an "
            "unprepared left ventricle, not pump failure.",
            "Raising the speed pushes more blood into a chamber that cannot handle what it already has. Ease the right-sided flow to the lowest setting "
            "that keeps perfusion, optimise afterload and inotropy, and arrange left-sided or biventricular support. The question to ask before any "
            "isolated right-sided device goes in is: if right ventricular output is restored, can this left ventricle accommodate it?",
        ),
        pearl="Falling CVP with a rising wedge on isolated right-sided support means the problem has moved to the other side of the lungs.",
        words=("left ventric", "wedge", "biventricular", "unload", "interdependen"),
        words_text="Nobody named the left ventricle as the new bottleneck.",
    ),
    "impella_rp_low_preload": Trap(
        item_id="trap_rp_low_preload",
        action="Low flow with a CVP of 5: find and restore venous return, do not raise the speed",
        right=_any(_bolus_at_least(250), _is("transfuse"), _is("administer_bolus")),
        right_text="Venous return was restored",
        wrong=_any(_rp_at_least(8), _infusion_at_least("inhaled_nitric_oxide", 5.0), _infusion_at_least("furosemide", 5.0)),
        wrong_text="More speed, or pulmonary vasodilatation for a pulmonary bed that is not the problem",
        missed_text="Nothing was done about the low venous return.",
        key=(
            "Answer key: this is the mirror image of the high-load case. A CVP of 5, a PA pressure of 24/12 and a small collapsible inferior vena cava "
            "say the inlet has nothing to draw on; the normal gas and the modest PA pressure rule out a hostile pulmonary bed. The pump is underfilled, "
            "and a pump cannot deliver blood that is not arriving.",
            "Work out why venous return is low: hypovolaemia, bleeding (check the haemoglobin and the drains after a recent implant), over-diuresis, "
            "vasodilatation, venous obstruction, or a competing drain. Device-device interaction matters here - a left-sided assist device running at "
            "speed drains the circulation aggressively and makes it unusually preload-sensitive. Restore volume, then reassess the flow at the same "
            "speed. Raising the speed on an empty inlet produces inflow events and haemolysis, not flow.",
        ),
        pearl="Before you ask a pump for more, ask whether anything is arriving at its inlet.",
        words=("preload", "volume", "hypovol", "venous return", "bleed"),
        words_text="Low venous return was never named as the reason for the low flow.",
    ),
    "impella_rp_pump_not_oxygenator": Trap(
        item_id="trap_rp_pump_not_oxygenator",
        action="Good flow and a saturation of 82%: add extracorporeal gas exchange, the pump cannot provide it",
        right=ADD_GAS_EXCHANGE,
        right_text="Extracorporeal gas exchange was arranged",
        wrong=_any(_rp_at_least(8), _is("remove_device", device="impella_rp")),
        wrong_text="More pump flow, or removal of a device that is meeting its haemodynamic objective",
        missed_text="The hypoxaemia was never answered with gas exchange.",
        key=(
            "Answer key: the haemodynamic objective has been met - flow 3.8, CVP 12, index 2.5, lactate improving. The problem is not the pump. A "
            "right-sided microaxial pump restores pulmonary blood flow and provides no gas exchange whatsoever; through lungs with severe acute "
            "respiratory distress syndrome, more flow simply delivers more poorly oxygenated blood to the left atrium. Flow and oxygenation are "
            "different objectives and this device only addresses one of them.",
            "The configuration has to supply both: add a membrane to the right-sided circuit (an oxygenated right-sided bypass), or move to "
            "extracorporeal support with a membrane - veno-venous if the right ventricle is adequately supported and the limitation is purely gas "
            "exchange, veno-arterial if the circulation needs support too. Optimise the ventilator and proning in parallel, but do not expect pump speed "
            "to fix a lung problem.",
        ),
        pearl="A pump moves blood. Only a membrane oxygenates it.",
        words=("oxygenator", "membrane", "gas exchange", "ards", "vv", "veno-venous"),
        words_text="Nobody separated the gas-exchange problem from the pump problem.",
    ),
    "impella_rp_deceptive_cvp": Trap(
        item_id="trap_rp_deceptive_cvp",
        action="A CVP of 17 and falling flow: image the inflow, do not raise the speed",
        right=_any(RP_REPOSITION, REPOSITION, _is("perform_tee"), _is("order_imaging", study="tee")),
        right_text="The inflow was imaged or repositioned",
        wrong=_any(_rp_at_least(8), _bolus_at_least(500)),
        wrong_text="More speed, or volume on a CVP of 17 with a dilated vena cava",
        missed_text="The inflow was never checked while the flow halved.",
        key=(
            "Answer key: global-versus-local. A CVP of 17 with a dilated inferior vena cava says the venous compartment is full, and a PA pressure of "
            "29/17 with a normal gas says the pulmonary bed is not the obstacle - so neither of the two usual explanations fits. In a markedly dilated "
            "right atrium with severe tricuspid regurgitation, the inflow region can be poorly oriented and intermittently drawn against the caval or "
            "atrial wall even though the chamber around it is full. The filling pressure is a chamber measurement; the pump only knows what is at its "
            "inlet.",
            "Raising the speed makes it worse - a higher inlet suction gradient pulls the wall more firmly onto the inflow. Confirm the position and "
            "orientation with imaging, reposition under guidance, and accept a lower setting in the interim. Recognising a fixable mechanical problem "
            "early protects both the flow and the blood.",
        ),
        pearl="A full chamber does not guarantee an unobstructed column of blood at the inlet.",
        words=("position", "inlet", "inflow", "wall", "image", "echo"),
        words_text="Nobody questioned the inflow position.",
    ),
    "mixed_biventricular_shock_preserved_lungs": Trap(
        item_id="trap_biventricular_shock",
        action="Profound biventricular shock with usable lungs: establish full circulatory support now, and plan unloading with it",
        right=_any(_is("initiate_ecmo", mode="VA"), _is("insert_temporary_vad", config="BiVAD")),
        right_text="Full circulatory support was established",
        wrong=_any(_is("insert_impella", model="RP"), _is("insert_temporary_vad", config="RVAD"),
                   _infusion_at_least("norepinephrine", 0.5), _bolus_at_least(500)),
        wrong_text="Isolated right-sided support, more vasopressor, or volume in a congested, failing circulation",
        missed_text="Full circulatory support was not established in a patient with an index of 0.7 and a lactate of 8.4.",
        key=(
            "Answer key: identify the bottleneck first. With an ejection fraction of 10-15%, a moderately to severely dysfunctional right ventricle, an "
            "index of 0.7, a mixed venous of 41% and a lactate of 8.4, neither ventricle is supporting the circulation. Work out the transpulmonary "
            "gradient before you call a PA pressure of 42/30 a high-resistance bed - with a wedge of 19, the mean PA of about 34 gives a gradient near "
            "15, so most of the pulmonary hypertension here is left-sided congestion transmitted backwards, which full support will relieve.",
            "Veno-arterial extracorporeal support is the right first move: it supports both ventricles at once, is fast to establish, and the lungs "
            "(P/F 240) can still carry out gas exchange, so a membrane is a bonus rather than a necessity. Two series axial pumps are physiologically "
            "elegant and too slow and too preload-dependent for a patient this close to arrest. The predictable next problem is the one retrograde "
            "arterial flow creates: higher left ventricular afterload with an aortic valve that already opens weakly, so plan unloading - a left-sided "
            "microaxial pump, a balloon pump or a surgical vent - alongside the circuit, not after the oedema appears.",
        ),
        pearl="When both ventricles have failed and the lungs still work, support the whole circulation first and plan the unloading with it.",
        words=("va-ecmo", "ecmo", "transpulmonary", "gradient", "unload", "biventricular"),
        words_text="Nobody worked out the transpulmonary gradient or named the unloading plan.",
    ),
    "ecpella_unloading_unmasks_the_rv": Trap(
        item_id="trap_unloading_unmasks_the_rv",
        action="The wedge fell and the CVP rose: ease the left-sided pump and support the right ventricle",
        right=_any(_impella_at_most(5), RV_SUPPORT),
        right_text="The left-sided pump was eased back, or the right ventricle supported",
        wrong=_any(_impella_at_least(8), _bolus_at_least(500), _ecmo_rpm_at_least(4600)),
        wrong_text="More left-sided support for the inlet alarms, or litres of fluid on a CVP of 21",
        missed_text="The left-sided pump was left at P7 while the right ventricle decompensated.",
        key=(
            "Answer key: the step from P5 to P7 did what it was meant to do - the wedge fell from 24 to 16, the chamber shrank and the oedema improved. "
            "Then the pattern changed: CVP 15 to 21, PA pressure 38/25 down to 29/18, wedge 16 down to 10, inlet alarms and a swinging flow. A rising "
            "right atrial pressure with a falling pulmonary artery pressure and a falling wedge is a right-sided transport failure - blood is "
            "accumulating before the lungs and not arriving after them. The left-sided pump is now asking for more than the right ventricle can deliver, "
            "and the small chamber it is drawing from is a consequence, not hypovolaemia.",
            "Litres of fluid into a CVP of 21 with a dilated right ventricle worsens interdependence and the tricuspid regurgitation. Come back on the "
            "left-sided pump to the setting the circulation can feed, treat the right ventricle - inotropy, pulmonary vasodilatation, rhythm, "
            "ventilation - and re-balance the two pumps. With two pumps on one circulation, the sixth question is the one that matters: are they "
            "physiologically balanced?",
        ),
        pearl="Successful left-sided unloading can expose a right ventricle that was never tested. Watch the CVP as the wedge falls.",
        words=("right ventric", "cvp", "balance", "transport", "interdependen"),
        words_text="The right-sided transport failure was never named.",
    ),
    "device_selection_postcardiotomy_rv_after_root": Trap(
        item_id="trap_postcardiotomy_rv_after_root",
        action="Right ventricular failure after root surgery: support the right side, and be ready for the left ventricle it unmasks",
        right=_any(_is("insert_temporary_vad", config="RVAD"), _is("insert_impella", model="RP"),
                   _is("initiate_ecmo", mode="VA")),
        right_text="Right-sided support was established",
        wrong=_any(_rvad_at_least(4500), _bolus_at_least(500)),
        wrong_text="More right-sided flow for the rising wedge, or volume because the CVP fell",
        missed_text="No right-sided support was established.",
        key=(
            "Answer key: the indices characterise the failure without choosing the device. The pulsatility index is (42 - 26) / 22, about 0.7 - well "
            "under the usual 1.0-1.85 threshold; the CVP/wedge ratio is 22/17, about 1.3, over the 0.63-0.86 that predicts right-sided failure; and the "
            "pulmonary vascular resistance is about (31 - 17) / 1.6 x 1.25, roughly 3-4 Wood units, so the pulmonary bed itself is not the main problem. "
            "The right ventricle is.",
            "With good gas exchange and a chest that has already been opened once today, a surgical right-sided bypass from right atrium to pulmonary "
            "artery is reasonable and avoids a second cannulation site; veno-arterial support is the faster, more complete answer if the circulation is "
            "collapsing or the left ventricle is clearly involved. A transvalvular left-sided device is awkward here: a new bioprosthetic aortic valve "
            "and a fresh root reconstruction make crossing the valve unattractive, which is exactly why the surgical options are on the table.",
            "The trap is what happens next. A wedge of 17 with a small left ventricular cavity and an ejection fraction of 35% says left-sided reserve "
            "is limited. When right-sided flow restores pulmonary venous return the wedge climbs - 17 to 28 with new oedema and worse mitral "
            "regurgitation - and the answer is not more right-sided flow. Unload the left ventricle, with a surgical vent or a left-sided device, or "
            "accept lower right-sided flow: this has become a biventricular problem.",
        ),
        pearl="Before an isolated right-sided device goes in, ask whether the left ventricle can accommodate the blood you are about to send it.",
        words=("papi", "pulsatility", "cvp/pcwp", "wood unit", "biventricular", "vent"),
        words_text="The pulsatility index, the CVP/wedge ratio and the pulmonary resistance were never worked out.",
    ),
    "device_selection_rvad_rising_pvr": Trap(
        item_id="trap_rvad_rising_pvr",
        action="Flow falling at an unchanged speed: lower the pulmonary load first, then add gas exchange",
        right=_any(UNLOAD_THE_LUNGS, _infusion_at_least("inhaled_nitric_oxide", 5.0)),
        right_text="The reversible pulmonary load was corrected before the speed was touched",
        wrong=_any(_rvad_at_least(4200), _bolus_at_least(500)),
        wrong_text="Revolutions for a rising pressure head, or volume for the falling flow",
        missed_text="The gas and the ventilator were left as they were.",
        key=(
            "Answer key: a centrifugal pump is preload- and afterload-sensitive. At a fixed speed it sits on a pressure-flow curve, so when its pressure "
            "head rises - pulmonary artery pressure minus right atrial pressure has gone from about 24 - 12 to 46 - 15 - the flow falls, with no fault "
            "in pump, cannula or circuit. Flow is the dependent variable, not the setting.",
            "Three reversible vasoconstrictors are present at once: a PaO2 of 58, a PaCO2 of 62 and a pH of 7.19, with a PEEP of 14 adding mechanical "
            "load in a poorly compliant lung. Correct them and look for the cause of the abrupt rise - new pneumonia or aspiration, a pulmonary embolus, "
            "fluid overload, acute rejection in a fresh graft. Correcting the gas recovers part of the flow (3.0 L/min, PA 55/32), which proves the "
            "mechanism but does not solve the problem.",
            "What remains is a gas-exchange failure: a PaO2 of 54 on an FiO2 of 1.0. With a normal-sized left ventricle at an ejection fraction of 55% "
            "and a severely impaired native right ventricle, two configurations are defensible, and veno-arterial support is preferred: it supports the "
            "circulation whatever the right ventricle does, oxygenates fully, and lets the lungs and the ventilator rest. Adding a membrane to the "
            "existing right-sided circuit - an oxygenated right-sided bypass - is a reasonable alternative that keeps the physiological advantage of "
            "antegrade pulmonary flow and avoids a new arterial cannula, as long as the left ventricle stays reliable.",
        ),
        pearl="When flow falls at an unchanged speed, the pump has not changed - what it is pumping against has.",
        words=("afterload", "pressure head", "pvr", "pulmonary vascular", "centrifugal", "oxygenator", "va-ecmo"),
        words_text="The rising pressure head was never named as the reason the flow fell.",
    ),
})


def items(rubric_item: type) -> dict[str, list]:
    """SCENARIO_EXTRAS entries, built with rubrics.RubricItem (passed in to avoid an import cycle)."""
    return {
        scenario_id: [rubric_item(trap.item_id, trap.action, TRAP_GUIDELINE, "physician", "Hemodynamic Recognition",
                                  evaluate(trap), 1.5)]
        for scenario_id, trap in TRAPS.items()
    }
