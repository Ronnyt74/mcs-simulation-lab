"""Load, compile, physics-check and save ``ScenarioDefinition`` scenarios.

* :func:`compile_definition` maps the clinical description (EF %, dyn·s·cm⁻⁵, total blood
  volume, rhythm, devices as set up at the bedside) onto engine parameters and returns the
  runtime ``Scenario`` that ``SimRunner`` already knows how to run. Everything after T+00:00
  still comes from the physiology engine.
* :class:`DefinitionRuntime` fires timed and conditional events while the room runs. Event
  changes are resolved against the *current* state when they fire ("drop RVEF by 25%"
  from wherever the RV is now) and become ordinary engine commands.
* :func:`validate_scenario_physics` runs an accelerated headless dry run (warm-up + 60 s)
  and rejects scenarios whose state is non-finite or impossible (MAP <= 0, SpO2 outside
  20-100% at T+00:05) before they can be saved.

Mapping notes (engine is a lumped-parameter model; see README):
* LVEF/RVEF -> end-systolic elastance via tables measured on this engine at reference loading
  (HR 85, SVR ~1330 dyn·s·cm⁻⁵). The monitor's EF then moves with preload and afterload.
  LVEF <= 35% uses a dilated LV (larger unstressed volume, more compliant EDPVR).
* SVR/PVR: 1 mmHg·s/mL = 1333 dyn·s·cm⁻⁵.
* blood_volume_ml: total circulating volume; the engine's normal adult holds ~4800 mL.
* Lung compliance is shown on the ventilator (plateau pressure) but does not change gas
  exchange in this model. Native rhythm drives the atria: AF removes the atrial kick and makes RR
  irregular; complete heart block / VT dissociate atria from ventricles (cannon a waves).
"""

from __future__ import annotations

import json
import math
from bisect import bisect_left
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.engine.narration import START, Snapshot, render, snapshot, tokens
from app.engine.case_catalog import library_tags
from app.engine.circulation import CirculationParams, LumpedCirculation
from app.engine.devices.impella import PURGE_VISCOSITY
from app.engine.event_logger import vis_score
from app.engine.expressions import TELEMETRY_VARIABLES, Expression, compile_expression
from app.engine.mcs_coupling import LACTATE_BASELINE, VSD_MAX_CONDUCTANCE, MCSSimulation, ar_resistance
from app.engine.oxygenation import saturation
from app.models.commands import (
    Command,
    InitiateECMO,
    InsertIABP,
    InsertImpella,
    InsertLVVent,
    InsertTemporaryVAD,
    RemoveDevice,
    SetECMO,
    SetLVVent,
    SetTemporaryVAD,
    GiveVolume,
    InjectFault,
    SetHeartMate3,
    SetIABP,
    SetImpella,
    SetImpellaPurge,
    SetInfusion,
    SetPatient,
    SetVentilator,
)
from app.models.scenario import ParameterChange, ScenarioDefinition
from app.engine.circulation import RV
from app.scenarios.loader import (
    SCENARIO_DIR,
    ArterialLineSpec,
    Devices,
    ECMOConfig,
    HeartMate3Config,
    IABPConfig,
    ImpellaConfig,
    ImpellaRPConfig,
    PacemakerConfig,
    PatientOverrides,
    Scenario,
    ScenarioEvent,
    ScenarioRunner,
    TemporaryVADConfig,
    SyntheticIdentity,
    build_simulation,
    list_scenarios,
    load_scenario,
)

DYNES_PER_ENGINE_R = 1333.2  # dyn·s·cm⁻⁵ per mmHg·s/mL
CONDITION_CHECK_S = 0.5
#: How long a teammate waits after a scripted change before reading the monitor out.
SETTLE_S = 15.0
DILATED_LV = {"v0": 40.0, "edpvr_a": 0.45, "edpvr_b": 0.018}
NORMAL_LV = {"v0": 15.0, "edpvr_a": 0.45, "edpvr_b": 0.026}
DILATED_LVEF_CUTOFF = 35.0

# (EF %, Ees mmHg/mL) measured on this engine (sinus rhythm, with atria) at HR 85, SVR 1.0 mmHg·s/mL, 20 s steady state.
LV_TABLE_DILATED = ((4, 0.2), (13, 0.3), (16, 0.4), (19, 0.5), (22, 0.6), (26, 0.75), (30, 0.9), (35, 1.2),
                    (41, 1.6), (48, 2.3), (53, 3.0), (58, 4.0), (61, 5.0))
LV_TABLE_NORMAL = ((5, 0.2), (14, 0.3), (17, 0.4), (24, 0.6), (32, 0.9), (38, 1.2), (44, 1.6), (52, 2.3),
                   (58, 3.0), (63, 4.0), (67, 5.0))
RV_TABLE = ((11, 0.06), (21, 0.1), (29, 0.15), (38, 0.25), (43, 0.35), (50, 0.5), (56, 0.75), (60, 1.0),
            (64, 1.5), (67, 2.0), (70, 3.0))


class ScenarioPhysicsError(ValueError):
    """The dry run produced an impossible or non-finite state."""

    def __init__(self, errors: list[str], report: PhysicsReport | None = None) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors
        self.report = report


# ------------------------------------------------------------------ unit mapping
def _interp(table: tuple[tuple[float, float], ...], x: float) -> float:
    xs = [p[0] for p in table]
    if x <= xs[0]:
        return table[0][1]
    if x >= xs[-1]:
        return table[-1][1]
    i = bisect_left(xs, x)
    (x0, y0), (x1, y1) = table[i - 1], table[i]
    return y0 + (y1 - y0) * (x - x0) / (x1 - x0)


def _inverse(table: tuple[tuple[float, float], ...], y: float) -> float:
    return _interp(tuple((b, a) for a, b in table), y)


def lv_ees_for(lvef: float, dilated: bool) -> float:
    return round(_interp(LV_TABLE_DILATED if dilated else LV_TABLE_NORMAL, lvef), 3)


def lvef_for(ees: float, dilated: bool) -> float:
    return _inverse(LV_TABLE_DILATED if dilated else LV_TABLE_NORMAL, ees)


def rv_ees_for(rvef: float) -> float:
    return round(_interp(RV_TABLE, rvef), 3)


def rvef_for(ees: float) -> float:
    return _inverse(RV_TABLE, ees)


def dynes_to_engine(dynes: float) -> float:
    return round(dynes / DYNES_PER_ENGINE_R, 4)


def purge_resistance_for(pressure_mmhg: float, dextrose_percent: int = 20) -> float:
    """Purge-line resistance that makes the controller settle at this purge pressure."""
    visc = PURGE_VISCOSITY[dextrose_percent]
    nominal = 600.0 * visc  # controller holds ~600 mmHg (D20) while flow can still rise
    if pressure_mmhg <= nominal:
        return 1.0
    return max(1.0, pressure_mmhg / (120.0 * visc))  # purge flow at its 2 mL/hr floor


def membrane_clot_for(sim: MCSSimulation, target_delta_p: float, attr: str = "membrane_clot") -> float:
    """Clot severity that gives this transmembrane pressure at the current site pressures.

    Clotting raises membrane resistance *and* lowers pump flow, so solve on a copy of the
    circuit (bisection on the pump/cannula model) instead of scaling the current delta-P.
    """
    import copy

    assert sim.ecmo is not None
    pr = sim.circ.pressures()
    ret = pr.sa if sim.ecmo.mode.value == "VA" else pr.sv

    def delta_p(clot: float) -> float:
        probe = copy.deepcopy(sim.ecmo)
        setattr(probe, attr, clot)
        q = probe.compute_flow(pr.sv, ret)
        return probe.membrane_resistance * q

    if delta_p(1.0) <= target_delta_p:
        return 1.0
    lo, hi = 0.0, 1.0
    if delta_p(0.0) >= target_delta_p:
        return 0.0
    for _ in range(30):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if delta_p(mid) < target_delta_p else (lo, mid)
    return round(0.5 * (lo + hi), 3)


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


# ------------------------------------------------------------------ compile
def _circulation_volume(dilated: bool) -> float:
    lv = DILATED_LV if dilated else NORMAL_LV
    base = CirculationParams()
    return LumpedCirculation(replace(base, lv=replace(base.lv, **lv))).total_volume


def compile_definition(defn: ScenarioDefinition, scenario_id: str | None = None) -> Scenario:
    """Runtime ``Scenario`` for SimRunner (engine units), carrying the definition for events and debrief."""
    b = defn.patient_baseline
    dilated = b.lvef_percent <= DILATED_LVEF_CUTOFF
    geom = DILATED_LV if dilated else NORMAL_LV
    overrides = PatientOverrides(
        heart_rate=b.heart_rate_bpm,
        lv_ees=lv_ees_for(b.lvef_percent, dilated),
        lv_v0=geom["v0"],
        lv_edpvr_a=geom["edpvr_a"],
        lv_edpvr_b=geom["edpvr_b"] * b.lv_diastolic_stiffness,
        rv_ees=rv_ees_for(b.rvef_percent),
        # Left at None when the case does not ask for it, so the preset's own RV EDPVR stands.
        rv_edpvr_b=(CirculationParams().rv.edpvr_b * b.rv_diastolic_stiffness
                    if b.rv_diastolic_stiffness != 1.0 else None),
        septal_coupling=b.septal_coupling or None,
        svr=dynes_to_engine(b.svr_dynes),
        pvr=dynes_to_engine(b.pvr_dynes),
        pericardial_pressure=b.pericardial_pressure_mmhg,
        functional_mr=b.functional_mr or None,
        mr_onset_ml=b.functional_mr_onset_ml,
        structural_mr=b.structural_mr or None,
        vsd_conductance=b.vsd_severity * VSD_MAX_CONDUCTANCE or None,
        r_aortic_regurgitation=ar_resistance(b.aortic_regurgitation),
        lvot_obstruction=b.lvot_obstruction or None,
        ecg=b.ecg,
        lv_edv_ml=b.lv_edv_ml,
        rv_edv_ml=b.rv_edv_ml,
        extra_volume_ml=round(b.blood_volume_ml - _circulation_volume(dilated), 1),
        shunt_fraction=b.shunt_fraction,
        ventilator_fio2=b.vent_fio2,
        peep=b.vent_peep_cmh2o,
        initial_lactate=b.baseline_lactate_mmol,
        aortic_compliance_factor=b.aortic_compliance_factor if b.aortic_compliance_factor != 1.0 else None,
        arterial_line=ArterialLineSpec(damping=b.arterial_line_damping, aortic_stenosis=b.aortic_stenosis)
        if b.arterial_line_damping or b.aortic_stenosis else None,
    )
    d = defn.initial_devices
    ecmo = None
    if d.va_ecmo:
        ecmo = ECMOConfig(mode="VA", rpm=d.va_ecmo.rpm, sweep_lpm=d.va_ecmo.sweep_gas_lpm, fio2=d.va_ecmo.fdo2)
    elif d.vv_ecmo:
        ecmo = ECMOConfig(mode="VV", rpm=d.vv_ecmo.rpm, sweep_lpm=d.vv_ecmo.sweep_gas_lpm, fio2=d.vv_ecmo.fdo2)
    devices = Devices(
        ecmo=ecmo,
        impella=ImpellaConfig(model=d.impella.model, p_level=d.impella.p_level) if d.impella else None,
        iabp=IABPConfig(ratio=int(d.iabp.ratio.split(":")[1]), inflate_offset_ms=d.iabp.inflation_offset_ms,
                        deflate_offset_ms=d.iabp.deflation_offset_ms, balloon_volume_ml=float(d.iabp.balloon_volume_ml),
                        position=d.iabp.position) if d.iabp else None,
        heartmate3=HeartMate3Config(speed_rpm=d.heartmate3.rpm) if d.heartmate3 else None,
        pacemaker=PacemakerConfig(**d.temporary_pacemaker.model_dump()) if d.temporary_pacemaker else None,
        impella_rp=ImpellaRPConfig(p_level=d.impella_rp.p_level) if d.impella_rp else None,
        temporary_rvad=TemporaryVADConfig(speed_rpm=d.temporary_rvad.speed_rpm) if d.temporary_rvad else None,
        temporary_lvad=TemporaryVADConfig(speed_rpm=d.temporary_lvad.speed_rpm, inflow_site=d.temporary_lvad.inflow_site or "la",
                                          cannula="surgical") if d.temporary_lvad else None,
    )
    sid = scenario_id or defn.scenario_id
    p = defn.synthetic_patient
    tag = sid.upper().replace("_", "-")[:24].strip("-")
    return Scenario(
        id=sid,
        title=defn.title,
        description=defn.clinical_vignette,
        learning_objectives=defn.learning_objectives,
        identity=SyntheticIdentity(synthetic_id=f"SIM-{tag}", display_name=f"Virtual patient {tag}",
                                   age_years=p.age_years, sex=p.sex, weight_kg=p.weight_kg),
        preset="healthy_adult",
        overrides=overrides,
        devices=devices,
        case_summary=defn.case_summary,
        definition=defn,
    )


def initial_commands(defn: ScenarioDefinition) -> list[Command]:
    """Bedside state that has no Scenario field: drips, microaxial pump position/purge, LVAD graft state."""
    d = defn.initial_devices
    out: list[Command] = []
    for drug, rate in d.active_infusions.model_dump().items():
        if rate > 0:
            out.append(SetInfusion(drug=drug, rate=rate))
    if d.impella:
        if d.impella.malpositioned:
            out.append(SetImpella(position="inlet_against_wall"))
        elif d.impella.inlet_proximity > 0:
            out.append(SetImpella(inlet_proximity=d.impella.inlet_proximity))
        r = purge_resistance_for(d.impella.purge_pressure_mmhg)
        if r > 1.0:
            out.append(SetImpellaPurge(purge_resistance=round(r, 2)))
    if d.impella_rp:
        if d.impella_rp.outlet_in_rv:
            out.append(SetImpella(device="impella_rp", position="outlet_in_rv"))
        elif d.impella_rp.inlet_proximity > 0:
            out.append(SetImpella(device="impella_rp", inlet_proximity=d.impella_rp.inlet_proximity))
    if d.heartmate3 and d.heartmate3.outflow_obstruction_severity > 0:
        out.append(InjectFault(fault="hm3_outflow_twist", severity=d.heartmate3.outflow_obstruction_severity))
    return out


def apply_cannulae(sim: MCSSimulation, spec, recirculation: float | None = None) -> None:  # noqa: ANN001 - CannulaConfig
    from app.engine.devices.va_vv_ecmo import Cannula, CannulaSet, DistalPerfusionCannula

    e = sim.ecmo
    assert e is not None
    dpc = spec.distal_perfusion
    e.cannulae = CannulaSet(
        configuration=spec.configuration,
        drainage=Cannula(spec.drainage.site, spec.drainage.size_fr, spec.drainage.tip),
        ret=Cannula(spec.ret.site, spec.ret.size_fr, spec.ret.tip),
        dpc=DistalPerfusionCannula(dpc.present, dpc.size_fr, dpc.patent) if dpc else None,
        tip_separation_cm=spec.tip_separation_cm if spec.tip_separation_cm is not None else 12.0,
        drainage2=Cannula(spec.drainage2.site, spec.drainage2.size_fr, spec.drainage2.tip) if spec.drainage2 else None,
    )
    if recirculation is not None:
        e.base_recirculation = recirculation


def prepare_simulation(sim: MCSSimulation, defn: ScenarioDefinition) -> None:
    """Called by build_simulation before warm-up for definition scenarios."""
    b = defn.patient_baseline
    sim._set_baseline(rhythm=b.native_rhythm)
    sim.gas.params.compliance_ml_cmh2o = b.lung_compliance_ml_cmh2o
    sim.gas.params.recruitable_shunt_fraction = b.recruitable_shunt_fraction
    sim.gas.params.tidal_volume_ml = round(6.0 * defn.synthetic_patient.weight_kg * 0.9, 0)  # ~6 mL/kg PBW
    if b.intubated is not None:
        sim.vent.intubated = b.intubated
    sim.hco3_base = b.baseline_hco3_meq + 0.9 * (b.baseline_lactate_mmol - LACTATE_BASELINE)
    sim.gas.params.hemoglobin = b.hemoglobin_g_dl
    sim.labs.configure(defn.synthetic_patient.weight_kg, defn.synthetic_patient.sex, b.hemoglobin_g_dl, b.platelets_k_ul)
    d = defn.initial_devices
    if d.va_ecmo and sim.ecmo:
        sim.ecmo.return_site = d.va_ecmo.cannulation_site
    if d.vv_ecmo and sim.ecmo:
        sim.ecmo.base_recirculation = d.vv_ecmo.recirculation_fraction
    ecmo_state = d.va_ecmo or d.vv_ecmo
    if ecmo_state is not None and sim.ecmo:
        sim.ecmo.rated_flow_lpm = ecmo_state.oxygenator_rated_flow_lpm
        if getattr(ecmo_state, "parallel_oxygenators", False):
            sim.ecmo.add_parallel_oxygenator()
            sim.ecmo.exchange_remaining_s = 0.0
    if b.metabolic_rate_percent != 100.0:
        sim.gas.params.vo2_ml_min = 2.5 * b.metabolic_rate_percent
        sim.gas.params.vco2_ml_min = 2.0 * b.metabolic_rate_percent
    sim.intra_abdominal_pressure = b.intra_abdominal_pressure_mmhg
    sim.drugs.alpha_resistance = b.catecholamine_resistance
    if b.renal_injury:
        sim.renal.set_injury(b.renal_injury)
    sim.labs.seed_hemolysis(b.plasma_free_hb_mg_dl, b.ldh_u_l)
    # Anticoagulant levels start at the steady state of the running infusion (not from zero).
    sim.labs.anti_xa = 0.028 * defn.initial_devices.active_infusions.heparin
    spec = (d.va_ecmo.cannulae if d.va_ecmo else d.vv_ecmo.cannulae if d.vv_ecmo else None)
    if spec is not None and sim.ecmo:
        apply_cannulae(sim, spec, d.vv_ecmo.recirculation_fraction if d.vv_ecmo and spec.tip_separation_cm is None else None)
    for site in d.chest_tubes:
        sim.chest_tubes[site] = "subxiphoid"
    for cmd in initial_commands(defn):
        sim.apply_command(cmd)


# ------------------------------------------------------------------ runtime
def telemetry_namespace(sim: MCSSimulation, t: float) -> dict[str, Any]:
    """Variables for trigger conditions (see expressions.TELEMETRY_VARIABLES)."""
    h = sim.hemodynamics
    env: dict[str, Any] = dict.fromkeys(TELEMETRY_VARIABLES)
    env["t"] = t
    if h is not None:
        g = sim.gas
        env.update(
            map=h.mean_arterial_pressure, sbp=h.systolic_bp, dbp=h.diastolic_bp, pulse_pressure=h.pulse_pressure,
            hr=h.heart_rate, cvp=h.cvp, pcwp=h.pcwp, pa_mean=h.pa_mean, lvedp=h.lvedp,
            spo2=100 * g.spo2_upper, spo2_lower=100 * g.spo2_lower, svo2=100 * g.svo2,
            co=h.total_systemic_flow, native_co=h.native_cardiac_output, lvef=100 * h.lv_ejection_fraction,
            av_closed=h.aortic_valve_closed, av_opening=h.aortic_valve_opening_ratio, lvedv=h.lvedv, rvedv=sim.cavity_ml[RV][0], lactate=sim.lactate, paco2=g.paco2,
            papi=(h.pa_systolic - h.pa_diastolic) / max(h.cvp, 1.0),
        )
    env["iap"] = sim.intra_abdominal_pressure
    env.update(vsd_flow=sim.vsd_lr_lpm - sim.vsd_rl_lpm, has_ecmo=sim.ecmo is not None, has_impella=sim.impella is not None,
               has_rvad=sim.rvad is not None, has_lv_vent=sim.lv_vent is not None, has_iabp=sim.iabp is not None,
               impella_p=sim.impella.p_level if sim.impella is not None else None, ar_flow=sim.ar_lpm,
               lv_vent_open=sim.lv_vent.open_pct if sim.lv_vent is not None else None)
    if h is not None:
        env["lvot_gradient"] = h.lvot_gradient
    if sim.ecmo:
        e = sim.ecmo
        env.update(ecmo_flow=e.flow_lpm, ecmo_rpm=e.rpm, ecmo_delta_p=e.transmembrane_pressure, recirculation=e.recirculation,
                   ecmo_sweep=e.sweep_lpm, oxygenators=e.oxygenator_count, p_ven=e.mean_inlet)
        g = sim.gas
        if g.pre_oxy_po2 is not None and g.post_oxy_po2 is not None:
            env.update(pre_oxy_sat=100 * saturation(g.pre_oxy_po2), post_oxy_sat=100 * saturation(g.post_oxy_po2))
        if h is not None and e.mode.value == "VV":
            env["ecmo_co_ratio"] = e.flow_lpm / max(h.total_systemic_flow, 0.5)
    if sim.labs.transport is not None:
        lab = sim.labs
        env.update(do2i=lab.transport.do2i, o2er=lab.transport.o2er, hgb=lab.hemoglobin, pfhb=lab.pfhb,
                   platelets=lab.platelets, anti_xa=lab.anti_xa)
    if sim.impella:
        st = sim.impella.status()
        env.update(impella_flow=st.flow_lpm, impella_suction=st.suction)
    rv_support = 0.0
    if sim.impella_rp:
        rv_support += sim.impella_rp.status().flow_lpm
    if sim.rvad is not None:
        rv_support += sim.rvad.flow_lpm
    env["rv_support_flow"] = rv_support
    if sim.hm3:
        st = sim.hm3.status()
        env.update(hm3_flow=st.flow_lpm, hm3_pi=st.pulsatility_index, hm3_power=st.power_w, hm3_speed=st.speed_set_rpm)
    if sim.iabp:
        env["iabp_augmentation"] = sim.iabp.status().diastolic_augmentation
    rates = sim.drugs.rates()
    env.update({d: rates.get(d, 0.0) for d in ("norepinephrine", "epinephrine", "dobutamine", "milrinone", "dopamine", "vasopressin", "nicardipine")})
    env["vis"] = vis_score(rates)
    return env


@dataclass
class _PendingEvent:
    event: Any  # app.models.scenario.ScenarioEvent
    condition: Expression | None
    order: int


def speaking_delay(event: Any) -> float:
    """Seconds between an event and its line: readings changed by the event itself need time to show."""
    if event.callout is None:
        return 0.0
    if event.callout.after_sec is not None:
        return event.callout.after_sec
    live = any(moment is None for _, moment in tokens(event.callout.text))
    return SETTLE_S if event.changes and live else 0.0


@dataclass
class DefinitionRuntime:
    """Fires a definition's timed / conditional events against a running simulation."""

    defn: ScenarioDefinition
    pending: list[_PendingEvent] = field(default_factory=list)
    next_check: float = 0.0
    dilated: bool = False
    #: Readings at the start and at each fired event, for lines that say what a number was before.
    earlier: dict[str, Snapshot] = field(default_factory=dict)
    #: Lines waiting for their event's changes to reach the monitor: (due time, event).
    waiting: list[tuple[float, Any]] = field(default_factory=list)
    remembered: set[str] = field(default_factory=set)  # the readings any line looks back at

    @classmethod
    def create(cls, defn: ScenarioDefinition) -> DefinitionRuntime:
        pend = [
            _PendingEvent(e, compile_expression(e.trigger_condition, TELEMETRY_VARIABLES) if e.trigger_condition else None, i)
            for i, e in enumerate(defn.events)
        ]
        lines = [defn.clinical_vignette, *(e.callout.text for e in defn.events if e.callout)]
        remembered = {key for line in lines for key, moment in tokens(line) if moment is not None}
        return cls(defn, pend, 0.0, defn.patient_baseline.lvef_percent <= DILATED_LVEF_CUTOFF, remembered=remembered)

    def briefing(self, sim: MCSSimulation) -> ScenarioEvent:
        self.earlier[START] = snapshot(sim, self.remembered)
        return ScenarioEvent(at_s=0.0, note="Handoff", command=None, callout_role="nurse",
                             callout=render(self.defn.clinical_vignette, sim, self.earlier))

    def next_stop(self, elapsed: float) -> float | None:
        """Earliest elapsed time at which an event could fire (timed fire or next condition check)."""
        times = [due for due, _ in self.waiting]
        for p in self.pending:
            t = p.event.trigger_time_sec
            if p.condition is None:
                times.append(t)
            else:
                start = max(t or 0.0, self.next_check)
                times.append(start)
        return min(times) if times else None

    def due(self, sim: MCSSimulation, elapsed: float) -> list[ScenarioEvent]:
        tol = sim.dt  # the integrator stops within half a step of the requested time
        fired: list[ScenarioEvent] = []
        env: dict[str, Any] | None = None
        checked = False
        for item in [w for w in self.waiting if w[0] <= elapsed + tol]:
            self.waiting.remove(item)
            # "it was X" in a later line means what this line reported, so the snapshot belongs to the
            # moment it is spoken, not to the moment the change was applied a few seconds earlier.
            self.earlier[item[1].id] = snapshot(sim, self.remembered)
            line = self.say(sim, item[1], elapsed)
            if line.callout:
                fired.append(line)
        for p in list(self.pending):
            t = p.event.trigger_time_sec
            if p.condition is None:
                if t is not None and t <= elapsed + tol:
                    self.pending.remove(p)
                    fired.extend(self.fire(sim, p.event, elapsed))
                continue
            if (t is not None and elapsed + tol < t) or elapsed + tol < self.next_check:
                continue
            checked = True
            env = env or telemetry_namespace(sim, elapsed)
            if p.condition.evaluate(env):
                self.pending.remove(p)
                fired.extend(self.fire(sim, p.event, elapsed))
        if checked:
            self.next_check = (math.floor((elapsed + tol) / CONDITION_CHECK_S) + 1) * CONDITION_CHECK_S
        return fired

    def say(self, sim: MCSSimulation, event: Any, elapsed: float) -> ScenarioEvent:
        """The event's line with the readings on the screens right now (callout None: nothing left to report)."""
        return ScenarioEvent(at_s=round(elapsed, 3), note=event.description, command=None, callout_role=event.callout.role,
                             callout=render(event.callout.text, sim, self.earlier))

    def fire(self, sim: MCSSimulation, event: Any, elapsed: float) -> list[ScenarioEvent]:
        delay = speaking_delay(event)
        if delay > 0.0:
            self.waiting.append((elapsed + delay, event))
        commands: list[Command] = []
        skipped: list[str] = []
        for change in event.changes:
            try:
                cmds = self.commands_for(sim, change)
                for c in cmds:
                    sim.apply_command(c)
                commands.extend(cmds)
            except (ValueError, ValidationError):
                skipped.append(change.parameter)
        note = event.description + (f" (not applied: {', '.join(skipped)}, device no longer in place)" if skipped else "")
        role = event.callout.role if event.callout else None
        text = None
        if event.callout and delay == 0.0:
            text = self.say(sim, event, elapsed).callout
        if delay == 0.0:
            self.earlier[event.id] = snapshot(sim, self.remembered)
        if not commands:
            return [ScenarioEvent(at_s=round(elapsed, 3), note=note, command=None, callout_role=role, callout=text)]
        out = []
        for i, c in enumerate(commands):
            first = i == 0
            out.append(ScenarioEvent(at_s=round(elapsed, 3), note=note, command=c,
                                     callout_role=role if first else None, callout=text if first else None))
        return out

    # ------------------------------------------------------------ change -> commands
    def commands_for(self, sim: MCSSimulation, ch: ParameterChange) -> list[Command]:
        p = sim.baseline_params
        g = sim.gas.params

        def new(current: float) -> float:
            v = float(ch.value)  # type: ignore[arg-type]
            if ch.operation == "add":
                return current + v
            if ch.operation == "percent":
                return current * (1.0 + v / 100.0)
            return v

        match ch.parameter:
            case "heart_rate_bpm":
                return [SetPatient(heart_rate=_clamp(new(p.heart_rate), 20, 220))]
            case "lvef_percent":
                ef = _clamp(new(lvef_for(p.lv.ees, self.dilated)), 3, 75)
                return [SetPatient(lv_contractility=lv_ees_for(ef, self.dilated))]
            case "rvef_percent":
                ef = _clamp(new(rvef_for(p.rv.ees)), 5, 70)
                return [SetPatient(rv_contractility=rv_ees_for(ef))]
            case "svr_dynes":
                return [SetPatient(svr=_clamp(dynes_to_engine(new(p.svr * DYNES_PER_ENGINE_R)), 0.05, 5))]
            case "pvr_dynes":
                return [SetPatient(pvr=_clamp(dynes_to_engine(new(p.pvr * DYNES_PER_ENGINE_R)), 0.01, 2))]
            case "structural_mr":
                return [SetPatient(structural_mr=float(ch.value))]  # type: ignore[arg-type]
            case "catecholamine_resistance":
                return [SetPatient(catecholamine_resistance=_clamp(new(sim.drugs.alpha_resistance), 0.0, 1.0))]
            case "aortic_regurgitation":
                return [SetPatient(aortic_regurgitation=float(ch.value))]  # type: ignore[arg-type]
            case "lvot_obstruction":
                return [SetPatient(lvot_obstruction=float(ch.value))]  # type: ignore[arg-type]
            case "vsd_severity":
                return [SetPatient(vsd_severity=float(ch.value))]  # type: ignore[arg-type]
            case "start_va_ecmo_rpm":
                rpm = _clamp(float(ch.value), 1000, 5000)  # type: ignore[arg-type]
                return [SetECMO(rpm=rpm)] if sim.ecmo is not None else [InitiateECMO(mode="VA", rpm=rpm)]
            case "start_impella_p_level":
                lvl = int(_clamp(float(ch.value), 0, 9))  # type: ignore[arg-type]
                return [SetImpella(p_level=lvl)] if sim.impella is not None else [InsertImpella(model="CP", p_level=lvl)]
            case "start_impella55_p_level":
                lvl = int(_clamp(float(ch.value), 0, 9))  # type: ignore[arg-type]
                if sim.impella is not None and sim.impella.model.value == "5.5":
                    return [SetImpella(p_level=lvl)]
                out: list[Command] = [RemoveDevice(device="impella")] if sim.impella is not None else []
                return [*out, InsertImpella(model="5.5", p_level=lvl)]
            case "impella_p_level":
                if sim.impella is None:
                    return []  # the team took it out before this stage
                return [SetImpella(p_level=int(_clamp(new(sim.impella.p_level), 0, 9)))]
            case "start_rvad_rpm":
                rpm = _clamp(float(ch.value), 1000, 5500)  # type: ignore[arg-type]
                if sim.rvad is not None:
                    return [SetTemporaryVAD(vad="rvad", speed_rpm=rpm)]
                if sim.impella_rp is not None:
                    return []  # the team already supports the RV with an Impella RP
                return [InsertTemporaryVAD(config="RVAD", speed_rpm=rpm)]
            case "rvad_rpm":
                if sim.rvad is None:
                    return []
                return [SetTemporaryVAD(vad="rvad", speed_rpm=_clamp(new(sim.rvad.speed_set), 0, 5500))]
            case "start_lv_vent_open_pct":
                pct = _clamp(float(ch.value), 0, 100)  # type: ignore[arg-type]
                if sim.lv_vent is not None:
                    return [SetLVVent(open_pct=pct)]
                if sim.ecmo is None:
                    return []
                return [InsertLVVent(site="rspv_lv", size_fr=20, open_pct=pct)]
            case "lv_vent_open_pct":
                if sim.lv_vent is None:
                    return []
                return [SetLVVent(open_pct=_clamp(new(sim.lv_vent.open_pct), 0, 100))]
            case "start_iabp":
                return [InsertIABP()] if ch.value is True and sim.iabp is None else []
            case "remove_device":
                return [RemoveDevice(device=ch.value)] if getattr(sim, str(ch.value), None) is not None else []  # type: ignore[arg-type]
            case "pericardial_pressure_mmhg":
                return [SetPatient(pericardial_pressure=_clamp(new(p.pericardial_pressure), 0, 40))]
            case "shunt_fraction":
                return [SetPatient(shunt_fraction=_clamp(new(g.shunt_fraction), 0, 0.95))]
            case "vent_fio2":
                return [SetPatient(ventilator_fio2=_clamp(new(g.fio2), 0.21, 1.0))]
            case "vent_peep_cmh2o":
                return [SetPatient(peep=_clamp(new(g.peep), 0, 24))]
            case "native_rhythm":
                return [SetPatient(rhythm=ch.value)]  # type: ignore[arg-type]
            case "metabolic_rate_percent":
                return [SetPatient(metabolic_rate=_clamp(new(g.vo2_ml_min / 2.5) / 100.0, 0.5, 2.5))]
            case "hemoglobin_g_dl":
                return [SetPatient(hemoglobin_g_dl=_clamp(new(sim.labs.hemoglobin), 4, 18))]
            case "vent_rate_bpm":
                return [SetVentilator(rate=_clamp(new(sim.vent.settings.rate), 4, 40))]
            case "vent_tidal_volume_ml":
                return [SetVentilator(tidal_volume_ml=_clamp(new(sim.vent.settings.tidal_volume_ml), 150, 900))]
            case "blood_volume_ml":
                current = sim.circ.total_volume
                delta = new(current) - current
                return [GiveVolume(ml=round(delta, 1))] if abs(delta) >= 1 else []
            case "ecmo_delta_p":
                if sim.ecmo is None:
                    raise ValueError("no ECMO")
                target = new(sim.ecmo.transmembrane_pressure)
                return [InjectFault(fault="ecmo_membrane_clot", severity=membrane_clot_for(sim, target))]
            case "oxygenator_thrombosis_delta_p":
                if sim.ecmo is None:
                    raise ValueError("no ECMO")
                target = new(sim.ecmo.transmembrane_pressure)
                return [InjectFault(fault="oxygenator_thrombosis", severity=membrane_clot_for(sim, target, attr="oxygenator_thrombus"))]
            case "oxygenator_thrombosis":
                return [InjectFault(fault="oxygenator_thrombosis", severity=float(ch.value))]  # type: ignore[arg-type]
            case "oxygenator_co2_failure":
                return [InjectFault(fault="oxygenator_co2_failure", severity=float(ch.value))]  # type: ignore[arg-type]
            case "sweep_delivery_loss":
                return [InjectFault(fault="sweep_delivery_failure", severity=float(ch.value))]  # type: ignore[arg-type]
            case "lactate_mmol":
                sim.lactate = _clamp(new(sim.lactate if sim.lactate is not None else 1.0), 0.5, 20)
                return []
            case "lv_edv_ml" | "rv_edv_ml":
                sim.chambers.steer(sim, ch.parameter[:2], float(ch.value))  # type: ignore[arg-type]
                return []
            case "renal_injury":
                sim.renal.set_injury(_clamp(new(sim.renal.injury), 0.0, 0.95))
                return []
            case "intra_abdominal_pressure_mmhg":
                sim.intra_abdominal_pressure = _clamp(new(sim.intra_abdominal_pressure), 0, 40)
                return []
            case "ecmo_rpm":
                if sim.ecmo is None:
                    raise ValueError("no ECMO")
                return [SetECMO(rpm=_clamp(new(sim.ecmo.rpm), 1000, 5000))]
            case ("heparin_units_kg_hr" | "norepinephrine_mcg_kg_min" | "vasopressin_units_min" | "dobutamine_mcg_kg_min"
                  | "epinephrine_mcg_kg_min" | "milrinone_mcg_kg_min" | "dopamine_mcg_kg_min" | "furosemide_mg_hr"
                  | "nicardipine_mg_hr"):
                from app.engine.pharmacology import MAX_DOSE, Drug as _Drug

                drug = _Drug(ch.parameter.split("_")[0])
                return [SetInfusion(drug=drug.value, rate=_clamp(new(sim.drugs.infusions[drug].rate), 0, MAX_DOSE[drug]))]
            case "vv_recirculation_fraction":
                if sim.ecmo is None:
                    raise ValueError("no ECMO")
                r = _clamp(new(sim.ecmo.base_recirculation), 0.05, 0.35)
                return [InjectFault(fault="vv_cannula_malposition", severity=round((r - 0.05) / 0.30, 3))]
            case "impella_position":
                if sim.impella is None:
                    raise ValueError("no microaxial pump")
                return [SetImpella(position=str(ch.value))]  # type: ignore[arg-type]
            case "impella_inlet_proximity":
                if sim.impella is None:
                    raise ValueError("no microaxial pump")
                return [SetImpella(inlet_proximity=_clamp(new(sim.impella.inlet_proximity), 0.0, 1.0))]
            case "start_impella_rp_p_level":
                lvl = int(_clamp(float(ch.value), 0, 9))  # type: ignore[arg-type]
                if sim.impella_rp is not None:
                    return [SetImpella(device="impella_rp", p_level=lvl)]
                if sim.rvad is not None:
                    return []  # the team already supports the RV with a surgical RVAD
                return [InsertImpella(model="RP", p_level=lvl)]
            case "impella_rp_p_level":
                if sim.impella_rp is None:
                    return []  # the team took it out before this stage
                return [SetImpella(device="impella_rp", p_level=int(_clamp(new(sim.impella_rp.p_level), 0, 9)))]
            case "impella_rp_position":
                if sim.impella_rp is None:
                    raise ValueError("no right-sided microaxial pump")
                return [SetImpella(device="impella_rp", position=str(ch.value))]  # type: ignore[arg-type]
            case "impella_rp_inlet_proximity":
                if sim.impella_rp is None:
                    raise ValueError("no right-sided microaxial pump")
                return [SetImpella(device="impella_rp", inlet_proximity=_clamp(new(sim.impella_rp.inlet_proximity), 0.0, 1.0))]
            case "impella_thrombosis":
                if sim.impella is None:
                    raise ValueError("no microaxial pump")
                return [InjectFault(fault="impella_thrombosis", severity=float(ch.value))]  # type: ignore[arg-type]
            case "impella_malpositioned":
                return [SetImpella(position="inlet_against_wall" if ch.value else "correct")]
            case "impella_purge_pressure_mmhg":
                if sim.impella is None:
                    raise ValueError("no microaxial pump")
                target = _clamp(new(sim.impella.purge_pressure), 150, 1500)
                return [SetImpellaPurge(purge_resistance=round(purge_resistance_for(target, sim.impella.purge_dextrose_percent), 2))]
            case "iabp_helium_leak":
                return [InjectFault(fault="iabp_helium_leak", severity=1.0 if ch.value else 0.0)]
            case "iabp_position":
                if sim.iabp is None:
                    raise ValueError("no IABP")
                return [SetIABP(position=str(ch.value))]  # type: ignore[arg-type]
            case "iabp_balloon_volume_ml":
                if sim.iabp is None:
                    raise ValueError("no IABP")
                return [SetIABP(balloon_volume_ml=int(ch.value))]  # type: ignore[arg-type]
            case "iabp_trigger_loss":
                return [InjectFault(fault="iabp_trigger_loss", severity=1.0 if ch.value else 0.0)]
            case "iabp_inflation_offset_ms":
                if sim.iabp is None:
                    raise ValueError("no IABP")
                return [SetIABP(inflate_offset_ms=_clamp(new(sim.iabp.inflate_offset_s * 1000.0), -250, 250))]
            case "iabp_deflation_offset_ms":
                if sim.iabp is None:
                    raise ValueError("no IABP")
                return [SetIABP(deflate_offset_ms=_clamp(new(sim.iabp.deflate_offset_s * 1000.0), -400, 250))]
            case "hm3_outflow_obstruction":
                return [InjectFault(fault="hm3_outflow_twist", severity=float(ch.value))]  # type: ignore[arg-type]
            case "rvad_thrombosis" | "temp_lvad_thrombosis":
                vad = sim.rvad if ch.parameter == "rvad_thrombosis" else sim.temp_lvad
                if vad is None:
                    raise ValueError(f"no temporary {'RVAD' if ch.parameter == 'rvad_thrombosis' else 'LVAD'}")
                fault = "rvad_circuit_thrombus" if ch.parameter == "rvad_thrombosis" else "temp_lvad_circuit_thrombus"
                return [InjectFault(fault=fault, severity=float(ch.value))]  # type: ignore[arg-type]
            case "hm3_thrombosis":
                return [InjectFault(fault="hm3_thrombosis", severity=float(ch.value))]  # type: ignore[arg-type]
            case "hit_onset":
                return [InjectFault(fault="hit", severity=1.0 if ch.value else 0.0)]
            case "hm3_driveline_disconnect":
                if ch.value:
                    return [InjectFault(fault="hm3_driveline_disconnect", severity=1.0)]
                return [SetHeartMate3(reconnect_driveline=True)]
        raise ValueError(f"Unsupported parameter {ch.parameter}")  # pragma: no cover - Literal is exhaustive


# ------------------------------------------------------------------ load / list
def is_definition(data: dict) -> bool:
    return isinstance(data, dict) and "scenario_id" in data


def load_definition(scenario_id: str, directory: Path = SCENARIO_DIR) -> ScenarioDefinition | None:
    """The ScenarioDefinition behind a scenario file, or None for older-format / missing files."""
    path = directory / f"{scenario_id}.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text())
    if not is_definition(data):
        return None
    defn = ScenarioDefinition.model_validate(data)
    if defn.scenario_id != path.stem:
        raise ValueError(f"{path.name}: scenario_id '{defn.scenario_id}' does not match the file name")
    return defn


def scenario_catalog(directory: Path = SCENARIO_DIR) -> list[dict[str, Any]]:
    """Everything the Scenario Selector needs. Files that fail validation are skipped (and reported)."""
    out: list[dict[str, Any]] = []
    for sid in list_scenarios(directory):
        try:
            sc = load_scenario(sid, directory)
        except (ValueError, ValidationError, OSError) as exc:
            out.append({"id": sid, "title": sid, "valid": False, "error": str(exc).splitlines()[0][:200]})
            continue
        d = sc.devices
        devices = [name for name, on in (
            ("VA-ECMO" if d.ecmo and d.ecmo.mode == "VA" else "VV-ECMO", d.ecmo is not None),
            (("Surgical microaxial pump" if d.impella and d.impella.model == "5.5" else "Percutaneous microaxial pump"), d.impella is not None),
            ("IABP", d.iabp is not None), ("Durable LVAD", d.heartmate3 is not None),
            ("Right-sided microaxial pump", d.impella_rp is not None), ("Temporary RVAD", d.temporary_rvad is not None),
            ("Temporary LVAD", d.temporary_lvad is not None and d.temporary_lvad.cannula != "LA_FA_Transseptal"),
            ("Percutaneous LA-FA VAD", d.temporary_lvad is not None and d.temporary_lvad.cannula == "LA_FA_Transseptal"),
            ("Temporary pacemaker" + (" (transvenous)" if d.pacemaker and d.pacemaker.lead_type == "transvenous" else " (epicardial)"), d.pacemaker is not None)) if on]
        defn = sc.definition
        out.append({
            "id": sid,
            "title": sc.title,
            "valid": True,
            "format": "definition" if defn else "legacy",
            "difficulty": defn.difficulty if defn else None,
            "estimated_duration_min": defn.estimated_duration_min if defn else None,
            "devices": devices,
            "learning_objectives": sc.learning_objectives,
            "patient": {"age_years": sc.identity.age_years, "sex": sc.identity.sex, "weight_kg": sc.identity.weight_kg},
            "case_summary": sc.case_summary.model_dump() if sc.case_summary else None,
            **library_tags(sid, devices, defn.difficulty if defn else None),
        })
    return out


# ------------------------------------------------------------------ physics dry run
@dataclass
class PhysicsReport:
    ok: bool
    errors: list[str]
    warnings: list[str]
    at_t5: dict[str, float | None]
    ranges: dict[str, tuple[float, float]]
    achieved: dict[str, float | None]
    events_fired: list[str]

    def as_text(self) -> str:
        lines = [f"Physics dry run: {'PASS' if self.ok else 'FAIL'}"]
        lines += [f"  ERROR: {e}" for e in self.errors]
        lines += [f"  warning: {w}" for w in self.warnings]
        if self.at_t5:
            lines.append("  T+00:05: " + ", ".join(f"{k} {v:.1f}" if v is not None else f"{k} n/a" for k, v in self.at_t5.items()))
        if self.ranges:
            lines.append("  0-60 s ranges: " + ", ".join(f"{k} {lo:.0f}-{hi:.0f}" for k, (lo, hi) in self.ranges.items()))
        return "\n".join(lines)


def _finite(*values: float | None) -> bool:
    return all(v is None or math.isfinite(v) for v in values)


def validate_scenario_physics(
    scenario: ScenarioDefinition, duration_s: float = 60.0, raise_on_error: bool = True
) -> PhysicsReport:
    """Accelerated headless dry run: warm-up, then ``duration_s`` with events, checked every second.

    Errors (scenario rejected): exceptions or non-finite values anywhere; MAP <= 0 at any time;
    at T+00:05 SpO2 > 100% or < 20%, or no completed heartbeat. Warnings are reported but allowed.
    """
    errors: list[str] = []
    warnings: list[str] = []
    at_t5: dict[str, float | None] = {}
    series: dict[str, list[float]] = {"map": [], "spo2": [], "co": [], "cvp": [], "pcwp": []}
    fired: list[str] = []
    runner: ScenarioRunner | None = None
    try:
        runner = build_simulation(compile_definition(scenario))
        sim = runner.sim
        for second in range(1, int(duration_s) + 1):
            runner.run(1.0)
            h = sim.hemodynamics
            g = sim.gas
            if h is None:
                if second == 5:
                    errors.append("no completed heartbeat by T+00:05 (heart rate too low or circulation stalled)")
                continue
            vals = {"map": h.mean_arterial_pressure, "spo2": 100 * g.spo2_upper, "spo2_lower": 100 * g.spo2_lower,
                    "co": h.total_systemic_flow, "cvp": h.cvp, "pcwp": h.pcwp, "hr": h.heart_rate,
                    "lvef": 100 * h.lv_ejection_fraction, "lactate": sim.lactate}
            if not _finite(*vals.values(), *sim.circ.v):
                errors.append(f"non-finite state at T+{second:02d} s (NaN/inf in pressures, volumes or gases)")
                break
            for k, values in series.items():
                values.append(vals[k])
            if h.mean_arterial_pressure <= 0:
                errors.append(f"MAP {h.mean_arterial_pressure:.1f} mmHg at T+{second} s (must stay > 0)")
                break
            if min(sim.circ.v) < -1.0:
                errors.append(f"negative compartment volume at T+{second} s (blood volume too low for this circulation)")
                break
            if second == 5:
                at_t5 = {k: (round(v, 1) if v is not None else None) for k, v in vals.items()}
                if vals["spo2"] > 100.0 + 1e-6 or vals["spo2"] < 20.0:
                    errors.append(f"SpO2 {vals['spo2']:.1f}% at T+00:05 (must be within 20-100%)")
                if vals["map"] < 35:
                    warnings.append(f"MAP {vals['map']:.0f} mmHg at T+00:05: patient starts peri-arrest; intended?")
                if vals["co"] < 1.5:
                    warnings.append(f"total flow {vals['co']:.1f} L/min at T+00:05: profound low-output state")
        fired = sorted({e.note for e in runner.fired})
    except (ValueError, ArithmeticError, ValidationError) as exc:
        errors.append(f"simulation failed: {type(exc).__name__}: {str(exc).splitlines()[0][:200]}")
    achieved: dict[str, float | None] = {}
    if runner is not None and runner.sim.hemodynamics is not None and not errors:
        b = scenario.patient_baseline
        achieved = {"lvef_percent": at_t5.get("lvef"), "map": at_t5.get("map"), "spo2": at_t5.get("spo2")}
        lvef = at_t5.get("lvef")
        if lvef is not None and abs(lvef - b.lvef_percent) > 15 and not scenario.initial_devices.va_ecmo and not scenario.initial_devices.heartmate3:
            warnings.append(f"monitor LVEF {lvef:.0f}% vs requested {b.lvef_percent:.0f}% (loading conditions differ from the reference)")
    for e in scenario.events:
        if e.trigger_time_sec is not None and e.trigger_time_sec <= duration_s and e.trigger_condition is None and e.description not in fired and not errors:
            warnings.append(f"event '{e.id}' did not fire in the dry run")
    ranges = {k: (min(v), max(v)) for k, v in series.items() if v}
    report = PhysicsReport(ok=not errors, errors=errors, warnings=warnings, at_t5=at_t5, ranges=ranges,
                           achieved=achieved, events_fired=fired)
    if errors and raise_on_error:
        raise ScenarioPhysicsError(errors, report)
    return report


# ------------------------------------------------------------------ save
def unique_scenario_id(base: str, directory: Path = SCENARIO_DIR) -> str:
    if not (directory / f"{base}.json").exists():
        return base
    n = 2
    while (directory / f"{base}_{n}.json").exists():
        n += 1
    return f"{base}_{n}"


def save_scenario(
    scenario: ScenarioDefinition, directory: Path = SCENARIO_DIR, overwrite: bool = False, validate: bool = True
) -> Path:
    """Physics-check (unless validate=False) and write ``{scenario_id}.json``. Returns the path."""
    path = directory / f"{scenario.scenario_id}.json"
    if path.exists() and not overwrite:
        raise FileExistsError(f"{path.name} already exists (pass overwrite=True or choose another scenario_id)")
    if validate:
        validate_scenario_physics(scenario)
    directory.mkdir(parents=True, exist_ok=True)
    path.write_text(scenario.model_dump_json(indent=2, exclude_none=True) + "\n")
    return path
