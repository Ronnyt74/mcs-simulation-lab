"""Closed-loop coupling of the patient circulation with mechanical support devices.

Every integration step (default 0.5 ms):
1. IABP balloon volume is updated (it displaces volume inside the aorta).
2. Compartment pressures are read from the physiology backend.
3. Each device computes its instantaneous flow from those pressures (and LV
   volume, for inlet suction): Microaxial pump and durable LVAD move blood LV -> aorta,
   VA-ECMO moves it systemic veins -> aorta, VV-ECMO is volume-neutral.
4. The backend integrates native + device flows. Blood volume is conserved.

At each beat boundary, beat metrics (MAP, LVEDP, PCWP, aortic valve opening,
...) are computed, devices update their beat statistics/alarms, and gas exchange
(including Harlequin physiology and VV recirculation) is updated.

Nothing here is scripted: device interactions such as LV distension on VA-ECMO
or VA-ECMO + microaxial pump unloading emerge from the pressure-flow equations.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import replace

from app.engine.arterial_waveform import NEUTRAL, ArterialLineShaper, ArterialMorphology, central_aortic_line
from app.engine.circulation import LA, LV, PA, PACED_BEAT_CONTRACTILITY, RA, RV, CirculationParams, ExternalFlows
from app.engine.chamber_size import ChamberSize, smoke_density
from app.engine.cxr import CXR_TURNAROUND_S, CXRTracker, cxr_findings
from app.engine import ecg12
from app.models.ecg import ECGSubstrate
from app.engine.devices.crrt import CIRCUIT_VOLUME_ML, CRRT
from app.engine.devices.heartmate3 import HeartMate3
from app.engine.devices.iabp import IABP
from app.engine.devices.impella import Impella, ImpellaModel, ImpellaPosition
from app.engine.devices.temporary_pacemaker import TemporaryPacemaker
from app.engine.devices.surgical_vent import INSERT_CLOSED_CHEST_S, INSERT_OPEN_CHEST_S, SurgicalVent
from app.engine.devices.percutaneous_lvad import PercutaneousLAFAVAD
from app.engine.devices.temporary_vad import TemporaryVAD
from app.engine.devices.va_vv_ecmo import CHATTER_PVEN, CAVITATION_PVEN, ECMOCircuit, ECMOCircuitParams, ECMOMode, aortic_watershed
from app.engine.pharmacology import DOSE_DEFAULT, DoseDrug, Drug, Pharmacology
from app.engine.labs_and_oxygenation import PRODUCT_ML, LabEngine, LabReport
from app.engine.hemodynamic_profile import compute_profile
from app.engine.pv_loop import PVLoopRecorder
from app.engine.devices.ecmo_cannulation import describe_timing, plan_cannula_change
from app.engine.oxygenation import GasExchange, GasExchangeInputs, RespiratoryParams, content, po2_from_content, saturation
from app.engine.renal import FLUID_TIME_SCALE, RenalModel
from app.engine.pulse_wrapper import PhysiologyBackend, create_physiology_backend
from app.engine.ventilator import LungMechanics, VentilatorModel, VentSettings
from app.models.commands import (
    AdjustCannula,
    ChangeCannula,
    BedsideCare,
    AdministerBolus,
    EcmoCircuitAction,
    Command,
    DrawABG,
    GiveVolume,
    InsertIABP,
    ChestTube,
    ConnectPacemaker,
    PacemakerAction,
    SetPacemaker,
    InsertImpella,
    InitiateECMO,
    SetInfusion,
    InjectFault,
    OrderCXR,
    OrderECG,
    SetMonitorLead,
    OrderLabPanel,
    SetECMO,
    RemoveDevice,
    SetHeartMate3,
    SetIABP,
    SetImpella,
    SetImpellaPurge,
    SetTemporaryVAD,
    InsertTemporaryVAD,
    InsertLVVent,
    SetLVVent,
    RelieveTamponade,
    SetPatient,
    SetVentilator,
    TransfuseBloodProduct,
    StartCRRT,
    SetCRRT,
    CRRTAction,
    AdministerDiuretic,
    AdministerDrugDose,
)
from app.models.telemetry import (
    Alarm,
    AlarmPriority,
    BloodGas,
    CannulaeOut,
    CannulaProcedureOut,
    CannulaOut,
    CircuitNodes,
    CRRTLimb,
    CXRFindings,
    CXRStudy,
    ECGStudy,
    DistalPerfusionOut,
    ECMOCircuitMap,
    MixingZone,
    Hemodynamics,
    LabReportOut,
    LabsLive,
    Oxygenation,
    TelemetryFrame,
    TemporaryVADStatus,
    Ventilator,
    Vitals,
    WaveformChunk,
)

ML_S_TO_LPM = 60.0 / 1000.0
AV_OPEN_FLOW_THRESHOLD = 1.0  # mL/s
STASIS_BEATS = 3
AV_RATIO_BEATS = 15  # beats over which the share of beats with an open aortic valve is counted
SMOKE_TAU_S = 5.0
ASYSTOLE_S = 4.0  # no ventricular beat for this long: monitor heart rate 0, asystole alarm
TAMPONADE_RELIEF_DELAY_S = 60.0  # set-up time before a re-exploration / drain relieves tamponade
BASE_AIRWAY_RESISTANCE = 8.0  # cmH2O/L/s, patient airways below the tube without bronchospasm
BRONCHODILATOR_TAU_S = 60.0  # inline MDI: resistance eases over ~1-3 min
BRONCHODILATOR_WINDOW_S = 600.0
BRONCHODILATOR_RESIDUAL = 0.35  # share of the bronchospasm left after one dose (a second dose relieves more)
CRYSTALLOID_RETAINED_FRACTION = 0.3  # fraction of a crystalloid bolus that stays intravascular
CRYSTALLOID_REDISTRIBUTION_TAU_S = 600.0
# Lactate: steady state rises once O2 extraction exceeds ~35% (supply-dependent VO2).
LACTATE_BASELINE = 1.0  # mmol/L
LACTATE_RISE_TAU_S = 300.0
LACTATE_CLEAR_TAU_S = 900.0
LACTATE_CLEAR_TAU_HYPOTENSIVE_S = 1800.0  # hepatic clearance slows while MAP < 65
# Transcapillary refill after haemorrhage: a share of the lost volume returns as cell-free plasma.
REFILL_FRACTION = 0.3
REFILL_TAU_S = 900.0
# Intra-abdominal pressure (bladder pressure, mmHg)
CHEMO_PACO2_ONSET = 50.0  # mmHg: hypercapnic acidaemia only (shock acidosis has its own scripted response)
CHEMO_PH_ONSET = 7.32
CHEMO_HR_PER_PH = 100.0  # bpm per pH unit (pH 7.15 -> about +17)
CHEMO_HR_MAX = 35.0
CHEMO_TAU_S = 45.0
CHEMO_SETTLE_S = 3.0  # gas exchange settles in the first seconds; the reference pH is taken after that
IAP_NORMAL = 7.0
IAP_COLLAPSE_GAIN = 0.8  # mmHg added to the femoral drainage vein's collapse pressure per mmHg of IAP above normal
IAP_FLUID_THRESHOLD = 15.0  # above this, crystalloid raises IAP (gut-wall oedema, ascites)
IAP_PER_LITRE_FLUID = 6.0
CARE_TAU_S = 120.0  # bedside care (cooling, sedation, paralysis) takes effect over a few minutes


def steady_state_lactate(o2_extraction: float) -> float:
    return min(20.0, LACTATE_BASELINE + 40.0 * max(0.0, o2_extraction - 0.35) ** 1.5)


def dicrotic_notch(tau: float, amplitude: float, wave_scale: float = 1.0) -> float:
    """Arterial-line incisura and dicrotic wave after aortic valve closure (mmHg added to the trace).

    The aortic root compartment gives the trace its own fall from peak systole to valve closure, but the
    model has no backflow through the valve, so the incisura itself (the brief reverse flow that shuts
    it) and the reflected dicrotic wave are added to the displayed arterial waveform, scaled by how
    briskly the ventricle ejected. No ejection (closed valve on full VA-ECMO / LVAD) = no notch.
    """
    if tau < 0.0 or tau > 0.35 or amplitude <= 0.0:
        return 0.0
    onset = 1.0 - math.exp(-tau / 0.004)
    dip = -math.exp(-(((tau - 0.016) / 0.011) ** 2))
    wave = 0.55 * wave_scale * math.exp(-(((tau - 0.065) / 0.035) ** 2))
    return amplitude * onset * (dip + wave)


NOTCH_MMHG_PER_ML_S = 0.016  # incisura depth per mL/s of peak aortic flow (~6 mmHg in a healthy heart)
NOTCH_MAX_MMHG = 9.0
AR_MAX_CONDUCTANCE = 4.0  # mL/s/mmHg diastolic aorta-to-LV leak at severity 1 (torrential)
VSD_MAX_CONDUCTANCE = 8.0  # mL/s/mmHg through a very large (severity 1) post-infarct septal rupture


def ar_resistance(severity: float) -> float | None:
    """Aortic regurgitation severity (0-1) -> regurgitant-orifice resistance (None = competent valve)."""
    return None if severity <= 0.0 else 1.0 / (AR_MAX_CONDUCTANCE * severity)


class _BeatAccumulator:
    __slots__ = (
        "t", "sa_sum", "sa_max", "sa_min", "sv_sum", "pa_sum", "pa_max", "pa_min", "pv_sum",
        "lv_pmax", "lv_vmin", "av_volume", "av_open_t", "notch_t", "pulmonic_volume",
        "systemic_volume", "lv_out_volume", "edp", "edv", "pa_device_volume", "aortic_peak",
        "disp_max", "disp_min", "vsd_lr", "vsd_rl", "ar_volume", "ejection_art_max", "lv_washout", "lv_vmax", "rv_vmax", "rv_vmin",
    )

    def __init__(self) -> None:
        self.t = 0.0
        self.sa_sum = 0.0
        self.sa_max = float("-inf")
        self.sa_min = float("inf")
        self.sv_sum = 0.0
        self.pa_sum = 0.0
        self.pa_max = float("-inf")
        self.pa_min = float("inf")
        self.pv_sum = 0.0
        self.lv_pmax = float("-inf")
        self.lv_vmin = float("inf")
        self.av_volume = 0.0
        self.av_open_t = 0.0
        self.notch_t: float | None = None
        self.pulmonic_volume = 0.0
        self.systemic_volume = 0.0
        self.lv_out_volume = 0.0
        self.pa_device_volume = 0.0  # RA -> PA pumped by an Impella RP / temporary RVAD
        self.aortic_peak = 0.0  # peak forward aortic valve flow this beat, mL/s
        self.disp_max = float("-inf")  # displayed arterial-line trace (what the monitor reads SBP/DBP from)
        self.disp_min = float("inf")
        self.vsd_lr = 0.0  # mL through a VSD this beat, left-to-right
        self.vsd_rl = 0.0  # and right-to-left
        self.ar_volume = 0.0  # mL regurgitated aorta -> LV this beat
        self.ejection_art_max = float("-inf")  # peak arterial pressure while the aortic valve is open (native systole)
        self.lv_vmax = self.rv_vmax = float("-inf")
        self.rv_vmin = float("inf")
        self.lv_washout = 0.0  # mL leaving the LV forward (valve, LV devices) or across a septal defect: what renews the cavity
        self.edp: float | None = None
        self.edv: float | None = None


class MCSSimulation:
    def __init__(
        self,
        circulation: CirculationParams | None = None,
        respiratory: RespiratoryParams | None = None,
        dt: float = 0.0005,
        waveform_rate_hz: float = 125.0,
        backend: str = "lumped",
    ) -> None:
        self.dt = dt
        self.circ: PhysiologyBackend = create_physiology_backend(circulation, backend)  # type: ignore[arg-type]
        self.gas = GasExchange(respiratory)
        self.baseline_params = self.circ.params  # patient's own physiology, before drug effects
        self.drugs = Pharmacology()
        self._crystalloid_excess_ml = 0.0
        self.lactate: float | None = None  # mmol/L, set at the first completed beat
        self.chambers = ChamberSize()  # slow LV / RV size changes, intermittent aortic valve opening (scenario rooms)
        self.cavity_ml: dict[int, tuple[float, float]] = {}  # chamber -> (largest, smallest) volume over the last beat
        self._av_opened: deque[bool] = deque(maxlen=AV_RATIO_BEATS)
        self._lv_smoke = 0.0
        self.vsd_lr_lpm = 0.0  # beat-averaged ventricular septal defect flow (post-MI VSR)
        self.vsd_rl_lpm = 0.0
        self.ar_lpm = 0.0  # beat-averaged aortic regurgitant flow
        self.hco3_base = 24.0  # mEq/L at baseline lactate (lower = pre-existing metabolic acidosis)
        self.last_abg: BloodGas | None = None
        self.labs = LabEngine(hemoglobin=self.gas.params.hemoglobin)
        self.vent = VentilatorModel(VentSettings(tidal_volume_ml=self.gas.params.tidal_volume_ml),
                                    LungMechanics(compliance_ml_cmh2o=self.gas.params.compliance_ml_cmh2o))
        self._apnoea_s = 0.0
        self._va_before_disconnect = 1.0
        self._bronchodilator_s = 0.0  # effect window left after an inline bronchodilator dose
        self._airway_r_target = BASE_AIRWAY_RESISTANCE
        self._airway_r_raw: float | None = None
        self.last_lab: LabReport | None = None
        self.cxr_tracker = CXRTracker()
        self.chest_tubes: dict[str, str] = {}  # site -> route (subxiphoid | lateral); radiographic only
        self.cxr_studies: list[tuple[int, float, float, CXRFindings]] = []  # id, shot at, resulted at, findings
        # 12-lead EKGs: {"id", "ordered", "acquire_at", "result_at", "data" (None until recorded)}
        self.ecg_studies: list[dict] = []
        self.monitor_ecg: ecg12.MonitorECG | None = None
        self.monitor_lead = "II"
        self.ecg_substrate = ECGSubstrate()  # scenario sets infarct / BBB / LVH background
        self.ecg_seed = 1
        self.patient_age = 58
        self._refill_pending_ml = 0.0
        self.last_cannula_change: str | None = None
        self.cannula_events: list[str] = []  # cannula procedure milestones for the timeline (drained by the runner)
        self.pending_results: list[str] = []  # bedside findings to put on the timeline after the action
        self.intra_abdominal_pressure = 6.0  # mmHg (bladder pressure); > 12 = intra-abdominal hypertension
        self._chemo_hr = 0.0  # sympathetic heart-rate rise from hypercapnic acidaemia (bpm), low-passed
        self._chemo_clock = 0.0
        self._chemo_ref_ph: float | None = None  # pH the patient was built with (its set heart rate already reflects it)
        self._care_targets: dict[str, float] = {}  # gradual effects of bedside care: "vo2" (mL/min), "hr" (bpm)
        self.time_origin = 0.0  # sim time of scenario T+00:00 (after warm-up); lab/gas times are shown from here
        self._pre_bleed_volume_ml = 0.0
        self.ecmo: ECMOCircuit | None = None
        self.impella: Impella | None = None
        self.iabp: IABP | None = None
        self.hm3: HeartMate3 | None = None
        self.tamponade_relief_at: float | None = None  # sim time when a re-exploration / drain takes effect
        self.impella_rp: Impella | None = None
        self.rvad: TemporaryVAD | None = None
        self.temp_lvad: TemporaryVAD | None = None
        self.lv_vent: SurgicalVent | None = None  # surgical LV/LA/PA vent into the VA-ECMO venous line
        self.crrt: CRRT | None = None
        self.renal = RenalModel()
        self._circuit_held_ml = 0.0  # patient blood sitting in the CRRT circuit (not charted as output)
        self.hemodynamics: Hemodynamics | None = None
        self.history: deque[Hemodynamics] = deque(maxlen=30)
        self._acc = _BeatAccumulator()
        self._beat_means: deque[tuple[float, tuple[float, ...]]] = deque(maxlen=8)
        self._closed_beats = 0
        self._last_notch: float | None = None
        self.pacemaker: TemporaryPacemaker | None = None
        self._av_was_open = False
        self._notch_at: float | None = None  # sim time of the last aortic valve closure
        self._notch_amp = 0.0
        self.art_line = ArterialLineShaper(NEUTRAL, dt)  # per-case arterial-line morphology (display)
        self._line_case_profile = NEUTRAL
        self.line_sbp: float | None = None  # monitor SBP/DBP read off the displayed trace
        self.line_dbp: float | None = None
        self._line_svr_ref = self.circ.params.svr
        self._paw_mean: float | None = None
        self._last_v_beat_t = 0.0
        self._steps_per_sample = max(1, round(1.0 / (waveform_rate_hz * dt)))
        self.waveform_rate_hz = 1.0 / (self._steps_per_sample * dt)
        self._step_count = 0
        self._wave: dict[str, deque[float]] = {}
        self._wave_max = int(2.0 * self.waveform_rate_hz)  # keep at most 2 s if nobody drains frames
        self.pv = PVLoopRecorder()  # LV / RV pressure-volume loops (teaching view)
        self._pv_ees_scale = 1.0
        self._reset_waveforms()

    # ------------------------------------------------------------ devices
    def set_arterial_morphology(self, profile: ArterialMorphology) -> None:
        self._line_case_profile = profile
        self._select_line()
        self._line_svr_ref = self.circ.params.svr

    @property
    def arterial_morphology(self) -> ArterialMorphology:
        """The case's own line; with a balloon in place the trace is read centrally (``_select_line``)."""
        return self._line_case_profile

    def _select_line(self) -> None:
        p = self._line_case_profile
        self.art_line.set_profile(central_aortic_line(p) if self.iabp is not None else p)

    def attach_ecmo(
        self,
        mode: ECMOMode | str = ECMOMode.VA,
        rpm: float = 3500.0,
        sweep_lpm: float = 3.0,
        fio2: float = 1.0,
        cannula_resistance_scale: float = 1.0,
        return_site: str = "femoral",
    ) -> ECMOCircuit:
        """cannula_resistance_scale > 1 models smaller cannulae (less flow per RPM)."""
        params = ECMOCircuitParams()
        for name in ("r_drain", "k_drain", "r_return", "k_return"):
            setattr(params, name, getattr(params, name) * cannula_resistance_scale)
        self.ecmo = ECMOCircuit(ECMOMode(mode), rpm=rpm, sweep_lpm=sweep_lpm, fio2=fio2, params=params)
        if return_site not in ("femoral", "axillary", "central"):
            raise ValueError(f"Unknown ECMO return site {return_site}")
        self.ecmo.return_site = return_site
        return self.ecmo

    def attach_impella(self, model: ImpellaModel | str = ImpellaModel.CP, p_level: int = 2) -> Impella:
        self.impella = Impella(ImpellaModel(model), p_level=p_level)
        return self.impella

    def attach_iabp(self, balloon_volume_ml: float = 40.0, ratio: int = 1) -> IABP:
        self.iabp = IABP(balloon_volume_ml, ratio)
        self._select_line()
        return self.iabp

    def attach_heartmate3(self, speed_rpm: float = 5400.0) -> HeartMate3:
        self.hm3 = HeartMate3(speed_rpm)
        return self.hm3

    def attach_impella_rp(self, p_level: int = 4) -> Impella:
        """Right-sided axial pump: inflow IVC / RA -> outflow pulmonary artery."""
        if self.rvad is not None:
            raise ValueError("A temporary RVAD is already supporting the RV")
        self.impella_rp = Impella(ImpellaModel.RP, p_level=p_level)
        return self.impella_rp

    def attach_temporary_vad(self, config: str, speed_rpm: float = 3200.0, inflow_site: str | None = None) -> TemporaryVAD:
        """Temporary centrifugal VAD. RVAD: RA -> PA (dual-lumen); LVAD: LA or LV apex -> aorta."""
        vad = TemporaryVAD(config, speed_rpm, inflow_site)
        if config == "RVAD":
            if self.impella_rp is not None:
                raise ValueError("A right-sided microaxial pump is already supporting the RV")
            self.rvad = vad
        else:
            if self.hm3 is not None:
                raise ValueError("Not with a durable LVAD in place")
            self.temp_lvad = vad
        return vad

    def attach_percutaneous_lvad(self, speed_rpm: float = 5500.0, arterial_fr: int = 17, distal_perfusion: bool = False,
                                 limb_risk: float = 0.0) -> PercutaneousLAFAVAD:
        """Percutaneous transseptal LA -> femoral artery centrifugal VAD (LA-FA, generic name LA_FA_Transseptal).

        Occupies the temporary LVAD slot (same console commands, vad="lvad")."""
        if self.temp_lvad is not None:
            raise ValueError("A temporary LVAD is already in place")
        if self.hm3 is not None:
            raise ValueError("Not with a durable LVAD in place")
        if self.ecmo is not None:
            raise ValueError("Not on VA/VV-ECMO: add an oxygenator to the LA-FA circuit instead, or stay on ECMO with an LV vent")
        vad = PercutaneousLAFAVAD(speed_rpm, arterial_fr, distal_perfusion, limb_risk)
        self.temp_lvad = vad
        return vad

    @property
    def la_fa_vad(self) -> PercutaneousLAFAVAD | None:
        return self.temp_lvad if isinstance(self.temp_lvad, PercutaneousLAFAVAD) else None

    def attach_lv_vent(self, site: str = "lv_apex", size_fr: float = 20.0, open_pct: float = 50.0, immediate: bool = False) -> SurgicalVent:
        """Surgical vent (LV apex, RSPV->LV, LA or PA) Y-connected into the VA-ECMO venous line.

        Placement takes ~30 s on central ECMO (chest already open) or ~90 s on peripheral ECMO
        (mini-thoracotomy / sternotomy); ``immediate`` places it at once (scenario start).
        """
        if self.ecmo is None or self.ecmo.mode is not ECMOMode.VA:
            raise ValueError("A surgical LV vent drains into a VA-ECMO venous line: no VA-ECMO circuit")
        if self.lv_vent is not None:
            raise ValueError("A surgical vent is already in place")
        if self.hm3 is not None:
            raise ValueError("Not with a durable LVAD in place: the LVAD already unloads the LV")
        delay = 0.0 if immediate else (INSERT_OPEN_CHEST_S if self.ecmo.return_site == "central" else INSERT_CLOSED_CHEST_S)
        self.lv_vent = SurgicalVent(site, size_fr, open_pct, insertion_s=delay)
        return self.lv_vent

    def attach_crrt(self, access: str = "catheter", **settings: object) -> CRRT:
        """CRRT through a dialysis catheter, or in line with the ECMO circuit (access='ecmo')."""
        if self.crrt is not None and self.crrt.state != "stopped":
            raise ValueError("CRRT is already running")
        if access == "ecmo" and self.ecmo is None:
            raise ValueError("No ECMO circuit to connect the CRRT to; use a dialysis catheter")
        self.crrt = CRRT(access=access, weight_kg=self.labs.weight_kg, **settings)  # type: ignore[arg-type]
        return self.crrt

    def attach_pacemaker(self, lead_type: str = "epicardial", atrial_wires: bool | None = None, **settings: object) -> TemporaryPacemaker:
        """Temporary pacemaker on epicardial wires (post-cardiotomy) or a transvenous RV wire."""
        if self.pacemaker is not None:
            raise ValueError("A temporary pacemaker is already connected")
        pm = TemporaryPacemaker(lead_type, atrial_wires, t_now=self.circ.t, **settings)  # type: ignore[arg-type]
        self.pacemaker = pm
        self.circ.conduction.pacer = pm
        return pm

    def remove_device(self, name: str) -> None:
        if name not in ("ecmo", "impella", "iabp", "hm3", "impella_rp", "rvad", "temp_lvad", "pacemaker", "lv_vent"):
            raise ValueError(name)
        setattr(self, name, None)
        if name == "ecmo":
            self.lv_vent = None  # the vent drains into the ECMO venous line
        if name == "pacemaker":
            self.circ.conduction.pacer = None
        if name == "iabp":
            self.circ.arterial_displacement = 0.0
            self._select_line()
            self.circ.outflow_impedance = 0.0

    # -------------------------------------------------------------- stepping
    @property
    def time(self) -> float:
        return self.circ.t

    def step(self) -> None:
        c = self.circ
        dt = self.dt
        if self.iabp is not None:
            c.arterial_displacement = self.iabp.update(c.t, dt)
            c.outflow_impedance = self.iabp.outflow_impedance
        pr = c.pressures()
        f = c.native_flows(pr, dt)
        ext = ExternalFlows()
        v_lv = c.lv_volume()
        lv_v0 = c.params.lv.v0
        if self.impella is not None:
            ext.lv_to_sa += self.impella.compute_flow(pr.lv, pr.sa, v_lv, lv_v0, dt)
            self.impella.accumulate(dt)
        if self.hm3 is not None:
            ext.lv_to_sa += self.hm3.compute_flow(pr.lv, pr.sa, v_lv, lv_v0, c.t)
            self.hm3.accumulate(dt)
        ra_v0 = c.params.ra.v0
        if self.impella_rp is not None:
            rp = self.impella_rp
            ext.ra_to_pa += rp.compute_flow(pr.ra, pr.pa, c.v[RA], ra_v0, dt)
            if rp.position is ImpellaPosition.OUTLET_IN_RV:
                rp.placement_signal = pr.rv  # outlet pressure lumen now sits in the RV
            rp.accumulate(dt)
        if self.rvad is not None:
            rv_ = self.rvad
            if rv_.delivers_to_pa:
                ext.ra_to_pa += rv_.compute_flow(pr.ra, pr.pa, c.v[RA], ra_v0, dt)
            else:
                ext.ra_to_rv += rv_.compute_flow(pr.ra, pr.rv, c.v[RA], ra_v0, dt)
            rv_.accumulate(dt)
        if self.temp_lvad is not None:
            tl = self.temp_lvad
            if isinstance(tl, PercutaneousLAFAVAD):
                # Femoral arterial return; transseptal inflow may have slipped back into the RA.
                q_la, q_ra = tl.compute_dual(pr.la, c.v[LA], c.params.la.v0, pr.ra, c.v[RA], ra_v0, pr.sa, dt)
                ext.la_to_sa += q_la
                ext.ra_to_sa += q_ra
            elif tl.inflow_site == "la":
                ext.la_to_sa += tl.compute_flow(pr.la, pr.sa, c.v[LA], c.params.la.v0, dt)
            else:
                ext.lv_to_sa += tl.compute_flow(pr.lv, pr.sa, v_lv, lv_v0, dt)
            tl.accumulate(dt)
        if self.ecmo is not None:
            if self.ecmo.mode is ECMOMode.VA:
                # V-AV: the jugular limb returns to the systemic veins (no net venous drainage).
                q_pump = self.ecmo.compute_flow(pr.sv, pr.sa, dt)
                ext.sv_to_sa = q_pump * (1.0 - self.ecmo.venous_return_fraction)
                lvv = self.lv_vent
                if lvv is not None:
                    # Surgical vent: part of the pump's inflow comes from the left heart / PA instead of the veins.
                    ch = lvv.chamber
                    p_ch, vol, v0 = ((pr.lv, v_lv, lv_v0) if ch == "lv" else (pr.la, c.v[LA], c.params.la.v0) if ch == "la"
                                     else (pr.pa, c.v[PA], c.params.v0_pa))
                    g_vent = lvv.conductance(p_ch, vol, v0, dt, q_pump > 0.0)
                    q_ven, qv = self.ecmo.add_side_inflow(p_ch, g_vent, pr.sa)
                    lvv.set_flow(qv, self.ecmo.inlet_pressure, p_ch)
                    # Venous drainage now q_ven; the whole pump flow (venous + vent) returns to the aorta.
                    ext.sv_to_sa = (q_ven + qv) * (1.0 - self.ecmo.venous_return_fraction) - qv
                    if ch == "lv":
                        ext.lv_to_sa += qv
                    elif ch == "la":
                        ext.la_to_sa += qv
                    else:
                        ext.pa_to_sa += qv
                    lvv.accumulate(dt)
            else:
                ext.sv_to_sv = self.ecmo.compute_flow(pr.sv, pr.sv, dt)
            self.ecmo.accumulate(dt)

        # Arterial line pressure: the proximal aorta (aortic root) compartment, which is where the
        # ventricle ejects and which sits proximal to any IABP occlusion of the descending aorta.
        p_art = pr.ao
        a = self._acc
        if a.edp is None:
            a.edp = pr.lv
            a.edv = v_lv
        a.t += dt
        a.sa_sum += p_art * dt
        a.sa_max = max(a.sa_max, p_art)
        a.sa_min = min(a.sa_min, p_art)
        a.sv_sum += pr.ra * dt  # CVP = right atrial pressure
        p_pa = pr.pa + f.pulmonic * c.params.z_pulmonic  # PA trace, like the arterial line above
        a.pa_sum += p_pa * dt
        a.pa_max = max(a.pa_max, p_pa)
        a.pa_min = min(a.pa_min, p_pa)
        a.pv_sum += pr.la * dt  # PCWP = left atrial pressure
        a.lv_pmax = max(a.lv_pmax, pr.lv)
        a.lv_vmin = min(a.lv_vmin, v_lv)
        a.lv_vmax = max(a.lv_vmax, v_lv)
        v_rv = c.rv_volume()
        a.rv_vmax = max(a.rv_vmax, v_rv)
        a.rv_vmin = min(a.rv_vmin, v_rv)
        av_open = f.aortic > AV_OPEN_FLOW_THRESHOLD
        if av_open:
            a.av_open_t += dt
            a.notch_t = c.t_in_beat + dt
            a.aortic_peak = max(a.aortic_peak, f.aortic)
            a.ejection_art_max = max(a.ejection_art_max, p_art)
        elif self._av_was_open:
            amp = min(NOTCH_MAX_MMHG, NOTCH_MMHG_PER_ML_S * a.aortic_peak)
            if self.iabp is not None and self.iabp.nominal_volume > 0:
                amp *= max(0.0, 1.0 - self.iabp.volume / self.iabp.nominal_volume)  # early inflation hides the notch
            prof = self.art_line.profile
            self._notch_at, self._notch_amp = c.t + prof.notch_delay_s, amp * prof.notch_scale
        self._av_was_open = av_open
        a.av_volume += f.aortic * dt
        a.pulmonic_volume += f.pulmonic * dt
        a.systemic_volume += (f.systemic + f.bronchial) * dt
        a.lv_out_volume += (f.aortic + ext.lv_to_sa + ext.la_to_sa) * dt
        a.pa_device_volume += ext.ra_to_pa * dt
        a.lv_washout += (max(0.0, f.aortic) + ext.lv_to_sa + abs(f.vsd)) * dt
        if f.aortic < 0.0:
            a.ar_volume -= f.aortic * dt
        if f.vsd > 0.0:
            a.vsd_lr += f.vsd * dt
        elif f.vsd < 0.0:
            a.vsd_rl -= f.vsd * dt

        notch = dicrotic_notch(c.t - self._notch_at, self._notch_amp, self.art_line.profile.dicrotic_wave) if self._notch_at is not None else 0.0
        line = self.art_line
        p_line = line.transduce(line.step(p_art, f.aortic) + notch)
        if self.iabp is not None:  # console landmarks are read off the same trace the team sees
            self.iabp.observe(p_line, c.t_in_beat, av_open, dt)
        a.disp_max = max(a.disp_max, p_line)
        a.disp_min = min(a.disp_min, p_line)

        if self._step_count % self._steps_per_sample == 0:
            w = self._wave
            mon = self.monitor_ecg
            w["ecg"].append(round(ecg12.monitor_value(c.conduction, c.t, mon) if mon is not None else c.conduction.ecg(c.t, c.params.rhythm), 3))
            w["abp"].append(round(p_line, 1))
            w["pap"].append(round(pr.pa + f.pulmonic * c.params.z_pulmonic, 1))
            w["cvp"].append(round(pr.ra, 2))
            w["lvp"].append(round(pr.lv, 1))
            w["lv_volume"].append(round(v_lv, 1))
            w["rv_volume"].append(round(c.rv_volume(), 1))
            w["rv_pressure"].append(round(pr.rv, 1))
            w["aortic_flow"].append(round(f.aortic, 1))
            w["mitral_flow"].append(round(f.mitral, 1))
            w["ra_volume"].append(round(c.v[RA], 1))
            w["la_volume"].append(round(c.v[LA], 1))
            w["tricuspid_flow"].append(round(f.tricuspid, 1))
            w["pulmonic_flow"].append(round(f.pulmonic, 1))
            # Doppler echo: pressures across valves (Bernoulli jets) and the flows the 2D model does not show
            w["la_pressure"].append(round(pr.la, 1))
            w["aortic_root_pressure"].append(round(pr.ao, 1))
            w["mitral_regurgitant_flow"].append(round(f.mitral_regurgitation, 1))
            w["pulmonary_vein_flow"].append(round(f.la_inflow, 1))
            w["systemic_vein_flow"].append(round(f.ra_inflow, 1))
            w["vsd_flow"].append(round(f.vsd, 1))
            w["lv_device_flow"].append(round(ext.lv_to_sa, 1))
            self.pv.sample(v_lv, pr.lv, f.mitral, f.aortic, c.rv_volume(), pr.rv, f.tricuspid + ext.ra_to_rv, f.pulmonic)
            if self.impella is not None:
                w["impella_motor_current"].append(round(self.impella.motor_current, 0))
                w["impella_placement_signal"].append(round(self.impella.placement_signal, 1))
            if self.iabp is not None:
                w["iabp_balloon_volume"].append(round(self.iabp.volume, 1))
                w["iabp_balloon_pressure"].append(round(self.iabp.balloon_pressure, 1))
            if self.hm3 is not None:
                w["hm3_flow"].append(round(self.hm3.flow * ML_S_TO_LPM, 2))
                w["hm3_power"].append(round(self.hm3.power, 2))
            if self.impella_rp is not None:
                w["impella_rp_motor_current"].append(round(self.impella_rp.motor_current, 0))
                w["impella_rp_placement_signal"].append(round(self.impella_rp.placement_signal, 1))
            if self.rvad is not None:
                w["rvad_flow"].append(round(self.rvad.flow * ML_S_TO_LPM, 2))
            if self.temp_lvad is not None:
                w["temp_lvad_flow"].append(round(self.temp_lvad.flow * ML_S_TO_LPM, 2))
            paw, vflow, vvol, _ = self.vent.sample(c.t)
            w["paw"].append(round(paw, 1))
            w["vent_flow"].append(round(vflow, 1))
            w["vent_volume"].append(round(vvol))
            self._update_variability(paw)
        self._step_count += 1

        if c.step(dt, f, ext):
            self._end_beat()

    def _update_variability(self, paw_cmh2o: float) -> None:
        """Zero-mean physiological fluctuations: respiratory swings in pleural pressure (ventilator
        breaths or spontaneous breathing) and slow vasomotor drift of systemic vascular tone."""
        c = self.circ
        k = c.params.variability
        if k <= 0.0:
            c.itp_dynamic, c.svr_scale = 0.0, 1.0
            return
        t = c.t
        v = self.vent
        if v.intubated and not v.mechanics.disconnected:
            c.conduction.resp_period = 60.0 / max(v.settings.rate, 4.0)
            self._paw_mean = paw_cmh2o if self._paw_mean is None else self._paw_mean + (paw_cmh2o - self._paw_mean) * 0.002
            # ~35% of the airway pressure swing reaches the pleural space (cmH2O -> mmHg)
            c.itp_dynamic = k * 0.35 * 0.735 * (paw_cmh2o - self._paw_mean)
        else:
            self._paw_mean = None
            rp = 60.0 / 14.0
            c.conduction.resp_period = rp
            ph = (t % rp) / rp
            insp = math.sin(math.pi * ph / 0.4) ** 2 if ph < 0.4 else 0.0
            c.itp_dynamic = -k * 3.0 * (insp - 0.2)  # spontaneous inspiration lowers pleural pressure
        c.svr_scale = 1.0 + k * (0.012 * math.sin(2.0 * math.pi * t / 10.5)
                                 + 0.025 * math.sin(2.0 * math.pi * t / 97.0 + 2.1)
                                 + 0.018 * math.sin(2.0 * math.pi * t / 263.0 + 0.5))

    def _assist_cycle_means(self, beat_s: float, *values: float) -> list[float]:
        """Time-weighted means over one whole balloon cycle (two beats at 1:2, three at 1:3).

        A bedside monitor averages its mean pressure and output over several seconds. Taken beat by beat
        at 1:2 they would flip between the assisted and the unassisted beat and nobody could read them."""
        self._beat_means.append((beat_s, values))
        cycle = self.iabp.ratio if self.iabp is not None and self.iabp.pumping else 1
        recent = list(self._beat_means)[-cycle:]
        total = sum(t for t, _ in recent)
        return [sum(t * v[i] for t, v in recent) / total for i in range(len(values))]

    def _end_beat(self) -> None:
        a = self._acc
        c = self.circ
        T = a.t
        av_open_ms = a.av_open_t * 1000.0
        closed = a.av_open_t < 0.001
        self._closed_beats = self._closed_beats + 1 if closed else 0
        edv = a.edv if a.edv is not None else c.lv_volume()
        sv_native = a.av_volume
        self._av_opened.append(not closed)
        self.cavity_ml = {LV: (a.lv_vmax, a.lv_vmin), RV: (a.rv_vmax, a.rv_vmin)}
        self._lv_smoke += (smoke_density(a.lv_washout, edv) - self._lv_smoke) * (1.0 - math.exp(-T / SMOKE_TAU_S))
        pause = c.last_boundary_pause
        since_v = c.t - c.conduction.t_last_v
        hr = 60.0 / c.conduction.last_rr if not pause else (0.0 if since_v >= ASYSTOLE_S else 60.0 / since_v)
        mean_bp, native_q, total_q = self._assist_cycle_means(
            T, a.sa_sum / T, sv_native / T * ML_S_TO_LPM, a.systemic_volume / T * ML_S_TO_LPM)
        h = Hemodynamics(
            heart_rate=round(hr, 1),
            systolic_bp=a.sa_max,
            diastolic_bp=a.sa_min,
            mean_arterial_pressure=mean_bp,
            pulse_pressure=a.sa_max - a.sa_min,
            cvp=a.sv_sum / T,
            pa_systolic=a.pa_max,
            pa_diastolic=a.pa_min,
            pa_mean=a.pa_sum / T,
            pcwp=a.pv_sum / T,
            lvedp=a.edp if a.edp is not None else 0.0,
            lv_peak_systolic_pressure=a.lv_pmax,
            lvot_gradient=max(0.0, a.lv_pmax - (a.ejection_art_max if a.ejection_art_max > float("-inf") else a.sa_max)),
            lvedv=edv,
            lvesv=a.lv_vmin,
            lv_ejection_fraction=max(0.0, (edv - a.lv_vmin) / edv) if edv > 0 else 0.0,
            native_stroke_volume=sv_native,
            native_cardiac_output=native_q,
            rv_output=a.pulmonic_volume / T * ML_S_TO_LPM,
            total_systemic_flow=total_q,
            aortic_valve_open_ms=av_open_ms,
            aortic_valve_closed=closed,
            lv_stasis=self._closed_beats >= STASIS_BEATS,
            aortic_valve_opening_ratio=round(sum(self._av_opened) / len(self._av_opened), 2),
            lv_smoke=round(self._lv_smoke, 2),
            vsd_severity=round(min(1.0, self.baseline_params.vsd_conductance / VSD_MAX_CONDUCTANCE), 2),
            vsd_left_to_right_lpm=round(self.vsd_lr_lpm, 2),
            vsd_right_to_left_lpm=round(self.vsd_rl_lpm, 2),
            pericardial_pressure=c.params.pericardial_pressure,
        )
        self.hemodynamics = h
        self.history.append(h)
        self.line_sbp, self.line_dbp = a.disp_max, a.disp_min
        # Reflection follows vascular tone (pressors stiffen, vasoplegia softens).
        tone = c.params.svr / self._line_svr_ref if self._line_svr_ref > 0 else 1.0
        self.art_line.gain_scale = min(1.6, max(0.4, tone ** 0.7))
        self.art_line.wave_scale = h.pulse_pressure / a.aortic_peak if a.aortic_peak > 1.0 else 0.0
        lv_output_lpm = a.lv_out_volume / T * ML_S_TO_LPM

        if self.impella is not None:
            self.impella.end_beat(T)
        if self.hm3 is not None:
            self.hm3.end_beat(T)
            self.hm3.ramp_tick(c.t, h)
        if self.impella_rp is not None:
            self.impella_rp.end_beat(T)
        for vad in (self.rvad, self.temp_lvad):
            if vad is not None:
                vad.end_beat()
        if self.lv_vent is not None and self.lv_vent.end_beat(T) and self.ecmo is not None:
            self.ecmo.air_in_circuit = True  # air entrained at the vent purse-string: centrifugal pump air-locks
        if self.ecmo is not None:
            self.ecmo.end_beat(lv_output_lpm)
            self._ecmo_beat(lv_output_lpm, h, T)
        if self.iabp is not None:
            self.iabp.end_beat()

        if self.tamponade_relief_at is not None and c.t >= self.tamponade_relief_at:
            self.tamponade_relief_at = None
            self._set_baseline(pericardial_pressure=0.0)
        self._ventilator_beat()
        ecmo = self.ecmo
        pulmonary_flow = h.rv_output + a.pa_device_volume / T * ML_S_TO_LPM
        oxy_rvad = self.rvad if self.rvad is not None and self.rvad.oxygenator else None
        if oxy_rvad is not None:
            oxy_rvad.tick_exchange(T)
        lafa = self.la_fa_vad
        if lafa is not None:
            lafa.tick_exchange(T)
            lafa.systemic_anticoag = (self.labs.anti_xa >= 0.1 or self.labs.bivalirudin > 0.05
                                     or any(self.drugs.infusions[d].rate > 0 for d in (Drug.HEPARIN, Drug.BIVALIRUDIN)))
            lafa.tick(T, h.mean_arterial_pressure)
        if ecmo is None and lafa is not None and (lafa.ra_fraction > 0.0 or lafa.gas_exchange_active):
            # LA-FA VAD with a right-to-left shunt (inflow in the RA) and / or an oxygenator: the pump
            # stream returns retrograde up the femoral artery and mixes like femoral VA-ECMO return.
            q_pump = max(0.0, lafa.flow_lpm)
            inputs = GasExchangeInputs(
                lv_output_lpm=max(0.0, lv_output_lpm - q_pump * (1.0 - lafa.ra_fraction)),
                pulmonary_flow_lpm=pulmonary_flow,
                ecmo_flow_lpm=0.0,
                ecmo_mode=None,
                membrane_co2_clearance_lpm=lafa.co2_clearance_lpm(),
                femoral_pump_flow_lpm=q_pump,
                femoral_pump_venous_fraction=lafa.ra_fraction,
                femoral_pump_oxygenator=lafa.post_oxygenator_po2 if lafa.gas_exchange_active else None,
            )
        elif ecmo is None and oxy_rvad is not None and oxy_rvad.gas_exchange_active:
            # Oxy-RVAD: RA blood is oxygenated and returned to the PA (or RV if migrated), i.e. VV
            # physiology without recirculation (inflow and outflow separated by the RV).
            inputs = GasExchangeInputs(
                lv_output_lpm=lv_output_lpm,
                pulmonary_flow_lpm=pulmonary_flow,
                ecmo_flow_lpm=oxy_rvad.flow_lpm,
                ecmo_mode="VV",
                oxygenator_po2=oxy_rvad.post_oxygenator_po2,
                membrane_co2_clearance_lpm=oxy_rvad.co2_clearance_lpm(),
                recirculation=0.0,
            )
        else:
            inputs = GasExchangeInputs(
                lv_output_lpm=lv_output_lpm,
                pulmonary_flow_lpm=pulmonary_flow,
                ecmo_flow_lpm=ecmo.flow_lpm if ecmo else 0.0,
                ecmo_mode=ecmo.mode.value if ecmo else None,
                oxygenator_po2=ecmo.post_oxygenator_po2 if ecmo else None,
                membrane_co2_clearance_lpm=ecmo.co2_clearance_lpm() if ecmo else 0.0,
                recirculation=ecmo.recirculation if ecmo else 0.0,
                vav_fraction=ecmo.venous_return_fraction if ecmo else 0.0,
                upper_body_return=bool(ecmo and ecmo.return_site != "femoral"),
            )
        self.vsd_lr_lpm = a.vsd_lr / T * ML_S_TO_LPM
        self.vsd_rl_lpm = a.vsd_rl / T * ML_S_TO_LPM
        self.ar_lpm = a.ar_volume / T * ML_S_TO_LPM
        inputs.vsd_lr_lpm = self.vsd_lr_lpm
        inputs.vsd_rl_lpm = self.vsd_rl_lpm
        self.gas.update(inputs, elapsed_s=T)
        if lafa is not None:
            g = self.gas
            f = lafa.ra_fraction
            lafa.inflow_saturation = (1.0 - f) * saturation(g.po2_native) + f * saturation(g.po2_venous)
        self._update_lactate(h.total_systemic_flow, T)
        self.labs.update(self, T)
        self.cxr_tracker.update(self, T)
        self._record_ecgs()
        self.monitor_ecg = ecg12.monitor_templates(self)  # monitor lead II follows the same electrical state
        self._renal_beat(h, T)

        p_ext = c.params.pericardial_pressure + c.params.intrathoracic_pressure
        # The beat that just closed was paced if the previous boundary started a paced beat.
        self.pv.close_beat(c.params.lv, c.params.rv, p_ext, self._pv_ees_scale, pause, c.t, self.time_origin, not closed)
        self._pv_ees_scale = PACED_BEAT_CONTRACTILITY if getattr(getattr(c, "conduction", None), "v_kind", "") == "paced" else 1.0

        self._update_drugs_and_fluids(T)
        self.chambers.end_beat(self, T, sv_native)
        notch = a.notch_t if not closed else None
        self._acc = _BeatAccumulator()
        if self.iabp is not None and not pause:
            upstroke = a.notch_t - a.av_open_t if not closed else None
            self.iabp.on_beat_start(c.t, c.period, notch, h.pulse_pressure, upstroke)

    def _renal_beat(self, h: Hemodynamics, elapsed_s: float) -> None:
        """Kidneys, maintenance fluid and CRRT: volume changes (time-compressed) and circuit blood shifts."""
        r = self.renal
        r.weight_kg = self.labs.weight_kg
        # A balloon that has migrated down the aorta sits across the visceral / renal segment.
        r.obstruction = self.iabp.renal_obstruction if self.iabp is not None else 0.0
        dv = r.update(self, elapsed_s)
        crrt = self.crrt
        if crrt is not None and crrt.state != "stopped":
            e = self.ecmo
            shift = crrt.tick(elapsed_s, h.cvp, self.labs.hemoglobin * 3.0 / 100.0, self.labs.act, self.labs.anti_xa,
                              e.mean_pre if e is not None else None, e.mean_post if e is not None else None)
            if shift:
                self._circuit_blood(shift)
            cl = crrt.clearance_ml_min(self.labs.hemoglobin * 3.0 / 100.0)
            if cl > 0.0:  # bicarbonate-buffered fluids correct metabolic acidosis
                w = cl / (cl + 15.0)
                self.hco3_base += (25.0 - self.hco3_base) * w * (1.0 - math.exp(-elapsed_s / 600.0))
            uf = crrt.actual_net_uf_ml_h() * FLUID_TIME_SCALE * elapsed_s / 3600.0
            r.uf_ml += uf
            dv -= uf
        if abs(dv) > 1e-9:
            self.circ.add_volume(dv)
            self.labs.on_volume_change(dv, "free", self.circ.total_volume)

    def _circuit_blood(self, ml: float) -> None:
        """Blood entering (negative) or returning from (positive) an extracorporeal circuit."""
        self.circ.add_volume(ml)
        self.labs.on_volume_change(ml, "blood" if ml < 0 else "returned_blood", self.circ.total_volume)
        # Priming and returning the circuit is not charted on the I&O; only blood that is never
        # returned (a clotted set, a disconnect without return) counts as a loss.
        self._circuit_held_ml = max(0.0, self._circuit_held_ml - ml)
        if self._circuit_held_ml > CIRCUIT_VOLUME_ML:
            self.renal.other_out_ml += self._circuit_held_ml - CIRCUIT_VOLUME_ML
            self._circuit_held_ml = CIRCUIT_VOLUME_ML

    def _ecmo_beat(self, lv_output_lpm: float, h: Hemodynamics, elapsed_s: float) -> None:
        e = self.ecmo
        assert e is not None
        self._lv_output_lpm = lv_output_lpm
        # Raised intra-abdominal pressure squeezes the infrahepatic IVC around a femoral drainage cannula.
        # Raised abdominal pressure squeezes the infrahepatic IVC around femoral drainage (a jugular drainage cannula
        # is spared: ECMOCircuit.compute_flow weights the collapse by the femoral share of drainage).
        femoral = e.cannulae.femoral_drain_share > 0.0
        e.extrinsic_compression = IAP_COLLAPSE_GAIN * max(0.0, self.intra_abdominal_pressure - IAP_NORMAL) if femoral else 0.0
        proc = e.cannula_procedure
        if proc is not None and proc.prep_remaining_s > 0.0 and e.exchange_remaining_s <= 0.0:
            proc.prep_remaining_s = max(0.0, proc.prep_remaining_s - elapsed_s)
            if proc.prep_remaining_s == 0.0:
                self._cannula_switch_over()
        if e.exchange_remaining_s > 0.0:
            e.exchange_remaining_s = max(0.0, e.exchange_remaining_s - elapsed_s)
            if e.exchange_remaining_s == 0.0:
                done = e.cannula_procedure if e._exchange_kind == "cannula" else None
                e.finish_exchange()
                if done is not None:
                    self.cannula_events.append(f"{done.label}: lines unclamped, flow back on. {self._cannula_line()}")
        # Cannulated-limb NIRS (femoral VA): a large arterial cannula without a patent DPC starves the leg.
        c = e.cannulae
        if e.mode is ECMOMode.VA and e.return_site == "femoral":
            base = 72.0 * min(1.0, self.gas.spo2_lower / 0.97) - 0.5 * max(0.0, 60.0 - h.mean_arterial_pressure)
            dpc_ok = c.dpc is not None and c.dpc.present and c.dpc.patent
            if not dpc_ok and c.ret.size_fr >= 19.0:
                target = min(base, 36.0)
            elif not dpc_ok and c.ret.size_fr >= 17.0:
                # 17-18 Fr without an antegrade cannula: the leg is marginal and declares itself over minutes.
                target = min(base - 12.0, 44.0)
            elif not dpc_ok:
                target = base - 5.0
            else:
                target = base
            target = min(85.0, max(15.0, target))
            if e.limb_nirs is None:
                e.limb_nirs = target
            e.limb_nirs += (target - e.limb_nirs) * (1.0 - math.exp(-elapsed_s / 60.0))
        else:
            e.limb_nirs = None

    def _cannula_procedure_out(self) -> CannulaProcedureOut | None:
        e = self.ecmo
        p = e.cannula_procedure if e is not None else None
        if e is None or p is None:
            return None
        off = e.exchange_remaining_s > 0.0 and e._exchange_kind == "cannula"
        return CannulaProcedureOut(kind=p.kind, label=p.label, phase="off_pump" if off else "placing",
                                   remaining_s=round(e.exchange_remaining_s if off else p.prep_remaining_s))

    def _cannula_line(self) -> str:
        e = self.ecmo
        assert e is not None
        c = e.cannulae
        parts = [f"Drainage {c.drainage.size_fr:.0f} Fr {c.drainage.site.lower()}"]
        if c.drainage2 is not None:
            parts.append(f"second drainage {c.drainage2.size_fr:.0f} Fr {c.drainage2.site.lower()}")
        if c.configuration != "VV_Dual_Lumen":
            parts.append(f"return {c.ret.size_fr:.0f} Fr {c.ret.site.lower()}")
        else:
            parts[0] = f"Dual-lumen {c.drainage.size_fr:.0f} Fr right internal jugular"
        if c.dpc is not None and c.dpc.present:
            parts.append(f"DPC {c.dpc.size_fr:.0f} Fr")
        return ", ".join(parts) + "."

    def _cannula_switch_over(self) -> None:
        """The new cannula is in: clamp and switch the circuit over (or finish at once when no clamp is needed)."""
        e = self.ecmo
        assert e is not None and e.cannula_procedure is not None
        proc = e.cannula_procedure
        if proc.blood_loss_ml > 0.0:
            self.circ.add_volume(-proc.blood_loss_ml)
            self.labs.on_volume_change(-proc.blood_loss_ml, "blood", self.circ.total_volume)
            self.renal.other_out_ml += proc.blood_loss_ml
        if proc.off_pump_s > 0.0:
            e.exchange_remaining_s = proc.off_pump_s
            e._exchange_kind = "cannula"
            self.cannula_events.append(f"{proc.label}: lines clamped for the switch-over, off pump about {proc.off_pump_s:.0f} s.")
        else:
            e.apply_cannula_procedure()
            self.cannula_events.append(f"{proc.label}: done. {self._cannula_line()}")

    def _ventilator_beat(self) -> None:
        """Recompute the steady breath if anything changed and push its effects into gas exchange and the circulation."""
        v, r = self.vent, self.gas.params
        if v.intubated is None:
            v.intubated = self.ecmo is not None or r.shunt_fraction >= 0.3
        if not v.intubated:
            r.ventilation_scale, r.peep_delivered = 1.0, None
            b = self.baseline_params
            if b.intrathoracic_pressure != 0.0 or b.pvr_lung_factor != 1.0:
                self._set_baseline(intrathoracic_pressure=0.0, pvr_lung_factor=1.0)
            return
        if v._ref is None:
            v.settings.tidal_volume_ml = r.tidal_volume_ml  # scenario loaders set these before the first beat
        v.mechanics.compliance_ml_cmh2o = r.compliance_ml_cmh2o
        if v.mechanics.disconnected:
            # Apnoea: lung O2 stores and CO2 buffering soften the first minutes, so effective
            # ventilation decays over ~2 min (time-compressed) instead of stopping at once.
            self._apnoea_s += self._acc.t
            r.ventilation_scale = self._va_before_disconnect * math.exp(-self._apnoea_s / 120.0)
        else:
            self._apnoea_s = 0.0
        self._bronchodilator_beat(self._acc.t)
        if not v.update(r.peep):
            return
        k = v.coupling()
        if v.mechanics.disconnected:
            k.va_scale = r.ventilation_scale
        else:
            self._va_before_disconnect = k.va_scale
        r.ventilation_scale = k.va_scale
        r.peep_delivered = k.peep_delivered
        b = self.baseline_params
        if abs(b.intrathoracic_pressure - k.intrathoracic_mmhg) > 1e-6 or abs(b.pvr_lung_factor - k.pvr_factor) > 1e-6:
            self._set_baseline(intrathoracic_pressure=k.intrathoracic_mmhg, pvr_lung_factor=k.pvr_factor)

    def _bronchodilator_beat(self, elapsed_s: float) -> None:
        """Inline bronchodilator: airway resistance eases toward the dose's target (tau ~1 min) while its window lasts.
        Stepped in 0.5 cmH2O/L/s increments so the steady breath is recomputed only a few times."""
        if self._bronchodilator_s <= 0.0:
            return
        self._bronchodilator_s = max(0.0, self._bronchodilator_s - elapsed_s)
        m = self.vent.mechanics
        raw = m.airway_resistance if self._airway_r_raw is None else self._airway_r_raw
        if raw <= self._airway_r_target + 0.25:
            return
        raw = self._airway_r_target + (raw - self._airway_r_target) * math.exp(-elapsed_s / BRONCHODILATOR_TAU_S)
        self._airway_r_raw = raw
        stepped = round(raw * 2.0) / 2.0
        if abs(stepped - m.airway_resistance) >= 0.5:
            m.airway_resistance = stepped

    def ventilator_out(self) -> Ventilator:
        g, v = self.gas, self.vent
        s, cyc = v.settings, v.cycle
        rd = lambda x, n=1: None if x is None else round(x, n)  # noqa: E731
        period = 60.0 / max(s.rate, 1.0)
        ti = min(s.ti_s, 0.8 * period)
        return Ventilator(
            fio2=round(g.params.fio2, 2), peep=round(g.params.peep, 1),
            compliance_ml_cmh2o=round(v.mechanics.compliance_ml_cmh2o, 1),
            plateau_pressure=rd(cyc.plateau) if cyc else None,
            mode=s.mode, set_rate=round(s.rate), measured_rate=0 if v.mechanics.disconnected else round(s.rate),
            set_tidal_volume_ml=round(s.tidal_volume_ml), inspiratory_pressure=round(s.inspiratory_pressure, 1),
            ti_s=round(ti, 2), ie_ratio=f"1:{(period - ti) / ti:.1f}", ett_id_mm=s.ett_id_mm, atc_percent=round(s.atc_percent),
            airway_resistance=round(v.mechanics.airway_resistance, 1),
            peak_pressure=rd(cyc.peak) if cyc else None, mean_pressure=rd(cyc.mean) if cyc else None,
            total_peep=rd(cyc.total_peep) if cyc else None, auto_peep=rd(cyc.auto_peep) if cyc else None,
            exhaled_tidal_volume_ml=round(cyc.vte_ml) if cyc else None,
            minute_ventilation_lpm=rd(cyc.minute_ventilation_lpm) if cyc else None,
            peak_flow_lpm=round(cyc.peak_flow_lpm) if cyc else None,
            static_compliance=rd(cyc.static_compliance) if cyc else None,
            dynamic_compliance=rd(cyc.dynamic_compliance) if cyc else None,
            resistance=rd(cyc.resistance) if cyc else None,
            driving_pressure=rd(cyc.driving_pressure) if cyc else None,
            peak_tracheal_pressure=rd(max(cyc.p_trach)) if cyc and cyc.p_trach else None,
            disconnected=v.mechanics.disconnected, ett_obstruction=round(v.mechanics.ett_obstruction, 2),
            intubated=bool(v.intubated), bronchodilator_remaining_s=round(self._bronchodilator_s),
        )

    def ventilator_alarms(self) -> list[Alarm]:
        v, cyc = self.vent, self.vent.cycle
        out: list[Alarm] = []
        if not v.intubated:
            return out
        if v.mechanics.disconnected:
            return [Alarm(code="vent.disconnect", message="Ventilator: circuit disconnect / apnoea, no exhaled volume.", priority=AlarmPriority.HIGH, source="ventilator")]
        if cyc is None:
            return out
        if cyc.peak > 40.0:
            out.append(Alarm(code="vent.high_peak", message=f"Ventilator: high airway pressure {cyc.peak:.0f} cmH2O.", priority=AlarmPriority.HIGH, source="ventilator"))
        if cyc.plateau > 30.0:
            out.append(Alarm(code="vent.high_plateau", message=f"Plateau {cyc.plateau:.0f} cmH2O (> 30).", priority=AlarmPriority.MEDIUM, source="ventilator"))
        if cyc.auto_peep > 5.0:
            out.append(Alarm(code="vent.auto_peep", message=f"Intrinsic PEEP {cyc.auto_peep:.0f} cmH2O: incomplete exhalation.", priority=AlarmPriority.MEDIUM, source="ventilator"))
        if v.settings.mode == "PC" and cyc.vte_ml < 250.0:
            out.append(Alarm(code="vent.low_vte", message=f"Low exhaled tidal volume {cyc.vte_ml:.0f} mL.", priority=AlarmPriority.MEDIUM, source="ventilator"))
        return out

    def ecmo_circuit_map(self) -> ECMOCircuitMap | None:
        e = self.ecmo
        if e is None:
            return None
        g = self.gas
        c = e.cannulae
        pre = None if g.pre_oxy_po2 is None else saturation(g.pre_oxy_po2)
        post = None if g.post_oxy_po2 is None else saturation(g.post_oxy_po2)
        vent = None
        vent_flow = None
        config = c.configuration
        vent_site = None
        if e.mode is ECMOMode.VA and e.venous_return_fraction > 0:
            vent, vent_flow, config = "v_av", round(e.flow_lpm * e.venous_return_fraction, 2), "V_AV_Hybrid"
        elif self.lv_vent is not None:
            vent, vent_flow, vent_site = "surgical", round(self.lv_vent.flow_lpm, 2), self.lv_vent.site
        elif self.impella is not None:
            vent, vent_flow = "impella", round(self.impella.status().flow_lpm, 2)
        cannulae = CannulaeOut(
            configuration=config,  # type: ignore[arg-type]
            drainage=CannulaOut(site=c.drainage.site, size_fr=c.drainage.size_fr, tip=c.drainage.tip, depth_offset_cm=c.drainage.depth_offset_cm),
            ret=CannulaOut(site=c.ret.site, size_fr=c.ret.size_fr, tip=c.ret.tip, depth_offset_cm=c.ret.depth_offset_cm),
            dpc=DistalPerfusionOut(present=c.dpc.present, size_fr=c.dpc.size_fr, patent=c.dpc.patent) if c.dpc else None,
            drainage_max_flow_lpm=round(e.max_drainage_flow_lpm(), 2),
            tip_separation_cm=round(c.tip_separation_cm, 1) if e.mode is ECMOMode.VV else None,
            limb_nirs=None if e.limb_nirs is None else round(e.limb_nirs),
            vent_limb=vent,  # type: ignore[arg-type]
            vent_limb_flow_lpm=vent_flow,
            vent_site=vent_site,  # type: ignore[arg-type]
            drainage2=CannulaOut(site=c.drainage2.site, size_fr=c.drainage2.size_fr, tip=c.drainage2.tip, depth_offset_cm=c.drainage2.depth_offset_cm) if c.drainage2 else None,
            procedure=self._cannula_procedure_out(),
        )
        nodes = CircuitNodes(
            venous_p=round(e.mean_inlet, 1), venous_so2=None if pre is None else round(pre, 3),
            chatter=e.mean_inlet < CHATTER_PVEN or e.mean_capped > 0.2 or e.min_drainage_fraction < 0.8,
            pump_rpm=e.rpm, pump_flow_lpm=round(e.flow_lpm, 2), cavitation=e.mean_inlet < CAVITATION_PVEN, air=e.air_in_circuit,
            p_int=round(e.mean_pre, 1), p_post=round(e.mean_post, 1), delta_p=round(e.transmembrane_pressure, 1),
            post_so2=None if post is None else round(post, 3), clot=e.transmembrane_pressure > 50.0,
            exchange_remaining_s=round(e.exchange_remaining_s), p_art=round(e.mean_post, 1),
            return_so2=None if post is None else round(post, 3),
        )
        mixing = None
        if e.mode is ECMOMode.VA and e.return_site == "femoral":
            q_lv = max(0.0, getattr(self, "_lv_output_lpm", 0.0))
            q_art = max(0.0, e.flow_lpm * (1.0 - e.venous_return_fraction))
            frac = q_lv / max(q_lv + q_art, 1e-6) if q_lv + q_art > 0.05 else 1.0
            pos, label, perfused = aortic_watershed(frac)
            mixing = MixingZone(position=round(pos, 3), label=label, native_fraction=round(frac, 3),
                                native_so2=round(saturation(g.po2_native), 3), circuit_so2=None if post is None else round(post, 3),
                                native_perfused=perfused)
        crrt = None
        k = self.crrt
        if k is not None and k.state != "stopped" and k.access == "ecmo":
            crrt = CRRTLimb(state=k.state, modality=k.modality, blood_flow_lpm=round(k.blood_flow / 1000.0, 3),
                            p_access=round(k.p_access), p_return=round(k.p_return),
                            alarm=any(a.priority is AlarmPriority.HIGH or a.priority is AlarmPriority.MEDIUM for a in k.alarms()))
        return ECMOCircuitMap(cannulae=cannulae, nodes=nodes, mixing=mixing, crrt=crrt, upper_body_so2=round(g.spo2_upper, 3),
                              lower_body_so2=round(g.spo2_lower, 3), mixed_venous_so2=round(g.svo2, 3))

    def _update_lactate(self, systemic_flow_lpm: float, elapsed_s: float) -> None:
        g = self.gas
        hb = g.params.hemoglobin
        up = g.params.upper_body_flow_fraction
        cao2 = up * content(g.po2_upper, hb) + (1.0 - up) * content(g.po2_lower, hb)  # mL O2/dL
        do2 = cao2 * 10.0 * max(systemic_flow_lpm, 0.1)  # mL O2/min
        target = steady_state_lactate(g.params.vo2_ml_min / do2)
        if self.lactate is None:
            self.lactate = LACTATE_BASELINE
        if target > self.lactate:
            tau = LACTATE_RISE_TAU_S
        else:
            h = self.hemodynamics
            tau = LACTATE_CLEAR_TAU_HYPOTENSIVE_S if h is not None and h.mean_arterial_pressure < 65 else LACTATE_CLEAR_TAU_S
        self.lactate += (target - self.lactate) * (1.0 - math.exp(-elapsed_s / tau))

    def acid_base(self) -> tuple[float, float]:
        """(arterial pH, HCO3-): lactic acid consumes bicarbonate; PaCO2 from gas exchange."""
        lactate = self.lactate if self.lactate is not None else LACTATE_BASELINE
        hco3 = max(6.0, self.hco3_base - 0.9 * (lactate - LACTATE_BASELINE))
        paco2 = max(self.gas.paco2, 5.0)
        return 6.1 + math.log10(hco3 / (0.0307 * paco2)), hco3

    def site_po2(self, site: str) -> float:
        g = self.gas
        if site == "right_radial":
            return g.po2_upper
        if site == "left_radial":
            # Left subclavian sits in the arch mixing zone on femoral VA-ECMO: half native, half circuit blood.
            hb = g.params.hemoglobin
            return po2_from_content(0.5 * (content(g.po2_upper, hb) + content(g.po2_lower, hb)), hb)
        return g.po2_lower

    def blood_gas(self, site: str = "right_radial") -> BloodGas:
        """Arterial blood gas from the current state. Lactic acid consumes bicarbonate."""
        lactate = self.lactate if self.lactate is not None else LACTATE_BASELINE
        ph, hco3 = self.acid_base()
        paco2 = max(self.gas.paco2, 5.0)
        be = 0.93 * (hco3 - 24.4 + 14.8 * (ph - 7.4))
        pao2 = self.site_po2(site)
        return BloodGas(
            site=site,  # type: ignore[arg-type]
            sim_time_s=round(self.time - self.time_origin, 1),
            ph=round(ph, 2),
            paco2=round(paco2, 0),
            pao2=round(pao2, 0),
            sao2=round(saturation(pao2), 3),
            hco3=round(hco3, 1),
            base_excess=round(be, 1),
            lactate=round(lactate, 1),
        )

    def _update_care(self, elapsed_s: float) -> None:
        """Bedside care acts over minutes: O2 demand and heart rate drift toward their new targets."""
        if not self._care_targets:
            return
        a = 1.0 - math.exp(-elapsed_s / CARE_TAU_S)
        r = self.gas.params
        if "vo2" in self._care_targets:
            tgt = self._care_targets["vo2"]
            r.vo2_ml_min += a * (tgt - r.vo2_ml_min)
            r.vco2_ml_min = 0.8 * r.vo2_ml_min
            if abs(tgt - r.vo2_ml_min) < 0.5:
                del self._care_targets["vo2"]
        if "hr" in self._care_targets:
            tgt = self._care_targets["hr"]
            hr = self.baseline_params.heart_rate
            self._set_baseline(heart_rate=hr + a * (tgt - hr))
            if abs(tgt - self.baseline_params.heart_rate) < 0.3:
                del self._care_targets["hr"]

    def _bedside_care(self, cmd: BedsideCare) -> None:
        r = self.gas.params
        vo2 = self._care_targets.get("vo2", r.vo2_ml_min)
        hr = self._care_targets.get("hr", self.baseline_params.heart_rate)
        rest = 250.0
        if cmd.action == "fever_control":
            excess = max(0.0, vo2 - 1.05 * rest)
            self._care_targets["vo2"] = vo2 - 0.6 * excess
            self._care_targets["hr"] = max(70.0, hr - min(18.0, 0.12 * excess))
            self.pending_results.append("Fever control: antipyretic given and cooling started; temperature, heart rate and O2 demand will fall over the next few minutes.")
        elif cmd.action == "deepen_sedation":
            self._care_targets["vo2"] = max(0.75 * rest, vo2 * 0.93)
            self._care_targets["hr"] = max(60.0, hr - 6.0)
            self._set_baseline(svr=self.baseline_params.svr * 0.94)
            self.pending_results.append("Sedation and analgesia deepened: less agitation and sympathetic drive.")
        elif cmd.action == "neuromuscular_blockade":
            shivering = vo2 > 1.1 * rest
            self._care_targets["vo2"] = max(0.7 * rest, vo2 * (0.86 if shivering else 0.95))
            self._care_targets["hr"] = max(60.0, hr - (6.0 if shivering else 2.0))
            before = self.intra_abdominal_pressure
            self.intra_abdominal_pressure = max(IAP_NORMAL - 4.0, before - (4.0 if before > IAP_NORMAL else 1.0))
            self.pending_results.append("Neuromuscular blockade given" + (": shivering stopped" if shivering else "")
                                        + (f"; abdominal wall relaxed (bladder pressure {before:.0f} -> {self.intra_abdominal_pressure:.0f} mmHg)"
                                           if before > IAP_NORMAL else "") + ".")
        elif cmd.action == "measure_bladder_pressure":
            iap = self.intra_abdominal_pressure
            exam = ("soft abdomen" if iap <= 12 else "distended, firm abdomen" if iap <= 20 else "tense, distended abdomen")
            grade = ("normal" if iap <= 12 else "grade I intra-abdominal hypertension" if iap <= 15 else
                     "grade II intra-abdominal hypertension" if iap <= 20 else "grade III intra-abdominal hypertension" if iap <= 25
                     else "grade IV intra-abdominal hypertension")
            h = self.hemodynamics
            app = f"; abdominal perfusion pressure {h.mean_arterial_pressure - iap:.0f} mmHg" if h is not None else ""
            self.pending_results.append(f"Bladder pressure {iap:.0f} mmHg ({grade}){app}; {exam}.")
        elif cmd.action == "abdominal_decompression":
            method = cmd.method or "ng_rectal"
            before = self.intra_abdominal_pressure
            drop = {"ng_rectal": 3.0, "paracentesis": 0.55 * max(0.0, before - IAP_NORMAL), "surgical": before - IAP_NORMAL}[method]
            self.intra_abdominal_pressure = max(IAP_NORMAL, before - drop)
            label = {"ng_rectal": "Nasogastric and rectal tubes to drainage", "paracentesis": "Bedside paracentesis (ascites drained)",
                     "surgical": "Surgical decompressive laparotomy"}[method]
            self.pending_results.append(f"{label}: bladder pressure {before:.0f} -> {self.intra_abdominal_pressure:.0f} mmHg.")

    def _fluid_into_tight_abdomen(self, ml: float) -> None:
        """With intra-abdominal hypertension, crystalloid leaks into gut wall and peritoneum and raises pressure further."""
        if ml > 0 and self.intra_abdominal_pressure > IAP_FLUID_THRESHOLD:
            self.intra_abdominal_pressure = min(40.0, self.intra_abdominal_pressure + IAP_PER_LITRE_FLUID * ml / 1000.0)

    def _update_drugs_and_fluids(self, elapsed_s: float) -> None:
        self._update_care(elapsed_s)
        if self.drugs.pending:
            self.drugs.advance(elapsed_s)
        if self.crrt is not None:
            self.crrt.blood_leak = self.drugs.red_dye() > 0.25
        self._update_chemoreflex(elapsed_s)
        self.circ.params = self._effective_params()
        if self._crystalloid_excess_ml > 0.5:
            leave = self._crystalloid_excess_ml * (1.0 - math.exp(-elapsed_s / CRYSTALLOID_REDISTRIBUTION_TAU_S))
            self._crystalloid_excess_ml -= leave
            self.circ.add_volume(-leave)
        if self._refill_pending_ml > 0.5:
            back = self._refill_pending_ml * (1.0 - math.exp(-elapsed_s / REFILL_TAU_S))
            self._refill_pending_ml -= back
            # Refill is driven by the volume deficit: it stops once fluids have restored the pre-bleed volume.
            back = min(back, max(0.0, self._pre_bleed_volume_ml - self.circ.total_volume))
            if back > 0.0:
                self.circ.add_volume(back)

    def _set_baseline(self, **changes: object) -> None:
        self.baseline_params = replace(self.baseline_params, **changes)  # type: ignore[arg-type]
        self.circ.params = self._effective_params()

    def _effective_params(self) -> CirculationParams:
        params = self.drugs.apply(self.baseline_params) if self.drugs.active else self.baseline_params
        if params.lvot_obstruction > 0.0 and self.baseline_params.lv.ees > 0.0:
            params = replace(params, lvot_inotropy=params.lv.ees / self.baseline_params.lv.ees)
        if self._chemo_hr > 0.05 and params.heart_rate > 0.0:
            params = replace(params, heart_rate=min(180.0, params.heart_rate + self._chemo_hr))
        return params

    def _update_chemoreflex(self, elapsed_s: float) -> None:
        """Worsening hypercapnic acidaemia drives the sympathetic system: heart rate climbs as pH falls with a high PaCO2
        (about +10 bpm per 0.1 pH unit below 7.32, or below the patient's starting pH if that was already low, since the
        heart rate a patient is built with already reflects their starting gases). Blunted by beta-blockade; not when paced."""
        self._chemo_clock += elapsed_s
        target = 0.0
        if self._chemo_clock >= CHEMO_SETTLE_S:
            ph, _ = self.acid_base()
            if self._chemo_ref_ph is None:
                self._chemo_ref_ph = min(CHEMO_PH_ONSET, ph)
            if self.hemodynamics is not None and self.gas.paco2 > CHEMO_PACO2_ONSET and self.pacemaker is None:
                target = min(CHEMO_HR_MAX, CHEMO_HR_PER_PH * max(0.0, self._chemo_ref_ph - ph))
                target *= self.drugs.beta_block_factor()
        self._chemo_hr += (target - self._chemo_hr) * (1.0 - math.exp(-elapsed_s / CHEMO_TAU_S))

    def run(self, seconds: float) -> None:
        for _ in range(int(round(seconds / self.dt))):
            self.step()

    def run_beats(self, n: int) -> None:
        target = self.circ.beat_index + n
        while self.circ.beat_index < target:
            self.step()

    def advance(self, seconds: float) -> TelemetryFrame:
        """Advance the simulation and return a telemetry frame (used by the 30 Hz broadcaster)."""
        self.run(seconds)
        return self.frame()

    # ------------------------------------------------------------- telemetry
    def clear_waveforms(self) -> None:
        """Discard buffered samples (e.g. after scenario warm-up, before the first broadcast)."""
        self._reset_waveforms()

    def _reset_waveforms(self) -> None:
        keys = ["ecg", "abp", "pap", "cvp", "lvp", "impella_motor_current", "impella_placement_signal", "iabp_balloon_volume", "iabp_balloon_pressure", "hm3_flow", "hm3_power", "impella_rp_motor_current", "impella_rp_placement_signal", "rvad_flow", "temp_lvad_flow", "lv_volume", "rv_volume", "rv_pressure", "aortic_flow", "mitral_flow", "ra_volume", "la_volume", "tricuspid_flow", "pulmonic_flow", "paw", "vent_flow", "vent_volume", "la_pressure", "aortic_root_pressure", "mitral_regurgitant_flow", "pulmonary_vein_flow", "systemic_vein_flow", "vsd_flow", "lv_device_flow"]
        self._wave = {k: deque(maxlen=self._wave_max) for k in keys}

    @property
    def displayed_spo2_upper(self) -> float:
        """Right radial saturation as the pulse oximeter reads it (dye artifact included)."""
        return max(0.0, self.gas.spo2_upper - self.drugs.pulse_ox_bias())

    @property
    def displayed_spo2_lower(self) -> float:
        return max(0.0, self.gas.spo2_lower - self.drugs.pulse_ox_bias())

    def oxygenation(self) -> Oxygenation:
        g = self.gas
        return Oxygenation(
            spo2_right_radial=round(self.displayed_spo2_upper, 4),
            spo2_lower_body=round(self.displayed_spo2_lower, 4),
            pao2_right_radial=round(g.po2_upper, 1),
            pao2_lower_body=round(g.po2_lower, 1),
            paco2=round(g.paco2, 1),
            svo2=round(g.svo2, 4),
            pre_oxygenator_saturation=None if g.pre_oxy_po2 is None else round(saturation(g.pre_oxy_po2), 4),
            post_oxygenator_saturation=None if g.post_oxy_po2 is None else round(saturation(g.post_oxy_po2), 4),
        )

    def _rvad_status(self) -> TemporaryVADStatus:
        assert self.rvad is not None
        g = self.gas
        if self.rvad.oxygenator and self.ecmo is None and g.pre_oxy_po2 is not None and g.post_oxy_po2 is not None:
            return self.rvad.status(round(saturation(g.pre_oxy_po2), 4), round(saturation(g.post_oxy_po2), 4))
        return self.rvad.status()

    def _temp_lvad_status(self) -> TemporaryVADStatus:
        tl = self.temp_lvad
        assert tl is not None
        g = self.gas
        if tl.oxygenator and self.ecmo is None and g.pre_oxy_po2 is not None and g.post_oxy_po2 is not None:
            return tl.status(round(saturation(g.pre_oxy_po2), 4), round(saturation(g.post_oxy_po2), 4))
        return tl.status()

    @property
    def has_vsd(self) -> bool:
        return self.circ.params.vsd_conductance > 0.0

    @property
    def pa_catheter_so2(self) -> float:
        """Saturation the PA catheter reads. With a VSD the left-to-right shunt raises it above the true
        mixed venous (RA) saturation, so the monitor SvO2 overestimates oxygen delivery."""
        g = self.gas
        return saturation(g.po2_pa) if self.has_vsd else g.svo2

    def vitals(self) -> Vitals | None:
        h = self.hemodynamics
        if h is None:
            return None
        g = self.gas
        # Monitor heart rate: averaged over the last few beats, as bedside monitors do.
        recent = [x.heart_rate for x in list(self.history)[-4:]]
        hr = 0.0 if h.heart_rate == 0.0 else sum(recent) / len(recent)
        return Vitals(
            heart_rate=round(hr),
            systolic_bp=round(self.line_sbp if self.line_sbp is not None else h.systolic_bp),
            diastolic_bp=round(self.line_dbp if self.line_dbp is not None else h.diastolic_bp),
            mean_arterial_pressure=round(h.mean_arterial_pressure),
            pa_systolic=round(h.pa_systolic),
            pa_diastolic=round(h.pa_diastolic),
            pa_mean=round(h.pa_mean),
            cvp=round(h.cvp),
            pcwp=round(h.pcwp),
            spo2=round(100 * self.displayed_spo2_upper),
            spo2_lower_body=round(100 * self.displayed_spo2_lower),
            svo2=round(100 * self.pa_catheter_so2),
            cardiac_output_lpm=round(h.total_systemic_flow, 1),
            cardiac_index=round(h.total_systemic_flow / max(self.labs.bsa, 0.5), 1),
            svr=round(80.0 * (h.mean_arterial_pressure - h.cvp) / max(h.total_systemic_flow, 0.1)),
            native_cardiac_output_lpm=round(max(0.0, h.native_cardiac_output), 1),
            lvef_percent=round(100 * h.lv_ejection_fraction),
            rhythm=self.circ.params.rhythm,  # type: ignore[arg-type]
            paced=self.circ.conduction.v_kind == "paced",
        )

    @property
    def lv_device_flow_lpm(self) -> float:
        """Blood pumped out of the LV by a microaxial pump or durable LVAD (beat-averaged, L/min)."""
        q = 0.0
        if self.impella is not None:
            q += max(0.0, self.impella.flow_lpm)
        if self.hm3 is not None:
            q += max(0.0, self.hm3.flow_lpm)
        if self.temp_lvad is not None and self.temp_lvad.inflow_site == "lv":
            # LA drainage does not wash the LV: a closed aortic valve then means true LV stasis.
            q += max(0.0, self.temp_lvad.flow_lpm)
        if self.lv_vent is not None and self.lv_vent.washes_lv:
            q += max(0.0, self.lv_vent.flow_lpm)
        return q

    def alarms(self) -> list[Alarm]:
        out: list[Alarm] = []
        h = self.hemodynamics
        if h is not None:
            if h.mean_arterial_pressure < 60.0:
                out.append(Alarm(code="patient.map_low", message=f"MAP {h.mean_arterial_pressure:.0f} mmHg", priority=AlarmPriority.HIGH, source="patient"))
            if h.lv_stasis:
                if self.lv_device_flow_lpm >= 1.0:
                    # A running Impella/LVAD washes the LV; the residual concern is aortic root stasis.
                    out.append(Alarm(code="patient.av_closed_vented", message="Aortic valve not opening on LV device support.", priority=AlarmPriority.ADVISORY, source="patient"))
                else:
                    out.append(Alarm(code="patient.av_closed", message="Aortic valve not opening.", priority=AlarmPriority.HIGH, source="patient"))
            if h.pcwp > 25.0:
                out.append(Alarm(code="patient.pcwp_high", message=f"PCWP {h.pcwp:.0f} mmHg.", priority=AlarmPriority.MEDIUM, source="patient"))
        if self.displayed_spo2_upper < 0.88:
            # The monitor alarms on what the oximeter reads, artifact included.
            out.append(Alarm(code="patient.spo2_low", message=f"Right radial SpO2 {self.displayed_spo2_upper * 100:.0f}%", priority=AlarmPriority.HIGH, source="patient"))
        if h is not None:
            if h.heart_rate == 0.0:
                out.append(Alarm(code="patient.asystole", message="ASYSTOLE: no ventricular complexes.", priority=AlarmPriority.HIGH, source="patient"))
            elif h.heart_rate < 40.0:
                out.append(Alarm(code="patient.brady", message=f"Extreme bradycardia, HR {h.heart_rate:.0f}.", priority=AlarmPriority.HIGH, source="patient"))
        for dev in (self.ecmo, self.impella, self.iabp, self.hm3, self.impella_rp, self.rvad, self.temp_lvad, self.pacemaker):
            if dev is not None:
                out.extend(dev.alarms())
        if self.lv_vent is not None:
            out.extend(self.lv_vent.alarms(self.ecmo is not None and self.ecmo.flow_lpm > 0.2))
        if self.crrt is not None and self.crrt.state != "stopped":
            out.extend(self.crrt.alarms())
        if h is not None and self.renal.urine_ml_h is not None and self.renal.urine_ml_h / max(self.labs.weight_kg, 1.0) < 0.3:
            out.append(Alarm(code="patient.oliguria", message=f"Urine output {self.renal.urine_ml_h:.0f} mL/h.", priority=AlarmPriority.ADVISORY, source="patient"))
        out.extend(self.ventilator_alarms())
        return out

    def frame(self) -> TelemetryFrame:
        w = self._wave
        chunk = WaveformChunk(
            sample_rate_hz=self.waveform_rate_hz,
            ecg=list(w["ecg"]),
            abp=list(w["abp"]),
            pap=list(w["pap"]),
            cvp=list(w["cvp"]),
            lvp=list(w["lvp"]),
            impella_motor_current=list(w["impella_motor_current"]) if self.impella else None,
            impella_placement_signal=list(w["impella_placement_signal"]) if self.impella else None,
            iabp_balloon_volume=list(w["iabp_balloon_volume"]) if self.iabp else None,
            iabp_balloon_pressure=list(w["iabp_balloon_pressure"]) if self.iabp else None,
            hm3_flow=list(w["hm3_flow"]) if self.hm3 else None,
            hm3_power=list(w["hm3_power"]) if self.hm3 else None,
            impella_rp_motor_current=list(w["impella_rp_motor_current"]) if self.impella_rp else None,
            impella_rp_placement_signal=list(w["impella_rp_placement_signal"]) if self.impella_rp else None,
            rvad_flow=list(w["rvad_flow"]) if self.rvad else None,
            temp_lvad_flow=list(w["temp_lvad_flow"]) if self.temp_lvad else None,
            lv_volume=list(w["lv_volume"]),
            rv_volume=list(w["rv_volume"]),
            rv_pressure=list(w["rv_pressure"]),
            aortic_flow=list(w["aortic_flow"]),
            mitral_flow=list(w["mitral_flow"]),
            ra_volume=list(w["ra_volume"]),
            la_volume=list(w["la_volume"]),
            tricuspid_flow=list(w["tricuspid_flow"]),
            pulmonic_flow=list(w["pulmonic_flow"]),
            paw=list(w["paw"]),
            vent_flow=list(w["vent_flow"]),
            vent_volume=list(w["vent_volume"]),
            la_pressure=list(w["la_pressure"]),
            aortic_root_pressure=list(w["aortic_root_pressure"]),
            mitral_regurgitant_flow=list(w["mitral_regurgitant_flow"]),
            pulmonary_vein_flow=list(w["pulmonary_vein_flow"]),
            systemic_vein_flow=list(w["systemic_vein_flow"]),
            vsd_flow=list(w["vsd_flow"]),
            lv_device_flow=list(w["lv_device_flow"]),
        )
        self._reset_waveforms()
        g = self.gas
        return TelemetryFrame(
            sim_time_s=round(self.time, 4),
            beat_index=self.circ.beat_index,
            vitals=self.vitals(),
            hemodynamics=self.hemodynamics,
            oxygenation=self.oxygenation(),
            ecmo=self.ecmo.status(
                None if g.pre_oxy_po2 is None else saturation(g.pre_oxy_po2),
                None if g.post_oxy_po2 is None else saturation(g.post_oxy_po2),
                self.ecmo_circuit_map(),
            ).model_copy(update={"surgical_vent": self.lv_vent.status() if self.lv_vent else None}) if self.ecmo else None,
            impella=self.impella.status() if self.impella else None,
            iabp=self.iabp.status() if self.iabp else None,
            heartmate3=self.hm3.status() if self.hm3 else None,
            impella_rp=self.impella_rp.status() if self.impella_rp else None,
            rvad=self._rvad_status() if self.rvad else None,
            temp_lvad=self._temp_lvad_status() if self.temp_lvad else None,
            ventilator=self.ventilator_out(),
            infusions={k: v for k, v in self.drugs.rates().items() if v > 0},
            alarms=self.alarms(),
            waveforms=chunk,
            labs=self.labs_live(),
            profile=compute_profile(self),
            crrt=self.crrt.status(self.labs.hemoglobin * 3.0 / 100.0) if self.crrt is not None and self.crrt.state != "stopped" else None,
            renal=self.renal.status(iap=self.intra_abdominal_pressure) if self.hemodynamics is not None else None,
            pacemaker=self.pacemaker.status() if self.pacemaker is not None else None,
            cxr_resulted=sum(1 for c in self.cxr_studies if c[2] <= self.time),
            cxr_pending=sum(1 for c in self.cxr_studies if c[2] > self.time),
            ecg_lead=self.monitor_lead,
            ecg_resulted=sum(1 for e in self.ecg_studies if e["data"] is not None and e["result_at"] <= self.time),
            ecg_pending=sum(1 for e in self.ecg_studies if e["data"] is None or e["result_at"] > self.time),
            pv=self.pv.metrics(),
            pv_loop=self.pv.take_new(),
        )

    def order_ecg(self) -> ECGStudy:
        if self.hemodynamics is None:
            raise ValueError("No completed heartbeat yet; record again in a moment")
        now = self.time
        acq = now + ecg12.EKG_ACQUIRE_DELAY_S
        self.ecg_studies.append({"id": len(self.ecg_studies) + 1, "ordered": now, "acquire_at": acq,
                                 "result_at": acq + ecg12.EKG_PRINT_S, "data": None})
        return self.ecg_out(self.ecg_studies[-1])

    def _record_ecgs(self) -> None:
        for e in self.ecg_studies:
            if e["data"] is None and self.time >= e["acquire_at"]:
                e["data"] = ecg12.acquire(self)
                e["acquire_at"] = self.time
                e["result_at"] = self.time + ecg12.EKG_PRINT_S

    def ecg_out(self, e: dict) -> ECGStudy:
        o = self.time_origin
        done = e["data"] is not None and e["result_at"] <= self.time
        base = dict(id=e["id"], ordered_at_s=round(e["ordered"] - o, 1), result_at_s=round(e["result_at"] - o, 1), resulted=done)
        if not done:
            return ECGStudy(**base)
        return ECGStudy(**base, acquired_at_s=round(e["acquire_at"] - o, 1), **e["data"])

    def order_cxr(self) -> CXRStudy:
        findings = cxr_findings(self)
        now = self.time
        sid = len(self.cxr_studies) + 1
        self.cxr_studies.append((sid, now, now + CXR_TURNAROUND_S, findings))
        return self.cxr_out(self.cxr_studies[-1])

    def cxr_out(self, study: tuple[int, float, float, CXRFindings]) -> CXRStudy:
        sid, shot, ready, findings = study
        done = ready <= self.time
        o = self.time_origin
        return CXRStudy(id=sid, ordered_at_s=round(shot - o, 1), result_at_s=round(ready - o, 1), resulted=done, findings=findings if done else None)

    def lab_report_out(self, report: LabReport) -> LabReportOut:
        done = report.resulted(self.time)
        o = self.time_origin
        return LabReportOut(id=report.id, panel=report.panel, label=report.label, ordered_at_s=round(report.ordered_at_s - o, 1),
                            result_at_s=round(report.result_at_s - o, 1), stat=report.stat, status="resulted" if done else "pending",
                            values=report.values if done else None)

    def lab_reports(self) -> list[LabReportOut]:
        return [self.lab_report_out(r) for r in self.labs.reports]

    def labs_live(self) -> LabsLive | None:
        live = self.labs.live()
        if live is None:
            return None
        return LabsLive(resulted_count=self.labs.resulted_count(self.time), pending_count=len(self.labs.reports) - self.labs.resulted_count(self.time),
                        lactate=round(self.lactate or LACTATE_BASELINE, 1), **live)

    # -------------------------------------------------------------- commands
    def apply_command(self, cmd: Command) -> None:
        c = self.circ
        match cmd:
            case SetECMO():
                if self.ecmo is None:
                    raise ValueError("No ECMO circuit attached")
                if cmd.rpm is not None:
                    self.ecmo.rpm = cmd.rpm
                if cmd.sweep_lpm is not None:
                    self.ecmo.sweep_lpm = cmd.sweep_lpm
                if cmd.fio2 is not None:
                    self.ecmo.fio2 = cmd.fio2
                if cmd.venous_return_fraction is not None and cmd.venous_return_fraction > 0 and self.ecmo.mode is not ECMOMode.VA:
                    raise ValueError("V-AV conversion needs a VA circuit")
                if cmd.clamped is not None:
                    self.ecmo.clamped = cmd.clamped
                if cmd.venous_return_fraction is not None:
                    self.ecmo.venous_return_fraction = cmd.venous_return_fraction
            case AdjustCannula():
                if self.ecmo is None:
                    raise ValueError("No ECMO circuit attached")
                self.last_cannula_change = self.ecmo.adjust_cannula(cmd.cannula, cmd.action)
            case ChangeCannula():
                if self.ecmo is None:
                    raise ValueError("No ECMO circuit attached")
                e = self.ecmo
                if cmd.action == "cancel":
                    if e.cannula_procedure is None:
                        raise ValueError("No cannula procedure in progress")
                    if e.exchange_remaining_s > 0.0:
                        raise ValueError("The lines are already clamped for the switch-over: finish it")
                    self.last_cannula_change = f"{e.cannula_procedure.label}: stopped before the switch-over."
                    e.cannula_procedure = None
                else:
                    if e.exchange_remaining_s > 0.0 or e.cannula_procedure is not None:
                        raise ValueError("A circuit procedure is already in progress")
                    proc = plan_cannula_change(e, cmd.action, cmd.cannula, cmd.site, cmd.size_fr, cmd.with_dpc)
                    timing = describe_timing(proc)
                    e.cannula_procedure = proc
                    if proc.prep_remaining_s <= 0.0:
                        self._cannula_switch_over()
                        self.pending_results.extend(self.cannula_events)  # same moment as the order
                        self.cannula_events.clear()
                    else:
                        self.pending_results.append(f"{proc.label}: {timing}.")
                    self.last_cannula_change = self.pending_results[-1]
            case EcmoCircuitAction():
                if self.ecmo is None:
                    raise ValueError("No ECMO circuit attached")
                if cmd.action in ("exchange_oxygenator", "add_parallel_oxygenator") and (self.ecmo.exchange_remaining_s > 0 or self.ecmo.cannula_procedure is not None):
                    raise ValueError("A circuit procedure is already in progress")
                if cmd.action == "exchange_oxygenator":
                    self.ecmo.exchange_oxygenator()
                elif cmd.action == "add_parallel_oxygenator":
                    self.ecmo.add_parallel_oxygenator()
                elif cmd.action == "remove_parallel_oxygenator":
                    self.ecmo.remove_parallel_oxygenator()
                elif cmd.action == "check_gas_supply":
                    self.pending_results.append(self.ecmo.check_gas_supply())
                else:
                    self.ecmo.air_in_circuit = False
            case SetImpella():
                imp = self.impella_rp if cmd.device == "impella_rp" else self.impella
                if imp is None:
                    raise ValueError("No right-sided microaxial pump attached" if cmd.device == "impella_rp" else "No microaxial pump attached")
                if cmd.p_level is not None:
                    imp.set_p_level(cmd.p_level)
                if cmd.position is not None:
                    is_rp = imp.model is ImpellaModel.RP
                    if is_rp and cmd.position in ("too_deep", "in_aorta"):
                        raise ValueError("Right-sided microaxial pump positions: correct, inlet_against_wall, outlet_in_rv")
                    if not is_rp and cmd.position == "outlet_in_rv":
                        raise ValueError("outlet_in_rv applies to the right-sided microaxial pump only")
                    imp.position = ImpellaPosition(cmd.position)
                    if cmd.position == "correct":
                        imp.inlet_proximity = 0.0  # repositioned under imaging: the inlet sits free again
                if cmd.inlet_proximity is not None:
                    imp.inlet_proximity = cmd.inlet_proximity
            case SetImpellaPurge():
                imp = self.impella_rp if cmd.device == "impella_rp" else self.impella
                if imp is None:
                    raise ValueError("No microaxial pump attached")
                if cmd.action == "flush" and not imp.flush_purge():
                    raise ValueError("Purge fully blocked: flushing failed, replace the purge cassette")
                if cmd.action == "replace_cassette":
                    imp.replace_purge_cassette()
                if cmd.dextrose_percent is not None:
                    imp.purge_dextrose_percent = cmd.dextrose_percent
                    imp._update_purge(0.0)
                if cmd.purge_resistance is not None:
                    imp.purge_resistance = cmd.purge_resistance
                if cmd.purge_leak is not None:
                    imp.purge_leak = cmd.purge_leak
            case InitiateECMO():
                if self.ecmo is not None:
                    raise ValueError("Already on ECMO")
                if self.la_fa_vad is not None:
                    raise ValueError("Remove the percutaneous LA-FA VAD before going on ECMO")
                if self.hm3 is not None and cmd.mode == "VA":
                    raise ValueError("VA-ECMO with a durable LVAD is not modelled")
                self.attach_ecmo(cmd.mode, rpm=cmd.rpm, sweep_lpm=cmd.sweep_lpm, fio2=cmd.fio2,
                                 return_site=cmd.return_site if cmd.mode == "VA" else "femoral")
                if not cmd.distal_perfusion and self.ecmo is not None:
                    self.ecmo.cannulae.dpc = None  # cannulated without an antegrade distal perfusion cannula
            case InsertImpella():
                if cmd.model == "RP":
                    if self.impella_rp is not None:
                        raise ValueError("A right-sided microaxial pump is already in place")
                    self.attach_impella_rp(cmd.p_level)
                    return
                if self.impella is not None:
                    raise ValueError("A microaxial pump is already in place")
                self.attach_impella(cmd.model, p_level=cmd.p_level)
            case SetTemporaryVAD():
                vad = self.rvad if cmd.vad == "rvad" else self.temp_lvad
                if vad is None:
                    raise ValueError(f"No temporary {cmd.vad.upper()} in place")
                if cmd.speed_rpm is not None:
                    vad.set_speed(cmd.speed_rpm)
                if cmd.low_flow_alarm_lpm is not None:
                    vad.low_flow_alarm_lpm = cmd.low_flow_alarm_lpm
                if cmd.restore_power:
                    vad.powered, vad.hand_crank = True, False
                if cmd.hand_crank is not None:
                    if cmd.hand_crank and vad.powered:
                        raise ValueError("Console has power: the hand crank is only for a power failure")
                    vad.hand_crank = cmd.hand_crank
                lafa = vad if isinstance(vad, PercutaneousLAFAVAD) else None
                if cmd.reposition:
                    if lafa is not None:
                        lafa.start_reposition()
                    elif vad.config != "RVAD":
                        raise ValueError("Reposition applies to the dual-lumen RVAD cannula or the transseptal LA-FA cannula")
                    else:
                        vad.position = "correct"
                if cmd.distal_perfusion or cmd.infusate_rate_ml_h is not None or cmd.infusate_action:
                    if lafa is None:
                        raise ValueError("Distal perfusion and infusate apply to the percutaneous LA-FA VAD")
                    if cmd.distal_perfusion:
                        lafa.place_distal_perfusion()
                    if cmd.infusate_rate_ml_h is not None:
                        lafa.set_infusate_rate(cmd.infusate_rate_ml_h)
                    if cmd.infusate_action == "clear_line":
                        lafa.clear_infusate_line()
                    elif cmd.infusate_action == "change_bag":
                        lafa.change_infusate_bag()
                if cmd.oxygenator is not None:
                    if cmd.oxygenator and self.ecmo is not None:
                        raise ValueError("Already on ECMO: the ECMO membrane is doing the gas exchange")
                    other = self.temp_lvad if vad is self.rvad else self.rvad
                    if cmd.oxygenator and other is not None and other.oxygenator:
                        raise ValueError("The other pump already has an oxygenator in its circuit")
                    vad.set_oxygenator(cmd.oxygenator)
                if cmd.sweep_lpm is not None:
                    vad.set_sweep(cmd.sweep_lpm)
                if cmd.fio2 is not None:
                    vad.set_fio2(cmd.fio2)
                if cmd.exchange_oxygenator:
                    vad.start_oxygenator_exchange()
            case InsertTemporaryVAD():
                if (self.rvad if cmd.config == "RVAD" else self.temp_lvad) is not None:
                    raise ValueError(f"A temporary {cmd.config} is already in place")
                if cmd.cannula == "LA_FA_Transseptal":
                    if cmd.config != "LVAD":
                        raise ValueError("The transseptal LA-FA pump is a left-sided device")
                    self.attach_percutaneous_lvad(cmd.speed_rpm if cmd.speed_rpm >= 3000 else 3000.0, cmd.arterial_fr)
                else:
                    if cmd.speed_rpm > 5500:
                        raise ValueError("Speed must be 0-5500 rpm")
                    self.attach_temporary_vad(cmd.config, cmd.speed_rpm, cmd.inflow_site)
            case InsertLVVent():
                self.attach_lv_vent(cmd.site, cmd.size_fr, cmd.open_pct)
            case SetLVVent():
                vent = self.lv_vent
                if vent is None:
                    raise ValueError("No surgical vent in place")
                if cmd.open_pct is not None:
                    vent.set_open(cmd.open_pct)
                if cmd.action == "flush":
                    self.last_cannula_change = vent.flush()
                elif cmd.action == "revise":
                    vent.revise()
            case SetIABP():
                if self.iabp is None:
                    raise ValueError("No IABP attached")
                if cmd.pumping is not None:
                    self.iabp.set_pumping(cmd.pumping)
                if cmd.ratio is not None:
                    self.iabp.ratio = cmd.ratio
                if cmd.trigger is not None:
                    self.iabp.set_trigger(cmd.trigger)
                if cmd.augmentation_pct is not None:
                    self.iabp.set_augmentation(cmd.augmentation_pct)
                if cmd.position is not None:
                    self.iabp.set_position(cmd.position)
                if cmd.balloon_volume_ml is not None:
                    self.iabp.exchange_balloon(float(cmd.balloon_volume_ml))
                self.iabp.set_timing(cmd.inflate_offset_ms, cmd.deflate_offset_ms)
            case InsertIABP():
                if self.iabp is not None:
                    raise ValueError("An IABP is already in place")
                if self.hm3 is not None:
                    raise ValueError("Not with a durable LVAD in place")
                self.attach_iabp(cmd.balloon_volume_ml, cmd.ratio)
            case ChestTube():
                if cmd.action == "remove":
                    if cmd.site not in self.chest_tubes:
                        raise ValueError(f"No {cmd.site.replace('_', ' ')} chest tube in place")
                    del self.chest_tubes[cmd.site]
                else:
                    if cmd.site in self.chest_tubes:
                        raise ValueError(f"A {cmd.site.replace('_', ' ')} chest tube is already in place")
                    self.chest_tubes[cmd.site] = cmd.route or ("lateral" if cmd.site.endswith("pleural") else "subxiphoid")
            case SetHeartMate3():
                if self.hm3 is None:
                    raise ValueError("No durable LVAD attached")
                speed = cmd.speed_rpm if cmd.speed_rpm is not None else self.hm3.speed_set
                if cmd.speed_ramp == "abort":
                    self.hm3.abort_ramp()
                if cmd.reconnect_driveline:
                    self.hm3.driveline_connected = True
                if cmd.power_source is not None:
                    self.hm3.power_source = cmd.power_source
                if cmd.low_flow_alarm_lpm is not None:
                    self.hm3.low_flow_threshold = cmd.low_flow_alarm_lpm
                if cmd.speed_ramp == "start":
                    self.hm3.start_ramp(c.t)
                    return
                if cmd.speed_rpm is None and cmd.low_speed_limit_rpm is None:
                    if cmd.artificial_pulse is not None:
                        self.hm3.artificial_pulse = cmd.artificial_pulse
                    return
                if self.hm3.ramp is not None and self.hm3.ramp.state == "running":
                    raise ValueError("Speed ramp running: abort it before changing the speed")
                if cmd.low_speed_limit_rpm is not None:
                    low = cmd.low_speed_limit_rpm
                elif cmd.speed_rpm is not None:
                    low = speed - 400.0
                else:
                    low = self.hm3.low_speed_limit
                if low > speed:
                    raise ValueError("Low speed limit must not exceed the set speed")
                self.hm3.set_speed(speed, low)
                if cmd.artificial_pulse is not None:
                    self.hm3.artificial_pulse = cmd.artificial_pulse
            case RelieveTamponade():
                if self.baseline_params.pericardial_pressure <= 0.5:
                    raise ValueError("No pericardial collection under pressure to drain")
                if self.tamponade_relief_at is None:
                    self.tamponade_relief_at = c.t + TAMPONADE_RELIEF_DELAY_S
            case ConnectPacemaker():
                self.attach_pacemaker(cmd.lead_type, cmd.atrial_wires, mode=cmd.mode, rate=cmd.rate,
                                      a_output_ma=cmd.a_output_ma, v_output_ma=cmd.v_output_ma, pacing_on=cmd.pacing_on)
            case SetPacemaker():
                if self.pacemaker is None:
                    raise ValueError("No temporary pacemaker connected")
                self.pacemaker.program(**cmd.model_dump(exclude={"type"}))
            case PacemakerAction():
                pm = self.pacemaker
                if pm is None:
                    raise ValueError("No temporary pacemaker connected")
                if cmd.action == "threshold_test":
                    pm.threshold_test(cmd.chamber)
                elif cmd.action == "sensing_test":
                    pm.sensing_test(cmd.chamber)
                elif cmd.action == "emergency_pacing":
                    pm.emergency_pacing()
                elif cmd.action == "change_battery":
                    pm.change_battery()
                elif cmd.action == "reconnect_cables":
                    pm.reconnect()
                else:
                    pm.reposition_lead()
            case RemoveDevice():
                if getattr(self, cmd.device) is None:
                    raise ValueError(f"No {cmd.device} in place")
                self.remove_device(cmd.device)
            case GiveVolume():
                if cmd.ml < 0:
                    if self._refill_pending_ml <= 0.5:
                        self._pre_bleed_volume_ml = c.total_volume
                    self._refill_pending_ml += REFILL_FRACTION * -cmd.ml
                c.add_volume(cmd.ml)
                self.labs.on_volume_change(cmd.ml, "blood" if cmd.ml < 0 else "free", c.total_volume)
                self.renal.chart(cmd.ml)
            case AdministerBolus():
                if cmd.fluid == "crystalloid":
                    self._fluid_into_tight_abdomen(cmd.ml)
                c.add_volume(cmd.ml)
                self.labs.on_volume_change(cmd.ml, "prbc" if cmd.fluid == "prbc" else "free", c.total_volume)
                self.renal.chart(cmd.ml)
                if cmd.fluid == "crystalloid":
                    self._crystalloid_excess_ml += cmd.ml * (1.0 - CRYSTALLOID_RETAINED_FRACTION)
            case SetInfusion():
                self.drugs.set_rate(Drug(cmd.drug), cmd.dose)
            case SetPatient():
                p = self.baseline_params
                changes: dict[str, object] = {}
                if cmd.heart_rate is not None:
                    changes["heart_rate"] = cmd.heart_rate
                    self._care_targets.pop("hr", None)
                if cmd.lv_contractility is not None:
                    changes["lv"] = replace(p.lv, ees=cmd.lv_contractility)
                if cmd.rv_contractility is not None:
                    changes["rv"] = replace(p.rv, ees=cmd.rv_contractility)
                if cmd.svr is not None:
                    changes["svr"] = cmd.svr
                if cmd.pvr is not None:
                    changes["pvr"] = cmd.pvr
                if cmd.pericardial_pressure is not None:
                    changes["pericardial_pressure"] = cmd.pericardial_pressure
                if cmd.rhythm is not None:
                    changes["rhythm"] = cmd.rhythm
                if cmd.renal_injury is not None:
                    self.renal.set_injury(cmd.renal_injury)
                if cmd.variability is not None:
                    changes["variability"] = cmd.variability
                if changes:
                    self._set_baseline(**changes)
                r = self.gas.params
                if cmd.shunt_fraction is not None:
                    r.shunt_fraction = cmd.shunt_fraction
                if cmd.ventilator_fio2 is not None:
                    r.fio2 = cmd.ventilator_fio2
                if cmd.peep is not None:
                    r.peep = cmd.peep
                if cmd.alveolar_ventilation_lpm is not None:
                    r.alveolar_ventilation_lpm = cmd.alveolar_ventilation_lpm
                if cmd.metabolic_rate is not None:
                    r.vo2_ml_min = 250.0 * cmd.metabolic_rate
                    r.vco2_ml_min = 200.0 * cmd.metabolic_rate
                    self._care_targets.pop("vo2", None)
                if cmd.hemoglobin_g_dl is not None:
                    self.labs.set_hemoglobin(cmd.hemoglobin_g_dl)
                    r.hemoglobin = self.labs.hemoglobin
                if cmd.catecholamine_resistance is not None:
                    self.drugs.alpha_resistance = cmd.catecholamine_resistance
                    self.circ.params = self._effective_params()
                if cmd.structural_mr is not None:
                    self._set_baseline(structural_mr=cmd.structural_mr)
                if cmd.aortic_regurgitation is not None:
                    self._set_baseline(r_aortic_regurgitation=ar_resistance(cmd.aortic_regurgitation))
                if cmd.lvot_obstruction is not None:
                    self._set_baseline(lvot_obstruction=cmd.lvot_obstruction)
                if cmd.vsd_severity is not None:
                    self._set_baseline(vsd_conductance=cmd.vsd_severity * VSD_MAX_CONDUCTANCE)
            case BedsideCare():
                self._bedside_care(cmd)
            case SetVentilator():
                r = self.gas.params
                if cmd.fio2 is not None:
                    r.fio2 = cmd.fio2
                if cmd.peep is not None:
                    r.peep = cmd.peep
                changes = {k: getattr(cmd, k) for k in ("mode", "rate", "tidal_volume_ml", "inspiratory_pressure", "ti_s", "ett_id_mm", "atc_percent") if getattr(cmd, k) is not None}
                if changes:
                    self.vent.change(**changes)
                    if "tidal_volume_ml" in changes:
                        r.tidal_volume_ml = changes["tidal_volume_ml"]  # type: ignore[assignment]
                if cmd.intubate is not None and cmd.intubate != bool(self.vent.intubated):
                    self.vent.intubated = cmd.intubate
                    self.vent.mechanics.disconnected = False
                    self.vent.reset_reference()
                if cmd.reconnect:
                    self.vent.mechanics.disconnected = False
                if cmd.suction_ett:
                    self.vent.mechanics.ett_obstruction = 0.0
                if cmd.bronchodilator:
                    # Each dose relieves ~65% of the bronchospasm above the patient's baseline airways.
                    r_now = self.vent.mechanics.airway_resistance
                    self._airway_r_target = BASE_AIRWAY_RESISTANCE + BRONCHODILATOR_RESIDUAL * max(0.0, r_now - BASE_AIRWAY_RESISTANCE)
                    self._airway_r_raw = r_now
                    self._bronchodilator_s = BRONCHODILATOR_WINDOW_S
            case DrawABG():
                self.last_abg = self.blood_gas(cmd.site)
            case OrderLabPanel():
                self.last_lab = self.labs.order(self, cmd.panel, cmd.stat)
            case OrderCXR():
                self.order_cxr()
            case OrderECG():
                self.order_ecg()
            case SetMonitorLead():
                self.monitor_lead = cmd.lead
                if self.monitor_ecg is not None:
                    self.monitor_ecg.lead = cmd.lead
            case TransfuseBloodProduct():
                ml = PRODUCT_ML[cmd.product] * cmd.units
                c.add_volume(ml)
                self.labs.on_volume_change(ml, cmd.product, c.total_volume)
                self.renal.chart(ml)
                self.labs.transfused[cmd.product] += cmd.units
            case StartCRRT():
                self.attach_crrt(cmd.access, modality=cmd.modality, blood_flow_ml_min=cmd.blood_flow_ml_min, dialysate_ml_h=cmd.dialysate_ml_h,
                                 replacement_ml_h=cmd.replacement_ml_h, replacement_site=cmd.replacement_site, net_uf_ml_h=cmd.net_uf_ml_h,
                                 anticoagulation=cmd.anticoagulation)
            case SetCRRT():
                if self.crrt is None or self.crrt.state == "stopped":
                    raise ValueError("CRRT is not running")
                self.crrt.configure(**cmd.model_dump(exclude={"type"}, exclude_none=True))
            case CRRTAction():
                if self.crrt is None or self.crrt.state == "stopped":
                    raise ValueError("CRRT is not running")
                if cmd.action in ("stop_return_blood", "stop_no_return"):
                    back = self.crrt.stop(return_blood=cmd.action == "stop_return_blood")
                else:
                    back = self.crrt.action(cmd.action)
                if back:
                    self._circuit_blood(back)
                if self.crrt.state == "stopped":  # whatever was not returned is lost
                    self.renal.other_out_ml += self._circuit_held_ml
                    self._circuit_held_ml = 0.0
            case AdministerDiuretic():
                self.renal.give_diuretic(cmd.dose_mg * (40.0 if cmd.drug == "bumetanide" else 1.0))
            case AdministerDrugDose():
                drug = DoseDrug(cmd.drug)
                self.drugs.give_dose(drug, cmd.dose if cmd.dose is not None else DOSE_DEFAULT[drug])
            case InjectFault():
                self._inject_fault(cmd)

    def _inject_fault(self, cmd: InjectFault) -> None:
        s = cmd.severity
        if cmd.fault == "ecmo_membrane_clot" and self.ecmo:
            self.ecmo.membrane_clot = s
        elif cmd.fault == "oxygenator_thrombosis" and self.ecmo:
            self.ecmo.oxygenator_thrombus = s
        elif cmd.fault == "oxygenator_co2_failure" and self.ecmo:
            self.ecmo.co2_failure = s
        elif cmd.fault == "sweep_delivery_failure" and self.ecmo:
            self.ecmo.sweep_delivery_loss = min(0.95, s)
        elif cmd.fault == "vv_cannula_malposition" and self.ecmo:
            # Graded: severity 1 = tips ~close together (35% positional recirculation), 0 = well placed.
            self.ecmo.cannula_malposition = s > 0
            self.ecmo.base_recirculation = 0.05 + 0.30 * s
        elif cmd.fault == "iabp_helium_leak" and self.iabp:
            self.iabp.helium_leak_ml_per_s = 2.0 * s
            self.iabp.blood_in_gas_line = s > 0.0  # a ruptured membrane lets blood into the shuttle gas
        elif cmd.fault == "iabp_trigger_loss" and self.iabp:
            self.iabp.ecg_lead_off = s > 0
        elif cmd.fault == "hm3_driveline_disconnect" and self.hm3:
            self.hm3.driveline_connected = s <= 0
        elif cmd.fault == "hm3_outflow_twist" and self.hm3:
            self.hm3.outflow_obstruction = s
        elif cmd.fault == "hm3_thrombosis" and self.hm3:
            self.hm3.thrombus_burden = s
        elif cmd.fault == "dpc_occlusion" and self.ecmo and self.ecmo.cannulae.dpc is not None:
            self.ecmo.cannulae.dpc.patent = s <= 0
        elif cmd.fault == "vent_disconnect":
            self.vent.mechanics.disconnected = s > 0
        elif cmd.fault == "ett_obstruction":
            self.vent.mechanics.ett_obstruction = s
        elif cmd.fault == "bronchospasm":
            self.vent.mechanics.airway_resistance = BASE_AIRWAY_RESISTANCE + 32.0 * s
            self._airway_r_raw, self._bronchodilator_s = None, 0.0
        elif cmd.fault == "circuit_air" and self.ecmo:
            self.ecmo.air_in_circuit = s > 0
        elif cmd.fault == "impella_thrombosis" and self.impella:
            self.impella.thrombus = s
        elif cmd.fault == "impella_rp_migration" and self.impella_rp:
            self.impella_rp.position = ImpellaPosition.OUTLET_IN_RV if s > 0 else ImpellaPosition.CORRECT
        elif cmd.fault == "rvad_outflow_migration" and self.rvad:
            self.rvad.position = "outlet_in_rv" if s > 0 else "correct"
        elif cmd.fault in ("rvad_power_failure", "temp_lvad_power_failure") and (vad := self.rvad if cmd.fault.startswith("rvad") else self.temp_lvad):
            vad.powered = s <= 0
            if vad.powered:
                vad.hand_crank = False
        elif cmd.fault == "rvad_oxygenator_clot" and self.rvad and self.rvad.oxygenator:
            self.rvad.membrane_clot = s
        elif cmd.fault == "rvad_sweep_failure" and self.rvad and self.rvad.oxygenator:
            self.rvad.sweep_lpm = 0.0 if s > 0 else 2.0
        elif cmd.fault in ("rvad_circuit_thrombus", "temp_lvad_circuit_thrombus") and (vad := self.rvad if cmd.fault.startswith("rvad") else self.temp_lvad):
            vad.thrombus = s
        elif cmd.fault.startswith("la_fa_") and (lafa := self.la_fa_vad) is not None:
            if cmd.fault == "la_fa_cannula_migration":
                lafa.migrate(s)
            elif cmd.fault == "la_fa_infusate_occlusion":
                lafa.infusate_occlusion = s
            elif cmd.fault == "la_fa_infusate_disconnect":
                lafa.infusate_disconnected = s > 0
            elif cmd.fault == "la_fa_limb_ischemia":
                lafa.limb_risk = s
        elif cmd.fault == "lv_vent_thrombus" and self.lv_vent:
            self.lv_vent.thrombus = s
            self.lv_vent.clot_progressing = s > 0
        elif cmd.fault == "crrt_filter_clotting" and self.crrt and self.crrt.state != "stopped":
            self.crrt.clot_rate_extra = s / 360.0  # clots over ~6 min at full severity
        elif cmd.fault == "crrt_access_obstruction" and self.crrt and self.crrt.access == "catheter":
            self.crrt.access_obstruction = s
        elif cmd.fault == "crrt_return_occlusion" and self.crrt and self.crrt.state != "stopped":
            self.crrt.return_occlusion = s
        elif cmd.fault == "crrt_air" and self.crrt and self.crrt.state != "stopped":
            self.crrt.air = s > 0
        elif cmd.fault.startswith("crrt_"):
            pass  # scripted CRRT fault while no CRRT is running: nothing to break
        elif cmd.fault.startswith("pacing_"):
            pm = self.pacemaker
            if pm is None:
                return  # scripted pacing fault with no pacemaker connected: nothing to break
            if cmd.fault == "pacing_threshold_rise":
                pm.threshold_rise = 1.0 + 5.0 * s  # severity 1: a 2.5 mA epicardial threshold climbs to 15 mA
            elif cmd.fault == "pacing_oversensing":
                pm.noise_mv = 4.0 * s
            elif cmd.fault == "pacing_undersensing":
                pm.undersensing = s
            elif cmd.fault == "pacing_lead_dislodgement":
                pm.dislodged = s > 0 and pm.lead_type == "transvenous"
                if pm.lead_type == "epicardial" and s > 0:
                    pm.threshold_rise = max(pm.threshold_rise, 1.0 + 7.0 * s)  # wire pulled out of the myocardium
            elif cmd.fault == "pacing_cable_disconnect":
                pm.cable_disconnected = s > 0
            elif cmd.fault == "pacing_battery_depletion":
                pm.battery_pct = max(0.0, 100.0 * (1.0 - s))
        elif cmd.fault == "acute_kidney_injury":
            self.renal.set_injury(max(self.renal.injury, s))
        elif cmd.fault == "hit":
            if s > 0:
                self.labs.start_hit()
            else:
                self.labs.hit = False
        else:
            raise ValueError(f"Fault {cmd.fault} needs its device attached")
