"""VA / VV-ECMO circuit: centrifugal pump, cannulae, membrane oxygenator.

Pump head follows a centrifugal H-Q relation ``H = a * rpm^2 - b * Q``. Flow is found by
balancing pump head against the patient pressure gradient plus circuit losses
(drainage cannula, return cannula, membrane), so flow falls as afterload (MAP)
rises and becomes retrograde if RPM is too low for the arterial pressure (VA).

Venous drainage collapses when the drainage compartment pressure approaches zero
(hypovolaemia / tamponade): flow is limited and the inlet pressure falls sharply
("chatter").

VV-ECMO drains and returns into the same compartment so it is hemodynamically
neutral; its effect is on gas exchange, including recirculation of returned
oxygenated blood back into the drainage cannula.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

from app.models.telemetry import Alarm, AlarmPriority, ECMOStatus

ML_S_PER_LPM = 1000.0 / 60.0


class ECMOMode(StrEnum):
    VA = "VA"
    VV = "VV"


@dataclass
class ECMOCircuitParams:
    head_coeff: float = 1.755e-5  # mmHg / rpm^2
    pump_slope: float = 0.30  # mmHg per mL/s
    r_drain: float = 0.30  # linear drainage cannula resistance, mmHg*s/mL
    k_drain: float = 0.006  # quadratic drainage cannula loss, mmHg*s^2/mL^2
    r_return: float = 0.40
    k_return: float = 0.009
    r_membrane: float = 0.25
    collapse_pressure: float = -1.0  # drainage compartment pressure at which the vein collapses, mmHg
    collapse_width: float = 3.0


class ECMOCircuit:
    def __init__(
        self,
        mode: ECMOMode = ECMOMode.VA,
        rpm: float = 3500.0,
        sweep_lpm: float = 3.0,
        fio2: float = 1.0,
        params: ECMOCircuitParams | None = None,
    ) -> None:
        self.mode = mode
        self.rpm = rpm
        self.sweep_lpm = sweep_lpm
        self.fio2 = fio2
        self.clamped = False
        # V-AV: share of the oxygenated return sent to the right atrium via a jugular limb.
        self.venous_return_fraction = 0.0
        self.params = params or ECMOCircuitParams()
        self.membrane_clot = 0.0  # 0 = clean membrane, 1 = heavily clotted
        self.cannula_malposition = False  # VV: drainage and return cannula tips too close
        self.base_recirculation = 0.05  # VV: positional recirculation with well-placed cannulae
        # VA arterial return: "femoral" (retrograde, Harlequin possible) or an upper-body return
        # ("axillary" / "central") whose oxygenated blood reaches the arch vessels first.
        self.return_site = "femoral"
        # Last computed values
        self.flow = 0.0
        self.inlet_pressure = 0.0
        self.pre_membrane = 0.0
        self.post_membrane = 0.0
        self.drainage_fraction = 1.0
        # Beat-averaged values
        self.mean_flow = 0.0
        self.mean_inlet = 0.0
        self.mean_pre = 0.0
        self.mean_post = 0.0
        self.min_drainage_fraction = 1.0
        self.recirculation = 0.0
        self._acc = [0.0, 0.0, 0.0, 0.0, 0.0]
        self._min_drain = 1.0

    # ------------------------------------------------------------ hydraulics
    @property
    def membrane_resistance(self) -> float:
        return self.params.r_membrane * (1.0 + 8.0 * self.membrane_clot)

    def compute_flow(self, p_drain_site: float, p_return_site: float) -> float:
        """Instantaneous pump flow (mL/s) for the given drainage and return site pressures."""
        p = self.params
        r_lin = p.r_drain + p.r_return + self.membrane_resistance + p.pump_slope
        k_quad = p.k_drain + p.k_return
        if self.clamped or self.rpm <= 0.0:
            q = 0.0
        else:
            drive = p.head_coeff * self.rpm**2 - (p_return_site - p_drain_site)
            if drive >= 0.0:
                q = (-r_lin + math.sqrt(r_lin * r_lin + 4.0 * k_quad * drive)) / (2.0 * k_quad)
            else:
                q = drive / r_lin  # retrograde flow through a slow pump
        # Venous collapse limits drainage as the drainage site empties.
        x = (p_drain_site - p.collapse_pressure) / p.collapse_width
        fraction = 1.0 if x >= 1.0 else (0.0 if x <= 0.0 else x * x * (3.0 - 2.0 * x))
        if q > 0.0:
            q *= fraction
        self.drainage_fraction = fraction
        self.flow = q
        self.inlet_pressure = p_drain_site - p.r_drain * q - p.k_drain * q * abs(q) - 120.0 * (1.0 - fraction)
        self.post_membrane = p_return_site + p.r_return * q + p.k_return * q * abs(q)
        self.pre_membrane = self.post_membrane + self.membrane_resistance * q
        return q

    def accumulate(self, dt: float) -> None:
        a = self._acc
        a[0] += dt
        a[1] += dt * self.flow
        a[2] += dt * self.inlet_pressure
        a[3] += dt * self.pre_membrane
        a[4] += dt * self.post_membrane
        self._min_drain = min(self._min_drain, self.drainage_fraction)

    def end_beat(self, native_cardiac_output_lpm: float) -> None:
        a = self._acc
        if a[0] > 0.0:
            self.mean_flow = a[1] / a[0]
            self.mean_inlet = a[2] / a[0]
            self.mean_pre = a[3] / a[0]
            self.mean_post = a[4] / a[0]
        self.min_drainage_fraction = self._min_drain
        self._acc = [0.0, 0.0, 0.0, 0.0, 0.0]
        self._min_drain = 1.0
        self.recirculation = self.recirculation_fraction(native_cardiac_output_lpm)

    # ------------------------------------------------------------ gas exchange
    @property
    def flow_lpm(self) -> float:
        return self.mean_flow / ML_S_PER_LPM

    @property
    def transmembrane_pressure(self) -> float:
        return self.mean_pre - self.mean_post

    @property
    def oxygenator_efficiency(self) -> float:
        """Fraction of ideal O2 transfer. Degrades once the membrane gradient exceeds 50 mmHg."""
        sweep_factor = 1.0 - math.exp(-self.sweep_lpm / 0.4)
        excess = max(0.0, self.transmembrane_pressure - 50.0)
        membrane_factor = max(0.15, 1.0 - excess / 60.0)
        return sweep_factor * membrane_factor

    def post_oxygenator_po2(self, po2_in: float) -> float:
        target = self.fio2 * 450.0
        return po2_in + self.oxygenator_efficiency * max(0.0, target - po2_in)

    def co2_clearance_lpm(self) -> float:
        """Equivalent alveolar ventilation provided by the membrane (L/min)."""
        q = max(0.0, self.flow_lpm)
        excess = max(0.0, self.transmembrane_pressure - 50.0)
        membrane_factor = max(0.15, 1.0 - excess / 60.0)
        return self.sweep_lpm * q / (q + 0.5) * membrane_factor

    def recirculation_fraction(self, native_cardiac_output_lpm: float) -> float:
        """VV only: fraction of drained blood that is freshly returned oxygenated blood."""
        if self.mode is not ECMOMode.VV or self.flow_lpm <= 0.0:
            return 0.0
        base = self.base_recirculation
        ratio = self.flow_lpm / max(native_cardiac_output_lpm, 0.5)
        return min(0.9, base + 1.2 * max(0.0, ratio - 0.8))

    # ------------------------------------------------------------ reporting
    def alarms(self) -> list[Alarm]:
        out: list[Alarm] = []
        if self.mode is ECMOMode.VA and self.mean_flow < -1.0:
            out.append(Alarm(code="ecmo.retrograde_flow", message="Retrograde flow: RPM too low for arterial pressure. Clamp or increase RPM.", priority=AlarmPriority.HIGH, source="ecmo"))
        if self.min_drainage_fraction < 0.8 or self.mean_inlet < -100.0:
            out.append(Alarm(code="ecmo.low_venous_pressure", message="Low drainage pressure / line chatter: check volume status and cannula.", priority=AlarmPriority.MEDIUM, source="ecmo"))
        if self.transmembrane_pressure > 50.0:
            out.append(Alarm(code="ecmo.high_delta_p", message=f"Transmembrane pressure {self.transmembrane_pressure:.0f} mmHg: membrane clotting.", priority=AlarmPriority.MEDIUM, source="ecmo"))
        if not self.clamped and 0.0 <= self.flow_lpm < 1.0:
            out.append(Alarm(code="ecmo.low_flow", message="ECMO flow below 1 L/min.", priority=AlarmPriority.ADVISORY, source="ecmo"))
        return out

    def status(self, pre_sat: float | None, post_sat: float | None) -> ECMOStatus:
        return ECMOStatus(
            mode=self.mode.value,
            rpm=self.rpm,
            flow_lpm=round(self.flow_lpm, 2),
            sweep_lpm=self.sweep_lpm,
            fio2=self.fio2,
            clamped=self.clamped,
            p_ven=round(self.mean_inlet, 1),
            p_int=round(self.mean_pre, 1),
            p_art=round(self.mean_post, 1),
            transmembrane_pressure=round(self.transmembrane_pressure, 1),
            oxygenator_efficiency=round(self.oxygenator_efficiency, 3),
            recirculation_fraction=round(self.recirculation, 3),
            return_site=self.return_site,  # type: ignore[arg-type]
            venous_return_fraction=round(self.venous_return_fraction, 2),
        )
