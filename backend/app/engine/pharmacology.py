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
* Dopamine (0-20 mcg/kg/min): dose-dependent. Low dose (under ~3) is mostly DA-1
  renal/splanchnic vasodilation with a small rise in urine output and no gain in GFR or
  protection from injury ("renal dose" does not exist); mid dose (3-10) is beta-1
  inotropy with marked chronotropy; above ~8-10 alpha-1 vasoconstriction dominates.
  More chronotropic, and more arrhythmogenic, than dobutamine at equal inotropy.
* Nicardipine (0-15 mg/hr): dihydropyridine calcium-channel blocker. Arterial (resistance
  vessel) vasodilation with almost no venodilation and no inotropy, so it lowers afterload
  without dropping preload or contractility - the lever for a durable pump whose flow has
  fallen because the pressure head is too high. Mild reflex tachycardia, mild pulmonary
  vasodilation.
* Furosemide infusion (0-40 mg/hr): continuous loop diuretic, handled by the kidney
  model (``RenalModel``) rather than by the circulation; the infusion builds a
  furosemide-equivalent effect pool, so it still does nothing without filtration.
* Heparin (0-40 units/kg/hr): tracked for the order log and debrief; no haemodynamic
  effect (no coagulation model yet).

Rescue agents for vasoplegia act on the nitric oxide / cGMP pathway rather than on
adrenergic receptors, and are given as a dose, so they carry their own effect pools:

* Methylene blue (1-2 mg/kg over 20-30 min, then 0-1 mg/kg/hr): inhibits soluble
  guanylate cyclase, so it raises SVR most when the problem is NO-mediated vasoplegia
  and little when vascular tone is already normal. Side effects modelled: a transient
  fall in the *displayed* pulse-oximeter saturation (optical interference; the blood gas
  is unchanged), blue-green urine, and a small rise in PVR.
* Hydroxocobalamin (5 g over 15 min): scavenges NO, raising SVR in the same setting.
  Side effects modelled: deep red urine and skin, and red discolouration of the blood,
  which sets off the CRRT blood-leak detector.

Neither is first line; the dose guardrails live in ``app.ai.guardrails``. Emax and EC50
values are teaching approximations, not pharmacokinetic data.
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
    DOPAMINE = "dopamine"
    FUROSEMIDE = "furosemide"
    METHYLENE_BLUE = "methylene_blue"
    NICARDIPINE = "nicardipine"


class DoseDrug(StrEnum):
    """Given as a dose over minutes, not as a titrated drip."""

    METHYLENE_BLUE = "methylene_blue"
    HYDROXOCOBALAMIN = "hydroxocobalamin"


DOSE_UNITS = {DoseDrug.METHYLENE_BLUE: "mg/kg", DoseDrug.HYDROXOCOBALAMIN: "g"}
DOSE_DEFAULT = {DoseDrug.METHYLENE_BLUE: 1.5, DoseDrug.HYDROXOCOBALAMIN: 5.0}
DOSE_MAX = {DoseDrug.METHYLENE_BLUE: 4.0, DoseDrug.HYDROXOCOBALAMIN: 10.0}
# Over how long the dose is given, and how long the effect then lasts (teaching constants).
DOSE_INFUSE_S = {DoseDrug.METHYLENE_BLUE: 1500.0, DoseDrug.HYDROXOCOBALAMIN: 900.0}
DOSE_TAU_S = {DoseDrug.METHYLENE_BLUE: 3600.0, DoseDrug.HYDROXOCOBALAMIN: 5400.0}
# Optical interference (pulse oximetry, urine, blood colour) outlasts the vasoactive effect.
DYE_TAU_S = {DoseDrug.METHYLENE_BLUE: 1800.0, DoseDrug.HYDROXOCOBALAMIN: 7200.0}
MB_INFUSION_EQUIV_H = 2.0  # a 1 mg/kg/hr drip settles at about 2 mg/kg of effect
FUROSEMIDE_EQUIV_H = 4.0  # a 10 mg/hr drip settles at about a 40 mg bolus of effect
SVR_REFERENCE = 0.95  # mmHg*s/mL, a normal systemic resistance in this model
NO_FULL_EFFECT = 0.35  # NO-pathway effect (sum of the two agents' Emax terms) counted as a full dose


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
    Drug.DOPAMINE: 20.0,
    Drug.FUROSEMIDE: 40.0,
    Drug.METHYLENE_BLUE: 1.0,
    Drug.NICARDIPINE: 15.0,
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
    Drug.DOPAMINE: "mcg/kg/min",
    Drug.FUROSEMIDE: "mg/hr",
    Drug.METHYLENE_BLUE: "mg/kg/hr",
    Drug.NICARDIPINE: "mg/hr",
}
# Drips that are not vasoactive: they do not by themselves make the circulation "active".
NON_CIRCULATORY = (Drug.HEPARIN, Drug.BIVALIRUDIN, Drug.FUROSEMIDE)


def _emax(dose: float, emax: float, ec50: float) -> float:
    return emax * dose / (dose + ec50) if dose > 0 else 0.0


@dataclass
class Infusion:
    rate: float = 0.0  # mcg/kg/min, as ordered
    effect: float = 0.0  # effect-site equivalent dose


@dataclass
class DosePool:
    """A dose given over minutes: ``pending`` is still going in, ``level`` is the effect site."""

    given: float = 0.0  # cumulative dose given, in the drug's own unit
    pending: float = 0.0  # not yet delivered
    level: float = 0.0  # vasoactive effect pool
    dye: float = 0.0  # optical interference pool (outlasts the vasoactive effect)


class Pharmacology:
    def __init__(self) -> None:
        self.infusions: dict[Drug, Infusion] = {d: Infusion() for d in Drug}
        self.doses: dict[DoseDrug, DosePool] = {d: DosePool() for d in DoseDrug}
        #: Catecholamine (alpha-1) resistance, 0-1. In NO-mediated vasoplegia the vessels stop
        #: answering norepinephrine: the dose goes up and the pressure does not. Vasopressin acts
        #: on V1 receptors and keeps working, which is why it is added early. A nitric oxide
        #: pathway agent restores most of the alpha response, so the catecholamine already running
        #: starts to work again - part of why the pressure jumps after methylene blue.
        self.alpha_resistance = 0.0

    def set_rate(self, drug: Drug, rate: float) -> None:
        if not 0.0 <= rate <= MAX_DOSE[drug]:
            raise ValueError(f"{drug} rate must be 0-{MAX_DOSE[drug]} {UNITS[drug]}")
        self.infusions[drug].rate = rate

    def give_dose(self, drug: DoseDrug, dose: float) -> None:
        if not 0.0 < dose <= DOSE_MAX[drug]:
            raise ValueError(f"{drug} dose must be 0-{DOSE_MAX[drug]} {DOSE_UNITS[drug]}")
        pool = self.doses[drug]
        pool.given += dose
        pool.pending += dose

    def given(self, drug: DoseDrug) -> float:
        """Cumulative dose given so far, in the drug's own unit."""
        return self.doses[drug].given

    def advance(self, dt: float) -> None:
        a = 1.0 - math.exp(-dt / ONSET_TAU_S)
        for inf in self.infusions.values():
            inf.effect += a * (inf.rate - inf.effect)
        for drug, pool in self.doses.items():
            # The dose runs in over DOSE_INFUSE_S (about 95% of it by the end of that window).
            delivered = pool.pending * (1.0 - math.exp(-3.0 * dt / DOSE_INFUSE_S[drug]))
            pool.pending -= delivered
            pool.level = pool.level * math.exp(-dt / DOSE_TAU_S[drug]) + delivered
            pool.dye = pool.dye * math.exp(-dt / DYE_TAU_S[drug]) + delivered

    @property
    def active(self) -> bool:
        drips = any((i.rate > 0 or i.effect > 1e-4) for d, i in self.infusions.items() if d not in NON_CIRCULATORY)
        return drips or any(p.level > 1e-4 or p.pending > 1e-4 for p in self.doses.values())

    @property
    def pending(self) -> bool:
        """Anything at all to advance, including drips that act outside the circulation."""
        return self.active or any(i.rate > 0 or i.effect > 1e-4 for i in self.infusions.values()) \
            or any(p.dye > 1e-4 for p in self.doses.values())

    # ------------------------------------------------------------ NO pathway
    def no_pathway_level(self) -> tuple[float, float]:
        """(methylene blue mg/kg equivalent, hydroxocobalamin g equivalent) at the effect site."""
        mb = self.doses[DoseDrug.METHYLENE_BLUE].level + self.infusions[Drug.METHYLENE_BLUE].effect * MB_INFUSION_EQUIV_H
        return mb, self.doses[DoseDrug.HYDROXOCOBALAMIN].level

    @staticmethod
    def vasoplegia_gain(base_svr: float) -> float:
        """1.0 in frank NO-mediated vasoplegia, falling to 0.15 when vascular tone is normal.

        Guanylate-cyclase inhibition and NO scavenging only have something to reverse when the
        vessels are dilated by the NO pathway, so low baseline resistance stands in for vasoplegia.
        """
        low_tone = min(1.0, max(0.0, (SVR_REFERENCE - 0.05 - base_svr) / 0.35))
        return 0.15 + 0.85 * low_tone

    def pulse_ox_bias(self) -> float:
        """Saturation points the *displayed* pulse oximeter reads below the truth (dye artifact)."""
        mb = self.doses[DoseDrug.METHYLENE_BLUE].dye + self.infusions[Drug.METHYLENE_BLUE].effect * MB_INFUSION_EQUIV_H
        return _emax(mb, 0.20, 1.0)  # up to about 15-20 saturation points right after 1.5-2 mg/kg

    def red_dye(self) -> float:
        """0-1: how strongly hydroxocobalamin is still colouring blood and urine red."""
        return min(1.0, self.doses[DoseDrug.HYDROXOCOBALAMIN].dye / 5.0)

    def blue_dye(self) -> float:
        """0-1: how strongly methylene blue is still colouring urine blue-green."""
        mb = self.doses[DoseDrug.METHYLENE_BLUE].dye + self.infusions[Drug.METHYLENE_BLUE].effect * MB_INFUSION_EQUIV_H
        return min(1.0, mb / 1.5)

    def urine_appearance(self) -> str | None:
        red, blue = self.red_dye(), self.blue_dye()
        if red < 0.1 and blue < 0.1:
            return None
        if red >= blue:
            return "dark red"
        return "blue-green"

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
        dopa = self.infusions[Drug.DOPAMINE].effect
        nic = self.infusions[Drug.NICARDIPINE].effect
        mb, hydroxo = self.no_pathway_level()
        # Dopamine: DA-1 vasodilation at low dose, alpha-1 vasoconstriction only above ~8 mcg/kg/min.
        dopa_alpha = _emax(max(0.0, dopa - 8.0), 0.9, 7.0)
        # Methylene blue and hydroxocobalamin work on the NO / cGMP pathway, so they do most
        # when the vessels are dilated by that pathway and little when tone is already normal.
        no_gain = self.vasoplegia_gain(base.svr)
        no_effect = _emax(mb, 0.55, 1.0) + _emax(hydroxo, 0.45, 2.5)
        no_svr = no_gain * no_effect
        # The same agents give the alpha receptors their grip back (up to 85% of what was lost).
        recovery = min(0.85, 0.85 * no_effect / NO_FULL_EFFECT)
        alpha = 1.0 - min(1.0, max(0.0, self.alpha_resistance)) * (1.0 - recovery)
        # Epinephrine: beta effects saturate early, alpha effects need higher doses.
        svr_mult = (
            (1.0 + alpha * (_emax(ne, 1.2, 0.15) + _emax(epi, 1.0, 0.25) + dopa_alpha) + _emax(avp, 0.8, 0.03) + no_svr)
            * (1.0 - _emax(dobu, 0.20, 8.0))
            * (1.0 - _emax(mil, 0.30, 0.4))  # inodilator: systemic vasodilation
            * (1.0 - _emax(min(dopa, 8.0), 0.10, 2.0))  # DA-1 renal / splanchnic vasodilation
            * (1.0 - _emax(nic, 0.40, 4.0))  # dihydropyridine: arterial vasodilation
        )
        # Milrinone (PDE-3): inotropy without beta receptors, so beta-blockade does not blunt it.
        # Esmolol: beta-1 blockade lowers heart rate and contractility (and blunts dobutamine / epinephrine).
        beta_block = 1.0 - _emax(esm, 0.75, 120.0)
        lv_ees_mult = (1.0 + _emax(ne, 0.25, 0.2) + beta_block * (_emax(dobu, 0.9, 7.0) + _emax(epi, 0.9, 0.05) + _emax(dopa, 0.55, 6.0)) + _emax(mil, 0.5, 0.4)) \
            * (1.0 - _emax(esm, 0.30, 150.0))
        rv_ees_mult = (1.0 + _emax(ne, 0.20, 0.2) + beta_block * (_emax(dobu, 0.8, 7.0) + _emax(epi, 0.8, 0.05) + _emax(dopa, 0.50, 6.0)) + _emax(mil, 0.6, 0.4)) \
            * (1.0 - _emax(esm, 0.30, 150.0))
        # Dopamine is the most chronotropic of the catecholamines here (and the most arrhythmogenic).
        hr_add = beta_block * (_emax(dobu, 25.0, 10.0) + _emax(epi, 30.0, 0.1) + _emax(dopa, 35.0, 9.0)) \
            + _emax(mil, 8.0, 0.4) + beta_block * _emax(nic, 12.0, 6.0) - _emax(esm, 40.0, 110.0)
        # Pulmonary vasodilators: milrinone (systemic and pulmonary), inhaled NO (pulmonary only).
        # Methylene blue blocks the same cGMP step in the lung, so it nudges PVR up.
        pvr_mult = (1.0 - _emax(mil, 0.30, 0.4)) * (1.0 - _emax(ino, 0.40, 5.0)) * (1.0 - _emax(nic, 0.15, 5.0)) \
            * (1.0 + _emax(mb, 0.15, 1.0))
        venous_v0_drop = alpha * (_emax(ne, 350.0, 0.2) + _emax(epi, 200.0, 0.2) + _emax(max(0.0, dopa - 8.0), 200.0, 8.0))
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
