"""Mechanical ventilator and respiratory-system mechanics (single-compartment lung).

Equation of motion of the respiratory system, integrated at 100 Hz over repeated breaths until the
end-expiratory volume settles (so intrinsic PEEP builds up when expiration is too short):

    P_aw = PEEP + V / C + R_aw * Q + dP_ETT(Q)

* ``V`` is the volume above the relaxed volume at the set PEEP, ``C`` respiratory-system compliance.
* ``dP_ETT(Q) = (K1 * |Q| + K2 * Q**2) * sign(Q) * (8 / ID)**5`` is the flow-dependent pressure drop
  across the endotracheal tube (Rohrer form; laminar part ~ r^-4, turbulent ~ r^-5, lumped as r^-5).
  An 8.0 mm tube drops ~5.5 cmH2O at 1 L/s.
* Volume control (VC): constant (square) inspiratory flow over 85% of Ti, then an end-inspiratory pause.
* Pressure control (PC): the ventilator holds PEEP + P_insp for Ti; flow decelerates as the lung fills.
* Automatic tube compensation (ATC, PC only): the ventilator adds ``atc% * dP_ETT(Q)`` to the airway
  pressure so the trachea sees the set pressure; it raises the delivered tidal volume.
* Expiration is passive through the airway and tube against the PEEP valve.

Coupling (``VentilatorModel.coupling``): the circulation was calibrated at the scenario's starting
ventilator settings, so the model reports *changes* from that reference:
* alveolar ventilation scales with ``rate * (Vte - dead space)``;
* a share of the change in mean airway pressure (more in compliant lungs) is transmitted to the
  pleural space and raises the pressure around the heart and pulmonary vessels (less venous return,
  less LV afterload);
* lung inflation above the reference plateau raises PVR.
Teaching approximations, not a validated lung model.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Literal

VentMode = Literal["VC", "PC"]

SAMPLE_HZ = 100.0
CMH2O_TO_MMHG = 1.0 / 1.36
ETT_K1 = 1.5  # cmH2O per L/s, 8.0 mm tube
ETT_K2 = 4.0  # cmH2O per (L/s)^2, 8.0 mm tube
ANATOMIC_DEAD_SPACE_ML = 150.0
PAUSE_FRACTION = 0.15
ATC_MAX_CMH2O = 12.0  # ceiling on the pressure ATC may add  # VC: end-inspiratory pause as a share of Ti


@dataclass
class VentSettings:
    mode: VentMode = "VC"
    rate: float = 16.0  # breaths/min
    tidal_volume_ml: float = 420.0  # VC
    inspiratory_pressure: float = 15.0  # PC, cmH2O above PEEP
    ti_s: float = 1.0
    ett_id_mm: float = 7.5
    atc_percent: float = 0.0  # PC only


@dataclass
class LungMechanics:
    compliance_ml_cmh2o: float = 50.0
    airway_resistance: float = 8.0  # cmH2O/L/s, airways below the tube
    ett_obstruction: float = 0.0  # 0..1: secretions / kinked tube (tube resistance x up to 10)
    disconnected: bool = False


@dataclass
class BreathCycle:
    """One steady-state breath sampled at SAMPLE_HZ, plus the derived ventilator numerics."""

    period_s: float
    paw: list[float]  # cmH2O at the Y-piece
    p_trach: list[float]  # calculated tracheal pressure, cmH2O
    flow_lpm: list[float]  # + inspiratory
    volume_ml: list[float]
    peak: float
    plateau: float
    mean: float
    total_peep: float
    auto_peep: float
    vte_ml: float
    peak_flow_lpm: float
    static_compliance: float | None
    dynamic_compliance: float | None
    resistance: float | None  # cmH2O/L/s (VC: (Ppeak - Pplat) / flow)
    driving_pressure: float
    minute_ventilation_lpm: float


def ett_drop(q_ls: float, id_mm: float, obstruction: float = 0.0) -> float:
    """Pressure drop across the endotracheal tube (cmH2O) at flow q (L/s), signed with the flow."""
    k = (8.0 / max(id_mm, 4.0)) ** 5 * (1.0 + 9.0 * max(0.0, min(1.0, obstruction)))
    a = abs(q_ls)
    return math.copysign((ETT_K1 * a + ETT_K2 * a * a) * k, q_ls)


def _flow_for(dp: float, r_lin: float, k2: float) -> float:
    """Flow (L/s) that drops ``dp`` across r_lin * Q + k2 * Q^2 (signed)."""
    a = abs(dp)
    if a < 1e-9:
        return 0.0
    q = a / r_lin if k2 < 1e-9 else (-r_lin + math.sqrt(r_lin * r_lin + 4.0 * k2 * a)) / (2.0 * k2)
    return math.copysign(q, dp)


def simulate_cycle(s: VentSettings, m: LungMechanics, peep: float) -> BreathCycle:
    period = 60.0 / max(s.rate, 1.0)
    ti = min(s.ti_s, 0.8 * period)
    dt = 1.0 / SAMPLE_HZ
    n = max(2, int(round(period * SAMPLE_HZ)))
    c_l = max(m.compliance_ml_cmh2o, 5.0) / 1000.0  # L/cmH2O
    kt = (8.0 / max(s.ett_id_mm, 4.0)) ** 5 * (1.0 + 9.0 * max(0.0, min(1.0, m.ett_obstruction)))
    r_lin = m.airway_resistance + ETT_K1 * kt
    k2 = ETT_K2 * kt
    v = 0.0  # L above relaxed volume at the set PEEP

    if m.disconnected:
        zeros = [0.0] * n
        return BreathCycle(period, zeros, zeros, zeros, zeros, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, None, None, None, 0.0, 0.0)

    def breath(record: bool) -> tuple[list[float], list[float], list[float], list[float]]:
        nonlocal v
        paw_l, pt_l, q_l, v_l = [], [], [], []
        t_flow = (1.0 - PAUSE_FRACTION) * ti
        q_vc = s.tidal_volume_ml / 1000.0 / max(t_flow, 0.05)
        for i in range(n):
            t = i * dt
            p_alv = peep + v / c_l
            if t < ti:
                if s.mode == "VC":
                    q = q_vc if t < t_flow else 0.0
                    paw = p_alv + m.airway_resistance * q + ett_drop(q, s.ett_id_mm, m.ett_obstruction)
                else:
                    target = peep + s.inspiratory_pressure
                    # ATC: tube drop compensated by atc%, so only (1 - atc) of it opposes flow.
                    atc = max(0.0, min(1.0, s.atc_percent / 100.0))
                    q = max(0.0, _flow_for(target - p_alv, m.airway_resistance + (1.0 - atc) * ETT_K1 * kt, (1.0 - atc) * k2))
                    paw = target + min(ATC_MAX_CMH2O, atc * ett_drop(q, s.ett_id_mm, m.ett_obstruction))
            else:
                q = _flow_for(peep - p_alv, r_lin, k2)  # negative = expiratory
                paw = peep
            p_tr = paw - ett_drop(q, s.ett_id_mm, m.ett_obstruction)
            if record:
                paw_l.append(paw)
                pt_l.append(p_tr)
                q_l.append(q * 60.0)
                v_l.append(v * 1000.0)
            v = max(0.0, v + q * dt)
        return paw_l, pt_l, q_l, v_l

    # Run breaths until the end-expiratory volume settles (gas trapping builds over several breaths).
    for _ in range(80):
        before = v
        breath(False)
        if abs(v - before) < 1e-4:
            break
    v_start = v
    paw_l, pt_l, q_l, v_l = breath(True)
    v_ee = v_start
    auto_peep = v_ee / c_l
    total_peep = peep + auto_peep
    vt = max(v_l) - v_ee * 1000.0 if v_l else 0.0
    i_ti = min(len(paw_l) - 1, max(0, int(ti * SAMPLE_HZ) - 1))
    p_alv_end_insp = peep + (max(v_l) / 1000.0) / c_l
    plateau = p_alv_end_insp
    peak = max(paw_l)
    mean = sum(paw_l) / len(paw_l)
    peak_flow = max(q_l)
    drive = plateau - total_peep
    c_stat = vt / drive if drive > 0.5 else None
    c_dyn = vt / (peak - total_peep) if peak - total_peep > 0.5 else None
    res = None
    if s.mode == "VC" and peak_flow > 1.0:
        res = (peak - plateau) / (peak_flow / 60.0)
    return BreathCycle(
        period_s=period, paw=paw_l, p_trach=pt_l, flow_lpm=q_l, volume_ml=v_l,
        peak=peak, plateau=plateau, mean=mean, total_peep=total_peep, auto_peep=auto_peep, vte_ml=vt,
        peak_flow_lpm=peak_flow, static_compliance=c_stat, dynamic_compliance=c_dyn, resistance=res,
        driving_pressure=drive, minute_ventilation_lpm=vt * s.rate / 1000.0,
    )


@dataclass
class VentCoupling:
    va_scale: float = 1.0  # alveolar ventilation relative to the reference settings
    intrathoracic_mmhg: float = 0.0  # change in pleural pressure from the reference
    pvr_factor: float = 1.0
    peep_delivered: float | None = None  # None = set PEEP reaches the alveoli


@dataclass
class VentilatorModel:
    settings: VentSettings = field(default_factory=VentSettings)
    mechanics: LungMechanics = field(default_factory=LungMechanics)
    cycle: BreathCycle | None = None
    # None = decide at the first beat (intubated if on ECMO or with a large shunt); False = breathing
    # spontaneously, no ventilator effects.
    intubated: bool | None = None
    _key: tuple | None = None
    _ref: BreathCycle | None = None
    _ref_va: float = 0.0
    breath_t0: float = 0.0

    def update(self, peep: float) -> bool:
        """Recompute the steady breath when settings, PEEP or mechanics change. Returns True if it did."""
        key = (tuple(vars(self.settings).values()), tuple(vars(self.mechanics).values()), round(peep, 3))
        if key == self._key and self.cycle is not None:
            return False
        self._key = key
        self.cycle = simulate_cycle(self.settings, self.mechanics, peep)
        if self._ref is None and not self.mechanics.disconnected:
            self._ref, self._ref_va = self.cycle, self.alveolar_ventilation(self.cycle)
        return True

    def reset_reference(self) -> None:
        """Forget the reference breath and the cached cycle (on intubation the current settings become the reference)."""
        self._ref = None
        self._key = None
        self.cycle = None

    def change(self, **kwargs: object) -> None:
        self.settings = replace(self.settings, **kwargs)  # type: ignore[arg-type]

    def sample(self, t: float) -> tuple[float, float, float, float]:
        """(Paw, flow L/min, volume mL, Ptrach) at simulation time t."""
        c = self.cycle
        if c is None or not c.paw:
            return 0.0, 0.0, 0.0, 0.0
        i = int(((t - self.breath_t0) % c.period_s) * SAMPLE_HZ) % len(c.paw)
        return c.paw[i], c.flow_lpm[i], c.volume_ml[i], c.p_trach[i]

    def alveolar_ventilation(self, c: BreathCycle) -> float:
        return max(0.0, c.vte_ml - ANATOMIC_DEAD_SPACE_ML) * self.settings.rate / 1000.0

    def coupling(self) -> VentCoupling:
        c, ref = self.cycle, self._ref
        if c is None or ref is None:
            return VentCoupling()
        if self.mechanics.disconnected:
            transmission = max(0.12, 0.35 * min(1.0, self.mechanics.compliance_ml_cmh2o / 50.0))
            return VentCoupling(va_scale=0.0, intrathoracic_mmhg=-transmission * ref.mean * CMH2O_TO_MMHG, pvr_factor=1.0, peep_delivered=0.0)
        ref_va = self._ref_va
        va_scale = self.alveolar_ventilation(c) / ref_va if ref_va > 0.05 else 1.0
        transmission = max(0.12, 0.35 * min(1.0, self.mechanics.compliance_ml_cmh2o / 50.0))
        itp = transmission * (c.mean - ref.mean) * CMH2O_TO_MMHG
        pvr = 1.0 + 0.02 * max(0.0, c.plateau - max(ref.plateau, 20.0))
        return VentCoupling(va_scale=va_scale, intrathoracic_mmhg=itp, pvr_factor=pvr, peep_delivered=None)
