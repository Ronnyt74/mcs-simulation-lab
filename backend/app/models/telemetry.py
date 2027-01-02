"""Pydantic v2 schemas for telemetry broadcast to clients (30 Hz in Step 2)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from app.ai.cast import CareTeamCast
from app.models.timeline import TimelineEntry
from pydantic import BaseModel, ConfigDict, Field


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AlarmPriority(StrEnum):
    """Bedside alarm priority. HIGH renders red; MEDIUM and ADVISORY render yellow."""

    HIGH = "high"
    MEDIUM = "medium"
    ADVISORY = "advisory"


class Alarm(_Frozen):
    code: str = Field(description="Stable machine-readable alarm id, e.g. 'impella.suction'.")
    message: str
    priority: AlarmPriority
    source: str = Field(description="'patient', 'ecmo', 'impella', 'impella_rp', 'iabp', 'heartmate3', 'rvad', 'temp_lvad', 'lv_vent', 'crrt' or 'ventilator'.")


class Hemodynamics(_Frozen):
    """Beat-averaged values from the last completed cardiac cycle."""

    heart_rate: float
    systolic_bp: float
    diastolic_bp: float
    mean_arterial_pressure: float
    pulse_pressure: float
    cvp: float
    pa_systolic: float
    pa_diastolic: float
    pa_mean: float
    pcwp: float
    lvedp: float
    lv_peak_systolic_pressure: float
    lvot_gradient: float = Field(default=0.0, description="LV peak systolic minus peak aortic pressure while the aortic valve is open, mmHg (balloon augmentation excluded).")
    lvedv: float
    lvesv: float
    lv_ejection_fraction: float
    native_stroke_volume: float = Field(description="Volume ejected through the aortic valve per beat (mL).")
    native_cardiac_output: float = Field(description="Aortic-valve output (L/min).")
    rv_output: float = Field(description="Pulmonary blood flow through the pulmonic valve (L/min).")
    total_systemic_flow: float = Field(description="Native + all device flow reaching the systemic circulation (L/min).")
    aortic_valve_open_ms: float
    aortic_valve_closed: bool = Field(description="True when the aortic valve did not open during the last beat.")
    lv_stasis: bool = Field(description="Aortic valve closed for several consecutive beats: spontaneous echo contrast ('smoke') expected on TEE.")
    aortic_valve_opening_ratio: float = Field(default=1.0, description="Share of the last 15 beats on which the aortic valve opened, 0-1.")
    vsd_severity: float = Field(default=0.0, ge=0.0, le=1.0, description="Size of a ventricular septal defect, 0 none to 1 very large (0.7 is about 1.8 cm): drawn on the echo.")
    vsd_left_to_right_lpm: float = Field(default=0.0, ge=0.0, description="Flow through the septal defect from LV to RV, beat average.")
    vsd_right_to_left_lpm: float = Field(default=0.0, ge=0.0, description="Flow through the septal defect from RV to LV, beat average.")
    lv_smoke: float = Field(default=0.0, description="Spontaneous echo contrast in the LV, 0 none to 1 dense: rises as less of the cavity is renewed each beat.")
    pericardial_pressure: float = Field(default=0.0, description="Ground truth pericardial pressure, mmHg (tamponade when > ~5); echo and debrief only.")


class Oxygenation(_Frozen):
    spo2_right_radial: float = Field(description="Upper-body (right radial) saturation, 0-1.")
    spo2_lower_body: float = Field(description="Lower-body (femoral) saturation, 0-1.")
    pao2_right_radial: float
    pao2_lower_body: float
    paco2: float
    svo2: float
    pre_oxygenator_saturation: float | None = None
    post_oxygenator_saturation: float | None = None


class CannulaOut(_Frozen):
    site: str
    size_fr: float
    tip: str
    depth_offset_cm: float = Field(description="From the intended tip position; + advanced, - pulled back.")


class DistalPerfusionOut(_Frozen):
    present: bool
    size_fr: float
    patent: bool


class CannulaProcedureOut(_Frozen):
    kind: str
    label: str
    phase: Literal["placing", "off_pump"] = Field(description="placing: new cannula going in with the pump running; off_pump: lines clamped for the switch-over.")
    remaining_s: float


class CannulaeOut(_Frozen):
    configuration: Literal["VA_Femoral", "VA_Central", "V_AV_Hybrid", "VV_Fem_Jugular", "VV_Fem_Fem", "VV_Dual_Lumen"]
    drainage: CannulaOut
    drainage2: CannulaOut | None = Field(default=None, description="Second drainage cannula joined to the venous line with a Y.")
    ret: CannulaOut = Field(description="Return cannula (arterial on VA, venous on VV).")
    dpc: DistalPerfusionOut | None
    drainage_max_flow_lpm: float = Field(description="Flow ceiling of the drainage cannula (chatter beyond it).")
    tip_separation_cm: float | None = Field(default=None, description="VV: drainage-to-return tip distance.")
    limb_nirs: float | None = Field(default=None, description="Cannulated (ipsilateral) limb rSO2, % (femoral VA).")
    vent_limb: Literal["v_av", "impella", "surgical"] | None = None
    vent_site: Literal["lv_apex", "rspv_lv", "la", "pa"] | None = Field(default=None, description="Surgical vent site when vent_limb is 'surgical'.")
    vent_limb_flow_lpm: float | None = None
    procedure: CannulaProcedureOut | None = Field(default=None, description="Cannula change being carried out.")


class CircuitNodes(_Frozen):
    venous_p: float
    venous_so2: float | None
    chatter: bool = Field(description="P_ven < -85 mmHg or flow held at the drainage cannula ceiling.")
    pump_rpm: float
    pump_flow_lpm: float
    cavitation: bool
    air: bool
    p_int: float
    p_post: float
    delta_p: float
    post_so2: float | None
    clot: bool = Field(description="Delta-P > 50 mmHg: clot / fibrin burden.")
    exchange_remaining_s: float
    p_art: float
    return_so2: float | None


class MixingZone(_Frozen):
    """Femoral VA: where retrograde circuit flow meets antegrade native LV ejection in the aorta."""

    position: float = Field(description="0 = aortic root, 1 = iliac bifurcation.")
    label: str
    native_fraction: float = Field(description="Share of systemic flow from the LV (aortic valve + microaxial pump/LVAD).")
    native_so2: float
    circuit_so2: float | None
    native_perfused: list[str] = Field(description="Branches supplied by native (lung-oxygenated) blood.")


class CRRTLimb(_Frozen):
    """CRRT connected in line with the ECMO circuit: access after the oxygenator, return before it."""

    state: str
    modality: str
    blood_flow_lpm: float
    p_access: float
    p_return: float
    access_node: Literal["post_oxygenator"] = "post_oxygenator"
    return_node: Literal["pre_oxygenator"] = "pre_oxygenator"
    alarm: bool = False


class ECMOCircuitMap(_Frozen):
    cannulae: CannulaeOut
    nodes: CircuitNodes
    mixing: MixingZone | None = None
    crrt: CRRTLimb | None = None
    upper_body_so2: float
    lower_body_so2: float
    mixed_venous_so2: float


class SurgicalVentStatus(_Frozen):
    """Surgical LV / LA / PA vent Y-connected into the VA-ECMO venous line."""

    site: Literal["lv_apex", "rspv_lv", "la", "pa"]
    site_label: str
    chamber: Literal["lv", "la", "pa"]
    size_fr: float
    open_pct: int = Field(description="Adjustable vent clamp opening, % (0 = clamped).")
    flow_lpm: float
    flow_min_lpm: float
    flow_max_lpm: float
    line_pressure: float = Field(description="Vent line pressure near the Y-connector, mmHg.")
    suction: bool
    thrombus: float = Field(description="Ground truth clot burden 0-1 (debrief / instructor only).")
    inserting_s: float | None = Field(default=None, description="Seconds until the vent is in and flowing.")
    revision_s: float | None = Field(default=None, description="Seconds left of a surgical vent-line revision (vent clamped).")
    air_entrained_events: int = 0


class ECMOStatus(_Frozen):
    """Console readout (generic centrifugal ECMO console naming)."""

    mode: str
    rpm: float
    flow_lpm: float
    sweep_lpm: float
    fio2: float
    clamped: bool
    p_ven: float = Field(description="Venous (drainage / pump inlet) pressure, mmHg. Negative when draining.")
    p_int: float = Field(description="Internal (pre-oxygenator) pressure, mmHg.")
    p_art: float = Field(description="Arterial (post-oxygenator, return line) pressure, mmHg.")
    transmembrane_pressure: float
    oxygenator_efficiency: float
    recirculation_fraction: float
    return_site: Literal["femoral", "axillary", "central"] = "femoral"
    venous_return_fraction: float = Field(default=0.0, description="V-AV: share of return flow sent to the right atrium (0 = plain VA).")
    oxygenator_count: int = Field(default=1, description="Oxygenators in the circuit (2 = parallel pair, flow split between them).")
    rated_flow_lpm: float = Field(default=7.0, description="Rated blood flow of one oxygenator, L/min.")
    flow_per_oxygenator_lpm: float = Field(default=0.0, description="Blood flow through each oxygenator, L/min.")
    exchange_kind: Literal["exchange", "splice", "cannula"] | None = Field(default=None, description="Off-pump circuit procedure in progress, if any.")
    surgical_vent: SurgicalVentStatus | None = Field(default=None, description="Surgical LV/LA/PA vent joined to the venous line, if placed.")
    circuit: ECMOCircuitMap | None = None


class ImpellaStatus(_Frozen):
    model: str
    p_level: int
    rpm: float
    flow_lpm: float
    flow_min_lpm: float = Field(description="Lowest instantaneous flow in the last beat, L/min.")
    flow_max_lpm: float = Field(description="Highest instantaneous flow in the last beat, L/min.")
    flow_recent_low_lpm: float = Field(default=0.0, description="Lowest displayed flow over the last 12 s, L/min.")
    flow_recent_high_lpm: float = Field(default=0.0, description="Highest displayed flow over the last 12 s, L/min.")
    position: str
    motor_current_ma: float
    motor_current_min_ma: float
    motor_current_max_ma: float
    placement_signal_systolic: float
    placement_signal_diastolic: float
    suction: bool
    purge_flow_ml_hr: float
    purge_pressure_mmhg: float
    purge_dextrose_percent: int


class IABPStatus(_Frozen):
    pumping: bool
    ratio: int
    trigger: str = Field(default="ecg", description="'ecg' or 'pressure'.")
    trigger_lost: bool = False
    augmentation_pct: int = 100
    gas_loss: bool = Field(default=False, description="Console detected helium loss and stopped pumping (latched until removal).")
    blood_in_gas_line: bool = Field(default=False, description="Blood tracking back up the shuttle-gas line: balloon membrane rupture.")
    position: str = Field(default="correct", description="Ground truth: 'correct', 'proximal' (arch) or 'distal' (visceral/renal segment).")
    depth_change_cm: float = Field(default=0.0, description="External depth marking vs the documented insertion depth, cm (+ = pulled back). Visible at the bedside.")
    left_radial_pulse: str = Field(default="normal", description="Bedside finding: 'normal' or 'diminished' (left subclavian obstruction).")
    retrograde_coronary_flow_risk: bool = Field(default=False, description="Ground truth for debriefing (early deflation); not shown on the console.")
    dicrotic_notch: float | None = None
    inflate_offset_ms: float
    deflate_offset_ms: float
    balloon_volume_ml: float
    nominal_volume_ml: float
    helium_volume_ml: float
    timing: str = Field(description="'correct', 'early_inflation', 'late_inflation', 'early_deflation', 'late_deflation' or combinations.")
    diastolic_augmentation: float | None
    assisted_systole: float | None
    unassisted_systole: float | None
    assisted_aortic_end_diastolic: float | None
    unassisted_aortic_end_diastolic: float | None


class HM3RampRow(_Frozen):
    rpm: float
    flow_lpm: float
    pulsatility_index: float
    power_w: float
    map_mmhg: float
    lvedd_cm: float = Field(description="Schematic LV end-diastolic diameter from LV volume (Teichholz).")
    aortic_valve_open_ms: float
    septum: str = Field(description="'midline', 'bowed into LV' or 'bowed into RV'.")
    suction: bool = False


class HM3Ramp(_Frozen):
    state: str = Field(description="'running', 'complete', 'stopped_suction' or 'aborted'.")
    step: int
    steps: int
    target_rpm: float | None = None
    rows: list[HM3RampRow] = Field(default_factory=list)
    interpretation: str | None = None


class HeartMate3Status(_Frozen):
    speed_set_rpm: float
    speed_rpm: float
    #: True pump flow (ground truth for the engine and for scenario triggers).
    flow_lpm: float
    #: The flow the controller displays, derived from motor power and speed. Equal to ``flow_lpm``
    #: with a clean rotor; higher than it when friction (rotor thrombosis, an obstructed outflow
    #: graft) is read as flow.
    estimated_flow_lpm: float | None = None
    pulsatility_index: float
    power_w: float
    suction_events: int
    artificial_pulse: bool
    low_speed_limit_rpm: float
    low_flow_alarm_lpm: float = 2.5
    pi_event: bool = False
    driveline_connected: bool = True
    power_source: str = "mains"
    battery_pct: float = 100.0
    ramp: HM3Ramp | None = None


class PercutaneousLVADStatus(_Frozen):
    """Percutaneous transseptal LA -> femoral artery centrifugal VAD (cannula LA_FA_Transseptal)."""

    inflow_position: Literal["la", "partial_ra", "ra"] = Field(description="Transseptal cannula tip: LA (correct), side holes in the RA, or whole tip back in the RA.")
    reposition_remaining_s: float | None = None
    arterial_cannula_fr: int
    transseptal_cannula_fr: int = 21
    distal_perfusion: bool
    limb_nirs: float = Field(description="Cannulated-leg NIRS (%).")
    infusate_rate_set_ml_h: float
    infusate_rate_ml_h: float
    infusate_pressure_mmhg: float
    infusate_bag_ml: float
    seal_at_risk: bool = Field(description="No infusate reaching the pump seal for > 30 s.")
    inflow_saturation: float | None = Field(default=None, description="Saturation of blood in the inflow line (0-1): dark when venous blood is drained.")
    ra_shunt_lpm: float = Field(default=0.0, description="Right-to-left shunt through the pump (RA blood to the femoral artery).")


class TemporaryVADStatus(_Frozen):
    """Temporary extracorporeal centrifugal VAD (RVAD: RA -> PA, LVAD: LA/LV -> aorta or femoral artery)."""

    config: Literal["RVAD", "LVAD"]
    cannula: str = Field(description="RVAD_Dual_Lumen, LA_to_aorta, LV_apex_to_aorta or LA_FA_Transseptal (generic names).")
    inflow_site: str = Field(description="'ra', 'la' or 'lv'.")
    speed_set_rpm: float
    speed_rpm: float
    flow_lpm: float
    flow_min_lpm: float
    flow_max_lpm: float
    inlet_pressure_mmhg: float = Field(description="Pump inlet pressure (negative = suction).")
    outlet_pressure_mmhg: float
    low_flow_alarm_lpm: float
    chatter: bool = Field(description="Inlet suction / line chatter in the last beat.")
    suction_events: int
    position: str = Field(description="'correct' or (RVAD) 'outlet_in_rv'.")
    powered: bool
    hand_crank: bool
    thrombus: float
    oxygenator: bool = Field(default=False, description="Membrane oxygenator in the circuit (oxy-RVAD, or the percutaneous LA-FA VAD).")
    sweep_lpm: float | None = None
    fio2: float | None = Field(default=None, description="Sweep gas FdO2 (0.21-1.0).")
    pre_membrane_pressure_mmhg: float | None = None
    post_membrane_pressure_mmhg: float | None = None
    transmembrane_pressure_mmhg: float | None = Field(default=None, description="Pre minus post membrane; > 50 = clotting.")
    oxygenator_exchange_remaining_s: float | None = None
    pre_oxygenator_saturation: float | None = None
    post_oxygenator_saturation: float | None = None
    outflow_site: str = Field(default="aorta", description="'pa' (RVAD), 'aorta' or 'femoral' (percutaneous LA-FA VAD).")
    percutaneous: PercutaneousLVADStatus | None = Field(default=None, description="Percutaneous transseptal LA-FA VAD details.")


class CRRTStatus(_Frozen):
    """Continuous renal replacement therapy console (pressures in mmHg, flows as prescribed)."""

    state: Literal["priming", "running", "paused", "clotted", "changing_filter", "stopped"]
    pause_reason: str | None = None
    state_remaining_s: float | None = Field(default=None, description="Seconds left of priming / filter change.")
    access: Literal["catheter", "ecmo"] = Field(description="Dialysis catheter, or in line with the ECMO circuit.")
    modality: Literal["CVVH", "CVVHD", "CVVHDF", "SCUF"]
    blood_flow_set_ml_min: int
    blood_flow_ml_min: int
    dialysate_ml_h: int
    replacement_ml_h: int
    replacement_site: Literal["pre", "post"]
    net_uf_ml_h: int
    anticoagulation: Literal["none", "systemic_heparin", "regional_citrate"]
    effluent_ml_h: int
    dose_ml_kg_h: float = Field(description="Effluent dose, mL/kg/h (target 20-25 delivered).")
    clearance_ml_min: float = Field(description="Small-solute clearance delivered now, mL/min.")
    filtration_fraction: float
    p_access: int
    p_return: int
    p_prefilter: int
    p_effluent: int
    tmp: int = Field(description="Transmembrane pressure, mmHg.")
    filter_drop: int = Field(description="Pressure drop along the filter (pre-filter minus return), mmHg.")
    clot: float = Field(description="Filter clot burden 0-1 (ground truth).")
    filter_hours: float
    net_removed_ml: float = Field(description="Prescribed net UF delivered since connection (real time), mL.")
    lines_reversed: bool = False
    air: bool = False


class RenalStatus(_Frozen):
    """Kidney surrogate and fluid balance. Urine output is what the bedside nurse reads off the urimeter."""

    urine_ml_h: int
    urine_ml_kg_h: float
    urine_total_ml: int
    intake_ml: int
    output_ml: int
    net_balance_ml: int = Field(description="Intake minus urine, CRRT net UF and losses since T+00:00 (time-compressed).")
    crrt_uf_total_ml: int
    maintenance_ml_h: int
    gfr_ml_min: float = Field(description="Ground truth (not shown to learners).")
    renal_perfusion_pressure: int = Field(description="MAP minus the higher of CVP and intra-abdominal pressure, mmHg.")
    intra_abdominal_pressure: float = Field(default=7.0, description="Bladder pressure, mmHg (ground truth; learners measure it).")
    injury: float = Field(description="Acute kidney injury 0-0.95 (ground truth).")
    diuretic_effect: float
    urine_appearance: str | None = Field(default=None, description="Unusual urine colour, e.g. after a dye-coloured drug.")
    time_scale: float = Field(description="Fluid balance and renal time course run this many times faster than real time.")
    weight_kg: float = 80.0


class WaveformChunk(_Frozen):
    """Samples recorded since the previous frame, at ``sample_rate_hz``."""

    sample_rate_hz: float
    ecg: list[float] = Field(description="Monitor ECG lead (TelemetryFrame.ecg_lead, default II), mV, from the same beat templates as the 12-lead.")
    abp: list[float]
    pap: list[float]
    cvp: list[float]
    lvp: list[float]
    impella_motor_current: list[float] | None = None
    impella_placement_signal: list[float] | None = None
    iabp_balloon_volume: list[float] | None = None
    iabp_balloon_pressure: list[float] | None = Field(default=None, description="Balloon shuttle-gas pressure, mmHg.")
    hm3_flow: list[float] | None = None
    hm3_power: list[float] | None = None
    impella_rp_motor_current: list[float] | None = None
    impella_rp_placement_signal: list[float] | None = None
    rvad_flow: list[float] | None = Field(default=None, description="Temporary RVAD flow, L/min.")
    temp_lvad_flow: list[float] | None = Field(default=None, description="Temporary LVAD flow, L/min.")
    lv_volume: list[float] = Field(default_factory=list, description="LV volume, mL (drives the echo view).")
    rv_volume: list[float] = Field(default_factory=list, description="RV volume, mL.")
    rv_pressure: list[float] = Field(default_factory=list, description="RV pressure, mmHg.")
    aortic_flow: list[float] = Field(default_factory=list, description="Native aortic valve flow, mL/s.")
    mitral_flow: list[float] = Field(default_factory=list, description="Mitral valve flow, mL/s.")
    ra_volume: list[float] = Field(default_factory=list, description="Right atrial volume, mL (echo).")
    la_volume: list[float] = Field(default_factory=list, description="Left atrial volume, mL (echo).")
    tricuspid_flow: list[float] = Field(default_factory=list, description="Tricuspid valve flow, mL/s (echo).")
    pulmonic_flow: list[float] = Field(default_factory=list, description="Pulmonic valve flow, mL/s (echo).")
    paw: list[float] = Field(default_factory=list, description="Ventilator airway pressure, cmH2O.")
    vent_flow: list[float] = Field(default_factory=list, description="Ventilator flow, L/min (+ inspiratory).")
    vent_volume: list[float] = Field(default_factory=list, description="Ventilator volume above end-expiration, mL.")
    la_pressure: list[float] = Field(default_factory=list, description="Left atrial pressure, mmHg (Doppler: MR jet by Bernoulli).")
    aortic_root_pressure: list[float] = Field(default_factory=list, description="Aortic root pressure, mmHg (Doppler: AR jet).")
    mitral_regurgitant_flow: list[float] = Field(default_factory=list, description="Mitral regurgitant flow LV -> LA, mL/s.")
    pulmonary_vein_flow: list[float] = Field(default_factory=list, description="Pulmonary venous inflow to the LA, mL/s (may reverse).")
    systemic_vein_flow: list[float] = Field(default_factory=list, description="Caval / hepatic venous inflow to the RA, mL/s (may reverse).")
    vsd_flow: list[float] = Field(default_factory=list, description="Ventricular septal defect shunt LV -> RV, mL/s (negative = right-to-left).")
    lv_device_flow: list[float] = Field(default_factory=list, description="Flow drawn from the LV by devices (microaxial pump, LVAD), mL/s.")


class Vitals(_Frozen):
    """Bedside monitor numerics (rounded for display)."""

    heart_rate: int
    systolic_bp: int
    diastolic_bp: int
    mean_arterial_pressure: int
    pa_systolic: int
    pa_diastolic: int
    pa_mean: int
    cvp: int
    pcwp: int
    spo2: int = Field(description="Right radial SpO2, %.")
    spo2_lower_body: int = Field(description="Lower-body SpO2, %.")
    svo2: int = Field(description="Mixed venous saturation, %.")
    cardiac_output_lpm: float = Field(description="Total systemic flow (native + devices), L/min.")
    cardiac_index: float = Field(default=0.0, description="Total systemic flow / BSA, L/min/m2.")
    svr: int = Field(default=0, description="80*(MAP-CVP)/total systemic flow, dyn*s*cm-5.")
    native_cardiac_output_lpm: float = Field(default=0.0, description="Aortic-valve output only, L/min.")
    lvef_percent: int
    rhythm: Literal["sinus", "afib_rvr", "vtach", "complete_heart_block", "junctional"] = "sinus"
    paced: bool = Field(default=False, description="The last ventricular beat was paced.")


class HemodynamicProfile(_Frozen):
    """Derived cardiac output / resistance profile, recomputed every beat (app.engine.hemodynamic_profile).
    On mechanical support CI and SVR use the TOTAL systemic flow (native + devices)."""

    bsa_m2: float
    total_flow_lpm: float = Field(description="Total systemic flow: native aortic-valve output + all device flow, L/min.")
    cardiac_index: float = Field(description="Total systemic flow / BSA, L/min/m2.")
    native_co_lpm: float = Field(description="Aortic-valve (native) output, L/min.")
    native_ci: float
    device_flow_lpm: float = Field(description="Microaxial pump + LVAD + VA-ECMO arterial return, L/min.")
    flow_sources: dict[str, float] = Field(description="native, impella, lvad, va_ecmo (L/min).")
    pulmonary_flow_lpm: float = Field(description="RV output + right-sided pump flow into the PA (what thermodilution measures).")
    rv_device_flow_lpm: float
    stroke_volume_ml: float = Field(description="Total systemic flow per beat (mL).")
    stroke_volume_index: float
    native_stroke_volume_ml: float
    svr: int = Field(description="80*(MAP-CVP)/total systemic flow, dyn*s*cm-5.")
    svri: int
    pvr: int = Field(description="80*(mPAP-PCWP)/pulmonary flow, dyn*s*cm-5.")
    pvr_wood: float
    pvri: int
    tpg: float = Field(description="Transpulmonary gradient mPAP - PCWP, mmHg.")
    cpo_w: float = Field(description="Cardiac power output MAP*CO/451, W.")
    papi: float = Field(description="PA pulsatility index (PAs-PAd)/CVP.")
    rap_pcwp: float = Field(description="CVP/PCWP ratio (> 0.63-0.86 suggests RV failure).")
    flow_basis: Literal["native", "native_plus_devices"]
    thermodilution: Literal["reliable", "caution", "unreliable"] = Field(description="Validity of a PA-catheter thermodilution CO now.")
    thermodilution_note: str | None = None


class PacemakerStatus(_Frozen):
    """Temporary pacemaker console (what the pulse generator shows; capture is read off the ECG)."""

    lead_type: Literal["epicardial", "transvenous"]
    atrial_wires: bool
    mode: Literal["AAI", "VVI", "DDD", "AOO", "VOO", "DOO"]
    pacing_on: bool
    emergency: bool = False
    rate: int
    a_output_ma: float
    v_output_ma: float
    a_sensitivity_mv: float
    v_sensitivity_mv: float
    av_delay_ms: int
    upper_rate: int
    battery_pct: int
    placement_remaining_s: int = Field(default=0, description="Transvenous wire still being floated.")
    a_pace: bool = False
    v_pace: bool = False
    a_sense: bool = False
    v_sense: bool = False
    v_paced_percent: int = 0
    last_test: str | None = None


class Ventilator(_Frozen):
    """Ventilator settings and the measured / derived respiratory mechanics of the steady breath."""

    fio2: float
    peep: float
    compliance_ml_cmh2o: float = Field(default=50.0, description="Patient respiratory-system compliance (model input).")
    plateau_pressure: float | None = Field(default=None, description="End-inspiratory alveolar (plateau) pressure, cmH2O.")
    mode: Literal["VC", "PC"] = "VC"
    set_rate: int = 16
    measured_rate: int = 16
    set_tidal_volume_ml: int = 420
    inspiratory_pressure: float = 15.0
    ti_s: float = 1.0
    ie_ratio: str = "1:2.8"
    ett_id_mm: float = 7.5
    atc_percent: int = 0
    airway_resistance: float | None = Field(default=None, description="Patient airway resistance below the tube (model input), cmH2O/L/s.")
    peak_pressure: float | None = None
    mean_pressure: float | None = None
    total_peep: float | None = None
    auto_peep: float | None = None
    exhaled_tidal_volume_ml: int | None = None
    minute_ventilation_lpm: float | None = None
    peak_flow_lpm: int | None = None
    static_compliance: float | None = Field(default=None, description="Vte / (Pplat - total PEEP), mL/cmH2O.")
    dynamic_compliance: float | None = Field(default=None, description="Vte / (Ppeak - total PEEP), mL/cmH2O.")
    resistance: float | None = Field(default=None, description="(Ppeak - Pplat) / inspiratory flow incl. tube, cmH2O/L/s (VC).")
    driving_pressure: float | None = None
    peak_tracheal_pressure: float | None = Field(default=None, description="Calculated tracheal pressure (airway minus tube drop), cmH2O.")
    disconnected: bool = False
    ett_obstruction: float = 0.0
    intubated: bool = Field(default=True, description="False: breathing spontaneously (supplemental O2 at fio2), no ventilator.")
    bronchodilator_remaining_s: int = Field(default=0, description="Seconds left of the last inline bronchodilator dose's effect window.")


class BloodGas(_Frozen):
    """Point-of-care arterial blood gas. On femoral VA-ECMO the sampling site matters."""

    site: Literal["right_radial", "left_radial", "femoral"]
    sim_time_s: float
    ph: float
    paco2: float
    pao2: float
    sao2: float
    hco3: float
    base_excess: float
    lactate: float


class LabsLive(_Frozen):
    """Lab-engine ground truth, every tick. The learner UI shows only ordered results
    (``resulted_count`` tells it when to fetch /api/rooms/{id}/labs); the debrief and the
    instructor use the live values."""

    resulted_count: int
    pending_count: int
    do2i: float = Field(description="Indexed O2 delivery, mL/min/m2 (critical < 280)")
    vo2i: float
    o2er: float = Field(description="O2 extraction ratio, % (critical > 50)")
    q_total: float
    hgb: float
    pfhb: float = Field(description="Plasma-free haemoglobin, mg/dL")
    platelets: float
    anti_xa: float
    act: float
    potassium: float
    creatinine: float
    lactate: float


class LabReportOut(_Frozen):
    id: int
    panel: str
    label: str
    ordered_at_s: float
    result_at_s: float
    stat: bool
    status: Literal["pending", "resulted"]
    values: dict[str, Any] | None = Field(default=None, description="Sampled at the draw; withheld until resulted.")


class CXRDevice(_Frozen):
    kind: str = Field(description="Renderer key, e.g. ett, impella_cp, ecmo_drainage_fem, iabp, lvad.")
    label: str
    tip: str
    ok: bool = Field(description="False when the film shows a malposition.")
    offset_cm: float | None = None
    position: str | None = None


class CXRFindings(_Frozen):
    """What a portable AP chest film shows (drawn by the browser)."""

    ctr: float = Field(description="Cardiothoracic ratio.")
    silhouette: Literal["normal", "enlarged", "globular"]
    oedema: float = Field(description="0 none, 1 venous diversion / interstitial, 2 interstitial, 3 alveolar.")
    ards: float = Field(description="0-1 diffuse bilateral airspace opacity.")
    effusion_right: float
    effusion_left: float
    inflation: float = Field(description="Relative lung volume (PEEP).")
    sex: Literal["M", "F"] = "M"
    devices: list[CXRDevice]
    impression: list[str]


class EchoWindow(_Frozen):
    quality: float = Field(ge=0.0, le=1.0, description="0 = no image, 1 = textbook window.")
    grade: Literal["good", "limited", "poor"]
    reasons: list[str] = Field(default_factory=list)


class TTEContext(_Frozen):
    """What a transthoracic echo meets at the bedside now (drawn by the browser from the live waveforms)."""

    sex: Literal["M", "F"] = "M"
    weight_kg: float
    bmi: float
    intubated: bool
    peep: float
    sternotomy: bool
    thoracotomy: bool
    chest_tubes: list[str]
    parasternal: EchoWindow
    apical: EchoWindow
    subcostal: EchoWindow
    pericardial_cm: float = Field(description="Largest depth of the pericardial collection, cm (0 = none).")
    pericardial_clot: bool = Field(description="Post-operative collection: echogenic clot rather than free fluid.")
    effusion_left: float
    effusion_right: float


class CXRStudy(_Frozen):
    id: int
    ordered_at_s: float
    result_at_s: float
    resulted: bool
    findings: CXRFindings | None = Field(default=None, description="Present once resulted.")


class ECGComponent(_Frozen):
    """One wave of a beat template as a cardiac dipole: an asymmetric Gaussian in time (or an ST plateau)
    pointing along vector v = (x left, y inferior, z anterior), in mV. Each lead sees its projection."""

    t: float = Field(description="Centre (s). Measured from the depolarisation, or from the QT end when anchor == 'qt'.")
    w1: float = Field(description="Rise width (s); plateau: edge softness.")
    w2: float = Field(description="Fall width (s).")
    v: tuple[float, float, float]
    anchor: Literal["onset", "qt"] = "onset"
    t1: float | None = Field(default=None, description="Plateau end (s), from the QT end; set only for ST plateaus.")
    qrs: bool = Field(default=False, description="Part of the QRS (scaled by electrical alternans).")


class ECGTemplate(_Frozen):
    comps: list[ECGComponent]
    qrs_s: float = 0.0
    qt_k: float = Field(default=0.40, description="QT = qt_k * sqrt(RR) + qt_extra_s.")
    qt_extra_s: float = 0.0


class ECGBeat(_Frozen):
    t: float = Field(description="Seconds from the start of the 10 s acquisition (may be slightly negative).")
    ch: Literal["A", "V"]
    kind: str = Field(description="A: native | paced | retro. V: native | paced | vt.")
    rr: float = Field(default=0.8, description="Preceding RR interval (V beats), for the QT.")
    alt: bool = Field(default=False, description="Alternate beat with a smaller QRS (electrical alternans).")


class ECGArtifact(_Frozen):
    kind: Literal["lvad_emi", "crrt_pump", "muscle", "wander"]
    amp_mv: float
    freq_hz: float
    label: str


class ECGLeadMeasure(_Frozen):
    lead: str
    st_mv: float = Field(description="ST deviation 20 ms after the J point (native beat).")
    qrs_pp_mv: float = Field(description="QRS peak-to-peak amplitude.")
    q_wave: bool


class ECGMeasurements(_Frozen):
    vent_rate: int
    atrial_rate: int | None
    pr_ms: int | None
    qrs_ms: int
    qt_ms: int
    qtc_ms: int
    p_axis: int | None
    qrs_axis: int
    t_axis: int


class ECGTracing(_Frozen):
    """Everything the browser needs to draw the 12-lead: beat templates as dipoles plus the beat timeline."""

    duration_s: float = 10.0
    templates: dict[str, ECGTemplate] = Field(description="Keys 'A:native', 'V:paced', ... matching beat ch:kind.")
    beats: list[ECGBeat]
    spikes: list[tuple[float, str]] = Field(default_factory=list, description="(t, chamber) of delivered pacing stimuli.")
    spike_mv: float = Field(default=1.2, description="Pacing artifact height (large for unipolar epicardial wires).")
    af_mv: float = Field(default=0.0, description="Fibrillatory wave amplitude (atrial fibrillation).")
    alternans: float = Field(default=0.0, description="Fractional QRS drop on alternate beats.")
    artifacts: list[ECGArtifact] = Field(default_factory=list)
    seed: int = 1


class ECGStudy(_Frozen):
    id: int
    ordered_at_s: float
    result_at_s: float
    resulted: bool
    acquired_at_s: float | None = None
    tracing: ECGTracing | None = Field(default=None, description="Present once resulted.")
    measurements: ECGMeasurements | None = None
    leads: list[ECGLeadMeasure] = Field(default_factory=list)
    rhythm: str | None = None
    impression: list[str] = Field(default_factory=list)


class PVLoop(_Frozen):
    """One ventricle's pressure-volume loop for a single beat, with its Suga/Sagawa quantities."""

    chamber: Literal["lv", "rv"]
    points: list[list[float]] = Field(description="[volume mL, pressure mmHg] from end-diastole (QRS) round the loop.")
    edv: float
    edp: float
    esv: float
    esp: float
    stroke_volume: float = Field(description="Loop width (EDV - ESV): everything leaving the chamber, valve + pump.")
    ejection_fraction: float
    ees: float = Field(description="End-systolic elastance (ESPVR slope), mmHg/mL.")
    v0: float = Field(description="ESPVR volume intercept, mL.")
    p_ext: float = Field(description="Pericardial + intrathoracic pressure added to ESPVR/EDPVR, mmHg.")
    edpvr_a: float
    edpvr_b: float
    ea: float | None = Field(default=None, description="Effective arterial elastance ESP / SV, mmHg/mL.")
    coupling: float | None = Field(default=None, description="Ea / Ees (ventriculo-arterial coupling; normal about 0.6-1.0).")
    stroke_work_mmhg_ml: int
    stroke_work_j: float
    potential_energy_mmhg_ml: int
    pva_mmhg_ml: int = Field(description="Pressure-volume area = SW + PE (myocardial O2 demand).")
    efficiency: float | None = None
    peak_pressure: float
    valve_opened: bool = Field(description="Aortic (pulmonic) valve opened this beat.")
    i_valve_open: int | None = None
    i_end_systole: int | None = None
    i_valve_close: int | None = None
    i_inflow_open: int | None = None


class PVReference(_Frozen):
    label: str
    lv: PVLoop | None = None
    rv: PVLoop | None = None
    at_s: float | None = None


class PVLoopSet(_Frozen):
    """Sent on the frame after each closed beat (not every tick)."""

    seq: int
    lv: PVLoop
    rv: PVLoop | None = None
    case_start: PVReference | None = None
    normal: PVReference | None = None


class PVMetrics(_Frozen):
    """Latest beat's PV-loop numbers, on every frame (debrief trends, AI team)."""

    lv_edv: float | None = None
    lv_edp: float | None = None
    lv_esv: float | None = None
    lv_esp: float | None = None
    lv_sv: float | None = None
    lv_ees: float | None = None
    lv_ea: float | None = None
    lv_coupling: float | None = None
    lv_sw_j: float | None = None
    lv_pva: float | None = None
    lv_efficiency: float | None = None
    lv_valve_opened: bool | None = None
    rv_edv: float | None = None
    rv_edp: float | None = None
    rv_esv: float | None = None
    rv_esp: float | None = None
    rv_sv: float | None = None
    rv_ees: float | None = None
    rv_ea: float | None = None
    rv_coupling: float | None = None
    rv_sw_j: float | None = None


class TelemetryFrame(_Frozen):
    sim_time_s: float
    beat_index: int
    vitals: Vitals | None
    hemodynamics: Hemodynamics | None
    oxygenation: Oxygenation
    ecmo: ECMOStatus | None = None
    impella: ImpellaStatus | None = None
    iabp: IABPStatus | None = None
    heartmate3: HeartMate3Status | None = None
    impella_rp: ImpellaStatus | None = None
    rvad: TemporaryVADStatus | None = None
    temp_lvad: TemporaryVADStatus | None = None
    ventilator: Ventilator | None = None
    infusions: dict[str, float] = Field(default_factory=dict, description="Running infusions in each drug's unit (see SetInfusion).")
    alarms: list[Alarm]
    waveforms: WaveformChunk
    labs: LabsLive | None = None
    profile: HemodynamicProfile | None = Field(default=None, description="Derived CO / CI / SVR / PVR / CPO profile.")
    crrt: CRRTStatus | None = None
    renal: RenalStatus | None = None
    pacemaker: PacemakerStatus | None = None
    cxr_resulted: int = 0
    cxr_pending: int = 0
    ecg_lead: str = "II"
    ecg_resulted: int = 0
    ecg_pending: int = 0
    pv: PVMetrics | None = Field(default=None, description="Latest beat's pressure-volume loop numbers.")
    pv_loop: PVLoopSet | None = Field(default=None, description="Present only on the frame after a beat closes.")


# ----------------------------------------------------------------- WebSocket messages
class SimTick(_Frozen):
    """Server -> client, broadcast at 30 Hz on /ws/room/{room_id} and Redis."""

    type: Literal["tick"] = "tick"
    room_id: str
    tick: int
    frame: TelemetryFrame


class RoomWelcome(_Frozen):
    type: Literal["welcome"] = "welcome"
    room_id: str
    scenario_id: str
    scenario_title: str
    tick_hz: float
    tick: int
    timeline: list[TimelineEntry] = Field(default_factory=list, description="Recent closed-loop timeline for late joiners.")
    paused: bool = False
    cast: CareTeamCast | None = Field(default=None, description="Names, genders and voices of the AI-voiced team in this case.")


class RoomState(_Frozen):
    """Broadcast when the case is paused or resumed."""

    type: Literal["room_state"] = "room_state"
    paused: bool


class CommandAck(_Frozen):
    type: Literal["ack"] = "ack"
    request_id: str | None
    command_type: str
    applied_at_tick: int
    result: BloodGas | LabReportOut | PacemakerStatus | None = Field(
        default=None, description="draw_abg: the sampled blood gas; order_lab_panel: the lab report (values once resulted); pacemaker_action: the box with the test result.")


class CommandError(_Frozen):
    type: Literal["error"] = "error"
    request_id: str | None
    detail: str
