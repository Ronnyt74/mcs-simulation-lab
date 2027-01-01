"""The single-problem drills, written out as decision nodes.

Each of these cases turns on one decision - start renal replacement or keep diuresing, pace the heart
or chase it with drugs, widen the sweep gas or add an oxygenator - and this module states that
decision, its branches and its teaching in the same structure as the rest of the library.

These cases keep the rubric items they already had and are scored once; only the debrief section is
added. Device names stay generic (ACCME Standard 1/2).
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
    infusion_at_least,
    infusion_raised,
    is_cmd,
    raised,
    spoke,
)

KDIGO = "KDIGO acute kidney injury guideline and ADQI consensus on renal replacement timing"
PACING = "2018 ACC/AHA/HRS bradycardia guideline and post-cardiotomy temporary pacing practice"
VASOPLEGIA = "Post-cardiotomy vasoplegia: vasopressin-sparing catecholamine strategy and nitric-oxide pathway rescue"
ISHLT_2023 = "2023 ISHLT guidelines for mechanical circulatory support"
ELSO_VV = "ELSO guidance on venovenous ECMO: gas exchange, sweep gas and oxygen delivery"
ELSO_DO2 = "ELSO / shock physiology: a normal mean pressure does not mean adequate delivery; track flow x content, extraction and lactate"


def _node(key: str, title: str, objective: str, question: str, branches: tuple[Branch, ...],
          key_points: tuple[str, ...], source: str, opens: str | None = None,
          domain: str = "Device & Circuit Management") -> DecisionNode:
    return DecisionNode(key=key, title=title, objective=objective, question=question, branches=branches,
                        opens=opens, window_s=3600.0, key_points=key_points, source=source, domain=domain)


CRRT = _node(
    "drill_crrt", "Oliguric kidney injury and fluid overload on circuit support",
    "Decide when diuretics have failed and renal replacement is the treatment",
    "Oliguria, rising potassium and a positive balance on support. Do you keep diuresing or start renal replacement?",
    (Branch(kind="optimal", label="Start renal replacement and set a net removal rate the circulation tolerates",
            detect=either(did(is_cmd("start_crrt")), did(field_at_least("set_crrt", "net_uf_ml_h", 50))),
            consequence="Potassium and acidosis correct, the balance turns negative and the mean pressure and circuit flow hold as long as the "
                        "removal rate is matched to the filling pressures.",
            teaching="Life-threatening hyperkalaemia, acidosis or overload with oliguria that no longer answers diuretics is an indication to "
                     "start, and the effluent dose is 20-25 mL/kg/h, prescribed a little higher to allow for downtime."),
     Branch(kind="harmful", label="More diuretic into an unresponsive kidney",
            detect=did(any_of(is_cmd("administer_diuretic"), infusion_raised("furosemide"))),
            consequence="Urine output does not change, the potassium keeps climbing and the time lost shows up as a worse acidosis.",
            teaching="A kidney that has stopped answering a diuretic challenge will not answer a larger one.",
            unless_optimal=True)),
    ("Answer key: the decision is about the indication, not the number. Potassium, pH, oliguria and the balance decide, and the removal rate is "
     "then titrated against mean pressure, central venous pressure and circuit flow.",
     "Running the filter in line with the circuit is convenient but the access and return pressures must be set for a positive-pressure limb; "
     "never connect to a limb that can entrain air."),
    KDIGO)

PACING_NODE = _node(
    "drill_pacing", "Complete heart block on epicardial wires",
    "Pace a post-surgical heart block with synchrony, and troubleshoot capture and sensing rather than the rate dial",
    "Complete block with an escape in the thirties after cardiac surgery, epicardial wires in place. What do you do?",
    (Branch(kind="optimal", label="Pace dual-chamber with an output well above threshold, and correct sensing problems at the wire",
            detect=either(did(any_of(is_cmd("connect_pacemaker", mode="DDD"), is_cmd("set_pacemaker", mode="DDD"))),
                          did(raised("set_pacemaker", "v_output_ma", by=2)),
                          did(raised("set_pacemaker", "v_sensitivity_mv", by=1))),
            consequence="Capture returns with atrioventricular synchrony: the mean pressure and the output rise more than rate alone would give, "
                        "and the pauses from oversensing stop once the sensitivity number is raised or the connector is fixed.",
            teaching="Dual-chamber pacing preserves the atrial contribution, which matters most in exactly these patients. Set the output two to "
                     "three times the capture threshold and recheck it, because epicardial thresholds rise over days."),
     Branch(kind="harmful", label="Chase the rate with drugs and leave the output where it is",
            detect=did(any_of(infusion_raised("epinephrine"), infusion_raised("dopamine"), infusion_at_least("dobutamine", 5))),
            consequence="The escape rate barely moves while the myocardium gets the oxygen cost of catecholamines, and a rising capture "
                        "threshold is left undiagnosed.",
            teaching="Where there are wires, pacing is the treatment and the drug is the bridge, not the other way round.",
            unless_optimal=True)),
    ("Answer key: pauses without spikes are oversensing - raise the millivolt number or pace asynchronously and check the connector; spikes that "
     "ignore native beats are undersensing; spikes without a QRS are loss of capture and need more output or a backup wire.",),
    PACING, domain="Hemodynamic Recognition")

VASOPLEGIA_NODE = _node(
    "drill_vasoplegia", "Warm shock after a long bypass run",
    "Recognise vasoplegia and treat the pathway rather than escalating one catecholamine",
    "Low resistance, adequate flow, escalating norepinephrine, quiet drains and a stable film. What is this, and what do you give?",
    (Branch(kind="optimal", label="Broaden the vasoconstrictor strategy and rescue the nitric-oxide pathway",
            detect=did(any_of(infusion_at_least("vasopressin", 0.01), infusion_raised("methylene_blue"),
                              is_cmd("administer_dose", drug="methylene_blue"), is_cmd("administer_dose", drug="hydroxocobalamin"))),
            consequence="Resistance and mean pressure come up and the catecholamine requirement falls; the dye also drops the pulse oximeter "
                        "reading and turns the urine, with a normal blood gas saturation beside it.",
            teaching="In vasoplegia the alpha receptor response is blunted while the vasopressin pathway is spared, and blocking the nitric "
                     "oxide / cyclic GMP pathway restores the grip of the catecholamine that is already running."),
     Branch(kind="harmful", label="Keep climbing the norepinephrine, or fill the patient",
            detect=did(any_of(infusion_at_least("norepinephrine", 0.5), field_at_least("administer_bolus", "ml", 1000))),
            consequence="Pressure barely answers, the filling pressures rise without the pressure following, and the lactate and the arrhythmia "
                        "burden rise with the dose.",
            teaching="A dose that is not working is evidence about the receptor, not a reason for more of it.",
            unless_optimal=True)),
    ("Answer key: warm shock with good device flow and a resistance under about 600 dyn is vasoplegia once bleeding, tamponade and sepsis have "
     "been excluded, and it is a pathway problem rather than a volume problem.",
     "Expect and name the artefacts: a low pulse oximeter reading with a normal gas, blue-green urine after the dye, and a blood-leak alarm on "
     "the filter after hydroxocobalamin."),
    VASOPLEGIA)

RP_POSITION = _node(
    "drill_rp_position", "A right-sided pump that has moved",
    "Read a sudden fall in right-sided support as a position problem and confirm it before changing the settings",
    "The right-sided pump's flow and signal have changed abruptly. Is this the pump, the patient or the position?",
    (Branch(kind="optimal", label="Image it and reposition - placement signal, echo or fluoroscopy first",
            detect=either(did(is_cmd("set_impella", device="impella_rp", position="correct")),
                          did(is_cmd("order_cxr")), diagnosed("tee", "cxr")),
            consequence="With the outlet back across the pulmonary valve the flow and the placement signal recover at once.",
            teaching="An outlet that has migrated back across the valve recirculates blood within the right heart: the console reads a flow that "
                     "is not reaching the lungs."),
     Branch(kind="harmful", label="Raise the performance level instead",
            detect=did(raised("set_impella", "p_level", by=1)),
            consequence="A malpositioned pump moves more blood in a circle, with more haemolysis and no more delivery.",
            unless_optimal=True)),
    ("Answer key: on any microaxial pump the first question is where the device is. The placement signal and the motor current change shape "
     "before the flow number does.",),
    ISHLT_2023)

SWEEP = _node(
    "drill_sweep", "A carbon dioxide of sixty on venovenous support",
    "Separate the gas that clears carbon dioxide from the flow that carries oxygen",
    "The carbon dioxide is 60 and the saturation is 91 on full flow. Which knob, and which one is a distraction?",
    (Branch(kind="optimal", label="Widen the sweep gas",
            detect=did(raised("set_ecmo", "sweep_lpm", by=0.5)),
            consequence="The carbon dioxide falls within minutes and the saturation is unchanged, because the two are governed by different "
                        "things.",
            teaching="Carbon dioxide clearance is proportional to sweep gas flow across an intact membrane; oxygenation depends on the ratio of "
                     "circuit flow to native cardiac output."),
     Branch(kind="harmful", label="Add a second oxygenator for the saturation",
            detect=did(any_of(is_cmd("ecmo_circuit_action", action="add_parallel_oxygenator"),
                              is_cmd("ecmo_circuit_action", action="exchange_oxygenator"))),
            consequence="Each membrane then carries half the flow, the saturation does not improve, and the circuit has been opened for nothing.",
            teaching="A saturation of 91 on venovenous support with a normal post-membrane gas is the flow-to-output ratio, not the membrane.",
            unless_optimal=True)),
    ("Answer key: read the post-membrane gas before touching the circuit. A normal post-membrane oxygen tension with a high carbon dioxide is a "
     "sweep gas problem; a low post-membrane tension is a membrane problem.",),
    ELSO_VV)

OXYGEN_MATH = _node(
    "drill_oxygen_math", "Delivery, not saturation",
    "Work in oxygen content and delivery rather than saturation when the patient is hyperdynamic",
    "The saturation is unimpressive, the output is 9 to 10 L/min and the patient is septic. What do you actually measure, and what do you give?",
    (Branch(kind="optimal", label="Measure content and transfer, then raise delivery - haemoglobin, circuit flow, consumption",
            detect=either(did(any_of(is_cmd("order_lab_panel", panel="oxygen_transport"),
                                     is_cmd("order_lab_panel", panel="ecmo_circuit_gas"))),
                          did(is_cmd("transfuse_blood_product", product="prbc")),
                          did(raised("set_ecmo", "rpm", by=300)),
                          diagnosed("circuit")),
            consequence="The numbers separate: content is low because the haemoglobin is low, transfer across the membrane is near its rated "
                        "flow, and the extraction is high because consumption is high. Delivery rises when the content or the flow does.",
            teaching="Delivery is flow times content, and content is mostly haemoglobin times saturation. A hyperdynamic septic patient dilutes "
                     "the circuit's contribution, so the saturation falls while the membrane is working perfectly."),
     Branch(kind="harmful", label="Add a vasopressor to chase the saturation",
            detect=did(any_of(infusion_raised("norepinephrine"), infusion_raised("vasopressin"))),
            consequence="The pressure rises and the saturation does not, because nothing about the oxygen in the blood has changed.",
            unless_optimal=True)),
    ("Answer key: on venovenous support the arterial saturation is set by the ratio of circuit flow to native output; raising native output "
     "lowers the saturation without lowering delivery.",),
    ELSO_DO2, domain="Hemodynamic Recognition")

DAY_SIX = _node(
    "drill_inlet_position", "A pump that shifted, then a site that bleeds",
    "Separate inlet malposition from hypovolaemia, and treat a bleeding access site as a bleeding problem",
    "Suction alarms after the patient walked, then slow bleeding at the surgical site while heparin runs. What is each of those, and in what order?",
    (Branch(kind="optimal", label="Image the inlet and correct the position, and get the bleeding site treated surgically",
            detect=either(did(is_cmd("set_impella", position="correct")), did(is_cmd("set_impella", inlet_proximity=0.0)),
                          diagnosed("tee"), did(dropped("set_impella", "p_level", by=1)),
                          did(any_of(is_cmd("transfuse_blood_product"), dropped("set_infusion", "rate", by=2)))),
            consequence="With the inlet off the wall the alarms stop and the flow steadies; the site is controlled surgically while the "
                        "anticoagulation is reviewed rather than simply stopped.",
            teaching="A flat arterial line on full support is expected and is not the problem here. The suction came from a device that moved, "
                     "and the bleeding is a surgical problem with an anticoagulation component."),
     Branch(kind="harmful", label="Fluid for the suction alarm",
            detect=did(field_at_least("administer_bolus", "ml", 500)),
            consequence="Filling was never the issue: the alarms continue while the patient is loaded.",
            unless_optimal=True)),
    ("Answer key: on a long-dwelling pump, position is the first question after any movement, and an echo answers it faster than a fluid "
     "challenge does.",),
    ISHLT_2023)

PERSISTENT_SHOCK = _node(
    "drill_flow_is_not_delivery", "Good circuit flow and persistent shock",
    "Recognise that flow without content is not delivery, and resist adding flow to a diluted circulation",
    "The circuit is running well, the mean pressure is acceptable, and the lactate will not clear with a haemoglobin of 7. What is missing?",
    (Branch(kind="optimal", label="Restore the oxygen content - transfuse - and look at the lungs and the ventricle",
            detect=either(did(is_cmd("transfuse_blood_product")), did(any_of(raised("set_ventilator", "peep", by=2),
                                                                            raised("set_ecmo", "fio2", by=0.1))),
                          diagnosed("abg", "circuit", "tee")),
            consequence="Delivery rises with the content and the lactate starts to clear; the oedema is treated at the ventricle rather than with "
                        "more circuit flow.",
            teaching="Delivery is flow times content. At a haemoglobin of 7 a third of the content has gone, and no amount of extra flow "
                     "replaces it."),
     Branch(kind="harmful", label="More circuit flow",
            detect=did(raised("set_ecmo", "rpm", by=300)),
            consequence="Afterload rises on a ventricle that is already struggling: the wedge climbs, frothy secretions appear and the delivery "
                        "hardly changes.",
            unless_optimal=True)),
    ("Answer key: when the mean pressure and the flow look adequate and the lactate does not move, work through content (haemoglobin, "
     "saturation), consumption and distribution before touching the pump speed.",),
    ELSO_DO2, domain="Hemodynamic Recognition")

WEANING_NODES = (
    _node("drill_wean_read_the_trial", "Reading a flow-reduction trial",
          "Judge both ventricles on a weaning trial rather than the one that recovered",
          "The left ventricle looks recovered. At lower circuit flow the central venous pressure climbs and the patient becomes tachycardic. What does the trial say?",
          (Branch(kind="optimal", label="Call the trial failed, restore flow and name the right ventricle",
                  detect=either(did(raised("set_ecmo", "rpm", by=200)), spoke("right ventricle", "rv is", "rv failure", "papi", "not ready")),
                  consequence="Filling pressures and the rhythm settle as soon as the flow is back, which is itself the answer to the question "
                              "the trial asked.",
                  teaching="A wean tests the whole heart. Left-sided numbers alone cannot pass it."),
           Branch(kind="critical_error", label="Decannulate on the left-sided numbers",
                  detect=did(any_of(is_cmd("remove_device", device="ecmo"), is_cmd("set_ecmo", clamped=True))),
                  consequence="Without the circuit the right ventricle congests immediately: central venous pressure climbs, output falls and "
                              "the patient is back in shock without the support that was holding it.",
                  teaching="Decannulation is the one step that cannot be undone quickly. It needs both ventricles to pass, on numbers taken at "
                           "low flow.",
                  unless_optimal=False)),
          ("Answer key: run the trial stepwise, read the central venous pressure, the pulmonary artery pulsatility index and the echo at each "
           "step, and give the heart its support back the moment the trial fails.",),
          ISHLT_2023),
    _node("drill_wean_rv_support", "A left ventricle that recovered and a right one that did not",
          "Offer dedicated right-sided support when only the right ventricle is holding the wean back",
          "Forty-eight hours on, the left ventricle is good, the right is still severely impaired and the resistance is low. What is the exit?",
          (Branch(kind="optimal", label="Dedicated right-sided support, and take the arterial cannula out",
                  detect=either(did(any_of(is_cmd("insert_temporary_vad", config="RVAD"), is_cmd("insert_impella", model="RP"))),
                                did(field_at_least("set_ecmo", "rpm", 3000))),
                  consequence="The right ventricle is decompressed, the congestion clears and the circulation no longer needs arterial "
                              "cannulation or its afterload.",
                  teaching="Support the ventricle that is failing. Keeping a patient on full circuit support for a right-sided problem carries "
                           "the arterial cannula's afterload and its risks for no reason."),),
          ("Answer key: isolated right ventricular failure with an acceptable pulmonary resistance and a recovered left ventricle is the clearest "
           "indication there is for dedicated right-sided support.",),
          ISHLT_2023, opens="48 h"),
)


CASES: dict[str, tuple[DecisionNode, ...]] = {
    "preset_crrt_aki_overload": (CRRT,),
    "preset_pacing_post_cardiotomy": (PACING_NODE,),
    "postcardiotomy_vasoplegia": (VASOPLEGIA_NODE,),
    "preset_rv_failure_impella_rp": (RP_POSITION,),
    "preset_vv_hypercapnia_sweep": (SWEEP,),
    "vv_ecmo_oxygen_content_transfer_delivery": (OXYGEN_MATH,),
    "surgical_microaxial_day_six": (DAY_SIX,),
    "va_ecmo_postcardiotomy_persistent_shock": (PERSISTENT_SHOCK,),
    "va_ecmo_weaning_rv_failure": WEANING_NODES,
}

_NOTE = ("This drill turns on one decision. It is written out here in the same structure as the rest of the library - the branch taken, the "
         "branches not taken and what they produce - and is scored once, in the checklist above.")


def drill_blueprints() -> dict[str, CaseBlueprint]:
    out: dict[str, CaseBlueprint] = {}
    for scenario_id, nodes in CASES.items():
        anchors = tuple((n.title, n.key_points[0], n.source) for n in nodes if n.key_points)
        out[scenario_id] = CaseBlueprint(scenario_id=scenario_id, nodes=nodes, anchors=anchors, note=_NOTE)
    return out
