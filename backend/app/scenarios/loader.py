"""Load clinical scenarios (JSON) and build a running simulation from them.

A scenario defines only the *initial state* (virtual patient + devices) and
timed *triggers* (instructor events such as haemorrhage or LV recovery). It never
scripts vital signs: everything after t=0 comes from the physiology engine.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.engine.arterial_waveform import ArterialMorphology, morphology_for_patient
from app.engine.mcs_coupling import MCSSimulation
from app.engine.patients import PRESETS
from app.models.commands import Command
from app.models.ecg import ECGSubstrate
from app.models.scenario import CaseSummary, ScenarioDefinition

SCENARIO_DIR = Path(__file__).parent


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SyntheticIdentity(_Model):
    synthetic_id: str = Field(pattern=r"^SIM-[A-Z0-9-]+$")
    display_name: str
    age_years: int = Field(ge=18, le=100)
    sex: str
    weight_kg: float


class ArterialLineSpec(_Model):
    """Optional hints for the arterial-line shape; anything left out is chosen per case (seeded)."""

    damping: Literal["optimal", "underdamped", "overdamped"] | None = Field(
        default=None, description="Catheter-transducer response: underdamped rings and over-reads SBP, overdamped rounds it off.")
    aortic_stenosis: bool = Field(default=False, description="Slow, late-peaking upstroke (parvus et tardus) and faint notch.")


class PatientOverrides(_Model):
    arterial_line: ArterialLineSpec | None = None
    heart_rate: float | None = None
    rhythm: str | None = Field(default=None, pattern="^(sinus|afib_rvr|vtach|complete_heart_block|junctional)$",
                               description="Native rhythm (heart_rate = sinus rate, or the escape rate in heart block / junctional).")
    lv_ees: float | None = None
    lv_v0: float | None = Field(default=None, description="LV unstressed volume, mL (smaller = non-dilated LV)")
    lv_edpvr_a: float | None = None
    lv_edpvr_b: float | None = None
    rv_ees: float | None = None
    rv_edpvr_a: float | None = None
    rv_edpvr_b: float | None = None
    septal_coupling: float | None = Field(default=None, ge=0, le=0.6, description="Interventricular dependence: share of RV pressure above the onset the LV feels from outside (septal shift).")
    svr: float | None = None
    pvr: float | None = None
    pericardial_pressure: float | None = None
    mr_onset_ml: float | None = Field(default=None, ge=40, le=200, description="LV filling above its unstressed volume at which functional MR begins, mL.")
    functional_mr: float | None = Field(default=None, ge=0, le=1, description="Functional MR severity that grows with LV distension.")
    structural_mr: float | None = Field(default=None, ge=0, le=1, description="Primary MR (flail leaflet) severity.")
    vsd_conductance: float | None = Field(default=None, ge=0, le=10, description="Ventricular septal defect conductance, mL/s/mmHg.")
    r_aortic_regurgitation: float | None = Field(default=None, gt=0, description="Aortic regurgitant orifice resistance, mmHg*s/mL (None = competent).")
    lvot_obstruction: float | None = Field(default=None, ge=0, le=1, description="Dynamic LVOT obstruction substrate.")
    aortic_compliance_factor: float | None = Field(default=None, ge=0.6, le=1.8, description="Aortic / large-artery size and compliance vs a typical adult.")
    extra_volume_ml: float | None = None
    lv_edv_ml: float | None = Field(default=None, ge=35, le=360, description="LV end-diastolic volume the echo shows at the start, mL (size only: pressures and flows are unchanged).")
    rv_edv_ml: float | None = Field(default=None, ge=50, le=360, description="RV end-diastolic volume the echo shows at the start, mL (size only).")
    chamber_creep: bool = Field(default=True, description="Failing ventricles slowly dilate when distended and shrink when unloaded. Off where the lesson needs a fixed V0 (pressure-volume loop teaching).")
    shunt_fraction: float | None = None
    ventilator_fio2: float | None = None
    alveolar_ventilation_lpm: float | None = None
    peep: float | None = Field(default=None, ge=0, le=24, description="cmH2O")
    recruitable_shunt_fraction: float | None = Field(default=None, ge=0, le=1)
    initial_lactate: float | None = Field(default=None, ge=0, le=25, description="mmol/L at scenario start (prior shock).")
    hemoglobin: float | None = Field(default=None, ge=4, le=18, description="g/dL at scenario start.")
    intubated: bool | None = Field(default=None, description="None = intubated if on ECMO or with a large shunt.")
    renal_injury: float | None = Field(default=None, ge=0, le=0.95, description="Established acute kidney injury at start (0-0.95).")
    creatinine: float | None = Field(default=None, ge=0.3, le=12, description="mg/dL at scenario start.")
    potassium: float | None = Field(default=None, ge=2.5, le=8, description="mmol/L at scenario start.")
    ecg: ECGSubstrate | None = Field(default=None, description="Fixed ECG background for the 12-lead (infarct, BBB, LVH...).")
    hco3_base: float | None = Field(default=None, ge=8, le=35, description="Bicarbonate at baseline lactate (lower = metabolic acidosis).")


class ECMOConfig(_Model):
    mode: str = Field(pattern="^(VA|VV)$")
    rpm: float
    sweep_lpm: float = 3.0
    fio2: float = 1.0
    cannula_resistance_scale: float = Field(default=1.0, gt=0, description=">1 = smaller cannulae")
    return_site: str = Field(default="femoral", pattern="^(femoral|axillary|central)$", description="VA arterial return site.")


class LVVentConfig(_Model):
    """Surgical vent (VA-ECMO only) Y-connected into the venous line, in place at the start."""

    site: str = Field(default="lv_apex", pattern="^(lv_apex|rspv_lv|la|pa)$")
    size_fr: float = Field(default=20, ge=12, le=28)
    open_pct: float = Field(default=50, ge=0, le=100)


class ImpellaConfig(_Model):
    model: str = Field(default="CP", pattern="^(CP|5.5)$")
    p_level: int = Field(ge=0, le=9)


class IABPConfig(_Model):
    ratio: int = Field(default=1, ge=1, le=3)
    balloon_volume_ml: float = 40.0
    position: str = Field(default="correct", pattern="^(correct|proximal|distal)$", description="Catheter position at the start (instructor).")
    inflate_offset_ms: float = Field(default=0.0, ge=-250, le=250, description="Starting timing error (instructor).")
    deflate_offset_ms: float = Field(default=0.0, ge=-400, le=250)


class HeartMate3Config(_Model):
    speed_rpm: float = 5400.0


class ImpellaRPConfig(_Model):
    p_level: int = Field(default=4, ge=0, le=9)


class TemporaryVADConfig(_Model):
    speed_rpm: float = Field(ge=0, le=7500)
    inflow_site: str | None = Field(default=None, pattern="^(ra|la|lv)$", description="LVAD: la (default) or lv apex.")
    cannula: str | None = Field(default=None, pattern="^(surgical|LA_FA_Transseptal)$",
                                description="LVAD: LA_FA_Transseptal = percutaneous transseptal LA -> femoral artery pump (3000-7500 rpm).")
    arterial_fr: int = Field(default=17, ge=15, le=17, description="LA-FA VAD femoral arterial cannula (15 or 17 Fr).")
    distal_perfusion: bool = Field(default=False, description="LA-FA VAD: distal perfusion catheter already in the leg.")
    limb_risk: float = Field(default=0.0, ge=0, le=1, description="LA-FA VAD hidden truth: how much the arterial cannula obstructs leg flow.")
    oxygenator: bool = Field(default=False, description="Membrane oxygenator in the circuit (oxy-RVAD, or LA-FA VAD).")
    sweep_lpm: float = Field(default=2.0, ge=0, le=10)
    fio2: float = Field(default=1.0, ge=0.21, le=1.0)


class CRRTConfig(_Model):
    access: str = Field(default="catheter", pattern="^(catheter|ecmo)$")
    modality: str = Field(default="CVVHDF", pattern="^(CVVH|CVVHD|CVVHDF|SCUF)$")
    blood_flow_ml_min: float = Field(default=150, ge=50, le=400)
    dialysate_ml_h: float = Field(default=1000, ge=0, le=6000)
    replacement_ml_h: float = Field(default=1000, ge=0, le=6000)
    replacement_site: str = Field(default="pre", pattern="^(pre|post)$")
    net_uf_ml_h: float = Field(default=0, ge=0, le=1000)
    anticoagulation: str = Field(default="systemic_heparin", pattern="^(none|systemic_heparin|regional_citrate)$")


class PacemakerConfig(_Model):
    lead_type: str = Field(default="epicardial", pattern="^(epicardial|transvenous)$")
    atrial_wires: bool | None = Field(default=None, description="Epicardial atrial wires present (default yes for epicardial).")
    mode: str | None = Field(default=None, pattern="^(AAI|VVI|DDD|AOO|VOO|DOO)$")
    rate: float = Field(default=80, ge=30, le=180)
    a_output_ma: float = Field(default=10, ge=0.1, le=20)
    v_output_ma: float = Field(default=10, ge=0.1, le=25)
    a_sensitivity_mv: float = Field(default=0.5, ge=0.4, le=10)
    v_sensitivity_mv: float = Field(default=2.0, ge=0.8, le=20)
    av_delay_ms: float = Field(default=150, ge=20, le=300)
    pacing_on: bool = True
    # Hidden truth (instructor): capture thresholds and native signal amplitudes
    a_threshold_ma: float | None = Field(default=None, gt=0, le=20)
    v_threshold_ma: float | None = Field(default=None, gt=0, le=25)
    p_wave_mv: float | None = Field(default=None, ge=0, le=10)
    r_wave_mv: float | None = Field(default=None, ge=0, le=25)


class Devices(_Model):
    ecmo: ECMOConfig | None = None
    impella: ImpellaConfig | None = None
    iabp: IABPConfig | None = None
    heartmate3: HeartMate3Config | None = None
    impella_rp: ImpellaRPConfig | None = None
    temporary_rvad: TemporaryVADConfig | None = None
    temporary_lvad: TemporaryVADConfig | None = None
    crrt: CRRTConfig | None = None
    lv_vent: LVVentConfig | None = Field(default=None, description="Surgical LV/LA/PA vent on VA-ECMO.")
    pacemaker: PacemakerConfig | None = Field(default=None, description="Temporary pacemaker connected at the start.")
    chest_tubes: list[Literal["mediastinal", "pericardial", "left_pleural", "right_pleural"]] = Field(
        default_factory=list, description="Drains in place at the start (post-cardiotomy: tunnelled subxiphoid).")


class ScenarioEvent(_Model):
    at_s: float = Field(ge=0)
    note: str
    command: Command | None = None
    callout_role: str | None = Field(default=None, description="AI team member who announces the event (definition scenarios).")
    callout: str | None = None


class Scenario(_Model):
    id: str
    title: str
    description: str
    learning_objectives: list[str]
    identity: SyntheticIdentity
    preset: str
    overrides: PatientOverrides = PatientOverrides()
    devices: Devices = Devices()
    warmup_s: float = 20.0
    events: list[ScenarioEvent] = []
    case_summary: CaseSummary | None = Field(default=None, description="Audience briefing (spoiler-free scene setting).")
    definition: ScenarioDefinition | None = Field(
        default=None, description="Set when compiled from a ScenarioDefinition file (conditional events, rubric)."
    )


def list_scenarios(directory: Path = SCENARIO_DIR) -> list[str]:
    return sorted(p.stem for p in directory.glob("*.json"))


def load_scenario(scenario_id: str, directory: Path = SCENARIO_DIR) -> Scenario:
    """Load either format: a ScenarioDefinition (has ``scenario_id``) is compiled to engine units."""
    path = directory / f"{scenario_id}.json"
    data = json.loads(path.read_text())
    if isinstance(data, dict) and "scenario_id" in data:
        from app.engine.scenario_loader import compile_definition, load_definition

        defn = load_definition(scenario_id, directory)
        assert defn is not None
        return compile_definition(defn, scenario_id)
    return Scenario.model_validate(data)


def build_simulation(scenario: Scenario, warm_up: bool = True) -> "ScenarioRunner":
    preset = PRESETS[scenario.preset]()
    o = scenario.overrides
    circ = preset.circulation
    if o.heart_rate is not None:
        circ = replace(circ, heart_rate=o.heart_rate)
    if o.rhythm is not None:
        circ = replace(circ, rhythm=o.rhythm)
    for field_name, attr in (("lv_ees", "ees"), ("lv_v0", "v0"), ("lv_edpvr_a", "edpvr_a"), ("lv_edpvr_b", "edpvr_b")):
        value = getattr(o, field_name)
        if value is not None:
            circ = replace(circ, lv=replace(circ.lv, **{attr: value}))
    for field_name, attr in (("rv_ees", "ees"), ("rv_edpvr_a", "edpvr_a"), ("rv_edpvr_b", "edpvr_b")):
        value = getattr(o, field_name)
        if value is not None:
            circ = replace(circ, rv=replace(circ.rv, **{attr: value}))
    for name in ("svr", "pvr", "pericardial_pressure", "septal_coupling", "functional_mr", "mr_onset_ml", "structural_mr", "vsd_conductance", "r_aortic_regurgitation", "lvot_obstruction"):
        if getattr(o, name) is not None:
            circ = replace(circ, **{name: getattr(o, name)})
    if o.aortic_compliance_factor is not None:
        k = o.aortic_compliance_factor
        circ = replace(circ, c_sa=circ.c_sa * k, c_ao=circ.c_ao * k)
    resp = preset.respiratory
    if o.shunt_fraction is not None:
        resp = replace(resp, shunt_fraction=o.shunt_fraction)
    if o.ventilator_fio2 is not None:
        resp = replace(resp, fio2=o.ventilator_fio2)
    if o.alveolar_ventilation_lpm is not None:
        resp = replace(resp, alveolar_ventilation_lpm=o.alveolar_ventilation_lpm)
    if o.peep is not None:
        resp = replace(resp, peep=o.peep)
    if o.recruitable_shunt_fraction is not None:
        resp = replace(resp, recruitable_shunt_fraction=o.recruitable_shunt_fraction)

    if o.hemoglobin is not None:
        resp = replace(resp, hemoglobin=o.hemoglobin)
    sim = MCSSimulation(circ, resp)
    sim.labs.configure(scenario.identity.weight_kg, scenario.identity.sex, o.hemoglobin)
    sim.circ.add_volume(o.extra_volume_ml if o.extra_volume_ml is not None else preset.extra_volume_ml)
    if o.intubated is not None:
        sim.vent.intubated = o.intubated
    d = scenario.devices
    if d.ecmo:
        sim.attach_ecmo(
            d.ecmo.mode,
            rpm=d.ecmo.rpm,
            sweep_lpm=d.ecmo.sweep_lpm,
            fio2=d.ecmo.fio2,
            cannula_resistance_scale=d.ecmo.cannula_resistance_scale,
            return_site=d.ecmo.return_site,
        )
        if d.lv_vent:
            sim.attach_lv_vent(d.lv_vent.site, d.lv_vent.size_fr, d.lv_vent.open_pct, immediate=True)
    if d.impella:
        sim.attach_impella(d.impella.model, p_level=d.impella.p_level)
    if d.iabp:
        sim.attach_iabp(d.iabp.balloon_volume_ml, d.iabp.ratio)
        sim.iabp.set_timing(d.iabp.inflate_offset_ms, d.iabp.deflate_offset_ms)  # type: ignore[union-attr]
        if d.iabp.position != "correct":
            sim.iabp.set_position(d.iabp.position)  # type: ignore[union-attr]
    if d.heartmate3:
        sim.attach_heartmate3(d.heartmate3.speed_rpm)
    if d.impella_rp:
        sim.attach_impella_rp(d.impella_rp.p_level)
    if d.temporary_rvad:
        rvad = sim.attach_temporary_vad("RVAD", d.temporary_rvad.speed_rpm)
        if d.temporary_rvad.oxygenator:
            if d.ecmo:
                raise ValueError("Oxy-RVAD cannot be combined with ECMO in a scenario")
            rvad.set_oxygenator(True)
            rvad.set_sweep(d.temporary_rvad.sweep_lpm)
            rvad.set_fio2(d.temporary_rvad.fio2)
    if d.temporary_lvad:
        tl = d.temporary_lvad
        if tl.cannula == "LA_FA_Transseptal":
            if d.ecmo:
                raise ValueError("The percutaneous LA-FA VAD cannot be combined with ECMO in a scenario")
            lafa = sim.attach_percutaneous_lvad(tl.speed_rpm, tl.arterial_fr, tl.distal_perfusion, tl.limb_risk)
            if tl.oxygenator:
                lafa.set_oxygenator(True)
                lafa.set_sweep(tl.sweep_lpm)
                lafa.set_fio2(tl.fio2)
        else:
            sim.attach_temporary_vad("LVAD", tl.speed_rpm, tl.inflow_site)
    if o.renal_injury is not None:
        sim.renal.set_injury(o.renal_injury)
    if o.creatinine is not None:
        sim.labs.creatinine = o.creatinine
    if o.potassium is not None:
        sim.labs.potassium = o.potassium
    if o.hco3_base is not None:
        sim.hco3_base = o.hco3_base
    for site in d.chest_tubes:
        sim.chest_tubes[site] = "subxiphoid"
    if d.pacemaker:
        pc = d.pacemaker
        pm = sim.attach_pacemaker(pc.lead_type, pc.atrial_wires, mode=pc.mode, rate=pc.rate, a_output_ma=pc.a_output_ma,
                                  v_output_ma=pc.v_output_ma, a_sensitivity_mv=pc.a_sensitivity_mv, v_sensitivity_mv=pc.v_sensitivity_mv,
                                  av_delay_ms=pc.av_delay_ms, pacing_on=pc.pacing_on)
        pm.placement_done_at = 0.0  # already in place at the start of the case
        for name, attr in (("a_threshold_ma", "base_a_threshold_ma"), ("v_threshold_ma", "base_v_threshold_ma"), ("p_wave_mv", "p_wave_mv"), ("r_wave_mv", "r_wave_mv")):
            if getattr(pc, name) is not None:
                setattr(pm, attr, getattr(pc, name))
    if d.crrt:
        crrt = sim.attach_crrt(**d.crrt.model_dump())
        crrt.state, crrt.state_remaining_s = "running", 0.0  # already connected at scenario start
    if scenario.definition is not None:
        from app.engine.scenario_loader import prepare_simulation

        prepare_simulation(sim, scenario.definition)
    from app.engine import arterial_waveform

    if arterial_waveform.MORPHOLOGY_ENABLED:
        sim.set_arterial_morphology(arterial_morphology_for(scenario, sim))
    runner = ScenarioRunner(scenario, sim)
    if warm_up:
        sim.run(scenario.warmup_s)
    if o.initial_lactate is not None:
        sim.lactate = max(o.initial_lactate, sim.lactate or 0.0)
    runner.t0 = sim.time
    sim.time_origin = sim.time
    if warm_up and o.chamber_creep:
        sim.chambers.start(sim, o.lv_edv_ml, o.rv_edv_ml)
    sim.renal.recapture()
    sim.cxr_tracker.oedema = None  # the case opens with an established picture: no radiographic lag
    sim.ecg_substrate = o.ecg or ECGSubstrate()
    sim.ecg_seed = sum((i + 1) * ord(ch) for i, ch in enumerate(scenario.id)) % 9973
    sim.patient_age = scenario.identity.age_years
    return runner


def arterial_morphology_for(scenario: Scenario, sim: MCSSimulation) -> ArterialMorphology:
    """Seeded per-case arterial-line shape, from the case id and the virtual patient."""

    p = sim.baseline_params
    line = scenario.overrides.arterial_line
    return morphology_for_patient(
        scenario.id,
        age_years=scenario.identity.age_years,
        sex=scenario.identity.sex,
        svr=p.svr,
        lv_ees=p.lv.ees,
        aortic_regurgitation=p.r_aortic_regurgitation is not None,
        aortic_stenosis=bool(line and line.aortic_stenosis),
        damping=line.damping if line and line.damping else None,
    )


class ScenarioRunner:
    """Advances a simulation and fires scenario triggers at their scheduled times.

    Definition scenarios also have conditional triggers (checked every 0.5 s of simulated
    time) and a T+00:00 handoff callout; both go through ``fired`` like timed events.
    """

    def __init__(self, scenario: Scenario, sim: MCSSimulation) -> None:
        self.scenario = scenario
        self.sim = sim
        self.t0 = sim.time
        self._pending = sorted(scenario.events, key=lambda e: e.at_s)
        self.fired: list[ScenarioEvent] = []
        self.runtime = None
        if scenario.definition is not None:
            from app.engine.scenario_loader import DefinitionRuntime

            self.runtime = DefinitionRuntime.create(scenario.definition)
            self._briefed = False

    @property
    def elapsed(self) -> float:
        return self.sim.time - self.t0

    def run(self, seconds: float) -> None:
        end = self.elapsed + seconds
        if self.runtime is not None and not self._briefed:
            self._briefed = True
            self.fired.append(self.runtime.briefing(self.sim))
        tol = self.sim.dt
        while True:
            stops = []
            if self._pending:
                stops.append(self._pending[0].at_s)
            if self.runtime is not None:
                nxt = self.runtime.next_stop(self.elapsed)
                if nxt is not None:
                    stops.append(nxt)
            stop = min(stops) if stops else None
            if stop is None or stop > end + 1e-9:
                break
            self.sim.run(max(0.0, stop - self.elapsed))
            while self._pending and self._pending[0].at_s <= self.elapsed + tol:
                ev = self._pending.pop(0)
                if ev.command is not None:
                    self.sim.apply_command(ev.command)
                self.fired.append(ev)
            if self.runtime is not None:
                self.fired.extend(self.runtime.due(self.sim, self.elapsed))
        self.sim.run(max(0.0, end - self.elapsed))
