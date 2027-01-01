"""Kidney surrogate: glomerular filtration, urine output and fluid balance.

Urine output is the bedside window on renal perfusion, so it is computed every beat from the
running haemodynamics:

    renal perfusion pressure  RPP = MAP - CVP
    autoregulation            f_p = smoothstep((RPP - 35) / 30)       (plateau from RPP ~65 mmHg)
    flow                      f_q = min(1, cardiac index / 2.2)        (native + device flow)
    venous congestion         f_c = 1 - 0.05 * (CVP - 12), floor 0.25  (high CVP lowers GFR)
    GFR = 100 mL/min * f_p * f_q * f_c * (1 - injury)
    urine = 0.8 mL/h per mL/min of GFR * (1 + loop-diuretic effect)

``injury`` is acute kidney injury: it accrues while the kidneys are under-perfused (low RPP or
flow, critical O2 delivery) or exposed to free haemoglobin (pigment nephropathy) and recovers
only slowly. A loop diuretic raises urine output in proportion to the filtration that is left,
so a patient with little GFR (shock, established AKI) barely responds: that is when renal
replacement therapy is needed.

Fluid balance. A maintenance infusion equal to the urine output at scenario start keeps the
starting volume stable; when urine output falls the patient retains fluid, when it rises
(diuretic, better perfusion) volume is lost. Urine, CRRT net ultrafiltration and the kidneys'
time course are applied ``FLUID_TIME_SCALE`` times faster than real time, so a drill of 15-30
minutes shows the filling-pressure effect of a few hours of fluid removal. Rates are displayed as
prescribed (mL/h); the cumulative balance is in the same compressed time. Teaching constants, not
validated nephrology.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from app.engine.pharmacology import FUROSEMIDE_EQUIV_H, Drug
from app.models.telemetry import RenalStatus

if TYPE_CHECKING:  # pragma: no cover
    from app.engine.mcs_coupling import MCSSimulation

FLUID_TIME_SCALE = 6.0
GFR_NORMAL = 100.0  # mL/min
URINE_PER_GFR = 0.8  # mL/h of urine per mL/min of GFR (100 mL/min -> 80 mL/h, ~1 mL/kg/h)
URINE_TAU_S = 90.0  # urimeter smoothing
INJURY_RATE = 0.0004  # per second of full hypoperfusion
INJURY_RECOVERY = 0.00003  # per second when perfused
DIURETIC_TAU_S = 900.0
# Haemoglobinuria: free haemoglobin passes the filter once haptoglobin is saturated, so the urine darkens before
# anything else on the chart does. Thresholds in mg/dL of plasma-free haemoglobin.
PFHB_TEA_URINE = 40.0
PFHB_DARK_URINE = 90.0
DIURETIC_EC50 = 40.0  # mg furosemide-equivalent
DIURETIC_MAX = 3.0  # urine x (1 + 3) at full effect with normal GFR
DOPAMINE_URINE_MAX = 0.5  # low-dose dopamine: more urine, no more filtration


def _smoothstep(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * (3.0 - 2.0 * x)


class RenalModel:
    def __init__(self, injury: float = 0.0) -> None:
        self.injury = injury
        self.injury_floor = 0.0
        self.diuretic_mg = 0.0
        self.infusion_pool_mg = 0.0  # furosemide-equivalent effect from a continuous infusion
        self.dopamine_urine = 0.0  # DA-1 natriuresis / diuresis (no change in GFR or injury)
        self.urine_appearance: str | None = None
        self.gfr = GFR_NORMAL
        self.rpp = 80.0
        # Share of renal arterial inflow mechanically obstructed (e.g. a balloon pump lying across
        # the visceral segment of the aorta). Perfusion pressure is unchanged; flow is not.
        self.obstruction = 0.0
        self.urine_ml_h: float | None = None
        self.maintenance_ml_h: float | None = None  # fixed at scenario start (recapture)
        self.weight_kg = 80.0
        # Cumulative balance since scenario start, mL (time-compressed).
        self.intake_ml = 0.0
        self.urine_ml = 0.0
        self.uf_ml = 0.0
        self.other_out_ml = 0.0

    def set_injury(self, injury: float) -> None:
        self.injury = min(0.95, max(0.0, injury))
        self.injury_floor = self.injury * 0.6  # established AKI recovers only partly within a drill

    def chart(self, ml: float) -> None:
        """Charted intake (fluid, blood products) or loss (bleeding, drains) on the I&O."""
        if ml >= 0:
            self.intake_ml += ml
        else:
            self.other_out_ml += -ml

    def give_diuretic(self, mg_furosemide_equivalent: float) -> None:
        self.diuretic_mg += mg_furosemide_equivalent

    def recapture(self) -> None:
        """Scenario T+00:00: maintenance matches the current urine output, balance counters reset."""
        self.urine_ml_h = self.target_urine_ml_h()
        self.maintenance_ml_h = self.urine_ml_h
        self.intake_ml = self.urine_ml = self.uf_ml = self.other_out_ml = 0.0

    @property
    def diuretic_effect(self) -> float:
        d = self.diuretic_mg + self.infusion_pool_mg
        return d / (d + DIURETIC_EC50) if d > 0 else 0.0

    def target_urine_ml_h(self) -> float:
        g = self.gfr / GFR_NORMAL
        boost = DIURETIC_MAX * self.diuretic_effect * (1.0 - self.injury) * min(1.0, g * 1.5)
        # Low-dose ("renal dose") dopamine: the urimeter fills faster, the kidney is no better off.
        boost += self.dopamine_urine * (1.0 - self.injury) * min(1.0, g * 1.5)
        return URINE_PER_GFR * self.gfr * (1.0 + boost)

    def update(self, sim: "MCSSimulation", dt: float) -> float:
        """Advance ``dt`` s. Returns the patient volume change from kidneys + maintenance (mL)."""
        h = sim.hemodynamics
        if h is None:
            return 0.0
        # Renal venous outflow pressure: the higher of CVP and intra-abdominal pressure (abdominal compartment).
        venous = max(h.cvp, getattr(sim, "intra_abdominal_pressure", 0.0))
        self.rpp = h.mean_arterial_pressure - venous
        ci = h.total_systemic_flow / max(sim.labs.bsa, 1.0)
        f_p = _smoothstep((self.rpp - 35.0) / 30.0)
        f_q = min(1.0, max(0.0, ci / 2.2))
        f_c = min(1.0, max(0.25, 1.0 - 0.05 * max(0.0, venous - 12.0)))
        perfusion = f_p * f_q
        self.gfr = GFR_NORMAL * perfusion * f_c * (1.0 - self.injury) * (1.0 - self.obstruction)

        # Acute kidney injury: hypoperfusion, critical O2 delivery, free haemoglobin.
        tr = sim.labs.transport
        hit = max(0.0, 0.6 - perfusion) / 0.6
        if tr is not None and tr.do2i < 280.0:
            hit = max(hit, 0.5)
        if sim.labs.pfhb > 50.0:
            hit += 0.3
        if hit > 0.0:
            self.injury = min(0.95, self.injury + INJURY_RATE * hit * dt)
        elif self.injury > self.injury_floor:
            self.injury = max(self.injury_floor, self.injury - INJURY_RECOVERY * dt)

        self.diuretic_mg *= math.exp(-dt / DIURETIC_TAU_S)
        self._update_drips(sim, dt)
        target = self.target_urine_ml_h()
        if self.urine_ml_h is None:
            self.urine_ml_h = target
        else:
            self.urine_ml_h += (target - self.urine_ml_h) * (1.0 - math.exp(-dt / URINE_TAU_S))
        if self.maintenance_ml_h is None:
            self.maintenance_ml_h = self.urine_ml_h
        scale = FLUID_TIME_SCALE * dt / 3600.0
        urine = self.urine_ml_h * scale
        maint = self.maintenance_ml_h * scale
        self.urine_ml += urine
        self.intake_ml += maint
        return maint - urine

    def _update_drips(self, sim: "MCSSimulation", dt: float) -> None:
        """Continuous furosemide, low-dose dopamine and dye in the urine, read off the drips."""
        drips = sim.drugs
        rate = drips.infusions[Drug.FUROSEMIDE].rate
        # A continuous infusion settles at FUROSEMIDE_EQUIV_H hours' worth of bolus-equivalent effect,
        # reached with the same time constant as a bolus wears off.
        steady = rate * FUROSEMIDE_EQUIV_H
        self.infusion_pool_mg += (steady - self.infusion_pool_mg) * (1.0 - math.exp(-dt / DIURETIC_TAU_S))
        dopa = drips.infusions[Drug.DOPAMINE].effect
        self.dopamine_urine = DOPAMINE_URINE_MAX * min(dopa, 5.0) / (min(dopa, 5.0) + 2.5) if dopa > 0 else 0.0
        self.urine_appearance = drips.urine_appearance() or self._pigment(sim.labs.pfhb)

    @staticmethod
    def _pigment(pfhb: float) -> str | None:
        """Haemoglobinuria: the bedside's earliest sign that red cells are being destroyed mechanically."""
        if pfhb >= PFHB_DARK_URINE:
            return "dark red-brown (pigmented)"
        if pfhb >= PFHB_TEA_URINE:
            return "tea-coloured (pigmented)"
        return None

    def status(self, crrt_net_uf_ml_h: float = 0.0, iap: float = 7.0) -> RenalStatus:
        uo = self.urine_ml_h or 0.0
        return RenalStatus(
            urine_ml_h=round(uo),
            urine_ml_kg_h=round(uo / max(self.weight_kg, 1.0), 2),
            weight_kg=round(self.weight_kg, 1),
            urine_total_ml=round(self.urine_ml),
            intake_ml=round(self.intake_ml),
            output_ml=round(self.urine_ml + self.uf_ml + self.other_out_ml),
            net_balance_ml=round(self.intake_ml - self.urine_ml - self.uf_ml - self.other_out_ml),
            crrt_uf_total_ml=round(self.uf_ml),
            maintenance_ml_h=round(self.maintenance_ml_h or 0.0),
            gfr_ml_min=round(self.gfr, 1),
            renal_perfusion_pressure=round(self.rpp),
            intra_abdominal_pressure=round(iap, 1),
            injury=round(self.injury, 2),
            diuretic_effect=round(self.diuretic_effect, 2),
            urine_appearance=self.urine_appearance,
            time_scale=FLUID_TIME_SCALE,
        )
