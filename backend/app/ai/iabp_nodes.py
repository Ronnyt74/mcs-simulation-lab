"""The balloon pump teaching series as decision nodes.

Fifteen cases built from a tutoring series on counterpulsation: the four timing errors, the cases
where the balloon is innocent (inadequate support, vasoplegia, atrial fibrillation, right
ventricular failure), the support ceiling, acute mitral regurgitation, and the mechanical
complications (rupture, migration in both directions, a balloon too small for the aorta).

Two ideas run through the whole series and the nodes are written around them:

1. **Counterpulsation has two halves.** Diastolic augmentation (inflation, coronary and systemic
   perfusion) and presystolic unloading (deflation, afterload and myocardial oxygen demand) fail
   separately. Read them separately: the augmented peak against the unassisted systolic pressure for
   the first, the assisted against the unassisted end-diastolic pressure for the second.
2. **Device function, ventricular response and systemic perfusion are three different questions.** A
   console can be perfect while the ventricle is failing and the patient is dying.

Device names stay generic in everything a learner reads (ACCME Standard 1/2).

Node opening: a node whose ``opens`` names a scenario event only opens when that event fires, and
only events that change a physiological parameter reach the session log.
"""

from __future__ import annotations

from app.ai.decision_nodes import (
    Branch,
    CaseBlueprint,
    DecisionNode,
    NODE_GUIDELINE,
    any_of,
    did,
    diagnosed,
    dropped,
    either,
    evaluate,
    field_at_least,
    infusion_at_least,
    infusion_raised,
    is_cmd,
    raised,
    spoke,
)

TMCS_2025 = "2025 EACTS/STS/AATS guidelines on temporary mechanical circulatory support in adult cardiac surgery"
ACC_CS_2025 = "2025 ACC concise clinical guidance on cardiogenic shock"
SCAI_2022 = "SCAI SHOCK stage classification, 2022 update"
ACS_2025 = "2025 ACC/AHA/ACEP/NAEMSP/SCAI acute coronary syndromes guideline"

# ------------------------------------------------------------------ shared detectors
DEFLATE_EARLIER = dropped("set_iabp", "deflate_offset_ms", by=30.0)
DEFLATE_LATER = raised("set_iabp", "deflate_offset_ms", by=30.0)
INFLATE_EARLIER = dropped("set_iabp", "inflate_offset_ms", by=25.0)
INFLATE_LATER = raised("set_iabp", "inflate_offset_ms", by=25.0)
FIDDLED = any_of(raised("set_iabp", "augmentation_pct", by=5.0), dropped("set_iabp", "augmentation_pct", by=5.0),
                 is_cmd("set_iabp", ratio=1), is_cmd("set_iabp", ratio=2), is_cmd("set_iabp", ratio=3))
ESCALATED = any_of(is_cmd("insert_impella", model="CP"), is_cmd("insert_impella", model="5.5"),
                   is_cmd("initiate_ecmo", mode="VA"))
INOTROPE = any_of(infusion_at_least("dobutamine", 2.5), infusion_at_least("milrinone", 0.125),
                  infusion_at_least("epinephrine", 0.02))
PRESSOR_CHASE = infusion_at_least("norepinephrine", 0.25)
VOLUME = any_of(field_at_least("give_volume", "ml", 500.0), field_at_least("administer_bolus", "ml", 500.0))
RIGHT_SUPPORT = any_of(is_cmd("insert_impella", model="RP"), is_cmd("insert_temporary_vad", config="RVAD"))
REPOSITION = is_cmd("set_iabp", position="correct")
STOP_PUMPING = any_of(is_cmd("set_iabp", pumping=False), is_cmd("remove_device", device="iabp"))

TWO_HALVES = (
    "Read the two halves separately. Diastolic augmentation: the augmented peak against the patient's own (unassisted) "
    "systolic pressure. Presystolic unloading: the assisted end-diastolic pressure against the unassisted one.",
)


# ==================================================================== 1. late deflation
LATE_DEFLATION = CaseBlueprint(
    scenario_id="iabp_late_deflation_post_mi",
    nodes=(
        DecisionNode(
            key="late_deflation_timing",
            title="A beautiful augmented peak with no unloading",
            objective="Judge deflation timing from the assisted and unassisted end-diastolic pressures rather than from the augmented peak",
            question="The augmented peak is higher than his own systolic pressure, but the assisted end-diastolic pressure is no lower "
                     "than the unassisted one and the assisted systolic pressure is higher. What is wrong, and what do you change?",
            window_s=900.0,
            domain="Device & Circuit Management",
            weight=2.0,
            source=TMCS_2025,
            branches=(
                Branch(kind="optimal", label="Deflate earlier, back to just before the systolic upstroke",
                       detect=either(did(DEFLATE_EARLIER), spoke("late deflation", "deflate earlier", "deflating late")),
                       consequence="The assisted end-diastolic pressure falls clearly below the unassisted one, the assisted systolic "
                                   "pressure falls below the unassisted systolic, and the mean pressure holds.",
                       teaching="Deflation sets the pressure the ventricle has to open against. Moving it back to the point just before "
                                "the upstroke is what produces presystolic unloading."),
                Branch(kind="suboptimal", label="Change the augmentation volume or the ratio instead",
                       detect=did(FIDDLED), unless_optimal=True,
                       consequence="The size of the augmented peak changes a little; the unloading half of counterpulsation does not.",
                       teaching="Augmentation percentage and ratio change how much the balloon does, not when it does it."),
                Branch(kind="harmful", label="Deflate later still",
                       detect=did(DEFLATE_LATER),
                       consequence="The assisted systolic pressure rises further and the assisted end-diastolic pressure stays at or "
                                   "above the unassisted one: more work, more oxygen demand, for a ventricle that has none to spare.",
                       teaching="Late deflation means the ventricle ejects against a balloon that has not emptied."),
            ),
            key_points=TWO_HALVES + (
                "The two numbers that gave it away: the unassisted end-diastolic pressure and the assisted end-diastolic pressure are "
                "the same, so there is no presystolic unloading at all; and the assisted systolic pressure is higher than the "
                "unassisted one, so the ventricle is ejecting against a balloon that is still partly inflated.",
                "The physiological cost is increased wall stress and myocardial oxygen demand at the one moment counterpulsation "
                "exists to reduce them. The handsome augmented peak is irrelevant to that cost.",
                "Late deflation is the timing error that can make an ischaemic ventricle worse while the console looks its best.",
            ),
        ),
    ),
    anchors=(
        ("What the augmented peak does and does not tell you",
         "A large augmented peak says the balloon inflated and displaced volume in diastole. It says nothing about when the balloon "
         "emptied, and therefore nothing about the load the ventricle meets at the start of the next systole.", TMCS_2025),
        ("Reading timing at the bedside",
         "Run the balloon at 1:2 and compare the beats: unassisted systolic against augmented peak for the diastolic half, unassisted "
         "against assisted end-diastolic pressure for the systolic half.", ""),
    ),
)

# ==================================================================== 2. late inflation
LATE_INFLATION = CaseBlueprint(
    scenario_id="iabp_late_inflation_missed_diastole",
    nodes=(
        DecisionNode(
            key="late_inflation_timing",
            title="Poor augmentation with unloading intact",
            objective="Recognise late inflation as a lost diastolic opportunity rather than a failure of systolic unloading",
            question="The augmented peak is lower than her own systolic pressure, while the assisted end-diastolic pressure is well "
                     "below the unassisted one. Which half of counterpulsation is failing, and what do you change?",
            window_s=900.0,
            domain="Device & Circuit Management",
            weight=2.0,
            source=TMCS_2025,
            branches=(
                Branch(kind="optimal", label="Inflate earlier, onto the dicrotic notch",
                       detect=either(did(INFLATE_EARLIER), spoke("late inflation", "inflate earlier", "dicrotic")),
                       consequence="The augmented peak rises above her own systolic pressure and the diastolic pressure-time index "
                                   "improves; the unloading half, which was already working, is unchanged.",
                       teaching="Inflation belongs at the dicrotic notch, the moment the aortic valve closes. Later than that, part of "
                                "diastole has already run off before the balloon fills."),
                Branch(kind="suboptimal", label="Raise the augmentation volume to chase the peak",
                       detect=did(FIDDLED), unless_optimal=True,
                       consequence="A fuller balloon inflated at the wrong moment still misses the early part of diastole.",
                       teaching="Volume cannot buy back time that has already passed."),
                Branch(kind="harmful", label="Inflate later still",
                       detect=did(INFLATE_LATER),
                       consequence="Augmentation falls away further, and with a severely ischaemic ventricle the coronary perfusion "
                                   "pressure she depends on falls with it.",
                       teaching=""),
            ),
            key_points=TWO_HALVES + (
                "Here the assisted end-diastolic pressure is clearly below the unassisted one and the assisted systolic pressure is "
                "below the unassisted systolic, so deflation and presystolic unloading are working. Only the diastolic half is lost.",
                "Late inflation is a missed diastolic opportunity, not a failure of systolic unloading. In a patient whose problem is "
                "ischaemia, that missed opportunity is the half you most wanted.",
                "A note from this simulator rather than from the textbook: in the engine the augmented peak shrinks towards the "
                "patient's own systolic pressure as inflation gets later, instead of falling below it, because the balloon still "
                "displaces its full volume once it fills. Judge inflation by where it starts on the trace relative to the dicrotic "
                "notch, and by how little the diastolic pressure-time area gains.",
            ),
        ),
    ),
    anchors=(
        ("The dicrotic notch is the landmark",
         "Aortic valve closure marks the start of the diastolic window. Inflation on the notch captures the whole window; inflation "
         "after it captures what is left.", TMCS_2025),
    ),
)

# ==================================================================== 3. early deflation
EARLY_DEFLATION = CaseBlueprint(
    scenario_id="iabp_early_deflation_short_augmentation",
    nodes=(
        DecisionNode(
            key="early_deflation_timing",
            title="A short augmentation that ends too soon",
            objective="Recognise early deflation from a truncated augmentation with preserved presystolic unloading",
            question="Inflation is on the notch, the augmented peak is good but brief, and the pressure falls away steeply before the "
                     "next upstroke. The assisted end-diastolic pressure is still below the unassisted one. What is the error?",
            window_s=900.0,
            domain="Device & Circuit Management",
            weight=2.0,
            source=TMCS_2025,
            branches=(
                Branch(kind="optimal", label="Hold deflation later, to just before the upstroke",
                       detect=either(did(DEFLATE_LATER), spoke("early deflation", "deflate later", "deflating early")),
                       consequence="The augmentation plateau lasts the whole of diastole; the assisted end-diastolic pressure stays "
                                   "below the unassisted one, so nothing is lost on the unloading side.",
                       teaching="Deflation should be the last thing that happens in diastole, not the first."),
                Branch(kind="suboptimal", label="Raise the augmentation volume",
                       detect=did(FIDDLED), unless_optimal=True,
                       consequence="A taller peak that still ends early: the area under the diastolic curve, which is what perfuses the "
                                   "coronary circulation, stays small.",
                       teaching=""),
                Branch(kind="harmful", label="Deflate earlier still",
                       detect=did(DEFLATE_EARLIER),
                       consequence="Augmentation is cut shorter again, and the aortic pressure can fall low enough in late diastole to "
                                   "pull flow back out of the coronary circulation.",
                       teaching="Early deflation loses diastolic perfusion time and can produce retrograde coronary and carotid flow."),
            ),
            key_points=TWO_HALVES + (
                "Presystolic unloading survives early deflation, because the balloon is already empty when systole begins. What is lost "
                "is the diastolic half: perfusion time, and with it the area under the augmented curve.",
                "That is why the assisted end-diastolic pressure still sits below the unassisted one here. It is not evidence that the "
                "timing is right.",
            ),
        ),
    ),
    anchors=(
        ("Area, not height",
         "Coronary perfusion depends on diastolic pressure integrated over diastolic time. A tall, brief peak and a modest, sustained "
         "plateau are not equivalent.", ""),
    ),
)

# ==================================================================== 4. early inflation
EARLY_INFLATION = CaseBlueprint(
    scenario_id="iabp_early_inflation_systolic_load",
    nodes=(
        DecisionNode(
            key="early_inflation_timing",
            title="Inflation before the valve has closed",
            objective="Recognise early inflation from the waveform landmark and name its cost to the ejecting ventricle",
            question="The balloon starts to inflate before the dicrotic notch. What is that doing to the beat that is still ejecting, "
                     "and what do you change?",
            window_s=900.0,
            domain="Device & Circuit Management",
            weight=2.0,
            source=TMCS_2025,
            branches=(
                Branch(kind="optimal", label="Inflate later, onto the notch",
                       detect=either(did(INFLATE_LATER), spoke("early inflation", "inflate later", "before the notch", "dicrotic")),
                       consequence="Inflation moves back to aortic valve closure: the ejecting beat is no longer loaded, and the "
                                   "augmented peak and the unloading of the following beat are both preserved.",
                       teaching="Inflation before valve closure adds load to a ventricle that is still ejecting."),
                Branch(kind="suboptimal", label="Reduce the augmentation volume to soften the peak",
                       detect=did(FIDDLED), unless_optimal=True,
                       consequence="A smaller balloon inflated at the wrong moment still closes the valve early, and now augments less.",
                       teaching=""),
                Branch(kind="harmful", label="Inflate earlier still",
                       detect=did(INFLATE_EARLIER),
                       consequence="The aortic valve is forced shut earlier in systole: stroke volume falls, end-diastolic pressure and "
                                   "wedge pressure rise, and the regurgitant load on the ventricle grows.",
                       teaching="Premature valve closure is the mechanism to name: it loads the ejecting beat and raises left "
                                "ventricular end-diastolic pressure."),
            ),
            key_points=(
                "The decisive finding is the waveform landmark: inflation beginning before the dicrotic notch, that is, before the "
                "aortic valve has closed. Do not diagnose early inflation from the assisted systolic number alone.",
                "Early inflation loads the beat that is still ejecting, while the presystolic unloading of the *next* beat can stay "
                "intact, because the balloon still deflates at the right moment. The two halves are separate.",
                "A note from this simulator rather than from the textbook: in the engine, forcing the aortic valve shut early reduces "
                "that beat's ejection, so the assisted systolic pressure comes out *lower*, not higher. Both can be seen clinically, "
                "depending on how much of systole is left when the balloon fills; the landmark, not the number, makes the diagnosis.",
            ),
        ),
    ),
    anchors=(
        ("Find the notch first",
         "Every timing discussion starts by finding aortic valve closure on the trace. Inflation is judged against that point, not "
         "against the height of the peak.", TMCS_2025),
    ),
)

# ==================================================================== 5. working, but not enough
NOT_ENOUGH = CaseBlueprint(
    scenario_id="iabp_working_but_not_enough",
    nodes=(
        DecisionNode(
            key="device_versus_patient",
            title="The balloon is working and the patient is not being perfused",
            objective="Separate device function, ventricular response and adequacy of systemic perfusion",
            question="Timing is correct and the balloon is doing what it should, and he is still in shock with a rising lactate, a "
                     "falling mixed venous saturation and almost no urine. What does that tell you, and what do you do?",
            window_s=900.0,
            domain="Device & Circuit Management",
            weight=2.0,
            source=f"{ACC_CS_2025}; {TMCS_2025}",
            branches=(
                Branch(kind="optimal", label="Treat it as insufficient support: add inotropy or greater mechanical support",
                       detect=either(did(INOTROPE), did(ESCALATED), spoke("not enough", "more support", "escalat")),
                       consequence="Forward flow improves: the cardiac index and mixed venous saturation rise, the lactate turns, and "
                                   "urine returns. The console readings barely change, because the console was never the problem.",
                       teaching="A correctly working balloon pump adds roughly half a litre a minute. When the deficit is larger than "
                                "that, the answer is more support, not better counterpulsation."),
                Branch(kind="suboptimal", label="Keep adjusting the console",
                       detect=did(FIDDLED), unless_optimal=True,
                       consequence="Timing and augmentation were already right, so nothing moves while the lactate keeps climbing.",
                       teaching=""),
                Branch(kind="harmful", label="Raise the vasopressor to raise the pressure",
                       detect=did(PRESSOR_CHASE),
                       consequence="The mean pressure improves and the cardiac index falls further: afterload on a ventricle with "
                                   "nothing in reserve.",
                       teaching="Mean pressure is the product of flow and resistance. Raising resistance can raise the number while "
                                "the perfusion it is meant to represent gets worse."),
            ),
            key_points=(
                "Three separate questions: is the device working, is the ventricle responding, and is the patient being perfused? Here "
                "the answers are yes, hardly, and no.",
                "The evidence of inadequate perfusion is in the lactate, the mixed venous saturation, the urine output and the cardiac "
                "index, not in the arterial pressure.",
                "Recognising the gap early is what makes escalation timely rather than a rescue.",
            ),
        ),
    ),
    anchors=(
        ("Device function is not ventricular response is not systemic perfusion",
         "Each has its own evidence: the console for the device, the pressure-volume relationship and filling pressures for the "
         "ventricle, lactate / mixed venous saturation / urine output for perfusion.", ACC_CS_2025),
    ),
)

# ==================================================================== 6. vasoplegia
VASOPLEGIA = CaseBlueprint(
    scenario_id="iabp_augmentation_falls_vasoplegia",
    nodes=(
        DecisionNode(
            key="vasoplegic_augmentation",
            title="Augmentation falls because the vasculature changed",
            objective="Read the augmented peak as a product of the vascular environment as well as of the balloon",
            question="The augmented peak has fallen, the timing landmarks have not moved, the extremities are warm, the resistance has "
                     "halved and the cardiac index has risen. What is happening, and what do you treat?",
            window_s=900.0,
            domain="Hemodynamic Recognition",
            weight=2.0,
            source=f"{SCAI_2022}; {ACC_CS_2025}",
            branches=(
                Branch(kind="optimal", label="Treat the vasodilatation and look for its cause",
                       detect=either(did(infusion_at_least("vasopressin", 0.02)), did(infusion_raised("norepinephrine")),
                                     did(is_cmd("bedside_care", action="fever_control")), did(is_cmd("order_lab_panel")),
                                     spoke("vasoplegi", "septic", "distributive", "infect")),
                       consequence="As tone returns the diastolic pressure the balloon has to work with returns with it, and the "
                                   "augmented peak climbs back without anyone touching the console.",
                       teaching="The balloon displaces volume into an arterial tree. How much pressure that generates depends on the "
                                "tree: in vasoplegia there is less diastolic pressure to augment."),
                Branch(kind="suboptimal", label="Raise the augmentation volume or change the timing",
                       detect=either(did(FIDDLED), did(INFLATE_EARLIER), did(INFLATE_LATER), did(DEFLATE_EARLIER), did(DEFLATE_LATER)),
                       unless_optimal=True,
                       consequence="Nothing improves: the landmarks were already right and the balloon is already full.",
                       teaching="A correctly timed balloon in a vasodilated circulation is not a malfunctioning balloon."),
                Branch(kind="harmful", label="Take the balloon out because it is 'not working'",
                       detect=did(is_cmd("remove_device", device="iabp")),
                       consequence="The unloading she was still getting is lost on top of the vasodilatation, and the mean pressure "
                                   "falls further.",
                       teaching=""),
            ),
            key_points=(
                "The numbers that belong together: a resistance of about 600 with a rising cardiac index, warm peripheries and fever. "
                "That is distributive physiology, superimposed on infarct shock.",
                "Presystolic unloading is preserved here, which is the clue that the balloon itself is behaving: the assisted "
                "end-diastolic pressure is still clearly below the unassisted one.",
                "Augmented peak barely above her own systolic pressure is the expected consequence of a low diastolic pressure, not "
                "evidence of balloon failure.",
            ),
        ),
    ),
    anchors=(
        ("Shock can have two mechanisms at once",
         "New vasodilatation in a patient already in cardiogenic shock changes both the haemodynamics and the way every device on the "
         "patient performs.", SCAI_2022),
    ),
)

# ==================================================================== 7. atrial fibrillation
AF_VARIABLE = CaseBlueprint(
    scenario_id="iabp_variable_augmentation_af",
    nodes=(
        DecisionNode(
            key="variable_augmentation",
            title="Beat-to-beat variation in augmentation",
            objective="Explain variable augmentation from variable filling and stroke volume rather than from variable balloon performance",
            question="The augmented peak varies between the high 70s and the high 110s from beat to beat in atrial fibrillation at 130. "
                     "Is the balloon failing, and what would you treat?",
            window_s=900.0,
            domain="Hemodynamic Recognition",
            weight=2.0,
            source=TMCS_2025,
            branches=(
                Branch(kind="optimal", label="Name the rhythm as the source and treat rate and rhythm",
                       detect=either(did(infusion_at_least("esmolol", 10.0)), spoke("fibrillation", "irregular", "stroke volume",
                                                                                    "filling", "rate control")),
                       consequence="As the rate comes down and the R-R intervals even out, the beat-to-beat scatter in the augmented "
                                   "peak narrows. The console was never inconsistent.",
                       teaching="Each beat's augmentation depends on that beat's diastolic filling time and stroke volume. Irregular "
                                "filling gives irregular augmentation."),
                Branch(kind="suboptimal", label="Chase the variation on the console",
                       detect=either(did(FIDDLED), did(INFLATE_EARLIER), did(INFLATE_LATER), did(DEFLATE_EARLIER), did(DEFLATE_LATER)),
                       unless_optimal=True,
                       consequence="Timing set for one R-R interval is wrong for the next; the scatter persists.",
                       teaching="Trigger behaviour and timing cannot be tuned beat by beat in a fast irregular rhythm."),
                Branch(kind="harmful", label="Treat the rate with a large fluid bolus",
                       detect=did(VOLUME), unless_optimal=True,
                       consequence="Filling pressures rise without improving the rhythm or the scatter.",
                       teaching=""),
            ),
            key_points=(
                "Variable augmentation in atrial fibrillation is variable physiology, not a variable balloon.",
                "Average the beats before drawing conclusions about timing: a single short-interval beat tells you nothing about the "
                "landmarks.",
                "In a fast irregular rhythm, rate and rhythm are themselves haemodynamic therapy.",
            ),
        ),
    ),
    anchors=(
        ("One beat is not the trend",
         "In an irregular rhythm, read counterpulsation across several beats; judge the landmarks on beats with comparable filling.", ""),
    ),
)

# ==================================================================== 8. the right ventricle starves the balloon
RV_STARVES = CaseBlueprint(
    scenario_id="iabp_augmentation_falls_rv_failure",
    nodes=(
        DecisionNode(
            key="rv_starves_the_balloon",
            title="Augmentation falls because the balloon has nothing to displace",
            objective="Read a rising central venous pressure with a falling wedge pressure as right ventricular transport failure",
            question="Augmentation has collapsed with unchanged timing and preserved unloading, the central venous pressure has risen "
                     "and the wedge pressure has fallen. Where is the problem, and what do you treat?",
            opens="The right ventricle gives way",
            window_s=900.0,
            domain="Hemodynamic Recognition",
            weight=2.0,
            source=f"{TMCS_2025}; {ACC_CS_2025}",
            branches=(
                Branch(kind="optimal", label="Treat the right ventricle: contractility, afterload, and a right-sided device if needed",
                       detect=either(did(INOTROPE), did(RIGHT_SUPPORT), did(infusion_at_least("inhaled_nitric_oxide", 5.0)),
                                     spoke("right vent", "right heart", "interdepend")),
                       consequence="As right-sided transport returns, the central venous pressure falls, the wedge pressure and the "
                                   "cardiac index rise, and the augmented peak comes back up with them.",
                       teaching="Diastolic augmentation is preload-dependent: it needs blood to have crossed the lungs and reached the "
                                "left heart and the aorta."),
                Branch(kind="suboptimal", label="Work on the balloon",
                       detect=either(did(FIDDLED), did(INFLATE_EARLIER), did(INFLATE_LATER), did(DEFLATE_EARLIER), did(DEFLATE_LATER)),
                       unless_optimal=True,
                       consequence="Nothing changes: the landmarks were right and the deflation half is still working.",
                       teaching=""),
                Branch(kind="harmful", label="Load the congested right ventricle with volume",
                       detect=did(VOLUME), unless_optimal=True,
                       consequence="The central venous pressure climbs further, the septum shifts left, left ventricular filling falls "
                                   "again and the augmented peak drops further still.",
                       teaching="A failing, dilated right ventricle on the steep part of its filling curve does not reward volume."),
            ),
            key_points=TWO_HALVES + (
                "Preserved deflation and unloading with collapsed augmentation localises the problem outside the balloon.",
                "The two filling pressures read together are the diagnosis: a high central venous pressure with a low wedge pressure "
                "means the right ventricle is not transporting blood to the left heart.",
                "Poor augmentation does not mean poor balloon function. It can equally mean there is little stroke volume and little "
                "diastolic pressure for the balloon to work with.",
            ),
        ),
    ),
    anchors=(
        ("Preload-dependence of counterpulsation",
         "The balloon amplifies what the circulation gives it. When the right heart stops delivering, the amplifier has nothing to "
         "amplify.", TMCS_2025),
    ),
)

# ==================================================================== 9-10. the fluid question
FLUID_QUESTION = CaseBlueprint(
    scenario_id="iabp_rv_failure_fluid_question",
    nodes=(
        DecisionNode(
            key="read_the_two_pressures",
            title="A falling wedge pressure in a deteriorating patient",
            objective="Use the relation between the central venous and wedge pressures rather than either number alone",
            question="The mean pressure, the augmented peak and the cardiac index are all falling, the central venous pressure is "
                     "rising and the wedge pressure is falling, and the resistance has not changed. What is the mechanism?",
            opens="Right-sided transport fails",
            window_s=600.0,
            domain="Hemodynamic Recognition",
            weight=2.0,
            source=f"{TMCS_2025}; {ACC_CS_2025}",
            branches=(
                Branch(kind="optimal", label="Name right ventricular transport failure and look at the right heart",
                       detect=either(diagnosed("tte", "tee"), spoke("right vent", "right heart", "interdepend", "septum")),
                       consequence="Echo shows a dilated, hypokinetic right ventricle, a septum flattened towards the left ventricle in "
                                   "diastole, a small left ventricular cavity and a plethoric inferior vena cava.",
                       teaching="A low wedge pressure in a deteriorating patient is not reassurance; read it against the central venous "
                                "pressure."),
                Branch(kind="suboptimal", label="Treat the low wedge pressure as hypovolaemia and watch",
                       detect=did(FIDDLED), unless_optimal=True,
                       consequence="The deterioration continues while the console is reviewed.",
                       teaching=""),
                Branch(kind="harmful", label="Give a litre of fluid",
                       detect=did(VOLUME),
                       consequence="Central venous pressure rises further, the cardiac index falls, the wedge pressure stays low and "
                                   "urine output almost stops. The volume ends up in a right ventricle that cannot move it.",
                       teaching="Ventricular interdependence: a dilated right ventricle inside a stiff pericardium pushes the septum "
                                "leftward and reduces left ventricular filling. More volume makes that worse, not better."),
            ),
            key_points=(
                "Neither pressure means much alone. Together, a rising central venous pressure with a falling wedge pressure says the "
                "blood is sitting on the right side of the circulation.",
                "The honest answer to 'should we give him a litre?' is no, and the reason is the relation between the two pressures, "
                "confirmed by the echo.",
                "Priorities for the failing right ventricle: optimise, do not flood, the preload; support contractility; reduce "
                "pulmonary vascular resistance; and consider right-sided mechanical support if those fail.",
            ),
        ),
        DecisionNode(
            key="treat_the_right_ventricle",
            title="What the echo changes",
            objective="Prioritise right ventricular preload, contractility and afterload once the mechanism is confirmed",
            question="The echo confirms a dilated, hypokinetic right ventricle with a leftward septal shift. What is the first "
                     "therapeutic priority?",
            opens="Echo at the bedside",
            window_s=600.0,
            domain="Device & Circuit Management",
            weight=1.5,
            source=TMCS_2025,
            branches=(
                Branch(kind="optimal", label="Reduce right-sided congestion, support right ventricular contractility, reduce its afterload",
                       detect=either(did(INOTROPE), did(infusion_at_least("inhaled_nitric_oxide", 5.0)), did(RIGHT_SUPPORT),
                                     did(is_cmd("administer_diuretic"))),
                       consequence="Central venous pressure falls, the wedge pressure and the cardiac index rise, the augmented peak "
                                   "recovers and the urine returns.",
                       teaching="Decongestion, inotropy and pulmonary vasodilatation, in that order of reversibility."),
                Branch(kind="harmful", label="More volume after the echo",
                       detect=did(VOLUME),
                       consequence="The same harm, now with the mechanism on the screen.",
                       teaching=""),
            ),
            key_points=(
                "The leftward septal shift is the visual form of the number: the right ventricle is stealing left ventricular filling.",
                "Mechanical right-sided support is the answer when preload, contractility and afterload have all been addressed and the "
                "transport problem persists.",
            ),
        ),
    ),
    anchors=(
        ("Ventricular interdependence",
         "The two ventricles share a septum and a pericardium. Right ventricular distension is transmitted to the left ventricle as "
         "external pressure, so volume loading a failing right ventricle can reduce left-sided output.", TMCS_2025),
        ("Answering the fluid question out loud",
         "Teams follow the person who explains the mechanism. Say why the litre is the wrong move, not only that it is.", ""),
    ),
)

# ==================================================================== 11-15. the support ceiling
SUPPORT_CEILING = CaseBlueprint(
    scenario_id="iabp_support_ceiling_escalation",
    nodes=(
        DecisionNode(
            key="support_ceiling",
            title="Perfect counterpulsation against a support ceiling",
            objective="Recognise the support ceiling of counterpulsation in profound pump failure",
            question="The timing is excellent, the augmentation is unchanged, and the lactate, mixed venous saturation and urine output "
                     "are all deteriorating with an ejection fraction of 10-15%. What is the problem?",
            window_s=900.0,
            domain="Device & Circuit Management",
            weight=2.0,
            source=f"{ACC_CS_2025}; {ACS_2025}; {TMCS_2025}",
            branches=(
                Branch(kind="optimal", label="Trial inotropy with defined endpoints, and prepare to escalate support",
                       detect=either(did(INOTROPE), spoke("ceiling", "not enough", "escalat", "contractil")),
                       consequence="If the ventricle has any reserve, the cardiac index and mixed venous saturation rise and the lactate "
                                   "turns within the hour; if it has none, that is the evidence for greater mechanical support.",
                       teaching="Escalate on physiological response: cardiac index, mixed venous saturation, lactate, urine output and "
                                "the wedge pressure trend, not on the appearance of the console."),
                Branch(kind="suboptimal", label="Keep optimising the balloon",
                       detect=either(did(FIDDLED), did(INFLATE_EARLIER), did(INFLATE_LATER), did(DEFLATE_EARLIER), did(DEFLATE_LATER)),
                       unless_optimal=True,
                       consequence="Nothing improves; the ceiling is in the amount of support, not in its quality.",
                       teaching=""),
                Branch(kind="harmful", label="Raise the vasopressor to raise the mean pressure",
                       detect=did(PRESSOR_CHASE),
                       consequence="Mean pressure rises, cardiac index falls, the wedge pressure rises and the patient gets colder: a "
                                   "better number and worse perfusion.",
                       teaching="Mean pressure is approximately cardiac output times systemic vascular resistance. In a ventricle with "
                                "no contractile reserve, added afterload is paid for in flow."),
            ),
            key_points=(
                "Counterpulsation adds roughly half a litre a minute. With a cardiac index of 1.5 and a wedge pressure in the mid 20s, "
                "the deficit is several times that: this is a support-ceiling problem.",
                "The decision to escalate rests on the response to a defined trial, not on how the waveform looks.",
                "Compare assisted with unassisted pressures within one haemodynamic state. An assisted systolic of 88 after an inotrope "
                "is not worse than 72 before it; the comparison that matters is 88 against the unassisted 101 on the same beats.",
            ),
        ),
        DecisionNode(
            key="late_deflation_returns",
            title="A new deterioration with the timing drifting late",
            objective="Re-read the timing before escalating when a stable patient deteriorates",
            question="He deteriorates again: the augmented peak has fallen, the assisted end-diastolic pressure is now no lower than "
                     "the unassisted one and the assisted systolic pressure is higher. What comes first?",
            opens="The timing drifts late",
            window_s=600.0,
            domain="Device & Circuit Management",
            weight=2.0,
            source=TMCS_2025,
            branches=(
                Branch(kind="optimal", label="Correct the deflation timing first",
                       detect=either(did(DEFLATE_EARLIER), spoke("late deflation", "deflate earlier", "timing")),
                       consequence="Unloading returns, the assisted systolic pressure falls below the unassisted one, and the "
                                   "deterioration that the timing caused reverses.",
                       teaching="A new deterioration with a new timing error is the timing error until proved otherwise."),
                Branch(kind="suboptimal", label="Escalate support without checking the timing",
                       detect=either(did(ESCALATED), did(INOTROPE)), unless_optimal=True,
                       consequence="The added support may carry him, but an iatrogenic, reversible cause has been left running.",
                       teaching=""),
                Branch(kind="harmful", label="Add vasopressor",
                       detect=did(PRESSOR_CHASE),
                       consequence="More afterload on a ventricle that is now also fighting a balloon which has not emptied.",
                       teaching=""),
            ),
            key_points=(
                "Fix what you have before adding what you do not: a reversible timing error is cheaper than a new device.",
                "The signature is the same as on day one: no gap between the unassisted and assisted end-diastolic pressures, and an "
                "assisted systolic pressure above the unassisted one.",
            ),
        ),
    ),
    anchors=(
        ("Escalate on response, not on appearance",
         "Define the endpoints before the trial: cardiac index, mixed venous saturation, lactate, urine output, wedge pressure. Review "
         "them at a stated time.", ACC_CS_2025),
        ("Compare within one state",
         "Assisted and unassisted pressures are only comparable on adjacent beats in the same haemodynamic state. Across an "
         "intervention, every number has moved.", ""),
    ),
)

# ==================================================================== 16-17. acute mitral regurgitation
ACUTE_MR = CaseBlueprint(
    scenario_id="iabp_acute_mitral_regurgitation",
    nodes=(
        DecisionNode(
            key="why_it_helps_the_valve",
            title="Why counterpulsation helps acute mitral regurgitation",
            objective="Explain how presystolic afterload reduction shifts stroke volume from the regurgitant path to the aortic path",
            question="The balloon improved the mean pressure, the cardiac index, the wedge pressure and the mixed venous saturation. "
                     "The nurse asks why it helps the valve. What is the mechanism, and what keeps it working?",
            window_s=900.0,
            domain="Hemodynamic Recognition",
            weight=2.0,
            source=f"{TMCS_2025}; {ACC_CS_2025}",
            branches=(
                Branch(kind="optimal", label="Name the competition between the two outflow paths and keep the valve plan moving",
                       detect=either(spoke("regurgitant", "forward flow", "afterload", "v wave"), diagnosed("tte", "tee")),
                       consequence="Explaining the mechanism makes the timing a therapeutic target rather than a cosmetic one, and "
                                   "keeps the team's attention on the definitive repair.",
                       teaching="In systole the ventricle can eject into the aorta or back into the left atrium. Lowering the "
                                "pre-ejection aortic pressure moves the balance towards the aorta: forward stroke volume rises, "
                                "regurgitant volume falls, the V waves shrink and the wedge pressure falls."),
                Branch(kind="suboptimal", label="Attribute the improvement to coronary augmentation alone",
                       detect=did(FIDDLED), unless_optimal=True,
                       consequence="The diastolic half is real, but it is not what moved the wedge pressure and the forward flow here.",
                       teaching=""),
                Branch(kind="harmful", label="Wean the balloon before the valve is addressed",
                       detect=either(did(is_cmd("remove_device", device="iabp")), did(is_cmd("set_iabp", pumping=False))),
                       consequence="Afterload returns, the regurgitant fraction rises again, the V waves and the wedge pressure climb "
                                   "and the forward flow falls.",
                       teaching="Counterpulsation is a bridge here, not a treatment: the valve still needs repair."),
            ),
            key_points=(
                "The gain is on the systolic side: presystolic afterload reduction, not diastolic augmentation, is what shifts stroke "
                "volume from the regurgitant path to the aortic path.",
                "The evidence of that shift is a falling wedge pressure with smaller V waves, a rising cardiac index and a rising mixed "
                "venous saturation, all at the same balloon settings.",
            ),
        ),
        DecisionNode(
            key="mistimed_in_mr",
            title="Late deflation in a regurgitant ventricle",
            objective="Recognise that mistimed deflation can increase regurgitant flow rather than reduce it",
            question="The augmentation still looks beautiful, the assisted systolic pressure is now above the unassisted one, the wedge "
                     "pressure has risen with larger V waves and the saturation has fallen. What is happening?",
            opens="Deflation drifts late",
            window_s=600.0,
            domain="Device & Circuit Management",
            weight=2.0,
            source=TMCS_2025,
            branches=(
                Branch(kind="optimal", label="Correct the deflation timing",
                       detect=either(did(DEFLATE_EARLIER), spoke("late deflation", "deflate earlier", "timing")),
                       consequence="Presystolic unloading returns, the competition swings back towards the aorta, the V waves and the "
                                   "wedge pressure fall and the saturation recovers.",
                       teaching="In mitral regurgitation the systolic half of counterpulsation is the therapeutic half. Losing it does "
                                "not merely remove a benefit; it adds harm."),
                Branch(kind="suboptimal", label="Treat the pulmonary oedema and leave the timing",
                       detect=either(did(is_cmd("administer_diuretic")), did(is_cmd("set_ventilator"))), unless_optimal=True,
                       consequence="Symptomatic relief while the cause of the rise keeps working.",
                       teaching=""),
                Branch(kind="harmful", label="Read the handsome augmented peak as proof the balloon is helping",
                       detect=did(FIDDLED), unless_optimal=True,
                       consequence="The augmented peak stays handsome while the regurgitant fraction, the wedge pressure and the "
                                   "oedema all increase.",
                       teaching=""),
            ),
            key_points=(
                "Beautiful augmentation with an assisted systolic pressure above the unassisted one is harmful systolic loading, and in "
                "acute mitral regurgitation it worsens the regurgitation itself.",
                "Rising wedge pressure with larger V waves and a falling saturation is the regurgitant fraction increasing, not simply "
                "fluid overload.",
            ),
        ),
    ),
    anchors=(
        ("Two paths out of the ventricle",
         "Forward and regurgitant flow compete during systole, and the balance is set by the pressures each path presents. "
         "Counterpulsation acts on one of those pressures.", TMCS_2025),
        ("Bridge, not destination",
         "Acute severe ischaemic mitral regurgitation in shock needs a definitive valve plan. The device buys the time to get there.", ""),
    ),
)

# ==================================================================== 18. rupture
RUPTURE = CaseBlueprint(
    scenario_id="iabp_balloon_rupture",
    nodes=(
        DecisionNode(
            key="blood_in_the_gas_line",
            title="Blood in the shuttle-gas line",
            objective="Recognise blood in the gas line as balloon rupture and stop counterpulsation at once",
            question="The console has alarmed, augmentation has gone and there is blood tracking back along the shuttle-gas tubing. "
                     "What do you do?",
            opens="The balloon ruptures",
            window_s=600.0,
            domain="Safety & Complications Avoidance",
            weight=2.5,
            source=TMCS_2025,
            branches=(
                Branch(kind="optimal", label="Stop pumping and arrange urgent removal",
                       detect=either(did(STOP_PUMPING), spoke("ruptur", "perforat", "gas line", "entrap")),
                       consequence="Counterpulsation stops, the gas embolism risk ends and the balloon is removed before blood inside "
                                   "it clots and entraps the catheter.",
                       teaching="Blood in the gas line means the balloon membrane is breached. Two hazards follow: gas embolism "
                                "through the breach, and entrapment once blood inside the balloon clots."),
                Branch(kind="suboptimal", label="Stop pumping but leave the balloon and keep observing",
                       detect=did(is_cmd("set_iabp", pumping=False)), unless_optimal=True,
                       consequence="The embolism risk is controlled, but every hour the balloon stays in makes entrapment more likely.",
                       teaching="Stopping is the first move; removal is the plan, not an option."),
                Branch(kind="critical_error", label="Keep pumping while troubleshooting the console",
                       detect=did(any_of(raised("set_iabp", "augmentation_pct", by=5.0), is_cmd("set_iabp", pumping=True),
                                         is_cmd("set_iabp", trigger="pressure"), is_cmd("set_iabp", trigger="ecg"))),
                       consequence="More blood tracks into the line, the alarm continues, and each cycle drives gas across a breached "
                                   "membrane.",
                       teaching="Troubleshooting a console is not the response to a ruptured balloon."),
            ),
            key_points=(
                "Blood in the shuttle-gas line is balloon rupture until proved otherwise, whatever the console says.",
                "Stop counterpulsation first; the patient's support is replaced by drugs, volume or another device while the balloon "
                "comes out.",
                "Removal is urgent because clotted blood inside the balloon can prevent it from being withdrawn: that is entrapment, "
                "and it turns a bedside problem into a surgical one.",
            ),
        ),
    ),
    anchors=(
        ("Three balloon emergencies",
         "Rupture (blood in the gas line), gas loss (no augmentation, gas-loss alarm) and entrapment (a balloon that will not come "
         "out). The first two are recognised at the console; the third is prevented by acting on them.", TMCS_2025),
    ),
)

# ==================================================================== 19. distal migration
DISTAL_MIGRATION = CaseBlueprint(
    scenario_id="iabp_migration_distal_oliguria",
    nodes=(
        DecisionNode(
            key="distal_migration",
            title="New oliguria with unchanged pressures",
            objective="Recognise distal migration from new organ dysfunction with unchanged counterpulsation",
            question="Urine output has fallen and the creatinine is rising, while the mean pressure, the augmented peak and the timing "
                     "are all unchanged and there is no blood in the gas line. The depth marking at the skin has moved. What is this?",
            opens="The balloon slips down the aorta",
            window_s=900.0,
            domain="Safety & Complications Avoidance",
            weight=2.0,
            source=TMCS_2025,
            branches=(
                Branch(kind="optimal", label="Suspect distal migration, image the tip and have the catheter repositioned",
                       detect=either(did(REPOSITION), diagnosed("cxr"), spoke("migrat", "position", "too low", "renal arter")),
                       consequence="The film shows the tip below its intended position; once the catheter is back just distal to the "
                                   "left subclavian origin, the urine output recovers.",
                       teaching="The balloon tip belongs just distal to the origin of the left subclavian artery, which keeps the "
                                "balloon above the renal and visceral vessels."),
                Branch(kind="suboptimal", label="Treat the oliguria as hypoperfusion and adjust support",
                       detect=either(did(FIDDLED), did(VOLUME), did(infusion_raised("norepinephrine"))), unless_optimal=True,
                       consequence="The pressures were never the problem, so the urine does not come back and the obstruction stays.",
                       teaching="A positioning problem need not change the arterial pressure at all."),
                Branch(kind="harmful", label="Advance the catheter further",
                       detect=did(is_cmd("set_iabp", position="distal")),
                       consequence="The balloon sits further across the visceral segment and the renal perfusion falls further.",
                       teaching=""),
            ),
            key_points=(
                "Too high is a brain and left arm problem; too low is a kidney and gut problem. The symptom tells you the direction of "
                "the migration.",
                "Counterpulsation can look perfect while the balloon obstructs the renal arteries, because the console reports pressure, "
                "not position.",
                "A chest film settles it. Repositioning is a procedural act, not a console adjustment.",
            ),
        ),
    ),
    anchors=(
        ("Position is its own question",
         "Every unexplained new organ dysfunction on a balloon pump deserves the question 'where is the balloon?', answered with an "
         "image and the recorded insertion depth.", TMCS_2025),
    ),
)

# ==================================================================== 20. proximal migration
PROXIMAL_MIGRATION = CaseBlueprint(
    scenario_id="iabp_migration_proximal_left_arm",
    nodes=(
        DecisionNode(
            key="proximal_migration",
            title="A cold left hand and a falling augmented peak",
            objective="Separate balloon cycling, balloon position and effective augmentation",
            question="The console says it is cycling normally and the timing is unchanged, but the augmented peak has fallen, the left "
                     "radial pulse is diminished and the left hand is cool. Urine output is unchanged. What is this?",
            opens="The balloon rides up into the arch",
            window_s=900.0,
            domain="Safety & Complications Avoidance",
            weight=2.0,
            source=TMCS_2025,
            branches=(
                Branch(kind="optimal", label="Suspect proximal migration, image the tip and withdraw the catheter to the correct depth",
                       detect=either(did(REPOSITION), diagnosed("cxr"), spoke("subclavian", "migrat", "too high", "position")),
                       consequence="The film shows the tip at or above the left subclavian origin; once it is withdrawn, the left "
                                   "radial pulse and the augmented peak both return.",
                       teaching="A balloon in the arch obstructs the left subclavian artery and displaces volume where it cannot "
                                "augment the systemic circulation properly."),
                Branch(kind="suboptimal", label="Treat the falling augmentation as a timing or volume problem",
                       detect=either(did(FIDDLED), did(INFLATE_EARLIER), did(INFLATE_LATER), did(DEFLATE_EARLIER), did(DEFLATE_LATER)),
                       unless_optimal=True,
                       consequence="The landmarks were right and the balloon is full: nothing improves and the arm stays ischaemic.",
                       teaching="A console that reports normal cycling is reporting gas movement, not anatomy."),
                Branch(kind="harmful", label="Advance the catheter further into the arch",
                       detect=did(is_cmd("set_iabp", position="proximal")),
                       consequence="The subclavian obstruction worsens, and the tip approaches the vessels supplying the brain.",
                       teaching=""),
            ),
            key_points=(
                "Cycling is not positioning, and positioning is not effective augmentation. Three different claims, three different "
                "kinds of evidence.",
                "The left arm findings with preserved urine output point upward; new oliguria with a normal arm points downward.",
                "Above the left subclavian origin the next vessels are the ones that supply the brain, which is why proximal migration "
                "is not a problem to observe.",
            ),
        ),
    ),
    anchors=(
        ("Examine both arms",
         "Asymmetric radial pulses and a cool hand on a balloon pump are positional findings until an image says otherwise.", ""),
    ),
)

# ==================================================================== 21. the balloon is too small
UNDERSIZED = CaseBlueprint(
    scenario_id="iabp_undersized_balloon",
    nodes=(
        DecisionNode(
            key="inadequate_displacement",
            title="Correct position, correct timing, poor augmentation",
            objective="Read an augmented peak that fails to exceed the unassisted systolic pressure as inadequate volume displacement",
            question="Position is confirmed, the landmarks are correct, there is no blood in the gas line and augmentation is at 100%, "
                     "and the augmented peak barely exceeds his own systolic pressure. What is left?",
            window_s=900.0,
            domain="Device & Circuit Management",
            weight=2.0,
            source=TMCS_2025,
            branches=(
                Branch(kind="optimal", label="Name inadequate displacement volume and exchange the balloon for one sized to the patient",
                       detect=either(did(field_at_least("set_iabp", "balloon_volume_ml", 40.0)),
                                     spoke("displac", "too small", "undersiz", "balloon size", "larger balloon")),
                       consequence="With a balloon matched to the aorta, the augmented peak rises clearly above his own systolic "
                                   "pressure and the assisted end-diastolic pressure falls clearly below the unassisted one.",
                       teaching="The balloon is a volume displacer. What it achieves depends on its displacement volume relative to the "
                                "volume of the aorta it sits in: a 30 mL balloon in a large, compliant aorta displaces too small a "
                                "fraction to generate a useful diastolic peak."),
                Branch(kind="suboptimal", label="Keep adjusting timing and augmentation",
                       detect=either(did(FIDDLED), did(INFLATE_EARLIER), did(INFLATE_LATER), did(DEFLATE_EARLIER), did(DEFLATE_LATER)),
                       unless_optimal=True,
                       consequence="The console is already at 100% with correct landmarks; nothing further is available there.",
                       teaching="When every console variable is already optimal, the remaining variables are physical."),
                Branch(kind="harmful", label="Conclude the balloon is useless and remove it without replacing the support",
                       detect=did(is_cmd("remove_device", device="iabp")), unless_optimal=True,
                       consequence="The modest unloading he was getting is lost and nothing takes its place.",
                       teaching=""),
            ),
            key_points=(
                "Work through the list before concluding: position (imaged), timing (landmarks), rupture (gas line), gas loss (alarm), "
                "augmentation setting (per cent). Only then is size the answer.",
                "An augmented peak that does not exceed the patient's own systolic pressure, with everything else correct, is "
                "inadequate displacement for the size of that aorta.",
                "The remedy is a balloon sized to the patient, usually by height: a larger displacement volume, not a console change.",
                "This explanation was written for the simulator rather than taken from the tutoring series, which left this case "
                "without a worked answer. It is worth reviewing before the case is used for teaching.",
            ),
        ),
    ),
    anchors=(
        ("Sizing is part of the device check",
         "Balloon displacement volume is chosen for the patient, usually by height, and recorded. A transferred patient arrives with "
         "someone else's choice.", TMCS_2025),
        ("Author's note",
         "The answer key for this case was written for the simulator and has not been reviewed against the tutoring series, which "
         "ended before this case was discussed.", ""),
    ),
)

IABP_BLUEPRINTS: dict[str, CaseBlueprint] = {
    bp.scenario_id: bp
    for bp in (
        LATE_DEFLATION, LATE_INFLATION, EARLY_DEFLATION, EARLY_INFLATION, NOT_ENOUGH, VASOPLEGIA, AF_VARIABLE,
        RV_STARVES, FLUID_QUESTION, SUPPORT_CEILING, ACUTE_MR, RUPTURE, DISTAL_MIGRATION, PROXIMAL_MIGRATION, UNDERSIZED,
    )
}


def iabp_blueprints() -> dict[str, CaseBlueprint]:
    """The balloon pump teaching series, by scenario id."""
    return IABP_BLUEPRINTS


def items(RubricItem):  # noqa: ANN001, ANN201, N803 - the rubric dataclass, injected to avoid a cycle
    """One scored rubric item per decision node, keyed by scenario id."""
    return {
        sid: [
            RubricItem(node.key, node.title, f"{NODE_GUIDELINE} Source: {node.source}." if node.source else NODE_GUIDELINE,
                       node.owner, node.domain, evaluate(node), node.weight)
            for node in bp.nodes
        ]
        for sid, bp in IABP_BLUEPRINTS.items()
    }
