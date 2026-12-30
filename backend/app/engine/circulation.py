"""Closed-loop lumped-parameter model of the adult cardiovascular system.

Eight compartments in series form a closed loop, so blood volume is conserved:

    systemic veins -> RA -> RV -> pulmonary arteries -> pulmonary veins -> LA
    -> LV -> systemic arteries -> systemic veins

* Atria are small time-varying-elastance chambers. Their contraction follows the P wave
  (PR interval) in sinus rhythm, is absent in atrial fibrillation (loss of atrial kick) and
  runs at its own rate in AV dissociation (complete heart block, VT), so an atrial beat that
  falls while the AV valve is shut produces a cannon a wave. Venous inflow to the atria is
  valveless, so atrial pressure waves (a, v; x and y descents) reach the CVP trace.

* Ventricles use a time-varying elastance model (Suga/Sagawa): the end-systolic
  pressure-volume relation (ESPVR) is linear with slope ``ees`` (contractility),
  the end-diastolic relation (EDPVR) is exponential. Pericardial pressure
  (tamponade) is added to both ventricles.
* Vessels are linear compliances; resistances connect them; valves are ideal
  diodes with a small forward resistance (optional aortic regurgitation).
* A bronchial/Thebesian shunt from the systemic arteries to the pulmonary veins
  keeps filling the LV even when the RV is fully bypassed (the mechanism behind
  LV distension on VA-ECMO).

Units: volume mL, pressure mmHg, flow mL/s, time s, resistance mmHg*s/mL,
compliance mL/mmHg, elastance mmHg/mL.

Mechanical support devices do not live here. They are coupled in
``mcs_coupling.py`` as extra flows between compartments, passed to ``step``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from app.engine.rhythm import (  # noqa: F401  (re-exported for older imports)
    ATRIAL_ESCAPE_PERIOD_S,
    PACED_BEAT_CONTRACTILITY,
    PAUSE_BOUNDARY_S,
    PR_INTERVAL_S,
    ConductionSystem,
    afib_rr_factor,
)

DEFAULT_VARIABILITY = 1.0  # physiological HR/BP variability for new patients (tests pin it to 0)

# Compartment indices (atria appended so the original indices are unchanged)
SV, RV, PA, PV, LV, SA, RA, LA, AO = range(9)
COMPARTMENTS = ("systemic_veins", "rv", "pulmonary_arteries", "pulmonary_veins", "lv", "systemic_arteries", "ra", "la",
                "aortic_root")

@dataclass(frozen=True)
class VentricleParams:
    ees: float  # end-systolic elastance (contractility), mmHg/mL
    v0: float  # unstressed volume, mL
    edpvr_a: float  # EDPVR scale, mmHg
    edpvr_b: float  # EDPVR stiffness exponent, 1/mL


@dataclass(frozen=True)
class AtriumParams:
    e_min: float  # passive (relaxed) elastance, mmHg/mL
    e_max: float  # peak active elastance, mmHg/mL
    v0: float  # unstressed volume, mL


@dataclass(frozen=True)
class CirculationParams:
    heart_rate: float = 75.0
    lv: VentricleParams = field(default_factory=lambda: VentricleParams(ees=2.3, v0=15.0, edpvr_a=0.45, edpvr_b=0.026))
    rv: VentricleParams = field(default_factory=lambda: VentricleParams(ees=0.75, v0=25.0, edpvr_a=0.30, edpvr_b=0.022))
    # Vessel compliances (mL/mmHg) and unstressed volumes (mL)
    c_sa: float = 1.5
    v0_sa: float = 643.8
    # Proximal aorta (aortic root / ascending aorta), the compartment the left ventricle actually
    # ejects into. It is small and stiff next to the rest of the arterial tree, and it empties into it
    # through the conduit resistance below. That is what makes root pressure rise fast in early
    # ejection, peak in mid-systole and then fall again while the valve is still open: the
    # pressure-volume loop gets its rounded top, and the aortic valve shuts at the incisura, well
    # below peak systolic pressure, instead of at the top of the loop.
    c_ao: float = 0.18
    v0_ao: float = 40.0
    r_conduit: float = 0.040  # aortic root -> rest of the arterial tree (mmHg*s/mL)
    l_conduit: float = 0.00035  # inertia of the aortic blood column (mmHg*s^2/mL)
    # The atria took their share of the old venous capacitance (veins + atrium were one compartment).
    c_sv: float = 56.0
    v0_sv: float = 2885.0
    c_pa: float = 4.0
    v0_pa: float = 100.0
    c_pv: float = 4.0
    v0_pv: float = 325.0
    # Resistances (mmHg*s/mL). 1 Wood unit = 0.06 mmHg*s/mL.
    svr: float = 0.95
    pvr: float = 0.09
    r_mitral: float = 0.005
    r_aortic: float = 0.006
    r_tricuspid: float = 0.004
    r_pulmonic: float = 0.004
    # Inertance of the blood column in the outflow tract and great vessel (mmHg*s^2/mL). Blood has
    # mass, so ejection flow lags the pressure gradient: it keeps rising after the ventricle has
    # passed its peak and keeps running briefly once ventricular pressure has fallen below arterial.
    # Together with the aortic root compartment above, this is what gives the pressure-volume loop its
    # rounded (convex) ejection limb, with peak ventricular pressure a little past the middle of
    # ejection rather than at end-systole, and it sets up the incisura. The RV
    # inertance is kept small: its short, low-gradient ejection is very sensitive to it.
    l_aortic: float = 0.00025
    l_pulmonic: float = 0.00005
    # Characteristic impedance of the semilunar valve and its outflow tract (mmHg*s/mL): the small
    # pressure difference between the ventricle and the vessel beyond it while blood is moving. On the
    # left it is small, because the aortic root compartment above now carries the ejection load; the
    # pulmonary drop is added back to the displayed PA trace, so it is not read as a gradient.
    z_aortic: float = 0.002
    z_pulmonic: float = 0.004
    r_bronchial: float = 30.0
    r_aortic_regurgitation: float | None = None  # None = competent valve
    # Functional (secondary) mitral regurgitation, 0-1: annular dilation in a distended LV. The leak
    # opens as LV volume rises past mr_onset_ml above the LV unstressed volume and is full ~120 mL later,
    # so decompressing the LV (or venting the LA) shrinks it. 0 = competent valve (default).
    functional_mr: float = 0.0
    mr_onset_ml: float = 140.0
    # Structural (primary) mitral regurgitation, 0-1, e.g. papillary muscle rupture: a fixed flail
    # orifice regardless of LV size. Its effective conductance adds to the functional leak.
    structural_mr: float = 0.0
    # Interventricular (septal) dependence. The two ventricles share a septum inside one pericardium,
    # so a right ventricle under high pressure bows the septum into the left ventricle: the LV then
    # needs a higher filling pressure for the same volume, and at a fixed filling pressure it holds
    # less blood. ``septal_coupling`` is the share of the RV's transmural pressure above
    # ``septal_onset_mmhg`` that the LV feels as extra pressure from outside. Volume loading a failing,
    # already distended RV therefore STEALS left-sided preload instead of adding to it - the trap
    # behind a fluid bolus for a low-flow durable LVAD alarm. 0 (default) leaves every existing case
    # untouched; cases that teach right-heart failure turn it on with ``septal_coupling``.
    septal_coupling: float = 0.0
    septal_onset_mmhg: float = 8.0
    # Ventricular septal defect: conductance (mL/s per mmHg) between LV and RV. Flow follows the
    # instantaneous LV-RV gradient, so it reverses (right-to-left) when the RV pressure exceeds the LV's.
    vsd_conductance: float = 0.0
    # Dynamic LVOT obstruction substrate, 0-1 (septal bulge + systolic anterior motion of the mitral
    # leaflet, e.g. stress cardiomyopathy with hyperdynamic base). Outflow resistance rises late in
    # systole as the LV cavity empties: more contractility, less preload or less afterload make it worse.
    # SAM also pulls the leaflet open (MR).
    lvot_obstruction: float = 0.0
    # Drug-driven contractility relative to the patient's own (effective / baseline LV Ees): inotropes raise ejection
    # velocity and drag the mitral leaflet into the outflow tract (Venturi / flow drag), beta-blockade does the opposite.
    lvot_inotropy: float = 1.0
    pericardial_pressure: float = 0.0  # tamponade, mmHg (applied to atria and ventricles)
    # Change in pleural pressure from mechanical ventilation (relative to the calibration settings),
    # mmHg: applied to the heart chambers and pulmonary vessels. PVR multiplier from lung inflation.
    intrathoracic_pressure: float = 0.0
    pvr_lung_factor: float = 1.0
    # Atria and their (valveless) venous inlets
    ra: AtriumParams = field(default_factory=lambda: AtriumParams(e_min=0.07, e_max=0.3, v0=15.0))
    la: AtriumParams = field(default_factory=lambda: AtriumParams(e_min=0.16, e_max=0.4, v0=25.0))
    r_ra_inflow: float = 0.005
    r_la_inflow: float = 0.002
    # Native rhythm. sinus: atria contract one PR interval before each QRS. afib_rvr: no organised
    # atrial contraction (loss of atrial kick) and irregular RR. complete_heart_block / vtach: atria
    # beat at their own rate (AV dissociation, cannon a waves). Ventricular rate is heart_rate.
    rhythm: str = "sinus"  # sinus | afib_rvr | vtach | complete_heart_block | junctional
    # Physiological variability (0 = metronome): respiratory sinus arrhythmia, respiratory swings in
    # intrathoracic pressure, slow vasomotor drift. Deterministic, so rooms stay replayable.
    variability: float = field(default_factory=lambda: DEFAULT_VARIABILITY)

    def with_changes(self, **kwargs: object) -> "CirculationParams":
        return replace(self, **kwargs)  # type: ignore[arg-type]


def activation(t_in_beat: float, period: float) -> float:
    """Normalised ventricular activation e(t) in [0, 1] (0 = fully relaxed)."""
    t_contract = 0.30 * math.sqrt(period)
    t_relax = 0.5 * t_contract
    if t_in_beat < t_contract:
        return 0.5 * (1.0 - math.cos(math.pi * t_in_beat / t_contract))
    if t_in_beat < t_contract + t_relax:
        return 0.5 * (1.0 + math.cos(math.pi * (t_in_beat - t_contract) / t_relax))
    return 0.0


def atrial_activation(tau: float, period: float) -> float:
    """Normalised atrial activation in [0, 1], tau = time since atrial systole began.
    Contraction ~0.11 s, relaxation ~0.09 s (shorter at fast rates)."""
    if tau < 0.0:
        return 0.0
    k = min(1.0, math.sqrt(period / 0.8))
    t_c = 0.11 * k
    t_r = 0.09 * k
    if tau < t_c:
        return 0.5 * (1.0 - math.cos(math.pi * tau / t_c))
    if tau < t_c + t_r:
        return 0.5 * (1.0 + math.cos(math.pi * (tau - t_c) / t_r))
    return 0.0


MR_CONDUCTANCE = 2.0  # mL/s per mmHg LV-LA gradient at full functional MR (EROA ~0.4 cm2 equivalent)
MR_SPAN_ML = 120.0
STRUCTURAL_MR_CONDUCTANCE = 6.0  # flail leaflet (papillary muscle rupture) at severity 1
LVOT_R_MAX = 3.0  # mmHg*s/mL added outflow resistance per unit SAM contact (contact can reach 4x)
LVOT_ONSET_ML = 80.0  # LV volume above unstressed volume at which septal-leaflet contact starts
LVOT_SPAN_ML = 50.0  # contact = ((onset - volume) / span)^2
SAM_MR_CONDUCTANCE = 1.0  # mL/s/mmHg mitral leak with full SAM at severity 1
ATRIAL_MAX_ACTIVE_MMHG = 8.0  # an atrium cannot generate more active pressure than this, however full


def atrial_pressure(volume: float, ap: AtriumParams, e: float, p_peri: float) -> float:
    dv = volume - ap.v0
    active = min(e * (ap.e_max - ap.e_min) * max(dv, 0.0), ATRIAL_MAX_ACTIVE_MMHG * e)
    # Below its unstressed volume the thin-walled atrium collapses: pressure falls steeply, which
    # stops it emptying further (an empty atrium cannot fill the ventricle).
    passive = ap.e_min * dv if dv >= 0 else -2.0 * (math.exp(min(-dv / 8.0, 30.0)) - 1.0)
    return passive + active + p_peri


def ventricular_pressure(volume: float, vp: VentricleParams, e: float, p_peri: float) -> float:
    dv = volume - vp.v0
    p_es = vp.ees * dv
    # Clamp the exponent so a grossly over-filled ventricle cannot overflow.
    p_ed = vp.edpvr_a * (math.exp(min(vp.edpvr_b * dv, 50.0)) - 1.0)
    # Active contraction can only add pressure: a severely failing, over-distended ventricle
    # whose ESPVR lies below its EDPVR generates no systolic pressure rise (no ejection).
    return p_ed + e * max(0.0, p_es - p_ed) + p_peri


@dataclass
class Pressures:
    sv: float
    rv: float
    pa: float
    pv: float
    lv: float
    sa: float
    ra: float = 0.0
    la: float = 0.0
    ao: float = 0.0  # aortic root (proximal aorta): the pressure the LV ejects against


@dataclass
class NativeFlows:
    tricuspid: float
    pulmonic: float
    pulmonary: float
    mitral: float
    aortic: float  # forward flow through the aortic valve (negative = regurgitation)
    systemic: float
    bronchial: float
    ra_inflow: float = 0.0  # systemic veins -> RA (valveless, may reverse with atrial contraction)
    la_inflow: float = 0.0  # pulmonary veins -> LA
    mitral_regurgitation: float = 0.0  # LV -> LA backflow through a functionally regurgitant mitral valve
    vsd: float = 0.0  # LV -> RV through a ventricular septal defect (negative = right-to-left)
    conduit: float = 0.0  # aortic root -> rest of the arterial tree (may reverse, e.g. under an IABP)


@dataclass
class ExternalFlows:
    """Flows imposed by mechanical support devices (mL/s, positive = in direction named)."""

    lv_to_sa: float = 0.0  # Impella, HeartMate 3
    sv_to_sa: float = 0.0  # VA-ECMO (venous drainage -> arterial return)
    sv_to_sv: float = 0.0  # VV-ECMO (hemodynamically neutral)
    ra_to_pa: float = 0.0  # Impella RP, temporary RVAD
    ra_to_rv: float = 0.0  # RVAD outflow fallen back into the RV
    la_to_sa: float = 0.0  # temporary LVAD with left atrial inflow, surgical LA vent
    pa_to_sa: float = 0.0  # surgical PA vent into the VA-ECMO venous line
    ra_to_sa: float = 0.0  # percutaneous LA-FA VAD inflow migrated into the RA (right-to-left shunt)


class LumpedCirculation:
    """Deterministic time-varying-elastance circulation. Integrated with explicit Euler."""

    def __init__(self, params: CirculationParams | None = None) -> None:
        self.params = params or CirculationParams()
        self.t = 0.0
        self.t_in_beat = 0.0  # time since the last ventricular depolarisation
        self.beat_index = 0  # beat boundaries (ventricular beats, plus pause bookkeeping in asystole)
        self.conduction = ConductionSystem(self.params)
        self._last_boundary = 0.0
        self.last_boundary_pause = False  # the beat just closed was a pause (no ventricular beat)
        # Dynamic (zero-mean) variability inputs, set by the coupling layer every few ms.
        self.itp_dynamic = 0.0  # respiratory swing in pleural pressure, mmHg
        self.svr_scale = 1.0  # vasomotor tone drift
        # IABP balloon displacement volume inside the systemic arterial compartment.
        self.arterial_displacement = 0.0
        # Extra LV outflow impedance (mmHg*s/mL), e.g. an inflated IABP occluding the aorta in systole.
        self.outflow_impedance = 0.0
        # Ejection flows are state, not algebraic, because of the inertance above.
        self.q_aortic = 0.0
        self.q_pulmonic = 0.0
        self.q_conduit = 0.0
        # A semilunar valve that has opened and shut again does not reopen within the same beat:
        # the ventricle is relaxing, and the small late rise in elastance after flow has stopped
        # belongs to isovolumic relaxation, not to a second ejection.
        self._av_shut_for_beat = False
        self._pv_shut_for_beat = False
        self.v = self._initial_volumes()

    # ------------------------------------------------------------------ set-up
    def _initial_volumes(self) -> list[float]:
        p = self.params
        v = [0.0] * 9
        v[SV] = p.v0_sv + 2.7 * p.c_sv
        v[RV] = p.rv.v0 + 100.0
        v[PA] = p.v0_pa + 15.0 * p.c_pa
        v[PV] = p.v0_pv + 9.0 * p.c_pv
        v[LV] = p.lv.v0 + 110.0
        v[SA] = p.v0_sa + 90.0 * p.c_sa
        v[AO] = p.v0_ao + 90.0 * p.c_ao
        v[RA] = p.ra.v0 + 3.0 / p.ra.e_min
        v[LA] = p.la.v0 + 8.0 / p.la.e_min
        return v

    @property
    def period(self) -> float:
        """Expected duration of the current beat (predicted when it started)."""
        return self.conduction.period

    @property
    def total_volume(self) -> float:
        return sum(self.v)

    # --------------------------------------------------------------- physics
    def activation(self) -> float:
        e = activation(self.t_in_beat, self.period)
        return e * PACED_BEAT_CONTRACTILITY if self.conduction.v_kind == "paced" else e

    def atrial_activation(self) -> float:
        return atrial_activation(self.t - self.conduction.atrial_contraction_start, self.period)

    def pressures(self) -> Pressures:
        p = self.params
        e = self.activation()
        ea = self.atrial_activation()
        v = self.v
        itp = p.intrathoracic_pressure + self.itp_dynamic
        around_heart = p.pericardial_pressure + itp
        # An intra-aortic balloon displaces blood in the aorta as a whole: it is shared between the
        # root and the rest of the arterial tree in proportion to their compliances, so counterpulsation
        # raises both by the same pressure (the balloon's occlusion of the descending aorta, which the
        # ventricle feels only through the conduit, is the outflow impedance in ``native_flows``).
        sa_share = p.c_sa / (p.c_sa + p.c_ao)
        p_rv = ventricular_pressure(v[RV], p.rv, e, around_heart)
        lv_ext = around_heart
        if p.septal_coupling > 0.0:
            lv_ext += p.septal_coupling * max(0.0, (p_rv - around_heart) - p.septal_onset_mmhg)
        return Pressures(
            sv=(v[SV] - p.v0_sv) / p.c_sv,
            rv=p_rv,
            pa=(v[PA] - p.v0_pa) / p.c_pa + itp,
            pv=(v[PV] - p.v0_pv) / p.c_pv + itp,
            lv=ventricular_pressure(v[LV], p.lv, e, lv_ext),
            sa=(v[SA] + self.arterial_displacement * sa_share - p.v0_sa) / p.c_sa,
            ra=atrial_pressure(v[RA], p.ra, ea, around_heart),
            la=atrial_pressure(v[LA], p.la, ea, around_heart),
            ao=(v[AO] + self.arterial_displacement * (1.0 - sa_share) - p.v0_ao) / p.c_ao,
        )

    def sam_contact(self) -> float:
        """0-1 degree of systolic anterior motion / septal contact (dynamic LVOT obstruction)."""
        p = self.params
        if p.lvot_obstruction <= 0.0 or self.activation() < 0.15:
            return 0.0
        # Grows (quadratically, without saturating) as the cavity empties below the onset volume: so a
        # smaller end-systolic volume (inotropes, underfilling, afterload reduction) always means more
        # obstruction, and a fuller or more afterloaded ventricle always means less.
        x = max(0.0, (LVOT_ONSET_ML - (self.v[LV] - p.lv.v0)) / LVOT_SPAN_ML)
        return p.lvot_obstruction * min(x * x, 4.0) * p.lvot_inotropy ** 4

    def _ejection_flow(self, q: float, p_up: float, p_down: float, r: float, inertance: float, dt: float | None,
                       shut: bool = False) -> float:
        """Flow through a one-way valve with the inertance of the blood column behind it.

        Without inertance (``dt`` is None) this is the old algebraic valve: flow follows the
        instantaneous gradient. With it, dQ/dt = (dP - R Q) / L, and the valve shuts when the
        flow itself reaches zero, not when the gradient reverses.
        """
        if dt is None or inertance <= 0.0:
            return max(0.0, (p_up - p_down) / r)
        if shut:
            return 0.0
        q_new = q + dt * (p_up - p_down - r * q) / inertance
        if q_new <= 0.0:
            return 0.0  # valve shut: no backflow through a competent valve
        return q_new

    def _conduit_flow(self, p_up: float, p_down: float, r: float, inertance: float, dt: float | None) -> float:
        """Flow down the aorta, out of the root into the rest of the arterial tree.

        Unlike a valve this runs both ways (it reverses in diastole under an inflated intra-aortic
        balloon), and it carries the momentum of the aortic blood column, so the root keeps emptying
        for a moment after the valve has shut.
        """
        if dt is None or inertance <= 0.0:
            return (p_up - p_down) / r
        return self.q_conduit + dt * (p_up - p_down - r * self.q_conduit) / inertance

    def native_flows(self, pr: Pressures, dt: float | None = None) -> NativeFlows:
        p = self.params
        sam = self.sam_contact()
        r_out = p.r_aortic + p.z_aortic + LVOT_R_MAX * sam
        p_down = pr.ao
        aortic = self._ejection_flow(self.q_aortic, pr.lv, p_down, r_out, p.l_aortic, dt, self._av_shut_for_beat)
        if p.r_aortic_regurgitation is not None and pr.ao > pr.lv and aortic <= 0.0:
            aortic -= (pr.ao - pr.lv) / p.r_aortic_regurgitation
        conduit = self._conduit_flow(pr.ao, pr.sa, p.r_conduit + self.outflow_impedance, p.l_conduit, dt)
        return NativeFlows(
            tricuspid=max(0.0, (pr.ra - pr.rv) / p.r_tricuspid),
            pulmonic=self._ejection_flow(self.q_pulmonic, pr.rv, pr.pa, p.r_pulmonic + p.z_pulmonic, p.l_pulmonic, dt,
                                         self._pv_shut_for_beat),
            pulmonary=(pr.pa - pr.pv) / (p.pvr * p.pvr_lung_factor),
            mitral=max(0.0, (pr.la - pr.lv) / p.r_mitral),
            aortic=aortic,
            systemic=(pr.sa - pr.sv) / (p.svr * self.svr_scale),
            bronchial=(pr.sa - pr.pv) / p.r_bronchial,
            ra_inflow=(pr.sv - pr.ra) / p.r_ra_inflow,
            la_inflow=(pr.pv - pr.la) / p.r_la_inflow,
            mitral_regurgitation=self._functional_mr(pr) + (SAM_MR_CONDUCTANCE * min(sam, 1.0) * (pr.lv - pr.la) if pr.lv > pr.la else 0.0),
            vsd=p.vsd_conductance * (pr.lv - pr.rv),
            conduit=conduit,
        )

    def _functional_mr(self, pr: Pressures) -> float:
        p = self.params
        if (p.functional_mr <= 0.0 and p.structural_mr <= 0.0) or pr.lv <= pr.la:
            return 0.0
        x = min(1.0, max(0.0, (self.v[LV] - p.lv.v0 - p.mr_onset_ml) / MR_SPAN_ML))
        g = p.functional_mr * MR_CONDUCTANCE * x * x * (3.0 - 2.0 * x) + p.structural_mr * STRUCTURAL_MR_CONDUCTANCE
        return g * (pr.lv - pr.la)

    def step(self, dt: float, flows: NativeFlows, ext: ExternalFlows) -> bool:
        """Advance one time step using precomputed flows. Returns True when a new beat starts."""
        v = self.v
        q_ao, q_pulm = max(0.0, flows.aortic), max(0.0, flows.pulmonic)
        # regurgitation is algebraic; only forward flow has momentum
        if self.q_aortic > 0.0 and q_ao <= 0.0:
            self._av_shut_for_beat = True
        if self.q_pulmonic > 0.0 and q_pulm <= 0.0:
            self._pv_shut_for_beat = True
        self.q_aortic, self.q_pulmonic, self.q_conduit = q_ao, q_pulm, flows.conduit
        v[SV] += dt * (flows.systemic - flows.ra_inflow - ext.sv_to_sa)
        v[RA] += dt * (flows.ra_inflow - flows.tricuspid - ext.ra_to_pa - ext.ra_to_rv - ext.ra_to_sa)
        v[RV] += dt * (flows.tricuspid - flows.pulmonic + ext.ra_to_rv + flows.vsd)
        v[PA] += dt * (flows.pulmonic - flows.pulmonary + ext.ra_to_pa - ext.pa_to_sa)
        v[PV] += dt * (flows.pulmonary + flows.bronchial - flows.la_inflow)
        v[LA] += dt * (flows.la_inflow - flows.mitral + flows.mitral_regurgitation - ext.la_to_sa)
        v[LV] += dt * (flows.mitral - flows.mitral_regurgitation - flows.vsd - flows.aortic - ext.lv_to_sa)
        v[AO] += dt * (flows.aortic - flows.conduit)
        v[SA] += dt * (flows.conduit + ext.lv_to_sa + ext.la_to_sa + ext.pa_to_sa + ext.sv_to_sa + ext.ra_to_sa - flows.systemic - flows.bronchial)
        # VV-ECMO drains and returns to the same compartment: no net volume change.
        self.t += dt
        new_v = self.conduction.advance(self.t, self.params)
        self.t_in_beat = self.t - self.conduction.t_last_v
        if new_v or self.t - self._last_boundary >= PAUSE_BOUNDARY_S:
            self.last_boundary_pause = not new_v
            self._last_boundary = self.t
            self.beat_index += 1
            self._av_shut_for_beat = False
            self._pv_shut_for_beat = False
            return True
        return False

    def hold_aortic_valve_shut(self) -> None:
        """The ventricle does not quite open the aortic valve on the beat that has just started."""
        self._av_shut_for_beat = True

    def lv_volume(self) -> float:
        return self.v[LV]

    def rv_volume(self) -> float:
        return self.v[RV]

    # ----------------------------------------------------------- interventions
    def add_volume(self, ml: float) -> None:
        """Give (positive) or remove (negative, haemorrhage) volume via the systemic veins."""
        self.v[SV] = max(self.params.v0_sv * 0.5, self.v[SV] + ml)

    @property
    def params(self) -> CirculationParams:
        return self._params

    @params.setter
    def params(self, new: CirculationParams) -> None:
        old = getattr(self, "_params", None)
        self._params = new
        cond = getattr(self, "conduction", None)
        if cond is not None and old is not None:
            cond.on_params_changed(old, new, self.t)

    def set_params(self, **changes: object) -> None:
        self.params = self.params.with_changes(**changes)
