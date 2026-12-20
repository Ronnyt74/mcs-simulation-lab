"""Percutaneous microaxial pump / 5.5 transvalvular axial-flow pump (LV -> ascending aorta), and the right-sided
Right-sided microaxial pump (inflow in the IVC / right atrium -> outflow in the pulmonary artery).

The same class models both: the coupling passes the inlet chamber (LV or RA) and the outlet
vessel (aorta or PA). For the RP the inlet chamber is the right atrium, so suction follows RA
filling (hypovolaemia, tamponade, over-pumping) and the placement signal shows PA pressure
(an RV-shaped signal when the outlet has fallen back across the pulmonic valve).

* H-Q curve: ``Q = (a * rpm^2 - dP) / b`` with dP = aortic - LV pressure, so flow is
  pulsatile (highest in systole when dP is smallest) and regurgitant if the pump
  is stopped or too slow.
* Suction: the inlet needs blood around it. When LV volume approaches its
  collapse volume (hypovolaemia, RV failure, tamponade, over-pumping) or the inlet
  sits against the septum/papillary muscle, inflow is obstructed: flow drops,
  motor current spikes and then flattens, and a "Suction" alarm is raised until
  the cause is corrected (lower P-level, volume/inotropes, reposition).
* Motor current rises with flow, so it tracks the dP pulsatility of a contracting
  LV and flattens when the LV is failing or fully unloaded.
* Purge: the controller adjusts purge flow (2-30 mL/hr) to hold purge pressure;
  occlusion pushes pressure above 1100 mmHg with escalating alarms.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.models.telemetry import Alarm, AlarmPriority, ImpellaStatus

ML_S_PER_LPM = 1000.0 / 60.0


class ImpellaModel(StrEnum):
    CP = "CP"
    I55 = "5.5"
    RP = "RP"


class ImpellaPosition(StrEnum):
    CORRECT = "correct"
    INLET_AGAINST_WALL = "inlet_against_wall"  # against septum / papillary muscle: suction-prone
    TOO_DEEP = "too_deep"  # outlet inside the LV: pumps LV -> LV, ventricular placement signal
    IN_AORTA = "in_aorta"  # inlet pulled back into the aorta: no LV unloading
    OUTLET_IN_RV = "outlet_in_rv"  # Impella RP only: outlet fallen back into the RV (RA -> RV, no PA delivery)


@dataclass(frozen=True)
class ImpellaSpec:
    # Approximate P-level -> RPM tables for simulation (not manufacturer data).
    rpm_by_p_level: tuple[float, ...]
    head_coeff: float  # mmHg / rpm^2
    slope: float  # mmHg per mL/s


SPECS: dict[ImpellaModel, ImpellaSpec] = {
    ImpellaModel.CP: ImpellaSpec(
        rpm_by_p_level=(0, 23000, 31000, 33000, 35000, 37000, 39000, 42000, 44000, 46000),
        head_coeff=1.10e-7,
        slope=2.8,
    ),
    ImpellaModel.I55: ImpellaSpec(
        rpm_by_p_level=(0, 15000, 18000, 21000, 23000, 25000, 27000, 29000, 31000, 33000),
        head_coeff=2.57e-7,
        slope=2.4,
    ),
    # Right-sided pump works against a low PA-RA gradient: ~1 L/min at P2, ~4.3 L/min at P9.
    ImpellaModel.RP: ImpellaSpec(
        rpm_by_p_level=(0, 14000, 18000, 21000, 24000, 26000, 28000, 30000, 31500, 33000),
        head_coeff=1.46e-7,
        slope=2.0,
    ),
}

SUCTION_OBSTRUCTION_THRESHOLD = 0.7
PURGE_VISCOSITY = {5: 0.8, 10: 0.9, 20: 1.0}  # relative to D20
PURGE_BLOCKED_RESISTANCE = 20.0


class Impella:
    def __init__(self, model: ImpellaModel = ImpellaModel.CP, p_level: int = 0) -> None:
        self.model = model
        self.spec = SPECS[model]
        self.tag = "impella_rp" if model is ImpellaModel.RP else "impella"  # alarm source / code prefix
        self.p_level = 0
        self.set_p_level(p_level)
        self.position = ImpellaPosition.CORRECT
        # Purge system
        self.purge_resistance = 1.0  # 1 = normal; rises with occlusion/kinking
        self.purge_leak = False
        self.purge_dextrose_percent = 20
        self.purge_flow = 10.0  # mL/hr
        self.purge_pressure = 600.0  # mmHg
        self._purge_high_s = 0.0
        # Instantaneous
        self.flow = 0.0
        self.inlet_patency = 1.0
        self.motor_current = 0.0
        self.placement_signal = 0.0
        # Beat stats
        self.mean_flow = 0.0
        self.mean_current = 0.0
        self.min_flow = 0.0
        self.max_flow = 0.0
        self.min_current = 0.0
        self.max_current = 0.0
        self.placement_sys = 0.0
        self.placement_dia = 0.0
        self.suction = False
        self._edv_prev = 0.0
        self._reset_acc()

    def _reset_acc(self) -> None:
        self._t = 0.0
        self._q = 0.0
        self._i = 0.0
        self._imin = float("inf")
        self._imax = float("-inf")
        self._psmin = float("inf")
        self._psmax = float("-inf")
        self._obstructed_t = 0.0
        self._vmax = 0.0
        self._qmin = float("inf")
        self._qmax = float("-inf")

    # --------------------------------------------------------------- controls
    def set_p_level(self, p_level: int) -> None:
        if not 0 <= p_level <= 9:
            raise ValueError("P-level must be 0-9")
        self.p_level = p_level

    @property
    def rpm(self) -> float:
        return float(self.spec.rpm_by_p_level[self.p_level])

    def flush_purge(self) -> bool:
        """Flushing clears a partial occlusion; a fully blocked purge needs a new cassette."""
        if self.purge_resistance < PURGE_BLOCKED_RESISTANCE:
            self.purge_resistance = 1.0
            self._update_purge(0.0)
            return True
        return False

    def replace_purge_cassette(self) -> None:
        self.purge_resistance = 1.0
        self.purge_leak = False
        self._purge_high_s = 0.0
        self._update_purge(0.0)

    # ---------------------------------------------------------------- physics
    def compute_flow(self, p_lv: float, p_ao: float, lv_volume: float, lv_v0: float, dt: float) -> float:
        """Return the net LV -> aorta flow (mL/s) for the current pump position."""
        spec = self.spec
        head = spec.head_coeff * self.rpm**2
        if self.position in (ImpellaPosition.TOO_DEEP, ImpellaPosition.OUTLET_IN_RV):
            dp = 0.0  # inlet and outlet both in the LV
        elif self.position is ImpellaPosition.IN_AORTA:
            dp = 0.0  # inlet and outlet both in the aorta
        else:
            dp = p_ao - p_lv
        q_hq = (head - dp) / spec.slope

        # Inlet obstruction (suction) when the LV cavity collapses around the inlet.
        collapse_volume = lv_v0 + 10.0
        if self.position is ImpellaPosition.INLET_AGAINST_WALL:
            # Inlet abuts septum/papillary muscle: the wall is drawn onto the inlet as soon as
            # the cavity shrinks below most of its end-diastolic size (worse at high RPM).
            rpm_frac = self.rpm / spec.rpm_by_p_level[-1]
            collapse_volume = max(collapse_volume, lv_v0 + (0.95 * rpm_frac) * (self._edv_prev - lv_v0))
        self._vmax = max(self._vmax, lv_volume)
        patency = 1.0
        if self.position in (ImpellaPosition.CORRECT, ImpellaPosition.INLET_AGAINST_WALL) and q_hq > 0.0:
            x = (lv_volume - collapse_volume) / 20.0
            patency = 1.0 if x >= 1.0 else (0.0 if x <= 0.0 else x * x * (3.0 - 2.0 * x))
        q = q_hq * patency if q_hq > 0.0 else q_hq

        # Motor current: baseline load + flow-dependent term; inlet obstruction produces spikes.
        rpm_frac = self.rpm / spec.rpm_by_p_level[-1]
        spike = min(400.0, 8.0 * abs(patency - self.inlet_patency) / max(dt, 1e-6))
        current = 0.0 if self.rpm == 0 else 250.0 + 200.0 * rpm_frac + 5.0 * max(q, 0.0) * rpm_frac + spike
        self.inlet_patency = patency
        self.flow = q
        self.motor_current = current
        self.placement_signal = p_lv if self.position is ImpellaPosition.TOO_DEEP else p_ao

        if self.position is ImpellaPosition.CORRECT or self.position is ImpellaPosition.INLET_AGAINST_WALL:
            return q
        return 0.0  # pumping within a single chamber: no net hemodynamic effect

    def accumulate(self, dt: float) -> None:
        self._t += dt
        self._q += dt * self.flow
        self._i += dt * self.motor_current
        self._qmin = min(self._qmin, self.flow)
        self._qmax = max(self._qmax, self.flow)
        self._imin = min(self._imin, self.motor_current)
        self._imax = max(self._imax, self.motor_current)
        self._psmin = min(self._psmin, self.placement_signal)
        self._psmax = max(self._psmax, self.placement_signal)
        if self.inlet_patency < SUCTION_OBSTRUCTION_THRESHOLD:
            self._obstructed_t += dt

    def end_beat(self, beat_s: float) -> None:
        if self._t > 0.0:
            self.mean_flow = self._q / self._t
            self.mean_current = self._i / self._t
            self.min_flow = self._qmin
            self.max_flow = self._qmax
            self.min_current = self._imin
            self.max_current = self._imax
            self.placement_sys = self._psmax
            self.placement_dia = self._psmin
            self.suction = self._obstructed_t / self._t > 0.05
            self._edv_prev = self._vmax
        self._update_purge(beat_s)
        self._reset_acc()

    def _update_purge(self, elapsed_s: float) -> None:
        if self.purge_leak:
            self.purge_flow = 30.0
            self.purge_pressure = 150.0
        else:
            # Controller targets ~600 mmHg; flow limited to 2-30 mL/hr.
            # Viscosity of the purge solution scales the pressure needed for a given flow.
            viscosity = PURGE_VISCOSITY[self.purge_dextrose_percent]
            self.purge_flow = min(30.0, max(2.0, 10.0 / self.purge_resistance))
            self.purge_pressure = min(1500.0, 60.0 * self.purge_resistance * viscosity * self.purge_flow)
        if self.purge_pressure > 1100.0:
            self._purge_high_s += elapsed_s
        else:
            self._purge_high_s = 0.0

    # -------------------------------------------------------------- reporting
    @property
    def label(self) -> str:
        return "Right-sided microaxial pump" if self.model is ImpellaModel.RP else "Microaxial pump"

    @property
    def flow_lpm(self) -> float:
        return self.mean_flow / ML_S_PER_LPM

    @property
    def motor_current_pulsatility(self) -> float:
        return self.max_current - self.min_current

    def alarms(self) -> list[Alarm]:
        out: list[Alarm] = []
        if self.suction:
            out.append(Alarm(code=f"{self.tag}.suction", message=("Suction: reduce P-level, check RA filling (volume), tamponade and inflow position (echo)." if self.model is ImpellaModel.RP else "Suction: reduce P-level, assess volume/RV function/position (echo)."), priority=AlarmPriority.HIGH, source=self.tag))
        if self.position in (ImpellaPosition.TOO_DEEP, ImpellaPosition.IN_AORTA, ImpellaPosition.OUTLET_IN_RV):
            out.append(Alarm(code=f"{self.tag}.position", message=f"{self.label} position wrong: check placement signal and reposition under imaging.", priority=AlarmPriority.HIGH, source=self.tag))
        if self.p_level == 0:
            out.append(Alarm(code=f"{self.tag}.p0", message=f"{self.label} at P0 in patient: retrograde flow across pump.", priority=AlarmPriority.HIGH, source=self.tag))
        if self.purge_pressure > 1100.0:
            blocked = self.purge_flow <= 2.0 and self.purge_pressure >= 1500.0
            if blocked:
                out.append(Alarm(code=f"{self.tag}.purge_blocked", message="Purge system blocked: replace purge cassette/tubing now.", priority=AlarmPriority.HIGH, source=self.tag))
            elif self._purge_high_s > 60.0:
                out.append(Alarm(code=f"{self.tag}.purge_pressure_high", message="Purge pressure high for >60 s: escalate, check tubing and purge solution.", priority=AlarmPriority.HIGH, source=self.tag))
            else:
                out.append(Alarm(code=f"{self.tag}.purge_pressure_high", message="Purge pressure high (>1100 mmHg).", priority=AlarmPriority.MEDIUM, source=self.tag))
        elif self.purge_pressure < 300.0:
            out.append(Alarm(code=f"{self.tag}.purge_pressure_low", message="Purge pressure low: check for purge leak.", priority=AlarmPriority.MEDIUM, source=self.tag))
        return out

    def status(self) -> ImpellaStatus:
        return ImpellaStatus(
            model=self.model.value,
            p_level=self.p_level,
            rpm=self.rpm,
            flow_lpm=round(self.flow_lpm, 2),
            flow_min_lpm=round(self.min_flow / ML_S_PER_LPM, 2),
            flow_max_lpm=round(self.max_flow / ML_S_PER_LPM, 2),
            position=self.position.value,
            motor_current_ma=round(self.mean_current, 0),
            motor_current_min_ma=round(self.min_current, 0),
            motor_current_max_ma=round(self.max_current, 0),
            placement_signal_systolic=round(self.placement_sys, 0),
            placement_signal_diastolic=round(self.placement_dia, 0),
            suction=self.suction,
            purge_flow_ml_hr=round(self.purge_flow, 1),
            purge_pressure_mmhg=round(self.purge_pressure, 0),
            purge_dextrose_percent=self.purge_dextrose_percent,
        )
