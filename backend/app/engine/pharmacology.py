"""Vasoactive infusions as continuous effects on the circulation parameters.

Each drug has an effect-site level that approaches the infusion rate with a
first-order lag (onset/offset over ~1-2 min), then acts through saturating
(Emax) dose-response curves on model parameters. Effects are applied as
multipliers on the patient's *baseline* parameters, so stopping an infusion
returns the patient to baseline.

* Norepinephrine (0-1 mcg/kg/min): alpha-1 vasoconstriction (SVR up), venoconstriction
  (unstressed venous volume down -> more stressed volume / preload), modest beta-1
  inotropy.
* Dobutamine (0-20 mcg/kg/min): beta-1 inotropy (LV and RV Ees up), chronotropy,
  mild beta-2 vasodilation (SVR down).
* Epinephrine (0-0.5 mcg/kg/min): strong beta-1 inotropy and chronotropy at low dose,
  alpha-1 vasoconstriction rising with dose.
* Vasopressin (0-0.1 units/min): V1 vasoconstriction only (SVR up), no inotropy.
* Heparin (0-40 units/kg/hr): tracked for the order log and debrief; no haemodynamic
  effect (no coagulation model yet).

Emax and EC50 values are teaching approximations, not pharmacokinetic data.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from enum import StrEnum

from app.engine.circulation import CirculationParams

ONSET_TAU_S = 45.0


class Drug(StrEnum):
    NOREPINEPHRINE = "norepinephrine"
    DOBUTAMINE = "dobutamine"
    EPINEPHRINE = "epinephrine"
    VASOPRESSIN = "vasopressin"
    HEPARIN = "heparin"
    BIVALIRUDIN = "bivalirudin"
    MILRINONE = "milrinone"
    ESMOLOL = "esmolol"
    INHALED_NO = "inhaled_nitric_oxide"


MAX_DOSE = {
    Drug.NOREPINEPHRINE: 1.0,
    Drug.DOBUTAMINE: 20.0,
    Drug.EPINEPHRINE: 0.5,
    Drug.VASOPRESSIN: 0.1,
    Drug.HEPARIN: 40.0,
    Drug.BIVALIRUDIN: 0.5,
    Drug.MILRINONE: 0.75,
    Drug.ESMOLOL: 300.0,
    Drug.INHALED_NO: 40.0,
}
UNITS = {
    Drug.NOREPINEPHRINE: "mcg/kg/min",
    Drug.DOBUTAMINE: "mcg/kg/min",
    Drug.EPINEPHRINE: "mcg/kg/min",
    Drug.VASOPRESSIN: "units/min",
    Drug.HEPARIN: "units/kg/hr",
    Drug.BIVALIRUDIN: "mg/kg/hr",
    Drug.MILRINONE: "mcg/kg/min",
    Drug.ESMOLOL: "mcg/kg/min",
    Drug.INHALED_NO: "ppm",
}


def _emax(dose: float, emax: float, ec50: float) -> float:
    return emax * dose / (dose + ec50) if dose > 0 else 0.0


@dataclass
class Infusion:
    rate: float = 0.0  # mcg/kg/min, as ordered
    effect: float = 0.0  # effect-site equivalent dose


class Pharmacology:
    def __init__(self) -> None:
        self.infusions: dict[Drug, Infusion] = {d: Infusion() for d in Drug}

    def set_rate(self, drug: Drug, rate: float) -> None:
        if not 0.0 <= rate <= MAX_DOSE[drug]:
            raise ValueError(f"{drug} rate must be 0-{MAX_DOSE[drug]} {UNITS[drug]}")
        self.infusions[drug].rate = rate

    def advance(self, dt: float) -> None:
        a = 1.0 - math.exp(-dt / ONSET_TAU_S)
        for inf in self.infusions.values():
            inf.effect += a * (inf.rate - inf.effect)

    @property
    def active(self) -> bool:
        return any((i.rate > 0 or i.effect > 1e-4) for d, i in self.infusions.items() if d not in (Drug.HEPARIN, Drug.BIVALIRUDIN))

    def beta_block_factor(self) -> float:
        """1 = no beta-blockade; esmolol lowers it toward 0.25 (blunts beta-driven heart-rate rises)."""
        return 1.0 - _emax(self.infusions[Drug.ESMOLOL].effect, 0.75, 120.0)

    def apply(self, base: CirculationParams) -> CirculationParams:
        ne = self.infusions[Drug.NOREPINEPHRINE].effect
        dobu = self.infusions[Drug.DOBUTAMINE].effect
        epi = self.infusions[Drug.EPINEPHRINE].effect
        avp = self.infusions[Drug.VASOPRESSIN].effect
        mil = self.infusions[Drug.MILRINONE].effect
        esm = self.infusions[Drug.ESMOLOL].effect
        ino = self.infusions[Drug.INHALED_NO].effect
        # Epinephrine: beta effects saturate early, alpha effects need higher doses.
        svr_mult = (
            (1.0 + _emax(ne, 1.2, 0.15) + _emax(epi, 1.0, 0.25) + _emax(avp, 0.8, 0.03))
            * (1.0 - _emax(dobu, 0.20, 8.0))
            * (1.0 - _emax(mil, 0.30, 0.4))  # inodilator: systemic vasodilation
        )
        # Milrinone (PDE-3): inotropy without beta receptors, so beta-blockade does not blunt it.
        # Esmolol: beta-1 blockade lowers heart rate and contractility (and blunts dobutamine / epinephrine).
        beta_block = 1.0 - _emax(esm, 0.75, 120.0)
        lv_ees_mult = (1.0 + _emax(ne, 0.25, 0.2) + beta_block * (_emax(dobu, 0.9, 7.0) + _emax(epi, 0.9, 0.05)) + _emax(mil, 0.5, 0.4)) \
            * (1.0 - _emax(esm, 0.30, 150.0))
        rv_ees_mult = (1.0 + _emax(ne, 0.20, 0.2) + beta_block * (_emax(dobu, 0.8, 7.0) + _emax(epi, 0.8, 0.05)) + _emax(mil, 0.6, 0.4)) \
            * (1.0 - _emax(esm, 0.30, 150.0))
        hr_add = beta_block * (_emax(dobu, 25.0, 10.0) + _emax(epi, 30.0, 0.1)) + _emax(mil, 8.0, 0.4) - _emax(esm, 40.0, 110.0)
        # Pulmonary vasodilators: milrinone (systemic and pulmonary), inhaled NO (pulmonary only).
        pvr_mult = (1.0 - _emax(mil, 0.30, 0.4)) * (1.0 - _emax(ino, 0.40, 5.0))
        venous_v0_drop = _emax(ne, 350.0, 0.2) + _emax(epi, 200.0, 0.2)
        return replace(
            base,
            svr=base.svr * svr_mult,
            pvr=base.pvr * pvr_mult,
            heart_rate=min(180.0, max(35.0, base.heart_rate + hr_add)),
            lv=replace(base.lv, ees=base.lv.ees * lv_ees_mult),
            rv=replace(base.rv, ees=base.rv.ees * rv_ees_mult),
            v0_sv=base.v0_sv - venous_v0_drop,
        )

    def rates(self) -> dict[str, float]:
        return {d.value: i.rate for d, i in self.infusions.items()}
