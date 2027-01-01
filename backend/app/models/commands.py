"""Pydantic v2 schemas for state mutations (bedside actions and instructor events).

Step 2 will receive these over the WebSocket and pass them to
``MCSSimulation.apply_command``. Role-based permission checks happen before that.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Cmd(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SetECMO(_Cmd):
    type: Literal["set_ecmo"] = "set_ecmo"
    rpm: float | None = Field(default=None, ge=0, le=5000)
    sweep_lpm: float | None = Field(default=None, ge=0, le=15)
    fio2: float | None = Field(default=None, ge=0.21, le=1.0)
    clamped: bool | None = None
    venous_return_fraction: float | None = Field(
        default=None, ge=0, le=0.6, description="VA only. >0 converts to V-AV (jugular return limb to the right atrium)."
    )


class InitiateECMO(_Cmd):
    """Escalation: cannulate and go on ECMO (cath lab / bedside ECPR team). Default cannulae for the mode and
    return site; flow comes up over the first seconds. VA femoral = femoral venous drainage + femoral arterial
    return with a distal perfusion catheter; central = surgical (open chest)."""

    type: Literal["initiate_ecmo"] = "initiate_ecmo"
    mode: Literal["VA", "VV"] = "VA"
    rpm: float = Field(default=3400, ge=1000, le=5000)
    return_site: Literal["femoral", "axillary", "central"] = "femoral"
    sweep_lpm: float = Field(default=3.0, ge=0, le=15)
    fio2: float = Field(default=1.0, ge=0.21, le=1.0)
    distal_perfusion: bool = Field(
        default=True,
        description="Femoral VA only: place an antegrade distal perfusion cannula in the cannulated leg with the "
                    "arterial cannula. False cannulates without one, and the limb is then watched on NIRS.",
    )


class AdjustCannula(_Cmd):
    """Bedside cannula manipulation under echo / fluoroscopy guidance (perfusionist with the physician)."""

    type: Literal["adjust_cannula"] = "adjust_cannula"
    cannula: Literal["venous", "return", "dpc"]
    action: Literal["advance_2cm", "pullback_2cm", "flush_dpc"]

    @model_validator(mode="after")
    def _consistent(self) -> "AdjustCannula":
        if (self.cannula == "dpc") != (self.action == "flush_dpc"):
            raise ValueError("flush_dpc goes with the dpc; advance/pull back go with the venous or return cannula")
        return self


class ChangeCannula(_Cmd):
    """Change the ECMO cannula configuration during a case (physician with perfusion, under imaging).

    exchange: a drainage, return or dual-lumen cannula for another size and/or site. Same site goes over a wire with
    the lines clamped (~90 s off pump); a new site is placed with the pump running, then the circuit is switched over
    (~40 s off pump; ascending aorta ~60 s after a sternotomy). On VV the return site sets the configuration (right IJ =
    femoral-jugular, left femoral vein = femoro-femoral); dual_lumen converts to / resizes a right IJ dual-lumen cannula.
    add / remove: a second drainage cannula joined with a Y (~30 s off pump), or the distal perfusion cannula.
    cancel: stop a procedure that has not reached the switch-over yet."""

    type: Literal["change_cannula"] = "change_cannula"
    action: Literal["exchange", "add", "remove", "cancel"]
    cannula: Literal["drainage", "return", "second_drainage", "dual_lumen", "dpc"] = "drainage"
    site: Literal["r_fem_vein", "l_fem_vein", "rij", "ra", "l_fem_art", "r_fem_art", "r_axillary", "aorta"] | None = Field(
        default=None, description="New site; omit to keep the current one (exchange over a wire)."
    )
    size_fr: float | None = Field(default=None, ge=6, le=32, description="New size in French; omit to keep the current size.")
    with_dpc: bool = Field(default=True, description="New femoral arterial site: place a distal perfusion cannula with it.")


class EcmoCircuitAction(_Cmd):
    """Circuit procedures: emergency oxygenator exchange (~45 s off pump), de-air after an air lock, splice a second
    oxygenator in parallel (~30 s off pump; each then carries half the flow) or take the parallel one out, or trace the
    sweep gas path (wall gas, blender, flowmeter, line, oxygenator inlet and exhaust) and fix what is correctable."""

    type: Literal["ecmo_circuit_action"] = "ecmo_circuit_action"
    action: Literal["exchange_oxygenator", "deair_circuit", "add_parallel_oxygenator", "remove_parallel_oxygenator", "check_gas_supply"]


class SetImpella(_Cmd):
    type: Literal["set_impella"] = "set_impella"
    device: Literal["impella", "impella_rp"] = Field(default="impella", description="Left-sided microaxial pump (CP/5.5) or the right-sided microaxial pump.")
    p_level: int | None = Field(default=None, ge=0, le=9)
    position: Literal["correct", "inlet_against_wall", "too_deep", "in_aorta", "outlet_in_rv"] | None = Field(
        default=None, description="outlet_in_rv applies to the right-sided microaxial pump only (outlet fallen back into the RV)."
    )
    inlet_proximity: float | None = Field(
        default=None, ge=0, le=1,
        description="How close the inlet sits to the chamber wall / subvalvular apparatus: 0 = free in the cavity, 1 = abutting it.",
    )


class SetImpellaPurge(_Cmd):
    """Purge cassette management (ICU nurse / APP), plus instructor faults."""

    type: Literal["set_impella_purge"] = "set_impella_purge"
    device: Literal["impella", "impella_rp"] = "impella"
    action: Literal["flush", "replace_cassette"] | None = Field(
        default=None, description="flush clears a partial occlusion; a fully blocked purge needs replace_cassette."
    )
    dextrose_percent: Literal[5, 10, 20] | None = Field(default=None, description="Purge solution concentration.")
    purge_resistance: float | None = Field(default=None, gt=0, description="Instructor fault: 1 = normal; >1 occlusion/kink.")
    purge_leak: bool | None = None


class InsertImpella(_Cmd):
    """Escalation: place a microaxial pump (e.g. as an LV vent on VA-ECMO)."""

    type: Literal["insert_impella"] = "insert_impella"
    model: Literal["CP", "5.5", "RP"] = Field(default="CP", description="RP = right-sided pump (RA -> PA) for RV failure.")
    p_level: int = Field(default=2, ge=0, le=9)


class SetTemporaryVAD(_Cmd):
    """Temporary centrifugal VAD console (perfusionist / attending)."""

    type: Literal["set_temporary_vad"] = "set_temporary_vad"
    vad: Literal["rvad", "lvad"]
    speed_rpm: float | None = Field(default=None, ge=0, le=7500, description="Surgical / dual-lumen pumps 0-5500; percutaneous LA-FA VAD 3000-7500 (0 = off).")
    low_flow_alarm_lpm: float | None = Field(default=None, ge=0, le=8)
    hand_crank: bool | None = Field(default=None, description="Drive the pump by the manual crank (power failure).")
    restore_power: bool | None = None
    reposition: bool | None = Field(default=None, description="RVAD: pull/advance the dual-lumen cannula so the outflow sits in the PA again. LA-FA VAD: readvance the transseptal cannula into the LA under TEE / fluoro (~90 s).")
    oxygenator: bool | None = Field(default=None, description="RVAD or LA-FA VAD: splice a membrane oxygenator into the circuit or take it out.")
    sweep_lpm: float | None = Field(default=None, ge=0, le=10, description="Circuit oxygenator sweep gas flow.")
    fio2: float | None = Field(default=None, ge=0.21, le=1.0, description="Circuit oxygenator sweep gas FdO2.")
    exchange_oxygenator: bool | None = Field(default=None, description="Change the circuit oxygenator (pump off ~45 s).")
    distal_perfusion: bool | None = Field(default=None, description="LA-FA VAD: place a distal perfusion catheter into the cannulated leg.")
    infusate_rate_ml_h: float | None = Field(default=None, ge=0, le=30, description="LA-FA VAD pump infusate (heparinised saline) rate.")
    infusate_action: Literal["clear_line", "change_bag"] | None = Field(default=None, description="LA-FA VAD: clear an occluded infusate line or hang a new bag / reconnect.")


class InsertTemporaryVAD(_Cmd):
    """Escalation: start a temporary centrifugal RVAD (dual-lumen RA -> PA) or LVAD (LA / LV apex -> aorta)."""

    type: Literal["insert_temporary_vad"] = "insert_temporary_vad"
    config: Literal["RVAD", "LVAD"]
    speed_rpm: float = Field(default=3000.0, ge=0, le=7500)
    inflow_site: Literal["ra", "la", "lv"] | None = None
    cannula: Literal["surgical", "LA_FA_Transseptal"] | None = Field(default=None, description="LVAD: LA_FA_Transseptal = percutaneous transseptal LA -> femoral artery pump (cath lab).")
    arterial_fr: Literal[15, 17] = 17


VentSite = Literal["lv_apex", "rspv_lv", "la", "pa"]


class InsertLVVent(_Cmd):
    """Surgical vent on VA-ECMO (cardiac surgery): a cannula in the LV apex, the LV via the right superior
    pulmonary vein, the left atrium or the main PA, Y-connected into the ECMO venous line. ~30 s to place on
    central ECMO (open chest), ~90 s on peripheral ECMO (mini-thoracotomy / sternotomy)."""

    type: Literal["insert_lv_vent"] = "insert_lv_vent"
    site: VentSite = "lv_apex"
    size_fr: float = Field(default=20, ge=12, le=28)
    open_pct: float = Field(default=50, ge=0, le=100, description="Adjustable vent clamp opening, %.")


class SetLVVent(_Cmd):
    """Titrate the surgical vent (adjustable clamp on the vent line) or deal with a problem."""

    type: Literal["set_lv_vent"] = "set_lv_vent"
    open_pct: float | None = Field(default=None, ge=0, le=100, description="Vent clamp opening, % (0 = clamped).")
    action: Literal["flush", "revise"] | None = Field(
        default=None, description="flush = clear early clot from the vent line; revise = surgical revision of an occluded line (~60 s, vent clamped).")


class StartCRRT(_Cmd):
    """Start continuous renal replacement therapy (physician order; the bedside RN runs the machine).
    access ``catheter`` = dialysis catheter; ``ecmo`` = in line with the ECMO circuit."""

    type: Literal["start_crrt"] = "start_crrt"
    access: Literal["catheter", "ecmo"] = "catheter"
    modality: Literal["CVVH", "CVVHD", "CVVHDF", "SCUF"] = "CVVHDF"
    blood_flow_ml_min: float = Field(default=150, ge=50, le=400)
    dialysate_ml_h: float = Field(default=1000, ge=0, le=6000)
    replacement_ml_h: float = Field(default=1000, ge=0, le=6000)
    replacement_site: Literal["pre", "post"] = "pre"
    net_uf_ml_h: float = Field(default=0, ge=0, le=1000, description="Net fluid removal, mL/h.")
    anticoagulation: Literal["none", "systemic_heparin", "regional_citrate"] = "systemic_heparin"


class SetCRRT(_Cmd):
    """Change the CRRT prescription. Only the fields given change."""

    type: Literal["set_crrt"] = "set_crrt"
    modality: Literal["CVVH", "CVVHD", "CVVHDF", "SCUF"] | None = None
    blood_flow_ml_min: float | None = Field(default=None, ge=50, le=400)
    dialysate_ml_h: float | None = Field(default=None, ge=0, le=6000)
    replacement_ml_h: float | None = Field(default=None, ge=0, le=6000)
    replacement_site: Literal["pre", "post"] | None = None
    net_uf_ml_h: float | None = Field(default=None, ge=0, le=1000)
    anticoagulation: Literal["none", "systemic_heparin", "regional_citrate"] | None = None


class CRRTAction(_Cmd):
    """CRRT bedside actions. stop_return_blood / stop_no_return disconnect the circuit."""

    type: Literal["crrt_action"] = "crrt_action"
    action: Literal["pause", "resume", "change_filter", "clear_air", "reverse_lines", "reposition_catheter", "stop_return_blood", "stop_no_return"]


class AdministerDiuretic(_Cmd):
    """IV loop diuretic bolus (furosemide; bumetanide 1 mg ~ furosemide 40 mg)."""

    type: Literal["administer_diuretic"] = "administer_diuretic"
    drug: Literal["furosemide", "bumetanide"] = "furosemide"
    dose_mg: float = Field(gt=0, le=250)


class AdministerDrugDose(_Cmd):
    """A drug given as a dose over minutes rather than as a titrated drip.

    Methylene blue: 1-2 mg/kg over 20-30 min (``dose`` in mg/kg).
    Hydroxocobalamin: 5 g over 15 min (``dose`` in g).
    """

    type: Literal["administer_drug_dose"] = "administer_drug_dose"
    drug: Literal["methylene_blue", "hydroxocobalamin"]
    dose: float | None = Field(default=None, gt=0, le=10, description="mg/kg (methylene blue) or g (hydroxocobalamin); default is the usual dose.")


class SetIABP(_Cmd):
    """Console timing offsets are relative to the ideal landmarks (dicrotic notch for inflation,
    just before the systolic upstroke for deflation); negative = earlier. The console range is
    +/-100 ms; the wider schema range lets instructors script gross errors."""

    type: Literal["set_iabp"] = "set_iabp"
    pumping: bool | None = None
    ratio: Literal[1, 2, 3] | None = None
    inflate_offset_ms: float | None = Field(default=None, ge=-250, le=250)
    deflate_offset_ms: float | None = Field(default=None, ge=-400, le=250)
    trigger: Literal["ecg", "pressure"] | None = None
    augmentation_pct: int | None = Field(default=None, ge=10, le=100, description="Augmentation (balloon fill) volume, %.")
    balloon_volume_ml: Literal[30, 40, 50] | None = Field(
        default=None,
        description="Exchange the balloon for one of this displacement volume (a procedural act: the console cannot "
                    "resize a balloon). Use when the balloon is too small or too large for the patient's aorta.")
    position: Literal["correct", "proximal", "distal"] | None = Field(
        default=None,
        description="Where the catheter sits. 'correct' repositions it (a procedural act: the console cannot move a "
                    "balloon); 'proximal' (arch) and 'distal' (visceral segment) are for instructors scripting migration.")


class InsertIABP(_Cmd):
    """Place an intra-aortic balloon (e.g. LV unloading or afterload reduction during a drill)."""

    type: Literal["insert_iabp"] = "insert_iabp"
    balloon_volume_ml: Literal[30, 40, 50] = 40
    ratio: Literal[1, 2, 3] = 1


ChestTubeSite = Literal["mediastinal", "pericardial", "left_pleural", "right_pleural"]


class ChestTube(_Cmd):
    """Place or remove a chest drain. Post-cardiotomy drains (mediastinal / pericardial, pleural after
    a mammary harvest) are tunnelled from below the xiphoid; a bedside thoracostomy goes in laterally."""

    type: Literal["chest_tube"] = "chest_tube"
    site: ChestTubeSite
    action: Literal["insert", "remove"] = "insert"
    route: Literal["subxiphoid", "lateral"] | None = Field(
        default=None, description="Default: subxiphoid for mediastinal / pericardial, lateral (5th space, mid-axillary) for a pleural drain.")


class SetHeartMate3(_Cmd):
    type: Literal["set_heartmate3"] = "set_heartmate3"
    speed_rpm: float | None = Field(default=None, ge=3000, le=9000)
    low_speed_limit_rpm: float | None = Field(default=None, ge=3000, le=9000)
    artificial_pulse: bool | None = None
    low_flow_alarm_lpm: float | None = Field(default=None, ge=1.0, le=4.0, description="Low-flow hazard threshold, L/min.")
    speed_ramp: Literal["start", "abort"] | None = Field(default=None, description="Run (or abort) an echo-guided speed ramp study.")
    reconnect_driveline: bool | None = None
    power_source: Literal["batteries", "mains"] | None = None


PacingMode = Literal["AAI", "VVI", "DDD", "AOO", "VOO", "DOO"]


class ConnectPacemaker(_Cmd):
    """Connect a temporary pulse generator: to the epicardial wires left at surgery (immediate), or
    float a transvenous RV wire (about 90 s before it can capture)."""

    type: Literal["connect_pacemaker"] = "connect_pacemaker"
    lead_type: Literal["epicardial", "transvenous"] = "epicardial"
    atrial_wires: bool | None = Field(default=None, description="Epicardial only: atrial wires present (default yes).")
    mode: PacingMode | None = None
    rate: float = Field(default=80, ge=30, le=180)
    a_output_ma: float = Field(default=10, ge=0.1, le=20)
    v_output_ma: float = Field(default=10, ge=0.1, le=25)
    pacing_on: bool = True


class SetPacemaker(_Cmd):
    """Temporary pacemaker programming (RN at the bedside on the physician's order). Only the fields given change."""

    type: Literal["set_pacemaker"] = "set_pacemaker"
    mode: PacingMode | None = None
    rate: float | None = Field(default=None, ge=30, le=180, description="Lower rate, ppm.")
    a_output_ma: float | None = Field(default=None, ge=0.1, le=20)
    v_output_ma: float | None = Field(default=None, ge=0.1, le=25)
    a_sensitivity_mv: float | None = Field(default=None, ge=0.4, le=10, description="Lower number = more sensitive.")
    v_sensitivity_mv: float | None = Field(default=None, ge=0.8, le=20, description="Lower number = more sensitive.")
    av_delay_ms: float | None = Field(default=None, ge=20, le=300)
    upper_rate: float | None = Field(default=None, ge=80, le=180)
    pacing_on: bool | None = Field(default=None, description="false = pause pacing (standby).")


class PacemakerAction(_Cmd):
    """Bedside pacing procedures."""

    type: Literal["pacemaker_action"] = "pacemaker_action"
    action: Literal["threshold_test", "sensing_test", "emergency_pacing", "change_battery", "reconnect_cables", "reposition_lead"]
    chamber: Literal["A", "V"] = "V"


class RemoveDevice(_Cmd):
    """Remove a percutaneous device (e.g. a leaking IABP or a microaxial pump being weaned off)."""

    type: Literal["remove_device"] = "remove_device"
    device: Literal["iabp", "impella", "impella_rp", "rvad", "temp_lvad", "pacemaker", "lv_vent", "ecmo"]


class RelieveTamponade(_Cmd):
    """Physician: bedside surgical re-exploration / pericardiocentesis. Pericardial pressure falls once the
    team is ready (about 60 s of simulated time for set-up)."""

    type: Literal["relieve_tamponade"] = "relieve_tamponade"
    method: Literal["surgical_reexploration", "pericardiocentesis"] = "surgical_reexploration"


class GiveVolume(_Cmd):
    type: Literal["give_volume"] = "give_volume"
    ml: float = Field(description="Positive = bolus/transfusion, negative = haemorrhage.")


class AdministerBolus(_Cmd):
    """IV fluid bolus. Crystalloid partly redistributes out of the vessels over ~20 min."""

    type: Literal["administer_bolus"] = "administer_bolus"
    fluid: Literal["crystalloid", "prbc", "albumin"] = "crystalloid"
    ml: float = Field(default=500, gt=0, le=1000)


class SetInfusion(_Cmd):
    """Start, titrate or stop (rate 0) an infusion.

    ``rate`` is in the drug's own unit: mcg/kg/min (norepinephrine 0-1, dobutamine 0-20,
    epinephrine 0-0.5, milrinone 0-0.75, esmolol 0-300, dopamine 0-20), units/min (vasopressin 0-0.1),
    units/kg/hr (heparin 0-40), mg/kg/hr (bivalirudin 0-0.5, methylene blue 0-1), mg/hr (furosemide 0-40, nicardipine 0-15)
    or ppm (inhaled nitric oxide 0-40). Nicardipine is an arterial vasodilator: it lowers afterload without
    dropping preload or contractility.
    ``rate_mcg_kg_min`` is the older name, still accepted.
    """

    type: Literal["set_infusion"] = "set_infusion"
    drug: Literal["norepinephrine", "dobutamine", "epinephrine", "vasopressin", "heparin", "bivalirudin",
                  "milrinone", "esmolol", "inhaled_nitric_oxide", "dopamine", "furosemide", "methylene_blue",
                  "nicardipine"]
    rate: float | None = Field(default=None, ge=0, le=300)
    rate_mcg_kg_min: float | None = Field(default=None, ge=0, le=20)

    @model_validator(mode="after")
    def _one_rate(self) -> "SetInfusion":
        if (self.rate is None) == (self.rate_mcg_kg_min is None):
            raise ValueError("give exactly one of rate or rate_mcg_kg_min")
        return self

    @property
    def dose(self) -> float:
        return self.rate if self.rate is not None else self.rate_mcg_kg_min  # type: ignore[return-value]


class SetPatient(_Cmd):
    """Instructor or drug-effect changes to patient physiology."""

    type: Literal["set_patient"] = "set_patient"
    heart_rate: float | None = Field(default=None, ge=20, le=220)
    lv_contractility: float | None = Field(default=None, gt=0, le=5, description="LV Ees, mmHg/mL")
    rv_contractility: float | None = Field(default=None, gt=0, le=3, description="RV Ees, mmHg/mL")
    svr: float | None = Field(default=None, gt=0, le=5, description="mmHg*s/mL")
    pvr: float | None = Field(default=None, gt=0, le=2)
    pericardial_pressure: float | None = Field(default=None, ge=0, le=40)
    shunt_fraction: float | None = Field(default=None, ge=0, le=0.95)
    ventilator_fio2: float | None = Field(default=None, ge=0.21, le=1.0)
    peep: float | None = Field(default=None, ge=0, le=24, description="cmH2O")
    alveolar_ventilation_lpm: float | None = Field(default=None, ge=0, le=20)
    rhythm: Literal["sinus", "afib_rvr", "vtach", "complete_heart_block", "junctional"] | None = None
    renal_injury: float | None = Field(default=None, ge=0, le=0.95, description="Acute kidney injury 0 (none) to 0.95 (anuric).")
    variability: float | None = Field(default=None, ge=0, le=2, description="Physiological HR/BP variability (0 = metronome, 1 = default).")
    metabolic_rate: float | None = Field(default=None, ge=0.5, le=2.5, description="O2 consumption / CO2 production vs rest (1 = 250 / 200 mL/min).")
    hemoglobin_g_dl: float | None = Field(default=None, ge=4, le=18, description="Set haemoglobin at constant blood volume (instructor / scripted).")
    catecholamine_resistance: float | None = Field(default=None, ge=0, le=1, description="Alpha-1 catecholamine resistance (0-1): vasoplegia in which norepinephrine stops raising the pressure.")
    structural_mr: float | None = Field(default=None, ge=0, le=1, description="Primary (structural) mitral regurgitation, e.g. papillary muscle rupture: 0 none / repaired, 1 flail.")
    vsd_severity: float | None = Field(default=None, ge=0, le=1, description="Ventricular septal defect size, 0 closed to 1 very large (post-MI septal rupture).")
    aortic_regurgitation: float | None = Field(default=None, ge=0, le=1, description="Aortic regurgitation severity, 0 competent / replaced to 1 torrential.")
    lvot_obstruction: float | None = Field(default=None, ge=0, le=1, description="Dynamic LVOT obstruction (SAM) substrate, 0 none to 1 severe.")


class BedsideCare(_Cmd):
    """Bedside nursing / physician measures that change O2 demand or abdominal pressure.

    fever_control: antipyretic + active cooling (fever-driven O2 demand and heart rate fall over a few minutes).
    deepen_sedation: more sedation / analgesia (less sympathetic drive and O2 demand, slight vasodilation).
    neuromuscular_blockade: paralysis (stops shivering, lowers O2 demand and abdominal pressure).
    measure_bladder_pressure: transduce bladder pressure (intra-abdominal pressure) with an abdominal exam.
    abdominal_decompression: nasogastric / rectal decompression, paracentesis or surgical decompression.
    """

    type: Literal["bedside_care"] = "bedside_care"
    action: Literal["fever_control", "deepen_sedation", "neuromuscular_blockade", "measure_bladder_pressure", "abdominal_decompression"]
    method: Literal["ng_rectal", "paracentesis", "surgical"] | None = Field(
        default=None, description="abdominal_decompression only (default ng_rectal).")


class SetVentilator(_Cmd):
    """Ventilator settings (RN / RT at the bedside, or the physician). Only the fields given change."""

    type: Literal["set_ventilator"] = "set_ventilator"
    mode: Literal["VC", "PC"] | None = Field(default=None, description="Volume control or pressure control.")
    rate: float | None = Field(default=None, ge=4, le=40, description="Set rate, breaths/min.")
    tidal_volume_ml: float | None = Field(default=None, ge=150, le=900, description="VC set tidal volume, mL.")
    inspiratory_pressure: float | None = Field(default=None, ge=5, le=40, description="PC inspiratory pressure above PEEP, cmH2O.")
    ti_s: float | None = Field(default=None, ge=0.4, le=3.0, description="Inspiratory time, s.")
    peep: float | None = Field(default=None, ge=0, le=24, description="cmH2O")
    fio2: float | None = Field(default=None, ge=0.21, le=1.0)
    ett_id_mm: float | None = Field(default=None, ge=5.0, le=9.0, description="Endotracheal tube internal diameter, mm.")
    atc_percent: float | None = Field(default=None, ge=0, le=100, description="Automatic tube compensation (pressure control), %.")
    intubate: bool | None = Field(default=None, description="true = intubate and start mechanical ventilation, false = extubate.")
    reconnect: bool = False
    suction_ett: bool = Field(default=False, description="Suction / clear the endotracheal tube.")
    bronchodilator: bool = Field(default=False, description="Inline bronchodilator (MDI through the circuit): eases bronchospasm over a few minutes.")


class DrawABG(_Cmd):
    """Point-of-care arterial blood gas. Logged so the debrief can see when gases were checked."""

    type: Literal["draw_abg"] = "draw_abg"
    site: Literal["right_radial", "femoral"] = "right_radial"


class OrderCXR(_Cmd):
    """Portable AP chest X-ray. The film is shot now and is on screen about a minute later."""

    type: Literal["order_cxr"] = "order_cxr"


class OrderECG(_Cmd):
    """12-lead EKG. The RN places the electrodes, the cart records 10 s and prints about 30 s after the order."""

    type: Literal["order_ecg"] = "order_ecg"


class SetMonitorLead(_Cmd):
    """Choose which ECG lead the bedside monitor displays (e.g. V2 to watch an anterior STEMI)."""

    type: Literal["set_monitor_lead"] = "set_monitor_lead"
    lead: Literal["I", "II", "III", "aVR", "aVL", "aVF", "V1", "V2", "V3", "V4", "V5", "V6"] = "II"


class OrderLabPanel(_Cmd):
    """Send a lab panel. Values are sampled at the draw. Gases and the DO2/VO2 calculation are
    point-of-care (immediate); CBC, coags and the haemolysis/chemistry panel come back from the
    central lab after a delay unless ordered stat."""

    type: Literal["order_lab_panel"] = "order_lab_panel"
    panel: Literal[
        "abg_radial", "abg_left_radial", "abg_femoral", "vbg", "ecmo_circuit_gas",
        "oxygen_transport", "cbc", "coags_act", "hemolysis_bmp", "cardiac_output_study", "oximetry_run",
    ]
    stat: bool = False


class TransfuseBloodProduct(_Cmd):
    """Blood products. Per unit: pRBC 300 mL (~+1 g/dL Hb), apheresis platelets 250 mL (~+30 k/uL),
    FFP 250 mL (factors, fibrinogen), cryoprecipitate one 100 mL pooled dose (~1.5 g fibrinogen)."""

    type: Literal["transfuse_blood_product"] = "transfuse_blood_product"
    product: Literal["prbc", "platelets", "ffp", "cryo"]
    units: int = Field(default=1, ge=1, le=4)


class InjectFault(_Cmd):
    type: Literal["inject_fault"] = "inject_fault"
    fault: Literal[
        "ecmo_membrane_clot",
        "oxygenator_thrombosis",
        "oxygenator_co2_failure",
        "sweep_delivery_failure",
        "vv_cannula_malposition",
        "iabp_helium_leak",
        "iabp_trigger_loss",
        "hm3_outflow_twist",
        "hm3_driveline_disconnect",
        "hm3_thrombosis",
        "hit",
        "dpc_occlusion",
        "circuit_air",
        "vent_disconnect",
        "ett_obstruction",
        "bronchospasm",
        "impella_thrombosis",
        "impella_rp_migration",
        "rvad_outflow_migration",
        "rvad_power_failure",
        "temp_lvad_power_failure",
        "rvad_circuit_thrombus",
        "rvad_oxygenator_clot",
        "rvad_sweep_failure",
        "temp_lvad_circuit_thrombus",
        "la_fa_cannula_migration",
        "la_fa_infusate_occlusion",
        "la_fa_infusate_disconnect",
        "la_fa_limb_ischemia",
        "lv_vent_thrombus",
        "crrt_filter_clotting",
        "crrt_access_obstruction",
        "crrt_return_occlusion",
        "crrt_air",
        "acute_kidney_injury",
        "pacing_threshold_rise",
        "pacing_oversensing",
        "pacing_undersensing",
        "pacing_lead_dislodgement",
        "pacing_cable_disconnect",
        "pacing_battery_depletion",
    ]
    severity: float = Field(default=1.0, ge=0, le=1)


Command = Annotated[
    SetECMO
    | InitiateECMO
    | AdjustCannula
    | ChangeCannula
    | EcmoCircuitAction
    | SetImpella
    | SetImpellaPurge
    | InsertImpella
    | SetTemporaryVAD
    | InsertTemporaryVAD
    | InsertLVVent
    | SetLVVent
    | StartCRRT
    | SetCRRT
    | CRRTAction
    | AdministerDiuretic
    | AdministerDrugDose
    | SetIABP
    | InsertIABP
    | ChestTube
    | SetHeartMate3
    | ConnectPacemaker
    | SetPacemaker
    | PacemakerAction
    | RemoveDevice
    | RelieveTamponade
    | GiveVolume
    | AdministerBolus
    | SetInfusion
    | SetPatient
    | SetVentilator
    | BedsideCare
    | DrawABG
    | OrderLabPanel
    | OrderCXR
    | OrderECG
    | SetMonitorLead
    | TransfuseBloodProduct
    | InjectFault,
    Field(discriminator="type"),
]


class ClientMessage(BaseModel):
    """Client -> server envelope on /ws/room/{room_id}."""

    model_config = ConfigDict(extra="forbid")
    request_id: str | None = Field(default=None, max_length=64)
    command: Command
    actor: "Actor | None" = Field(default=None, description="Who gave the order (timeline attribution).")


from app.models.timeline import Actor  # noqa: E402  (after Command to avoid a cycle)

ClientMessage.model_rebuild()
