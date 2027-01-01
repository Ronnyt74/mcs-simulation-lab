"""Educational content behind each CME activity: gaps, competencies, references and test items.

Accredited providers need, for every activity: the professional practice gap it addresses and the
need behind it (ACCME Criterion 2), objectives (Criterion 3), the competencies it is designed to
change (ABMS/ACGME for physicians, IPEC for interprofessional activities, Criterion 4), evidence
the content is valid (Standard 1), and a way to measure change in learners (Criterion 11). This
module derives all of that from the case library tags in :mod:`app.engine.case_catalog`, so every
case is covered without editing 45 scenario files, and a new case gets a CME page as soon as it is
tagged.

The clinical text is written by the platform authors. It is *proposed* content: the accredited
provider's planning committee validates it (``ContentReview`` in :mod:`app.cme.models`) before the
activity is released for credit.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from app.engine.case_catalog import CASE_TAGS, case_format

# ---------------------------------------------------------------- competencies
#: ABMS / ACGME core competencies (used by the CME-for-MOC programme and residency milestones).
ABMS = {
    "PC": "Patient care and procedural skills",
    "MK": "Medical knowledge",
    "PBLI": "Practice-based learning and improvement",
    "ICS": "Interpersonal and communication skills",
    "PROF": "Professionalism",
    "SBP": "Systems-based practice",
}
#: IPEC core competencies for interprofessional collaborative practice (2023 update).
IPEC = {
    "VE": "Values and ethics",
    "RR": "Roles and responsibilities",
    "CC": "Communication",
    "TT": "Teams and teamwork",
}

_LEVEL_COMPETENCIES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    # level: (ABMS keys, IPEC keys)
    "foundations": (("MK", "PC", "PBLI"), ()),
    "advanced": (("MK", "PC", "PBLI", "SBP"), ()),
    "team_crisis": (("PC", "ICS", "SBP", "PBLI"), ("RR", "CC", "TT")),
    "masterclass": (("MK", "PC", "SBP", "PBLI"), ("RR", "CC")),
}

#: Moore's outcome levels the activity measures (reported in the outcomes report).
MOORE_LEVELS = {
    "3A": "Declarative knowledge (pre/post test)",
    "3B": "Procedural knowledge (pre/post test, case-based items)",
    "4": "Competence: commitment to change and performance in the simulated case",
    "5": "Performance: self-reported practice change at 30-day follow-up",
}

# ---------------------------------------------------------------- references
#: Evidence base. Keys are cited by topics, devices and test items. Each citation must be checked
#: against the source by the planning committee during content review.
REFERENCES: dict[str, str] = {
    "elso_va": "Lorusso R, Shekar K, MacLaren G, et al. ELSO Interim Guidelines for Venoarterial Extracorporeal "
    "Membrane Oxygenation in Adult Cardiac Patients. ASAIO J. 2021;67(8):827-844.",
    "elso_vv": "Tonna JE, Abrams D, Brodie D, et al. Management of Adult Patients Supported with Venovenous "
    "Extracorporeal Membrane Oxygenation (VV ECMO): Guideline from the Extracorporeal Life Support "
    "Organization (ELSO). ASAIO J. 2021;67(6):601-610.",
    "ishlt_2023": "Saeed D, Feldman D, El Banayosy A, et al. The 2023 International Society for Heart and Lung "
    "Transplantation Guidelines for Mechanical Circulatory Support: A 10-Year Update. J Heart Lung "
    "Transplant. 2023;42(7):e1-e222.",
    "scai_2022": "Naidu SS, Baran DA, Jentzer JC, et al. SCAI SHOCK Stage Classification Expert Consensus "
    "Update: A Review and Incorporation of Validation Studies. J Am Coll Cardiol. 2022;79(9):933-946.",
    "danger_shock": "Møller JE, Engstrøm T, Jensen LO, et al. Microaxial Flow Pump or Standard Care in "
    "Infarct-Related Cardiogenic Shock. N Engl J Med. 2024;390(15):1382-1393.",
    "ecls_shock": "Thiele H, Zeymer U, Akin I, et al. Extracorporeal Life Support in Infarct-Related "
    "Cardiogenic Shock. N Engl J Med. 2023;389(14):1286-1297.",
    "schrage_unloading": "Schrage B, Becher PM, Bernhardt A, et al. Left Ventricular Unloading Is Associated "
    "With Lower Mortality in Patients With Cardiogenic Shock Treated With Venoarterial Extracorporeal "
    "Membrane Oxygenation. Circulation. 2020;142(22):2095-2106.",
    "eolia": "Combes A, Hajage D, Capellier G, et al. Extracorporeal Membrane Oxygenation for Severe Acute "
    "Respiratory Distress Syndrome. N Engl J Med. 2018;378(21):1965-1975.",
    "momentum3": "Mehra MR, Uriel N, Naka Y, et al. A Fully Magnetically Levitated Left Ventricular Assist "
    "Device - Final Report. N Engl J Med. 2019;380(17):1618-1627.",
    "recover_right": "Anderson MB, Goldstein J, Milano C, et al. Benefits of a novel percutaneous ventricular "
    "assist device for right heart failure: the prospective RECOVER RIGHT study. J Heart Lung "
    "Transplant. 2015;34(12):1549-1560.",
    "levin_mb": "Levin RL, Degrange MA, Bruno GF, et al. Methylene blue reduces mortality and morbidity in vasoplegic "
    "patients after cardiac surgery. Ann Thorac Surg. 2004;77(2):496-499.",
    "charles_b12": "Charles FG, Murray LJ, Giordano C, et al. Vitamin B12 for the treatment of vasoplegia in cardiac "
    "surgery and liver transplantation: a narrative review of cases and potential biochemical mechanisms. "
    "Can J Anaesth. 2019;66(12):1501-1513.",
    "tmcs_2025": "Potapov EV, Whitman G, Antonides CFJ, et al. EACTS/STS/AATS Guidelines on temporary mechanical "
    "circulatory support in adult cardiac surgery. Eur J Cardiothorac Surg. 2025. doi:10.1093/ejcts/ezaf330.",
    "acc_cs_2025": "Sinha SS, Morrow DA, Kapur NK, Kataria R, Roswell RO. 2025 Concise Clinical Guidance: An ACC Expert "
    "Consensus Statement on the Evaluation and Management of Cardiogenic Shock. J Am Coll Cardiol. 2025. "
    "doi:10.1016/j.jacc.2025.02.018.",
    "acs_2025": "Rao SV, O'Donoghue ML, Ruel M, et al. 2025 ACC/AHA/ACEP/NAEMSP/SCAI Guideline for the Management of "
    "Patients With Acute Coronary Syndromes. Circulation / J Am Coll Cardiol. 2025.",
    "trost_iabp": "Trost JC, Hillis LD. Intra-aortic balloon counterpulsation. Am J Cardiol. "
    "2006;97(9):1391-1398.",
    "aissaoui_wean": "Aissaoui N, Luyt CE, Leprince P, et al. Predictors of successful extracorporeal membrane "
    "oxygenation (ECMO) weaning after assistance for refractory cardiogenic shock. Intensive Care Med. "
    "2011;37(11):1738-1745.",
    "kdigo_aki": "Kidney Disease: Improving Global Outcomes (KDIGO) Acute Kidney Injury Work Group. KDIGO "
    "Clinical Practice Guideline for Acute Kidney Injury. Kidney Int Suppl. 2012;2(1):1-138.",
    "brady_2018": "Kusumoto FM, Schoenfeld MH, Barrett C, et al. 2018 ACC/AHA/HRS Guideline on the Evaluation "
    "and Management of Patients With Bradycardia and Cardiac Conduction Delay. Circulation. "
    "2019;140(8):e382-e482.",
    "burkhoff_pv": "Burkhoff D, Sayer G, Doshi D, Uriel N. Hemodynamics of Mechanical Circulatory Support. "
    "J Am Coll Cardiol. 2015;66(23):2663-2674.",
    "suga_sagawa": "Suga H, Sagawa K, Shoukas AA. Load independence of the instantaneous pressure-volume ratio of the "
    "canine left ventricle and effects of epinephrine and heart rate on the ratio. Circ Res. 1973;32(3):314-322.",
    "teamstepps": "Agency for Healthcare Research and Quality. TeamSTEPPS 3.0: Team Strategies and Tools to "
    "Enhance Performance and Patient Safety. Rockville, MD: AHRQ; 2023.",
    "inacsl": "INACSL Standards Committee. Healthcare Simulation Standards of Best Practice. Clin Simul Nurs. "
    "2021;58:1-68.",
}

# ---------------------------------------------------------------- practice gaps
@dataclass(frozen=True)
class Gap:
    gap: str
    #: What learners need to change: knowledge (K), competence/strategy (C) or performance (P).
    need: str
    refs: tuple[str, ...]


TOPIC_GAPS: dict[str, Gap] = {
    "Pressure-volume loops": Gap(
        "Pressure-volume loops are taught as a diagram and rarely used at the bedside, so clinicians managing "
        "mechanical support struggle to predict how a change in pump flow, volume or inotrope will change ventricular "
        "load, filling pressure and myocardial oxygen demand.",
        "K/C: read a ventricular pressure-volume loop (ESPVR, EDPVR, Ea, stroke work) and use it to predict and explain "
        "the effect of each mechanical support device on the loaded ventricle.",
        ("burkhoff_pv", "suga_sagawa", "schrage_unloading")),
    "LV distension & venting": Gap(
        "Clinicians on VA-ECMO teams often recognise LV distension late (narrowing pulse pressure, rising wedge, "
        "a closed aortic valve) and add flow instead of unloading the ventricle.",
        "K/C: recognise the haemodynamic and echo signature of LV distension and choose and titrate a venting strategy.",
        ("elso_va", "schrage_unloading", "ishlt_2023")),
    "Suction & preload": Gap(
        "Suction and low-flow alarms on continuous-flow devices are frequently treated by changing pump speed "
        "before the cause (hypovolaemia, RV failure, tamponade, cannula position) is identified.",
        "C/P: work up a suction or low-flow event in a fixed order and fix preload before speed.",
        ("ishlt_2023", "elso_va")),
    "Oxygenation & CO2": Gap(
        "Teams adjust FdO2 and sweep interchangeably and miss that arterial oxygenation on VV-ECMO depends on the "
        "ratio of circuit flow to cardiac output while CO2 removal depends on sweep.",
        "K: separate the determinants of oxygenation and decarboxylation on ECMO and act on the right one.",
        ("elso_vv", "eolia")),
    "Oxygenator & circuit": Gap(
        "Oxygenator failure and thrombosis are often recognised only when the patient desaturates, although "
        "transmembrane pressure and post-oxygenator gases change earlier.",
        "C/P: trend circuit pressures and pre/post-oxygenator gases and plan a controlled oxygenator change.",
        ("elso_vv", "elso_va")),
    "Recirculation": Gap(
        "Recirculation on VV-ECMO is under-recognised and is often treated by increasing pump speed, which can "
        "worsen it.",
        "K/C: recognise recirculation from pre-oxygenator saturation and correct cannula geometry and flow.",
        ("elso_vv",)),
    "Differential hypoxaemia": Gap(
        "Differential (north-south) hypoxaemia on femoral VA-ECMO is missed when oxygenation is monitored from the "
        "wrong arterial site.",
        "K/C: monitor right-hand oxygenation and choose ventilator or cannulation changes when the LV recovers.",
        ("elso_va",)),
    "Balloon pump timing": Gap(
        "Balloon pump timing errors are common and their haemodynamic consequences are poorly recognised from the "
        "arterial waveform.",
        "K/P: identify early and late inflation and deflation on the waveform and correct timing.",
        ("trost_iabp", "ishlt_2023")),
    "Pump thrombosis": Gap(
        "Durable LVAD pump thrombosis and outflow obstruction present with subtle changes in power, flow and "
        "haemolysis markers that are often recognised late.",
        "K/C: interpret pump parameters with haemolysis labs and imaging and escalate appropriately.",
        ("ishlt_2023", "momentum3")),
    "Bleeding & tamponade": Gap(
        "Post-cardiotomy and MCS patients with tamponade can present with falling device flow and rising venous "
        "pressures that are attributed to the device instead of the pericardium.",
        "C/P: recognise tamponade physiology on support and mobilise imaging and surgical teams quickly.",
        ("elso_va", "ishlt_2023")),
    "RV failure": Gap(
        "RV failure on left-sided support is often detected late, after repeated speed or flow increases.",
        "K/C: recognise RV failure (CVP to wedge relation, echo, low flow) and escalate inotropes, pulmonary "
        "vasodilators or RV support.",
        ("ishlt_2023", "recover_right")),
    "Shock states & vasoactive drugs": Gap(
        "Teams often escalate catecholamines without separating the shock states, so high-output vasoplegic shock "
        "after cardiopulmonary bypass is treated as pump failure, and rescue agents that act on the nitric oxide "
        "pathway are either not considered or their monitoring artifacts are mistaken for deterioration.",
        "K/C: classify shock from cardiac index, filling pressures and calculated resistance, escalate vasoactive "
        "therapy in order, and anticipate the artifacts of methylene blue and hydroxocobalamin.",
        ("scai_2022", "levin_mb", "charles_b12")),
    "Post-cardiotomy": Gap(
        "Post-cardiotomy shock requires fast integration of surgical, device and pharmacological causes, and teams "
        "often address them sequentially rather than in parallel.",
        "C/P: run a structured differential for post-cardiotomy shock on support.",
        ("elso_va", "ishlt_2023")),
    "Weaning & recovery": Gap(
        "Weaning decisions on VA-ECMO are often made without a structured readiness assessment, leading to failed "
        "decannulation or prolonged support.",
        "C: apply echo and haemodynamic readiness criteria and recognise RV failure during a wean.",
        ("aissaoui_wean", "elso_va")),
    "Device selection": Gap(
        "Device choice in cardiogenic shock varies widely and does not always match the haemodynamic phenotype, the "
        "anatomy, or recent trial evidence.",
        "C: match the device (or combination) to ventricle, anatomy and oxygenation, informed by SCAI stage and "
        "recent randomised trials.",
        ("scai_2022", "danger_shock", "ecls_shock", "ishlt_2023")),
    "Valve & structural lesions": Gap(
        "Valve and structural lesions change which support devices help and which harm, and contraindications are "
        "missed under time pressure.",
        "K/C: identify lesion-specific contraindications and the device that bridges best to definitive repair.",
        ("ishlt_2023", "elso_va", "trost_iabp")),
    "Kidneys & CRRT": Gap(
        "Fluid overload and AKI on ECMO are managed late, and CRRT is started without a plan for circuit access "
        "and ultrafiltration targets.",
        "C: decide when to start kidney replacement on ECMO and set a fluid removal plan that the circuit tolerates.",
        ("kdigo_aki", "elso_va")),
    "Pacing & rhythm": Gap(
        "Temporary pacing problems (loss of capture, oversensing) after cardiac surgery are troubleshot "
        "inconsistently.",
        "K/P: test thresholds, set safety margins and correct sensing problems on a temporary pacemaker.",
        ("brady_2018",)),
}

TEAM_GAP = Gap(
    "Communication failures (orders without read-back, unclear leadership, no shared mental model) contribute to "
    "delays during MCS emergencies.",
    "P: use closed-loop communication, role clarity and shared situational updates during a device emergency.",
    ("teamstepps", "inacsl"),
)

DEVICE_REFS: dict[str, tuple[str, ...]] = {
    "VA-ECMO": ("elso_va",),
    "VV-ECMO": ("elso_vv",),
    "Microaxial pump": ("ishlt_2023", "danger_shock"),
    "IABP": ("trost_iabp",),
    "Durable LVAD": ("momentum3", "ishlt_2023"),
    "Temporary VAD / BiVAD": ("ishlt_2023",),
    "LA-FA VAD": ("ishlt_2023",),
}

# ---------------------------------------------------------------- test items
@dataclass(frozen=True)
class Item:
    id: str
    stem: str
    options: tuple[str, ...]
    answer: int
    explanation: str
    refs: tuple[str, ...]


_I = Item
#: Items keyed by topic (or device family / "Team"). Pre- and post-test use the same items so change
#: in knowledge is measured on identical questions; the answer key is only shown after the post-test.
ITEM_BANK: dict[str, tuple[Item, ...]] = {
    "Pressure-volume loops": (
        _I("pvl1", "On a left ventricular pressure-volume loop, what does the slope of the end-systolic pressure-volume "
           "relation (ESPVR) represent?",
           ("Afterload", "Contractility, largely independent of loading conditions",
            "Preload", "Myocardial oxygen consumption"),
           1, "The ESPVR slope (Ees) is the load-independent index of contractility. Inotropes steepen it; acute "
           "ischaemia flattens it and shifts the loop to the right.", ("suga_sagawa", "burkhoff_pv")),
        _I("pvl2", "VA-ECMO flow is increased in a patient with a severely impaired LV and no venting. How does the LV "
           "pressure-volume loop change?",
           ("It widens and shifts left", "It narrows and shifts right and up, with a higher end-diastolic pressure",
            "It is unchanged because ECMO bypasses the LV", "Stroke work falls because end-systolic pressure falls"),
           1, "Retrograde arterial return raises effective arterial elastance (afterload). The loop narrows and moves "
           "right and up; end-diastolic volume and pressure rise, and the aortic valve may stop opening.",
           ("burkhoff_pv", "schrage_unloading", "elso_va")),
        _I("pvl3", "A transvalvular microaxial pump is started in a failing LV. Which change on the PV loop is expected?",
           ("A taller rectangular loop", "A triangular loop shifted left, with a lower end-diastolic pressure and smaller "
            "pressure-volume area", "A wider loop with a higher end-diastolic pressure",
            "No change until the aortic valve opens"),
           1, "The pump drains the LV continuously, so there is no true isovolumic phase: the loop becomes triangular, "
           "moves left and the pressure-volume area (myocardial oxygen demand) falls.", ("burkhoff_pv", "ishlt_2023")),
        _I("pvl4", "Which quantity on the PV loop best tracks myocardial oxygen consumption?",
           ("Stroke work alone", "The pressure-volume area (stroke work plus potential energy)",
            "Ejection fraction", "End-diastolic volume"),
           1, "Pressure-volume area, the sum of stroke work and the end-systolic potential energy, correlates with "
           "myocardial oxygen consumption; unloading devices reduce it.", ("suga_sagawa", "burkhoff_pv")),
    ),
    "LV distension & venting": (
        _I("lvd1", "A patient on peripheral VA-ECMO has an arterial pulse pressure that falls from 25 to 4 mmHg, a wedge "
           "pressure of 30 mmHg, and an aortic valve that no longer opens on echo. What is the best next step?",
           ("Increase ECMO flow to raise the mean arterial pressure",
            "Unload the LV (transvalvular pump or surgical vent) and use the lowest ECMO flow that keeps perfusion",
            "Start a vasopressor to target a MAP of 90 mmHg",
            "Increase sweep gas flow"),
           1, "Retrograde ECMO flow raises LV afterload. A pulse pressure under about 10 mmHg with a closed aortic valve "
           "and a high wedge is LV distension: unload the LV and avoid extra flow and afterload.",
           ("elso_va", "schrage_unloading")),
        _I("lvd2", "With VA-ECMO flow held constant, what does increasing the level of a transvalvular microaxial pump "
           "(VA-ECMO + microaxial pump) usually do?",
           ("Raises LV end-diastolic pressure", "Lowers LV end-diastolic pressure and reduces arterial pulsatility",
            "Increases pulmonary oedema", "Has no effect while ECMO is running"),
           1, "The pump empties the LV into the aorta: LVEDP and wedge fall, and as the LV is unloaded native ejection "
           "and arterial pulsatility decrease.", ("schrage_unloading", "ishlt_2023")),
    ),
    "Suction & preload": (
        _I("suc1", "A transvalvular microaxial pump alarms for suction after a drop in haemoglobin; CVP is 3 mmHg and "
           "flow is falling. What comes first?",
           ("Increase the performance level", "Reduce the performance level, give volume or blood, and check position on echo",
            "Increase the purge flow", "Start an inotrope and leave the level unchanged"),
           1, "Suction means the inlet has too little blood around it. Lower the level, restore preload (find the bleeding), "
           "and confirm the inlet position.", ("ishlt_2023",)),
        _I("suc2", "A durable centrifugal LVAD shows low flow and low pulsatility index; echo shows a small, underfilled LV and "
           "CVP is 4 mmHg. What is the most appropriate action?",
           ("Increase pump speed", "Give volume and look for bleeding; do not increase speed",
            "Start a pulmonary vasodilator", "Reduce afterload with a vasodilator"),
           1, "A small LV with low CVP is hypovolaemia. More speed would worsen suction; restore preload.",
           ("ishlt_2023",)),
        _I("suc3", "On a percutaneous left atrial-to-femoral artery pump, flow drops and arterial saturation falls suddenly. "
           "What is the most likely cause?",
           ("Oxygenator failure", "The inflow cannula has migrated into the right atrium",
            "Aortic regurgitation", "Pump thrombosis"),
           1, "If the transseptal inflow slips back into the right atrium the pump draws deoxygenated venous blood and "
           "flow falls. Confirm on echo or fluoroscopy and reposition.", ("ishlt_2023",)),
    ),
    "Oxygenation & CO2": (
        _I("oxy1", "On VV-ECMO with a well-functioning oxygenator, which factor most directly determines the patient's "
           "arterial oxygen saturation?",
           ("Sweep gas flow", "The ratio of ECMO blood flow to the patient's cardiac output",
            "The circuit's pre-pump pressure", "Ventilator PEEP alone"),
           1, "Oxygenated circuit blood mixes with native venous return. The higher the circuit flow relative to cardiac "
           "output, the higher the arterial saturation.", ("elso_vv",)),
        _I("oxy2", "A VV-ECMO patient has PaCO2 70 mmHg with adequate blood flow and normal oxygenation. What is the most "
           "direct way to lower the PaCO2?",
           ("Increase FdO2", "Increase sweep gas flow", "Increase the ventilator FiO2", "Lower the blood flow"),
           1, "CO2 removal is governed mainly by sweep gas flow; oxygenation by blood flow and FdO2.",
           ("elso_vv",)),
    ),
    "Oxygenator & circuit": (
        _I("ox1", "Over 12 hours the pressure drop across the oxygenator rises from 15 to 60 mmHg and the post-oxygenator "
           "PO2 falls on FdO2 1.0. What does this suggest?",
           ("Recirculation", "Oxygenator thrombosis or membrane failure: plan an oxygenator change",
            "Hypovolaemia", "A kinked return cannula only"),
           1, "A rising transmembrane gradient with falling gas transfer points to clot in the membrane. Plan a controlled "
           "change before the patient decompensates.", ("elso_vv", "elso_va")),
        _I("ox2", "Post-oxygenator PO2 is 70 mmHg on FdO2 1.0 with normal blood flow, and the pre-to-post pressure drop is "
           "normal. Which is the most likely explanation?",
           ("Recirculation", "Reduced gas transfer across the membrane (for example plasma leak or wet lung)",
            "Hypovolaemia", "Excessive sweep"),
           1, "A healthy membrane on FdO2 1.0 should give a post-oxygenator PO2 well above 300 mmHg. A low value with a "
           "normal pressure drop points to failed gas transfer rather than clot: check the gas line and plan a change.",
           ("elso_vv",)),
    ),
    "Recirculation": (
        _I("rec1", "A femoral-jugular VV-ECMO patient has pre-oxygenator saturation of 88% and arterial saturation of 80%. "
           "What is the likely problem and fix?",
           ("Oxygenator failure: change it", "Recirculation: increase the distance between cannula tips and avoid excess flow",
            "Low sweep: increase it", "Shunt in the lung: raise PEEP"),
           1, "High pre-oxygenator saturation with low arterial saturation means returned blood is being re-drained. Fix "
           "cannula geometry and do not simply increase RPM.", ("elso_vv",)),
        _I("rec2", "On femoral-jugular VV-ECMO, increasing pump speed from 3,000 to 4,000 rpm raises circuit flow, but the "
           "arterial saturation does not improve and the pre-oxygenator saturation rises. Why?",
           ("The oxygenator is failing", "More of the extra flow is recirculating instead of reaching the patient",
            "Sweep is too low", "Cardiac output has fallen to zero"),
           1, "Recirculation fraction rises with flow, especially when the cannula tips are close. Extra flow is re-drained "
           "rather than delivered.", ("elso_vv",)),
    ),
    "Differential hypoxaemia": (
        _I("har1", "On femoral VA-ECMO the LV is recovering but the lungs are still injured. Right radial SpO2 is 82% while "
           "femoral arterial PaO2 is 350 mmHg. What is happening?",
           ("Oxygenator failure",
            "Differential (north-south) hypoxaemia: the recovering LV ejects poorly oxygenated blood to the upper body",
            "Recirculation", "Monitoring artefact"),
           1, "Native ejection carries blood from the injured lungs into the arch and coronaries. Monitor the right hand; "
           "improve lung gas exchange or add upper-body return (V-AV).", ("elso_va",)),
        _I("har2", "Which change directly treats differential hypoxaemia on femoral VA-ECMO?",
           ("Lower the sweep", "Add a return limb to the internal jugular vein (V-AV) or improve native lung gas exchange",
            "Increase the arterial cannula size only", "Move the arterial line to the left femoral artery"),
           1, "Upper-body hypoxaemia comes from poorly oxygenated native output. Oxygenating that blood (V-AV return or "
           "better ventilation) fixes it; moving the monitoring site only hides it.", ("elso_va",)),
    ),
    "Balloon pump timing": (
        _I("iab1", "On the arterial waveform the balloon inflates before the dicrotic notch. What is the consequence?",
           ("Better coronary perfusion with no downside",
            "Premature aortic valve closure, higher LV afterload and end-diastolic pressure",
            "Retrograde coronary flow only", "No change; timing does not matter at 1:2"),
           1, "Early inflation shortens ejection and raises afterload. Inflation belongs at the dicrotic notch.",
           ("trost_iabp",)),
        _I("iab2", "The assisted aortic end-diastolic pressure is higher than the unassisted one. Which timing error is this?",
           ("Early inflation", "Late inflation", "Early deflation", "Late deflation"),
           3, "With late deflation the balloon is still inflated as the LV starts to eject, raising afterload instead of "
           "lowering it.", ("trost_iabp",)),
    ),
    "Pump thrombosis": (
        _I("thr1", "A patient with a durable centrifugal LVAD has rising pump power, a rising LDH and dark urine. What should "
           "be suspected first?",
           ("Hypovolaemia", "Pump thrombosis", "RV failure", "Aortic regurgitation"),
           1, "Power rise with haemolysis markers is the classic pattern of pump thrombosis; low flow with low PI points "
           "instead to preload or outflow problems.", ("ishlt_2023", "momentum3")),
        _I("thr2", "Which laboratory marker is most useful to follow for suspected durable LVAD pump thrombosis?",
           ("Troponin", "Lactate dehydrogenase (LDH) and plasma free haemoglobin", "Procalcitonin", "TSH"),
           1, "Haemolysis markers rise with thrombus in the rotor or flow path.", ("ishlt_2023",)),
    ),
    "Bleeding & tamponade": (
        _I("tam1", "After cardiac surgery on central VA-ECMO, flow falls with drainage line chatter, CVP rises and chest "
           "tube output suddenly stops. What is the priority?",
           ("Increase pump speed", "Suspect tamponade: echo and call the surgeon for re-exploration",
            "Start an inotrope", "Give a diuretic"),
           1, "Falling flow with rising venous pressure after drains stop is tamponade until proven otherwise.",
           ("elso_va", "ishlt_2023")),
        _I("tam2", "On VA-ECMO the drainage pressure becomes more negative and flow falls despite volume. Echo shows a "
           "compressed right atrium. What is the cause?",
           ("Oxygenator thrombosis", "Tamponade or a localised clot compressing the atrium", "Sepsis", "Excess sweep"),
           1, "Atrial compression limits venous drainage to the circuit; treat the collection, not the pump.",
           ("elso_va",)),
    ),
    "RV failure": (
        _I("rv1", "Hours after durable LVAD implant: CVP 18 mmHg, wedge 8 mmHg, low pump flow and low PI. What is the "
           "most likely problem?",
           ("Hypovolaemia", "RV failure", "Pump thrombosis", "Too low pump speed"),
           1, "High CVP with a low wedge and low LVAD flow means the RV cannot deliver blood to the LV. Treat with "
           "inotropes, pulmonary vasodilators and consider RV support.", ("ishlt_2023",)),
        _I("rv2", "Which patient is the best candidate for a percutaneous right atrium-to-pulmonary artery pump?",
           ("Biventricular failure with severe hypoxaemia", "Isolated acute RV failure with adequate oxygenation",
            "LV failure with a normal RV", "Severe aortic stenosis"),
           1, "An RA-to-PA pump supports the RV only and has no oxygenator.", ("recover_right", "ishlt_2023")),
    ),
    "Shock states & vasoactive drugs": (
        _I("vas1", "Three hours after a 170-minute bypass run the patient has a mean pressure of 58 mmHg, a cardiac index of "
           "4.8 L/min/m2, a CVP of 10 mmHg and a calculated systemic vascular resistance of 480 dyn·s·cm⁻⁵ on rising "
           "norepinephrine. Which shock state is this?",
           ("Cardiogenic shock", "Vasoplegic (distributive) shock", "Hypovolaemic shock", "Obstructive shock from tamponade"),
           1, "A high cardiac index with a low calculated resistance and adequate filling pressures is vasoplegia; the pump "
           "and the pericardium are not the problem, so more inotrope or counterpulsation will not correct it.",
           ("scai_2022",)),
        _I("vas2", "Which agent is a reasonable rescue for catecholamine-refractory vasoplegia after cardiopulmonary bypass?",
           ("Dobutamine 10 mcg/kg/min", "Methylene blue 1-2 mg/kg", "Nitroglycerin infusion", "A further 1 litre of crystalloid"),
           1, "Methylene blue inhibits soluble guanylate cyclase and raises systemic resistance in NO-mediated vasoplegia; "
           "hydroxocobalamin, which scavenges nitric oxide, is a reported alternative.", ("levin_mb", "charles_b12")),
        _I("vas3", "Shortly after methylene blue is given, the pulse oximeter reads 84% while the patient looks unchanged. "
           "What is the next step?",
           ("Increase FiO2 to 100% and recruit", "Check an arterial blood gas: the dye interferes with the oximeter",
            "Assume pulmonary oedema and give a diuretic", "Treat as methaemoglobinaemia with more methylene blue"),
           1, "Methylene blue absorbs light at the wavelengths the oximeter uses, so the displayed saturation falls while "
           "the measured arterial saturation is unchanged. Confirm with a gas before treating the number.", ("levin_mb",)),
        _I("vas4", "After hydroxocobalamin 5 g, the continuous renal replacement machine alarms for a blood leak and the urine "
           "is dark red. What is the most likely explanation?",
           ("Haemolysis in the circuit", "Filter rupture", "Red discolouration of plasma and urine interfering with the "
            "optical blood-leak detector", "Massive transfusion reaction"),
           2, "Hydroxocobalamin colours plasma and urine deep red; the effluent looks blood-stained to the optical detector "
           "and can shut the machine down. Chromaturia is expected and harmless.", ("charles_b12",)),
        _I("vas5", "A woman with dilated cardiomyopathy has a blood pressure of 94/74, a cardiac index of 1.2 L/min/m2, a "
           "systemic vascular resistance of 2150 dyn·s·cm⁻⁵, a wedge of 27 mmHg, a lactate of 4.0 mmol/L and cold hands. "
           "How should this be classified and treated?",
           ("Pre-shock: observe, since the blood pressure is adequate",
            "Classic cardiogenic shock: hypoperfusion is present despite a normal blood pressure, so raise flow rather than pressure",
            "Vasoplegic shock: add a vasopressor", "Hypovolaemic shock: give 2 litres of crystalloid"),
           1, "Hypoperfusion defines classic shock whatever the cuff reads; normotensive shock is classified as stage C. With a "
           "resistance above 2000 a vasopressor raises pressure and lowers cardiac output, so an inodilator or mechanical support "
           "is the step that improves perfusion.", ("scai_2022", "acc_cs_2025")),
        _I("vas6", "Five hours after bypass surgery a patient is on norepinephrine 0.12 and epinephrine 0.05 mcg/kg/min with "
           "milrinone 0.25 mcg/kg/min (vasoactive-inotropic score about 20, rising all evening), a cardiac index of 1.6 L/min/m2, "
           "a lactate rising from 3.1 to 4.7 mmol/L and 1 mL of urine in the last hour. What do the guidelines advise?",
           ("Increase the epinephrine and reassess in the morning", "Start temporary mechanical circulatory support before severe "
            "organ dysfunction develops", "Give 2 litres of crystalloid", "Start renal replacement therapy and continue the drugs"),
           1, "An escalating vasoactive requirement with a rising lactate is itself an indication for temporary support "
           "(class IIa), and support for low cardiac output syndrome after a cardiac procedure is recommended before severe "
           "organ dysfunction (class I).", ("tmcs_2025", "acc_cs_2025")),
    ),
    "Post-cardiotomy": (
        _I("pcs1", "Persistent shock after cardiac surgery on central VA-ECMO with a distended LV and no aortic valve "
           "opening. Which step addresses the ventricle?",
           ("More ECMO flow", "Add an LV vent and reduce afterload", "Stop all inotropes", "Lower the sweep"),
           1, "A non-ejecting LV on VA-ECMO needs decompression; extra flow raises afterload further.",
           ("elso_va",)),
        _I("pcs2", "After separation from bypass a patient needs high-dose inotropes, the lactate is rising and the cardiac "
           "index is 1.6 L/min/m2. Which SCAI shock stage best fits?",
           ("Stage A (at risk)", "Stage B (beginning)", "Stage C/D (classic or deteriorating)", "No shock"),
           2, "Hypoperfusion needing pharmacological or mechanical support is stage C; worsening despite it is stage D.",
           ("scai_2022",)),
    ),
    "Weaning & recovery": (
        _I("wn1", "Which finding on a low-flow VA-ECMO trial best supports readiness for decannulation?",
           ("LVOT VTI of 6 cm", "LVOT VTI of at least 10 cm with an LVEF above about 20-25% and a pulsatile arterial waveform",
            "A rising CVP", "A need for more vasopressor"),
           1, "Aortic VTI of 10 cm or more and LVEF above 20-25% on minimal flow predicted successful weaning.",
           ("aissaoui_wean", "elso_va")),
        _I("wn2", "During a VA-ECMO wean the CVP rises from 8 to 18 mmHg, the RV dilates and MAP falls. What next?",
           ("Continue the wean", "Stop the wean: this is RV failure; consider RV support",
            "Increase sweep", "Give a diuretic and continue"),
           1, "Signs of RV failure mean the wean has failed; restore support and plan RV support if needed.",
           ("elso_va", "ishlt_2023")),
    ),
    "Device selection": (
        _I("ds1", "In the DanGer Shock trial (STEMI-related cardiogenic shock), routine use of a microaxial flow pump "
           "compared with standard care:",
           ("Did not change mortality", "Lowered 180-day all-cause mortality, with more device-related complications",
            "Increased mortality", "Was only tested in cardiac arrest patients"),
           1, "DanGer Shock showed lower 180-day mortality with more bleeding, limb ischaemia and kidney replacement.",
           ("danger_shock",)),
        _I("ds5", "An 84-year-old woman with metastatic cancer on palliative treatment had an unwitnessed arrest with no bystander "
           "CPR, needed 40 minutes to regain a circulation, and 14 hours later has no brainstem reflexes off sedation. Her cardiac "
           "index is 1.8 L/min/m2 and the lactate is 9.5 mmol/L. What do the guidelines say about temporary support?",
           ("Place a device, since the haemodynamics meet the criteria",
            "Support is not recommended: unwitnessed arrest, irreversible neurological injury, a life expectancy under a year and "
            "the patient's known wishes are all contraindications",
            "Place a balloon pump only, as the least invasive option", "Support is mandatory until brain death is confirmed"),
           1, "Temporary support is not recommended with no likelihood of meaningful recovery, a life expectancy under one year, "
           "an unwitnessed arrest or against the patient's known wishes (class III). Meeting the haemodynamic criteria is not the "
           "same as having something to bridge to.", ("tmcs_2025",)),
        _I("ds6", "In right-ventricular-predominant shock after an inferior infarct (CVP 17 mmHg, wedge 3 mmHg, PAPi 0.2, cardiac "
           "index 1.5 L/min/m2, clear lungs), which support fits the physiology?",
           ("A transvalvular left-sided microaxial pump", "A right-sided pump from right atrium to pulmonary artery, or VA-ECMO if "
            "both ventricles or the lungs fail", "An intra-aortic balloon pump", "No support; give 2 litres of fluid"),
           1, "A high CVP with a low wedge and a PAPi well under 1.0 is right-sided transport failure. A left-sided pump draws from "
           "an underfilled left ventricle and worsens the shock; right-sided support restores pulmonary blood flow.",
           ("scai_2022", "ishlt_2023", "acc_cs_2025")),
        _I("ds2", "In the ECLS-SHOCK trial (infarct-related cardiogenic shock with planned early revascularisation), routine "
           "VA-ECMO:",
           ("Lowered 30-day mortality", "Did not lower 30-day mortality and increased bleeding and vascular complications",
            "Was superior to an IABP", "Was only studied after cardiac surgery"),
           1, "ECLS-SHOCK found no 30-day mortality benefit and more complications.", ("ecls_shock",)),
    ),
    "Valve & structural lesions": (
        _I("vs1", "Which device is contraindicated in severe aortic regurgitation?",
           ("Intra-aortic balloon pump", "Pulmonary artery catheter", "Temporary pacemaker", "Arterial line"),
           0, "Diastolic balloon inflation increases regurgitant volume; peripheral VA-ECMO also worsens LV distension "
           "in severe AR.", ("trost_iabp", "ishlt_2023")),
        _I("vs2", "Dynamic LVOT obstruction with systolic anterior motion causes shock. Which treatment helps?",
           ("An inotrope", "An intra-aortic balloon pump",
            "Stopping inotropes, volume, a pure vasoconstrictor and slowing the heart rate", "Increasing a vasodilator"),
           2, "Anything that empties the LV or lowers afterload worsens the gradient; fill, constrict and slow.",
           ("ishlt_2023",)),
    ),
    "Kidneys & CRRT": (
        _I("krt1", "A VA-ECMO patient has oliguria, 12 L positive balance and potassium 6.5 mmol/L despite diuretics. What "
           "is appropriate?",
           ("More diuretic only", "Start kidney replacement therapy with a net ultrafiltration plan the circuit tolerates",
            "Lower ECMO flow", "Stop all fluids and wait"),
           1, "Refractory hyperkalaemia and fluid overload are indications for kidney replacement. On ECMO, aggressive "
           "ultrafiltration can cause drainage problems, so titrate the net fluid removal.", ("kdigo_aki", "elso_va")),
        _I("krt2", "During CRRT on VA-ECMO with net ultrafiltration of 300 mL/h, the drainage line starts to chatter and "
           "flow drops. What should be done first?",
           ("Increase pump speed", "Reduce or pause net ultrafiltration and reassess volume status",
            "Change the oxygenator", "Increase the dialysate flow"),
           1, "Removing fluid faster than it refills the vascular space empties the venous reservoir that the circuit drains.",
           ("kdigo_aki", "elso_va")),
    ),
    "Pacing & rhythm": (
        _I("pac1", "A pacing-dependent patient after cardiac surgery shows pacing spikes without capture. What is the first "
           "step?",
           ("Lower the output", "Increase the output, then test the threshold and set the output at least twice the threshold",
            "Increase the sensitivity", "Turn the pacemaker off"),
           1, "Loss of capture is fixed by raising output, then setting a safety margin above the measured threshold.",
           ("brady_2018",)),
        _I("pac2", "A temporary pacemaker inhibits inappropriately (pauses) because it senses artefact. What helps?",
           ("Make it more sensitive (lower mV value)",
            "Make it less sensitive (higher mV value) or pace asynchronously if dependent",
            "Lower the rate", "Lower the output"),
           1, "Oversensing is fixed by raising the sensitivity number; asynchronous pacing protects a dependent patient.",
           ("brady_2018",)),
    ),
    # Device families (added so every case gets device-specific items).
    "Microaxial pump": (
        _I("imp1", "A microaxial pump's purge pressure climbs above 1,100 mmHg. What does that indicate?",
           ("Normal operation", "A purge system problem (kinked line or occlusion) that needs immediate attention",
            "Suction", "Hypovolaemia"),
           1, "High purge pressure means the purge cannot flow freely; the motor bearings are at risk without purge.",
           ("ishlt_2023",)),
        _I("imp2", "A transvalvular microaxial pump shows an aortic pressure waveform on its placement signal and a "
           "flattened motor current. What is the most likely position problem?",
           ("The pump is correctly placed", "The inlet has migrated out of the LV into the aorta",
            "The pump is too deep in the LV", "The purge is blocked"),
           1, "With the inlet and outlet both in the aorta there is no pressure difference across the pump, so the motor "
           "current loses its pulsatility. Reposition under echo.", ("ishlt_2023",)),
    ),
    "VA-ECMO": (
        _I("va1", "On peripheral VA-ECMO, which arterial site best reflects the oxygenation of blood reaching the brain and "
           "coronaries?",
           ("Left femoral artery", "Right radial artery", "Dorsalis pedis", "Post-oxygenator line"),
           1, "The right radial artery is fed first by native ejection through the innominate artery.", ("elso_va",)),
        _I("va2", "Increasing VA-ECMO flow in a patient with a poorly contracting LV is most likely to:",
           ("Lower LV afterload", "Raise LV afterload and narrow the arterial pulse pressure",
            "Lower the mean arterial pressure", "Improve aortic valve opening"),
           1, "Retrograde flow into the aorta raises the pressure the LV must eject against.", ("elso_va",)),
    ),
    "VV-ECMO": (
        _I("vv1", "What does VV-ECMO support?",
           ("Gas exchange only; the native heart must generate the cardiac output",
            "Both gas exchange and cardiac output", "Cardiac output only", "LV unloading"),
           0, "VV-ECMO returns blood to the venous side; it does not support the circulation.", ("elso_vv",)),
        _I("vv2", "A VV-ECMO patient becomes hypotensive with a dilated RV and a high CVP. What is the best next step?",
           ("Increase sweep", "Assess RV function; consider inotropes, pulmonary vasodilators or conversion to a configuration "
            "that supports the circulation", "Lower the blood flow", "Ignore it: ECMO supports the circulation"),
           1, "VV-ECMO does not support the heart. RV failure needs its own treatment or a change to VA or oxy-RVAD support.",
           ("elso_vv", "ishlt_2023")),
    ),
    "IABP": (
        _I("iab3", "A helium leak alarm sounds and there is blood in the balloon tubing. What is the correct action?",
           ("Refill helium and continue", "Stop pumping, clamp the line and arrange balloon removal",
            "Change to 1:3", "Increase augmentation"),
           1, "Blood in the gas line means the membrane has ruptured; continuing risks gas embolism and entrapment.",
           ("trost_iabp",)),
        _I("iab4", "When the balloon deflates too early, what happens?",
           ("Higher afterload", "Loss of afterload reduction and possible retrograde coronary and carotid flow",
            "Premature aortic valve closure", "Higher assisted systolic pressure"),
           1, "Early deflation lets the aortic pressure rise back before systole, so the next beat gains no afterload "
           "reduction.", ("trost_iabp",)),
    ),
    "Durable LVAD": (
        _I("hm1", "Which set of parameters is typical for a stable fully magnetically levitated durable LVAD?",
           ("Speed 2,000 rpm, flow 9 L/min", "Speed about 5,000-6,000 rpm, flow 4-6 L/min, PI 2-5, power 3.5-6.5 W",
            "Speed 10,000 rpm, PI 10", "Power 15 W"),
           1, "Typical values: speed in the 5,000-6,000 range, PI 2-5, power roughly 3.5-6.5 W.", ("momentum3", "ishlt_2023")),
        _I("hm2", "A durable LVAD patient has a progressive fall in flow and PI over days with normal LDH and no change "
           "in volume status. What should be excluded?",
           ("Hypovolaemia", "Outflow graft obstruction (twist or external compression)", "Aortic regurgitation",
            "Hyperthyroidism"),
           1, "A gradual flow and PI decline with normal haemolysis markers suggests outflow graft obstruction; CT "
           "angiography or angiography confirms it.", ("ishlt_2023",)),
    ),
    "Temporary VAD / BiVAD": (
        _I("bv1", "On a temporary centrifugal BiVAD, why should RVAD flow usually stay at or below LVAD flow?",
           ("To protect the RVAD", "To avoid flooding the pulmonary circulation and causing pulmonary oedema",
            "To raise CVP", "It does not matter"),
           1, "Right-sided flow above what the left side can return congests the lungs.", ("ishlt_2023",)),
        _I("bv2", "On a temporary centrifugal LVAD, the left atrial pressure rises and LVAD flow falls while RVAD flow is "
           "unchanged. What should be suspected?",
           ("Hypovolaemia", "Obstruction of the LVAD circuit (clot, kink or cannula position)", "RV failure",
            "Excess sweep"),
           1, "A high left-sided filling pressure with low LVAD flow means blood cannot leave through the LVAD.",
           ("ishlt_2023",)),
    ),
    "LA-FA VAD": (
        _I("la1", "A percutaneous left atrial-to-femoral artery pump drains blood from which chamber?",
           ("Right atrium", "Left atrium via a transseptal cannula", "Left ventricle", "Pulmonary artery"),
           1, "The inflow cannula crosses the atrial septum into the left atrium; return is to the femoral artery.",
           ("ishlt_2023",)),
        _I("la2", "Why does a left atrial-to-femoral artery pump not unload the LV as directly as a transvalvular pump?",
           ("It does unload the LV directly", "It drains the left atrium, bypassing the LV, so the LV can stay full if the "
            "aortic valve does not open", "It has no motor", "It drains the right atrium"),
           1, "Atrial drainage lowers LV preload but adds retrograde afterload; a non-ejecting LV can still distend.",
           ("ishlt_2023",)),
    ),
    "Team": (
        _I("tm1", "Which sequence is closed-loop communication?",
           ("The leader states the order to the room",
            "The sender directs an order to a named person, the receiver reads it back, the sender confirms and the "
            "receiver reports when it is done",
            "The receiver acts without speaking", "Orders are written in the chart only"),
           1, "Closed-loop communication: directed call-out, check-back, confirmation and report of completion.",
           ("teamstepps",)),
    ),
}

ITEMS_BY_ID: dict[str, Item] = {i.id: i for items in ITEM_BANK.values() for i in items}

#: Activity time outside the case itself (front matter + pre-test, debrief, post-test + evaluation).
OVERHEAD_MIN = 10 + 15 + 10
DEFAULT_CASE_MIN = {"drill": 15, "scenario": 25, "sandbox": 0}
MAX_ITEMS = 5


def case_minutes(scenario_id: str, estimated: int | None, level: str) -> int:
    if estimated:
        return int(estimated)
    if level == "masterclass":
        return 30
    return DEFAULT_CASE_MIN[case_format(scenario_id)]


def credit_hours(total_minutes: int) -> float:
    """1 credit per 60 minutes of learner engagement, rounded down to the nearest quarter hour."""
    return max(0.25, (total_minutes // 15) * 0.25)


#: Which device family a test item is about, from its stem. An item about a device the case does not
#: use is only picked when the case has too few items of its own (a durable LVAD question does not
#: belong in a microaxial pump suction drill).
_ITEM_DEVICE_PATTERNS: dict[str, re.Pattern[str]] = {
    "VA-ECMO": re.compile(r"\bVA-ECMO\b|peripheral VA\b|femoral VA\b", re.I),
    "VV-ECMO": re.compile(r"\bVV-ECMO\b|recirculation", re.I),
    "Microaxial pump": re.compile(r"microaxial|transvalvular|performance level|\bP-level|purge", re.I),
    "Durable LVAD": re.compile(r"durable|pulsatility index", re.I),
    "IABP": re.compile(r"balloon|\bIABP\b", re.I),
    "LA-FA VAD": re.compile(r"left atrial-to-femoral|\bLA-FA\b|transseptal", re.I),
    "Temporary VAD / BiVAD": re.compile(r"temporary (centrifugal )?(RVAD|LVAD|VAD)|\bBiVAD\b", re.I),
}


def item_devices(item: Item) -> set[str]:
    return {fam for fam, pat in _ITEM_DEVICE_PATTERNS.items() if pat.search(item.stem)}


def select_items(scenario_id: str, topics: list[str], families: list[str], level: str) -> list[Item]:
    """Up to five items: topic items first, then device-family items, then the team item for team cases.

    Items about devices the case does not use are skipped while the case has enough of its own.
    Deterministic per case (a stable hash spreads cases across a topic's items)."""
    seed = int(hashlib.sha1(scenario_id.encode()).hexdigest(), 16)
    pools: list[tuple[Item, ...]] = [ITEM_BANK[t] for t in topics if t in ITEM_BANK]
    if level in ("team_crisis",):
        pools.append(ITEM_BANK["Team"])
    pools += [ITEM_BANK[f] for f in families if f in ITEM_BANK]
    case_devices = set(families)
    chosen: list[Item] = []
    for relevant_only in (True, False):
        # Round-robin over pools so a case gets breadth before depth.
        depth = 0
        while len(chosen) < MAX_ITEMS and any(depth < len(p) for p in pools):
            for p in pools:
                if depth < len(p):
                    item = p[(seed + depth) % len(p)]
                    if item not in chosen and (not relevant_only or item_devices(item) <= case_devices):
                        chosen.append(item)
                    if len(chosen) == MAX_ITEMS:
                        break
            depth += 1
    if level == "team_crisis" and ITEM_BANK["Team"][0] not in chosen:
        chosen[-1] = ITEM_BANK["Team"][0]
    return chosen


def competencies(level: str) -> dict[str, list[str]]:
    abms, ipec = _LEVEL_COMPETENCIES.get(level, (("MK", "PC"), ()))
    return {"abms": [ABMS[k] for k in abms], "ipec": [IPEC[k] for k in ipec]}


def gaps_for(topics: list[str], level: str) -> list[Gap]:
    out = [TOPIC_GAPS[t] for t in topics if t in TOPIC_GAPS]
    if level in ("team_crisis",):
        out.append(TEAM_GAP)
    return out


def references_for(gaps: list[Gap], families: list[str], items: list[Item]) -> list[str]:
    keys: list[str] = []
    for k in [k for g in gaps for k in g.refs] + [k for f in families for k in DEVICE_REFS.get(f, ())] + \
            [k for i in items for k in i.refs] + ["inacsl"]:
        if k not in keys:
            keys.append(k)
    return [REFERENCES[k] for k in keys]


def is_eligible(scenario_id: str) -> bool:
    """Every tagged case except the sandbox is offered as an activity."""
    tags = CASE_TAGS.get(scenario_id)
    return case_format(scenario_id) != "sandbox" and (tags is None or tags.level != "start")
