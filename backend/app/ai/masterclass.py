"""Debrief items for the Advanced MCS Device Selection Masterclass cases (device_selection_* staged cases).

Each case runs in stages separated by scripted time jumps ("Stage 2: ...", "Stage 3: ..." scenario events).
The debrief item walks the stages: what the monitor showed at each one (from the session's 1 Hz trend),
the bedside calculations from those numbers, what the team did, and the answer key for that stage.
Status comes from the team's device choices at the decision points.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.engine.event_logger import fmt_t

Result = tuple[str, list[str]]

MASTERCLASS = ("Advanced MCS device-selection masterclass (staged answer key): choose the device for the physiology, then re-ask at "
               "every stage where blood is accumulating, which compartment is underfilled, what pressure head the pump works against, "
               "whether blood is recirculating, and what happens to the next compartment if this device's flow goes up.")


SYNTHESIS = ("Synthesis, four mechanisms of ineffective MCS flow: (1) recirculation (pump -> aorta -> regurgitant valve or shunt -> pump); "
             "(2) dynamic obstruction (more contractility, less filling or less afterload narrows the LVOT); (3) excessive downstream "
             "resistance (an RVAD's pressure head rises against high PVR and its flow falls); (4) serial pump mismatch (RVAD delivery "
             "greater than LV clearance, or ECMO drainage greater than LV filling). Before adding a device or speed ask: where is blood "
             "accumulating, which compartment is underfilled, what pressure head is the pump working against, is blood recirculating, "
             "and what happens to the next compartment if this device's flow goes up?")


@dataclass(frozen=True)
class Stage:
    label: str
    prefix: str | None  # scenario-event description prefix that opens the stage (None = T+00:00)
    lag_s: float  # how long after the stage opens to read the monitor
    key: str  # the answer key for this stage


def _rows(log: dict) -> list[dict]:
    return log.get("trends", [])


def _event_time(log: dict, prefix: str) -> float | None:
    ev = next((e for e in log.get("scenario_events", []) if e["note"].startswith(prefix)), None)
    return ev["t_s"] if ev else None


def _row_at(log: dict, t: float) -> dict | None:
    rows = _rows(log)
    after = next((r for r in rows if r["t_s"] >= t), None)
    return after or (rows[-1] if rows else None)


def _num(r: dict, k: str) -> float:
    v = r.get(k)
    return float(v) if isinstance(v, (int, float)) else 0.0


def snapshot(r: dict) -> str:
    cvp, pcwp = _num(r, "cvp"), _num(r, "pcwp")
    pa_s, pa_d = _num(r, "pa_sys"), _num(r, "pa_dia")
    parts = [f"MAP {_num(r, 'map'):.0f}", f"CVP {cvp:.0f}", f"PA {pa_s:.0f}/{pa_d:.0f}", f"PCWP {pcwp:.0f}",
             f"pulse pressure {_num(r, 'pulse_pressure'):.0f}", f"systemic flow {_num(r, 'total_flow'):.1f} L/min",
             f"SvO2 {_num(r, 'svo2'):.0f}%", f"lactate {_num(r, 'lactate'):.1f}"]
    if r.get("ecmo_flow") is not None:
        parts.append(f"ECMO {_num(r, 'ecmo_flow'):.1f} L/min")
    if r.get("spo2_lower") is not None and abs(_num(r, "spo2") - _num(r, "spo2_lower")) >= 3:
        parts.append(f"right radial SpO2 {_num(r, 'spo2'):.0f}% vs femoral {_num(r, 'spo2_lower'):.0f}%")
    papi = (pa_s - pa_d) / max(cvp, 1.0)
    calc = f"PAPi {papi:.2f}, CVP/PCWP {cvp / max(pcwp, 1.0):.2f}"
    return ", ".join(parts) + f". [{calc}]"


def _first(log: dict, pred: Callable[[dict], bool], after: float = 0.0, before: float = float("inf")) -> dict | None:
    return next((a for a in log["actions"] if after <= a["t_s"] < before and pred(a)), None)


def _is(t: str, **fields: object) -> Callable[[dict], bool]:
    def pred(a: dict) -> bool:
        return a["command_type"] == t and all(a["command"].get(k) == v for k, v in fields.items())
    return pred


def _any(*preds: Callable[[dict], bool]) -> Callable[[dict], bool]:
    return lambda a: any(p(a) for p in preds)


def _act(a: dict) -> str:
    c = a["command"]
    bits = [f"{k} {v}" for k, v in c.items() if k != "type" and v is not None]
    return f"{a['t']} {a['command_type']} ({', '.join(bits)})"


def _said(log: dict, *words: str, after: float = 0.0) -> dict | None:
    for c in log.get("communications", []):
        if c["t_s"] < after or c.get("actor", {}).get("kind") not in (None, "human"):
            continue
        text = (c.get("text") or "").lower()
        if any(w in text for w in words):
            return c
    return None


LEFT_PUMPS = _any(_is("insert_impella", model="CP"), _is("insert_impella", model="5.5"), _is("insert_impella"))
VA_ECMO = _is("initiate_ecmo", mode="VA")


def staged(stages: list[Stage], judge: Callable[[dict, dict[str, float]], Result]) -> Callable[[dict, dict], Result]:
    def evaluate(log: dict, m: dict) -> Result:
        if not _rows(log):
            return "missed", ["No telemetry recorded."]
        starts: dict[str, float] = {}
        lines: list[str] = []
        for s in stages:
            t0 = 0.0 if s.prefix is None else _event_time(log, s.prefix)
            if t0 is None:
                lines.append(f"{s.label}: not reached in this session. Answer key: {s.key}")
                continue
            starts[s.label] = t0
            r = _row_at(log, t0 + s.lag_s)
            seen = f"{fmt_t(r['t_s'])} {snapshot(r)}" if r else "no telemetry"
            lines.append(f"{s.label} ({seen}) Answer key: {s.key}")
        status, judged = judge(log, starts)
        return status, judged + lines + [SYNTHESIS]
    return evaluate


# ------------------------------------------------------------------ case 1: post-MI VSD
def _vsd_judge(log: dict, starts: dict[str, float]) -> Result:
    ev: list[str] = []
    status = "pass"
    t2 = starts.get("Stage 2", float("inf"))
    oxi = _first(log, _is("order_lab_panel", panel="oximetry_run"))
    if oxi or _said(log, "step up", "step-up", "ra sat", "qp/qs", "right atrial sat"):
        ev.append("Shunt read correctly" + (f" ({_act(oxi)})" if oxi else "") + ": the PA saturation is RA blood plus oxygenated LV blood "
                  "crossing the defect, so it overstates mixed venous. Qp/Qs = (SaO2 - SvO2) / (SpvO2 - SpaO2), e.g. (96 - 50) / (98 - 75) = 2.0.")
    else:
        ev.append("The PA saturation was not questioned. With a left-to-right VSD use the RA (or (3 x SVC + IVC) / 4) saturation as mixed "
                  "venous; an oximetry run shows the step-up.")
        status = "partial"
    ecmo = _first(log, VA_ECMO, before=t2)
    iabp = _first(log, _is("insert_iabp"), before=t2)
    if ecmo:
        ev.append(f"VA-ECMO chosen before the time jump ({_act(ecmo)}).")
    else:
        ev.append("VA-ECMO was not started by the team (the time jump put him on it)." + (" A balloon pump alone was placed: it lowers afterload "
                  "and can reduce the shunt, but cannot carry biventricular shock with lactate near 7." if iabp else ""))
        status = "partial"
    unload = _first(log, _any(LEFT_PUMPS, _is("insert_lv_vent")), after=min(t2, ecmo["t_s"] if ecmo else t2))
    if unload:
        ev.append(f"LV unloaded on ECMO ({_act(unload)}): lower LV pressure means less LV distension and a smaller left-to-right shunt.")
    else:
        ev.append("No LV unloading on VA-ECMO: the retrograde flow raised LV afterload, the wedge and the shunt.")
        status = "missed" if status != "pass" else "partial"
    t3 = starts.get("Stage 3")
    if t3 is not None:
        down = _first(log, _any(lambda a: a["command_type"] == "set_impella" and (a["command"].get("p_level") or 9) <= 7,
                                lambda a: a["command_type"] == "set_ecmo" and (a["command"].get("rpm") or 0) >= 3400), after=t3)
        if down:
            ev.append(f"Over-unloading corrected ({_act(down)}): an LV emptied below RV pressure reverses the shunt; RV blood then reaches the "
                      "aortic root and desaturates the right radial while the femoral gas and post-oxygenator gas stay normal.")
        else:
            ev.append("The over-unloaded LV was left at full microaxial pump speed: shunt reversal (right-to-left) and upper-body desaturation persisted.")
            status = "partial" if status == "pass" else status
    if not _said(log, "repair", "closure", "close the", "surgery", "surgical", "occluder"):
        ev.append("Exit strategy not voiced: support is a bridge to surgical or transcatheter closure.")
    return status, ev


VSD_STAGES = [
    Stage("Stage 1", None, 50, "Biventricular shock with a large left-to-right shunt (Qp/Qs about 2, half of Qp is shunt). PAPi = (PA sys - dia) / CVP "
          "and CVP/PCWP show RV involvement. Preferred: VA-ECMO with titrated LV unloading (VA-ECMO + microaxial pump) as a bridge to repair."),
    Stage("Stage 2", "Stage 2", 50, "VA-ECMO alone: MAP up but LV afterload up, so LV pressure, wedge and the left-to-right shunt rise, the aortic valve "
          "opens intermittently and oedema worsens. Add a microaxial pump; the wedge falls and the shunt shrinks."),
    Stage("Stage 3", "Stage 3", 60, "Too much unloading: small LV, wedge low, CVP higher than the LV, shunt reverses right-to-left; right radial "
          "desaturates while femoral and post-oxygenator gases are normal. Turn the microaxial pump down (or ECMO flow up), re-balance, plan closure."),
]


# ------------------------------------------------------------------ case 2: papillary muscle rupture
def _mr_judge(log: dict, starts: dict[str, float]) -> Result:
    ev: list[str] = []
    status = "pass"
    t2 = starts.get("Stage 2", float("inf"))
    first = _first(log, _any(LEFT_PUMPS, _is("insert_temporary_vad", config="LVAD"), VA_ECMO, _is("insert_iabp")), before=t2)
    if first is None:
        ev.append("No device was chosen before the time jump.")
        status = "partial"
    elif first["command_type"] in ("insert_impella", "insert_temporary_vad"):
        ev.append(f"Unloading first ({_act(first)}): lowering LV pressure cuts the regurgitant volume and the V wave, and adds forward flow.")
    elif first["command_type"] == "initiate_ecmo":
        ev.append(f"VA-ECMO first ({_act(first)}): reasonable when gas exchange is failing (P/F about 95), but it must come with unloading.")
    else:
        ev.append(f"Balloon pump ({_act(first)}): it reduces afterload and regurgitation a little; not enough for this degree of shock.")
        status = "partial"
    unload = _first(log, _any(LEFT_PUMPS, _is("insert_lv_vent"), _is("insert_temporary_vad", config="LVAD")))
    if unload is None:
        ev.append("The LV was never unloaded: on VA-ECMO alone the wedge and V wave climbed and oedema worsened.")
        status = "missed"
    if _first(log, lambda a: a["command_type"] == "set_infusion" and a["command"].get("drug") in ("dobutamine", "epinephrine")
              and (a["command"].get("rate") or 0) > 0, before=t2):
        ev.append("Inotropes were pushed at a hyperdynamic LV: more contractility mostly drives more blood backwards into the LA.")
    t4 = starts.get("Stage 4")
    if t4 is not None:
        back = _first(log, _any(LEFT_PUMPS, VA_ECMO, _is("insert_temporary_vad", config="LVAD"), _is("insert_iabp")), after=t4)
        if back:
            ev.append(f"LV support restored after MVR ({_act(back)}): the competent valve took away the LV's low-pressure outlet into the LA "
                      "(afterload mismatch), so the EF fell.")
        else:
            ev.append("LV support was not restored after MVR despite afterload mismatch.")
            status = "partial" if status == "pass" else status
    return status, ev


MR_STAGES = [
    Stage("Stage 1", None, 50, "Acute flail MR: total SV 60 mL but 35 mL regurgitant, so forward SV 25 mL x HR 112 = 2.8 L/min; giant V wave. "
          "Preferred: Microaxial pump (unloading); low threshold for VA-ECMO with unloading."),
    Stage("Stage 2", "Stage 2", 60, "VA-ECMO alone raised MAP but also afterload: regurgitant fraction, wedge and V wave rise, oedema worsens. "
          "Actively unload the LV."),
    Stage("Stage 3", "Stage 3", 20, "Microaxial pump vs transseptal LA drainage pump: both defensible. The LA pump decompresses the LA directly (V wave) and "
          "carries more flow; the microaxial pump unloads the LV and lowers regurgitation, quicker to place."),
    Stage("Stage 4", "Stage 4", 60, "After MVR: LVEF 15-20%, wedge mid-twenties, MAP high fifties: afterload mismatch. Continue or restore LV support."),
]


# ------------------------------------------------------------------ case 3: fulminant myocarditis
def _myo_judge(log: dict, starts: dict[str, float]) -> Result:
    ev: list[str] = []
    status = "pass"
    t2 = starts.get("Stage 2", float("inf"))
    ecmo = _first(log, VA_ECMO, before=t2)
    lone = _first(log, _any(LEFT_PUMPS, _is("insert_iabp")), before=t2)
    if ecmo:
        ev.append(f"VA-ECMO for biventricular failure with PAPi about 0.5 ({_act(ecmo)}).")
    else:
        ev.append("VA-ECMO was not started before the time jump." + (" A left-sided pump alone depends on an RV that is failing too." if lone else ""))
        status = "partial"
    unload = _first(log, _any(LEFT_PUMPS, _is("insert_lv_vent")), after=min(t2, ecmo["t_s"] if ecmo else t2))
    if not unload:
        ev.append("No LV unloading for a closed aortic valve with smoke on ECMO.")
        status = "partial"
    else:
        ev.append(f"LV unloaded ({_act(unload)}).")
    t4 = starts.get("Stage 4")
    if t4 is not None:
        fix = _first(log, _any(lambda a: a["command_type"] == "set_ecmo" and (a["command"].get("rpm") or 0) >= 2800,
                               _is("insert_temporary_vad", config="RVAD"), _is("insert_impella", model="RP")), after=t4)
        more = _first(log, lambda a: a["command_type"] == "set_impella" and (a["command"].get("p_level") or 0) >= 8, after=t4)
        if fix:
            ev.append(f"Failed wean recognised ({_act(fix)}): CVP up, wedge down, small LV = the RV has not recovered.")
        else:
            ev.append("Support was not restored after the failed wean.")
            status = "partial"
        if more:
            ev.append(f"Microaxial pump speed raised during RV failure ({_act(more)}): with an underfilled LV that only causes suction.")
            status = "partial"
    return status, ev


MYO_STAGES = [
    Stage("Stage 1", None, 50, "Biventricular shock: PAPi about 0.5, CVP/PCWP about 0.8, SvO2 39%, lactate 9. Preferred: VA-ECMO."),
    Stage("Stage 2", "Stage 2", 60, "On VA-ECMO: perfused (SvO2 about 70) but the LV is not ejecting (pulse pressure about 3, aortic valve closed, smoke): "
          "add LV unloading (microaxial pump)."),
    Stage("Stage 3", "Stage 3", 60, "Day 4, LV improving, RV looks near normal on full support: test it with a controlled ECMO flow-reduction trial "
          "before going to microaxial pump alone."),
    Stage("Stage 4", "Stage 4", 60, "Failed trial: CVP up, wedge down, MAP and SvO2 down, RV dilated, LV small = the RV has not recovered. "
          "Restore ECMO flow; do not raise the microaxial pump; consider dedicated RV support plus LV support."),
]


# ------------------------------------------------------------------ case 4: massive PE
def _pe_judge(log: dict, starts: dict[str, float]) -> Result:
    ev: list[str] = []
    status = "pass"
    t2 = starts.get("Stage 2", float("inf"))
    rvad = _first(log, _any(_is("insert_temporary_vad", config="RVAD"), _is("insert_impella", model="RP")), before=t2)
    ecmo = _first(log, VA_ECMO, before=t2)
    if rvad:
        ev.append(f"Right-sided pump chosen first ({_act(rvad)}): it pumps into the same obstructed pulmonary bed. With PVR about 17.5 WU, "
                  "pushing 4 L/min would need mPAP = 8 + 17.5 x 4 = 78 mmHg.")
        status = "partial"
    if ecmo:
        ev.append(f"VA-ECMO bypasses the obstructed pulmonary circulation ({_act(ecmo)}).")
    elif not rvad:
        ev.append("No support chosen before the time jump.")
        status = "partial"
    if _first(log, LEFT_PUMPS, after=t2, before=starts.get("Stage 3", float("inf"))):
        ev.append("A microaxial pump was added on ECMO: the LV is underfilled here (wedge about 9); prophylactic unloading only risks suction.")
        status = "partial"
    t3 = starts.get("Stage 3")
    if t3 is not None and _first(log, _any(_is("insert_temporary_vad", config="RVAD"), _is("insert_impella", model="RP")), after=t3):
        ev.append("Transitioned to a dedicated RVAD after embolectomy once PVR fell and the LV was strong.")
    t4 = starts.get("Stage 4")
    if t4 is not None:
        oxy = _first(log, lambda a: a["command_type"] == "set_temporary_vad" and a["command"].get("oxygenator") is True, after=t4)
        back = _first(log, VA_ECMO, after=t4)
        if oxy or back:
            ev.append(f"Reperfusion lung injury handled ({_act(oxy or back)}): an oxygenator in the RVAD circuit (oxy-RVAD) fixes gas exchange "
                      "without arterial cannulation.")
        else:
            ev.append("Hypoxaemia and hypercapnia on the RVAD were not addressed with circuit gas exchange.")
            status = "partial"
    return status, ev


PE_STAGES = [
    Stage("Stage 1", None, 50, "Obstructive RV failure: PVR = (mPAP - PCWP) / CO about 17.5 WU, PAPi about 1.3 (misleadingly 'normal'), CVP/PCWP about 3. "
          "An RVAD does not bypass the clot; preferred: VA-ECMO (plus reperfusion therapy)."),
    Stage("Stage 2", "Stage 2", 60, "On VA-ECMO: perfused, RV decompressed, wedge low. No prophylactic microaxial pump: the LV is underfilled."),
    Stage("Stage 3", "Stage 3", 60, "After embolectomy: LV strong, RV still poor, lungs acceptable. A wean trial raises CVP: transition to a dedicated RVAD."),
    Stage("Stage 4", "Stage 4", 60, "Reperfusion lung injury on the RVAD: hypoxaemia and hypercapnia. Add an oxygenator to the RVAD (oxy-RVAD); "
          "return to VA-ECMO only if PVR becomes extreme again."),
]


# ------------------------------------------------------------------ case 5: aortic root reconstruction
def _root_judge(log: dict, starts: dict[str, float]) -> Result:
    ev: list[str] = []
    status = "pass"
    t2 = starts.get("Stage 2", float("inf"))
    first = _first(log, _any(_is("insert_temporary_vad", config="LVAD"), VA_ECMO, LEFT_PUMPS, _is("insert_iabp")), before=t2)
    if first is None:
        ev.append("No support chosen before the time jump.")
        status = "partial"
    elif first["command_type"] == "insert_temporary_vad":
        ev.append(f"Surgical temporary LVAD ({_act(first)}): direct LV/LA drainage with antegrade return, no pump across the new valve.")
    elif first["command_type"] == "initiate_ecmo":
        ev.append(f"VA-ECMO ({_act(first)}): acceptable if the arterial return is safe; it then needs a vent.")
    else:
        ev.append(f"{_act(first)}: a transvalvular pump across a fresh root and bioprosthesis, or a balloon against new aortic suture lines, is "
                  "the wrong tool here.")
        status = "partial"
    t3 = starts.get("Stage 3")
    if t3 is not None:
        eased = _first(log, _any(lambda a: a["command_type"] == "set_lv_vent" and (a["command"].get("open_pct") or 100) < 60,
                                 lambda a: a["command_type"] == "set_ecmo" and (a["command"].get("rpm") or 9999) < 3400), after=t3)
        if eased:
            ev.append(f"Over-venting corrected ({_act(eased)}).")
        else:
            ev.append("The over-vented LV (wedge single digits, tiny LV, root smoke) was left as it was.")
            status = "partial"
    t4 = starts.get("Stage 4")
    if t4 is not None:
        looked = _first(log, lambda a: a["command_type"] in ("adjust_cannula", "ecmo_circuit_action", "order_ecg", "relieve_tamponade"), after=t4) \
            or _said(log, "cannula", "drainage", "rca", "button", "tamponade", "kink", after=t4)
        if looked:
            ev.append("The falling ECMO flow and new RV failure were investigated (coronary button, tamponade, drainage) before adding hardware.")
        else:
            ev.append("A new device was considered without first asking why the RV failed: RCA button, PVR, tamponade, cannula position and ECMO flow.")
            status = "partial"
    t5 = starts.get("Stage 5")
    if t5 is not None and _first(log, _any(_is("insert_temporary_vad", config="RVAD"), _is("insert_impella", model="RP")), after=t5):
        ev.append("Transitioned to isolated RV support once the LV recovered.")
    return status, ev


ROOT_STAGES = [
    Stage("Stage 1", None, 50, "Post-root failure to separate: exclude coronary button kinking, air, valve dysfunction first. Preferred: surgical temporary "
          "LVAD if the arterial return is safe; otherwise an LA-FA pump or VA-ECMO with a surgical vent."),
    Stage("Stage 2", "Stage 2", 60, "Peripheral VA-ECMO: perfused, but the LV distends (wedge mid-thirties): add a surgical LA/LV vent."),
    Stage("Stage 3", "Stage 3", 30, "Over-venting: wedge single digits, tiny LV, no aortic valve opening, root smoke. Reduce venting, minimise ECMO flow, "
          "light inotropy. Absent valve opening alone does not prove over-venting."),
    Stage("Stage 4", "Stage 4", 60, "12 h: CVP up, wedge down (CVP/PCWP above 2.5, PAPi below 0.5), ECMO flow fell. Check the RCA button, PVR, tamponade "
          "AND why flow fell (drainage, cannula, circuit) before adding a device."),
    Stage("Stage 5", "Stage 5", 60, "Coronaries patent, LV recovering, RV failure persists, lungs fine: isolated RVAD, remove ECMO and the vent."),
]


# ------------------------------------------------------------------ case 6: severe aortic insufficiency
def _ai_judge(log: dict, starts: dict[str, float]) -> Result:
    ev: list[str] = []
    status = "pass"
    t2 = starts.get("Stage 2", float("inf"))
    bad = _first(log, _any(_is("insert_iabp"), LEFT_PUMPS), before=starts.get("Stage 4", float("inf")))
    if bad:
        ev.append(f"{_act(bad)}: with severe AI a balloon raises the diastolic pressure that drives the leak, and an axial pump's output partly "
                  "falls back into the LV (Q systemic = Q pump + Q native - Q AI).")
        status = "partial"
    if _said(log, "surgery", "surgical", "valve replacement", "avr", "operat"):
        ev.append("Definitive valve surgery named as the priority.")
    else:
        ev.append("Urgent valve replacement was not voiced as the definitive treatment.")
        status = "partial"
    up = _first(log, lambda a: a["command_type"] == "set_ecmo" and (a["command"].get("rpm") or 0) > 3800, after=t2,
                before=starts.get("Stage 4", float("inf")))
    if up:
        ev.append(f"ECMO flow pushed up ({_act(up)}): more aortic pressure means more regurgitation into a distending LV.")
        status = "partial"
    la = _first(log, _is("insert_lv_vent"), after=t2)
    if la:
        ev.append(f"Left-heart decompression added ({_act(la)}). LA drainage reduces pulmonary venous congestion but does not intercept the "
                  "regurgitant jet entering the LV from the aorta.")
    t4 = starts.get("Stage 4")
    if t4 is not None and _first(log, _any(LEFT_PUMPS, _is("insert_temporary_vad", config="LVAD"), _is("insert_lv_vent"), VA_ECMO), after=t4):
        ev.append("After AVR the regurgitant pathway is gone, so LV support (surgical LVAD, or ECMO with a vent) became appropriate.")
    return status, ev


AI_STAGES = [
    Stage("Stage 1", None, 50, "Acute severe AI: PAPi about 1.6, PVR about 3.5 WU, CPO = MAP x CO / 451 about 0.3 W. IABP and microaxial pump are contraindicated "
          "(more regurgitation, recirculation). Preferred: emergency valve surgery; if rescue is needed, an LA drainage configuration."),
    Stage("Stage 2", "Stage 2", 60, "On peripheral VA-ECMO: MAP up but wedge up and the LV fills through the valve from the ECMO return itself. "
          "Do not reflexively increase flow; get to the OR; consider LA decompression."),
    Stage("Stage 3", "Stage 3", 30, "LA VA-ECMO (LA +/- RA drainage) decompresses the LA but does not stop aorta -> LV regurgitation; LV decompression may "
          "still be needed. A specialised bridge, not a fix."),
    Stage("Stage 4", "Stage 4", 60, "After AVR: no residual AI, LVEF 15%: a surgical LVAD or VA-ECMO with a vent now makes sense."),
]


# ------------------------------------------------------------------ case 7: dynamic LVOT obstruction
def _lvot_judge(log: dict, starts: dict[str, float]) -> Result:
    ev: list[str] = []
    status = "pass"
    off = _first(log, lambda a: a["command_type"] == "set_infusion" and a["command"].get("drug") == "dobutamine" and (a["command"].get("rate") or 0) == 0)
    if off:
        ev.append(f"Dobutamine stopped ({_act(off)}): more contractility narrows the outflow tract.")
    else:
        ev.append("Dobutamine was left running into a dynamic obstruction.")
        status = "partial"
    if _first(log, _any(lambda a: a["command_type"] == "set_infusion" and a["command"].get("drug") in ("esmolol",) and (a["command"].get("rate") or 0) > 0,
                        lambda a: a["command_type"] == "set_infusion" and a["command"].get("drug") in ("vasopressin", "norepinephrine")
                        and (a["command"].get("rate") or 0) > 0)):
        ev.append("Vascular tone maintained or the heart rate slowed, both of which open the LVOT.")
    t2 = starts.get("Stage 2")
    if t2 is not None:
        rm = _first(log, _is("remove_device", device="iabp"), after=t2)
        if rm:
            ev.append(f"Balloon removed once it was seen to worsen the gradient ({_act(rm)}).")
        else:
            ev.append("The balloon pump was left in although the gradient and wedge rose after it went in.")
            status = "partial"
    t4 = starts.get("Stage 4")
    if t4 is not None:
        down = _first(log, lambda a: a["command_type"] == "set_ecmo" and (a["command"].get("rpm") or 9999) < 3600, after=t4)
        imp = _first(log, LEFT_PUMPS, after=t4)
        if down:
            ev.append(f"ECMO drainage eased to refill the LV ({_act(down)}).")
        else:
            ev.append("ECMO flow was left high: the empty LV kept the obstruction going.")
            status = "partial"
        if imp:
            ev.append(f"{_act(imp)}: aggressive unloading of a small, hypercontractile LV invites suction and worse SAM.")
            status = "partial"
    return status, ev


LVOT_STAGES = [
    Stage("Stage 1", None, 50, "Dynamic LVOT obstruction: gradient 4v^2 = 4 x 4.5^2 = 81 mmHg. Not pump failure: treat the obstruction (stop dobutamine, "
          "keep tone, careful preload, beta-blockade once supported) before MCS."),
    Stage("Stage 2", "Stage 2", 60, "IABP: deflation lowers afterload, the LV empties further, gradient and MR rise, MAP falls. Stop counterpulsation."),
    Stage("Stage 3", "Stage 3", 60, "VA-ECMO supports flow independent of the LVOT; its afterload opposes the obstruction, its drainage aggravates it."),
    Stage("Stage 4", "Stage 4", 60, "ECMO pushed to 5 L/min: CVP falls, LV tiny, SAM and gradient back. Rebalance ECMO flow, volume and drugs with TEE; "
          "do not add aggressive LV unloading."),
]


# ------------------------------------------------------------------ case 8: decompensated PAH
def _pah_judge(log: dict, starts: dict[str, float]) -> Result:
    ev: list[str] = []
    status = "pass"
    t2 = starts.get("Stage 2", float("inf"))
    rvad = _first(log, _any(_is("insert_temporary_vad", config="RVAD"), _is("insert_impella", model="RP")), before=t2)
    ecmo = _first(log, VA_ECMO, before=t2)
    if rvad:
        ev.append(f"{_act(rvad)}: an RVAD must push into a PVR of about 22 WU. Restoring 4.5 L/min would need mPAP = 9 + 22.5 x 4.5 = 110 mmHg; "
                  "the pump's pressure head rises from about 37 to about 98 mmHg and its flow falls.")
        status = "partial"
    if ecmo:
        ev.append(f"VA-ECMO bypasses the pulmonary vascular bed ({_act(ecmo)}).")
    elif not rvad:
        ev.append("No support chosen before the time jump.")
        status = "partial"
    t3 = starts.get("Stage 3")
    if t3 is not None:
        imp = _first(log, LEFT_PUMPS, after=t3)
        if imp:
            ev.append(f"{_act(imp)}: low pulsatility here comes from an underfilled LV (wedge about 5), not a distended one: unloading it causes suction.")
            status = "partial"
        else:
            ev.append("No LV unloading for low pulsatility with a small LV: correct.")
    return status, ev


PAH_STAGES = [
    Stage("Stage 1", None, 50, "PVR = (63 - 9) / 2.4 = 22.5 WU (1800 dyn); PAPi 1.7 looks preserved only because the PA pulse pressure is high; CVP/PCWP 2.9. "
          "Preferred: VA-ECMO with a defined exit (transplant evaluation)."),
    Stage("Stage 2", "Stage 2", 60, "On VA-ECMO the PA pressure falls because native pulmonary flow fell, not because PVR improved: use native Qp "
          "(e.g. (45 - 10) / 1.5 = 23 WU)."),
    Stage("Stage 3", "Stage 3", 60, "Low pulsatility with a small LV and low wedge: underfilling, not distension. No microaxial pump."),
    Stage("Stage 4", "Stage 4", 20, "PA-LA pumpless oxygenator (transplant bridge) bypasses the vascular bed but needs the RV to drive it."),
    Stage("Stage 5", "Stage 5", 60, "After lung transplant: wedge above mPAP needs re-checking; if real, the chronically underfilled LV cannot take the "
          "restored preload. Controlled loading on VA-ECMO."),
]


# ------------------------------------------------------------------ case 9: transplant PGD
def _pgd_judge(log: dict, starts: dict[str, float]) -> Result:
    ev: list[str] = []
    status = "pass"
    t2 = starts.get("Stage 2", float("inf"))
    ecmo = _first(log, VA_ECMO, before=t2)
    if ecmo:
        ev.append(f"Early VA-ECMO for severe biventricular PGD ({_act(ecmo)}).")
    else:
        ev.append("VA-ECMO was not chosen before the time jump (prolonged high-dose catecholamines instead).")
        status = "partial"
    vent = _first(log, _any(_is("insert_lv_vent"), LEFT_PUMPS), after=t2, before=starts.get("Stage 3", float("inf")))
    if vent:
        ev.append(f"LV decompressed on central ECMO ({_act(vent)}): antegrade return still raises aortic pressure and LV afterload.")
    else:
        ev.append("The distending LV on central ECMO was not vented.")
        status = "partial"
    t6 = starts.get("Stage 6")
    if t6 is not None:
        pace = _first(log, lambda a: a["command_type"] in ("connect_pacemaker", "set_pacemaker") or
                      (a["command_type"] == "set_infusion" and a["command"].get("drug") in ("epinephrine", "dobutamine")), after=t6)
        up = _first(log, lambda a: a["command_type"] == "set_temporary_vad" and a["command"].get("vad") == "rvad" and (a["command"].get("speed_rpm") or 0) > 3300, after=t6)
        if pace:
            ev.append(f"Heart rate restored ({_act(pace)}): CO = HR x SV, 105 x 45 = 4.7 vs 65 x 45 = 2.9 L/min.")
        else:
            ev.append("The bradycardia was not treated (denervated heart: pace or give a direct chronotrope).")
            status = "partial"
        if up:
            ev.append(f"RVAD flow raised ({_act(up)}): RVAD delivery above LV clearance floods the lungs.")
            status = "partial"
    return status, ev


PGD_STAGES = [
    Stage("Stage 1", None, 50, "Exclude secondary causes (PA/LA anastomosis, coronary, tamponade, rejection, vasoplegia). PAPi 0.65, CVP/PCWP 0.92, "
          "PVR 3.8 WU: biventricular PGD. Preferred: early VA-ECMO."),
    Stage("Stage 2", "Stage 2", 60, "Central ECMO: wedge up, valve opening infrequent. Antegrade flow still raises aortic pressure: vent the LV."),
    Stage("Stage 3", "Stage 3", 60, "Day 3 wean test: at lower ECMO flow the CVP and PA pressure jump and the wedge falls: the donor RV cannot take the "
          "recipient circulation (RV-PA uncoupling)."),
    Stage("Stage 4", "Stage 4", 20, "PVR = (40 - 10) / 2.5 = 12 WU: optimise pulmonary vasodilation before moving to an RVAD that would pump into it."),
    Stage("Stage 5", "Stage 5", 60, "PVR (26 - 10) / 3.2 = 5 WU, LVEF 50%, RV still poor: transition to dedicated RV support, remove VA-ECMO."),
    Stage("Stage 6", "Stage 6", 60, "Bradycardia on RVAD: left-sided clearance fell (HR x SV), wedge rises. Restore heart rate; do not raise RVAD flow."),
]


def items(rubric_item: type) -> dict[str, list]:
    """SCENARIO_EXTRAS entries, built with rubrics.RubricItem (passed in to avoid an import cycle)."""
    def one(iid: str, action: str, stages: list[Stage], judge: Callable[[dict, dict[str, float]], Result]) -> list:
        return [rubric_item(iid, action, MASTERCLASS, "physician", "Device & Circuit Management", staged(stages, judge))]

    return {
        "device_selection_post_mi_vsd_ecpella": one("vsd_ecpella_staged", "Septal rupture: read the shunt, VA-ECMO + microaxial pump, then titrate unloading against the shunt",
                                                    VSD_STAGES, _vsd_judge),
        "device_selection_papillary_rupture_mr": one("pmr_staged", "Papillary rupture: unload first, unload on ECMO, support the LV after MVR",
                                                     MR_STAGES, _mr_judge),
        "device_selection_myocarditis_wean": one("myocarditis_staged", "Fulminant myocarditis: VA-ECMO, unload, and judge the RV on the wean",
                                                 MYO_STAGES, _myo_judge),
        "device_selection_massive_pe": one("pe_staged", "Massive PE: bypass the obstruction, RVAD after embolectomy, oxygenator for reperfusion injury",
                                           PE_STAGES, _pe_judge),
        "device_selection_aortic_root_failure": one("root_staged", "Aortic root failure: right first device, titrate the vent, investigate before escalating",
                                                    ROOT_STAGES, _root_judge),
        "device_selection_severe_ai": one("ai_staged", "Severe AI: avoid recirculating devices, fix the valve, support after AVR",
                                          AI_STAGES, _ai_judge),
        "device_selection_lvot_obstruction": one("lvot_staged", "Dynamic LVOT obstruction: treat the obstruction, stop the balloon, titrate ECMO to LV filling",
                                                 LVOT_STAGES, _lvot_judge),
        "device_selection_pah_rv_failure": one("pah_staged", "Decompensated PAH: bypass the pulmonary bed, separate pressure from resistance, no microaxial pump for an empty LV",
                                               PAH_STAGES, _pah_judge),
        "device_selection_transplant_pgd": one("pgd_staged", "Transplant PGD: early VA-ECMO, vent, judge the donor RV, then heart rate",
                                               PGD_STAGES, _pgd_judge),
    }
