"""The classic device cases, written out as decision nodes by problem family.

The evolving distension, suction, differential-hypoxaemia, balloon-timing, durable-pump and
recirculation cases each pose one bedside decision, and cases in the same family pose the same one:
the ventricle that has stopped opening asks the same question whether it reached that state after an
infarct, after a cardiotomy or in a quick drill. So the branches are written once per family here and
attached to every case in it, which keeps the teaching identical everywhere and keeps one place to
correct.

These cases keep the rubric items they already had; this module only adds the debrief's decision-path
section, so nothing is scored twice. Device names stay generic (ACCME Standard 1/2).
"""

from __future__ import annotations

from app.ai.decision_nodes import (
    Branch,
    CaseBlueprint,
    DecisionNode,
    any_of,
    diagnosed,
    did,
    dropped,
    either,
    field_at_least,
    field_at_most,
    infusion_at_least,
    infusion_raised,
    is_cmd,
    raised,
    spoke,
)

ELSO_VA = "ELSO interim guidelines for venoarterial ECMO in adult cardiac patients"
ISHLT_2023 = "2023 ISHLT guidelines for mechanical circulatory support"
IABP_TIMING = "IABP timing and safety: inflate at the dicrotic notch, deflate just before systole, verify at 1:2; a helium leak means rupture"
ELSO_VV = "ELSO guidance on venovenous ECMO: recirculation, cannula position and membrane function"

LEFT_PUMP = any_of(is_cmd("insert_impella", model="CP"), is_cmd("insert_impella", model="5.5"))
UNLOAD = either(
    did(LEFT_PUMP),
    did(is_cmd("insert_lv_vent")),
    did(is_cmd("insert_iabp")),
    did(field_at_least("set_impella", "p_level", 5)),
    did(dropped("set_ecmo", "rpm", by=300)),
    did(any_of(infusion_raised("dobutamine"), infusion_raised("milrinone"))),
)


# ------------------------------------------------------------------ left ventricular distension
DISTENSION = DecisionNode(
    key="family_lv_distension",
    title="A ventricle that has stopped opening on retrograde flow",
    objective="Recognise left ventricular distension on VA-ECMO and choose an unloading strategy",
    question="The pulse pressure is flat, the aortic valve is barely opening and the wedge is climbing. What decompresses this ventricle?",
    branches=(
        Branch(
            kind="optimal",
            label="Unload the ventricle: a transvalvular microaxial pump, a surgical vent, a balloon pump or an inodilator with less circuit flow",
            detect=UNLOAD,
            consequence="The wedge falls, the valve starts opening again on a share of beats and the pulse pressure returns; the stasis in the "
                        "root and the pulmonary oedema both settle.",
            teaching="Any route that lowers end-diastolic volume counts - mechanical venting, afterload reduction or contractility - and the "
                     "choice is made by the ventricle in front of you, not by the device catalogue.",
        ),
        Branch(
            kind="harmful",
            label="Raise the circuit flow instead",
            detect=did(raised("set_ecmo", "rpm", by=300)),
            consequence="Mean pressure rises and so does the afterload the ventricle has to overcome: the pulse pressure narrows further, the "
                        "wedge climbs, the valve stays shut and smoke appears in the root.",
            teaching="More retrograde flow is more afterload. On a ventricle that cannot open the valve, it is the one move that makes the "
                     "distension worse while the numbers on the console look better.",
        ),
        Branch(
            kind="harmful",
            label="Volume into a distended ventricle",
            detect=did(field_at_least("administer_bolus", "ml", 500)),
            consequence="The wedge rises further and the oedema worsens; the filling pressures were never the problem.",
            teaching="A narrow pulse pressure on VA-ECMO is not hypovolaemia. Read the wedge and the valve before anything is hung.",
        ),
    ),
    key_points=(
        "Answer key: the aortic valve opening ratio and the pulse pressure are the vital signs here. A pulse pressure under 10-15 mmHg with a "
        "rising wedge is functional valve closure, and it leads to stasis in the root and the ventricle, thrombus, and hydrostatic pulmonary "
        "oedema before the chest film changes.",
        "Confirm it rather than assume it: echo for the valve, the chamber size and smoke, and the filling pressures. Then unload, and show that "
        "it worked - the wedge falling, the valve opening again, the pulse pressure returning.",
        "Options are compared by mechanism: inodilator support, afterload reduction, a balloon pump, a transvalvular microaxial pump, a surgical "
        "apical or pulmonary venous vent, atrial septostomy.",
    ),
    window_s=3600.0,
    source=ELSO_VA,
)

# ------------------------------------------------------------------ suction on a left-sided pump
SUCTION = DecisionNode(
    key="family_suction",
    title="A suction alarm on a left-sided pump",
    objective="Recognise suction as a question about the chamber the pump drains, and correct it without raising support",
    question="The pump is alarming for suction and the flow is swinging. What now?",
    branches=(
        Branch(
            kind="optimal",
            label="Take the demand off the chamber: lower the performance level, restore filling, and look at the position",
            detect=either(
                did(dropped("set_impella", "p_level", by=1)),
                did(field_at_least("administer_bolus", "ml", 250)),
                did(is_cmd("set_impella", position="correct")),
                diagnosed("tee"),
            ),
            consequence="The alarm clears, the flow steadies and the motor current stops flattening.",
            teaching="The three causes are an empty chamber, a failing right ventricle that is not filling it, and an inlet against the wall or "
                     "the septum. The first move is always to ask the pump for less while you find out which.",
        ),
        Branch(
            kind="harmful",
            label="Raise the performance level to chase the flow",
            detect=did(raised("set_impella", "p_level", by=1)),
            consequence="The pump demands more blood than the chamber can give, so the inlet collapses against the wall more often: the flow "
                        "falls further, the alarms continue and haemolysis rises.",
            teaching="A suction alarm is not an instruction to give more speed. It is a question about why the chamber is empty.",
        ),
    ),
    key_points=(
        "Answer key: suction means the inlet cannot get blood out of the cavity. Separate hypovolaemia, right ventricular failure, tamponade, "
        "arrhythmia and malposition with the filling pressures and the echo, because the fix differs completely between them.",
        "Show that it is corrected: the alarm gone, the flow steady and the motor current pulsatile again.",
    ),
    window_s=3600.0,
    source=ISHLT_2023,
)

# ------------------------------------------------------------------ differential hypoxaemia
HARLEQUIN = DecisionNode(
    key="family_harlequin",
    title="Upper-body hypoxaemia as the ventricle recovers",
    objective="Detect differential hypoxaemia with right-sided sampling and treat it at the lung or the circuit",
    question="The lower-body saturation is 99% and the right hand is in the 80s. What does that mean and what is done about it?",
    branches=(
        Branch(
            kind="optimal",
            label="Right radial gas and probe, then recruit the lung or reconfigure the circuit",
            detect=either(
                did(any_of(is_cmd("draw_abg", site="right_radial"), is_cmd("order_lab_panel", panel="abg_radial"))),
                diagnosed("abg"),
                did(any_of(raised("set_ventilator", "fio2", by=0.05), raised("set_patient", "ventilator_fio2", by=0.05),
                           raised("set_ventilator", "peep", by=2), raised("set_patient", "peep", by=2))),
                did(field_at_least("set_ecmo", "venous_return_fraction", 0.2)),
            ),
            consequence="The gradient between the right arm and the circuit is documented, and recruiting the lung or splitting part of the "
                        "return to the venous side lifts the upper-body saturation.",
            teaching="The watershed sits in the arch. As native ejection returns, the coronaries and the brain are fed by blood that passed "
                     "through lungs doing almost no gas exchange.",
        ),
        Branch(
            kind="harmful",
            label="Turn the sweep gas up for the hypoxaemia",
            detect=did(raised("set_ecmo", "sweep_lpm", by=1.0)),
            consequence="The carbon dioxide falls and the upper-body saturation does not move, because circuit blood never reaches the arch.",
            teaching="Sweep gas governs carbon dioxide, not where oxygenated blood goes.",
        ),
        Branch(
            kind="harmful",
            label="Trust the lower-body probe",
            detect=spoke("the foot is fine", "ninety eight", "98 is fine", "probe is wrong", "artefact", "artifact"),
            consequence="The femoral probe reads 98-99% throughout because it samples circuit blood, while the heart and the brain are perfused "
                        "in the 80s.",
            teaching="On femoral VA-ECMO, monitor the right radial artery: the innominate territory is the last to be reached by circuit blood.",
            unless_optimal=True,
        ),
    ),
    key_points=(
        "Answer key: this is the north-south or Harlequin problem, and it appears exactly when the ventricle recovers - the restored ejection "
        "you wanted is what carries desaturated blood to the arch.",
        "The moves are right radial sampling and a right-hand probe, lung recruitment (FiO2, PEEP, treat the oedema), and reconfiguring the "
        "circuit - a venous return limb or an upper-body return - if the gradient persists.",
    ),
    window_s=3600.0,
    source=ELSO_VA,
)

# ------------------------------------------------------------------ balloon pump timing and safety
BALLOON = DecisionNode(
    key="family_iabp_timing",
    title="Balloon timing read off the waveform",
    objective="Set inflation and deflation against the waveform landmarks, and treat a helium leak as a rupture",
    question="The augmentation does not look right. What do you change, and what would make you take the balloon out?",
    branches=(
        Branch(
            kind="optimal",
            label="Correct the timing against the landmarks, read at 1:2",
            detect=either(
                did(lambda a: a["command_type"] == "set_iabp"
                    and ("inflate_offset_ms" in a["delta"] or "deflate_offset_ms" in a["delta"])),
                did(is_cmd("set_iabp", ratio="1:2")),
            ),
            consequence="Inflation returns to the dicrotic notch and deflation to just before the upstroke: the augmented diastolic peak rises "
                        "above the unassisted systolic pressure and the assisted end-diastolic pressure falls below the unassisted one.",
            teaching="Early inflation shuts the valve prematurely and raises filling pressure; late inflation blunts augmentation; early "
                     "deflation loses the afterload reduction; late deflation adds afterload to the next systole. Each has its own waveform.",
        ),
        Branch(
            kind="optimal",
            label="Stop pumping and remove the balloon after a helium leak, then escalate support",
            detect=either(
                did(any_of(is_cmd("remove_device", device="iabp"), is_cmd("set_iabp", pumping=False))),
                did(any_of(is_cmd("initiate_ecmo"), LEFT_PUMP, infusion_raised("dobutamine"), infusion_raised("norepinephrine"))),
            ),
            consequence="The augmentation plateau is gone and the patient is supported another way while the balloon comes out.",
            teaching="Blood in the gas line or a helium alarm means rupture: gas embolism and entrapment are the risks, so the balloon comes out "
                     "promptly and the support it was providing has to be replaced.",
        ),
    ),
    key_points=(
        "Answer key: read timing at 1:2 so the assisted and unassisted beats sit side by side. Inflation belongs at the dicrotic notch, "
        "deflation immediately before the systolic upstroke.",
        "A helium leak is a safety event, not a timing problem. Stop counterpulsation, remove the balloon and escalate.",
    ),
    window_s=3600.0,
    source=IABP_TIMING,
)

# ------------------------------------------------------------------ durable pump, low flow
DURABLE_LOW_FLOW = DecisionNode(
    key="family_durable_low_flow",
    title="Low flow on a durable pump",
    objective="Work out why a durable pump is not filling, and treat the cause rather than the alarm",
    question="The flow and the pulsatility index have fallen. What is the cause, and what do you do about it?",
    branches=(
        Branch(
            kind="optimal",
            label="Assess filling and geometry first - echo, filling pressures, a speed ramp - then treat the cause",
            detect=either(
                diagnosed("tee", "ramp", "hemodynamics"),
                did(is_cmd("set_heartmate3", speed_ramp="start")),
                did(any_of(infusion_raised("milrinone"), infusion_raised("dobutamine"), infusion_raised("epinephrine"),
                           infusion_at_least("inhaled_nitric_oxide", 5.0), infusion_raised("heparin"))),
                did(dropped("set_heartmate3", "speed_rpm", by=100)),
            ),
            consequence="The cause separates out: an underfilled ventricle, a failing right ventricle, tamponade, or obstruction in the pump or "
                        "the outflow graft, each with its own flow, power and pulsatility signature.",
            teaching="Flow, power and pulsatility index together name the problem. Low flow with low power is underfilling or obstruction before "
                     "the pump; low flow with high or erratic power is thrombus or a twisted graft.",
        ),
        Branch(
            kind="harmful",
            label="Raise the speed to clear the alarm",
            detect=did(raised("set_heartmate3", "speed_rpm", by=200)),
            consequence="The ventricle collapses further onto the inflow, the suction and low-flow alarms continue and the ectopy worsens.",
            teaching="Speed only moves blood that reaches the inflow. Into an underfilled ventricle it buys suction and arrhythmia.",
        ),
    ),
    key_points=(
        "Answer key: a durable pump cannot make its own preload. Low flow is a question about what is delivering blood to it - volume status, "
        "the right ventricle, the pericardium - or about obstruction in the pump itself.",
        "An echo-guided speed ramp separates right ventricular failure and tamponade from outflow obstruction: watch chamber size, septal "
        "position and aortic valve opening as the speed changes.",
    ),
    window_s=3600.0,
    source=ISHLT_2023,
)

# ------------------------------------------------------------------ venovenous recirculation
RECIRCULATION = DecisionNode(
    key="family_recirculation",
    title="A saturation that will not come up on venovenous support",
    objective="Separate recirculation, inadequate flow and membrane failure with the circuit numbers",
    question="The patient is still hypoxaemic at full support. Which of the three is it, and what do you change?",
    branches=(
        Branch(
            kind="optimal",
            label="Read the circuit before changing it: pre- and post-membrane saturations and the pressure drop, then adjust flow or position",
            detect=either(
                diagnosed("circuit"),
                did(is_cmd("order_lab_panel", panel="ecmo_circuit_gas")),
                did(dropped("set_ecmo", "rpm", by=200)),
                did(is_cmd("change_cannula")),
            ),
            consequence="A high pre-membrane saturation with a falling patient saturation is recirculation; a normal pre-membrane saturation with "
                        "a flow well under the patient's cardiac output is inadequate support; a pressure drop over 50 mmHg across the membrane is "
                        "a failing oxygenator.",
            teaching="Arterial saturation on venovenous support is governed by the ratio of circuit flow to native cardiac output, and by how "
                     "much of the circuit flow is the same blood going round again.",
        ),
        Branch(
            kind="harmful",
            label="Raise the pump speed into the recirculation",
            detect=did(raised("set_ecmo", "rpm", by=200)),
            consequence="Pre-membrane saturation climbs while the patient's saturation falls: more of the drainage is oxygenated return blood.",
            teaching="Where the cannulae sit too close, more speed moves more of the same blood round the circuit rather than through the patient.",
            unless_optimal=True,
        ),
        Branch(
            kind="harmful",
            label="Turn the sweep gas up for the hypoxaemia",
            detect=did(raised("set_ecmo", "sweep_lpm", by=1.0)),
            consequence="The carbon dioxide falls and the saturation does not move.",
            teaching="Sweep gas governs carbon dioxide clearance, not oxygenation.",
            unless_optimal=True,
        ),
    ),
    key_points=(
        "Answer key: the three causes look identical at the bedside and different in the circuit numbers. Draw the pre- and post-membrane "
        "saturations and read the pressure drop before changing a setting.",
        "Recirculation is corrected by cannula position and by matching flow to drainage, not by more speed.",
    ),
    window_s=3600.0,
    source=ELSO_VV,
)


# ------------------------------------------------------------------ the membrane itself
OXYGENATOR = DecisionNode(
    key="family_oxygenator",
    title="The membrane stops doing its job",
    objective="Recognise a failing oxygenator from the circuit gases and the pressure drop, and change it before it fails outright",
    question="Gas exchange is deteriorating at unchanged settings. Is this the membrane, and when does it get changed?",
    branches=(
        Branch(
            kind="optimal",
            label="Prove it on the circuit - post-membrane gas and the pressure drop - then change the oxygenator",
            detect=either(
                diagnosed("circuit"),
                did(is_cmd("order_lab_panel", panel="ecmo_circuit_gas")),
                did(any_of(is_cmd("ecmo_circuit_action", action="exchange_oxygenator"),
                           is_cmd("ecmo_circuit_action", action="add_parallel_oxygenator"),
                           is_cmd("set_temporary_vad", exchange_oxygenator=True))),
            ),
            consequence="A post-membrane oxygen tension that no longer rises with the blender, a widening pressure drop across the membrane and "
                        "rising D-dimer with falling platelets name the oxygenator. After the change the post-membrane gas and the carbon dioxide "
                        "clearance both recover.",
            teaching="A pressure drop over about 50 mmHg across the membrane, or a post-membrane gas that does not respond to FiO2, is a failing "
                     "oxygenator; thrombus also consumes platelets and fibrinogen.",
        ),
        Branch(
            kind="harmful",
            label="Chase it with the blender and the pump instead",
            detect=did(any_of(raised("set_ecmo", "fio2", by=0.1), raised("set_ecmo", "rpm", by=300))),
            consequence="The post-membrane gas barely moves, because the limitation is the membrane surface rather than the gas being offered to "
                        "it, and higher flow through a clotting membrane raises the pressure drop and the shear.",
            teaching="When the membrane is the limit, more oxygen and more speed buy haemolysis, not gas exchange.",
            unless_optimal=True,
        ),
    ),
    key_points=(
        "Answer key: the circuit tells you this, not the patient. Post-membrane gas, the pressure drop across the membrane, and the trend in "
        "platelets, fibrinogen and D-dimer.",
        "Carbon dioxide clearance fails first on a degrading membrane, because it depends on the sweep gas meeting an intact surface; a sweep "
        "increase that does not move the carbon dioxide is itself a sign.",
    ),
    window_s=3600.0,
    source=ELSO_VV,
)

# ------------------------------------------------------------------ an underfilled centrifugal pump
TEMPORARY_VAD = DecisionNode(
    key="family_temporary_vad",
    title="Chatter and falling flow on a temporary centrifugal pump",
    objective="Read inflow chatter as under-filling, find out why, and avoid pumping harder against it",
    question="The inflow is chattering and the flow is falling. What is under it, and what do you do first?",
    branches=(
        Branch(
            kind="optimal",
            label="Lower the speed, restore volume and look for the cause - bleeding, tamponade, a cannula against the wall",
            detect=either(
                did(dropped("set_temporary_vad", "speed_rpm", by=200)),
                did(field_at_least("administer_bolus", "ml", 250)),
                did(any_of(is_cmd("transfuse_blood_product"), is_cmd("relieve_tamponade"), is_cmd("set_temporary_vad", reposition=True))),
                diagnosed("tee"),
            ),
            consequence="The chatter settles and the flow steadies at the lower speed while the cause is treated; filling pressures that "
                        "equalise with falling flow after cardiac surgery point at tamponade and the chest is re-explored.",
            teaching="Chatter is the cannula telling you it has run out of blood. Bleeding, tamponade and over-pumping all produce it, and the "
                     "pump cannot tell them apart - the filling pressures, the drains and the echo can.",
        ),
        Branch(
            kind="harmful",
            label="Raise the speed to hold the flow",
            detect=did(raised("set_temporary_vad", "speed_rpm", by=200)),
            consequence="The inflow collapses harder, the flow falls further and haemolysis rises; on a two-pump circulation the right-sided "
                        "pump then outruns the left-sided one and floods the lungs.",
            teaching="Keep right-sided flow at or below left-sided flow, and never answer chatter with speed.",
        ),
    ),
    key_points=(
        "Answer key: rising filling pressures that equalise, with falling device flow, after cardiac surgery is tamponade until proven "
        "otherwise, and it is treated by re-exploration rather than by the console.",
        "The first move is always to ask the pump for less while the cause is found: speed down, volume or blood in, image the cannula and the "
        "pericardium.",
    ),
    window_s=3600.0,
    source=ISHLT_2023,
)


#: Which node set belongs to which cases. One family, one set of branches, every case in it.
FAMILIES: dict[str, tuple[DecisionNode, ...]] = {
    "ecpella_shock": (DISTENSION,),
    "cs_va_ecmo_lv_distension": (DISTENSION,),
    "preset_va_ecmo_lv_distension": (DISTENSION,),
    "preset_central_ecmo_lv_vent": (DISTENSION,),
    "ecpella_stemi_lv_distension_suction": (DISTENSION, SUCTION),
    "ecpella_suction": (SUCTION,),
    "preset_impella_suction": (SUCTION,),
    "harlequin_lv_recovery": (HARLEQUIN,),
    "preset_harlequin": (HARLEQUIN,),
    "iabp_timing": (BALLOON,),
    "preset_iabp_timing_helium": (BALLOON,),
    "hm3_low_flow": (DURABLE_LOW_FLOW,),
    "preset_hm3_low_flow": (DURABLE_LOW_FLOW,),
    "hm3_pump_thrombosis": (DURABLE_LOW_FLOW,),
    "vv_ecmo_recirculation": (RECIRCULATION,),
    "vv_recirculation_or_high_output": (RECIRCULATION,),
    "vv_ecmo_oxygenation_limits": (RECIRCULATION,),
    "preset_vv_oxygenator_failure": (OXYGENATOR,),
    "preset_vv_oxygenator_thrombosis": (OXYGENATOR,),
    "preset_vv_co2_clearance_failure": (OXYGENATOR,),
    "vv_ards_membrane_failure": (RECIRCULATION, OXYGENATOR),
    "preset_temporary_bivad_bleeding": (TEMPORARY_VAD,),
    "preset_la_fa_vad_shock": (TEMPORARY_VAD,),
    "vv_drainage_chatter_volume_vs_abdomen": (TEMPORARY_VAD,),
}

_NOTE = ("This case's decision is written out here in the same structure as the blueprint cases: the question, the branch taken, the branches "
         "not taken with what they would have produced, and the reasoning either way. It is scored once, in the critical action checklist above.")


def family_blueprints() -> dict[str, CaseBlueprint]:
    """The classic cases, keyed by scenario id, each carrying its family's decision nodes."""
    out: dict[str, CaseBlueprint] = {}
    for scenario_id, nodes in FAMILIES.items():
        anchors = tuple((f"{n.title}", n.key_points[0], n.source) for n in nodes if n.key_points)
        out[scenario_id] = CaseBlueprint(scenario_id=scenario_id, nodes=nodes, anchors=anchors, note=_NOTE)
    return out
