"""Plain-language text for executed simulator commands (timeline and read-backs)."""

from __future__ import annotations

from app.engine.pharmacology import DOSE_DEFAULT, DOSE_UNITS, UNITS, DoseDrug, Drug
from app.models.commands import (
    AdministerDrugDose,
    ChestTube,
    BedsideCare,
    SetVentilator,
    AdministerBolus,
    Command,
    DrawABG,
    GiveVolume,
    InjectFault,
    InsertIABP,
    InsertImpella,
    RemoveDevice,
    InitiateECMO,
    SetECMO,
    SetHeartMate3,
    SetIABP,
    SetImpella,
    SetImpellaPurge,
    SetInfusion,
    SetPatient,
    OrderLabPanel,
    TransfuseBloodProduct,
    AdjustCannula,
    ChangeCannula,
    EcmoCircuitAction,
    InsertTemporaryVAD,
    InsertLVVent,
    SetLVVent,
    RelieveTamponade,
    SetTemporaryVAD,
)
from app.engine.labs_and_oxygenation import PANEL_LABEL

PRODUCT_LABEL = {"prbc": "packed red cells", "platelets": "platelets", "ffp": "FFP", "cryo": "cryoprecipitate"}

DRUG_LABEL = {
    "norepinephrine": "Norepinephrine",
    "dobutamine": "Dobutamine",
    "epinephrine": "Epinephrine",
    "vasopressin": "Vasopressin",
    "heparin": "Heparin",
    "bivalirudin": "Bivalirudin",
    "milrinone": "Milrinone",
    "esmolol": "Esmolol",
    "inhaled_nitric_oxide": "Inhaled nitric oxide",
    "dopamine": "Dopamine",
    "furosemide": "Furosemide infusion",
    "methylene_blue": "Methylene blue infusion",
    "nicardipine": "Nicardipine",
}
DOSE_DRUG_LABEL = {"methylene_blue": "Methylene blue", "hydroxocobalamin": "Hydroxocobalamin"}
FLUID_LABEL = {"crystalloid": "crystalloid", "albumin": "5% albumin", "prbc": "packed red cells"}
POSITION_LABEL = {
    "correct": "correct position",
    "inlet_against_wall": "inlet against the wall",
    "too_deep": "too deep",
    "in_aorta": "pulled back into the aorta",
    "outlet_in_rv": "outlet fallen back into the RV",
}
REMOVED_LABEL = {"iabp": "IABP", "impella": "Microaxial pump", "impella_rp": "Right-sided microaxial pump", "rvad": "Temporary RVAD", "temp_lvad": "Temporary LVAD", "lv_vent": "Surgical LV vent", "ecmo": "ECMO (decannulated)", "pacemaker": "Temporary pacemaker"}


def fmt_rate(drug: str, rate: float) -> str:
    unit = UNITS[Drug(drug)]
    if drug == "vasopressin":
        num = f"{rate:.2f}".rstrip("0").rstrip(".") if rate else "0"
    elif drug in ("dobutamine", "heparin", "esmolol", "inhaled_nitric_oxide", "dopamine", "furosemide", "nicardipine"):
        num = f"{rate:g}"
    elif drug == "bivalirudin":
        num = f"{rate:g}"
    else:
        num = f"{rate:.2f}".rstrip("0").rstrip(".") if rate else "0"
    return f"{num} {unit}"


def fdo2_pct(fio2: float) -> str:
    return f"{round(fio2 * 100)}%"


def describe(cmd: Command) -> str:  # noqa: C901 - one branch per command type
    match cmd:
        case SetECMO():
            parts = []
            if cmd.rpm is not None:
                parts.append(f"pump {cmd.rpm:.0f} RPM")
            if cmd.sweep_lpm is not None:
                parts.append(f"sweep {cmd.sweep_lpm:g} L/min")
            if cmd.fio2 is not None:
                parts.append(f"FdO2 {fdo2_pct(cmd.fio2)}")
            if cmd.clamped is not None:
                parts.append("circuit clamped" if cmd.clamped else "clamps off")
            if cmd.venous_return_fraction is not None:
                parts.append(f"V-AV split {round(cmd.venous_return_fraction * 100)}% to the RA")
            return "ECMO: " + ", ".join(parts) if parts else "ECMO: no change"
        case SetImpella():
            parts = []
            if cmd.p_level is not None:
                parts.append(f"P{cmd.p_level}")
            if cmd.position is not None:
                parts.append("repositioned" if cmd.position == "correct" else POSITION_LABEL[cmd.position])
            if cmd.inlet_proximity is not None and cmd.position is None:
                parts.append("inlet free in the chamber" if cmd.inlet_proximity <= 0 else f"inlet {round(cmd.inlet_proximity * 100)}% of the way onto the wall")
            return ("Right-sided microaxial pump: " if cmd.device == "impella_rp" else "Microaxial pump: ") + ", ".join(parts)
        case SetImpellaPurge():
            name = "Right-sided microaxial pump" if cmd.device == "impella_rp" else "Microaxial pump"
            if cmd.action == "flush":
                return f"{name} purge flushed"
            if cmd.action == "replace_cassette":
                return f"{name} purge cassette replaced"
            if cmd.dextrose_percent is not None:
                return f"{name} purge solution D{cmd.dextrose_percent}"
            return f"{name} purge fault (instructor)"
        case InsertImpella():
            return f"{'Surgical' if cmd.model == '5.5' else 'Percutaneous'} microaxial pump inserted at P{cmd.p_level}"
        case InitiateECMO():
            site = {"femoral": "femoral", "axillary": "axillary", "central": "central"}[cmd.return_site]
            where = f" ({site} return)" if cmd.mode == "VA" else ""
            dpc = "" if cmd.mode != "VA" or cmd.return_site != "femoral" else (
                " with a distal perfusion cannula" if cmd.distal_perfusion else " with NO distal perfusion cannula")
            return f"{cmd.mode}-ECMO initiated{where} at {cmd.rpm:.0f} rpm{dpc}"
        case SetTemporaryVAD():
            name = "RVAD" if cmd.vad == "rvad" else "Temporary LVAD"
            parts = []
            if cmd.distal_perfusion:
                parts.append("distal perfusion catheter placed")
            if cmd.infusate_rate_ml_h is not None:
                parts.append(f"infusate {cmd.infusate_rate_ml_h:g} mL/h")
            if cmd.infusate_action:
                parts.append({"clear_line": "infusate line cleared", "change_bag": "new infusate bag"}[cmd.infusate_action])
            if cmd.restore_power:
                parts.append("power restored")
            if cmd.hand_crank is not None:
                parts.append("hand crank" if cmd.hand_crank else "off hand crank")
            if cmd.speed_rpm is not None:
                parts.append(f"{cmd.speed_rpm:.0f} RPM")
            if cmd.reposition:
                parts.append("cannula repositioned into the PA" if cmd.vad == "rvad" else "transseptal cannula readvanced into the LA")
            if cmd.low_flow_alarm_lpm is not None:
                parts.append(f"low-flow alarm {cmd.low_flow_alarm_lpm:g} L/min")
            if cmd.oxygenator is not None:
                parts.append("oxygenator spliced in" if cmd.oxygenator else "oxygenator removed")
            if cmd.sweep_lpm is not None:
                parts.append(f"oxygenator sweep {cmd.sweep_lpm:g} L/min")
            if cmd.fio2 is not None:
                parts.append(f"oxygenator FdO2 {round(cmd.fio2 * 100)}%")
            if cmd.exchange_oxygenator:
                parts.append("oxygenator exchange")
            return f"{name}: " + (", ".join(parts) or "no change")
        case InsertTemporaryVAD():
            if cmd.cannula == "LA_FA_Transseptal":
                return f"Percutaneous LA-FA VAD started (21 Fr transseptal inflow, {cmd.arterial_fr} Fr femoral arterial return) at {max(3000.0, cmd.speed_rpm):.0f} RPM"
            where = {"RVAD": "RA to PA dual-lumen", "LVAD": "left atrium to aorta"}[cmd.config]
            if cmd.config == "LVAD" and cmd.inflow_site == "lv":
                where = "LV apex to aorta"
            return f"Temporary {cmd.config} started ({where}) at {cmd.speed_rpm:.0f} RPM"
        case InsertLVVent():
            where = {"lv_apex": "LV apex", "rspv_lv": "RSPV to LV", "la": "left atrium", "pa": "pulmonary artery"}[cmd.site]
            return f"Surgical vent placed ({where}, {cmd.size_fr:g} Fr) into the ECMO venous line, clamp {cmd.open_pct:.0f}% open"
        case SetLVVent():
            parts = []
            if cmd.action == "flush":
                parts.append("vent line flushed")
            elif cmd.action == "revise":
                parts.append("vent line surgically revised")
            if cmd.open_pct is not None:
                parts.append("vent clamped" if cmd.open_pct <= 0 else f"vent clamp {cmd.open_pct:.0f}% open")
            return "LV vent: " + (", ".join(parts) or "no change")
        case RelieveTamponade():
            return "Cardiac surgery called: " + ("bedside re-exploration" if cmd.method == "surgical_reexploration" else "pericardiocentesis")
        case SetIABP():
            parts = []
            if cmd.pumping is not None:
                parts.append("pumping" if cmd.pumping else "standby")
            if cmd.ratio is not None:
                parts.append(f"1:{cmd.ratio}")
            if cmd.inflate_offset_ms is not None:
                parts.append(f"inflation {cmd.inflate_offset_ms:+.0f} ms")
            if cmd.deflate_offset_ms is not None:
                parts.append(f"deflation {cmd.deflate_offset_ms:+.0f} ms")
            if cmd.trigger is not None:
                parts.append(f"{cmd.trigger.upper() if cmd.trigger == 'ecg' else 'pressure'} trigger")
            if cmd.augmentation_pct is not None:
                parts.append(f"augmentation {cmd.augmentation_pct}%")
            if cmd.position is not None:
                parts.append("repositioned" if cmd.position == "correct" else f"position {cmd.position}")
            return "IABP: " + ", ".join(parts)
        case ChestTube():
            where = cmd.site.replace("_", " ")
            return f"{where.capitalize()} chest tube " + ("removed" if cmd.action == "remove" else "placed")
        case InsertIABP():
            return f"IABP {cmd.balloon_volume_ml} mL inserted, 1:{cmd.ratio}"
        case SetVentilator():
            from app.ai.tools import describe_vent_change

            return "Ventilator " + describe_vent_change(cmd, None)
        case SetHeartMate3():
            parts = []
            if cmd.speed_rpm is not None:
                parts.append(f"speed {cmd.speed_rpm:.0f} RPM")
            if cmd.low_speed_limit_rpm is not None:
                parts.append(f"low speed limit {cmd.low_speed_limit_rpm:.0f} RPM")
            if cmd.artificial_pulse is not None:
                parts.append("artificial pulse " + ("on" if cmd.artificial_pulse else "off"))
            if cmd.low_flow_alarm_lpm is not None:
                parts.append(f"low-flow alarm {cmd.low_flow_alarm_lpm:g} L/min")
            if cmd.speed_ramp is not None:
                parts.append("speed ramp study started" if cmd.speed_ramp == "start" else "speed ramp aborted")
            if cmd.reconnect_driveline:
                parts.append("driveline reconnected")
            if cmd.power_source is not None:
                parts.append(f"on {cmd.power_source}")
            return "LVAD: " + ", ".join(parts)
        case RemoveDevice():
            return f"{REMOVED_LABEL[cmd.device]} removed"
        case GiveVolume():
            return f"Volume {cmd.ml:+.0f} mL" if cmd.ml >= 0 else f"Blood loss {-cmd.ml:.0f} mL"
        case AdministerBolus():
            return f"{cmd.ml:.0f} mL {FLUID_LABEL[cmd.fluid]} bolus"
        case SetInfusion():
            label = DRUG_LABEL[cmd.drug]
            return f"{label} stopped" if cmd.dose == 0 else f"{label} at {fmt_rate(cmd.drug, cmd.dose)}"
        case AdministerDrugDose():
            dose = cmd.dose if cmd.dose is not None else DOSE_DEFAULT[DoseDrug(cmd.drug)]
            return f"{DOSE_DRUG_LABEL[cmd.drug]} {dose:g} {DOSE_UNITS[DoseDrug(cmd.drug)]} IV"
        case SetPatient():
            fields = [k for k, v in cmd.model_dump(exclude={"type"}).items() if v is not None]
            if fields == ["ventilator_fio2"]:
                return f"Ventilator FiO2 {fdo2_pct(cmd.ventilator_fio2)}"  # type: ignore[arg-type]
            if fields == ["peep"]:
                return f"PEEP {cmd.peep:g} cmH2O"
            return "Patient change: " + ", ".join(fields)
        case DrawABG():
            return f"ABG drawn ({cmd.site.replace('_', ' ')})"
        case AdjustCannula():
            if cmd.action == "flush_dpc":
                return "Distal perfusion cannula flushed"
            which = "Drainage" if cmd.cannula == "venous" else "Return"
            return f"{which} cannula {'advanced' if cmd.action == 'advance_2cm' else 'pulled back'} 2 cm"
        case ChangeCannula():
            return describe_cannula_change(cmd)
        case EcmoCircuitAction():
            return {
                "exchange_oxygenator": "Emergency oxygenator exchange started",
                "deair_circuit": "Circuit de-aired, pump restarted",
                "add_parallel_oxygenator": "Second oxygenator being spliced in parallel",
                "remove_parallel_oxygenator": "Parallel oxygenator clamped out",
                "check_gas_supply": "Sweep gas path checked (wall gas, blender, flowmeter, line, oxygenator exhaust)",
            }[cmd.action]
        case BedsideCare():
            if cmd.action == "abdominal_decompression":
                return {"ng_rectal": "Abdomen decompressed (NG and rectal tubes)", "paracentesis": "Bedside paracentesis",
                        "surgical": "Decompressive laparotomy"}[cmd.method or "ng_rectal"]
            return {"fever_control": "Fever control: antipyretic and active cooling", "deepen_sedation": "Sedation / analgesia deepened",
                    "neuromuscular_blockade": "Neuromuscular blockade given", "measure_bladder_pressure": "Bladder pressure measured"}[cmd.action]
        case OrderLabPanel():
            return f"Lab sent: {PANEL_LABEL[cmd.panel]}" + (" (stat)" if cmd.stat else "")
        case TransfuseBloodProduct():
            unit = "pooled dose" if cmd.product == "cryo" else "unit"
            return f"Transfusing {cmd.units} {unit}{'s' if cmd.units > 1 else ''} of {PRODUCT_LABEL[cmd.product]}"
        case InjectFault():
            return f"Fault: {cmd.fault.replace('_', ' ')} (severity {cmd.severity:g})"
    return cmd.type  # pragma: no cover


_CANNULA_SITE_LABEL = {
    "r_fem_vein": "right femoral vein", "l_fem_vein": "left femoral vein", "rij": "right internal jugular vein",
    "ra": "right atrium", "l_fem_art": "left femoral artery", "r_fem_art": "right femoral artery",
    "r_axillary": "right axillary artery", "aorta": "ascending aorta",
}


def describe_cannula_change(cmd: ChangeCannula) -> str:
    size = f" {cmd.size_fr:g} Fr" if cmd.size_fr is not None else ""
    where = f" ({_CANNULA_SITE_LABEL[cmd.site]})" if cmd.site else ""
    if cmd.action == "cancel":
        return "Cannula procedure stopped"
    if cmd.cannula == "dpc":
        return f"Distal perfusion cannula{size} {'placed' if cmd.action == 'add' else 'removed'}"
    if cmd.cannula == "second_drainage":
        return f"Second drainage cannula{size}{where} {'ordered' if cmd.action == 'add' else 'removed'}"
    if cmd.cannula == "dual_lumen":
        return f"Dual-lumen jugular cannula{size} ordered"
    return f"{'Drainage' if cmd.cannula == 'drainage' else 'Return'} cannula exchange{size}{where} ordered"
