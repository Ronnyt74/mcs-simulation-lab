"""Guideline framework for cardiogenic shock debriefs.

Reads the session log and lays it out the way the guidance asks a team to think: which SCAI stage the
patient was in minute by minute, which phenotype, and seven steps (stage, profile, shock team, drugs,
support, unload, reassess). Each step shows what the log recorded next to the recommendation it is judged
against, with its class and level of evidence where the source states one.

The panel is formative: it adds nothing to the score. Scored items stay in the case rubric.

Staging follows the published 2022 SCAI criteria (lactate, perfusion, pressure, response to treatment)
and is computed from telemetry, so it approximates a bedside stage: examination findings, liver tests and
the arrest modifier are not in the trend data.
"""

from __future__ import annotations

from app.ai.masterclass import _act, _any, _first, _is, _said
from app.engine.event_logger import fmt_duration, fmt_t
from app.models.debrief import FrameworkStep, ShockFramework, StagePoint

SCAI = "SCAI SHOCK Stage Classification, 2022 update (Naidu et al.)"
SCAI_QI = "SCAI quality-improvement tip: mechanical circulatory support in cardiogenic shock"
TMCS = "2025 EACTS/STS/AATS guidelines on temporary MCS in adult cardiac surgery (Potapov et al.)"
ACS = "2025 ACC/AHA/ACEP/NAEMSP/SCAI acute coronary syndromes guideline"
ACC = "2025 ACC concise clinical guidance on cardiogenic shock (Sinha et al.)"

FRAMEWORK_REFERENCES = [
    "Naidu SS, Baran DA, Jentzer JC, et al. SCAI SHOCK Stage Classification Expert Consensus Update. J Am Coll Cardiol 2022;79(9):933-946.",
    "Potapov EV, et al. EACTS/STS/AATS Guidelines on temporary mechanical circulatory support in adult cardiac surgery. Eur J Cardiothorac Surg 2025. doi:10.1093/ejcts/ezaf330.",
    "Sinha SS, Morrow DA, Kapur NK, Kataria R, Roswell RO. 2025 Concise Clinical Guidance: Evaluation and Management of Cardiogenic Shock. J Am Coll Cardiol 2025. doi:10.1016/j.jacc.2025.02.018.",
    "2025 ACC/AHA/ACEP/NAEMSP/SCAI Guideline for the Management of Patients With Acute Coronary Syndromes.",
    "SCAI quality-improvement tip: Mechanical Circulatory Support in Cardiogenic Shock (scai.org).",
]

#: Cases debriefed against the framework.
NEW_CASES = ("shock_ami_before_the_pump", "shock_normal_blood_pressure", "shock_rv_infarct_clear_lungs",
             "shock_low_output_after_cabg", "shock_when_not_to_offer_a_pump")
FRAMEWORK_CASES = frozenset(NEW_CASES) | {
    "mixed_biventricular_shock_preserved_lungs", "cs_va_ecmo_lv_distension", "ecpella_shock", "ecpella_stemi_lv_distension_suction",
    "preset_va_ecmo_lv_distension", "preset_la_fa_vad_shock", "preset_rv_failure_impella_rp", "va_ecmo_postcardiotomy_persistent_shock",
    "impella_trap_normal_pump_inadequate_support", "device_selection_post_mi_vsd_ecpella", "device_selection_papillary_rupture_mr",
    "device_selection_myocarditis_wean", "device_selection_rvad_failing_lv_bivad", "va_ecmo_cannulation_lv_distension", "lvad_acute_rv_failure_suction",
}
ORDER = "ABCDE"
VIS_HIGH = 20.0
HOLD_S = 20.0  # a stage must last this long to be shown

DEVICE = _any(_is("insert_impella"), _is("insert_iabp"), _is("initiate_ecmo", mode="VA"), _is("insert_temporary_vad"))
DEVICE_NAME = {"insert_iabp": "intra-aortic balloon pump", "initiate_ecmo": "VA-ECMO"}


def device_name(a: dict) -> str:
    c = a["command"]
    if a["command_type"] == "insert_impella":
        return {"RP": "right-sided microaxial pump", "5.5": "surgical microaxial pump"}.get(c.get("model", "CP"), "percutaneous microaxial pump")
    if a["command_type"] == "insert_temporary_vad":
        return f"temporary {c.get('config', 'VAD')}"
    return DEVICE_NAME.get(a["command_type"], a["command_type"])


# ------------------------------------------------------------------ SCAI stage
def stage_rows(log: dict) -> list[tuple[float, str, str]]:
    """(t, stage, why) for every 1 Hz sample."""
    out: list[tuple[float, str, str]] = []
    rows = log.get("trends", [])
    if not rows:
        return out
    base_vis = rows[0].get("vis") or 0.0
    base_lac = rows[0].get("lactate") or 1.0
    dev = _first(log, DEVICE)
    treated = base_vis > 0 or (rows[0].get("device_flow") or 0) > 0.2
    for r in rows:
        lac, m, sbp, hr = r.get("lactate") or 1.0, r.get("map") or 0.0, r.get("sbp") or 999.0, r.get("hr") or 0.0
        urine, v = r.get("urine_ml_h"), r.get("vis") or 0.0
        treated = treated or v > 0
        hypoperfused = lac >= 2.0
        if lac >= 8.0 or m < 40:
            out.append((r["t_s"], "E", f"lactate {lac:.1f}, MAP {m:.0f}"))
        elif hypoperfused:
            worse = []
            if v >= base_vis + 5:
                worse.append(f"vasoactive score up from {base_vis:.0f} to {v:.0f}")
            if dev and r["t_s"] >= dev["t_s"]:
                worse.append("a device was needed")
            if lac >= base_lac + 0.5:
                worse.append(f"lactate up from {base_lac:.1f} to {lac:.1f}")
            out.append((r["t_s"], "D", "still hypoperfused and " + ", ".join(worse)) if worse
                       else (r["t_s"], "C", f"hypoperfused: lactate {lac:.1f}, MAP {m:.0f}"))
        elif treated or (dev and r["t_s"] >= dev["t_s"]):
            out.append((r["t_s"], "C", f"perfused on treatment: lactate {lac:.1f}, MAP {m:.0f}"
                        + (f", urine {urine:.0f} mL/h" if urine is not None else "")))
        elif sbp < 90 or m < 60 or hr >= 100:
            out.append((r["t_s"], "B", f"MAP {m:.0f}, heart rate {hr:.0f}, lactate normal at {lac:.1f}"))
        else:
            out.append((r["t_s"], "A", f"MAP {m:.0f}, lactate {lac:.1f}"))
    return out


def stage_points(log: dict) -> list[StagePoint]:
    """Stage changes that lasted at least HOLD_S."""
    pts: list[StagePoint] = []
    rows = stage_rows(log)
    i = 0
    while i < len(rows):
        j = i
        while j + 1 < len(rows) and rows[j + 1][1] == rows[i][1]:
            j += 1
        if (rows[j][0] - rows[i][0] >= HOLD_S or not pts) and (not pts or pts[-1].stage != rows[i][1]):
            pts.append(StagePoint(t_s=rows[i][0], t=fmt_t(rows[i][0]), stage=rows[i][1], why=rows[i][2]))  # type: ignore[arg-type]
        i = j + 1
    return pts


def phenotype(r: dict) -> str:
    cvp, pcwp, papi, ci = (r.get(k) or 0.0 for k in ("cvp", "pcwp", "papi", "ci"))
    left = pcwp > 15
    right = cvp > 15 or (cvp > 12 and papi < 0.9 and cvp / max(pcwp, 1) > 0.63)
    name = ("biventricular" if left and right else "LV-dominant" if left else "RV-dominant" if right else "no congested ventricle")
    return (f"{name}: CVP {cvp:.0f}, wedge {pcwp:.0f}, CVP/wedge {cvp / max(pcwp, 1):.2f}, PAPi {papi:.1f}, CI {ci:.1f}, "
            f"cardiac power output {r.get('cpo') or 0:.2f} W, SVR {r.get('svr') or 0:.0f}")


# ------------------------------------------------------------------ steps
def _diag(log: dict, *types: str, after: float = -1.0) -> dict | None:
    return next((d for d in log.get("diagnostics", []) if d["type"] in types and d["t_s"] > after), None)


def _row(log: dict, t: float) -> dict:
    rows = log.get("trends", [])
    return next((r for r in rows if r["t_s"] >= t), rows[-1] if rows else {})


def _step(key: str, title: str, status: str, evidence: list[str], rec: str, grade: str | None, source: str) -> FrameworkStep:
    return FrameworkStep(key=key, title=title, status=status, evidence=evidence, recommendation=rec, grade=grade, source=source)  # type: ignore[arg-type]


def framework_steps(log: dict) -> list[FrameworkStep]:
    sid = log["scenario_id"]
    rows = log["trends"]
    steps: list[FrameworkStep] = []

    said = _said(log, "scai", "stage a", "stage b", "stage c", "stage d", "stage e")
    steps.append(_step(
        "stage", "Recognise and stage", "met" if said and said["t_s"] <= 300 else "partial" if said else "not_met",
        [f"A SCAI stage was said out loud at {said['t']}." if said else "Nobody said a SCAI stage out loud."],
        "Stage by perfusion, not by blood pressure alone, and stage again through the course. Support is most appropriate from stage C.",
        None, f"{SCAI}; {SCAI_QI}"))

    co, echo = _diag(log, "hemodynamics"), _diag(log, "tee")
    ev = [f"Cardiac output study at {co['t']}." if co else "No cardiac output study.", f"Echo at {echo['t']}." if echo else "No echo.",
          "At the start: " + phenotype(_row(log, 20)) + "."]
    steps.append(_step(
        "profile", "Profile the ventricles", "met" if co and echo else "partial" if co or echo else "not_met", ev,
        "Use echo and pulmonary artery catheter data to decide which ventricle is failing: wedge 15 or more, CVP above 15, "
        "PAPi below 1.0, CVP/wedge above 0.63, cardiac power output below 0.6 W.", None, f"{SCAI_QI}; {ACC}"))

    team = _said(log, "shock team", "shock call", "heart team", "cardiac surg", "ct surg", "interventional")
    steps.append(_step(
        "team", "Call the shock team", "met" if team else "not_met",
        [f"Shock team or surgeon brought in at {team['t']}." if team else "No shock team call was heard."],
        "Discuss the type and mode of temporary support in an interdisciplinary shock team.", "Class I, level B", TMCS))

    dev = _first(log, DEVICE)
    on_at_start = (rows[0].get("device_flow") or 0) > 0.2 or bool(rows[0].get("iabp_in"))
    until = dev["t_s"] if dev else float("inf")
    before = [r for r in rows if r["t_s"] <= until]
    peak = max(before, key=lambda r: r.get("vis") or 0.0)
    v0, vp = rows[0].get("vis") or 0.0, peak.get("vis") or 0.0
    ev = [f"Vasoactive-inotropic score {v0:.0f} at the start, highest {vp:.0f} at {fmt_t(peak['t_s'])}" + (" before the device." if dev else ".")]
    if on_at_start:
        status = "info"
    else:
        status = "not_met" if vp >= VIS_HIGH and vp >= v0 + 5 and not dev else "partial" if vp >= VIS_HIGH and vp >= v0 + 5 else "met"
    steps.append(_step(
        "drugs", "Use drugs at the lowest dose that works", status, ev,
        "Norepinephrine is a reasonable first vasopressor, at the lowest effective dose. An escalating need for vasoactive drugs, or a "
        "rising lactate, should be considered an indication for temporary support.", "Class IIa, level B (escalation as an indication)", f"{ACC}; {TMCS}"))

    steps.append(_support_step(sid, log, dev, on_at_start))

    ecmo = _first(log, _is("initiate_ecmo", mode="VA"))
    if ecmo or any((r.get("ecmo_flow") or 0) > 0.5 for r in rows):
        t0 = ecmo["t_s"] if ecmo else 0.0
        vent = _first(log, _any(_is("insert_impella", model="CP"), _is("insert_impella", model="5.5"), _is("insert_lv_vent"), _is("insert_iabp")))
        already = (rows[0].get("impella_p") is not None)
        worst = max((r.get("pcwp") or 0 for r in rows if r["t_s"] >= t0 + 60), default=0)
        steps.append(_step(
            "unload", "Unload the left ventricle on VA-ECMO", "met" if vent or already or worst < 18 else "not_met",
            [f"Unloading: {device_name(vent)} ({_act(vent)})." if vent and vent["command_type"] != "insert_lv_vent" else f"Surgical vent ({_act(vent)})."
             if vent else "A left-sided pump was already in." if already else "No unloading device was added.", f"Highest wedge on ECMO {worst:.0f} mmHg."],
            "Retrograde flow raises LV afterload. Active unloading should be considered when the wedge is high or the LV distends.",
            None, f"{TMCS}; {SCAI_QI}"))

    anchor = dev["t_s"] if dev else 0.0
    again = _diag(log, "abg", "labs", "hemodynamics", after=anchor + 60 if dev else 240)
    lac0, lac1 = rows[0].get("lactate"), rows[-1].get("lactate")
    ev = [f"Perfusion rechecked at {again['t']}." if again else "No gas, labs or cardiac output study was repeated after treatment."]
    if lac0 is not None and lac1 is not None:
        ev.append(f"Lactate {lac0:.1f} at the start, {lac1:.1f} at the end.")
    steps.append(_step(
        "reassess", "Reassess, then plan the exit", "met" if again else "not_met", ev,
        "Repeat perfusion labs every 2 to 4 hours early on, and more often when severe. Check readiness to wean every day.", None, f"{ACC}; {SCAI_QI}"))
    return steps


#: Per case: predicate for a fitting device, what fits, recommendation, grade, source.
_LEFT = _any(_is("insert_impella", model="CP"), _is("insert_impella", model="5.5"))
_RIGHT = _any(_is("insert_impella", model="RP"), _is("insert_temporary_vad", config="RVAD"))
_FIT = {
    "shock_ami_before_the_pump": (
        _LEFT, "In selected patients with STEMI and severe or refractory shock, a microaxial pump is reasonable to reduce death. "
        "Routine balloon pump or VA-ECMO is not recommended (class 3, no benefit).", "Class 2a, level B-R", ACS),
    "shock_rv_infarct_clear_lungs": (
        _RIGHT, "Match the device to the failing ventricle: a right-sided pump for RV-dominant shock, VA-ECMO when both ventricles or the lungs fail.",
        None, f"{SCAI_QI}; {ACC}"),
    "shock_low_output_after_cabg": (
        _any(_LEFT, _is("initiate_ecmo", mode="VA"), _is("insert_temporary_vad", config="LVAD")),
        "Temporary support is recommended for low cardiac output syndrome after a cardiac procedure, before severe organ dysfunction.",
        "Class I, level B", TMCS),
    "shock_normal_blood_pressure": (
        _any(_LEFT, _is("insert_iabp")), "Temporary support is recommended when a patient waiting for a durable LVAD or transplant deteriorates "
        "despite medical therapy.", "Class I, level B", TMCS),
}


def _support_step(sid: str, log: dict, dev: dict | None, on_at_start: bool) -> FrameworkStep:
    title = "Support: right time, right device"
    if sid == "shock_when_not_to_offer_a_pump":
        return _step("support", "Support: decide whether to offer it", "not_met" if dev else "met",
                     [f"A device was placed: {device_name(dev)} ({_act(dev)})." if dev else "No device was placed."],
                     "Temporary support is not recommended after an unwitnessed arrest, with severe irreversible neurological injury, with a life "
                     "expectancy under one year, or against the patient's known wishes.", "Class III, level C", TMCS)
    if dev:
        r = _row(log, dev["t_s"])
        stage = next((s for t, s, _ in stage_rows(log) if t >= max(0.0, dev["t_s"] - 2)), "?")
        ev = [f"First device: {device_name(dev)} at {dev['t']}, stage {stage} just before, lactate {r.get('lactate') or 0:.1f}, "
              f"vasoactive score {r.get('vis') or 0:.0f}."]
    else:
        ev = ["Support was already running when the case opened." if on_at_start else "No device was placed."]
    if sid in _FIT:
        fits, rec, grade, source = _FIT[sid]
        good = _first(log, fits)
        if dev and good is not dev:
            ev.append("The first device does not fit this phenotype." + (f" Later: {device_name(good)} at {good['t']}." if good else ""))
        status = "met" if good and good is dev else "partial" if good or dev else "not_met"
        return _step("support", title, status, ev, rec, grade, source)
    return _step("support", title, "info", ev, "Start temporary support before severe organ dysfunction develops, and match it to the failing "
                 "ventricle and the lungs.", "Class I, level B (timing)", f"{TMCS}; {SCAI_QI}")


def shock_framework(log: dict) -> ShockFramework | None:
    """The framework panel, or None for cases that are not cardiogenic shock."""
    if log.get("scenario_id") not in FRAMEWORK_CASES or len(log.get("trends", [])) < 2:
        return None
    points = stage_points(log)
    worst = max(points, key=lambda p: ORDER.index(p.stage))
    last = stage_rows(log)[-1]
    return ShockFramework(
        start_stage=points[0].stage, worst_stage=worst.stage, end_stage=last[1], stages=points,  # type: ignore[arg-type]
        phenotype=phenotype(_row(log, 20)), steps=framework_steps(log),
        note="Stages are computed from lactate, blood pressure, heart rate, drug doses and devices in the session log, using the 2022 SCAI "
             "criteria. This panel guides the discussion and does not change the score.",
        references=FRAMEWORK_REFERENCES, duration=fmt_duration(log.get("duration_s")))
