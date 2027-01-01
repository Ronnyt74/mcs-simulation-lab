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
from app.models.commands import ConnectPacemaker, PacemakerAction, SetPacemaker, AdministerBolus, AdministerDiuretic, AdministerDrugDose, CRRTAction, SetCRRT, StartCRRT, Command, SetECMO, SetHeartMate3, SetIABP, SetImpella, SetInfusion, SetTemporaryVAD, SetVentilator, TransfuseBloodProduct, AdjustCannula, ChangeCannula, EcmoCircuitAction, SetLVVent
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
    "dopamine": 10.0,
    "furosemide": 20.0,
    "methylene_blue": 0.5,
    "nicardipine": 10.0,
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
    "dopamine": 5.0,
    "furosemide": 20.0,
    "methylene_blue": 0.5,
    "nicardipine": 7.5,
}
MB_USUAL_MG_KG = 2.0  # 1-2 mg/kg is the usual rescue dose
HYDROXO_USUAL_G = 5.0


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
                        f"Pulse pressure is {h.pulse_pressure:.0f}, PCWP {h.pcwp:.0f}. Confirm going to {cmd.rpm:.0f} RPM?",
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
                        f"Suction alarm is on at P{imp.p_level}, flow {imp.flow_lpm:.1f}. Confirm P{cmd.p_level}?",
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
                    return Concern("confirm", f"Vent line is chattering at {v.open_pct}% open, {v.flow_lpm:.1f} L/min. Confirm {cmd.open_pct:.0f}%?")
        case SetTemporaryVAD():
            vad = (frame.rvad if cmd.vad == "rvad" else frame.temp_lvad) if frame else None
            name = "RVAD" if cmd.vad == "rvad" else "temporary LVAD"
            if vad is None:
                return Concern("refuse", f"There is no {name} on this patient.")
            pc = vad.percutaneous
            if pc is not None:
                name = "LA-FA pump"
                if cmd.speed_rpm is not None and pc.inflow_position != "la" and cmd.speed_rpm > vad.speed_set_rpm:
                    sat = f"{round(pc.inflow_saturation * 100)}%" if pc.inflow_saturation is not None else "n/a"
                    spo2 = f", SpO2 {frame.vitals.spo2}%" if frame is not None and frame.vitals is not None else ""
                    return Concern("confirm", f"Inflow line blood looks dark, inflow sat {sat}{spo2}. Confirm going up to {cmd.speed_rpm:.0f} RPM?")
                if cmd.infusate_rate_ml_h is not None and cmd.infusate_rate_ml_h < 5:
                    return Concern("confirm", f"Infusate under 5 mL/h leaves the pump seal under-lubricated; clot builds in the housing. Confirm {cmd.infusate_rate_ml_h:g} mL/h?")
            if cmd.speed_rpm is not None:
                if cmd.speed_rpm == 0:
                    return Concern("confirm", f"Zero RPM on a centrifugal {name} lets blood run backwards through the pump unless the line is clamped. Confirm?")
                up = cmd.speed_rpm > vad.speed_set_rpm
                if up and vad.chatter:
                    return Concern("confirm", f"The {name} inflow line is chattering at {vad.speed_set_rpm:.0f} RPM, {vad.flow_lpm:.1f} L/min. Confirm {cmd.speed_rpm:.0f}?")
                if abs(cmd.speed_rpm - vad.speed_set_rpm) > MAX_TVAD_STEP:
                    return Concern("confirm", f"That is {abs(cmd.speed_rpm - vad.speed_set_rpm):.0f} RPM in one step; we usually go 200 to 300 at a time. Confirm?")
                lv = frame.temp_lvad if frame else None
                if up and cmd.vad == "rvad" and lv is not None and vad.flow_lpm >= lv.flow_lpm - 0.3:
                    pcwp = f", PCWP {h.pcwp:.0f}" if h is not None else ""
                    return Concern("confirm", f"RVAD flow {vad.flow_lpm:.1f} is already at the LVAD flow {lv.flow_lpm:.1f}{pcwp}. Confirm {cmd.speed_rpm:.0f} RPM on the RVAD?")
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
                return Concern("refuse", "The console detected gas loss and won't restart that balloon.")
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
                return Concern("confirm", f"Tidal volume {cmd.tidal_volume_ml:.0f} mL. Confirm?")
            if cmd.fio2 is not None and v is not None and cmd.fio2 < v.fio2 - 0.25 and has_alarm(frame, "patient.spo2_low"):
                spo2 = f"Sats are {frame.vitals.spo2}%" if frame is not None and frame.vitals is not None else "Low sat alarm is on"
                return Concern("confirm", f"{spo2}. Confirm FiO2 from {round(v.fio2 * 100)}% to {round(cmd.fio2 * 100)}%?")
            if cmd.inspiratory_pressure is not None and v is not None and cmd.inspiratory_pressure + (cmd.peep if cmd.peep is not None else v.peep) > 35:
                return Concern("confirm", "That puts peak pressure above 35 cmH2O. Confirm?")
            if cmd.rate is not None and cmd.rate > 30:
                return Concern("confirm", f"Rate {cmd.rate:.0f}. Confirm?")
        case SetHeartMate3():
            m = frame.heartmate3 if frame else None
            if m is None:
                return Concern("refuse", "There is no LVAD on this patient.")
            if cmd.speed_rpm is not None:
                up = cmd.speed_rpm > m.speed_set_rpm
                if up and (has_alarm(frame, "hm3.suction") or (m.ramp is not None and m.ramp.state == "stopped_suction" and m.flow_lpm < m.low_flow_alarm_lpm)):
                    return Concern(
                        "confirm",
                        f"Suction events at {m.speed_set_rpm:.0f}, flow {m.flow_lpm:.1f}, PI {m.pulsatility_index:.1f}. Confirm {cmd.speed_rpm:.0f} RPM?",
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
                reasons.append(f"pulse pressure is {h.pulse_pressure:.0f}")
            if has_alarm(frame, "patient.spo2_low"):
                reasons.append("saturations are low")
            if reasons and not has_alarm(frame, "impella.suction") and not has_alarm(frame, "ecmo.low_venous_pressure"):
                return Concern(
                    "confirm",
                    f"Heads up, {' and '.join(reasons)}. Confirm the {cmd.ml:.0f} mL bolus?",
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
        case ChangeCannula():
            e = frame.ecmo if frame else None
            if e is None:
                return Concern("refuse", "There is no ECMO circuit on this patient.")
            if cmd.action == "cancel":
                return None
            if cmd.cannula == "dpc" or (cmd.cannula == "second_drainage" and cmd.action == "remove"):
                return Concern("confirm", "Confirm the cannula change, with the physician at the bedside?")
            return Concern("confirm", "That cannula change clamps the circuit for the switch-over, off pump for a while. "
                                      "Physician, imaging and blood at the bedside? Confirm.")
        case EcmoCircuitAction():
            if cmd.action == "exchange_oxygenator":
                return Concern("confirm", "An oxygenator exchange takes the patient off pump for about 45 seconds. Ventilator and pressors ready? Confirm.")
            if cmd.action == "add_parallel_oxygenator":
                e = frame.ecmo if frame else None
                post = frame.oxygenation.post_oxygenator_saturation if frame else None
                if e is not None and e.oxygenator_count >= 2:
                    return Concern("refuse", "There are already two oxygenators running in parallel.")
                if e is not None and post is not None and post >= 0.99 and e.flow_lpm < e.rated_flow_lpm - 0.3:
                    return Concern("confirm", f"Post-oxygenator sat is {post * 100:.0f}% at {e.flow_lpm:.1f} litres; this oxygenator is rated to {e.rated_flow_lpm:.0f}. "
                                              "Splicing one in takes us off pump about 30 seconds. Confirm?")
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
                return Concern("confirm", f"Monitor shows {pm.v_paced_percent}% ventricular paced. Confirm pausing the pacer?")
            if cmd.mode in ("AOO", "VOO", "DOO") and hr is not None and pm is not None and hr > (cmd.rate or pm.rate) + 5 and pm.v_paced_percent < 50:
                return Concern("confirm", f"Monitor heart rate is {hr}, above the pacing rate. Confirm asynchronous {cmd.mode}?")
            if cmd.mode == "AAI" and frame and frame.vitals and frame.vitals.rhythm in ("complete_heart_block", "afib_rvr"):
                return Concern("confirm", f"Monitor heart rate {frame.vitals.heart_rate}. AAI paces the atrial wires only. Confirm AAI?")
            if cmd.v_output_ma is not None and pm is not None and cmd.v_output_ma < pm.v_output_ma and cmd.v_output_ma < 3:
                return Concern("confirm", f"Ventricular output from {pm.v_output_ma:g} to {cmd.v_output_ma:g} mA. Confirm?")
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
        case AdministerDrugDose():
            dose = cmd.dose
            if cmd.drug == "methylene_blue":
                if dose is not None and dose > MB_USUAL_MG_KG:
                    return Concern("confirm", f"{dose:g} mg/kg is above the usual 1 to 2 mg/kg of methylene blue, and high doses carry a serotonin-syndrome and haemolysis risk. Confirm?")
            elif dose is not None and dose > HYDROXO_USUAL_G:
                return Concern("confirm", f"{dose:g} g is above the usual 5 g of hydroxocobalamin. Confirm?")
        case TransfuseBloodProduct():
            hgb = frame.labs.hgb if frame and frame.labs else None
            if cmd.product == "prbc" and hgb is not None and hgb >= 10.0:
                return Concern("confirm", f"Last hemoglobin is about {hgb:.0f}; transfusing above 10 is outside our usual threshold. Confirm the indication?")
            if cmd.units > 2:
                return Concern("confirm", f"{cmd.units} units at once: confirm, and do we need the massive transfusion protocol?")
    return None
