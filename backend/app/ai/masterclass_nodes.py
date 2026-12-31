"""The staged device-selection masterclass, written out as decision nodes, stage by stage.

Each masterclass case is a sequence of scenes: the first device choice, what that choice does to the
circulation, and the re-decision when the patient changes. The staged answer key in
:mod:`app.ai.masterclass` already judges all of it; this module expresses the same decisions as
:class:`~app.ai.decision_nodes.DecisionNode` objects, one per stage, so these cases show the same
decision path as the rest of the library: the branch taken, the branches not taken, and why.

Nothing is scored twice. These cases keep their staged rubric item; only the debrief section is added.
Device names stay generic (ACCME Standard 1/2).
"""

from __future__ import annotations

from app.ai.decision_nodes import (
    Branch,
    CaseBlueprint,
    DecisionNode,
    any_of,
    did,
    dropped,
    either,
    field_at_least,
    field_at_most,
    infusion_at_least,
    is_cmd,
    never,
    raised,
    spoke,
)

MASTERCLASS = ("Advanced device-selection masterclass: choose the device for the physiology, then re-ask the question every time the "
               "physiology changes.")
ISHLT_2023 = "2023 ISHLT guidelines for mechanical circulatory support"
TMCS_2025 = "2025 EACTS/STS/AATS guidelines on temporary mechanical circulatory support in adult cardiac surgery"

LEFT_PUMP = any_of(is_cmd("insert_impella", model="CP"), is_cmd("insert_impella", model="5.5"), is_cmd("insert_impella"))
RIGHT_PUMP = any_of(is_cmd("insert_impella", model="RP"), is_cmd("insert_temporary_vad", config="RVAD"))
VA_ECMO = is_cmd("initiate_ecmo", mode="VA")
SURGICAL_LVAD = is_cmd("insert_temporary_vad", config="LVAD")
VENT = is_cmd("insert_lv_vent")
UNLOAD_LEFT = any_of(LEFT_PUMP, VENT, SURGICAL_LVAD)


def _node(key: str, title: str, objective: str, question: str, branches: tuple[Branch, ...],
          key_points: tuple[str, ...], opens: str | None, source: str = MASTERCLASS) -> DecisionNode:
    return DecisionNode(key=key, title=title, objective=objective, question=question, branches=branches,
                        opens=opens, window_s=900.0, key_points=key_points, source=source)


# ------------------------------------------------------------------ post-infarct septal rupture
VSD_NODES = (
    _node("vsd_first_device", "The first device for a septal rupture",
          "Read a left-to-right shunt correctly and choose support that carries biventricular shock",
          "Biventricular shock with a large left-to-right shunt and a lactate near 7. What goes in, and what does the pulmonary artery saturation actually mean?",
          (Branch(kind="optimal", label="VA-ECMO, with the shunt read from the right atrial saturation",
                  detect=either(did(VA_ECMO), did(is_cmd("order_lab_panel", panel="oximetry_run")),
                                spoke("step up", "step-up", "ra sat", "qp/qs", "right atrial sat")),
                  consequence="Flow and pressure are restored across both ventricles while the defect is still open, and the oximetry run shows "
                              "the step-up that quantifies the shunt.",
                  teaching="The pulmonary artery saturation is right atrial blood plus oxygenated blood crossing the defect, so it overstates "
                           "mixed venous. Use the right atrial saturation; Qp/Qs = (SaO2 - SvO2) / (SpvO2 - SpaO2)."),
           Branch(kind="suboptimal", label="A balloon pump alone",
                  detect=did(is_cmd("insert_iabp")),
                  consequence="Afterload falls a little and so does the shunt, but the flow it adds cannot carry biventricular shock at this lactate.",
                  teaching="Afterload reduction does shrink a left-to-right shunt; it is the right idea with far too little flow behind it.",
                  unless_optimal=True)),
          ("Answer key: a large post-infarct shunt means half the right-sided flow never reaches the body. Support has to carry both ventricles "
           "while the defect waits for surgical or transcatheter closure, and the exit strategy is named out loud at the start.",),
          opens=None),
    _node("vsd_unload_on_ecmo", "The ventricle on retrograde flow, with a hole in the septum",
          "Recognise that retrograde flow raises the shunt as well as the wedge, and unload accordingly",
          "On VA-ECMO the mean pressure is better, the wedge is rising and the shunt is bigger. What now?",
          (Branch(kind="optimal", label="Add left ventricular unloading",
                  detect=did(UNLOAD_LEFT),
                  consequence="Left ventricular pressure falls, so the wedge falls and the left-to-right shunt shrinks with it.",
                  teaching="The shunt is driven by the pressure difference across the defect. Anything that lowers left ventricular pressure "
                           "lowers the shunt; anything that raises it, including circuit flow, raises the shunt."),
           Branch(kind="harmful", label="More circuit flow for the pressure",
                  detect=did(raised("set_ecmo", "rpm", by=300)),
                  consequence="Left ventricular afterload rises with the mean pressure: the wedge, the oedema and the left-to-right shunt all "
                              "increase together.",
                  teaching="On a shunt lesion, retrograde flow is working against you twice over.",
                  unless_optimal=True)),
          ("Answer key: unload the left ventricle on the circuit and watch three numbers move together - the wedge, the valve opening and the "
           "step-up across the defect.",),
          opens="Stage 2"),
    _node("vsd_rebalance", "Too much unloading reverses the shunt",
          "Re-balance the two pumps when the shunt reverses and the right radial desaturates",
          "The left ventricle is now small, the wedge is low, the right radial is desaturating and the femoral gas is normal. What changed?",
          (Branch(kind="optimal", label="Turn the left-sided pump down, or the circuit flow up, and re-balance",
                  detect=either(did(field_at_most("set_impella", "p_level", 7)), did(field_at_least("set_ecmo", "rpm", 3400))),
                  consequence="Left ventricular pressure comes back above right ventricular pressure, the shunt returns to left-to-right and the "
                              "upper-body saturation recovers.",
                  teaching="A ventricle emptied below right-sided pressure reverses its shunt: right-sided blood then reaches the aortic root and "
                           "desaturates the right arm while the femoral and post-membrane gases look normal."),
           Branch(kind="harmful", label="Leave the pump at full speed",
                  detect=did(field_at_least("set_impella", "p_level", 8)),
                  consequence="The right-to-left shunt and the upper-body desaturation persist.",
                  unless_optimal=True)),
          ("Answer key: with two pumps on one circulation and a hole between the ventricles, the question is no longer how much support but how "
           "the two are balanced against each other.",),
          opens="Stage 3"),
)

# ------------------------------------------------------------------ papillary muscle rupture
MR_NODES = (
    _node("mr_first_device", "The first device for acute severe mitral regurgitation",
          "Choose support that reduces the regurgitant fraction rather than raising it",
          "A flail leaflet, a giant V wave and a forward output under 3 L/min. What goes in first?",
          (Branch(kind="optimal", label="Unload the left ventricle first",
                  detect=did(any_of(LEFT_PUMP, SURGICAL_LVAD)),
                  consequence="Left ventricular pressure falls, so less of each stroke goes backwards: the regurgitant volume and the V wave fall "
                              "and forward flow rises.",
                  teaching="The regurgitant fraction follows the pressure the ventricle has to generate. Unloading it is both the haemodynamic "
                           "fix and the bridge to the valve operation."),
           Branch(kind="suboptimal", label="A balloon pump",
                  detect=did(is_cmd("insert_iabp")),
                  consequence="Afterload and regurgitation fall a little; not enough for this degree of shock.",
                  unless_optimal=True),
           Branch(kind="harmful", label="Inotropes into a hyperdynamic ventricle",
                  detect=did(any_of(infusion_at_least("dobutamine", 2.5), infusion_at_least("epinephrine", 0.02))),
                  consequence="More contractility mostly drives more blood backwards into the left atrium.",
                  unless_optimal=True)),
          ("Answer key: forward stroke volume is total stroke volume minus the regurgitant volume, so the ventricle can look hyperdynamic while "
           "the patient is in shock. Unload, and have a low threshold for VA-ECMO with unloading if gas exchange is failing too.",),
          opens=None),
    _node("mr_unload_on_ecmo", "Regurgitation on retrograde flow",
          "Recognise that circuit afterload increases the regurgitant fraction, and unload",
          "On VA-ECMO the mean pressure is up, and so are the wedge, the V wave and the oedema. What now?",
          (Branch(kind="optimal", label="Actively unload the left heart - a transvalvular pump or left atrial drainage",
                  detect=did(any_of(LEFT_PUMP, VENT, SURGICAL_LVAD)),
                  consequence="The wedge and the V wave fall and the oedema clears; left atrial drainage decompresses the atrium directly, a "
                              "transvalvular pump lowers ventricular pressure and the regurgitation with it.",
                  teaching="Both routes are defensible here: the atrial pump carries more flow and attacks the V wave directly, the transvalvular "
                           "pump is quicker to place."),
           Branch(kind="harmful", label="Leave it on circuit flow alone",
                  detect=did(raised("set_ecmo", "rpm", by=300)),
                  consequence="Regurgitant fraction, wedge and V wave rise further.",
                  unless_optimal=True)),
          ("Answer key: on a regurgitant valve, retrograde circuit flow raises the backward path as much as the forward one.",),
          opens="Stage 2"),
    _node("mr_after_the_valve", "Afterload mismatch after valve replacement",
          "Anticipate afterload mismatch when the low-pressure leak is closed",
          "After the valve is replaced the ejection fraction has fallen and the wedge is in the mid twenties. Why, and what does the ventricle need?",
          (Branch(kind="optimal", label="Restore or continue left ventricular support",
                  detect=did(any_of(LEFT_PUMP, VA_ECMO, SURGICAL_LVAD, is_cmd("insert_iabp"))),
                  consequence="The supported ventricle tolerates its new afterload while it remodels.",
                  teaching="The leak was an outlet at left atrial pressure. Closing it is right, and it leaves the ventricle ejecting entirely "
                           "into the aorta for the first time - that is afterload mismatch, and it is predictable."),),
          ("Answer key: expect the ejection fraction to fall after the valve is competent, and plan support across the operation rather than "
           "discovering it afterwards.",),
          opens="Stage 4"),
)

# ------------------------------------------------------------------ fulminant myocarditis
MYO_NODES = (
    _node("myo_first_device", "The first device in biventricular myocarditis",
          "Choose biventricular support when both ventricles are failing",
          "Biventricular shock with a pulmonary artery pulsatility index around 0.5 and a lactate of 9. What goes in?",
          (Branch(kind="optimal", label="VA-ECMO",
                  detect=did(VA_ECMO),
                  consequence="Both ventricles are supported at once and the lactate starts to clear.",
                  teaching="A left-sided pump depends on a right ventricle to fill it. When the index says the right ventricle is failing too, "
                           "that assumption does not hold."),
           Branch(kind="suboptimal", label="A left-sided pump or a balloon pump alone",
                  detect=did(any_of(LEFT_PUMP, is_cmd("insert_iabp"))),
                  consequence="Support depends on a right ventricle that is failing as well, so flow stays low.",
                  unless_optimal=True)),
          ("Answer key: myocarditis is usually biventricular and usually recoverable, so the first device should carry both ventricles and be "
           "removable.",),
          opens=None),
    _node("myo_unload", "Perfused, but the ventricle is not ejecting",
          "Unload a ventricle that is perfused by the circuit but not opening its valve",
          "Mixed venous saturation is back to 70 but the pulse pressure is 3, the valve is shut and there is smoke in the root. What now?",
          (Branch(kind="optimal", label="Add unloading",
                  detect=did(UNLOAD_LEFT),
                  consequence="The valve starts opening again, the smoke clears and the wedge falls.",
                  teaching="Being perfused is not the same as being unloaded. Stasis and a shut valve are their own emergency."),),
          ("Answer key: on a recovering myocardium, keeping the ventricle small and ejecting is what protects it while it heals.",),
          opens="Stage 2"),
    _node("myo_failed_wean", "Reading a failed weaning trial",
          "Interpret a failed flow-reduction trial as right ventricular failure rather than a reason for more left-sided support",
          "During the trial the central venous pressure rose, the wedge fell, the ventricle looks small and the mixed venous fell. What does that mean, and what do you do?",
          (Branch(kind="optimal", label="Restore circuit flow, or place dedicated right-sided support",
                  detect=either(did(field_at_least("set_ecmo", "rpm", 2800)), did(RIGHT_PUMP)),
                  consequence="Filling pressures and mixed venous saturation recover; the trial has answered the question it was asked.",
                  teaching="A rising central venous pressure with a falling wedge during a wean is the right ventricle saying no."),
           Branch(kind="harmful", label="Raise the left-sided pump instead",
                  detect=did(field_at_least("set_impella", "p_level", 8)),
                  consequence="With an underfilled ventricle that only causes suction.",
                  unless_optimal=True)),
          ("Answer key: a wean is a test with an answer. Restore support, name what failed, and treat that rather than asking the left-sided "
           "pump for more.",),
          opens="Stage 4"),
)

# ------------------------------------------------------------------ massive pulmonary embolism
PE_NODES = (
    _node("pe_first_device", "Support that bypasses an obstructed pulmonary bed",
          "Recognise obstructive right ventricular failure and choose support that does not pump into the obstruction",
          "Obstructive right ventricular failure with a pulmonary vascular resistance around 17 Wood units. Which pump, and why not the other one?",
          (Branch(kind="optimal", label="VA-ECMO, with reperfusion therapy",
                  detect=did(VA_ECMO),
                  consequence="The circuit takes blood from the right atrium to the aorta, around the clot, and the right ventricle decompresses.",
                  teaching="A right-sided pump pumps into the same obstructed bed: at this resistance, 4 L/min would need a mean pulmonary "
                           "pressure near 80 mmHg."),
           Branch(kind="harmful", label="A right-sided pump first",
                  detect=did(RIGHT_PUMP),
                  consequence="The pump's pressure head rises and its flow falls, because the obstruction is downstream of it.",
                  unless_optimal=True)),
          ("Answer key: resistance decides which pump can work. Compute it before choosing - (mean pulmonary pressure minus wedge) over cardiac "
           "output - and remember the pulsatility index can look normal in obstruction.",),
          opens=None),
    _node("pe_no_prophylactic_unloading", "Whether to unload a ventricle that is already empty",
          "Withhold left-sided unloading when the left ventricle is underfilled rather than distended",
          "On the circuit the right ventricle is decompressed and the wedge is about 9. Does a left-sided pump go in?",
          (Branch(kind="optimal", label="No prophylactic unloading: leave the left ventricle alone",
                  detect=never(LEFT_PUMP),
                  consequence="The left ventricle keeps what filling it has and there is no suction; support stays where the problem is.",
                  teaching="Unloading is a treatment for distension. An underfilled left ventricle with a low wedge does not need it and will "
                           "not tolerate it."),
           Branch(kind="harmful", label="A prophylactic left-sided pump",
                  detect=did(LEFT_PUMP),
                  consequence="With a wedge near 9 the pump has nothing to draw on: suction alarms, falling flow and haemolysis.",
                  teaching="The reflex to unload on circuit support is right only when the ventricle is loaded."),),
          ("Answer key: unloading is for a distended ventricle. Here the left ventricle is underfilled, so a pump in it only causes suction.",),
          opens="Stage 2"),
    _node("pe_reperfusion_injury", "Gas exchange after embolectomy",
          "Solve reperfusion lung injury in the circuit rather than by re-cannulating the artery",
          "On the right-sided pump after embolectomy the patient is hypoxaemic and hypercapnic. What is the least invasive answer?",
          (Branch(kind="optimal", label="Put an oxygenator in the right-sided circuit",
                  detect=either(did(is_cmd("set_temporary_vad", oxygenator=True)), did(VA_ECMO)),
                  consequence="Gas exchange is restored without arterial cannulation; the ventricle keeps the support it needs.",
                  teaching="An oxygenated right-sided circuit treats the lung injury and the right ventricle at once. Going back to arterial "
                           "support is a bigger step, reserved for resistance that climbs again."),),
          ("Answer key: match the circuit to the failing organ - here the lung - rather than escalating the cannulation.",),
          opens="Stage 4"),
)

# ------------------------------------------------------------------ aortic root failure
ROOT_NODES = (
    _node("root_first_device", "Choosing a device around a fresh root",
          "Choose support that does not cross a new valve or sit against new suture lines",
          "Failure to separate after a root reconstruction. Which support, and which ones are ruled out by the operation itself?",
          (Branch(kind="optimal", label="Surgical temporary left-sided support, or circuit support with a surgical vent",
                  detect=did(any_of(SURGICAL_LVAD, VENT, VA_ECMO)),
                  consequence="The ventricle is drained directly with antegrade return and nothing crosses the new valve.",
                  teaching="Exclude coronary button kinking, air and valve dysfunction first; then pick a device that respects the repair."),
           Branch(kind="harmful", label="A transvalvular pump or a balloon against new suture lines",
                  detect=did(any_of(LEFT_PUMP, is_cmd("insert_iabp"))),
                  consequence="A pump across a fresh root and bioprosthesis, or counterpulsation against new aortic suture lines, is the wrong "
                              "tool whatever the haemodynamics say.",
                  unless_optimal=True)),
          ("Answer key: after root surgery the operation constrains the device list before the physiology does.",),
          opens=None, source=TMCS_2025),
    _node("root_over_venting", "A ventricle vented too far",
          "Recognise over-venting and ease it, without assuming a shut valve proves it",
          "The wedge is in single figures, the ventricle is tiny and there is smoke in the root. What do you change?",
          (Branch(kind="optimal", label="Ease the vent, lower the circuit flow, allow a little contractility",
                  detect=either(did(field_at_most("set_lv_vent", "open_pct", 59)), did(field_at_most("set_ecmo", "rpm", 3399))),
                  consequence="The ventricle fills enough to eject again and the stasis clears.",
                  teaching="A valve that does not open is not by itself proof of over-venting; read it with the chamber size and the wedge."),),
          ("Answer key: venting is a dose, not a switch, and the target is a ventricle that is small and still ejecting.",),
          opens="Stage 3"),
    _node("root_why_did_flow_fall", "Ask why before adding hardware",
          "Investigate a falling circuit flow and new right ventricular failure before escalating",
          "Twelve hours on: the central venous pressure is up, the wedge is down and the circuit flow has fallen. What comes before the next device?",
          (Branch(kind="optimal", label="Investigate: the coronary button, tamponade, resistance, drainage and cannula position",
                  detect=either(did(any_of(is_cmd("ecmo_circuit_action"), is_cmd("change_cannula"), is_cmd("order_ecg"),
                                           is_cmd("relieve_tamponade"))),
                                spoke("cannula", "drainage", "rca", "button", "tamponade", "kink")),
                  consequence="The cause is found - a kinked button, a collection, poor drainage - and treated, often without new hardware.",
                  teaching="A device added onto an unexplained problem carries the problem with it."),),
          ("Answer key: new right ventricular failure after root surgery has a short differential, and most of it is surgical rather than "
           "mechanical.",),
          opens="Stage 4"),
)

# ------------------------------------------------------------------ severe aortic insufficiency
AI_NODES = (
    _node("ai_devices_ruled_out", "The devices a leaking valve rules out",
          "Recognise that counterpulsation and transvalvular support worsen aortic regurgitation, and name the definitive treatment",
          "Acute severe aortic regurgitation in shock. Which devices are off the table, and what is the actual treatment?",
          (Branch(kind="optimal", label="Name urgent valve surgery and avoid the recirculating devices",
                  detect=spoke("surgery", "surgical", "valve replacement", "avr", "operat"),
                  consequence="The team works towards the operating theatre, using support only as a bridge.",
                  teaching="Systemic flow is pump flow plus native output minus the regurgitant flow: a device that raises aortic pressure "
                           "raises the leak it is trying to overcome."),
           Branch(kind="harmful", label="A balloon pump or a transvalvular pump",
                  detect=did(any_of(is_cmd("insert_iabp"), LEFT_PUMP)),
                  consequence="Counterpulsation raises the diastolic pressure that drives the leak; an axial pump's output partly falls straight "
                              "back into the ventricle.",
                  unless_optimal=True),
           Branch(kind="harmful", label="More circuit flow for the pressure",
                  detect=did(field_at_least("set_ecmo", "rpm", 3801)),
                  consequence="More aortic pressure means more regurgitation into a distending ventricle.",
                  unless_optimal=True)),
          ("Answer key: with a wide-open aortic valve, every device that raises aortic root pressure feeds the leak. Left atrial drainage "
           "decompresses the congestion but does not intercept the jet; the valve has to be fixed.",),
          opens=None),
)

# ------------------------------------------------------------------ dynamic outflow obstruction
LVOT_NODES = (
    _node("lvot_treat_the_obstruction", "An obstruction that looks like pump failure",
          "Treat dynamic outflow obstruction with drugs and loading before reaching for a device",
          "A large dynamic outflow gradient on an inotrope. What is the first move?",
          (Branch(kind="optimal", label="Stop the inotrope, keep vascular tone and preload, slow the heart once supported",
                  detect=either(did(lambda a: a["command_type"] == "set_infusion" and a["command"].get("drug") == "dobutamine"
                                    and (a["command"].get("rate") or 0) == 0),
                                did(any_of(infusion_at_least("esmolol", 10), infusion_at_least("vasopressin", 0.01),
                                           infusion_at_least("norepinephrine", 0.02)))),
                  consequence="The outflow tract opens, the gradient falls and the pressure comes up without any device.",
                  teaching="More contractility, less afterload and less preload all narrow the tract. The treatment is the opposite of shock "
                           "reflexes."),
           Branch(kind="harmful", label="A balloon pump",
                  detect=did(is_cmd("insert_iabp")),
                  consequence="Deflation lowers afterload, the ventricle empties further, and the gradient and the regurgitation rise while the "
                              "mean pressure falls.",
                  unless_optimal=True)),
          ("Answer key: the gradient is four times the velocity squared, and it is dynamic - it is made worse by exactly what shock makes you "
           "want to do.",),
          opens=None),
    _node("lvot_titrate_the_circuit", "Circuit drainage against an obstructed outflow",
          "Balance circuit flow and filling so the ventricle is not emptied into its own obstruction",
          "At full circuit flow the central venous pressure has fallen, the ventricle is tiny and the gradient is back. What do you change?",
          (Branch(kind="optimal", label="Ease the drainage and refill the ventricle under echo",
                  detect=did(field_at_most("set_ecmo", "rpm", 3599)),
                  consequence="The ventricle fills, the leaflet stops contacting the septum and the gradient falls.",
                  teaching="Circuit afterload opposes the obstruction while circuit drainage aggravates it; the balance is found with imaging."),
           Branch(kind="harmful", label="Add aggressive left-sided unloading",
                  detect=did(LEFT_PUMP),
                  consequence="Emptying a small, hypercontractile ventricle further invites suction and worse leaflet contact.",
                  unless_optimal=True)),
          ("Answer key: in this lesion the device settings are titrated to chamber size on echo, not to the flow number on the console.",),
          opens="Stage 4"),
)

# ------------------------------------------------------------------ decompensated pulmonary hypertension
PAH_NODES = (
    _node("pah_first_device", "Support for a pulmonary vascular resistance of twenty Wood units",
          "Choose support that bypasses a fixed pulmonary vascular bed, with a defined exit",
          "Decompensated pulmonary hypertension in shock. Which pump can physically do the work here?",
          (Branch(kind="optimal", label="VA-ECMO, with a defined exit such as transplant assessment",
                  detect=did(VA_ECMO),
                  consequence="The circuit carries blood around the pulmonary bed; pulmonary pressure falls because native pulmonary flow fell, "
                              "not because the resistance improved.",
                  teaching="At this resistance a right-sided pump would need a mean pulmonary pressure near 110 mmHg to deliver 4.5 L/min; its "
                           "pressure head rises and its flow collapses."),
           Branch(kind="harmful", label="A right-sided pump",
                  detect=did(RIGHT_PUMP),
                  consequence="The pump stalls against the resistance it is pumping into.",
                  unless_optimal=True)),
          ("Answer key: read resistance from native pulmonary flow, not from the pressure on the monitor, and never start support of this kind "
           "without naming its exit.",),
          opens=None),
)

# ------------------------------------------------------------------ primary graft dysfunction
PGD_NODES = (
    _node("pgd_first_device", "Early support for a failing graft",
          "Exclude surgical causes, then support a biventricular graft failure early rather than on escalating catecholamines",
          "Severe biventricular primary graft dysfunction. What is excluded first, and what support goes in?",
          (Branch(kind="optimal", label="Exclude the surgical causes, then early VA-ECMO",
                  detect=did(VA_ECMO),
                  consequence="The graft is rested on circuit support instead of being driven with high-dose catecholamines.",
                  teaching="Anastomotic obstruction, coronary problems, tamponade, rejection and vasoplegia come first; then early mechanical "
                           "support, because a graft left on escalating inotropes recovers less well."),),
          ("Answer key: early support is part of the treatment of graft dysfunction, not an admission of failure.",),
          opens=None, source=ISHLT_2023),
    _node("pgd_vent_on_central", "Antegrade return still loads the ventricle",
          "Vent a distending ventricle even on central cannulation",
          "On central circuit support the wedge is up and the valve opens only now and then. Does it need a vent?",
          (Branch(kind="optimal", label="Decompress the left ventricle",
                  detect=did(any_of(VENT, LEFT_PUMP)),
                  consequence="The wedge falls and the valve opens again.",
                  teaching="Central cannulation still returns blood into the aorta, so it still raises the pressure the ventricle must overcome."),),
          ("Answer key: the route of the return cannula changes the leg ischaemia and the mixing, not the afterload.",),
          opens="Stage 2"),
    _node("pgd_rate_not_flow", "Bradycardia on right-sided support",
          "Restore heart rate rather than right-sided flow when left-sided clearance falls",
          "The denervated heart is slow, the wedge is rising and the right-sided pump is running well. What do you change?",
          (Branch(kind="optimal", label="Restore the heart rate - pace, or a direct chronotrope",
                  detect=did(any_of(is_cmd("connect_pacemaker"), is_cmd("set_pacemaker"), infusion_at_least("epinephrine", 0.02),
                                    infusion_at_least("dobutamine", 2.5))),
                  consequence="Left-sided clearance rises with the rate - output is rate times stroke volume - and the wedge falls.",
                  teaching="A denervated heart does not answer indirect chronotropes; pace it or use a direct one."),
           Branch(kind="harmful", label="Raise the right-sided flow",
                  detect=did(raised("set_temporary_vad", "speed_rpm", by=200)),
                  consequence="Right-sided delivery above left-sided clearance floods the lungs.",
                  unless_optimal=True)),
          ("Answer key: on a two-pump circulation, the lungs are the junction. Delivery into them must not exceed what the left side clears.",),
          opens="Stage 6"),
)

# ------------------------------------------------------------------ the two shorter device-selection cases
VENT_CHOICE_NODES = (
    _node("vent_how_much", "How far to unload after a new valve",
          "Unload enough to drop wall stress without emptying the ventricle or stealing venous return",
          "The ventricle is distending on circuit support after a new aortic valve. How much unloading, and how is 'enough' judged?",
          (Branch(kind="optimal", label="Decompress to a ventricle that is small and still ejecting, and keep the circuit from capturing the venous return",
                  detect=either(did(any_of(VENT, LEFT_PUMP)), did(dropped("set_ecmo", "rpm", by=300))),
                  consequence="Wall stress and the wedge fall, subendocardial perfusion improves, and the valve keeps opening on a share of beats.",
                  teaching="Enough is a wedge in the mid-teens with the valve still opening - not an empty ventricle."),
           Branch(kind="harmful", label="Empty the ventricle completely at full circuit flow",
                  detect=did(any_of(field_at_least("set_lv_vent", "open_pct", 90), raised("set_ecmo", "rpm", by=300))),
                  consequence="The circuit captures most of the venous return, the ventricle goes flat, the valve stays shut and stasis returns.",
                  unless_optimal=True)),
          ("Answer key: unloading is titrated against chamber size, valve opening and the wedge, and over-venting has its own harms - stasis, "
           "loss of pulsatility and a circuit that steals the right heart's filling.",),
          opens=None),
)

BIVAD_NODES = (
    _node("bivad_left_side_first", "A right-sided pump running four litres into a failing left ventricle",
          "Recognise that right-sided flow above left-sided clearance floods the lungs, and decompress the left heart",
          "The right-sided pump reads four litres and the patient is worse, with rising wedge and oedema. What is wrong, and what goes in?",
          (Branch(kind="optimal", label="Decompress the left heart - add left-sided support",
                  detect=did(any_of(LEFT_PUMP, VENT, SURGICAL_LVAD)),
                  consequence="The oedema clears as the left side starts clearing what the right side delivers.",
                  teaching="Two pumps in series must be balanced: right-sided flow can only be as high as the left side can clear."),
           Branch(kind="harmful", label="More right-sided flow",
                  detect=did(raised("set_temporary_vad", "speed_rpm", by=200)),
                  consequence="More blood is pushed into lungs that are already flooded, and the wedge rises further.",
                  unless_optimal=True)),
          ("Answer key: a flow number on a right-sided console says nothing about whether that flow is reaching the body.",),
          opens=None),
)


CASES: dict[str, tuple[DecisionNode, ...]] = {
    "device_selection_post_mi_vsd_ecpella": VSD_NODES,
    "device_selection_papillary_rupture_mr": MR_NODES,
    "device_selection_myocarditis_wean": MYO_NODES,
    "device_selection_massive_pe": PE_NODES,
    "device_selection_aortic_root_failure": ROOT_NODES,
    "device_selection_severe_ai": AI_NODES,
    "device_selection_lvot_obstruction": LVOT_NODES,
    "device_selection_pah_rv_failure": PAH_NODES,
    "device_selection_transplant_pgd": PGD_NODES,
    "device_selection_postcardiotomy_lv_vent": VENT_CHOICE_NODES,
    "device_selection_rvad_failing_lv_bivad": BIVAD_NODES,
}

_NOTE = ("This case is staged: each scene is one decision, and the decision is re-asked every time the physiology changes. The branches not "
         "taken are printed with what they would have produced. The case is scored once, in the staged item in the checklist above.")


def masterclass_blueprints() -> dict[str, CaseBlueprint]:
    out: dict[str, CaseBlueprint] = {}
    for scenario_id, nodes in CASES.items():
        anchors = tuple((n.title, n.key_points[0], n.source) for n in nodes if n.key_points)
        out[scenario_id] = CaseBlueprint(scenario_id=scenario_id, nodes=nodes, anchors=anchors, note=_NOTE)
    return out
