"""Closed-loop lumped-parameter model of the adult cardiovascular system.

Six compartments in series form a closed loop, so blood volume is conserved:

    systemic veins (incl. RA) -> RV -> pulmonary arteries -> pulmonary veins (incl. LA)
    -> LV -> systemic arteries -> systemic veins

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

# Compartment indices
SV, RV, PA, PV, LV, SA = range(6)
COMPARTMENTS = ("systemic_veins", "rv", "pulmonary_arteries", "pulmonary_veins", "lv", "systemic_arteries")


@dataclass(frozen=True)
class VentricleParams:
    ees: float  # end-systolic elastance (contractility), mmHg/mL
    v0: float  # unstressed volume, mL
    edpvr_a: float  # EDPVR scale, mmHg
    edpvr_b: float  # EDPVR stiffness exponent, 1/mL


@dataclass(frozen=True)
class CirculationParams:
    heart_rate: float = 75.0
    lv: VentricleParams = field(default_factory=lambda: VentricleParams(ees=2.3, v0=15.0, edpvr_a=0.45, edpvr_b=0.026))
    rv: VentricleParams = field(default_factory=lambda: VentricleParams(ees=0.75, v0=25.0, edpvr_a=0.30, edpvr_b=0.022))
    # Vessel compliances (mL/mmHg) and unstressed volumes (mL)
    c_sa: float = 1.5
    v0_sa: float = 700.0
    c_sv: float = 70.0
    v0_sv: float = 2900.0
    c_pa: float = 4.0
    v0_pa: float = 100.0
    c_pv: float = 12.0
    v0_pv: float = 350.0
    # Resistances (mmHg*s/mL). 1 Wood unit = 0.06 mmHg*s/mL.
    svr: float = 0.95
    pvr: float = 0.09
    r_mitral: float = 0.005
    r_aortic: float = 0.006
    r_tricuspid: float = 0.004
    r_pulmonic: float = 0.004
    r_bronchial: float = 30.0
    r_aortic_regurgitation: float | None = None  # None = competent valve
    pericardial_pressure: float = 0.0  # tamponade, mmHg
    # Native rhythm. "afib_rvr" makes RR intervals irregular (deterministic jitter); the others
    # change only the ECG morphology here (rate comes from heart_rate; no atria in this model, so
    # loss of atrial kick is not represented).
    rhythm: str = "sinus"  # sinus | afib_rvr | vtach | complete_heart_block

    def with_changes(self, **kwargs: object) -> "CirculationParams":
        return replace(self, **kwargs)  # type: ignore[arg-type]


def afib_rr_factor(beat_index: int) -> float:
    """Deterministic pseudo-random RR scaling in [0.75, 1.25] for atrial fibrillation (mean ~1)."""
    x = (beat_index * 2654435761 + 97) % 4294967296
    return 0.75 + 0.5 * x / 4294967296


def activation(t_in_beat: float, period: float) -> float:
    """Normalised ventricular activation e(t) in [0, 1] (0 = fully relaxed)."""
    t_contract = 0.30 * math.sqrt(period)
    t_relax = 0.5 * t_contract
    if t_in_beat < t_contract:
        return 0.5 * (1.0 - math.cos(math.pi * t_in_beat / t_contract))
    if t_in_beat < t_contract + t_relax:
        return 0.5 * (1.0 + math.cos(math.pi * (t_in_beat - t_contract) / t_relax))
    return 0.0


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


@dataclass
class NativeFlows:
    tricuspid: float
    pulmonic: float
    pulmonary: float
    mitral: float
    aortic: float  # forward flow through the aortic valve (negative = regurgitation)
    systemic: float
    bronchial: float


@dataclass
class ExternalFlows:
    """Flows imposed by mechanical support devices (mL/s, positive = in direction named)."""

    lv_to_sa: float = 0.0  # Impella, HeartMate 3
    sv_to_sa: float = 0.0  # VA-ECMO (venous drainage -> arterial return)
    sv_to_sv: float = 0.0  # VV-ECMO (hemodynamically neutral)


class LumpedCirculation:
    """Deterministic time-varying-elastance circulation. Integrated with explicit Euler."""

    def __init__(self, params: CirculationParams | None = None) -> None:
        self.params = params or CirculationParams()
        self.t = 0.0
        self.t_in_beat = 0.0
        self.beat_index = 0
        # IABP balloon displacement volume inside the systemic arterial compartment.
        self.rr_factor = 1.0  # beat-to-beat RR scaling (atrial fibrillation)
        self.arterial_displacement = 0.0
        # Extra LV outflow impedance (mmHg*s/mL), e.g. an inflated IABP occluding the aorta in systole.
        self.outflow_impedance = 0.0
        self.v = self._initial_volumes()

    # ------------------------------------------------------------------ set-up
    def _initial_volumes(self) -> list[float]:
        p = self.params
        v = [0.0] * 6
        v[SV] = p.v0_sv + 2.7 * p.c_sv
        v[RV] = p.rv.v0 + 100.0
        v[PA] = p.v0_pa + 15.0 * p.c_pa
        v[PV] = p.v0_pv + 9.0 * p.c_pv
        v[LV] = p.lv.v0 + 110.0
        v[SA] = p.v0_sa + 90.0 * p.c_sa
        return v

    @property
    def period(self) -> float:
        return 60.0 / self.params.heart_rate * self.rr_factor

    @property
    def total_volume(self) -> float:
        return sum(self.v)

    # --------------------------------------------------------------- physics
    def activation(self) -> float:
        return activation(self.t_in_beat, self.period)

    def pressures(self) -> Pressures:
        p = self.params
        e = self.activation()
        v = self.v
        return Pressures(
            sv=(v[SV] - p.v0_sv) / p.c_sv,
            rv=ventricular_pressure(v[RV], p.rv, e, p.pericardial_pressure),
            pa=(v[PA] - p.v0_pa) / p.c_pa,
            pv=(v[PV] - p.v0_pv) / p.c_pv,
            lv=ventricular_pressure(v[LV], p.lv, e, p.pericardial_pressure),
            sa=(v[SA] + self.arterial_displacement - p.v0_sa) / p.c_sa,
        )

    def native_flows(self, pr: Pressures) -> NativeFlows:
        p = self.params
        aortic = max(0.0, (pr.lv - pr.sa) / (p.r_aortic + self.outflow_impedance))
        if p.r_aortic_regurgitation is not None and pr.sa > pr.lv:
            aortic -= (pr.sa - pr.lv) / p.r_aortic_regurgitation
        return NativeFlows(
            tricuspid=max(0.0, (pr.sv - pr.rv) / p.r_tricuspid),
            pulmonic=max(0.0, (pr.rv - pr.pa) / p.r_pulmonic),
            pulmonary=(pr.pa - pr.pv) / p.pvr,
            mitral=max(0.0, (pr.pv - pr.lv) / p.r_mitral),
            aortic=aortic,
            systemic=(pr.sa - pr.sv) / p.svr,
            bronchial=(pr.sa - pr.pv) / p.r_bronchial,
        )

    def step(self, dt: float, flows: NativeFlows, ext: ExternalFlows) -> bool:
        """Advance one time step using precomputed flows. Returns True when a new beat starts."""
        v = self.v
        v[SV] += dt * (flows.systemic - flows.tricuspid - ext.sv_to_sa)
        v[RV] += dt * (flows.tricuspid - flows.pulmonic)
        v[PA] += dt * (flows.pulmonic - flows.pulmonary)
        v[PV] += dt * (flows.pulmonary + flows.bronchial - flows.mitral)
        v[LV] += dt * (flows.mitral - flows.aortic - ext.lv_to_sa)
        v[SA] += dt * (flows.aortic + ext.lv_to_sa + ext.sv_to_sa - flows.systemic - flows.bronchial)
        # VV-ECMO drains and returns to the same compartment: no net volume change.
        self.t += dt
        self.t_in_beat += dt
        if self.t_in_beat >= self.period:
            self.t_in_beat -= self.period
            self.beat_index += 1
            self.rr_factor = afib_rr_factor(self.beat_index) if self.params.rhythm == "afib_rvr" else 1.0
            return True
        return False

    def lv_volume(self) -> float:
        return self.v[LV]

    def rv_volume(self) -> float:
        return self.v[RV]

    # ----------------------------------------------------------- interventions
    def add_volume(self, ml: float) -> None:
        """Give (positive) or remove (negative, haemorrhage) volume via the systemic veins."""
        self.v[SV] = max(self.params.v0_sv * 0.5, self.v[SV] + ml)

    def set_params(self, **changes: object) -> None:
        self.params = self.params.with_changes(**changes)
