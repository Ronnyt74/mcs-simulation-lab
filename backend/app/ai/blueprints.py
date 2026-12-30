"""Cases authored as scenario blueprints: decision nodes, named branches and debriefing anchors.

Each entry here is the state machine a clinical scenario blueprint describes - every node is one
decision, every branch is one answer with the consequence the engine produces - plus the structured
debriefing anchors for the facilitated discussion. :mod:`app.ai.decision_nodes` grades them from the
session log and :func:`items` registers one scored rubric item per node, so a node counts in the
drill's score and its answer key is printed either way.

Device names stay generic in everything a learner reads (ACCME Standard 1/2): "percutaneous microaxial
pump", "VA-ECMO plus a microaxial pump", "temporary right-sided pump", never a trade name.

Node opening: a node whose ``opens`` names a scenario event only opens when that event fires, and only
events that change a physiological parameter reach the session log. Every ``opens`` prefix used here
belongs to an event with at least one parameter change (``tests/test_decision_nodes.py`` checks this).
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

ACS_2025 = "2025 ACC/AHA/ACEP/NAEMSP/SCAI acute coronary syndromes guideline"
TMCS_2025 = "2025 EACTS/STS/AATS guidelines on temporary mechanical circulatory support in adult cardiac surgery"
ELSO_VA = "ELSO interim guidelines for venoarterial ECMO in adult cardiac patients"
SCAI_2022 = "SCAI SHOCK stage classification, 2022 update"
ISHLT_2023 = "2023 ISHLT guidelines for mechanical circulatory support"
ACC_CS_2025 = "2025 ACC concise clinical guidance on cardiogenic shock"

# ------------------------------------------------------------------ shared detectors
LEFT_PUMP = any_of(is_cmd("insert_impella", model="CP"), is_cmd("insert_impella", model="5.5"))
VENT_LV = either(did(LEFT_PUMP), did(is_cmd("insert_lv_vent")))
RIGHT_PUMP = any_of(is_cmd("insert_impella", model="RP"), is_cmd("insert_temporary_vad", config="RVAD"))


# ==================================================================== case 1
# Refractory infarct shock: cannulate, then the ventricle that cannot open.
CANNULATION_NODES = (
    DecisionNode(
        key="node1_escalate",
        title="Escalation of mechanical support",
        objective="Stage the shock and choose an initial temporary support strategy from the haemodynamics, the lactate trend and the echo",
        question="He is deteriorating on two vasopressors and an inotrope with a lactate of 6.8 and almost no urine. What support goes in, and how is it cannulated?",
        opens=None,
        window_s=600.0,
        owner="physician",
        domain="Device & Circuit Management",
        weight=2.0,
        source=f"{ACS_2025}; {TMCS_2025}; {SCAI_2022}",
        branches=(
            Branch(
                kind="optimal",
                label="Peripheral VA-ECMO with an antegrade distal perfusion cannula",
                detect=did(is_cmd("initiate_ecmo", mode="VA", distal_perfusion=True)),
                consequence="Mean pressure comes up into the 80s, total flow 4.5-5 L/min, the lactate starts to clear and the cannulated "
                            "limb stays above 60% on NIRS. The case moves on to the post-cannulation shift.",
                teaching="Biventricular, lactate-escalating shock with a cardiac index of 1.6 needs 4-5 L/min of flow now, and the leg "
                         "needs an antegrade cannula at the time of cannulation, not after the NIRS falls.",
            ),
            Branch(
                kind="suboptimal",
                label="Balloon pump alone",
                detect=did(is_cmd("insert_iabp")),
                consequence="Diastolic augmentation widens the pulse pressure and the mean rises a few mmHg, but total flow gains only "
                            "about 0.5 L/min: the index stays at 1.6, the lactate climbs past 8 and the ectopy increases.",
                teaching="A balloon pump augments an ejecting ventricle; it cannot replace 3 L/min of missing output in profound "
                         "biventricular shock. In infarct shock a routine balloon pump has not improved survival.",
            ),
            Branch(
                kind="critical_error",
                label="Femoral arterial cannulation without a distal perfusion cannula",
                detect=did(is_cmd("initiate_ecmo", mode="VA", distal_perfusion=False)),
                consequence="The haemodynamics improve, and within a minute or two the cannulated-limb NIRS falls from the low 70s into "
                            "the 40s and the limb-ischaemia alarm sounds. Until an antegrade cannula goes in, the leg is the problem.",
                teaching="A 17 Fr arterial cannula fills the common femoral artery of a vasoconstricted, low-output patient. Place the "
                         "antegrade cannula with the arterial cannula and watch pulses, Doppler and NIRS from the start.",
            ),
            Branch(
                kind="harmful",
                label="More vasopressor instead of flow",
                detect=did(infusion_at_least("norepinephrine", 0.6)),
                consequence="The mean pressure rises and the cardiac index falls further: higher resistance against a ventricle with an "
                            "end-systolic elastance of about 0.15 mmHg/mL buys pressure and costs flow.",
                teaching="An escalating vasoactive requirement is an indication for support, not a treatment.",
                unless_optimal=True,
            ),
        ),
        key_points=(
            "Answer key: this is SCAI stage D, deteriorating on two vasopressors and an inotrope. The findings that decide it are the "
            "lactate of 6.8 rising from 4.1, the central venous saturation of 48%, the cardiac power output under 0.5 W and the urine "
            "output, not the mean pressure of 64.",
            "The phenotype is biventricular with a congested left side: wedge 29, CVP 16, functional mitral regurgitation, mildly dilated "
            "right ventricle. Support has to replace several litres per minute of output, which means a circuit, and the lungs are already "
            "wet, so oxygenation of the circuit blood matters.",
            "Whatever goes in, the cannulated leg is part of the decision: an antegrade distal perfusion cannula at the time of "
            "cannulation, with pulses, Doppler and NIRS followed from then on.",
        ),
    ),
    DecisionNode(
        key="node2_unload",
        title="Post-cannulation shift: the ventricle that cannot open",
        objective="Read the arterial pulsatility, the pulmonary artery catheter and the echo after cannulation to identify left ventricular distension and aortic valve closure",
        question="On full retrograde flow the pulse pressure has collapsed to about 4 mmHg, the wedge has risen past 40, the saturation is falling and there is pink froth in the tube. What is the mechanism, and what do you do?",
        opens="Node 2:",
        window_s=600.0,
        owner="physician",
        domain="Device & Circuit Management",
        weight=2.0,
        source=f"{ELSO_VA}; {TMCS_2025}",
        branches=(
            Branch(
                kind="optimal",
                label="Decompress the ventricle: a transvalvular microaxial pump or a surgical vent, with the circuit flow eased back",
                detect=VENT_LV,
                consequence="The wedge falls from the low 40s to the mid 30s and keeps drifting down, the arterial trace regains a pulse, "
                            "the froth settles and the airway pressure comes off. Lactate clearance continues.",
                teaching="Active unloading is the treatment for a distended, non-ejecting ventricle on retrograde flow. Easing the circuit "
                         "flow back and adding inodilator support help the valve open; they do not by themselves decompress the ventricle.",
            ),
            Branch(
                kind="optimal",
                label="Reduce the retrograde afterload while keeping the mean pressure above 65",
                detect=did(dropped("set_ecmo", "rpm", by=200)),
                consequence="Less retrograde pressure head: the aortic valve opens on more beats and the wedge comes down a little, at the "
                            "cost of total flow, so the mean pressure and the lactate have to be watched.",
                teaching="Afterload reduction and venting work together. Neither alone restores ejection in a ventricle with this little "
                         "contractility.",
            ),
            Branch(
                kind="harmful",
                label="Raise the pump speed to fix the pressure and the oxygenation",
                detect=did(raised("set_ecmo", "rpm", by=400)),
                consequence="Retrograde pressure rises further: the mean reaches 100, the pulse pressure goes to zero, the wedge climbs "
                            "towards 70, the ventricle dilates past 340 mL and the echo fills with spontaneous contrast.",
                teaching="On the pressure-volume loop the end-diastolic point moves up and to the right while the loop narrows to almost no "
                         "stroke work: the ventricle is doing isovolumic work against the circuit. This is the move the monitor invites.",
            ),
            Branch(
                kind="suboptimal",
                label="Diuretic and more PEEP without unloading",
                detect=either(did(any_of(is_cmd("administer_diuretic"), infusion_raised("furosemide"))),
                              did(field_at_least("set_ventilator", "peep", 14))),
                consequence="The oxygenation improves for a few minutes. The valve stays shut, the wedge stays above 35 and the congestion "
                            "returns, because the hydrostatic load on the lung is coming from the ventricle, not from the circulating volume.",
                teaching="Diuresis and PEEP treat the consequence. Until the ventricle is decompressed the ventricular end-diastolic "
                         "pressure keeps feeding the pulmonary capillaries.",
                unless_optimal=True,
            ),
            Branch(
                kind="harmful",
                label="Fluid bolus while the ventricle is distended",
                detect=did(any_of(is_cmd("administer_bolus"), field_at_least("give_volume", "ml", 250))),
                consequence="More preload into a ventricle that cannot eject: the wedge and the ventricular end-diastolic pressure rise "
                            "further and the pulmonary oedema worsens.",
                teaching="A narrow pulse pressure on a circuit is not hypovolaemia.",
            ),
        ),
        key_points=(
            "Answer key: a pulse pressure under 10-15 mmHg on VA-ECMO means the aortic valve is barely opening. With the wedge above 30, "
            "frothy secretions and a rising airway pressure, that is hydrostatic pulmonary oedema from a ventricle that cannot clear its "
            "own preload against retrograde flow, and the stagnant ventricle is a thrombosis risk.",
            "Three things to check at this moment: the arterial pulse pressure beat by beat, the wedge (or ventricular end-diastolic "
            "pressure), and the aortic valve on echo with the ventricle's size and whether there is spontaneous contrast.",
            "Unloading options are device neutral: a transvalvular microaxial pump, a surgical vent through the apex or the right superior "
            "pulmonary vein, atrial septostomy, or a balloon pump for modest afterload reduction. Titrate to adequate decompression with the "
            "valve opening, not to total silence of the ventricle.",
        ),
    ),
    DecisionNode(
        key="node3_harlequin",
        title="Differential hypoxaemia once the ventricle ejects again",
        objective="Select and titrate a venting strategy while managing differential hypoxaemia",
        question="The right radial saturation reads 86 while the foot reads 99, and the circuit's post-oxygenator blood is fully saturated. What is happening, and what do you change?",
        opens="Node 3:",
        window_s=600.0,
        owner="physician",
        domain="Hemodynamic Recognition",
        weight=1.5,
        source=f"{ELSO_VA}; {ISHLT_2023}",
        branches=(
            Branch(
                kind="optimal",
                label="Sample the right radial artery and treat the lungs, then consider adding a venous return limb",
                detect=either(
                    did(any_of(is_cmd("draw_abg", site="right_radial"), is_cmd("order_lab_panel", panel="abg_right_radial"))),
                    did(any_of(raised("set_ventilator", "fio2", by=0.05), raised("set_patient", "ventilator_fio2", by=0.05),
                               raised("set_ventilator", "peep", by=2), raised("set_patient", "peep", by=2))),
                    did(field_at_least("set_ecmo", "venous_return_fraction", 0.2)),
                ),
                consequence="The gas confirms the gradient between the right arm and the femoral circuit. Recruiting the lung lifts the "
                            "upper-body saturation; splitting part of the return to the venous side (a V-AV circuit) oxygenates the blood "
                            "the ventricle is ejecting.",
                teaching="The watershed sits in the arch. As native ejection returns, the coronaries and the brain are fed by blood that "
                         "passed through lungs doing almost no gas exchange.",
            ),
            Branch(
                kind="harmful",
                label="Turn the sweep gas up",
                detect=did(raised("set_ecmo", "sweep_lpm", by=1.0)),
                consequence="The circuit's carbon dioxide clearance rises and the arterial carbon dioxide falls; the right radial "
                            "saturation does not move, because the circuit blood never reaches the arch.",
                teaching="Sweep gas governs carbon dioxide, not the distribution of oxygenated blood.",
            ),
            Branch(
                kind="harmful",
                label="Trust the foot probe and leave it",
                detect=spoke("the foot is fine", "ninety eight", "98 is fine", "probe is wrong", "artefact", "artifact"),
                consequence="The lower-body probe reads 98-99% throughout: it is sampling circuit blood. Meanwhile the upper body, "
                            "including the heart and the brain, is being perfused at a saturation in the 80s.",
                teaching="On femoral VA-ECMO, monitor the right radial artery: the innominate territory is the last to be reached by "
                         "circuit blood and the first to be fed by the recovering ventricle.",
                unless_optimal=True,
            ),
        ),
        key_points=(
            "Answer key: this is differential hypoxaemia, the north-south or Harlequin problem. Poorly oxygenated blood ejected by the "
            "recovering ventricle supplies the aortic root and arch, while fully oxygenated circuit blood supplies the lower body.",
            "It appears exactly when the unloading worked: the restored ejection that you wanted is what carries the desaturated blood to "
            "the arch. Expect it and look for it after every successful unloading of a femorally cannulated patient.",
            "The moves are: right radial sampling and a right-hand probe, lung recruitment (FiO2, PEEP, treat the oedema), and "
            "reconfiguring the circuit - a venous return limb added to the arterial return, or moving the return to the upper body - if the "
            "gradient persists.",
        ),
    ),
)

CANNULATION_ANCHORS = (
    ("Pressure-volume loop mechanics",
     "Compare the loop recorded on full retrograde flow with the one after decompression. Peripheral retrograde flow raises the pressure "
     "the ventricle must overcome, so with a severely depressed end-systolic elastance the loop narrows and the end-diastolic point moves "
     "up and to the right: stroke work falls towards zero while filling pressure climbs.",
     "Pressure-volume relations of the assisted ventricle; ELSO VA-ECMO guidance"),
    ("Aortic valve opening as a vital sign",
     "A pulse pressure below 10-15 mmHg on VA-ECMO signals functional aortic valve closure. Treat it as a vital sign: it predicts stasis "
     "and thrombus in the aortic root and ventricle, and hydrostatic pulmonary oedema, before the chest film changes.",
     ELSO_VA),
    ("Right-sided monitoring discipline",
     "Once native ejection resumes, saturation and blood gases must come from the right radial artery, which sits in the innominate "
     "territory. A femoral or left-hand probe reads circuit blood and will look reassuring while the brain and the heart are hypoxaemic.",
     ELSO_VA),
    ("Device-neutral evidence framing",
     "Unloading options are compared by mechanism, not by brand: inodilator support, afterload reduction, a balloon pump, a transvalvular "
     "microaxial pump, a surgical apical or pulmonary venous vent, and atrial septostomy. In infarct-related shock a microaxial flow pump "
     "is reasonable in selected patients with severe or refractory shock (class 2a, level B-R), while routine balloon pump or VA-ECMO use "
     "has not improved survival in randomised trials (class 3, no benefit).",
     f"{ACS_2025}; {ACC_CS_2025}"),
)


# ==================================================================== case 2
# Fourteen hours after a durable pump: the right ventricle gives out, the septum shifts, the inflow sucks.
DIURETIC_ONLY = any_of(is_cmd("administer_diuretic"), infusion_raised("furosemide"), is_cmd("start_crrt"))
PULM_VASODILATOR = any_of(infusion_raised("inhaled_nitric_oxide"), infusion_at_least("inhaled_nitric_oxide", 5.0))

RVF_NODES = (
    DecisionNode(
        key="node1_read_the_alarm",
        title="Reading a low-flow alarm with suction events",
        objective="Distinguish congested right ventricular failure from true hypovolaemia and from tamponade, using the controller parameters, the filling pressures and the echo",
        question="Flow has fallen from 4.8 to 2.5 L/min with repeated suction alarms, the central venous pressure is 20 and the nurse is holding a litre of crystalloid. What is happening, and what goes in first?",
        opens=None,
        window_s=420.0,
        owner="physician",
        domain="Hemodynamic Recognition",
        weight=2.0,
        source=f"{ISHLT_2023}; {TMCS_2025}",
        branches=(
            Branch(
                kind="optimal",
                label="Call it congested underdelivery and look before filling: echo, filling pressures, drains",
                detect=either(
                    diagnosed("tee", "hemodynamics", "circuit"),
                    did(any_of(is_cmd("order_lab_panel", panel="cardiac_output_study"), is_cmd("order_cxr"))),
                    spoke("right ventricular failure", "right ventricle is failing", "septum", "septal shift",
                          "congested", "papi", "pulsatility index is low", "not hypovolaemic", "not hypovolemic", "tamponade"),
                ),
                consequence="The echo shows a slit-like left ventricle, the septum bowed to the left, a dilated hypokinetic right "
                            "ventricle with severe tricuspid regurgitation and no pericardial collection. The central venous pressure of "
                            "20 with a wedge of 6 and a pulmonary artery pulsatility index of 0.2 names the problem: the right ventricle "
                            "is not delivering preload to the pump, and it is congested, not empty.",
                teaching="A suction alarm says the inflow cannula cannot get blood. It does not say where the blood is. A high central "
                         "venous pressure with a low wedge and a low pulmonary artery pulsatility index is a right ventricle that cannot "
                         "move volume forward, and the chest drains and the pericardium have to be cleared before that diagnosis is final.",
            ),
            Branch(
                kind="harmful",
                label="A litre of crystalloid to fill the ventricle",
                detect=did(field_at_least("administer_bolus", "ml", 500)),
                consequence="Central venous pressure climbs from 20 to about 31 and the wedge only to about 11; pump flow buys half a "
                            "litre a minute and stays below the alarm limit, the tricuspid jet worsens, urine falls to about three "
                            "millilitres an hour and the lactate rises. The septum is pushed further to the left, so the suction events "
                            "continue.",
                teaching="In this engine, as at the bedside, volume into a distended right ventricle raises its pressure far more than its "
                         "output, and through the shared septum that pressure is subtracted from left ventricular filling. The fluid buys "
                         "congestion, kidney injury and a harder operation later.",
            ),
            Branch(
                kind="critical_error",
                label="Turn the pump speed up to clear the low-flow alarm",
                detect=did(raised("set_heartmate3", "speed_rpm", by=200)),
                consequence="Flow does not rise. The ventricle collapses further onto the inflow cannula, the suction and low-flow alarms "
                            "continue, the ectopy worsens and the lactate climbs through 7.",
                teaching="Speed can only move blood that reaches the inflow. Raising it against an underfilled ventricle buys suction, "
                         "ventricular arrhythmia and more septal shift - the one move that makes every other move harder.",
            ),
        ),
        key_points=(
            "Answer key: this is acute right ventricular failure with septal shift and inflow suction, not hypovolaemia and not tamponade. "
            "The triad is a high central venous pressure, a low wedge and a low pulmonary artery pulsatility index, with a small left "
            "ventricle and a septum bowed to the left on echo.",
            "Tamponade has to be excluded in the first minutes - 14 hours after a sternotomy with drains in - by the echo, the drain output "
            "and the pattern of the filling pressures, because the first move differs completely.",
            "Pulsatility-index events and suction alarms are a statement about inflow, not about volume status. Read them with the filling "
            "pressures and the echo before anything is given.",
        ),
    ),
    DecisionNode(
        key="node2_unload_the_rv",
        title="Unloading the right ventricle and repositioning the septum",
        objective="Use the echo (septal position, chamber sizes, tricuspid regurgitation) to titrate pump speed and to optimise right ventricular afterload and contractility",
        question="The diagnosis is congested right ventricular failure with septal shift. What is the management package, in what order?",
        opens=None,
        window_s=900.0,
        owner="physician",
        domain="Device & Circuit Management",
        weight=2.0,
        source=f"{ISHLT_2023}; {TMCS_2025}; {ACC_CS_2025}",
        branches=(
            Branch(
                kind="optimal",
                label="Step the speed down under echo, lower right ventricular afterload and support its contractility",
                detect=either(
                    did(dropped("set_heartmate3", "speed_rpm", by=100)),
                    did(PULM_VASODILATOR),
                    did(infusion_raised("milrinone")),
                ),
                consequence="As the speed comes down in 100-200 rpm steps the septum returns towards the midline, the suction events and "
                            "the ectopy stop, and flow rises from 2.5 to about 3.9 L/min with a mean pressure in the mid 70s and urine "
                            "returning. Inhaled vasodilator and inodilator support lower pulmonary vascular resistance; lowering PEEP "
                            "recruits a little more right ventricular output.",
                teaching="Lower speed is counter-intuitive while a low-flow alarm is sounding, but a septum back at the midline restores "
                         "left ventricular geometry and lets the pump fill. Afterload (inhaled pulmonary vasodilator, PEEP, acidosis, "
                         "hypoxaemia, hypercapnia) and contractility (inodilator) are the other two levers, with a mean pressure of 65-75 "
                         "to perfuse the right coronary artery.",
            ),
            Branch(
                kind="suboptimal",
                label="Diuresis or ultrafiltration alone",
                detect=did(DIURETIC_ONLY),
                consequence="Decongestion is a reasonable part of the package and the central venous pressure falls slowly, but with the "
                            "speed left where it is the septum stays shifted, the inflow keeps sucking and the flow stays below target "
                            "while the hour runs out.",
                teaching="Removing volume treats the congestion, not the geometry. Without a speed change, pulmonary vasodilatation and "
                         "inotropic support, the pump keeps asking an underfilled ventricle for flow it cannot give.",
                unless_optimal=True,
            ),
            Branch(
                kind="harmful",
                label="More vasoconstrictor to hold the mean pressure up",
                detect=did(any_of(infusion_raised("norepinephrine"), infusion_raised("vasopressin"), infusion_raised("epinephrine"))),
                consequence="The mean pressure rises, but so does pulmonary vascular resistance and so does right ventricular afterload: "
                            "the pulmonary artery pulse stays tiny, the flow does not recover and the lactate keeps climbing.",
                teaching="A mean pressure of 65-75 mmHg is the target because the right coronary artery is perfused in both systole and "
                         "diastole. Pushing past it with vasoconstrictor alone loads the ventricle that is failing.",
                unless_optimal=True,
            ),
        ),
        key_points=(
            "Answer key: step the speed down in 100-200 rpm increments with the echo on the septum, add an inhaled pulmonary vasodilator, "
            "support contractility with an inodilator, hold the mean pressure at 65-75 mmHg and take the PEEP down as far as oxygenation "
            "allows while correcting hypoxaemia, hypercapnia and acidosis.",
            "The echo end point is explicit: the septum at the midline, the left ventricle no longer slit-like and the inflow cannula clear "
            "of the septum, with the suction events gone.",
            "Every change is one variable at a time, re-imaged, because speed, afterload and contractility all move the same septum.",
        ),
    ),
    DecisionNode(
        key="node3_right_sided_support",
        title="Timing of temporary right-sided support",
        objective="Recognise the thresholds for refractory right ventricular failure and escalate to temporary right-sided support in time",
        question="Two hours of optimised medical management and the numbers have not moved: central venous pressure 20, a tiny pulmonary artery pulse, flow 2.5 L/min, lactate 7.2, one millilitre of urine an hour and transaminases tripling. Now what?",
        opens="Node 3:",
        window_s=600.0,
        owner="physician",
        domain="Device & Circuit Management",
        weight=2.0,
        source=f"{ISHLT_2023}; {TMCS_2025}",
        not_reached_status="pass",
        branches=(
            Branch(
                kind="optimal",
                label="Temporary right-sided mechanical support now",
                detect=did(RIGHT_PUMP),
                consequence="With the right ventricle decompressed the central venous pressure falls to about 14, the pump fills and flow "
                            "rises to about 5.5 L/min, urine returns within the hour and the lactate falls steadily.",
                teaching="Refractory right ventricular failure after a durable implant is a device problem, not a drug problem. Support "
                         "placed before the kidneys and the liver fail is a short bridge to recovery; placed after, it is a salvage "
                         "operation with a much worse outcome.",
            ),
            Branch(
                kind="harmful",
                label="Wait and watch on escalating vasoactive support",
                detect=either(
                    did(any_of(infusion_at_least("norepinephrine", 0.3), infusion_at_least("epinephrine", 0.15))),
                    spoke("give it more time", "watch and wait", "wait and see", "hold off", "another hour"),
                ),
                consequence="The numbers do not move. The lactate goes through 7, the urine stops, the potassium rises and the ectopy "
                            "becomes sustained: the right ventricle is being asked to recover on pressors that load it further.",
                teaching="There is no dose of catecholamine that unloads a right ventricle. Each hour of refractory low output costs renal "
                         "and hepatic function and converts an elective cannulation into a rescue.",
                unless_optimal=True,
            ),
        ),
        key_points=(
            "Answer key: escalate to temporary right-sided support. The thresholds here are a cardiac index below 2.0 with a central venous "
            "pressure above 18, a pulmonary artery pulsatility index below 1.0, a rising lactate and failing kidneys and liver despite "
            "optimised speed, afterload and inotropy.",
            "The options are compared by mechanism: a percutaneous right-sided microaxial pump (right atrium to pulmonary artery), a "
            "temporary centrifugal right ventricular assist device with or without an oxygenator, or central support, chosen by the need "
            "for gas exchange and the expected duration.",
            "A team that fixed the problem at the previous node never reaches this decision, and is not marked down for it.",
        ),
    ),
)

RVF_ANCHORS = (
    ("The preload-dependent trap",
     "A durable continuous-flow pump cannot generate its own preload: every litre it delivers has to be handed to it by the right "
     "ventricle, through the lungs. Flow is therefore a right-sided measurement as much as a left-sided one, and a low-flow alarm with a "
     "high central venous pressure is a right ventricle that has stopped delivering, not a patient who needs filling.",
     ISHLT_2023),
    ("Suction and pulsatility-index events are not proof of hypovolaemia",
     "A suction event says the inflow cannula cannot get blood out of the cavity. Hypovolaemia, right ventricular failure, tamponade, "
     "arrhythmia and an inflow sitting against the septum all produce it. The filling pressures, the pulmonary artery pulsatility index "
     "and the echo separate them, and the first move differs completely between them.",
     ISHLT_2023),
    ("Interventricular dependence",
     "The ventricles share a septum inside one pericardium. A right ventricle under high pressure bows the septum to the left, so the left "
     "ventricle needs a higher filling pressure for the same volume and holds less blood at any given pressure. Volume loading the failing "
     "right ventricle therefore steals left-sided preload: on the engine's pressure-volume loops the left loop narrows and shifts left "
     "while the right end-diastolic pressure climbs.",
     "Ventricular interdependence; pressure-volume relations of the assisted ventricle"),
    ("Early versus delayed right-sided support",
     "The decision is about timing, not about the device. Support placed while the lactate is clearing and the kidneys still work is a "
     "short bridge; the same support placed after two more hours of pressors is salvage. Options are framed by mechanism - percutaneous "
     "right atrium to pulmonary artery pump, temporary centrifugal device with or without an oxygenator, central support - not by brand "
     "(ACCME Standard 1 and 2).",
     f"{ISHLT_2023}; {TMCS_2025}"),
)


# ==================================================================== registry
BLUEPRINTS: dict[str, CaseBlueprint] = {
    "va_ecmo_cannulation_lv_distension": CaseBlueprint(
        scenario_id="va_ecmo_cannulation_lv_distension",
        nodes=CANNULATION_NODES,
        anchors=CANNULATION_ANCHORS,
        note="Each node is scored in the critical action checklist. The branches the team did not take are printed with the consequence "
             "the engine would have produced, so the whole state machine is in the report either way.",
    ),
    "lvad_acute_rv_failure_suction": CaseBlueprint(
        scenario_id="lvad_acute_rv_failure_suction",
        nodes=RVF_NODES,
        anchors=RVF_ANCHORS,
        note="Each node is scored in the critical action checklist. The branches the team did not take are printed with the consequence "
             "the engine would have produced, so the whole state machine is in the report either way.",
    ),
}


def items(RubricItem):  # noqa: ANN001, ANN201, N803 - the rubric dataclass, injected to avoid a cycle
    """One scored rubric item per decision node, keyed by scenario id."""
    out: dict[str, list] = {}
    for sid, bp in BLUEPRINTS.items():
        out[sid] = [
            RubricItem(node.key, node.title, f"{NODE_GUIDELINE} Source: {node.source}." if node.source else NODE_GUIDELINE,
                       node.owner, node.domain, evaluate(node), node.weight)
            for node in bp.nodes
        ]
    return out
