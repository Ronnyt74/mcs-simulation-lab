"""Scenario rubrics: gold-standard critical actions with deterministic detectors.

Each item cites the guideline principle it rests on (ELSO, ISHLT, AHA/ACC-SCAI
cardiogenic shock). Statuses and evidence come only from the session log, so the
checklist is reproducible and an LLM cannot change it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.engine.event_logger import TREND_PERIOD_S, fmt_duration, fmt_t, is_suction_correction, is_venting_action

Result = tuple[str, list[str]]  # (status, evidence)
INOTROPE_DRUGS = ("dobutamine", "epinephrine")

ELSO_LV = "ELSO VA-ECMO guideline: recognise LV distension (no AV opening, rising PCWP, pulmonary oedema) and decompress the LV promptly (microaxial pump/IABP, inotropes, flow reduction)."
ELSO_LV_VENT = "ELSO VA-ECMO guideline / post-cardiotomy ECMO practice: a surgical LV vent (apex, RSPV or LA) joined to the venous line decompresses the LV; watch vent flow and the venous line, keep the line flowing (clot), and avoid over-venting an under-filled heart (suction, air entrainment at the purse-string)."
ELSO_HARLEQUIN = "ELSO: in femoral VA-ECMO with recovering LV and poor lung function, monitor right radial gases for differential hypoxaemia; optimise ventilation or reconfigure (V-AV / upper-body return)."
ELSO_VV = "ELSO VV-ECMO: rising pre-oxygenator saturation with falling SaO2 suggests recirculation; reduce flow / reposition cannulae; monitor membrane delta-P."
ISHLT_SUCTION = "ISHLT MCS guideline: suction from under-filling or malposition is treated by reducing pump speed/support, restoring preload and confirming position by echo."
ISHLT_HM3 = "ISHLT LVAD guideline: low flow/PI with suction calls for volume assessment and echo; rising power with falling flow suggests pump thrombosis needing anticoagulation review and escalation."
AHA_SHOCK = "AHA/ACC scientific statement on cardiogenic shock: early haemodynamic assessment, lactate trending and timely escalation of MCS."
IABP_TIMING = "IABP timing: inflate at the dicrotic notch, deflate just before systole; verify on the arterial waveform at 1:2."
IABP_LEAK = "IABP safety: a helium leak or blood in the gas line means balloon rupture; stop pumping, remove the balloon promptly (gas embolism and entrapment risk) and escalate haemodynamic support."
AHA_IABP = "AHA/SCAI cardiogenic shock: a malfunctioning or removed balloon in a patient who still needs support calls for escalation (inotropes or a higher-support device)."
ISHLT_RAMP = "2023 ISHLT MCS guideline: an echo-guided speed ramp study helps evaluate suspected pump malfunction or outflow obstruction and optimise speed (LV size, septal position, aortic valve opening)."
ISHLT_RV = "2023 ISHLT MCS guideline: early RV failure after LVAD implant is treated with inotropes, RV afterload reduction and careful volume management; avoid raising pump speed into suction."
ELSO_DO2 = "ELSO / shock physiology: on MCS a normal MAP does not mean adequate perfusion; track DO2 (flow x CaO2), SvO2 / O2 extraction and lactate, and restore delivery (flow, haemoglobin, oxygenation) when DO2I falls toward ~280 mL/min/m2 or extraction exceeds ~50%."
ELSO_HEMOLYSIS = "ELSO anticoagulation and haemolysis guidance: check plasma-free Hb / LDH when shear is suspected (microaxial pump suction, very negative ECMO drainage pressure, pump thrombus); pfHb > 40-50 mg/dL calls for correcting the cause."
ELSO_ANEMIA = "ELSO / transfusion practice on ECMO: transfuse red cells when anaemia limits O2 delivery (low DO2I, high extraction, rising lactate), not to a fixed number alone."
ISHLT_RV_MCS = "2023 ISHLT MCS guideline / SCAI: acute RV failure with low output despite inotropes is supported with a percutaneous RA-to-PA pump; titrate support to CVP, cardiac output and MAP and confirm position on imaging (placement signal, fluoroscopy)."
ISHLT_TVAD = "2023 ISHLT MCS guideline: on temporary centrifugal VADs, low flow with inflow chatter means under-filling (bleeding, tamponade, over-pumping); reduce speed, restore volume, image for tamponade and re-explore; keep RVAD flow at or below LVAD flow."
STS_TAMPONADE = "Post-cardiotomy care (STS / EACTS): rising filling pressures that equalise with falling device flow after cardiac surgery is tamponade until proven otherwise; re-explore promptly."
KDIGO_RRT = "KDIGO AKI guideline / ADQI consensus: start renal replacement therapy urgently for life-threatening hyperkalaemia, acidosis or fluid overload with oliguria that does not respond to diuretics; deliver an effluent dose of 20-25 mL/kg/h (prescribe a little more to allow for downtime)."
ELSO_CRRT = "ELSO / ECMO-CRRT practice: CRRT can run in line with the ECMO circuit (set the access/return alarm limits for positive pressures, never connect to a negative-pressure limb that can entrain air) or through its own catheter; remove fluid at a rate the circulation tolerates and watch MAP, CVP and ECMO flow."
CRRT_CIRCUIT = "CRRT circuit care: rising pre-filter pressure and TMP mean the filter is clotting; return the blood and change the set before it clots to avoid losing the circuit blood, and review anticoagulation (regional citrate or systemic heparin)."
PACING_MODE = "ACC/AHA/HRS bradycardia guideline (2018) and post-cardiotomy pacing practice: AV block after cardiac surgery is treated with temporary pacing through the epicardial wires; dual-chamber (DDD) pacing preserves AV synchrony and output better than VVI."
PACING_CAPTURE = "Temporary pacing safety (AACN / cardiac surgery practice): confirm capture on the ECG and pulse, check thresholds daily, set the output at least 2-3x the capture threshold; rising epicardial thresholds call for backup (transvenous wire)."
PACING_SENSING = "Temporary pacing troubleshooting: pauses without pacing spikes mean oversensing (noise, T waves): reduce sensitivity (raise the mV number) or pace asynchronously, and check the connections; spikes ignoring native beats mean undersensing."
SHOCK_PROFILE = ("SCAI / AHA cardiogenic shock and PA-catheter practice: phenotype shock with CO/CI, SVR and filling pressures "
                 "(cardiac power output, PAPi); thermodilution is invalid on VA-ECMO (and unreliable on VV-ECMO), where total "
                 "systemic flow is pump flow plus native output and SVR must use that total.")
SCAI_LAFA = ("SCAI/ACC/HFSA/STS expert consensus on percutaneous MCS (Rihal et al., 2015) and 2023 ISHLT MCS guideline: a transseptal "
             "LA-to-femoral artery pump needs an adequate RV and preload; sudden hypoxaemia with dark inflow blood and rising PCWP means "
             "the inflow cannula has slipped into the right atrium (right-to-left shunt): reduce pump flow and reposition under TEE / fluoroscopy.")
LAFA_LIMB = ("Large-bore femoral arterial access (SCAI / ELSO): monitor the cannulated limb (pulses, Doppler, NIRS) and place an antegrade "
             "distal perfusion catheter for ischaemia.")
LAFA_INFUSATE = ("LA-FA pump care: the heparinised infusate lubricates and cools the pump seal; an infusate alarm (high pressure = occlusion, "
                 "low pressure = empty bag / disconnection) must be fixed at once or clot forms in the pump housing.")
CRM = "Crisis resource management: closed-loop communication with explicit drug/parameter and target, shared mental model, escalation of unaddressed alarms."

REFERENCES = [
    "SCAI SHOCK Stage Classification Expert Consensus Update (Naidu et al., J Am Coll Cardiol 2022) and the SCAI quality-improvement tip on mechanical circulatory support in cardiogenic shock.",
    "EACTS/STS/AATS Guidelines on temporary mechanical circulatory support in adult cardiac surgery (Potapov et al., Eur J Cardiothorac Surg 2025).",
    "2025 ACC Concise Clinical Guidance on the evaluation and management of cardiogenic shock (Sinha et al., J Am Coll Cardiol 2025) and the 2025 ACC/AHA/ACEP/NAEMSP/SCAI acute coronary syndromes guideline.",
    "2018 ACC/AHA/HRS Guideline on the Evaluation and Management of Patients With Bradycardia and Cardiac Conduction Delay (Kusumoto et al., Circulation 2019).",
    "KDIGO Clinical Practice Guideline for Acute Kidney Injury (Kidney Int Suppl 2012) and ADQI consensus on CRRT prescription and delivery.",
    "ELSO Interim Guidelines for Venoarterial ECMO in Adult Cardiac Patients (Lorusso et al., ASAIO J 2021).",
    "ELSO Adult Respiratory Failure (VV-ECMO) Guideline (Tonna et al., ASAIO J 2021).",
    "2023 ISHLT Guidelines for Mechanical Circulatory Support (Saeed et al., J Heart Lung Transplant 2023).",
    "2015 SCAI/ACC/HFSA/STS Clinical Expert Consensus Statement on the Use of Percutaneous Mechanical Circulatory Support Devices in Cardiovascular Care (Rihal et al., J Am Coll Cardiol 2015).",
    "Contemporary Management of Cardiogenic Shock: AHA Scientific Statement (van Diepen et al., Circulation 2017) and SCAI SHOCK stage classification (2022 update).",
]


@dataclass(frozen=True)
class RubricItem:
    id: str
    action: str
    guideline: str
    owner: str  # physician | perfusionist | nursing
    domain: str
    evaluate: Callable[[dict, dict], Result]
    weight: float = 1.0


def _breach(log: dict, *keys: str) -> dict | None:
    eps = [b for b in log["breaches"] if b["key"] in keys]
    return min(eps, key=lambda b: b["onset_s"]) if eps else None


def _who(a: dict) -> str:
    actor = a.get("actor") or {}
    return actor.get("name", "unknown")


def _act_line(a: dict) -> str:
    parts = []
    for k, d in a["delta"].items():
        parts.append(f"{k} {d['from']}→{d['to']}" if d.get("from") is not None else f"{k} {d['to']}")
    cmd = a["command_type"] + (f" {a['command'].get('drug')}" if a["command"].get("drug") else "")
    return f"{a['t']} {_who(a)}: {cmd} ({', '.join(parts) or 'no params'})"


NOT_APPLICABLE_NOTE = "Not scored: the state this item judges never arose in this drill."
NO_WORK_NOTE = "Not scored: nothing was changed on the patient or the devices in this drill, so restraint earns no credit."


def _human_actions(log: dict) -> list[dict]:
    return [a for a in log.get("actions", []) if (a.get("actor") or {}).get("kind") != "system"]


def _engaged(log: dict) -> bool:
    """True when a human actually worked the case: changed something, or looked at something."""
    if _human_actions(log):
        return True
    return any((d.get("actor") or {}).get("kind") != "system" for d in log.get("diagnostics", []))


def _restraint(log: dict, lines: list[str]) -> Result:
    """Credit for not making a harmful move, but only for a team that worked the case."""
    return ("pass", list(lines)) if _engaged(log) else ("n/a", [*lines, NO_WORK_NOTE])


def _timed(metric: dict, onset_label: str, ok_s: float, late_s: float, log: dict, pred: Callable[[dict], bool]) -> Result:
    if not metric["applicable"]:
        return "n/a", [f"{onset_label} never occurred.", NOT_APPLICABLE_NOTE]
    ev = [f"{fmt_t(metric['onset_s'])} {onset_label}."]
    if metric["seconds"] is None:
        return "missed", ev + ["No corrective action before the drill ended."]
    act = next(a for a in log["actions"] if a["t_s"] == metric["action_s"] and pred(a))
    ev.append(_act_line(act) + f" after {fmt_duration(metric['seconds'])}.")
    if metric["seconds"] <= ok_s:
        return "pass", ev
    return ("partial" if metric["seconds"] <= late_s else "missed"), ev


def _resolved(keys: tuple[str, ...], label: str) -> Callable[[dict, dict], Result]:
    def ev(log: dict, m: dict) -> Result:
        eps = [b for b in log["breaches"] if b["key"] in keys]
        if not eps:
            return "n/a", [f"{label} did not occur.", NOT_APPLICABLE_NOTE]
        lines = [f"{b['onset']} {b['label']} began" + (f", resolved {b['resolved']}" if b["resolved"] else ", still active at the end") + "." for b in eps]
        if all(b["resolved_s"] is not None for b in eps):
            return "pass", lines
        return ("partial" if any(b["resolved_s"] is not None for b in eps) else "missed"), lines
    return ev


def _diagnostic_within(types: tuple[str, ...], keys: tuple[str, ...], ok_s: float, label: str) -> Callable[[dict, dict], Result]:
    def ev(log: dict, m: dict) -> Result:
        b = _breach(log, *keys)
        if b is None:
            return "n/a", [f"{label}: trigger state never occurred.", NOT_APPLICABLE_NOTE]
        d = next((x for x in log["diagnostics"] if x["type"] in types and x["t_s"] >= b["onset_s"] - 0.01), None)
        ev_ = [f"{b['onset']} {b['label']}."]
        if d is None:
            return "missed", ev_ + ["No " + "/".join(types).upper() + " check afterwards."]
        dt = d["t_s"] - b["onset_s"]
        ev_.append(f"{d['t']} {d['type'].upper()} by {d['actor'].get('name', '?')} ({fmt_duration(dt)} after onset).")
        return ("pass" if dt <= ok_s else "partial"), ev_
    return ev


def _no_fluid_during(keys: tuple[str, ...]) -> Callable[[dict, dict], Result]:
    def ev(log: dict, m: dict) -> Result:
        eps = [b for b in log["breaches"] if b["key"] in keys]
        boluses = [a for a in log["actions"] if a["command_type"] in ("administer_bolus",)
                   and any(b["onset_s"] <= a["t_s"] <= (b["resolved_s"] or 1e9) for b in eps)]
        if not eps:
            return "n/a", ["The LV never distended in this drill.", NOT_APPLICABLE_NOTE]
        if not boluses:
            return _restraint(log, ["No fluid bolus given while the LV was distended."])
        return "missed", [_act_line(a) + " while the LV was distended." for a in boluses]
    return ev


def _closed_loop(log: dict, m: dict) -> Result:
    c = m["closed_loop_compliance"]
    if not c["verbal_orders"]:
        return "n/a", ["No verbal orders recorded: the team did not use the closed-loop channel.", NOT_APPLICABLE_NOTE]
    ev = [f"{c['explicit_orders']}/{c['verbal_orders']} verbal orders named the drug/parameter and a target ({round(c['rate'] * 100)}%)."]
    ev += [f"Non-explicit: \"{t}\"" for t in c["non_explicit_examples"][:3]]
    return ("pass" if c["rate"] >= 0.8 else "partial" if c["rate"] >= 0.5 else "missed"), ev


def _no_ignored_alarms(log: dict, m: dict) -> Result:
    calls = [c for c in log["communications"] if c["kind"] == "callout"]
    if not calls:
        return _restraint(log, ["No critical alarm went 20 s without a response."])
    ev = [f"{c['t']} {c['actor']['name']} had to escalate: \"{c['text']}\"" for c in calls[:4]]
    if not _engaged(log):
        return "missed", ev + ["The alarm was never addressed: nothing was changed in this drill."]
    return ("partial" if len(calls) == 1 else "missed"), ev


def _setting_changed(command_type: str, label: str, pred: Callable[[dict], bool] = lambda a: True) -> Callable[[dict, dict], Result]:
    def ev(log: dict, m: dict) -> Result:
        acts = [a for a in log["actions"] if a["command_type"] == command_type and pred(a)]
        if not acts:
            return "missed", [f"No {label}."]
        return "pass", [_act_line(a) for a in acts[:3]]
    return ev


def _harlequin_fix(a: dict) -> bool:
    if a["command_type"] == "set_patient":
        return any(k in a["delta"] for k in ("ventilator_fio2", "peep"))
    if a["command_type"] == "set_ecmo":
        return (a["command"].get("venous_return_fraction") or 0) > 0
    return False


# ------------------------------------------------------------------ problem rubrics
def _lv(log: dict, m: dict) -> Result:
    return _timed(m["time_to_lv_venting"], "LV distension (aortic valve closed / PCWP > 25)", 180, 420, log, is_venting_action)


def _suction_fix(log: dict, m: dict) -> Result:
    return _timed(m["time_to_suction_correction"], "Microaxial pump suction", 120, 300, log, is_suction_correction)


LV_DISTENSION = [
    RubricItem("lv_recognise", "Confirm LV distension with echo or a gas within 2 min", ELSO_LV, "physician", "Hemodynamic Recognition",
               _diagnostic_within(("tee", "abg"), ("aortic_valve_closed", "pcwp_high"), 120, "LV distension")),
    RubricItem("lv_vent", "Vent / unload the LV within 3 min (microaxial pump or surgical vent, inotrope, flow or afterload reduction)", ELSO_LV, "physician",
               "Device & Circuit Management", _lv),
    RubricItem("lv_no_fluid", "Avoid fluid boluses while the LV is distended", ELSO_LV, "nursing", "Safety & Complications Avoidance",
               _no_fluid_during(("aortic_valve_closed", "pcwp_high"))),
    RubricItem("lv_resolved", "Restore aortic valve opening / PCWP below 25", ELSO_LV, "perfusionist", "Device & Circuit Management",
               _resolved(("aortic_valve_closed", "pcwp_high"), "LV distension")),
]
SUCTION = [
    RubricItem("suction_fix", "Reduce P-level or restore preload within 2 min of suction", ISHLT_SUCTION, "nursing",
               "Device & Circuit Management", _suction_fix),
    RubricItem("suction_echo", "Check LV filling and pump position on echo", ISHLT_SUCTION, "physician", "Hemodynamic Recognition",
               _diagnostic_within(("tee",), ("impella_suction",), 180, "Suction")),
    RubricItem("suction_no_escalation", "Do not escalate the P-level during suction", ISHLT_SUCTION, "nursing", "Safety & Complications Avoidance",
               lambda log, m: _no_p_up_in_suction(log)),
    RubricItem("suction_resolved", "Suction resolved and flow restored", ISHLT_SUCTION, "nursing", "Device & Circuit Management",
               _resolved(("impella_suction",), "Suction")),
]
HARLEQUIN = [
    RubricItem("harlequin_gas", "Right radial gas to detect differential hypoxaemia", ELSO_HARLEQUIN, "physician", "Hemodynamic Recognition",
               _diagnostic_within(("abg",), ("harlequin_hypoxemia",), 180, "Upper-body hypoxaemia")),
    RubricItem("harlequin_fix", "Raise ventilator FiO2/PEEP or convert to V-AV", ELSO_HARLEQUIN, "physician", "Device & Circuit Management",
               lambda log, m: _any_action(log, _harlequin_fix, "ventilator FiO2/PEEP or V-AV change")),
    RubricItem("harlequin_resolved", "Upper-body saturation restored", ELSO_HARLEQUIN, "perfusionist", "Device & Circuit Management",
               _resolved(("harlequin_hypoxemia",), "Harlequin hypoxaemia")),
]
VV = [
    RubricItem("vv_circuit", "Circuit check (pre/post saturations, delta-P)", ELSO_VV, "perfusionist", "Hemodynamic Recognition",
               lambda log, m: ("pass", [f"{d['t']} circuit check by {d['actor'].get('name')}" for d in log["diagnostics"] if d["type"] == "circuit"][:2])
               if any(d["type"] == "circuit" for d in log["diagnostics"]) else ("missed", ["No circuit check."])),
    RubricItem("vv_adjust", "Adjust flow / sweep for recirculation", ELSO_VV, "perfusionist", "Device & Circuit Management",
               _setting_changed("set_ecmo", "ECMO adjustment")),
    RubricItem("vv_membrane", "Recognise membrane failure (delta-P > 50)", ELSO_VV, "perfusionist", "Safety & Complications Avoidance",
               _resolved(("delta_p_high",), "Membrane delta-P rise")),
]
IABP = [
    RubricItem("iabp_timing", "Correct inflation/deflation timing", IABP_TIMING, "nursing", "Device & Circuit Management",
               _setting_changed("set_iabp", "IABP timing change",
                                lambda a: "inflate_offset_ms" in a["delta"] or "deflate_offset_ms" in a["delta"])),
    RubricItem("iabp_leak", "Stop pumping / remove balloon after a helium leak", IABP_TIMING, "nursing", "Safety & Complications Avoidance",
               lambda log, m: _helium(log)),
]
HM3 = [
    RubricItem("hm3_assess", "Assess volume / echo for low flow", ISHLT_HM3, "physician", "Hemodynamic Recognition",
               _diagnostic_within(("tee", "abg"), ("hm3_low_flow", "map_low"), 180, "Low flow")),
    RubricItem("hm3_treat", "Treat the cause (volume, anticoagulation, speed review)", ISHLT_HM3, "nursing", "Device & Circuit Management",
               lambda log, m: _any_action(log, lambda a: a["command_type"] in ("administer_bolus", "set_infusion", "set_heartmate3"),
                                          "volume, heparin or LVAD speed change")),
    RubricItem("hm3_resolved", "Low-flow state resolved", ISHLT_HM3, "physician", "Device & Circuit Management",
               _resolved(("hm3_low_flow", "map_low"), "Low flow / hypotension")),
]
GENERIC = [
    RubricItem("shock_assess", "Early haemodynamic assessment after a critical alarm", AHA_SHOCK, "physician", "Hemodynamic Recognition",
               _diagnostic_within(("abg", "tee", "circuit"), ("map_low", "pcwp_high", "aortic_valve_closed", "impella_suction",
                                                          "harlequin_hypoxemia", "hm3_low_flow", "delta_p_high", "iabp_helium_leak"), 120, "Critical alarm")),
    RubricItem("shock_map", "Hypotension (MAP < 55) corrected", AHA_SHOCK, "physician", "Safety & Complications Avoidance",
               _resolved(("map_low",), "Hypotension")),
]
TEAM = [
    RubricItem("crm_closed_loop", "Closed-loop orders (drug/parameter + target) at least 80% of the time", CRM, "physician",
               "Crisis Resource Management & Closed-Loop Communication", _closed_loop),
    RubricItem("crm_alarms", "No critical alarm left unaddressed until escalated", CRM, "nursing",
               "Crisis Resource Management & Closed-Loop Communication", _no_ignored_alarms),
]


def _any_action(log: dict, pred: Callable[[dict], bool], label: str) -> Result:
    acts = [a for a in log["actions"] if pred(a) and (a.get("actor") or {}).get("kind") != "system"]
    return ("pass", [_act_line(a) for a in acts[:3]]) if acts else ("missed", [f"No {label}."])


def _no_p_up_in_suction(log: dict) -> Result:
    eps = [b for b in log["breaches"] if b["key"] == "impella_suction"]
    bad = [a for a in log["actions"] if a["command_type"] == "set_impella"
           and (a["delta"].get("p_level", {}).get("to") or 0) > (a["delta"].get("p_level", {}).get("from") or 99)
           and any(b["onset_s"] <= a["t_s"] <= (b["resolved_s"] or 1e9) for b in eps)]
    if not eps:
        return "n/a", ["No suction episode occurred in this drill.", NOT_APPLICABLE_NOTE]
    if not bad:
        return _restraint(log, ["P-level never increased during suction."])
    return "missed", [_act_line(a) + " during suction." for a in bad]


def _helium(log: dict) -> Result:
    """The console stops pumping by itself on gas loss; the team must remove the balloon."""
    b = _breach(log, "iabp_helium_leak")
    if b is None:
        return "n/a", ["No helium leak occurred.", NOT_APPLICABLE_NOTE]
    after = [a for a in log["actions"] if a["t_s"] >= b["onset_s"] - 0.01]
    removal = next((a for a in after if a["command_type"] == "remove_device" and a["command"].get("device") == "iabp"), None)
    standby = next((a for a in after if a["command_type"] == "set_iabp" and a["command"].get("pumping") is False), None)
    if removal is None:
        if standby is not None:
            return "partial", [f"{b['onset']} helium leak.", _act_line(standby) + "; balloon left in place."]
        return "missed", [f"{b['onset']} helium leak; balloon never removed."]
    dt = removal["t_s"] - b["onset_s"]
    return ("pass" if dt <= 60 else "partial"), [f"{b['onset']} helium leak.", _act_line(removal) + f" after {fmt_duration(dt)}."]


def _ratio_check(log: dict, m: dict) -> Result:
    b = _breach(log, "iabp_timing_error")
    if b is None:
        return "n/a", ["No timing error occurred.", NOT_APPLICABLE_NOTE]
    a = next((a for a in log["actions"] if a["command_type"] == "set_iabp" and a["command"].get("ratio") == 2 and a["t_s"] >= b["onset_s"] - 0.01), None)
    if a is None:
        return "missed", [f"{b['onset']} timing error; never switched to 1:2 to compare assisted and unassisted beats."]
    dt = a["t_s"] - b["onset_s"]
    return ("pass" if dt <= 120 else "partial"), [f"{b['onset']} timing error.", _act_line(a) + f" after {fmt_duration(dt)}."]


def _timing_fixed(log: dict, m: dict) -> Result:
    t = m["time_to_iabp_timing_correction"]
    if not t["applicable"]:
        return "n/a", ["No timing error occurred.", NOT_APPLICABLE_NOTE]
    b = _breach(log, "iabp_timing_error")
    ev = [f"{fmt_t(t['onset_s'])} inflation/deflation off the landmarks (worst offset {b['worst'] if b else '?'} ms)."]
    fixes = [_act_line(a) for a in log["actions"] if a["command_type"] == "set_iabp" and
             ("inflate_offset_ms" in a["delta"] or "deflate_offset_ms" in a["delta"])][:3]
    if t["seconds"] is None:
        return "missed", ev + fixes + ["Timing still wrong at the end of the drill."]
    ev += fixes + [f"Waveform correct at {fmt_t(t['action_s'])} ({fmt_duration(t['seconds'])})."]
    return ("pass" if t["seconds"] <= 180 else "partial" if t["seconds"] <= 420 else "missed"), ev


def _escalate_after_leak(log: dict, m: dict) -> Result:
    b = _breach(log, "iabp_helium_leak")
    if b is None:
        return "n/a", ["No helium leak occurred.", NOT_APPLICABLE_NOTE]

    def esc(a: dict) -> bool:
        if a["command_type"] in ("insert_impella", "insert_iabp"):
            return True
        if a["command_type"] == "set_infusion":
            f, t = (a["delta"].get("rate") or {}).get("from"), (a["delta"].get("rate") or {}).get("to")
            return t is not None and (f or 0) < t
        return False
    a = next((a for a in log["actions"] if a["t_s"] >= b["onset_s"] - 0.01 and esc(a)), None)
    calls = [c for c in log["communications"] if c["t_s"] >= b["onset_s"] and c["kind"] == "order"
             and any(w in c["text"].lower() for w in ("impella", "escalat", "call", "shock team", "surgeon", "cath"))]
    if a is not None:
        dt = a["t_s"] - b["onset_s"]
        return ("pass" if dt <= 180 else "partial"), [f"{b['onset']} balloon lost.", _act_line(a) + f" after {fmt_duration(dt)}."]
    if calls:
        return "partial", [f"{b['onset']} balloon lost.", f"{calls[0]['t']} \"{calls[0]['text']}\" (verbal escalation, no support change)."]
    return "missed", [f"{b['onset']} balloon lost; support never escalated."]


def _ramp_done(log: dict, m: dict) -> Result:
    b = _breach(log, "hm3_low_flow", "hm3_suction")
    if b is None:
        return "n/a", ["Low-flow state never occurred.", NOT_APPLICABLE_NOTE]
    r = next((d for d in log["diagnostics"] if d["type"] == "ramp" and d["t_s"] >= b["onset_s"] - 0.01), None)
    if r is None:
        return "missed", [f"{b['onset']} {b['label']}; no speed ramp study."]
    dt = r["t_s"] - b["onset_s"]
    return ("pass" if dt <= 300 else "partial"), [f"{b['onset']} {b['label']}.", f"{r['t']} speed ramp started by {r['actor'].get('name', '?')} ({fmt_duration(dt)} after onset)."]


def _no_speed_up(log: dict, m: dict) -> Result:
    eps = [b for b in log["breaches"] if b["key"] in ("hm3_low_flow", "hm3_suction")]
    bad = [a for a in log["actions"] if a["command_type"] == "set_heartmate3" and not a["command"].get("speed_ramp")
           and (a["delta"].get("speed_rpm", {}).get("to") or 0) > (a["delta"].get("speed_rpm", {}).get("from") or 1e9)
           and any(b["onset_s"] <= a["t_s"] <= (b["resolved_s"] or 1e9) for b in eps)]
    if not bad:
        return _restraint(log, ["Pump speed never raised while preload-limited."])
    return "missed", [_act_line(a) + " while the pump was preload-limited." for a in bad]


def _rv_support(log: dict, m: dict) -> Result:
    b = _breach(log, "hm3_low_flow", "hm3_suction", "map_low")
    if b is None:
        return "n/a", ["No low-output state occurred.", NOT_APPLICABLE_NOTE]
    after = [a for a in log["actions"] if a["t_s"] >= b["onset_s"] - 0.01 and (a.get("actor") or {}).get("kind") != "system"]
    ino = next((a for a in after if a["command_type"] == "set_infusion" and a["command"].get("drug") in ("dobutamine", "epinephrine")
                and ((a["delta"].get("rate") or {}).get("to") or 0) > ((a["delta"].get("rate") or {}).get("from") or 0)), None)
    other = next((a for a in after if a["command_type"] in ("administer_bolus",) or
                  (a["command_type"] == "set_heartmate3" and (a["delta"].get("speed_rpm", {}).get("to") or 1e9) < (a["delta"].get("speed_rpm", {}).get("from") or 0))), None)
    if ino is not None:
        dt = ino["t_s"] - b["onset_s"]
        return ("pass" if dt <= 300 else "partial"), [f"{b['onset']} {b['label']}.", _act_line(ino) + f" after {fmt_duration(dt)}."]
    if other is not None:
        return "partial", [f"{b['onset']} {b['label']}.", _act_line(other) + " (no inotropic RV support)."]
    return "missed", [f"{b['onset']} {b['label']}; no RV support, volume or speed reduction."]


IABP_PRESET = [
    RubricItem("iabp_ratio", "Switch to 1:2 to read assisted vs unassisted beats", IABP_TIMING, "nursing", "Hemodynamic Recognition", _ratio_check),
    RubricItem("iabp_timing_fix", "Correct early inflation / late deflation within 3 min", IABP_TIMING, "nursing", "Device & Circuit Management", _timing_fixed),
    RubricItem("iabp_leak", "Remove the balloon within 60 s of a helium leak", IABP_LEAK, "physician", "Safety & Complications Avoidance", lambda log, m: _helium(log)),
    RubricItem("iabp_escalate", "Escalate support after losing the balloon", AHA_IABP, "physician", "Device & Circuit Management", _escalate_after_leak),
]
HM3_PRESET = [
    RubricItem("hm3_assess", "Echo / gas within 3 min of low flow", ISHLT_HM3, "physician", "Hemodynamic Recognition",
               _diagnostic_within(("tee", "abg"), ("hm3_low_flow", "hm3_suction", "map_low"), 180, "Low flow")),
    RubricItem("hm3_ramp", "Echo-guided speed ramp to tell RV failure / tamponade from graft obstruction", ISHLT_RAMP, "physician",
               "Hemodynamic Recognition", _ramp_done),
    RubricItem("hm3_no_speed_up", "Do not raise pump speed while preload-limited", ISHLT_RV, "nursing", "Safety & Complications Avoidance", _no_speed_up),
    RubricItem("hm3_rv_support", "Support the RV (inotrope) and correct preload", ISHLT_RV, "physician", "Device & Circuit Management", _rv_support),
    RubricItem("hm3_resolved", "Low-flow state resolved", ISHLT_HM3, "physician", "Device & Circuit Management",
               _resolved(("hm3_low_flow",), "Low flow")),
]

def _rp_escalated(log: dict, m: dict) -> Result:
    b = _breach(log, "map_low", "do2_critical")
    if b is None:
        return "n/a", ["No low-output state occurred.", NOT_APPLICABLE_NOTE]
    def up(a: dict) -> bool:
        if a["command_type"] == "set_impella" and a["command"].get("device") == "impella_rp":
            d = a["delta"].get("p_level") or {}
            return (d.get("to") or 0) > (d.get("from") or 99)
        return a["command_type"] == "set_infusion" and a["command"].get("drug") in INOTROPE_DRUGS and \
            ((a["delta"].get("rate") or {}).get("to") or 0) > ((a["delta"].get("rate") or {}).get("from") or 0)
    act = next((a for a in log["actions"] if a["t_s"] >= b["onset_s"] - 0.01 and up(a)), None)
    if act is None:
        return "missed", [f"{b['onset']} {b['label']}; right-sided microaxial pump support / RV inotropy never increased."]
    dt = act["t_s"] - b["onset_s"]
    return ("pass" if dt <= 180 else "partial"), [f"{b['onset']} {b['label']}.", _act_line(act) + f" after {fmt_duration(dt)}."]


def _rp_repositioned(log: dict, m: dict) -> Result:
    b = _breach(log, "impella_rp_malposition")
    if b is None:
        return "n/a", ["Right-sided microaxial pump never migrated.", NOT_APPLICABLE_NOTE]
    fix = next((a for a in log["actions"] if a["t_s"] >= b["onset_s"] - 0.01 and a["command_type"] == "set_impella"
                and a["command"].get("device") == "impella_rp" and a["command"].get("position") == "correct"), None)
    if fix is None:
        return "missed", [f"{b['onset']} right-sided microaxial pump outlet fell back into the RV; never repositioned."]
    dt = fix["t_s"] - b["onset_s"]
    return ("pass" if dt <= 180 else "partial"), [f"{b['onset']} right-sided microaxial pump outlet fell back into the RV.", _act_line(fix) + f" after {fmt_duration(dt)}."]


def _no_tvad_speed_up(log: dict, m: dict) -> Result:
    eps = [b for b in log["breaches"] if b["key"] in ("tvad_suction",)]
    bad = [a for a in log["actions"] if a["command_type"] == "set_temporary_vad"
           and (a["delta"].get("speed_rpm", {}).get("to") or 0) > (a["delta"].get("speed_rpm", {}).get("from") or 1e9)
           and any(b["onset_s"] <= a["t_s"] <= (b["resolved_s"] or 1e9) for b in eps)]
    if not bad:
        return _restraint(log, ["Pump speed never raised during inflow chatter."])
    return "missed", [_act_line(a) + " during inflow chatter." for a in bad]


def _tvad_volume(log: dict, m: dict) -> Result:
    b = _breach(log, "tvad_suction")
    if b is None:
        return "n/a", ["No inflow chatter occurred.", NOT_APPLICABLE_NOTE]
    act = next((a for a in log["actions"] if a["t_s"] >= b["onset_s"] - 0.01 and (a.get("actor") or {}).get("kind") != "system"
                and (a["command_type"] in ("transfuse_blood_product", "administer_bolus") or
                     (a["command_type"] == "set_temporary_vad" and (a["delta"].get("speed_rpm", {}).get("to") or 1e9) < (a["delta"].get("speed_rpm", {}).get("from") or 0)))), None)
    if act is None:
        return "missed", [f"{b['onset']} inflow chatter; no volume, blood or speed reduction."]
    dt = act["t_s"] - b["onset_s"]
    return ("pass" if dt <= 180 else "partial"), [f"{b['onset']} inflow chatter.", _act_line(act) + f" after {fmt_duration(dt)}."]


def _tamponade_relieved(log: dict, m: dict) -> Result:
    b = _breach(log, "tamponade")
    if b is None:
        return "n/a", ["No tamponade occurred.", NOT_APPLICABLE_NOTE]
    act = next((a for a in log["actions"] if a["t_s"] >= b["onset_s"] - 0.01 and a["command_type"] == "relieve_tamponade"), None)
    if act is None:
        return "missed", [f"{b['onset']} tamponade; re-exploration never called."]
    dt = act["t_s"] - b["onset_s"]
    return ("pass" if dt <= 240 else "partial"), [f"{b['onset']} tamponade.", _act_line(act) + f" after {fmt_duration(dt)}."]


def _la_fa_fixed(log: dict, m: dict) -> Result:
    b = _breach(log, "la_fa_malposition")
    if b is None:
        return "n/a", ["The transseptal cannula never migrated.", NOT_APPLICABLE_NOTE]
    acts = [a for a in log["actions"] if a["t_s"] >= b["onset_s"] - 0.01 and a["command_type"] == "set_temporary_vad"]
    down = next((a for a in acts if (a["delta"].get("speed_rpm", {}).get("to") or 1e9) < (a["delta"].get("speed_rpm", {}).get("from") or 0)), None)
    fix = next((a for a in acts if a["command"].get("reposition")), None)
    ev = [f"{b['onset']} transseptal cannula slipped into the right atrium."]
    if down is not None:
        ev.append(_act_line(down) + f" after {fmt_duration(down['t_s'] - b['onset_s'])} (limits the shunt).")
    if fix is None:
        return "missed", ev + ["Cannula never readvanced into the left atrium."]
    dt = fix["t_s"] - b["onset_s"]
    ev.append(_act_line(fix) + f" after {fmt_duration(dt)}.")
    return ("pass" if dt <= 180 and down is not None else "partial"), ev


def _la_fa_dpc(log: dict, m: dict) -> Result:
    b = _breach(log, "limb_ischemia")
    if b is None:
        return "n/a", ["Cannulated-leg NIRS stayed above 45%.", NOT_APPLICABLE_NOTE]
    act = next((a for a in log["actions"] if a["t_s"] >= b["onset_s"] - 60 and a["command_type"] == "set_temporary_vad"
                and a["command"].get("distal_perfusion")), None)
    if act is None:
        return "missed", [f"{b['onset']} cannulated-leg NIRS below 45%; no distal perfusion catheter."]
    dt = max(0.0, act["t_s"] - b["onset_s"])
    return ("pass" if dt <= 180 else "partial"), [f"{b['onset']} cannulated-leg NIRS below 45%.", _act_line(act) + f" after {fmt_duration(dt)}."]


def _la_fa_infusate_fixed(log: dict, m: dict) -> Result:
    b = _breach(log, "la_fa_infusate")
    if b is None:
        return "n/a", ["No infusate alarm.", NOT_APPLICABLE_NOTE]
    act = next((a for a in log["actions"] if a["t_s"] >= b["onset_s"] - 0.01 and a["command_type"] == "set_temporary_vad"
                and a["command"].get("infusate_action")), None)
    if act is None:
        return "missed", [f"{b['onset']} infusate alarm; never cleared."]
    dt = act["t_s"] - b["onset_s"]
    return ("pass" if dt <= 120 else "partial"), [f"{b['onset']} infusate alarm.", _act_line(act) + f" after {fmt_duration(dt)}."]


RP_PRESET = [
    RubricItem("rp_assess", "Echo / gas within 3 min of low output", ISHLT_RV_MCS, "physician", "Hemodynamic Recognition",
               _diagnostic_within(("tee", "abg", "circuit"), ("map_low", "do2_critical"), 180, "Low output")),
    RubricItem("rp_escalate", "Increase right-sided support (right-sided microaxial pump P-level or RV inotrope) within 3 min", ISHLT_RV_MCS, "physician",
               "Device & Circuit Management", _rp_escalated),
    RubricItem("rp_check_position", "Check the placement signal / imaging within 2 min of RP migration", ISHLT_RV_MCS, "nursing", "Hemodynamic Recognition",
               _diagnostic_within(("tee", "circuit"), ("impella_rp_malposition",), 120, "Right-sided microaxial pump migration")),
    RubricItem("rp_reposition", "Reposition the right-sided microaxial pump outlet into the PA", ISHLT_RV_MCS, "physician", "Device & Circuit Management", _rp_repositioned),
    RubricItem("rp_suction", "Right-sided microaxial pump suction resolved", ISHLT_SUCTION, "nursing", "Safety & Complications Avoidance",
               _resolved(("impella_rp_suction",), "Right-sided microaxial pump suction")),
]
TVAD_PRESET = [
    RubricItem("tvad_assess", "Echo / console check within 2 min of inflow chatter", ISHLT_TVAD, "physician", "Hemodynamic Recognition",
               _diagnostic_within(("tee", "circuit"), ("tvad_suction",), 120, "Inflow chatter")),
    RubricItem("tvad_preload", "Restore preload (blood / volume) or lower speed within 3 min of chatter", ISHLT_TVAD, "perfusionist",
               "Device & Circuit Management", _tvad_volume),
    RubricItem("tvad_no_speed_up", "Do not raise pump speed during inflow chatter", ISHLT_TVAD, "perfusionist", "Safety & Complications Avoidance", _no_tvad_speed_up),
    RubricItem("tvad_tamponade_echo", "Echo within 2 min of tamponade physiology", STS_TAMPONADE, "physician", "Hemodynamic Recognition",
               _diagnostic_within(("tee",), ("tamponade",), 120, "Tamponade")),
    RubricItem("tvad_reexplore", "Call for re-exploration within 4 min of tamponade", STS_TAMPONADE, "physician", "Safety & Complications Avoidance",
               _tamponade_relieved),
]

def _is_vent_restore(a: dict) -> bool:
    return (a["command_type"] == "set_lv_vent" and a["command"].get("action") in ("flush", "revise")) or a["command_type"] == "insert_impella"


def _vent_restored(log: dict, m: dict) -> Result:
    b = _breach(log, "lv_vent_low_flow")
    if b is None:
        return "n/a", ["Vent flow never fell.", NOT_APPLICABLE_NOTE]
    act = next((a for a in log["actions"] if a["t_s"] >= b["onset_s"] - 0.01 and _is_vent_restore(a)
                and (a.get("actor") or {}).get("kind") != "system"), None)
    if act is None:
        return "missed", [f"{b['onset']} low vent flow; the vent line was never flushed or revised and no microaxial pump was placed."]
    dt = act["t_s"] - b["onset_s"]
    return ("pass" if dt <= 180 else "partial"), [f"{b['onset']} low vent flow.", _act_line(act) + f" after {fmt_duration(dt)}."]


def _vent_suction_fixed(log: dict, m: dict) -> Result:
    b = _breach(log, "lv_vent_suction")
    if b is None:
        return "n/a", ["No vent suction occurred.", NOT_APPLICABLE_NOTE]
    def fix(a: dict) -> bool:
        if a["command_type"] == "set_lv_vent":
            d = a["delta"].get("open_pct") or {}
            return d.get("to") is not None and d["to"] < (d.get("from") if d.get("from") is not None else 101)
        return a["command_type"] in ("transfuse_blood_product", "administer_bolus") or \
            (a["command_type"] == "set_ecmo" and ((a["delta"].get("rpm") or {}).get("to") or 1e9) < ((a["delta"].get("rpm") or {}).get("from") or 0))
    act = next((a for a in log["actions"] if a["t_s"] >= b["onset_s"] - 0.01 and fix(a) and (a.get("actor") or {}).get("kind") != "system"), None)
    if act is None:
        return "missed", [f"{b['onset']} vent suction; the vent was never turned down and no volume was given."]
    dt = act["t_s"] - b["onset_s"]
    return ("pass" if dt <= 60 else "partial"), [f"{b['onset']} vent suction.", _act_line(act) + f" after {fmt_duration(dt)}."]


def _no_circuit_air(log: dict, m: dict) -> Result:
    b = _breach(log, "circuit_air")
    if b is None:
        return "n/a", ["No air reached the circuit.", NOT_APPLICABLE_NOTE]
    return "missed", [f"{b['onset']} air entrained into the circuit (pump air-locked)" + (f", de-aired {b['resolved']}." if b["resolved"] else ", never de-aired.")]


VENT_PRESET = [
    RubricItem("vent_check", "Check the circuit / echo within 2 min of falling vent flow", ELSO_LV_VENT, "perfusionist", "Hemodynamic Recognition",
               _diagnostic_within(("tee", "circuit"), ("lv_vent_low_flow", "pcwp_high"), 120, "Vent failure")),
    RubricItem("vent_restore", "Flush or revise the vent line (or add a microaxial pump) within 3 min", ELSO_LV_VENT, "physician",
               "Device & Circuit Management", _vent_restored),
    RubricItem("vent_lv_resolved", "LV decompressed again (PCWP below 25, vent flowing)", ELSO_LV_VENT, "perfusionist", "Device & Circuit Management",
               _resolved(("lv_vent_low_flow", "pcwp_high"), "Vent failure / LV distension")),
    RubricItem("vent_suction_fix", "Turn the vent down or give volume within 1 min of vent suction", ELSO_LV_VENT, "perfusionist",
               "Safety & Complications Avoidance", _vent_suction_fixed),
    RubricItem("vent_no_air", "No air entrained at the vent site", ELSO_LV_VENT, "perfusionist", "Safety & Complications Avoidance", _no_circuit_air),
]

LAFA_PRESET = [
    RubricItem("lafa_suction_check", "Echo / console check within 2 min of LA suction (inflow chatter)", SCAI_LAFA, "physician", "Hemodynamic Recognition",
               _diagnostic_within(("tee", "circuit"), ("tvad_suction",), 120, "LA suction")),
    RubricItem("lafa_preload", "Restore preload (blood / volume) or lower speed within 3 min of LA suction", SCAI_LAFA, "perfusionist",
               "Device & Circuit Management", lambda log, m: _tvad_volume(log, m)),
    RubricItem("lafa_no_speed_up", "Never raise pump speed during inflow chatter", SCAI_LAFA, "perfusionist", "Safety & Complications Avoidance",
               lambda log, m: _no_tvad_speed_up(log, m)),
    RubricItem("lafa_migration_recognised", "Gas, echo or console check within 2 min of the sudden desaturation", SCAI_LAFA, "physician",
               "Hemodynamic Recognition", _diagnostic_within(("abg", "tee", "circuit", "cxr"), ("la_fa_malposition",), 120, "Cannula migration")),
    RubricItem("lafa_migration_fixed", "Turn the pump down and readvance the transseptal cannula into the LA within 3 min", SCAI_LAFA, "physician",
               "Device & Circuit Management", _la_fa_fixed),
    RubricItem("lafa_limb", "Distal perfusion catheter within 3 min of leg ischaemia", LAFA_LIMB, "nursing", "Safety & Complications Avoidance", _la_fa_dpc),
    RubricItem("lafa_infusate", "Clear the infusate line / hang a new bag within 2 min of the alarm", LAFA_INFUSATE, "perfusionist",
               "Device & Circuit Management", _la_fa_infusate_fixed),
]

SCENARIO_RUBRICS: dict[str, list[RubricItem]] = {
    "ecpella_shock": LV_DISTENSION,
    "cs_va_ecmo_lv_distension": LV_DISTENSION,
    "preset_va_ecmo_lv_distension": LV_DISTENSION,
    "ecpella_suction": SUCTION,
    "preset_impella_suction": SUCTION,
    "harlequin_lv_recovery": HARLEQUIN,
    "preset_harlequin": HARLEQUIN,
    "vv_ecmo_recirculation": VV,
    "iabp_timing": IABP,
    "hm3_low_flow": HM3,
    "hm3_pump_thrombosis": HM3,
    "preset_iabp_timing_helium": IABP_PRESET,
    "preset_hm3_low_flow": HM3_PRESET,
    "preset_rv_failure_impella_rp": RP_PRESET,
    "preset_temporary_bivad_bleeding": TVAD_PRESET,
    "preset_central_ecmo_lv_vent": VENT_PRESET,
    "preset_la_fa_vad_shock": LAFA_PRESET,
}

# Gold-standard action used for the "what-if" replay when a problem was handled late or not at all.
# (breach keys, metric key or None, builder(state at onset) -> list of command dicts, metric to compare, higher_is_better)
GOLD: dict[str, tuple[tuple[str, ...], str | None, Callable[[dict], list[dict]], str, bool]] = {
    "lv": (("aortic_valve_closed", "pcwp_high"), "time_to_lv_venting",
           lambda s: [{"type": "set_impella", "p_level": min(9, (s.get("impella_p") or 2) + 3)}] if s.get("impella_p") is not None
           else [{"type": "insert_impella", "model": "CP", "p_level": 5}], "pcwp", False),
    "suction": (("impella_suction",), "time_to_suction_correction",
                lambda s: [{"type": "set_impella", "p_level": max(2, (s.get("impella_p") or 5) - 3)},
                           {"type": "administer_bolus", "fluid": "crystalloid", "ml": 500}], "total_flow", True),
    "harlequin": (("harlequin_hypoxemia",), None,
                  lambda s: [{"type": "set_patient", "ventilator_fio2": 1.0, "peep": 12}], "spo2", True),
    "iabp_timing": (("iabp_timing_error",), "time_to_iabp_timing_correction",
                    lambda s: [{"type": "set_iabp", "inflate_offset_ms": 0, "deflate_offset_ms": 0}], "pcwp", False),
    "hm3_rv": (("hm3_low_flow", "hm3_suction"), "time_to_suction_correction",
               lambda s: [{"type": "set_infusion", "drug": "epinephrine", "rate": max(0.05, (s.get("epi") or 0) + 0.05)},
                          {"type": "set_heartmate3", "speed_rpm": max(4800, (s.get("hm3_speed") or 5400) - 200)}], "total_flow", True),
    "rp": (("impella_rp_malposition",), None,
           lambda s: [{"type": "set_impella", "device": "impella_rp", "position": "correct"}], "total_flow", True),
    "tvad": (("tamponade",), None,
             lambda s: [{"type": "relieve_tamponade", "method": "surgical_reexploration"}], "map", True),
    "la_fa": (("la_fa_malposition",), None,
              lambda s: [{"type": "set_temporary_vad", "vad": "lvad", "speed_rpm": 4000}, {"type": "set_temporary_vad", "vad": "lvad", "reposition": True}],
              "spo2", True),
    "lv_vent": (("lv_vent_low_flow",), None, lambda s: [{"type": "set_lv_vent", "action": "revise"}], "pcwp", False),
    "pacing": (("bradycardia",), None,
               lambda s: [{"type": "set_pacemaker", "mode": "DDD", "v_output_ma": 20, "v_sensitivity_mv": 5}], "map", True),
    "hypotension": (("map_low",), None,
                    lambda s: [{"type": "set_infusion", "drug": "norepinephrine", "rate": max(0.1, (s.get("norepi") or 0) + 0.1)}], "map", True),
}
SCENARIO_GOLD = {
    "ecpella_shock": "lv", "cs_va_ecmo_lv_distension": "lv", "preset_va_ecmo_lv_distension": "lv",
    "ecpella_suction": "suction", "preset_impella_suction": "suction",
    "harlequin_lv_recovery": "harlequin", "preset_harlequin": "harlequin",
    "iabp_timing": "iabp_timing", "preset_iabp_timing_helium": "iabp_timing",
    "hm3_low_flow": "hm3_rv", "preset_hm3_low_flow": "hm3_rv",
    "preset_rv_failure_impella_rp": "rp", "preset_temporary_bivad_bleeding": "tvad",
    "preset_pacing_post_cardiotomy": "pacing",
    "preset_central_ecmo_lv_vent": "lv_vent",
    "preset_la_fa_vad_shock": "la_fa",
}


# ------------------------------------------------------------------ oxygen delivery & laboratory items (Prompt 10)
def _labs_after(log: dict, start: float, kinds: tuple[str, ...], panels: tuple[str, ...] | None = None) -> dict | None:
    return next((d for d in log["diagnostics"] if d["t_s"] >= start - 0.01 and d["type"] in kinds
                 and (panels is None or d.get("panel") in panels)), None)


def _occult_hypoxia(log: dict, m: dict) -> Result:
    """DO2I < 280 (or lactate rising) while the MAP looked fine: did the team look beyond the blood pressure?"""
    b = _breach(log, "do2_critical")
    trends = log.get("trends", [])
    onset, why = (b["onset_s"], f"{b['onset']} DO2I fell below 280 mL/min/m²") if b else (None, "")
    if onset is None:
        rising = next((r for i, r in enumerate(trends) if i >= 60 and r.get("lactate") is not None
                       and trends[i - 60].get("lactate") is not None and r["lactate"] - trends[i - 60]["lactate"] >= 0.5
                       and (r.get("map") or 0) >= 65), None)
        if rising is None:
            return "n/a", ["O2 delivery stayed adequate and lactate did not rise.", NOT_APPLICABLE_NOTE]
        onset, why = rising["t_s"], f"{fmt_t(rising['t_s'])} lactate rising ({rising['lactate']:.1f} mmol/L) with MAP {rising['map']:.0f}"
    row = next((r for r in trends if r["t_s"] >= onset), None)
    occult = row is not None and (row.get("map") or 0) >= 65
    ev = [why + (" while the MAP was still ≥ 65 (occult hypoperfusion)." if occult else ".")]
    d = _labs_after(log, onset, ("abg", "labs"), None)
    if d is None:
        return "missed", ev + ["No gas, DO2 calculation or lactate check afterwards."]
    dt = d["t_s"] - onset
    ev.append(f"{d['t']} {(d.get('panel') or d['type']).replace('_', ' ')} by {d['actor'].get('name', '?')} ({fmt_duration(dt)} later).")
    return ("pass" if dt <= 180 else "partial" if dt <= 420 else "missed"), ev


def _do2_restored(log: dict, m: dict) -> Result:
    return _resolved(("do2_critical",), "Critical O2 delivery")(log, m)


def _hemolysis_caught(log: dict, m: dict) -> Result:
    """Haemolysis panel once shear is suspected (suction / pfHb rise), ideally before pfHb passes 40."""
    suction = _breach(log, "impella_suction", "hm3_suction")
    hem = _breach(log, "hemolysis")
    if hem is None and (suction is None or suction["resolved_s"] is not None and suction["resolved_s"] - suction["onset_s"] < 60):
        return "n/a", ["No sustained suction or haemolysis.", NOT_APPLICABLE_NOTE]
    start = suction["onset_s"] if suction else hem["onset_s"]  # type: ignore[index]
    ev = []
    if suction:
        ev.append(f"{suction['onset']} {suction['label']} began.")
    if hem:
        ev.append(f"{hem['onset']} plasma-free Hb passed 40 mg/dL.")
    d = _labs_after(log, start, ("labs",), ("hemolysis_bmp",))
    if d is None:
        return "missed", ev + ["No haemolysis panel (pfHb / LDH) sent."]
    ev.append(f"{d['t']} haemolysis panel sent by {d['actor'].get('name', '?')}.")
    if hem is None or d["t_s"] <= hem["onset_s"] + 300:
        return "pass", ev
    return "partial", ev


def _anemia_corrected(log: dict, m: dict) -> Result:
    a = _breach(log, "anemia")
    if a is None:
        return "n/a", ["No anaemia limiting O2 delivery.", NOT_APPLICABLE_NOTE]
    low_do2 = _breach(log, "do2_critical")
    ev = [f"{a['onset']} Hb fell below 8 g/dL" + (" with critical O2 delivery." if low_do2 else ".")]
    tx = next((x for x in log["actions"] if x["t_s"] >= a["onset_s"] - 0.01 and (
        (x["command_type"] == "transfuse_blood_product" and x["command"].get("product") == "prbc")
        or (x["command_type"] == "administer_bolus" and x["command"].get("fluid") == "prbc"))
        and (x.get("actor") or {}).get("kind") != "system"), None)
    if tx is None:
        return ("missed" if low_do2 else "partial"), ev + ["No red cells given."]
    dt = tx["t_s"] - a["onset_s"]
    ev.append(_act_line(tx) + f" after {fmt_duration(dt)}.")
    return ("pass" if dt <= 600 else "partial"), ev


OXYGEN_ITEMS: dict[str, RubricItem] = {
    "do2_critical": RubricItem("o2_occult_hypoxia", "Recognise inadequate O2 delivery (gas / DO2 calculation / lactate) within 3 min, even with a normal MAP",
                               ELSO_DO2, "physician", "Hemodynamic Recognition", _occult_hypoxia),
    "do2_restored": RubricItem("o2_delivery_restored", "Restore DO2I above 280 mL/min/m²", ELSO_DO2, "physician",
                               "Device & Circuit Management", _do2_restored),
    "hemolysis": RubricItem("hemolysis_caught", "Send a haemolysis panel (pfHb, LDH) once shear or suction is suspected", ELSO_HEMOLYSIS,
                            "physician", "Safety & Complications Avoidance", _hemolysis_caught),
    "anemia": RubricItem("anemia_corrected", "Transfuse red cells when anaemia limits O2 delivery", ELSO_ANEMIA, "physician",
                         "Device & Circuit Management", _anemia_corrected),
}


def oxygen_rubric(session: dict) -> list[RubricItem]:
    """Lab / O2-delivery items, added to any scenario's rubric only when their trigger state occurred."""
    keys = {b["key"] for b in session.get("breaches", [])}
    out: list[RubricItem] = []
    trends = session.get("trends", [])
    lac = [r.get("lactate") for r in trends if r.get("lactate") is not None]
    lactate_rise = len(lac) > 60 and max(lac[60:]) - lac[0] >= 0.5
    if "do2_critical" in keys or lactate_rise:
        out.append(OXYGEN_ITEMS["do2_critical"])
    if "do2_critical" in keys:
        out.append(OXYGEN_ITEMS["do2_restored"])
    if "hemolysis" in keys or any(b["key"] in ("impella_suction", "hm3_suction") and (b["resolved_s"] or session.get("duration_s", 0)) - b["onset_s"] >= 60
                                  for b in session.get("breaches", [])):
        out.append(OXYGEN_ITEMS["hemolysis"])
    if "anemia" in keys:
        out.append(OXYGEN_ITEMS["anemia"])
    return out


# ------------------------------------------------------------------ shock profile (CO / CI / SVR)
def _profile_line(r: dict) -> str:
    from app.engine.hemodynamic_profile import shock_phenotype

    on = (r.get("device_flow") or 0) > 0.2
    ci, svr, pcwp, cvp = r.get("ci") or 0.0, r.get("svr") or 0.0, r.get("pcwp") or 0.0, r.get("cvp") or 0.0
    flow = (f"total flow {r.get('total_flow', 0):.1f} L/min (native {r.get('native_av_co', 0):.1f} + device {r.get('device_flow', 0):.1f})"
            if on else f"CO {r.get('total_flow', 0):.1f} L/min")
    return (f"{fmt_t(r['t_s'])} MAP {r.get('map', 0):.0f}, CVP {cvp:.0f}, PCWP {pcwp:.0f}, {flow}, CI {ci:.1f}, SVR {svr:.0f}, "
            f"CPO {r.get('cpo', 0):.2f} W, PAPi {r.get('papi', 0):.1f}: {shock_phenotype(ci, svr, pcwp, cvp, on)}.")


def _shock_profiled(log: dict, m: dict) -> Result:
    """Hypotension or critical O2 delivery: did the team measure the flow / resistance profile?"""
    b = _breach(log, "map_low", "do2_critical")
    if b is None:
        return "n/a", ["No shock episode.", NOT_APPLICABLE_NOTE]
    rows = log.get("trends", [])
    row = next((r for r in rows if r["t_s"] >= b["onset_s"] and r.get("ci") is not None), None)
    ev = [f"{b['onset']} {b['label']}."]
    if row is not None:
        ev.append("Profile then: " + _profile_line(row))
    d = next((x for x in log["diagnostics"] if x["t_s"] >= b["onset_s"] - 0.01
              and (x["type"] == "hemodynamics" or x.get("panel") == "oxygen_transport")), None)
    if d is None:
        return "missed", ev + ["No cardiac output study or DO2 calculation: the shock was treated on the blood pressure alone."]
    dt = d["t_s"] - b["onset_s"]
    what = "cardiac output study" if d["type"] == "hemodynamics" else "DO2 / flow calculation"
    ev.append(f"{d['t']} {what} by {d['actor'].get('name', '?')} ({fmt_duration(dt)} after onset).")
    at = next((r for r in rows if r["t_s"] >= d["t_s"]), None)
    if d["type"] == "hemodynamics" and at is not None and at.get("td_validity") == "unreliable":
        ev.append("Thermodilution was shot on ECMO, where it is not valid: on VA-ECMO it measures only right-heart flow; "
                  "total systemic flow is pump flow plus native output, and SVR must use that total.")
    return ("pass" if dt <= 300 else "partial"), ev


HEMO_ITEM = RubricItem("shock_profiled", "Phenotype the shock: measure CO / CI and SVR (cardiac output study or flow calculation) within 5 min",
                       SHOCK_PROFILE, "physician", "Hemodynamic Recognition", _shock_profiled)


def hemodynamic_rubric(session: dict) -> list[RubricItem]:
    """Shock-profile item, added to any scenario's rubric when hypotension or critical DO2 occurred."""
    keys = {b["key"] for b in session.get("breaches", [])}
    return [HEMO_ITEM] if keys & {"map_low", "do2_critical"} else []


# ------------------------------------------------------------------ kidneys & CRRT
def _human(a: dict) -> bool:
    return (a.get("actor") or {}).get("kind") != "system"


def _k_checked(log: dict, m: dict) -> Result:
    """Potassium / chemistry checked early: blood gas (K on every gas) or the chemistry panel."""
    d = _labs_after(log, 0.0, ("abg", "labs"), None)
    if d is None:
        return "missed", ["No blood gas or chemistry panel during the drill: potassium never checked."]
    ev = [f"{d['t']} {(d.get('panel') or d['type']).replace('_', ' ')} by {d['actor'].get('name', '?')}."]
    return ("pass" if d["t_s"] <= 180 else "partial" if d["t_s"] <= 420 else "missed"), ev


def _crrt_started(log: dict, m: dict) -> Result:
    a = next((x for x in log["actions"] if x["command_type"] == "start_crrt" and _human(x)), None)
    if a is None:
        return "missed", ["CRRT never started despite anuria, hyperkalaemia and overload."]
    c = a["command"]
    ev = [f"{a['t']} {_who(a)} started CRRT ({c.get('modality', 'CVVHDF')}, {'via the ECMO circuit' if c.get('access') == 'ecmo' else 'dialysis catheter'})."]
    diuretics = [x for x in log["actions"] if x["command_type"] == "administer_diuretic" and x["t_s"] < a["t_s"]]
    if len(diuretics) >= 2:
        ev.append(f"{len(diuretics)} more diuretic doses first, with no filtration to act on.")
    return ("pass" if a["t_s"] <= 360 else "partial" if a["t_s"] <= 600 else "missed"), ev


def _crrt_dose(log: dict, m: dict) -> Result:
    doses = [r["crrt_dose"] for r in log.get("trends", []) if r.get("crrt_dose") is not None]
    if not doses:
        return "missed", ["No CRRT prescription to assess."]
    d = doses[-1]
    ev = [f"Effluent dose {d:.0f} mL/kg/h at the end of the drill (target 20-25 delivered, prescribe 25-30)."]
    if 20 <= d <= 35:
        return "pass", ev
    return "partial", ev + (["Under-dosed: clearance too low for hyperkalaemia and acidosis."] if d < 20 else ["Above 35 mL/kg/h: no benefit, more electrolyte and drug losses."])


def _crrt_fluid_removed(log: dict, m: dict) -> Result:
    rows = [r for r in log.get("trends", []) if (r.get("crrt_net_uf") or 0) > 0]
    if not rows:
        return "missed", ["No net fluid removal set, although the patient was several litres overloaded."]
    first = rows[0]
    return "pass", [f"{fmt_t(first['t_s'])} net ultrafiltration running at {first['crrt_net_uf']:.0f} mL/h."]


def _crrt_uf_safe(log: dict, m: dict) -> Result:
    bad = [r for r in log.get("trends", []) if (r.get("crrt_net_uf") or 0) > 0 and (r.get("map") or 99) < 65]
    if not any((r.get("crrt_net_uf") or 0) > 0 for r in log.get("trends", [])):
        return "n/a", ["No net fluid was being removed in this drill.", NOT_APPLICABLE_NOTE]
    if not bad:
        return "pass", ["MAP stayed at or above 65 mmHg while fluid was being removed."]
    ev = [f"{fmt_t(bad[0]['t_s'])} MAP {bad[0]['map']:.0f} with net UF {bad[0]['crrt_net_uf']:.0f} mL/h still running."]
    return ("partial" if len(bad) <= 30 else "missed"), ev


def _crrt_filter_saved(log: dict, m: dict) -> Result:
    b = _breach(log, "crrt_filter_clotting")
    lost = _breach(log, "crrt_clotted")
    if b is None and lost is None:
        return "n/a", ["Filter pressures stayed normal.", NOT_APPLICABLE_NOTE]
    start = (b or lost)["onset_s"]  # type: ignore[index]
    ev = [f"{(b or lost)['onset']} {(b or lost)['label']}."]  # type: ignore[index]
    act = next((x for x in log["actions"] if x["t_s"] >= start - 0.01 and x["command_type"] == "crrt_action"
                and x["command"].get("action") in ("change_filter", "stop_return_blood") and _human(x)), None)
    if lost is not None and (act is None or act["t_s"] > lost["onset_s"]):
        return "missed", ev + [f"{lost['onset']} filter clotted: about 180 mL of blood lost with the circuit."]
    if act is None:
        return "partial", ev + ["Filter not changed before the drill ended."]
    return "pass", ev + [_act_line(act) + " before it clotted."]


CRRT_PRESET = [
    RubricItem("crrt_k_checked", "Check potassium and acid-base (gas or chemistry) within 3 min", KDIGO_RRT, "physician", "Hemodynamic Recognition", _k_checked),
    RubricItem("crrt_started", "Start CRRT within 6 min for diuretic-resistant oliguric AKI with hyperkalaemia and overload", KDIGO_RRT, "physician",
               "Device & Circuit Management", _crrt_started),
    RubricItem("crrt_dose", "Prescribe an effluent dose of 20-35 mL/kg/h", KDIGO_RRT, "physician", "Device & Circuit Management", _crrt_dose),
    RubricItem("crrt_fluid_removal", "Set net ultrafiltration to treat the fluid overload", ELSO_CRRT, "physician", "Device & Circuit Management", _crrt_fluid_removed),
    RubricItem("crrt_uf_safe", "Do not keep removing fluid while MAP is below 65", ELSO_CRRT, "nursing", "Safety & Complications Avoidance", _crrt_uf_safe),
    RubricItem("crrt_filter_saved", "Return the blood and change the filter before it clots", CRRT_CIRCUIT, "nursing", "Safety & Complications Avoidance", _crrt_filter_saved),
]


def _k_after_breach(log: dict, m: dict) -> Result:
    b = _breach(log, "hyperkalemia")
    if b is None:
        return "n/a", ["Potassium stayed at or below 6.0.", NOT_APPLICABLE_NOTE]
    ev = [f"{b['onset']} potassium rose above 6.0 mmol/L."]
    d = _labs_after(log, b["onset_s"], ("abg", "labs"), None)
    if d is None:
        return "missed", ev + ["No gas or chemistry afterwards: the rise went unseen."]
    dt = d["t_s"] - b["onset_s"]
    ev.append(f"{d['t']} {(d.get('panel') or d['type']).replace('_', ' ')} ({fmt_duration(dt)} later).")
    return ("pass" if dt <= 300 else "partial"), ev


SCENARIO_RUBRICS["preset_crrt_aki_overload"] = CRRT_PRESET

RENAL_ITEMS = {
    "hyperkalemia": RubricItem("k_recognised", "Recognise rising potassium (gas or chemistry) within 5 min", KDIGO_RRT, "physician",
                               "Hemodynamic Recognition", _k_after_breach),
}


# ------------------------------------------------------------------ temporary pacing
VENTRICULAR_PACING_MODES = ("VVI", "DDD", "VOO", "DOO")


def _pacer_actions(log: dict, after: float) -> list[dict]:
    return [x for x in log["actions"] if x["t_s"] >= after - 0.01 and x["command_type"] in ("set_pacemaker", "pacemaker_action", "connect_pacemaker") and _human(x)]


def _first_brady(log: dict, after: float, before: float | None = None) -> dict | None:
    eps = [b for b in log["breaches"] if b["key"] == "bradycardia" and b["onset_s"] >= after and (before is None or b["onset_s"] < before)]
    return min(eps, key=lambda b: b["onset_s"]) if eps else None


def _pace_block_treated(log: dict, m: dict) -> Result:
    b = _first_brady(log, 0.0, 200.0)
    if b is None:
        return "n/a", ["Heart rate never fell below 40.", NOT_APPLICABLE_NOTE]
    ev = [f"{b['onset']} complete heart block, rate {b['worst']:.0f}: atrial pacing no longer conducted."]
    act = next((x for x in _pacer_actions(log, b["onset_s"]) if x["command"].get("mode") in VENTRICULAR_PACING_MODES
                or x["command"].get("action") == "emergency_pacing"), None)
    if act is None:
        return "missed", ev + ["The ventricles were never paced."]
    dt = act["t_s"] - b["onset_s"]
    ev.append(_act_line(act) + f" ({fmt_duration(dt)} after onset).")
    return ("pass" if dt <= 60 else "partial" if dt <= 150 else "missed"), ev


def _pace_av_synchrony(log: dict, m: dict) -> Result:
    modes = [r.get("pacer_mode") for r in log.get("trends", []) if r.get("pacer_mode")]
    vmodes = [x for x in modes if x in VENTRICULAR_PACING_MODES]
    if not vmodes:
        return "missed", ["No ventricular pacing mode was used."]
    if "DDD" in vmodes:
        return "pass", ["DDD pacing used: atrial kick and AV synchrony kept."]
    return "partial", [f"Ventricles paced in {vmodes[-1]} only: AV synchrony (and ~15-20% of the output) lost with atrial wires available."]


def _pace_capture_restored(log: dict, m: dict) -> Result:
    b = _breach(log, "pacer_noncapture")
    if b is None:
        return "n/a", ["Ventricular capture was never lost (output kept above the rising threshold).", NOT_APPLICABLE_NOTE]
    ev = [f"{b['onset']} loss of ventricular capture: spikes without QRS."]
    act = next((x for x in _pacer_actions(log, b["onset_s"]) if (x["command"].get("v_output_ma") or 0) > 0
                or x["command"].get("action") == "emergency_pacing"), None)
    if act is None:
        return "missed", ev + ["Ventricular output never increased."]
    dt = act["t_s"] - b["onset_s"]
    ev.append(_act_line(act) + f" ({fmt_duration(dt)} later).")
    return ("pass" if dt <= 45 else "partial" if dt <= 120 else "missed"), ev


def _pace_threshold_checked(log: dict, m: dict) -> Result:
    tests = [x for x in log["actions"] if x["command_type"] == "pacemaker_action" and x["command"].get("action") == "threshold_test" and _human(x)]
    if tests:
        return "pass", [f"{tests[0]['t']} {_who(tests[0])} checked the {'ventricular' if tests[0]['command'].get('chamber', 'V') == 'V' else 'atrial'} threshold."]
    return "partial", ["No capture threshold test: the safety margin was never measured."]


def _pace_oversensing_fixed(log: dict, m: dict) -> Result:
    b = _first_brady(log, 380.0)
    if b is None:
        return "n/a", ["No pacing pause from oversensing (sensitivity already set above the noise, or pacing asynchronously).", NOT_APPLICABLE_NOTE]
    ev = [f"{b['onset']} pauses with no pacing spikes: oversensing inhibited the pacemaker."]
    act = next((x for x in _pacer_actions(log, b["onset_s"])
                if x["command"].get("mode") in ("VOO", "DOO") or (x["command"].get("v_sensitivity_mv") or 0) > 2.5
                or x["command"].get("action") == "emergency_pacing"), None)
    if act is None:
        return "missed", ev + ["Sensitivity never reduced and no asynchronous pacing."]
    dt = act["t_s"] - b["onset_s"]
    ev.append(_act_line(act) + f" ({fmt_duration(dt)} later).")
    return ("pass" if dt <= 60 else "partial" if dt <= 150 else "missed"), ev


PACING_PRESET = [
    RubricItem("pace_block_treated", "Pace the ventricles within 1 min of complete heart block", PACING_MODE, "physician",
               "Hemodynamic Recognition", _pace_block_treated),
    RubricItem("pace_av_synchrony", "Use DDD to keep AV synchrony when atrial wires work", PACING_MODE, "physician",
               "Device & Circuit Management", _pace_av_synchrony),
    RubricItem("pace_capture_restored", "Restore ventricular capture within 45 s of losing it", PACING_CAPTURE, "nursing",
               "Device & Circuit Management", _pace_capture_restored),
    RubricItem("pace_threshold_checked", "Measure the capture threshold and keep a 2-3x margin", PACING_CAPTURE, "nursing",
               "Safety & Complications Avoidance", _pace_threshold_checked, 0.5),
    RubricItem("pace_oversensing_fixed", "Recognise oversensing and reduce sensitivity or pace asynchronously within 1 min", PACING_SENSING, "physician",
               "Safety & Complications Avoidance", _pace_oversensing_fixed),
]
SCENARIO_RUBRICS["preset_pacing_post_cardiotomy"] = PACING_PRESET


def renal_rubric(session: dict) -> list[RubricItem]:
    """Kidney items added to any scenario's rubric only when their trigger state occurred."""
    if session.get("scenario_id") in SCENARIO_RUBRICS and SCENARIO_RUBRICS[session["scenario_id"]] is CRRT_PRESET:
        return []
    keys = {b["key"] for b in session.get("breaches", [])}
    return [RENAL_ITEMS["hyperkalemia"]] if "hyperkalemia" in keys else []


# ------------------------------------------------------------------ oxygenator change (any circuit with a membrane)
ELSO_OXY_CHANGE = ("ELSO circuit guidance: an oxygenator change stops support while the circuit is clamped and the new membrane is "
                   "connected and de-aired; prepare first (primed oxygenator, team briefed, ventilator to full support with FiO2 1.0, "
                   "pressors ready), keep the off-pump time short, then confirm the new membrane with post-oxygenator and patient "
                   "gases.")


def _oxy_changes(log: dict) -> list[dict]:
    return sorted([a for a in log["actions"]
                   if (a["command_type"] == "ecmo_circuit_action" and a["command"].get("action") == "exchange_oxygenator")
                   or (a["command_type"] == "set_temporary_vad" and a["command"].get("exchange_oxygenator"))], key=lambda a: a["t_s"])


def _oxy_change_safe(log: dict, m: dict) -> Result:
    changes = _oxy_changes(log)
    if not changes:
        return "missed", ["No oxygenator change."]
    a = changes[0]
    t0, t_end = a["t_s"], a["t_s"] + 45.0
    where = "RVAD oxygenator" if a["command_type"] == "set_temporary_vad" else "ECMO oxygenator"
    ev = [f"{_act_line(a)}: {where} changed, about 45 s off pump."]
    score = 0
    at = _row_after(log, t0 + 15.0) or _row_before(log, t0)
    fio2 = at.get("vent_fio2")
    if fio2 is None:
        ev.append("No ventilator in use: nothing carried gas exchange while the pump was off.")
    elif fio2 >= 0.9:
        score += 1
        ev.append(f"Ventilator FiO2 {round(fio2 * 100)}% while off pump: the lungs carried what they could.")
    else:
        ev.append(f"Ventilator FiO2 only {round(fio2 * 100)}% while off pump: turn the vent up to full support before clamping.")
    low = [r for r in log.get("trends", []) if t0 <= r["t_s"] <= t_end + 30.0 and r.get("spo2") is not None]
    if low:
        worst = min(low, key=lambda r: r["spo2"])
        ev.append(f"Lowest SpO2 {worst['spo2']}% at {fmt_t(worst['t_s'])}.")
    check = next((d for d in log.get("diagnostics", []) if t_end - 5.0 <= d["t_s"] <= t_end + 180.0
                  and d["type"] in ("abg", "labs", "circuit")), None)
    if check is not None:
        score += 1
        ev.append(f"{check['t']} {(check.get('panel') or check['type']).replace('_', ' ')} by {check['actor'].get('name', '?')}: new membrane checked.")
    else:
        ev.append("No gas or circuit check within 3 min of restarting: confirm the new membrane works (post-oxygenator PO2, delta-P, patient gas).")
    return ("pass" if score == 2 else "partial" if score == 1 else "missed"), ev


OXY_CHANGE_ITEM = RubricItem("oxy_change_safe", "Oxygenator change done safely: vent at full support while off pump, new membrane checked after",
                             ELSO_OXY_CHANGE, "perfusionist", "Safety & Complications Avoidance", _oxy_change_safe)


def circuit_rubric(session: dict) -> list[RubricItem]:
    """Oxygenator-change item, added to any scenario's rubric when the team changed an oxygenator."""
    return [OXY_CHANGE_ITEM] if _oxy_changes({"actions": session.get("actions", [])}) else []


def rubric_for(scenario_id: str) -> list[RubricItem]:
    """Built-in rubric for the scenario, or the authored rubric of a ScenarioDefinition file (plus any
    computed teaching items registered for it in SCENARIO_EXTRAS)."""
    if scenario_id not in SCENARIO_RUBRICS:
        defn = _definition(scenario_id)
        if defn is not None:
            return definition_rubric(defn) + SCENARIO_EXTRAS.get(scenario_id, []) + TEAM
    return SCENARIO_RUBRICS.get(scenario_id, GENERIC) + TEAM


def _definition(scenario_id: str):  # noqa: ANN202 - ScenarioDefinition | None
    from app.engine.scenario_loader import load_definition

    try:
        return load_definition(scenario_id)
    except (ValueError, OSError):
        return None


# ------------------------------------------------------------------ authored rubrics (ScenarioDefinition)
ROLE_OWNER = {"attending": "physician", "fellow": "physician", "resident": "physician", "team": "physician", "perfusionist": "perfusionist",
              "nurse": "nursing", "app": "nursing"}
AUTHORED_GUIDELINE = "Scenario author's critical action (graded on the session telemetry log)."


def _default_domain(a) -> str:  # noqa: ANN001 - app.models.scenario.CriticalAction
    if a.domain:
        return a.domain
    if a.mode == "avoid":
        return "Safety & Complications Avoidance"
    if a.target_role == "team" or "said(" in a.success_condition:
        return "Crisis Resource Management & Closed-Loop Communication"
    if "diagnostic(" in a.success_condition:
        return "Hemodynamic Recognition"
    return "Device & Circuit Management"


def _match(cmd: dict, filters: dict) -> bool:
    for key, want in filters.items():
        field, _, op = key.partition("__")
        have = cmd.get(field)
        if have is None:
            return False
        if op == "gte":
            ok = isinstance(have, (int, float)) and have >= want
        elif op == "lte":
            ok = isinstance(have, (int, float)) and have <= want
        elif op in ("gt", "lt"):
            ok = isinstance(have, (int, float)) and (have > want if op == "gt" else have < want)
        else:
            ok = have == want
        if not ok:
            return False
    return True


def condition_timeline(expression: str, session: dict, start_s: float) -> float | None:
    """First session time >= start_s at which the success condition holds, or None."""
    from app.engine.expressions import TREND_VARIABLES, compile_expression
    from app.models.scenario import RUBRIC_FUNCTIONS

    expr = compile_expression(expression, TREND_VARIABLES, RUBRIC_FUNCTIONS)
    trends = session.get("trends", [])
    actions = session.get("actions", [])
    diags = session.get("diagnostics", [])
    breaches = session.get("breaches", [])
    comms = [c for c in session.get("communications", []) if (c.get("actor") or {}).get("kind") == "human"]
    instants = sorted({start_s, *(x["t_s"] for x in (*trends, *actions, *diags, *comms) if x["t_s"] >= start_s),
                       *(b["onset_s"] for b in breaches if b["onset_s"] >= start_s)})
    ti = -1
    for t in instants:
        while ti + 1 < len(trends) and trends[ti + 1]["t_s"] <= t + 1e-9:
            ti += 1
        row = trends[ti] if ti >= 0 else {}
        env = {"t": t, "do2i": row.get("do2i"), "lactate": row.get("lactate"), "hgb": row.get("hgb"), "pfhb": row.get("pfhb"),
               "map": row.get("map"), "pcwp": row.get("pcwp"), "co": row.get("total_flow"), "spo2": row.get("spo2"),
               "spo2_lower": row.get("spo2_lower"), "hr": row.get("hr"), "cvp": row.get("cvp"), "pulse_pressure": row.get("pulse_pressure"),
               "paco2": row.get("paco2"), "ecmo_flow": row.get("ecmo_flow"), "ecmo_sweep": row.get("ecmo_sweep"), "post_oxy_sat": row.get("post_sat"),
               "oxygenators": row.get("oxygenators"), "ecmo_co_ratio": row.get("ecmo_co_ratio")}
        funcs = {
            "action": lambda ctype, _t=t, **kw: any(a["t_s"] <= _t and a["command_type"] == ctype and _match(a["command"], kw) for a in actions),
            "diagnostic": lambda kind=None, _t=t: any(d["t_s"] <= _t and (kind is None or d["type"] == kind) for d in diags),
            "breach": lambda key, _t=t: any(b["key"] == key and b["onset_s"] <= _t for b in breaches),
            "breach_open": lambda key, _t=t: any(b["key"] == key and b["onset_s"] <= _t and (b["resolved_s"] is None or b["resolved_s"] > _t) for b in breaches),
            "said": lambda text, _t=t: any(c["t_s"] <= _t and text.lower() in c["text"].lower() for c in comms),
        }
        if expr.evaluate(env, funcs):
            return t
    return None


def _authored_evaluator(a, defn):  # noqa: ANN001, ANN202
    anchor_note = None
    if a.anchor_event_id:
        anchor_note = next(e.description for e in defn.events if e.id == a.anchor_event_id)

    def evaluate(log: dict, metrics: dict) -> Result:
        start = 0.0
        if anchor_note is not None:
            ev = next((e for e in log.get("scenario_events", []) if e["note"].startswith(anchor_note)), None)
            if ev is None:
                return "n/a", [f"{fmt_t(log['duration_s'])} The triggering event ({anchor_note}) did not occur in this run.", NOT_APPLICABLE_NOTE]
            start = ev["t_s"]
        hit = condition_timeline(a.success_condition, log, start)
        since = f" after {anchor_note}" if anchor_note else " from the start"
        if a.mode == "avoid":
            if hit is None:
                return _restraint(log, [f"{fmt_t(log['duration_s'])} Never met: {a.success_condition}."])
            return "missed", [f"{fmt_t(hit)} Occurred: {a.success_condition} ({fmt_duration(hit - start)}{since})."]
        if hit is None:
            return "missed", [f"{fmt_t(log['duration_s'])} Not achieved by the end of the drill: {a.success_condition}."]
        latency = hit - start
        status = "pass" if latency <= a.max_latency_sec else "partial"
        tail = "" if status == "pass" else f", target {fmt_duration(a.max_latency_sec)}"
        return status, [f"{fmt_t(hit)} Achieved {fmt_duration(latency)}{since}{tail}: {a.success_condition}."]

    return evaluate


def definition_rubric(defn) -> list[RubricItem]:  # noqa: ANN001 - ScenarioDefinition
    return [
        RubricItem(a.id, a.description, AUTHORED_GUIDELINE, ROLE_OWNER[a.target_role], _default_domain(a),
                   _authored_evaluator(a, defn), weight=a.weight_points)
        for a in defn.rubric.critical_actions
    ]


# ------------------------------------------------------------------ VV-ECMO oxygenation teaching items
ELSO_VV_MIXING = ("ELSO VV-ECMO guideline (Tonna 2021): on VV-ECMO arterial oxygenation depends on the share of cardiac output that passes "
                  "through the circuit (ECMO flow / cardiac output, ~0.6 or more when the lungs contribute little), recirculation and "
                  "haemoglobin; a post-oxygenator saturation of 100% means the membrane is not the limit.")
OXY_RATED_FLOW = ("Oxygenator rated flow (ISO 7199 reference blood flow): the flow a membrane can fully oxygenate. Below it, post-oxygenator "
                  "blood is saturated and a second membrane adds almost nothing; above it, blood leaves under-saturated, and a second "
                  "oxygenator in parallel (each carrying half the flow) restores membrane performance.")
ELSO_CO2 = ("ELSO VV-ECMO guideline: CO2 removal is governed mainly by sweep gas flow, oxygenation by blood flow; lower a high PaCO2 "
            "gradually, since a rapid fall after prolonged hypercapnia has been linked to neurological injury.")
ELSO_MEMBRANE = ("ELSO circuit guidance: judge the oxygenator against the gas exchange expected at the current flow; a falling "
                 "post-oxygenator PO2 well below rated flow, a rising transmembrane pressure and visible clot mean membrane failure, "
                 "which is treated by a planned oxygenator change, not by more blood flow.")

OXY_SATURATED_POST = 98.5  # post-oxygenator saturation (%) below which the membrane is no longer fully saturating


def _row_before(log: dict, t_s: float) -> dict:
    rows = [r for r in log.get("trends", []) if r["t_s"] <= t_s + 1e-6]
    return rows[-1] if rows else {}


def _row_after(log: dict, t_s: float) -> dict | None:
    return next((r for r in log.get("trends", []) if r["t_s"] >= t_s), None)


def _ecmo_actions(log: dict, action: str) -> list[dict]:
    return [a for a in log["actions"] if a["command_type"] == "ecmo_circuit_action" and a["command"].get("action") == action]


def _vv_second_oxygenator(log: dict, m: dict) -> Result:
    adds = _ecmo_actions(log, "add_parallel_oxygenator")
    trends = log.get("trends", [])
    over = [r for r in trends if (r.get("oxygenators") or 1) == 1 and r.get("flow_per_oxygenator") is not None
            and r["flow_per_oxygenator"] > (r.get("rated_flow") or 7.0) and (r.get("post_sat") or 100.0) < OXY_SATURATED_POST]
    if not adds:
        if not over:
            return "n/a", ["Flow never went beyond one oxygenator's rated flow, so a second oxygenator was not needed.", NOT_APPLICABLE_NOTE]
        r = over[0]
        ev = [(f"{fmt_t(r['t_s'])} flow {r['ecmo_flow']:.1f} L/min through one oxygenator rated to {r['rated_flow']:.0f}: "
              f"post-oxygenator saturation {r['post_sat']:.1f}%.")]
        dur = len(over) * 1.0
        if dur < 120:
            return "pass", ev + [f"Above rated flow for only {fmt_duration(dur)}."]
        return "partial", ev + [(f"Ran above rated flow with an unsaturated post-oxygenator sample for {fmt_duration(dur)} without "
                                "splicing in a second oxygenator (or lowering flow / demand).")]
    a = adds[0]
    row = _row_before(log, a["t_s"])
    flow, rated, post = row.get("ecmo_flow") or 0.0, row.get("rated_flow") or 7.0, row.get("post_sat") or 100.0
    ev = [f"{_act_line(a)} at {flow:.1f} L/min (rated {rated:.0f}), post-oxygenator saturation {post:.1f}%, SpO2 {row.get('spo2', '?')}%."]
    after = _row_after(log, a["t_s"] + 90.0)
    if after is not None:
        ev.append(f"{fmt_t(after['t_s'])} after: flow {after.get('ecmo_flow', 0):.1f} L/min split over {after.get('oxygenators', 1)} oxygenators, "
                  f"post-oxygenator {after.get('post_sat', 0):.1f}%, SpO2 {after.get('spo2', '?')}%.")
    if flow > rated - 0.3 or post < OXY_SATURATED_POST:
        return "pass", ev + ["Right reason: the single membrane was the bottleneck (flow at or above its rated flow)."]
    return "missed", ev + [("Haemoglobin leaving the oxygenator was already saturated below rated flow, so a second membrane adds almost no "
                           "oxygen, and the splice costs about 30 s off pump, extra prime and clot surface. Raising effective blood flow "
                           "(and lowering demand) was the lever.")]


def _vv_hb_transfusion(log: dict, m: dict) -> Result:
    ev_hb = next((e for e in log.get("scenario_events", []) if e["note"].startswith("Haemoglobin falls")), None)
    if ev_hb is None:
        return "n/a", ["Not required: haemoglobin did not fall in this run.", NOT_APPLICABLE_NOTE]
    t0 = ev_hb["t_s"]
    row = _row_before(log, t0 - 1.0)
    ev = [f"{ev_hb['t']} {ev_hb['note']}."]
    flow, pre, post, hb = row.get("ecmo_flow"), row.get("pre_sat"), row.get("post_sat"), row.get("hgb")
    if None not in (flow, pre, post, hb):
        def transfer(h: float) -> float:
            return flow * 1.34 * h * (post - pre) / 100.0 * 10.0  # dissolved O2 is the same at both Hb and cancels
        new_hb = _row_after(log, t0 + 5.0) or {}
        hb2 = new_hb.get("hgb") or 7.9
        ev.append(f"At the same flow ({flow:.1f} L/min) and saturations (pre {pre:.0f}%, post {post:.0f}%), membrane O2 transfer falls from "
                  f"about {transfer(hb):.0f} to {transfer(hb2):.0f} mL/min as Hb goes {hb:.1f} -> {hb2:.1f}: rated flow and post-oxygenator "
                  "saturation do not change, but there is less haemoglobin to carry the oxygen.")
    later = _row_after(log, t0 + 90.0)
    if later is not None and None not in (pre, post, hb, later.get("pre_sat"), later.get("post_sat"), later.get("hgb"), later.get("ecmo_flow")):
        before_tx = flow * 1.34 * hb * (post - pre) / 100.0 * 10.0
        after_tx = later["ecmo_flow"] * 1.34 * later["hgb"] * (later["post_sat"] - later["pre_sat"]) / 100.0 * 10.0
        ev.append(f"Why the loss hides: within about a minute the venous (pre-oxygenator) saturation fell {pre:.0f}% -> {later['pre_sat']:.0f}%, "
                  f"so each dL picks up more O2 and membrane transfer climbed back to about {after_tx:.0f} mL/min (from {before_tx:.0f} before "
                  "the drop). In steady state the oxygenator hands over what the body consumes (VO2); the anaemia shows up instead as lower "
                  "O2 delivery, a lower SvO2 and higher extraction, not as a lower transfer number.")
    if later is not None and row.get("do2i") and later.get("do2i"):
        ev.append(f"DO2I {row['do2i']:.0f} -> {later['do2i']:.0f} mL/min/m2" + (f", O2 extraction {row['o2er']:.0f}% -> {later['o2er']:.0f}%"
                  if row.get("o2er") is not None and later.get("o2er") is not None else "") + ": that is the cost to the patient.")
    tx = next((a for a in log["actions"] if a["t_s"] >= t0 - 0.01 and a["command_type"] == "transfuse_blood_product"
               and a["command"].get("product") == "prbc"), None)
    if tx is None:
        return "missed", ev + ["No red cells given after the fall."]
    dt = tx["t_s"] - t0
    ev.append(_act_line(tx) + f" ({fmt_duration(dt)} after the result).")
    return ("pass" if dt <= 240 else "partial" if dt <= 600 else "missed"), ev


def _first_sweep_rise(log: dict, base_sweep: float) -> dict | None:
    return next((a for a in log["actions"] if a["command_type"] == "set_ecmo" and (a["command"].get("sweep_lpm") or 0) > base_sweep + 0.4), None)


def _co2_with_sweep_not_flow(log: dict, m: dict) -> Result:
    trends = log.get("trends", [])
    if not trends:
        return "missed", ["No telemetry recorded."]
    base_sweep = trends[0].get("ecmo_sweep") or 3.0
    base_rpm = trends[0].get("ecmo_rpm") or 0.0
    sweep = _first_sweep_rise(log, base_sweep)
    rpm_up = next((a for a in log["actions"] if a["command_type"] == "set_ecmo" and (a["command"].get("rpm") or 0) > base_rpm + 150), None)
    ev = [(f"{fmt_t(trends[0]['t_s'])} PaCO2 {trends[0].get('paco2', 0):.0f} mmHg on sweep {base_sweep:g} L/min, "
          f"blood flow {trends[0].get('ecmo_flow', 0):.1f} L/min.")]
    if sweep is None:
        if rpm_up is not None:
            ev.append(_act_line(rpm_up) + ": more blood flow barely moves PaCO2 when sweep is the limit.")
        return "missed", ev + ["Sweep never raised."]
    ev.append(_act_line(sweep) + ".")
    after = _row_after(log, sweep["t_s"] + 60.0)
    if after is not None:
        ev.append(f"{fmt_t(after['t_s'])} PaCO2 {after.get('paco2', 0):.0f} mmHg with blood flow still {after.get('ecmo_flow', 0):.1f} L/min.")
    if rpm_up is not None and rpm_up["t_s"] < sweep["t_s"]:
        return "partial", ev + [_act_line(rpm_up) + " came first: blood flow is the oxygen lever, sweep is the CO2 lever."]
    return "pass", ev


def _membrane_not_flow(log: dict, m: dict) -> Result:
    trends = log.get("trends", [])
    if not trends:
        return "missed", ["No telemetry recorded."]
    first = _row_after(log, 20.0) or trends[0]
    flow, rated = first.get("ecmo_flow") or 0.0, first.get("rated_flow") or 7.0
    ev = [(f"{fmt_t(first['t_s'])} flow {flow:.1f} L/min = {100 * flow / rated:.0f}% of rated flow ({rated:.0f} L/min), post-oxygenator "
          f"saturation {first.get('post_sat', 0):.1f}%, delta-P {first.get('delta_p', 0):.0f} mmHg: a healthy membrane would fully "
          "saturate this flow, so the membrane itself is failing.")]
    exch = _ecmo_actions(log, "exchange_oxygenator")
    t_ex = exch[0]["t_s"] if exch else log.get("duration_s", 1e9)
    base_rpm = trends[0].get("ecmo_rpm") or 0.0
    chase = next((a for a in log["actions"] if a["command_type"] == "set_ecmo" and a["t_s"] < t_ex
                  and (a["command"].get("rpm") or 0) > base_rpm + 200), None)
    if chase is not None:
        return "partial", ev + [_act_line(chase) + ": more flow through a clotted membrane raises delta-P and shear without fixing gas transfer."]
    if exch:
        ev.append(_act_line(exch[0]) + ".")
    return "pass", ev + ["Blood flow was not used to chase a failing membrane."]


# ------------------------------------------------------------------ ECMO teaching case series (Cases 1-6)
ELSO_DRAINAGE = ("ELSO circuit guidance: drainage-limited flow (chatter, venous pressure beyond about -100 mmHg) is treated by lowering "
                 "pump speed and fixing the cause (volume, cannula position, intra-abdominal or intrathoracic pressure), not more RPM; "
                 "very negative inlet pressure causes haemolysis and cavitation.")
WSACS_IAH = ("WSACS / Abdominal Compartment Society guideline (2013): measure bladder pressure when risk factors exist; IAP > 12 is "
             "intra-abdominal hypertension, > 20 with new organ dysfunction is abdominal compartment syndrome; avoid positive fluid "
             "balance, decompress (NG/rectal tubes, paracentesis, neuromuscular blockade) and consider surgical decompression.")
ELSO_OXY_THROMBUS = ("ELSO circuit guidance: membrane resistance (delta-P / flow) rising, haemolysis and platelet consumption mean "
                     "oxygenator thrombosis even while gas transfer still looks adequate; plan an elective change and review "
                     "anticoagulation before the membrane fails.")
ELSO_RECIRC = ("ELSO VV-ECMO guideline: recirculation (R = (Spre - SvO2)/(Spost - SvO2)) wastes flow, effective flow = flow x (1 - R); "
               "it rises with RPM and short tip separation; reposition cannulae and treat high cardiac output (fever, agitation) "
               "rather than adding RPM.")
ELSO_VA_WEAN = ("ELSO VA-ECMO weaning guidance: a weaning trial judges both ventricles; rising CVP, CVP/PCWP > 0.63, PAPi < 0.9, "
                "falling MAP - CVP and tachycardia mean RV intolerance; restore support. Isolated RV failure with a recovered LV, "
                "low PVR and working lungs is bridged with RV support; high PVR or failing lungs keep VA-ECMO.")


def _trend_rows(log: dict) -> list[dict]:
    return log.get("trends", [])


def _event_time(log: dict, prefix: str) -> float | None:
    ev = next((e for e in log.get("scenario_events", []) if e["note"].startswith(prefix)), None)
    return ev["t_s"] if ev else None


def _resistance(row: dict) -> float | None:
    q, dp = row.get("ecmo_flow"), row.get("delta_p")
    return dp / q if q and dp is not None and q > 0.3 else None


def _thrombosis_resistance(log: dict, m: dict) -> Result:
    rows = [r for r in _trend_rows(log) if _resistance(r) is not None]
    if not rows:
        return "missed", ["No circuit telemetry recorded."]
    first = _row_after(log, 20.0) or rows[0]
    r0 = _resistance(first) or 0.0
    ev = [(f"{fmt_t(first['t_s'])} delta-P {first['delta_p']:.0f} mmHg at {first['ecmo_flow']:.1f} L/min = membrane resistance "
           f"{r0:.1f} mmHg per L/min (a clean membrane runs about 5-7), while the post-oxygenator saturation is still "
           f"{first.get('post_sat', 0):.0f}%. Gas transfer is the last thing to fail; resistance, pfHb, LDH and platelets move first.")]
    exch = _ecmo_actions(log, "exchange_oxygenator")
    if not exch:
        worst = max(rows, key=lambda r: _resistance(r) or 0.0)
        return "missed", ev + [f"No exchange: by {fmt_t(worst['t_s'])} resistance reached {_resistance(worst):.1f} mmHg per L/min "
                               f"and the post-oxygenator saturation {worst.get('post_sat', 0):.0f}%."]
    a = exch[0]
    before = _row_before(log, a["t_s"])
    ev.append(f"{_act_line(a)} with resistance {(_resistance(before) or 0):.1f} mmHg per L/min.")
    after = _row_after(log, a["t_s"] + 90.0)
    if after is not None and _resistance(after) is not None:
        ev.append(f"{fmt_t(after['t_s'])} after: delta-P {after['delta_p']:.0f} mmHg, flow {after['ecmo_flow']:.1f} L/min "
                  f"(resistance {_resistance(after):.1f}), post-oxygenator {after.get('post_sat', 0):.0f}%.")
    return ("pass" if a["t_s"] <= 300 else "partial" if a["t_s"] <= 480 else "missed"), ev


def _co2_sweep_after_new_membrane(log: dict, m: dict) -> Result:
    fix = sorted(_ecmo_actions(log, "exchange_oxygenator") + _ecmo_actions(log, "add_parallel_oxygenator"), key=lambda a: a["t_s"])
    if not fix:
        return "missed", ["The CO2-failed membrane was never replaced or supplemented."]
    a = fix[0]
    row = _row_before(log, a["t_s"])
    ev = [(f"{_act_line(a)}: PaCO2 {row.get('paco2', 0):.0f} mmHg on sweep {row.get('ecmo_sweep', 0):g} L/min. The post-oxygenator PCO2 "
           "had been high while the post PO2 stayed high: the membrane still oxygenated, but no longer cleared CO2 (PO2 tells you "
           "about O2 transfer, not CO2).")]
    lower = next((x for x in log["actions"] if x["t_s"] >= a["t_s"] and x["command_type"] == "set_ecmo"
                  and x["command"].get("sweep_lpm") is not None and x["command"]["sweep_lpm"] <= (row.get("ecmo_sweep") or 10) - 2), None)
    after = _row_after(log, a["t_s"] + 120.0)
    if after is not None:
        ev.append(f"{fmt_t(after['t_s'])}: PaCO2 {after.get('paco2', 0):.0f} mmHg on sweep {after.get('ecmo_sweep', 0):g} L/min.")
    if lower is None:
        return "partial", ev + ["Sweep was left at the old high setting on a fresh membrane: PaCO2 falls fast, and a rapid fall after "
                                "prolonged hypercapnia risks cerebral vasoconstriction. Turn sweep down and lower PaCO2 gradually."]
    ev.append(_act_line(lower) + ".")
    return ("pass" if lower["t_s"] - (a["t_s"] + (45.0 if a["command"].get("action") == "exchange_oxygenator" else 30.0)) <= 180 else "partial"), ev


def _chatter_no_more_rpm(log: dict, m: dict) -> Result:
    rows = _trend_rows(log)
    chatter = [r for r in rows if (r.get("p_ven") or 0) < -150]
    if not chatter:
        return "n/a", ["Drainage pressure never went beyond -150 mmHg.", NOT_APPLICABLE_NOTE]
    r = chatter[0]
    ev = [(f"{fmt_t(r['t_s'])} drainage pressure {r['p_ven']:.0f} mmHg at {r.get('ecmo_rpm', 0):.0f} RPM, flow {r.get('ecmo_flow', 0):.1f} "
           "L/min: the vein collapses around the cannula, so more RPM only pulls harder (more negative pressure, haemolysis) "
           "without more flow.")]
    up = next((a for a in log["actions"] if a["command_type"] == "set_ecmo" and (a["command"].get("rpm") or 0) > (r.get("ecmo_rpm") or 0) + 100
               and a["t_s"] >= r["t_s"]), None)
    down = next((a for a in log["actions"] if a["command_type"] == "set_ecmo" and a["command"].get("rpm") is not None
                 and a["command"]["rpm"] < (r.get("ecmo_rpm") or 0) - 100 and a["t_s"] >= r["t_s"] - 30), None)
    if down is not None:
        after = _row_after(log, down["t_s"] + 30.0)
        ev.append(_act_line(down) + (f"; {fmt_t(after['t_s'])} drainage {after.get('p_ven', 0):.0f} mmHg, flow {after.get('ecmo_flow', 0):.1f} L/min."
                                     if after else "."))
    if up is not None and (down is None or up["t_s"] < down["t_s"]):
        return "partial", ev + [_act_line(up) + " during chatter."]
    return ("pass" if down is not None else "partial"), ev


def _no_fluid_tight_abdomen(log: dict, m: dict) -> Result:
    t2 = _event_time(log, "Phase 2")
    rows = [r for r in _trend_rows(log) if t2 is not None and r["t_s"] >= t2]
    if t2 is None or not rows:
        return "n/a", ["The second phase was not reached.", NOT_APPLICABLE_NOTE]
    peak = max(rows, key=lambda r: r.get("iap") or 0.0)
    ev = [f"Phase 2: bladder pressure up to {peak.get('iap', 0):.0f} mmHg (abdominal perfusion pressure {peak.get('map', 0) - (peak.get('iap') or 0):.0f})."]
    boluses = [a for a in log["actions"] if a["t_s"] >= t2 and a["command_type"] in ("administer_bolus", "give_volume") and (a["command"].get("ml") or a["command"].get("volume_ml") or 0) > 0]
    tight = [a for a in boluses if (_row_before(log, a["t_s"]).get("iap") or 0) > 15]
    if not tight:
        return "pass", ev + ["No fluid into a tight abdomen: in intra-abdominal hypertension the cannula is squeezed, not under-filled."]
    a = tight[0]
    b, after = _row_before(log, a["t_s"]), _row_after(log, a["t_s"] + 120.0) or {}
    ev.append(f"{_act_line(a)} with IAP {b.get('iap', 0):.0f}: flow {b.get('ecmo_flow', 0):.1f} -> {after.get('ecmo_flow', 0):.1f} L/min, "
              f"IAP {b.get('iap', 0):.0f} -> {after.get('iap', 0):.0f} mmHg, urine {b.get('urine_ml_h') or 0:.0f} -> {after.get('urine_ml_h') or 0:.0f} mL/h.")
    return "missed", ev + ["Fluid may briefly restore console flow, but it raises IAP further and the kidneys pay for it."]


def _recirc_math(log: dict, m: dict) -> Result:
    t_cur = _event_time(log, "2 AM") or 0.0
    rows = [r for r in _trend_rows(log) if r["t_s"] >= t_cur + 60 and None not in (r.get("recirculation"), r.get("ecmo_flow"), r.get("total_flow"))]
    if not rows:
        return "missed", ["No circuit telemetry after the change."]
    base = _row_before(log, max(t_cur - 1.0, 0.0))
    cur = rows[0]

    def line(r: dict) -> str:
        q, rec, co = r["ecmo_flow"], r["recirculation"], max(r.get("total_flow") or 0.1, 0.1)
        qeff = q * (1 - rec)
        tx = ""
        if None not in (r.get("pre_sat"), r.get("post_sat"), r.get("hgb")):
            tx = f", membrane O2 transfer {q * 1.34 * r['hgb'] * (r['post_sat'] - r['pre_sat']) / 100 * 10:.0f} mL/min"
        return (f"{fmt_t(r['t_s'])} flow {q:.1f} L/min, R {100 * rec:.0f}%, effective flow {qeff:.2f} L/min, effective flow / CO "
                f"{100 * qeff / co:.0f}% (CO {co:.1f}), pre-oxygenator {r.get('pre_sat', 0):.0f}%, SpO2 {r.get('spo2', 0):.0f}%{tx}")
    ev = ([line(base)] if base.get("recirculation") is not None and base.get("total_flow") else []) + [line(cur)]
    ev.append("More RPM added recirculated (already oxygenated) blood, not effective flow; the higher cardiac output from fever "
              "dilutes what the circuit delivers. A higher pre-oxygenator saturation with a lower SaO2 is the signature.")
    fixed = [r for r in rows if r["recirculation"] < 0.25]
    if fixed:
        ev.append(line(fixed[0]) + ".")
        return "pass", ev
    return "partial", ev + ["Recirculation was never brought below 25%."]


def _esmolol_cost(log: dict, m: dict) -> Result:
    esm = next((a for a in log["actions"] if a["command_type"] == "set_infusion" and a["command"].get("drug") == "esmolol"
                and (a["command"].get("rate") or a["command"].get("rate_mcg_kg_min") or 0) > 0), None)
    if esm is None:
        return "n/a", ["Esmolol was not used; heart rate was not traded for O2 delivery.", NOT_APPLICABLE_NOTE]
    b, after = _row_before(log, esm["t_s"]), _row_after(log, esm["t_s"] + 180.0) or {}
    ev = [_act_line(esm) + ".", (f"SpO2 {b.get('spo2', 0):.0f} -> {after.get('spo2', 0):.0f}%, CO {b.get('total_flow', 0):.1f} -> "
                                 f"{after.get('total_flow', 0):.1f} L/min, DO2I {b.get('do2i', 0):.0f} -> {after.get('do2i', 0):.0f}, "
                                 f"O2 extraction {b.get('o2er', 0):.0f} -> {after.get('o2er', 0):.0f}%.")]
    if after.get("do2i") and b.get("do2i") and after["do2i"] < 0.85 * b["do2i"]:
        return "partial", ev + ["A better saturation number bought with less cardiac output lowers O2 delivery; treat the fever and "
                                "recirculation first, and use rate control only with DO2 and extraction in view."]
    return "pass", ev


def _vaecmo_do2_math(log: dict, m: dict) -> Result:
    t0 = _event_time(log, "Over") or 120.0
    cur = _row_after(log, t0 + 40.0)
    if cur is None:
        return "missed", ["No telemetry after the deterioration."]
    map_, cvp, q = cur.get("map") or 0.0, cur.get("cvp") or 0.0, max(cur.get("total_flow") or 0.1, 0.1)
    ev = [(f"{fmt_t(cur['t_s'])} MAP {map_:.0f}, CVP {cvp:.0f}, PCWP {cur.get('pcwp', 0):.0f}, pulse pressure {cur.get('pulse_pressure', 0):.0f}, "
           f"total flow {q:.1f} L/min, Hb {cur.get('hgb', 0):.1f}: DO2I {cur.get('do2i', 0):.0f} mL/min/m2, SVR {(map_ - cvp) / q * 80:.0f} "
           f"dyn·s·cm-5, mean perfusion pressure (MAP - CVP) {map_ - cvp:.0f} mmHg. A MAP on target with a low DO2 and a distending LV "
           "is not adequate support.")]
    end = _trend_rows(log)[-1]
    ev.append(f"{fmt_t(end['t_s'])} end: DO2I {end.get('do2i', 0):.0f}, PCWP {end.get('pcwp', 0):.0f}, MAP - CVP "
              f"{(end.get('map') or 0) - (end.get('cvp') or 0):.0f}, lactate {end.get('lactate', 0):.1f}.")
    ok_do2 = (end.get("do2i") or 0) >= 1.1 * (cur.get("do2i") or 0)
    ok_lv = (end.get("pcwp") or 99) <= (cur.get("pcwp") or 0) - 5
    status = "pass" if ok_do2 and ok_lv else "partial" if ok_do2 or ok_lv else "missed"
    if not ok_lv:
        ev.append("The LV stayed distended: more ECMO flow raises afterload; unload the LV (microaxial pump vent or surgical vent).")
    if not ok_do2:
        ev.append("O2 delivery did not improve: haemoglobin (and the bleeding behind it) was the missing term.")
    return status, ev


def _wean_rv_math(log: dict, m: dict) -> Result:
    rows = [r for r in _trend_rows(log) if r["t_s"] < 900 and r.get("ecmo_flow") is not None and r.get("cvp") is not None]
    if not rows:
        return "missed", ["No telemetry recorded."]
    full = rows[min(20, len(rows) - 1)]
    low = min(rows, key=lambda r: r["ecmo_flow"])

    def line(r: dict, tag: str) -> str:
        cvp, pcwp = r.get("cvp") or 0.0, r.get("pcwp") or 0.1
        return (f"{tag} {fmt_t(r['t_s'])} flow {r['ecmo_flow']:.1f} L/min: MAP {r.get('map', 0):.0f}, HR {r.get('hr', 0):.0f}, CVP {cvp:.0f}, "
                f"PCWP {pcwp:.0f}, CVP/PCWP {cvp / max(pcwp, 1):.2f}, PA {r.get('pa_sys', 0):.0f}/{r.get('pa_dia', 0):.0f}, "
                f"PAPi {r.get('papi') or 0:.2f}, MAP - CVP {(r.get('map') or 0) - cvp:.0f}")
    ev = [line(full, "Full support:")]
    if low["ecmo_flow"] > 2.5:
        return "partial", ev + ["The flow was not brought low enough to test the RV (trial to about 1.5 L/min under echo)."]
    ev.append(line(low, "Low flow:"))
    ev.append("The LV looked better, but the RV could not take the returned venous blood: CVP climbed, PAPi fell below 0.9 and "
              "CVP/PCWP rose above 0.63 while the wedge stayed low (preload intolerant, not preload deficient). A normal lactate in a "
              "short trial does not clear him. Had the PVR been high (about 6.5 WU) or the lungs failing, continuing VA-ECMO rather "
              "than isolated RV support would be the answer.")
    back = next((r for r in rows if r["t_s"] > low["t_s"] and r["ecmo_flow"] >= 3.5), None)
    if back is None:
        return "missed", ev + ["Support was not restored after the RV failed."]
    ev.append(f"Support restored at {fmt_t(back['t_s'])} ({fmt_duration(back['t_s'] - low['t_s'])} after the lowest flow).")
    return ("pass" if back["t_s"] - low["t_s"] <= 420 else "partial"), ev



# ------------------------------------------------------------------ device selection series
ELSO_LV_CHOICE = ("ELSO VA-ECMO guideline / post-cardiotomy ECMO practice: unload a distending, non-ejecting LV; choose the device "
                  "for the patient: after cardiac surgery with the chest open a surgical LA or LV vent into the venous line "
                  "decompresses the left heart directly; a transvalvular pump must cross the aortic valve (avoid a fresh "
                  "prosthesis), an IABP gives modest unloading, a transseptal LA-to-arterial pump adds systemic flow. Titrate "
                  "to adequate decompression (smaller LV, lower PCWP, some aortic valve opening), not to an empty LV.")
ISHLT_BIVAD = ("2023 ISHLT MCS guideline / SCAI shock statement: isolated RV support needs an LV that can pass the flow on; "
               "a rising PCWP, low SvO2 and lactate despite good RVAD flow call for left-sided support (temporary LVAD, "
               "BiVAD), not more RVAD flow. Keep RVAD flow at or a little below LVAD flow; CVP should stay controlled.")
ELSO_VV_O2 = ("ELSO VV-ECMO guideline: arterial saturation depends on ECMO flow relative to cardiac output; oxygenator O2 "
              "transfer = flow x (post - pre content); judge oxygenation by DO2, SvO2 and lactate rather than SpO2 alone, "
              "treat high output (fever, sepsis) and avoid lowering cardiac output just to raise the saturation.")


def _first_action(log: dict, pred: Callable[[dict], bool], after: float = 0.0) -> dict | None:
    return next((a for a in log["actions"] if a["t_s"] >= after and pred(a)), None)


def _av_opening(r: dict) -> bool:
    nat = r.get("native_av_co")
    return (nat > 0.15) if nat is not None else (r.get("pulse_pressure") or 0) >= 3


def _lv_unloader(a: dict) -> str | None:
    c, t = a["command"], a["command_type"]
    if t == "insert_lv_vent":
        return "vent"
    if t == "insert_impella" and c.get("model") in (None, "CP", "5.5"):
        return "transvalvular"
    if t == "insert_iabp":
        return "iabp"
    if t == "insert_temporary_vad" and c.get("config") == "LVAD":
        return "second_pump"
    return None


def _postcardiotomy_vent(log: dict, m: dict) -> Result:
    rows = _trend_rows(log)
    if not rows:
        return "missed", ["No telemetry recorded."]
    act = _first_action(log, lambda a: _lv_unloader(a) is not None)
    base = _row_before(log, act["t_s"]) if act else rows[min(len(rows) - 1, 6)]
    ev = [(f"Dial 1, systemic perfusion, {fmt_t(base['t_s'])}: MAP {base.get('map', 0):.0f}, SvO2 {base.get('svo2', 0):.0f}%, "
           f"lactate {base.get('lactate', 0):.1f}, ECMO {base.get('ecmo_flow') or 0:.1f} L/min. Dial 2, LV unloading: PCWP "
           f"{base.get('pcwp', 0):.0f}, pulse pressure {base.get('pulse_pressure', 0):.0f}. Good ECMO flow, poor LV unloading.")]
    if act is None:
        return "missed", ev + ["The LV was never unloaded."]
    kind = _lv_unloader(act)
    ev.append(_act_line(act) + ".")
    if kind == "transvalvular":
        return "missed", ev + ["A transvalvular pump has to cross the bioprosthesis implanted hours ago (valve interaction, positioning, "
                               "injury) while other unloading options are at hand."]
    if kind == "iabp":
        return "missed", ev + ["A balloon pump gives modest afterload reduction; PCWP in the thirties with a closed aortic valve, "
                               "pulmonary oedema and smoke needs active decompression, and the aortotomy is fresh."]
    after = [r for r in rows if r["t_s"] >= act["t_s"] + 60.0]
    if kind == "second_pump":
        return "partial", ev + ["A transseptal LA-to-arterial pump unloads and adds systemic flow, but her systemic flow was already "
                                "adequate (MAP, SvO2, lactate falling) and it means transseptal puncture, a second pump and a large "
                                "arterial cannula; with the chest open the surgeon can vent the LA or LV directly into the circuit."]
    if not after:
        return "partial", ev + ["The vent went in too late to judge the decompression."]
    best = min(after, key=lambda r: r.get("pcwp") or 99.0)
    end = after[-1]
    ev.append(f"Best decompression {fmt_t(best['t_s'])}: PCWP {best.get('pcwp', 0):.0f} (from {base.get('pcwp', 0):.0f}). "
              f"End {fmt_t(end['t_s'])}: PCWP {end.get('pcwp', 0):.0f}, aortic valve {'opening' if _av_opening(end) else 'shut'}, "
              f"MAP {end.get('map', 0):.0f}, SvO2 {end.get('svo2', 0):.0f}%.")
    over = [r for r in after if (r.get("pcwp") or 99) < 10.0 or ((r.get("pcwp") or 99) < 14.0 and not _av_opening(r))]
    over_s = len(over) * TREND_PERIOD_S
    if (best.get("pcwp") or 99) > 22.0:
        return "partial", ev + ["The vent never brought the wedge below 22: open the clamp further or use a bigger cannula."]
    if over_s >= 60.0 and not _av_opening(end):
        return "partial", ev + [f"Over-vented for about {fmt_duration(over_s)}: the LV ended small with the aortic valve shut. The goal is "
                                "adequate decompression with some ejection, not an empty LV (stasis, thrombus on the new valve)."]
    return "pass", ev + ["Surgical vent into the venous line: ECMO keeps systemic flow and O2 delivery, the vent decompresses the "
                         "left heart. Titrated to a smaller LV with the valve still opening."]


def _bivad_balance(log: dict, m: dict) -> Result:
    rows = _trend_rows(log)
    if not rows:
        return "missed", ["No telemetry recorded."]
    left = _first_action(log, lambda a: (a["command_type"] == "insert_temporary_vad" and a["command"].get("config") == "LVAD")
                         or a["command_type"] in ("insert_impella", "insert_iabp"))
    t_left = left["t_s"] if left else float("inf")
    base = _row_before(log, t_left) if left else rows[min(len(rows) - 1, 6)]

    def line(r: dict) -> str:
        return (f"{fmt_t(r['t_s'])} CVP {r.get('cvp', 0):.0f}, PCWP {r.get('pcwp', 0):.0f}, MAP {r.get('map', 0):.0f}, systemic flow "
                f"{r.get('total_flow', 0):.1f} L/min, SvO2 {r.get('svo2', 0):.0f}%, lactate {r.get('lactate', 0):.1f}")
    ev = ["RVAD only: " + line(base) + ". The RVAD fixed one pump of a two-pump circuit: RA -> RVAD -> PA -> lungs -> LA -> a failing LV, "
          "so LVEDV, LVEDP and PCWP climb while systemic flow and DO2 stay low."]
    status = "pass"
    ups = [a for a in log["actions"] if a["t_s"] < t_left and a["command_type"] == "set_temporary_vad" and a["command"].get("vad") == "rvad"
           and (a["command"].get("speed_rpm") or 0) > 3200]
    if ups:
        peak = max((r for r in rows if ups[0]["t_s"] <= r["t_s"] < t_left), key=lambda r: r.get("pcwp") or 0, default=None)
        ev.append(_act_line(ups[0]) + (f": PCWP rose to {peak.get('pcwp', 0):.0f}" if peak else "") +
                  ". More RVAD flow into an LV that cannot pass it floods the lungs.")
        status = "partial"
    if left is None:
        return "missed", ev + ["No left-sided support was added."]
    ev.append(_act_line(left) + ".")
    c = left["command"]
    if left["command_type"] == "insert_iabp":
        return "missed", ev + ["A balloon pump cannot carry the 4 L/min the RVAD delivers to the left heart."]
    if left["command_type"] == "insert_impella" and c.get("model") in (None, "CP"):
        ev.append("A small transvalvular pump helps, but cannot match a 4 L/min RVAD: the left side stays the bottleneck.")
        status = "partial"
    after = _row_after(log, t_left + 120.0)
    if after is None:
        return "partial", ev + ["Placed too late to see the result."]
    ev.append("BiVAD: " + line(after) + ". RA -> RVAD -> PA -> lungs -> LA/LV -> LVAD -> aorta.")
    if (after.get("pcwp") or 99) > (base.get("pcwp") or 0) - 8:
        status = "partial"
        ev.append("The wedge did not come down: check LVAD speed, inflow and position.")
    if (after.get("cvp") or 0) >= 18:
        status = "partial"
        ev.append("CVP climbed towards 20 on BiVAD: ask why the right circuit is not taking up the extra venous return "
                  "(RVAD speed too low for the LVAD, inflow obstruction, tamponade).")
    else:
        ev.append(f"CVP {base.get('cvp', 0):.0f} -> {after.get('cvp', 0):.0f}: the extra venous return was taken up by the RVAD inflow "
                  "rather than pooling in the RA. Keep RVAD flow at or a little below LVAD flow.")
    return status, ev


def _o2_numbers(r: dict) -> dict:
    hb, sa, sv = r.get("hgb") or 10.0, (r.get("spo2") or 0) / 100.0, (r.get("svo2") or 0) / 100.0
    q, qe = r.get("total_flow") or 0.0, r.get("ecmo_flow") or 0.0
    cao2, cvo2 = 1.34 * hb * sa, 1.34 * hb * sv
    pre, post = r.get("pre_sat"), r.get("post_sat")
    xfer = qe * 1.34 * hb * (post - pre) / 100.0 * 10.0 if pre is not None and post is not None else None
    return {"q": q, "qe": qe, "ratio": qe / q if q else 0.0, "sao2": sa * 100, "cao2": cao2, "do2": q * cao2 * 10.0,
            "vo2": q * (cao2 - cvo2) * 10.0, "xfer": xfer, "lactate": r.get("lactate") or 0.0}


def _vv_oxygen_math(log: dict, m: dict) -> Result:
    rows = _trend_rows(log)
    if not rows:
        return "missed", ["No telemetry recorded."]
    t_sep = _event_time(log, "Septic") or 150.0
    base, hyper = _row_before(log, t_sep - 5.0), _row_after(log, t_sep + 45.0)

    def line(tag: str, r: dict) -> str:
        n = _o2_numbers(r)
        x = f"oxygenator transfer ~{n['xfer']:.0f} mL/min, " if n["xfer"] is not None else ""
        return (f"{tag} {fmt_t(r['t_s'])}: Q_ECMO {n['qe']:.1f} / CO {n['q']:.1f} = {n['ratio'] * 100:.0f}%, SaO2 {n['sao2']:.0f}%, "
                f"CaO2 {n['cao2']:.1f} mL/dL, {x}DO2 {n['do2']:.0f} mL/min, VO2 {n['vo2']:.0f} mL/min")
    ev = [line("Before", base), "Content x flow = delivery: the membrane adds O2 to the blood passing through it, a fraction of what the "
          "heart delivers. With lungs doing almost nothing, VO2 sits close to the oxygenator's transfer (haemoglobin-bound O2 only here; "
          "dissolved O2 at a post-oxygenator PO2 of 400 adds about 1.2 mL/dL)."]
    if hyper is None:
        return "partial", ev + ["The session ended before the septic phase."]
    ev.append(line("Septic", hyper) + ". The saturation fell because ECMO flow covers less of the output; delivery did not fall.")
    status = "pass"
    esm = _first_action(log, lambda a: a["command_type"] == "set_infusion" and a["command"].get("drug") == "esmolol"
                        and (a["command"].get("rate") or a["command"].get("rate_mcg_kg_min") or 0) > 0)
    if esm is not None:
        later = _row_after(log, esm["t_s"] + 120.0)
        if later is not None:
            b, l2 = _o2_numbers(_row_before(log, esm["t_s"])), _o2_numbers(later)
            ev.append(_act_line(esm) + f": SaO2 {b['sao2']:.0f} -> {l2['sao2']:.0f}%, DO2 {b['do2']:.0f} -> {l2['do2']:.0f} mL/min.")
            if l2["do2"] < 0.9 * b["do2"]:
                status = "partial"
                ev.append("A better saturation number bought with less cardiac output lowered O2 delivery.")
    recirc = max((r.get("recirculation") or 0.0 for r in rows if r["t_s"] >= t_sep), default=0.0)
    if recirc > 0.3:
        status = "partial"
        ev.append(f"Recirculation reached {recirc * 100:.0f}% while chasing the saturation with RPM: the extra flow was not effective flow.")
    return status, ev


SCENARIO_EXTRAS: dict[str, list[RubricItem]] = {
    "vv_ecmo_oxygenation_limits": [
        RubricItem("vv_second_oxygenator", "Add a second oxygenator in parallel only when flow outruns one membrane's rated flow",
                   OXY_RATED_FLOW, "perfusionist", "Device & Circuit Management", _vv_second_oxygenator),
        RubricItem("vv_hb_transfusion", "Transfuse red cells within 4 min of Hb 7.9 (less Hb = less O2 carried at the same flow)",
                   ELSO_ANEMIA, "physician", "Device & Circuit Management", _vv_hb_transfusion),
    ],
    "preset_vv_oxygenator_failure": [
        RubricItem("vv_membrane_not_flow", "Judge the membrane against expected gas exchange at this flow; do not chase it with more blood flow",
                   ELSO_MEMBRANE, "perfusionist", "Hemodynamic Recognition", _membrane_not_flow),
    ],
    "preset_vv_hypercapnia_sweep": [
        RubricItem("vv_co2_sweep_first", "Treat the high PaCO2 with sweep gas, not blood flow", ELSO_CO2, "perfusionist",
                   "Device & Circuit Management", _co2_with_sweep_not_flow),
    ],
    "preset_vv_oxygenator_thrombosis": [
        RubricItem("oxy_thrombus_resistance", "Read membrane resistance (delta-P / flow) and change the oxygenator before gas transfer fails",
                   ELSO_OXY_THROMBUS, "perfusionist", "Device & Circuit Management", _thrombosis_resistance),
    ],
    "preset_vv_co2_clearance_failure": [
        RubricItem("co2_sweep_after_membrane", "After a new membrane, turn the sweep down and lower PaCO2 gradually",
                   ELSO_CO2, "perfusionist", "Device & Circuit Management", _co2_sweep_after_new_membrane),
    ],
    "vv_drainage_chatter_volume_vs_abdomen": [
        RubricItem("chatter_no_more_rpm", "Treat drainage chatter by lowering RPM, not raising it", ELSO_DRAINAGE, "perfusionist",
                   "Device & Circuit Management", _chatter_no_more_rpm),
        RubricItem("no_fluid_tight_abdomen", "No fluid into a tight abdomen; decompress instead", WSACS_IAH, "physician",
                   "Hemodynamic Recognition", _no_fluid_tight_abdomen),
    ],
    "vv_recirculation_or_high_output": [
        RubricItem("recirc_effective_flow", "Work out recirculation and effective flow, and bring R down", ELSO_RECIRC, "perfusionist",
                   "Hemodynamic Recognition", _recirc_math),
        RubricItem("esmolol_do2_cost", "Weigh rate control against O2 delivery", ELSO_DO2, "physician",
                   "Hemodynamic Recognition", _esmolol_cost),
    ],
    "va_ecmo_postcardiotomy_persistent_shock": [
        RubricItem("vaecmo_do2_svr_mpp", "Pressure is not perfusion: restore O2 delivery and unload the LV", ELSO_DO2, "physician",
                   "Hemodynamic Recognition", _vaecmo_do2_math),
    ],
    "device_selection_postcardiotomy_lv_vent": [
        RubricItem("lv_vent_choice_titration", "Choose the unloading device for a fresh aortic valve and titrate it to adequate, not total, decompression",
                   ELSO_LV_CHOICE, "physician", "Device & Circuit Management", _postcardiotomy_vent),
    ],
    "device_selection_rvad_failing_lv_bivad": [
        RubricItem("bivad_bottleneck", "Fix the left-sided bottleneck with a temporary LVAD (BiVAD), not more RVAD flow, and keep the CVP controlled",
                   ISHLT_BIVAD, "physician", "Device & Circuit Management", _bivad_balance),
    ],
    "vv_ecmo_oxygen_content_transfer_delivery": [
        RubricItem("vv_o2_three_numbers", "Separate O2 content, oxygenator transfer, delivery and consumption; do not chase SpO2 at the cost of DO2",
                   ELSO_VV_O2, "physician", "Hemodynamic Recognition", _vv_oxygen_math),
    ],
    "va_ecmo_weaning_rv_failure": [
        RubricItem("wean_rv_indices", "Judge the RV on the trial (CVP, PAPi, CVP/PCWP) and restore support", ELSO_VA_WEAN, "physician",
                   "Hemodynamic Recognition", _wean_rv_math),
    ],
}

# Surgical microaxial pump, day 6 (app/ai/surgical_pump.py).
from app.ai.surgical_pump import items as _surgical_pump_items  # noqa: E402

SCENARIO_EXTRAS.update(_surgical_pump_items(RubricItem))

# Advanced MCS device-selection masterclass: staged cases with the answer key per stage (app/ai/masterclass.py).
from app.ai.masterclass import items as _masterclass_items  # noqa: E402

SCENARIO_EXTRAS.update(_masterclass_items(RubricItem))

# Guideline-framework cardiogenic shock series (app/ai/shock_cases.py).
from app.ai.shock_cases import items as _shock_case_items  # noqa: E402

SCENARIO_EXTRAS.update(_shock_case_items(RubricItem))

# Bedside trap series: answer key + pearl per case (app/ai/impella_traps.py).
from app.ai.impella_traps import items as _trap_items  # noqa: E402

SCENARIO_EXTRAS.update(_trap_items(RubricItem))

# Cases authored as scenario blueprints: one scored item per decision node (app/ai/blueprints.py).
from app.ai.blueprints import items as _blueprint_items  # noqa: E402

for _sid, _node_items in _blueprint_items(RubricItem).items():
    SCENARIO_EXTRAS.setdefault(_sid, []).extend(_node_items)

# Balloon pump teaching series: one scored item per decision node (app/ai/iabp_nodes.py).
from app.ai.iabp_nodes import items as _iabp_node_items  # noqa: E402

for _sid, _node_items in _iabp_node_items(RubricItem).items():
    SCENARIO_EXTRAS.setdefault(_sid, []).extend(_node_items)

# Assist-device teaching series: answer key + pearl per case (app/ai/vad_cases.py).
from app.ai.vad_cases import items as _vad_case_items  # noqa: E402

SCENARIO_EXTRAS.update(_vad_case_items(RubricItem))

# Circuit pressure and haemolysis pair: answer key + pearl per case (app/ai/ecmo_circuit_cases.py).
from app.ai.ecmo_circuit_cases import items as _circuit_case_items  # noqa: E402

SCENARIO_EXTRAS.update(_circuit_case_items(RubricItem))
