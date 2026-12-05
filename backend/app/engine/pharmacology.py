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


MAX_DOSE = {Drug.NOREPINEPHRINE: 1.0, Drug.DOBUTAMINE: 20.0}  # mcg/kg/min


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
            raise ValueError(f"{drug} rate must be 0-{MAX_DOSE[drug]} mcg/kg/min")
        self.infusions[drug].rate = rate

    def advance(self, dt: float) -> None:
        a = 1.0 - math.exp(-dt / ONSET_TAU_S)
        for inf in self.infusions.values():
            inf.effect += a * (inf.rate - inf.effect)

    @property
    def active(self) -> bool:
        return any(i.rate > 0 or i.effect > 1e-4 for i in self.infusions.values())

    def apply(self, base: CirculationParams) -> CirculationParams:
        ne = self.infusions[Drug.NOREPINEPHRINE].effect
        dobu = self.infusions[Drug.DOBUTAMINE].effect
        svr_mult = (1.0 + _emax(ne, 1.2, 0.15)) * (1.0 - _emax(dobu, 0.20, 8.0))
        lv_ees_mult = 1.0 + _emax(ne, 0.25, 0.2) + _emax(dobu, 0.9, 7.0)
        rv_ees_mult = 1.0 + _emax(ne, 0.20, 0.2) + _emax(dobu, 0.8, 7.0)
        hr_add = _emax(dobu, 25.0, 10.0)
        venous_v0_drop = _emax(ne, 350.0, 0.2)
        return replace(
            base,
            svr=base.svr * svr_mult,
            heart_rate=min(180.0, base.heart_rate + hr_add),
            lv=replace(base.lv, ees=base.lv.ees * lv_ees_mult),
            rv=replace(base.rv, ees=base.rv.ees * rv_ees_mult),
            v0_sv=base.v0_sv - venous_v0_drop,
        )

    def rates(self) -> dict[str, float]:
        return {d.value: i.rate for d, i in self.infusions.items()}
