"""ScenarioDefinition: the authoring schema for clinical scenarios.

This is the contract between scenario authors (humans or the LLM generator in
``backend/scripts/generate_scenario.py``) and the simulator. It describes the synthetic
patient in clinical units (EF %, dyn·s·cm⁻⁵, mL) and the devices as a clinician would set
them up; :mod:`app.engine.scenario_loader` maps it onto engine parameters, and the
engine produces every vital sign from there. Nothing here scripts a vital sign.

Strict: unknown keys are rejected, every number has a physiological range, trigger and
success conditions are parsed by a whitelist expression parser, and cross-references
(events -> devices, rubric anchors -> events) are checked.
"""

from __future__ import annotations

import typing
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.engine.narration import READINGS, START, tokens
from app.engine.event_logger import BREACHES
from app.engine.expressions import (
    TELEMETRY_VARIABLES,
    TREND_VARIABLES,
    ExpressionError,
    FunctionSpec,
    compile_expression,
)
from app.models.commands import Command
from app.models.debrief import Domain
from app.models.ecg import ECGSubstrate

Difficulty = Literal["junior_fellow", "senior_fellow", "multidisciplinary_crisis"]
Rhythm = Literal["sinus", "afib_rvr", "vtach", "complete_heart_block", "junctional"]
TargetRole = Literal["attending", "fellow", "resident", "perfusionist", "nurse", "app", "team"]
CalloutRole = Literal["nurse", "perfusionist", "respiratory_therapist", "attending", "fellow", "resident", "app"]
SLUG = r"^[a-z0-9]+(_[a-z0-9]+)*$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------ patient
class SyntheticPatient(_Strict):
    """Synthetic demographics only (Zero-PHI): no names, dates or record numbers."""

    age_years: int = Field(default=58, ge=18, le=95)
    sex: Literal["M", "F"] = "M"
    weight_kg: float = Field(default=80.0, ge=40, le=200)


class PatientBaseline(_Strict):
    # Cardiovascular
    heart_rate_bpm: float = Field(ge=30, le=220)
    lvef_percent: float = Field(ge=5, le=75, description="LV ejection fraction at reference loading; the monitor value then follows preload/afterload.")
    rvef_percent: float = Field(ge=10, le=70)
    svr_dynes: float = Field(ge=300, le=2500, description="Systemic vascular resistance, dyn·s·cm⁻⁵.")
    pvr_dynes: float = Field(ge=40, le=2000, description="Pulmonary vascular resistance, dyn·s·cm⁻⁵ (massive PE ~1000-1600).")
    blood_volume_ml: float = Field(ge=2500, le=6500, description="Total circulating blood volume (normal adult ~4800-5000 mL).")
    native_rhythm: Rhythm = "sinus"
    ecg: ECGSubstrate | None = Field(default=None, description="Fixed ECG background (infarct, bundle branch block, LVH...) for the 12-lead.")
    pericardial_pressure_mmhg: float = Field(default=0.0, ge=0, le=30, description="> 0 models tamponade physiology.")
    functional_mr_onset_ml: float | None = Field(default=None, ge=40, le=200, description="LV filling (mL above its unstressed volume) at which the functional mitral regurgitation begins; the engine default is 140.")
    functional_mr: float = Field(default=0.0, ge=0, le=1, description="Functional mitral regurgitation (0-1) that opens as the LV distends and shrinks when it is decompressed.")
    structural_mr: float = Field(default=0.0, ge=0, le=1, description="Primary mitral regurgitation (0-1), e.g. papillary muscle rupture with a flail leaflet; does not depend on LV size.")
    vsd_severity: float = Field(default=0.0, ge=0, le=1, description="Ventricular septal defect size (0-1), e.g. post-infarct septal rupture; flow follows the LV-RV pressure difference.")
    aortic_regurgitation: float = Field(default=0.0, ge=0, le=1, description="Aortic regurgitation severity (0-1; ~0.6+ = acute severe, e.g. endocarditic leaflet destruction).")
    lvot_obstruction: float = Field(default=0.0, ge=0, le=1, description="Dynamic LVOT obstruction substrate with SAM (0-1): worse with inotropes, low preload and low afterload.")
    catecholamine_resistance: float = Field(default=0.0, ge=0, le=1, description="Alpha-1 catecholamine resistance (0-1): in NO-mediated vasoplegia norepinephrine stops working, vasopressin still does, and a nitric oxide pathway agent restores most of the response.")
    lv_diastolic_stiffness: float = Field(default=1.0, ge=0.5, le=3.0, description="LV diastolic stiffness vs normal (1): >1 = small stiff LV (hypertrophy, myocardial oedema), filling pressure rises at small volumes.")
    rv_diastolic_stiffness: float = Field(default=1.0, ge=0.5, le=3.0, description="RV diastolic stiffness vs normal (1): >1 = a dilated, stiff, pericardially constrained RV whose filling pressure climbs steeply with volume, so extra preload raises CVP without buying stroke volume.")
    septal_coupling: float = Field(default=0.0, ge=0.0, le=0.6, description="Interventricular dependence: share of the right ventricle's pressure (above 8 mmHg) that the left ventricle feels from outside through the shared septum. > 0 makes volume loading a distended RV steal left-sided filling (septal shift). Use 0.25-0.45 for acute right-heart failure.")
    lv_edv_ml: float | None = Field(default=None, ge=35, le=360, description="LV end-diastolic volume the echo should show at the start, mL (normal ~100-150, dilated > 200). Sets the size only: pressures and flows do not change.")
    rv_edv_ml: float | None = Field(default=None, ge=50, le=360, description="RV end-diastolic volume the echo should show at the start, mL (normal ~120-170, dilated > 220). Size only.")
    # Pulmonary & metabolic
    lung_compliance_ml_cmh2o: float = Field(ge=10, le=100)
    recruitable_shunt_fraction: float = Field(default=0.5, ge=0, le=1, description="Share of the shunt that PEEP above 5 can recruit (low = consolidated lung).")
    shunt_fraction: float = Field(ge=0.05, le=0.95, description="Intrapulmonary shunt fraction (0.85-0.95 = almost no native gas exchange).")
    vent_fio2: float = Field(ge=0.21, le=1.0)
    vent_peep_cmh2o: float = Field(ge=5, le=24)
    intubated: bool | None = Field(default=None, description="Mechanically ventilated at the start. None = intubated if on ECMO or shunt fraction >= 0.3.")
    baseline_lactate_mmol: float = Field(ge=0.5, le=18)
    baseline_hco3_meq: float = Field(ge=8, le=32)
    # Haematology (defaults: normal adult)
    hemoglobin_g_dl: float = Field(default=12.0, ge=5, le=18, description="Starting haemoglobin; feeds O2 content, DO2 and lactate.")
    platelets_k_ul: float = Field(default=220.0, ge=10, le=600, description="Starting platelet count, x10^3/uL.")
    metabolic_rate_percent: float = Field(default=100.0, ge=50, le=250, description="O2 consumption and CO2 production vs a resting adult (fever, sepsis, shivering raise it).")
    renal_injury: float = Field(default=0.0, ge=0, le=0.95, description="Acute kidney injury already established at the start (0 none, 0.95 anuric).")
    intra_abdominal_pressure_mmhg: float = Field(default=7.0, ge=0, le=40, description="Bladder pressure; > 12 = intra-abdominal hypertension (squeezes the IVC around a femoral drainage cannula, kidneys).")
    plasma_free_hb_mg_dl: float | None = Field(default=None, ge=0, le=300, description="Starting plasma-free Hb when haemolysis is already under way (default normal).")
    ldh_u_l: float | None = Field(default=None, ge=100, le=5000, description="Starting LDH (default normal).")
    arterial_line_damping: Literal["optimal", "underdamped", "overdamped"] | None = Field(
        default=None, description="Arterial-line transducer response; None = chosen per case.")
    aortic_stenosis: bool = Field(default=False, description="Arterial line shows a slow, late-peaking (parvus et tardus) upstroke.")
    aortic_compliance_factor: float = Field(
        default=1.0, ge=0.6, le=1.8,
        description="Size and compliance of the aorta and large arteries vs a typical adult (1.0). > 1 = a large, capacious aorta, so a "
                    "volume displacer (balloon pump) and each stroke volume produce a smaller pressure swing; < 1 = a small or stiff one.")


# ------------------------------------------------------------------ devices
class CannulaSpec(_Strict):
    site: str = Field(min_length=3, max_length=60, description="e.g. 'Right Femoral Vein', 'Left Femoral Artery', 'Right Internal Jugular Vein'.")
    size_fr: float = Field(ge=6, le=31, description="French size.")
    tip: str = Field(min_length=2, max_length=60, description="Tip location, e.g. 'IVC/RA Junction', 'Distal Abdominal Aorta', 'Right Atrium'.")


class DPCSpec(_Strict):
    present: bool = True
    size_fr: float = Field(default=7.0, ge=6, le=8)
    patent: bool = True


class CannulaConfig(_Strict):
    """Cannula set. Drainage 19-29 Fr; return 15-24 Fr arterial (VA) or 17-25 Fr venous (VV); dual-lumen VV 20-32 Fr
    (give the same cannula as drainage and ret); optional second drainage 15-25 Fr.
    Resistance scales with size^-4, so an undersized drainage cannula caps flow (chatter, very negative P_ven)."""

    configuration: Literal["VA_Femoral", "VA_Central", "V_AV_Hybrid", "VV_Fem_Jugular", "VV_Fem_Fem", "VV_Dual_Lumen"]
    drainage: CannulaSpec
    ret: CannulaSpec = Field(description="Return cannula.")
    drainage2: CannulaSpec | None = Field(default=None, description="Optional second drainage cannula (e.g. right IJ) joined with a Y.")
    distal_perfusion: DPCSpec | None = Field(default=None, description="Femoral VA only: distal perfusion cannula to the cannulated leg.")
    tip_separation_cm: float | None = Field(default=None, ge=0, le=30, description="VV only: drainage-to-return tip distance (>= 10 cm limits recirculation).")

    @model_validator(mode="after")
    def _sizes(self) -> CannulaConfig:
        if self.configuration == "VV_Dual_Lumen":
            if not 20 <= self.drainage.size_fr <= 32:
                raise ValueError("dual-lumen cannula must be 20-32 Fr")
        elif not 19 <= self.drainage.size_fr <= 29:
            raise ValueError("drainage cannula must be 19-29 Fr")
        venous_return = self.configuration.startswith("VV")
        lo, hi = (17, 25) if venous_return else (15, 24)
        if self.configuration != "VV_Dual_Lumen" and not lo <= self.ret.size_fr <= hi:
            raise ValueError(f"{'venous' if venous_return else 'arterial'} return cannula must be {lo}-{hi} Fr")
        if self.drainage2 is not None and not 15 <= self.drainage2.size_fr <= 25:
            raise ValueError("second drainage cannula must be 15-25 Fr")
        if self.distal_perfusion is not None and self.configuration not in ("VA_Femoral", "V_AV_Hybrid"):
            raise ValueError("a distal perfusion cannula belongs to femoral arterial cannulation")
        return self


class VAECMOState(_Strict):
    rpm: float = Field(ge=1000, le=5000)
    sweep_gas_lpm: float = Field(ge=0, le=15)
    fdo2: float = Field(ge=0.21, le=1.0, description="Oxygenator FDO2 (fraction of delivered O2 in sweep gas).")
    cannulae: CannulaConfig | None = Field(default=None, description="Cannula set; default 25 Fr femoral drainage, 17 Fr femoral arterial return, 7 Fr DPC.")
    oxygenator_rated_flow_lpm: float = Field(default=7.0, ge=2, le=10, description="Rated blood flow of the oxygenator.")
    cannulation_site: Literal["femoral", "axillary", "central"] = Field(
        default="femoral", description="Arterial return site. Femoral return can produce Harlequin (North-South) syndrome."
    )


class VVECMOState(_Strict):
    rpm: float = Field(ge=1000, le=5000)
    sweep_gas_lpm: float = Field(ge=0, le=15)
    fdo2: float = Field(ge=0.21, le=1.0)
    cannulae: CannulaConfig | None = Field(default=None, description="Cannula set; default 25 Fr femoral drainage, 21 Fr jugular return.")
    oxygenator_rated_flow_lpm: float = Field(default=7.0, ge=2, le=10, description="Rated blood flow of the oxygenator (65% -> 95% at Hb 12); above it post-oxygenator saturation falls.")
    parallel_oxygenators: bool = Field(default=False, description="Start with two oxygenators in parallel (flow split between them).")
    recirculation_fraction: float = Field(
        default=0.05, ge=0.0, le=0.35, description="Positional recirculation with these cannulae; rises further when flow exceeds native output."
    )


class ImpellaState(_Strict):
    model: Literal["CP", "5.5"] = "CP"
    p_level: int = Field(ge=0, le=9)
    malpositioned: bool = Field(default=False, description="Inlet against the septum / papillary muscle (suction-prone).")
    inlet_proximity: float = Field(default=0.0, ge=0, le=1, description="How close the inlet sits to the ventricular wall / subvalvular apparatus: 0 = free in the cavity, 1 = abutting it (same as malpositioned). In between, the inlet runs dry only when pump demand outruns chamber filling.")
    purge_pressure_mmhg: float = Field(default=600, ge=300, le=1500)


class ImpellaRPState(_Strict):
    """Right-sided microaxial pump (RA/IVC -> PA) running at the start."""

    p_level: int = Field(ge=0, le=9)
    outlet_in_rv: bool = Field(default=False, description="Outlet has fallen back across the pulmonic valve into the RV.")
    inlet_proximity: float = Field(default=0.0, ge=0, le=1, description="How close the inflow region sits to the IVC / RA wall: 0 = free in the blood column, 1 = abutting it.")


class IABPState(_Strict):
    ratio: Literal["1:1", "1:2", "1:3"] = "1:1"
    balloon_volume_ml: Literal[30, 40, 50] = Field(default=40, description="Balloon size. Sized to the patient's aorta: 30-34 mL for a small adult, 40 mL for most, 50 mL for a large one.")
    position: Literal["correct", "proximal", "distal"] = Field(
        default="correct",
        description="Where the catheter is sitting: correct (tip just distal to the left subclavian), proximal (migrated into the arch: "
                    "left subclavian / arch vessel obstruction) or distal (migrated across the visceral segment: renal hypoperfusion). "
                    "A migrated balloon still cycles correctly and augments less.")
    inflation_offset_ms: float = Field(default=0, ge=-250, le=250, description="0 = dicrotic notch; negative = early inflation.")
    deflation_offset_ms: float = Field(default=0, ge=-400, le=250, description="0 = just before systolic upstroke; negative = early deflation.")


class HeartMate3State(_Strict):
    rpm: float = Field(ge=3000, le=9000, description="Typical 4800-6200 rpm.")
    outflow_obstruction_severity: float = Field(default=0.0, ge=0, le=1)


class TemporaryVADState(_Strict):
    """Surgical temporary centrifugal VAD running at the start (RVAD: RA -> PA; LVAD: LA or LV apex -> aorta)."""

    speed_rpm: float = Field(ge=1000, le=5500)
    inflow_site: Literal["la", "lv"] | None = Field(default=None, description="LVAD only: left atrial (default) or LV apical inflow.")


class TemporaryPacemakerState(_Strict):
    lead_type: Literal["epicardial", "transvenous"] = Field(default="epicardial", description="Epicardial wires from surgery, or a transvenous RV wire.")
    atrial_wires: bool | None = Field(default=None, description="Epicardial atrial wires present (default yes for epicardial).")
    mode: Literal["AAI", "VVI", "DDD", "AOO", "VOO", "DOO"] | None = None
    rate: float = Field(default=80, ge=30, le=180)
    a_output_ma: float = Field(default=10, ge=0.1, le=20)
    v_output_ma: float = Field(default=10, ge=0.1, le=25)
    pacing_on: bool = True
    v_threshold_ma: float | None = Field(default=None, gt=0, le=25, description="Hidden ventricular capture threshold, mA.")
    a_threshold_ma: float | None = Field(default=None, gt=0, le=20, description="Hidden atrial capture threshold, mA.")


class ActiveInfusions(_Strict):
    norepinephrine: float = Field(default=0, ge=0, le=1, description="mcg/kg/min")
    dobutamine: float = Field(default=0, ge=0, le=20, description="mcg/kg/min")
    epinephrine: float = Field(default=0, ge=0, le=0.5, description="mcg/kg/min")
    vasopressin: float = Field(default=0, ge=0, le=0.1, description="units/min")
    heparin: float = Field(default=0, ge=0, le=40, description="units/kg/hr")
    milrinone: float = Field(default=0, ge=0, le=0.75, description="mcg/kg/min")
    dopamine: float = Field(default=0, ge=0, le=20, description="mcg/kg/min")
    furosemide: float = Field(default=0, ge=0, le=40, description="mg/hr (continuous loop diuretic)")
    esmolol: float = Field(default=0, ge=0, le=300, description="mcg/kg/min")
    inhaled_nitric_oxide: float = Field(default=0, ge=0, le=40, description="ppm")
    nicardipine: float = Field(default=0, ge=0, le=15, description="mg/hr (arterial vasodilator)")


class InitialDeviceState(_Strict):
    va_ecmo: VAECMOState | None = None
    vv_ecmo: VVECMOState | None = None
    impella: ImpellaState | None = None
    iabp: IABPState | None = None
    heartmate3: HeartMate3State | None = None
    impella_rp: ImpellaRPState | None = Field(default=None, description="Percutaneous right-sided microaxial pump (RA/IVC -> PA) running at the start.")
    temporary_rvad: TemporaryVADState | None = Field(default=None, description="Surgical temporary centrifugal RVAD (RA -> PA) running at the start.")
    temporary_lvad: TemporaryVADState | None = Field(default=None, description="Surgical temporary centrifugal LVAD (LA / LV -> aorta) running at the start.")
    chest_tubes: list[Literal["mediastinal", "pericardial", "left_pleural", "right_pleural"]] = Field(
        default_factory=list, description="Chest drains in place at the start (post-cardiotomy drains are tunnelled subxiphoid).")
    temporary_pacemaker: TemporaryPacemakerState | None = Field(default=None, description="Temporary pacemaker connected at the start.")
    active_infusions: ActiveInfusions = ActiveInfusions()

    @model_validator(mode="after")
    def _one_circuit(self) -> InitialDeviceState:
        if self.va_ecmo and self.vv_ecmo:
            raise ValueError("Only one ECMO circuit: choose va_ecmo or vv_ecmo")
        if self.temporary_rvad and self.temporary_rvad.inflow_site:
            raise ValueError("temporary_rvad drains the right atrium: leave inflow_site empty")
        if self.temporary_lvad and self.heartmate3:
            raise ValueError("A temporary LVAD cannot run alongside a durable LVAD")
        return self


# ------------------------------------------------------------------ events
EventParameter = Literal[
    "heart_rate_bpm", "lvef_percent", "rvef_percent", "svr_dynes", "pvr_dynes", "blood_volume_ml",
    "pericardial_pressure_mmhg", "shunt_fraction", "vent_fio2", "vent_peep_cmh2o", "native_rhythm",
    "metabolic_rate_percent", "hemoglobin_g_dl", "vent_rate_bpm", "vent_tidal_volume_ml",
    "ecmo_delta_p", "vv_recirculation_fraction",
    "impella_malpositioned", "impella_position", "impella_inlet_proximity", "impella_thrombosis", "impella_purge_pressure_mmhg",
    "impella_rp_p_level", "impella_rp_position", "impella_rp_inlet_proximity", "start_impella_rp_p_level",
    "iabp_helium_leak", "iabp_trigger_loss", "iabp_inflation_offset_ms", "iabp_deflation_offset_ms", "iabp_position",
    "iabp_balloon_volume_ml",
    "hm3_outflow_obstruction", "hm3_thrombosis", "hm3_driveline_disconnect",
    "rvad_thrombosis", "temp_lvad_thrombosis",
    "hit_onset",
    "intra_abdominal_pressure_mmhg", "lactate_mmol", "renal_injury", "oxygenator_thrombosis_delta_p", "oxygenator_thrombosis", "oxygenator_co2_failure", "sweep_delivery_loss",
    "heparin_units_kg_hr", "ecmo_rpm", "norepinephrine_mcg_kg_min", "vasopressin_units_min", "dobutamine_mcg_kg_min",
    "epinephrine_mcg_kg_min", "milrinone_mcg_kg_min", "dopamine_mcg_kg_min", "furosemide_mg_hr",
    "nicardipine_mg_hr",
    "structural_mr", "vsd_severity", "catecholamine_resistance", "aortic_regurgitation", "lvot_obstruction",
    # Staged cases: a time jump where the team has already placed a device (no-op if it is already in).
    "start_va_ecmo_rpm", "start_impella_p_level", "start_impella55_p_level", "impella_p_level", "start_rvad_rpm", "rvad_rpm",
    "start_lv_vent_open_pct", "lv_vent_open_pct", "start_iabp", "remove_device",
    # What the echo shows at a stage: chamber size only, pressures and flows unchanged.
    "lv_edv_ml", "rv_edv_ml",
]
FLAG_PARAMETERS = {"start_iabp", "impella_malpositioned", "iabp_helium_leak", "iabp_trigger_loss", "hm3_driveline_disconnect", "hit_onset"}
SEVERITY_PARAMETERS = {"renal_injury", "impella_thrombosis", "hm3_outflow_obstruction", "hm3_thrombosis",
                       "rvad_thrombosis", "temp_lvad_thrombosis", "oxygenator_thrombosis", "oxygenator_co2_failure", "sweep_delivery_loss", "structural_mr", "vsd_severity",
                       "aortic_regurgitation", "lvot_obstruction"}
REMOVABLE_DEVICES = ("ecmo", "impella", "lv_vent", "rvad", "temp_lvad", "iabp", "impella_rp")
STARTS_DEVICE = {"start_va_ecmo_rpm": "ecmo", "start_impella_p_level": "impella", "start_impella55_p_level": "impella", "start_rvad_rpm": "rvad", "start_lv_vent_open_pct": "lv_vent", "start_iabp": "iabp",
                                 "start_impella_rp_p_level": "impella_rp"}
DEVICE_OF_PARAMETER = {
    "ecmo_delta_p": "ecmo", "vv_recirculation_fraction": "vv_ecmo",
    "oxygenator_thrombosis_delta_p": "ecmo", "oxygenator_thrombosis": "ecmo", "ecmo_rpm": "ecmo", "oxygenator_co2_failure": "ecmo", "sweep_delivery_loss": "ecmo",
    "impella_malpositioned": "impella", "impella_position": "impella", "impella_inlet_proximity": "impella",
    "impella_thrombosis": "impella",
    "impella_rp_p_level": "impella_rp", "impella_rp_position": "impella_rp", "impella_rp_inlet_proximity": "impella_rp",
    "impella_purge_pressure_mmhg": "impella",
    "iabp_helium_leak": "iabp", "iabp_trigger_loss": "iabp", "iabp_inflation_offset_ms": "iabp", "iabp_deflation_offset_ms": "iabp",
    "iabp_position": "iabp", "iabp_balloon_volume_ml": "iabp",
    "hm3_outflow_obstruction": "heartmate3", "hm3_thrombosis": "heartmate3", "hm3_driveline_disconnect": "heartmate3",
}


class ParameterChange(_Strict):
    """One change applied when the event fires.

    operation ``set`` = new value; ``add`` = add value (e.g. blood_volume_ml -800 = haemorrhage);
    ``percent`` = relative change in % (e.g. rvef_percent -25 drops RVEF by a quarter).
    Flags (impella_malpositioned, iabp_helium_leak, iabp_trigger_loss, hm3_driveline_disconnect, hit_onset = heparin-induced
    thrombocytopenia: platelets fall ~60% over ~10 min)
    take true/false; hm3_outflow_obstruction / hm3_thrombosis take a 0-1 severity; native_rhythm
    takes a rhythm name; ecmo_delta_p is the target transmembrane pressure in mmHg; metabolic_rate_percent is O2
    consumption / CO2 production vs rest (100); hemoglobin_g_dl changes red-cell mass at constant volume (occult
    bleeding replaced by crystalloid, or haemolysis); vent_rate_bpm / vent_tidal_volume_ml change the ventilator.
    oxygenator_thrombosis_delta_p is the target delta-P from blood-path thrombus (hydraulic failure: haemolysis, platelet
    consumption, gas exchange largely kept), and oxygenator_thrombosis (0-1) sets that thrombus burden directly, which is steadier when
    the clot is heavy enough to change the flow it would have been calibrated at; oxygenator_co2_failure (0-1) blocks membrane CO2 removal with O2 transfer kept;
    sweep_delivery_loss (0-1) is set sweep lost before the oxygenator (kinked line, condensate: the gas check fixes it);
    intra_abdominal_pressure_mmhg is bladder pressure; lactate_mmol resets arterial lactate (a time jump), after which it follows O2 delivery; heparin_units_kg_hr changes the heparin infusion; ecmo_rpm is a scripted
    pump-speed change made off screen (e.g. the night team turned the pump up before the handoff); norepinephrine_mcg_kg_min,
    vasopressin_units_min, dobutamine_mcg_kg_min, epinephrine_mcg_kg_min, milrinone_mcg_kg_min, dopamine_mcg_kg_min
    furosemide_mg_hr and nicardipine_mg_hr (arterial vasodilator) are drip changes made
    off screen. structural_mr (0-1, flail leaflet; 0 = valve replaced) and vsd_severity (0-1 septal rupture; 0 = closed)
    are structural lesions, as are aortic_regurgitation (0 = valve replaced) and lvot_obstruction (dynamic SAM substrate). Staged cases: start_va_ecmo_rpm (femoral VA-ECMO at that speed), start_impella_p_level
    (percutaneous microaxial pump; start_impella55_p_level = surgical microaxial pump, replacing a CP), start_rvad_rpm (temporary RVAD), start_lv_vent_open_pct (RSPV surgical vent; needs ECMO) and start_iabp (flag, 1:1 balloon pump) start a
    device the team placed during a time jump, or only re-set it if it is already in; impella_p_level, rvad_rpm and
    lv_vent_open_pct change a device placed earlier; remove_device takes a device name (ecmo, impella, lv_vent, rvad,
    temp_lvad, iabp, impella_rp) with operation set. lv_edv_ml / rv_edv_ml state the LV / RV end-diastolic volume the echo shows
    at a stage (use one whenever a callout says a ventricle is bigger, small or tiny and the live size would not show it): the cavity
    moves to that size over about 15 s without changing any pressure or flow, and then follows loading again.
    """

    parameter: EventParameter
    operation: Literal["set", "add", "percent"] = "set"
    value: bool | float | str

    @model_validator(mode="after")
    def _value_kind(self) -> ParameterChange:
        p, v = self.parameter, self.value
        if p == "iabp_position":
            if self.operation != "set" or self.value not in ("correct", "proximal", "distal"):
                raise ValueError("iabp_position needs operation 'set' and one of correct, proximal, distal")
            return self
        if p == "impella_rp_position":
            if self.operation != "set" or self.value not in ("correct", "outlet_in_rv", "inlet_against_wall"):
                raise ValueError("impella_rp_position needs operation 'set' and one of correct, outlet_in_rv, inlet_against_wall")
            return self
        if p == "impella_position":
            if v not in ("correct", "inlet_against_wall", "too_deep", "in_aorta") or self.operation != "set":
                raise ValueError("impella_position needs operation 'set' and one of correct, inlet_against_wall, too_deep, in_aorta")
        elif p == "native_rhythm":
            if v not in typing.get_args(Rhythm) or self.operation != "set":
                raise ValueError(f"native_rhythm needs operation 'set' and one of {typing.get_args(Rhythm)}")
        elif p == "remove_device":
            if v not in REMOVABLE_DEVICES or self.operation != "set":
                raise ValueError(f"remove_device needs operation 'set' and one of {REMOVABLE_DEVICES}")
        elif p in FLAG_PARAMETERS:
            if not isinstance(v, bool) or self.operation != "set":
                raise ValueError(f"{p} is a flag: use operation 'set' with true/false")
        else:
            if isinstance(v, (bool, str)):
                raise ValueError(f"{p} needs a number")
            if p in SEVERITY_PARAMETERS and not (self.operation == "set" and 0 <= v <= 1):
                raise ValueError(f"{p} is a 0-1 severity set with operation 'set'")
            if p in ("lv_edv_ml", "rv_edv_ml") and not (self.operation == "set" and 35 <= v <= 360):
                raise ValueError(f"{p} needs operation 'set' and a volume of 35-360 mL")
            if self.operation == "percent" and not -95 <= v <= 300:
                raise ValueError("percent change must be between -95 and +300")
        return self


class Callout(_Strict):
    role: CalloutRole
    text: str = Field(min_length=3, max_length=400, description="What the AI team member says out loud when the event fires. "
                      "Current readings are placeholders filled from the simulation, e.g. 'MAP {map}, CVP {cvp}'.")
    after_sec: float | None = Field(
        default=None, ge=0, le=120,
        description="Seconds between the event and the line. Default: a line that quotes live readings waits for the "
        "event's own changes to show on the monitor; any other line is said at once.")


class ScenarioEvent(_Strict):
    id: str = Field(pattern=SLUG, max_length=48)
    description: str = Field(min_length=3, max_length=160, description="Instructor-facing label shown on the timeline.")
    trigger_time_sec: float | None = Field(default=None, ge=0, le=7200)
    trigger_condition: str | None = Field(
        default=None,
        description="Boolean expression on live telemetry, e.g. 'map > 75' or 'spo2 < 88 and t > 120'. "
        "With trigger_time_sec too, the condition is checked only after that time.",
    )
    changes: list[ParameterChange] = Field(default_factory=list, max_length=12)
    callout: Callout | None = None

    @field_validator("trigger_condition")
    @classmethod
    def _condition(cls, v: str | None) -> str | None:
        if v is not None:
            try:
                compile_expression(v, TELEMETRY_VARIABLES)
            except ExpressionError as exc:
                raise ValueError(str(exc)) from None
        return v

    @model_validator(mode="after")
    def _trigger(self) -> ScenarioEvent:
        if self.trigger_time_sec is None and self.trigger_condition is None:
            raise ValueError(f"event '{self.id}' needs trigger_time_sec or trigger_condition")
        if not self.changes and self.callout is None:
            raise ValueError(f"event '{self.id}' changes nothing and says nothing")
        return self


# ------------------------------------------------------------------ rubric
def _command_types() -> set[str]:
    union = typing.get_args(Command)[0]
    return {typing.get_args(m.model_fields["type"].annotation)[0] for m in typing.get_args(union)}


COMMAND_TYPES = _command_types()
BREACH_KEYS = {b.key for b in BREACHES}
DIAGNOSTIC_KINDS = {"abg", "tee", "circuit", "ramp", "labs", "iap", "cxr", "ecg", "vent"}


def _check_action(args: list, kw: dict) -> None:
    if args[0] not in COMMAND_TYPES:
        raise ValueError(f"unknown command type '{args[0]}'; one of {sorted(COMMAND_TYPES)}")


def _check_breach(args: list, kw: dict) -> None:
    if kw:
        raise ValueError("takes no keyword arguments")
    if args[0] not in BREACH_KEYS:
        raise ValueError(f"unknown breach '{args[0]}'; one of {sorted(BREACH_KEYS)}")


def _check_diag(args: list, kw: dict) -> None:
    if kw:
        raise ValueError("takes no keyword arguments")
    if args and args[0] not in DIAGNOSTIC_KINDS:
        raise ValueError(f"unknown diagnostic '{args[0]}'; one of {sorted(DIAGNOSTIC_KINDS)}")


def _check_text(args: list, kw: dict) -> None:
    if kw or not isinstance(args[0], str) or len(args[0]) < 3:
        raise ValueError("takes one text argument of 3+ characters")


RUBRIC_FUNCTIONS: dict[str, FunctionSpec] = {
    "action": FunctionSpec(
        "action('set_infusion', drug='epinephrine') - a team action of that command type has been taken; keyword filters "
        "match command fields, with __gte / __lte suffixes for numbers (p_level__gte=4).",
        1, 1, _check_action,
    ),
    "diagnostic": FunctionSpec("diagnostic('abg') - a diagnostic was obtained: abg (any blood gas), tee (echo), circuit (ECMO/LVAD/IABP check or circuit gases), ramp, or labs (CBC, coags, haemolysis panel, DO2 calculation); no argument = any.", 0, 1, _check_diag),
    "breach": FunctionSpec("breach('map_low') - this physiological breach has occurred.", 1, 1, _check_breach),
    "breach_open": FunctionSpec("breach_open('map_low') - this breach is ongoing right now.", 1, 1, _check_breach),
    "said": FunctionSpec("said('helium') - someone said this (case-insensitive) on the team channel.", 1, 1, _check_text),
}


class CriticalAction(_Strict):
    id: str = Field(pattern=SLUG, max_length=48)
    description: str = Field(min_length=3, max_length=200)
    target_role: TargetRole
    max_latency_sec: float = Field(gt=0, le=3600, description="Time allowed from the anchor (scenario start or anchor_event_id).")
    weight_points: float = Field(ge=1, le=50)
    success_condition: str = Field(
        description="Boolean expression evaluated on the session telemetry log at each second and action, e.g. "
        "\"action('set_impella', p_level__gte=4) and pcwp < 20\"."
    )
    mode: Literal["achieve", "avoid"] = Field(
        default="achieve", description="achieve: becomes true in time (late = partial). avoid: must never become true (safety item)."
    )
    anchor_event_id: str | None = Field(default=None, description="Latency is timed from when this event fired (default: T+00:00).")
    domain: Domain | None = None

    @field_validator("success_condition")
    @classmethod
    def _condition(cls, v: str) -> str:
        try:
            compile_expression(v, TREND_VARIABLES, RUBRIC_FUNCTIONS)
        except ExpressionError as exc:
            raise ValueError(str(exc)) from None
        return v


class ScenarioRubric(_Strict):
    critical_actions: list[CriticalAction] = Field(min_length=1, max_length=15)


# ------------------------------------------------------------------ case summary
class CaseSummary(_Strict):
    """Audience-facing case briefing shown before and during a case. Synthetic and spoiler-free: it sets the
    scene at T+00:00 and never names the scripted events, the hidden diagnosis or the expected fix."""

    one_liner: str = Field(min_length=10, max_length=200, description="One sentence for the scenario card.")
    presentation: str = Field(min_length=20, max_length=800, description="Who the patient is and how they got here.")
    history: list[str] = Field(default_factory=list, max_length=8, description="Relevant background, one item each.")
    support: list[str] = Field(default_factory=list, max_length=8, description="Devices, drips and airway as the case opens.")
    situation: str = Field(min_length=20, max_length=800, description="What is happening right now, as the team walks in.")
    think_about: list[str] = Field(default_factory=list, max_length=4, description="Open questions to engage the audience (no answers).")


# ------------------------------------------------------------------ scenario
class ScenarioDefinition(_Strict):
    schema_version: Literal[1] = 1
    scenario_id: str = Field(pattern=SLUG, min_length=3, max_length=64)
    title: str = Field(min_length=3, max_length=120)
    difficulty: Difficulty
    estimated_duration_min: int = Field(ge=5, le=90)
    clinical_vignette: str = Field(
        min_length=40, max_length=2500, description="Synthetic handoff read aloud by the AI nurse / attending at T+00:00."
    )
    learning_objectives: list[str] = Field(min_length=1, max_length=8)
    synthetic_patient: SyntheticPatient = SyntheticPatient()
    patient_baseline: PatientBaseline
    initial_devices: InitialDeviceState = InitialDeviceState()
    events: list[ScenarioEvent] = Field(default_factory=list, max_length=20)
    rubric: ScenarioRubric
    case_summary: CaseSummary | None = None

    @model_validator(mode="after")
    def _cross_refs(self) -> ScenarioDefinition:
        ids = [e.id for e in self.events]
        if len(ids) != len(set(ids)):
            raise ValueError("event ids must be unique")
        action_ids = [a.id for a in self.rubric.critical_actions]
        if len(action_ids) != len(set(action_ids)):
            raise ValueError("critical action ids must be unique")
        d = self.initial_devices
        present = {
            "ecmo": d.va_ecmo is not None or d.vv_ecmo is not None,
            "vv_ecmo": d.vv_ecmo is not None,
            "impella": d.impella is not None,
            "iabp": d.iabp is not None,
            "heartmate3": d.heartmate3 is not None,
        }
        for e in self.events:  # a staged case may start a device by event; later events may then change it
            for c in e.changes:
                if STARTS_DEVICE.get(c.parameter) in present:
                    present[STARTS_DEVICE[c.parameter]] = True
        for e in self.events:
            for c in e.changes:
                need = DEVICE_OF_PARAMETER.get(c.parameter)
                if need and not present[need]:
                    raise ValueError(f"event '{e.id}' changes {c.parameter} but initial_devices has no {need}")
        for where, line in [("clinical_vignette", self.clinical_vignette), *((e.id, e.callout.text) for e in self.events if e.callout)]:
            for key, moment in tokens(line):
                if key not in READINGS:
                    raise ValueError(f"'{where}' quotes an unknown reading {{{key}}}")
                if moment is not None and moment != START and moment not in ids:
                    raise ValueError(f"'{where}' looks back at unknown event '{moment}'")
        for a in self.rubric.critical_actions:
            if a.anchor_event_id is not None and a.anchor_event_id not in ids:
                raise ValueError(f"critical action '{a.id}' anchors to unknown event '{a.anchor_event_id}'")
        return self
