"""Safety review of an order before an AI team member carries it out.

The AI perfusionist / RN behave like experienced staff: a clear, safe order is read
back and done; an order that looks dangerous in the *current* physiology is read
back with the concern and held until the ordering clinician confirms it; an order
outside the device/drug limits is refused. Rules use only live telemetry, so the
AI never invents values.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.engine.pharmacology import MAX_DOSE, Drug
from app.models.commands import ConnectPacemaker, PacemakerAction, SetPacemaker, AdministerBolus, AdministerDiuretic, CRRTAction, SetCRRT, StartCRRT, Command, SetECMO, SetHeartMate3, SetIABP, SetImpella, SetInfusion, SetTemporaryVAD, SetVentilator, TransfuseBloodProduct, AdjustCannula, EcmoCircuitAction, SetLVVent
from app.models.telemetry import TelemetryFrame

from .describe import DRUG_LABEL, fmt_rate

MAX_RPM_STEP = 1000.0
MAX_LVAD_STEP = 200.0
MAX_TVAD_STEP = 500.0  # temporary centrifugal VAD speed step that warrants a double-check
LVAD_TYPICAL = (4800.0, 6200.0)
PCWP_FLUID_CAUTION = 22.0
HIGH_DOSE = {  # above this the AI asks for confirmation ("that's a big dose")
    "norepinephrine": 0.5,
    "dobutamine": 10.0,
    "epinephrine": 0.3,
    "vasopressin": 0.04,
    "heparin": 25.0,
    "bivalirudin": 0.25,
    "milrinone": 0.5,
    "esmolol": 200.0,
    "inhaled_nitric_oxide": 20.0,
}
MAX_STEP = {  # single titration step that warrants a double-check
    "norepinephrine": 0.2,
    "dobutamine": 5.0,
    "epinephrine": 0.1,
    "vasopressin": 0.04,
    "heparin": 40.0,
    "bivalirudin": 0.5,
    "milrinone": 0.25,
    "esmolol": 100.0,
    "inhaled_nitric_oxide": 20.0,
}


@dataclass(frozen=True)
class Concern:
    level: Literal["confirm", "refuse"]
    text: str


def has_alarm(frame: TelemetryFrame | None, code: str) -> bool:
    return frame is not None and any(a.code == code for a in frame.alarms)


def review(cmd: Command, frame: TelemetryFrame | None) -> Concern | None:  # noqa: C901
    h = frame.hemodynamics if frame else None
    match cmd:
        case SetECMO():
            e = frame.ecmo if frame else None
            if e is None:
                return Concern("refuse", "There is no ECMO circuit on this patient.")
            if cmd.clamped:
                native = f"native output is {h.native_cardiac_output:.1f} L/min" if h else "no wean trial documented"
                return Concern(
                    "confirm",
                    f"Clamping takes ECMO flow to zero and {native}; we have not done a wean trial. Confirm you want me to clamp now?",
                )
            if cmd.rpm is not None:
                if cmd.rpm == 0:
                    return Concern("confirm", "Zero RPM on a VA circuit will cause retrograde flow unless clamped. Confirm?")
                if abs(cmd.rpm - e.rpm) > MAX_RPM_STEP:
                    return Concern(
                        "confirm",
                        f"That is a {abs(cmd.rpm - e.rpm):.0f} RPM jump from {e.rpm:.0f}; I would normally go in steps of 500. Confirm the full change?",
                    )
                if cmd.rpm > e.rpm and h is not None and h.lv_stasis and e.mode == "VA":
                    return Concern(
                        "confirm",
                        "The aortic valve is already not opening; more VA flow adds LV afterload and distension. Confirm, or should we vent the LV first?",
                    )
            if cmd.sweep_lpm is not None and cmd.sweep_lpm == 0 and e.flow_lpm > 0.5:
                return Concern("confirm", "Sweep off means no gas exchange across the membrane. Confirm sweep to zero?")
            if cmd.fio2 is not None and cmd.fio2 < 0.3 and e.mode != "VA":
                return Concern("confirm", f"FdO2 {round(cmd.fio2 * 100)}% gives almost no oxygen transfer on VV. Confirm?")
        case SetImpella():
            imp = (frame.impella_rp if cmd.device == "impella_rp" else frame.impella) if frame else None
            if imp is None:
                return Concern("refuse", "There is no right-sided microaxial pump in place." if cmd.device == "impella_rp" else "There is no microaxial pump in place.")
            if cmd.p_level is not None:
                if cmd.p_level > imp.p_level and imp.suction:
                    return Concern(
                        "confirm",
                        f"We are in suction at P{imp.p_level}; going up will make it worse. I suggest lower P-level and check volume and position. Still go to P{cmd.p_level}?",
                    )
                if cmd.p_level == 0:
                    where = "from the PA back into the right atrium" if cmd.device == "impella_rp" else "backwards across it"
                    return Concern("confirm", f"P0 with the pump in place lets blood flow {where}. Confirm P0?")
                if abs(cmd.p_level - imp.p_level) >= 4:
                    return Concern("confirm", f"That is a big jump from P{imp.p_level} to P{cmd.p_level}. Confirm?")
        case SetLVVent():
            e = frame.ecmo if frame else None
            v = e.surgical_vent if e else None
            if v is None:
                return Concern("refuse", "There is no surgical vent on this circuit.")
            if cmd.open_pct is not None:
                if cmd.open_pct <= 0 and v.open_pct > 0:
                    return Concern("confirm", "Clamping the vent stops LV decompression and a stagnant vent line clots. Confirm clamp?")
                if cmd.open_pct > v.open_pct and v.suction:
                    return Concern("confirm", f"The vent is already sucking the chamber down at {v.open_pct}% open; opening it further risks entraining air. Volume first? Still go to {cmd.open_pct:.0f}%?")
        case SetTemporaryVAD():
            vad = (frame.rvad if cmd.vad == "rvad" else frame.temp_lvad) if frame else None
            name = "RVAD" if cmd.vad == "rvad" else "temporary LVAD"
            if vad is None:
                return Concern("refuse", f"There is no {name} on this patient.")
            pc = vad.percutaneous
            if pc is not None:
                name = "LA-FA pump"
                if cmd.speed_rpm is not None and pc.inflow_position != "la" and cmd.speed_rpm > vad.speed_set_rpm:
                    return Concern("confirm", "The transseptal cannula is drawing from the right atrium: more speed pumps more venous blood into the femoral artery (right-to-left shunt). Turn it down and reposition first? Still go up?")
                if cmd.infusate_rate_ml_h is not None and cmd.infusate_rate_ml_h < 5:
                    return Concern("confirm", f"Infusate under 5 mL/h leaves the pump seal under-lubricated; clot builds in the housing. Confirm {cmd.infusate_rate_ml_h:g} mL/h?")
            if cmd.speed_rpm is not None:
                if cmd.speed_rpm == 0:
                    return Concern("confirm", f"Zero RPM on a centrifugal {name} lets blood run backwards through the pump unless the line is clamped. Confirm?")
                up = cmd.speed_rpm > vad.speed_set_rpm
                if up and vad.chatter:
                    return Concern("confirm", f"The {name} inflow is chattering at {vad.speed_set_rpm:.0f} RPM; more speed sucks the chamber down further. Volume and a look for bleeding or tamponade first? Still go to {cmd.speed_rpm:.0f}?")
                if abs(cmd.speed_rpm - vad.speed_set_rpm) > MAX_TVAD_STEP:
                    return Concern("confirm", f"That is {abs(cmd.speed_rpm - vad.speed_set_rpm):.0f} RPM in one step; we usually go 200 to 300 at a time. Confirm?")
                lv = frame.temp_lvad if frame else None
                if up and cmd.vad == "rvad" and lv is not None and vad.flow_lpm >= lv.flow_lpm - 0.3:
                    return Concern("confirm", f"RVAD flow {vad.flow_lpm:.1f} is already at the LVAD flow {lv.flow_lpm:.1f}; pushing the right side harder floods the left atrium (pulmonary oedema). Raise the LVAD first, or confirm?")
            if cmd.oxygenator and frame is not None and frame.ecmo is not None:
                return Concern("refuse", "The patient is already on ECMO; that membrane does the gas exchange.")
            if cmd.oxygenator is False and vad.oxygenator and (vad.sweep_lpm or 0) > 0.2:
                return Concern("confirm", "Taking the oxygenator out stops all membrane gas exchange; SpO2 and CO2 will depend on the lungs alone. Confirm?")
            if cmd.sweep_lpm == 0 and vad.oxygenator:
                return Concern("confirm", f"Sweep off means no gas exchange across the {name} oxygenator. Confirm sweep to zero?")
            if cmd.exchange_oxygenator:
                heart = "the LV" if cmd.vad == "lvad" else "the RV"
                return Concern("confirm", f"Changing the oxygenator stops the {name} for about 45 seconds; {heart} has to carry the circulation alone. Primed circuit and team ready?")
        case SetIABP():
            b = frame.iabp if frame else None
            if b is None:
                return Concern("refuse", "There is no balloon pump in place.")
            if cmd.pumping is True and b.gas_loss:
                return Concern("refuse", "The console detected gas loss; that balloon cannot pump again. It needs to come out.")
            if cmd.pumping is False and b.pumping and not has_alarm(frame, "iabp.helium_leak"):
                return Concern("confirm", "In standby the balloon sits still in the aorta and can clot within minutes. Confirm standby?")
        case SetVentilator():
            v = frame.ventilator if frame else None
            if cmd.intubate is False and v is not None and v.intubated:
                return Concern("confirm", "Extubating stops mechanical ventilation and PEEP. Confirm extubation?")
            settings = [k for k in ("mode", "rate", "tidal_volume_ml", "inspiratory_pressure", "ti_s", "peep", "ett_id_mm", "atc_percent") if getattr(cmd, k) is not None]
            if v is not None and not v.intubated and cmd.intubate is not True and (settings or cmd.reconnect or cmd.suction_ett or cmd.bronchodilator):
                return Concern("refuse", "The patient is not intubated, so there is no ventilator to set. Intubate first, or I can change the supplemental oxygen (FiO2).")
            if cmd.tidal_volume_ml is not None and cmd.tidal_volume_ml > 600:
                return Concern("confirm", f"{cmd.tidal_volume_ml:.0f} mL is well above 6 to 8 mL/kg for most adults; it risks overdistension. Confirm?")
            if cmd.fio2 is not None and v is not None and cmd.fio2 < v.fio2 - 0.25 and has_alarm(frame, "patient.spo2_low"):
                return Concern("confirm", f"Saturations are low; dropping FiO2 from {round(v.fio2 * 100)}% to {round(cmd.fio2 * 100)}% will make them worse. Confirm?")
            if cmd.inspiratory_pressure is not None and v is not None and cmd.inspiratory_pressure + (cmd.peep if cmd.peep is not None else v.peep) > 35:
                return Concern("confirm", "That puts peak pressure above 35 cmH2O. Confirm?")
            if cmd.rate is not None and cmd.rate > 30:
                return Concern("confirm", f"A rate of {cmd.rate:.0f} leaves little time to exhale; watch for auto-PEEP. Confirm?")
        case SetHeartMate3():
            m = frame.heartmate3 if frame else None
            if m is None:
                return Concern("refuse", "There is no LVAD on this patient.")
            if cmd.speed_rpm is not None:
                up = cmd.speed_rpm > m.speed_set_rpm
                if up and (has_alarm(frame, "hm3.suction") or (m.ramp is not None and m.ramp.state == "stopped_suction" and m.flow_lpm < m.low_flow_alarm_lpm)):
                    return Concern(
                        "confirm",
                        f"We are getting suction events at {m.speed_set_rpm:.0f}; more speed will suck the LV down further. Check volume and the RV first. Still go to {cmd.speed_rpm:.0f}?",
                    )
                if abs(cmd.speed_rpm - m.speed_set_rpm) > MAX_LVAD_STEP:
                    return Concern("confirm", f"That is {abs(cmd.speed_rpm - m.speed_set_rpm):.0f} RPM in one step; we usually change LVAD speed 100 to 200 at a time. Confirm?")
                if not LVAD_TYPICAL[0] <= cmd.speed_rpm <= LVAD_TYPICAL[1]:
                    return Concern("confirm", f"{cmd.speed_rpm:.0f} RPM is outside the usual 4800 to 6200 range. Confirm?")
        case AdministerBolus():
            reasons = []
            if h is not None and h.pcwp > PCWP_FLUID_CAUTION:
                reasons.append(f"PCWP is {h.pcwp:.0f}")
            if h is not None and h.lv_stasis:
                reasons.append("the aortic valve is not opening")
            if has_alarm(frame, "patient.spo2_low"):
                reasons.append("saturations are low")
            if reasons and not has_alarm(frame, "impella.suction") and not has_alarm(frame, "ecmo.low_venous_pressure"):
                return Concern(
                    "confirm",
                    f"Heads up, {' and '.join(reasons)}; fluid may worsen pulmonary oedema. Confirm the {cmd.ml:.0f} mL bolus?",
                )
        case SetInfusion():
            drug = cmd.drug
            dose = cmd.dose
            limit = MAX_DOSE[Drug(drug)]
            if dose > limit:
                return Concern("refuse", f"{DRUG_LABEL[drug]} max in this simulator is {fmt_rate(drug, limit)}; I can't run {fmt_rate(drug, dose)}.")
            current = frame.infusions.get(drug, 0.0) if frame else 0.0
            if dose > HIGH_DOSE[drug] and dose > current:
                return Concern("confirm", f"{fmt_rate(drug, dose)} of {DRUG_LABEL[drug].lower()} is a high dose. Confirm?")
            if dose - current > MAX_STEP[drug]:
                return Concern(
                    "confirm",
                    f"That is a big step, from {fmt_rate(drug, current)} to {fmt_rate(drug, dose)}. Confirm?",
                )
        case AdjustCannula():
            e = frame.ecmo if frame else None
            if e is None:
                return Concern("refuse", "There is no ECMO circuit on this patient.")
            if cmd.cannula == "return" and e.mode == "VA":
                return Concern("confirm", "Moving the arterial return cannula needs imaging and the physician at the groin. Confirm?")
            if cmd.cannula != "dpc":
                return Concern("confirm", f"{'Advancing' if cmd.action == 'advance_2cm' else 'Pulling back'} the {'drainage' if cmd.cannula == 'venous' else 'return'} cannula 2 cm under echo guidance. Confirm, and is someone holding the image?")
        case EcmoCircuitAction():
            if cmd.action == "exchange_oxygenator":
                return Concern("confirm", "An oxygenator exchange takes the patient off pump for about 45 seconds. Ventilator and pressors ready? Confirm.")
            if cmd.action == "add_parallel_oxygenator":
                e = frame.ecmo if frame else None
                post = frame.oxygenation.post_oxygenator_saturation if frame else None
                if e is not None and e.oxygenator_count >= 2:
                    return Concern("refuse", "There are already two oxygenators running in parallel.")
                if e is not None and post is not None and post >= 0.99 and e.flow_lpm < e.rated_flow_lpm - 0.3:
                    return Concern("confirm", f"Post-oxygenator sat is {post * 100:.0f}% at {e.flow_lpm:.1f} litres, under the {e.rated_flow_lpm:.0f}-litre rating, "
                                              "so a second oxygenator won't add much oxygen, and splicing it takes us off pump about 30 seconds. Still want it?")
                return Concern("confirm", "Splicing in a second oxygenator takes us off pump for about 30 seconds. Ventilator ready? Confirm.")
        case StartCRRT() | SetCRRT():
            if isinstance(cmd, StartCRRT) and cmd.access == "ecmo" and (frame is None or frame.ecmo is None):
                return Concern("refuse", "There is no ECMO circuit to connect the CRRT to; we need a dialysis catheter.")
            mapv = frame.vitals.mean_arterial_pressure if frame and frame.vitals else None
            uf = cmd.net_uf_ml_h
            if uf is not None and uf > 0 and mapv is not None and mapv < 65:
                return Concern("confirm", f"MAP is {mapv}; taking off {uf:g} mL/h now could drop it further. Confirm the net UF?")
            if uf is not None and uf > 400:
                return Concern("confirm", f"Net UF {uf:g} mL/h is a lot of fluid per hour. Confirm, and what MAP or CVP do we stop at?")
            if cmd.anticoagulation == "none":
                return Concern("confirm", "No anticoagulation for the CRRT circuit: the filter will clot early. Confirm?")
            c = frame.crrt if frame else None
            if c is not None and isinstance(cmd, SetCRRT) and c.dose_ml_kg_h > 0:
                weight = c.effluent_ml_h / c.dose_ml_kg_h
                eff = ((cmd.dialysate_ml_h if cmd.dialysate_ml_h is not None else c.dialysate_ml_h)
                       + (cmd.replacement_ml_h if cmd.replacement_ml_h is not None else c.replacement_ml_h)
                       + (cmd.net_uf_ml_h if cmd.net_uf_ml_h is not None else c.net_uf_ml_h))
                dose = eff / weight
                if dose < 15 or dose > 40:
                    return Concern("confirm", f"That makes the effluent dose about {dose:.0f} mL/kg/h (we usually run 20 to 30). Confirm?")
        case CRRTAction():
            if cmd.action == "stop_no_return":
                return Concern("confirm", "Stopping without returning the blood discards about 180 mL in the circuit. Confirm?")
        case SetPacemaker():
            pm = frame.pacemaker if frame else None
            hr = frame.vitals.heart_rate if frame and frame.vitals else None
            if cmd.pacing_on is False and pm is not None and pm.v_paced_percent >= 50:
                return Concern("confirm", f"She is {pm.v_paced_percent}% paced; pausing the pacer may leave no rhythm. Confirm, with atropine and the external pads ready?")
            if cmd.mode in ("AOO", "VOO", "DOO") and hr is not None and pm is not None and hr > (cmd.rate or pm.rate) + 5 and pm.v_paced_percent < 50:
                return Concern("confirm", f"Her own rate is {hr}: asynchronous pacing will compete with it (R-on-T risk). Confirm?")
            if cmd.mode == "AAI" and frame and frame.vitals and frame.vitals.rhythm in ("complete_heart_block", "afib_rvr"):
                return Concern("confirm", "AAI only paces the atrium: with this rhythm it will not reach the ventricles. Confirm?")
            if cmd.v_output_ma is not None and pm is not None and cmd.v_output_ma < pm.v_output_ma and cmd.v_output_ma < 3:
                return Concern("confirm", f"Ventricular output down to {cmd.v_output_ma:g} mA could lose capture. Is this a threshold test? Confirm.")
            if cmd.rate is not None and (cmd.rate > 120 or cmd.rate < 50):
                return Concern("confirm", f"Pacing rate {cmd.rate:g} is outside the usual 60-110. Confirm?")
        case ConnectPacemaker():
            if frame is not None and frame.pacemaker is not None:
                return Concern("refuse", "A temporary pacemaker is already connected.")
        case PacemakerAction():
            if cmd.action == "reposition_lead" and frame is not None and frame.pacemaker is not None and frame.pacemaker.lead_type != "transvenous":
                return Concern("refuse", "Epicardial wires cannot be repositioned; we would need a transvenous wire.")
        case AdministerDiuretic():
            mg = cmd.dose_mg * (40.0 if cmd.drug == "bumetanide" else 1.0)
            if mg > 200:
                return Concern("confirm", f"That is about {mg:.0f} mg of furosemide equivalent in one dose. Confirm?")
        case TransfuseBloodProduct():
            hgb = frame.labs.hgb if frame and frame.labs else None
            if cmd.product == "prbc" and hgb is not None and hgb >= 10.0:
                return Concern("confirm", f"Last hemoglobin is about {hgb:.0f}; transfusing above 10 is outside our usual threshold. Confirm the indication?")
            if cmd.units > 2:
                return Concern("confirm", f"{cmd.units} units at once: confirm, and do we need the massive transfusion protocol?")
    return None
