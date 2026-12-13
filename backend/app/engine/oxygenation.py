"""Whole-body O2 / CO2 balance coupled to native and ECMO flows.

Computed once per beat from beat-averaged flows (quasi-steady), then smoothed with
a first-order lag so values drift over seconds rather than jump.

Blood streams are mixed by O2 *content* (Hb-bound + dissolved), so PaO2 stays
realistic when well-oxygenated ECMO return mixes with native blood.

* Lungs: shunt-fraction model. End-capillary PO2 = alveolar PO2 from the alveolar
  gas equation; a fraction ``shunt`` of pulmonary flow bypasses ventilated alveoli.
* VA-ECMO (femoral return): blood ejected by the LV (aortic valve + microaxial pump/LVAD)
  reaches the aortic root first and preferentially perfuses the upper body
  (coronaries, right arm, brain). Retrograde ECMO flow supplies the rest. When a
  recovering LV ejects poorly oxygenated blood from injured lungs, the right
  radial saturation falls below the femoral saturation (Harlequin / North-South).
* VV-ECMO: oxygenated return mixes with venous return before the RV; a fraction is
  recirculated straight back into the drainage cannula. SaO2 depends on effective
  ECMO flow relative to native cardiac output.
* V-AV ECMO: part of the oxygenated return goes to the right atrium (jugular
  return cannula), raising pulmonary arterial O2 content so the LV ejects
  better-oxygenated blood to the upper body.
* PEEP recruits collapsed alveoli: the effective shunt falls with PEEP above 5
  cmH2O, up to the recruitable share of the shunt (no haemodynamic PEEP effect).
* CO2: PaCO2 = 0.863 * VCO2 / (effective alveolar ventilation + membrane
  clearance); membrane clearance scales with sweep gas flow.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

O2_CAPACITY = 1.34  # mL O2 / g Hb
O2_SOLUBILITY = 0.003  # mL O2 / dL / mmHg


@dataclass
class RespiratoryParams:
    shunt_fraction: float = 0.05
    fio2: float = 0.21
    alveolar_ventilation_lpm: float = 4.5
    hemoglobin: float = 12.0  # g/dL
    vo2_ml_min: float = 250.0
    vco2_ml_min: float = 200.0
    upper_body_flow_fraction: float = 0.35  # share of systemic flow to aortic arch branches + coronaries
    peep: float = 5.0  # cmH2O
    recruitable_shunt_fraction: float = 0.5  # share of the shunt that PEEP can recruit
    # Respiratory-system compliance and set tidal volume: shown on the ventilator (plateau pressure);
    # they do not change gas exchange in this model.
    compliance_ml_cmh2o: float = 50.0
    tidal_volume_ml: float = 420.0
    # Set by the ventilator model: alveolar ventilation relative to the starting settings, and the
    # PEEP that actually reaches the alveoli (None = set PEEP; 0 when the circuit is disconnected).
    ventilation_scale: float = 1.0
    peep_delivered: float | None = None

    @property
    def effective_shunt(self) -> float:
        peep = self.peep if self.peep_delivered is None else self.peep_delivered
        recruit = min(1.0, max(0.0, (peep - 5.0) / 15.0))
        return self.shunt_fraction * (1.0 - self.recruitable_shunt_fraction * recruit)


def saturation(po2: float) -> float:
    """Severinghaus O2 dissociation curve."""
    po2 = max(po2, 0.1)
    return 1.0 / (23400.0 / (po2**3 + 150.0 * po2) + 1.0)


def content(po2: float, hb: float) -> float:
    return O2_CAPACITY * hb * saturation(po2) + O2_SOLUBILITY * po2


def po2_from_content(c: float, hb: float) -> float:
    lo, hi = 0.5, 700.0
    if c <= content(lo, hb):
        return lo
    if c >= content(hi, hb):
        return hi
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if content(mid, hb) < c:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


@dataclass
class GasExchangeInputs:
    lv_output_lpm: float  # blood leaving the LV (aortic valve + Impella/LVAD)
    pulmonary_flow_lpm: float
    ecmo_flow_lpm: float  # 0 if no ECMO, may be negative if retrograde
    ecmo_mode: str | None  # "VA", "VV" or None
    oxygenator_po2: Callable[[float, float], float] | None = None  # (PO2 in, Hb g/dL) -> PO2 out
    membrane_co2_clearance_lpm: float = 0.0
    recirculation: float = 0.0
    vav_fraction: float = 0.0  # V-AV: share of ECMO return sent to the right atrium
    upper_body_return: bool = False  # VA return via axillary / central cannula (arch perfused first)
    # Percutaneous LA-FA VAD (no ECMO): pump stream returned retrograde up the femoral artery. Its blood
    # is pulmonary venous, plus systemic venous blood when the transseptal inflow sits in the RA
    # (right-to-left shunt), optionally through an oxygenator. lv_output_lpm then excludes the LA share.
    femoral_pump_flow_lpm: float = 0.0
    femoral_pump_venous_fraction: float = 0.0
    femoral_pump_oxygenator: Callable[[float, float], float] | None = None
    # Ventricular septal defect, beat-averaged: left-to-right flow joins the RV output (raising PA
    # saturation, the oximetry step-up); right-to-left flow mixes RV blood into what the LV ejects.
    vsd_lr_lpm: float = 0.0
    vsd_rl_lpm: float = 0.0


@dataclass
class GasExchangeResult:
    po2_upper: float
    po2_lower: float
    po2_venous: float
    paco2: float
    pre_oxy_po2: float | None
    post_oxy_po2: float | None
    po2_native: float = 95.0  # blood the LV ejects (pulmonary venous, plus any right-to-left VSD admixture)
    po2_pa: float | None = None  # pulmonary arterial blood when it differs from mixed venous (VSD, VV return)
    po2_pv: float | None = None  # pulmonary venous blood (before any right-to-left admixture)


class GasExchange:
    def __init__(self, params: RespiratoryParams | None = None, tau_o2_s: float = 4.0, tau_co2_s: float = 12.0) -> None:
        self.params = params or RespiratoryParams()
        self.tau_o2 = tau_o2_s
        self.tau_co2 = tau_co2_s
        self.paco2 = 40.0
        self.po2_upper = 95.0
        self.po2_lower = 95.0
        self.po2_venous = 40.0
        self.pre_oxy_po2: float | None = None
        self.post_oxy_po2: float | None = None
        self.po2_native = 95.0
        self.po2_pa = 40.0
        self.po2_pv = 95.0
        self._initialised = False

    def _steady_state(self, x: GasExchangeInputs, paco2: float) -> GasExchangeResult:
        p = self.params
        hb = p.hemoglobin
        # Apnoeic / severely hypoventilated alveolar gas cannot fall far below mixed-venous PO2.
        pao2_alv = max(min(30.0, max(1.0, self.po2_venous)), p.fio2 * 713.0 - paco2 / 0.8)
        c_cap = content(pao2_alv, hb)
        shunt = p.effective_shunt
        vo2_dl = p.vo2_ml_min / 10.0  # (mL/min) / (dL/L) -> per L/min of flow in dL units

        q_lv = max(0.0, x.lv_output_lpm)
        q_ecmo = max(0.0, x.ecmo_flow_lpm)
        mode = x.ecmo_mode if q_ecmo > 0.0 and x.oxygenator_po2 is not None else None
        oxy = x.oxygenator_po2

        c_v = content(40.0, hb)
        c_upper = c_lower = c_cap
        pre = post = None
        q_lr = max(0.0, x.vsd_lr_lpm)
        q_rl = min(max(0.0, x.vsd_rl_lpm), max(q_lv, 0.0))
        c_pv_prev = c_cap

        def vsd_pa(c_rv_in: float, q_pulm: float) -> float:
            # RV output = venous return (or ECMO-mixed RA blood) + left-to-right shunt of LV blood.
            if q_lr <= 0.0:
                return c_rv_in
            share = min(q_lr, q_pulm) / max(q_pulm, 1e-6)
            return (1.0 - share) * c_rv_in + share * c_pv_prev

        def lv_eject(c_pv_now: float, c_rv: float) -> float:
            if q_rl <= 0.0 or q_lv <= 1e-6:
                return c_pv_now
            share = q_rl / q_lv
            return (1.0 - share) * c_pv_now + share * c_rv

        c_pa = c_v
        c_pv = c_ej = c_cap
        for _ in range(60):
            if mode == "VV":
                q_eff = min(q_ecmo * (1.0 - x.recirculation), max(q_lv, 0.1))
                c_drain_guess = c_v
                # Drained blood = recirculated return + venous return; iterate the loop.
                c_post = c_v
                for _ in range(20):
                    pre_po2 = po2_from_content(c_drain_guess, hb)
                    c_post = content(oxy(pre_po2, hb), hb)  # type: ignore[misc]
                    c_drain_guess = x.recirculation * c_post + (1.0 - x.recirculation) * c_v
                pre, post = c_drain_guess, c_post
                q_tot = max(q_lv, 0.1)
                c_ra = (q_eff * c_post + (q_tot - q_eff) * c_v) / q_tot
                c_pa = vsd_pa(c_ra, max(x.pulmonary_flow_lpm, 0.1))
                c_pv = (1.0 - shunt) * c_cap + shunt * c_pa
                c_upper = c_lower = c_ej = lv_eject(c_pv, c_ra)
                q_systemic = q_tot
                c_art_mean = c_upper
            elif mode == "VA":
                c_post = content(oxy(po2_from_content(c_v, hb), hb), hb)  # type: ignore[misc]
                pre, post = c_v, c_post
                q_pulm = max(x.pulmonary_flow_lpm, 0.1)
                q_ven = min(q_ecmo * x.vav_fraction, q_pulm)
                c_ra = (q_ven * c_post + (q_pulm - q_ven) * c_v) / q_pulm
                c_pa = vsd_pa(c_ra, q_pulm)
                c_pv = (1.0 - shunt) * c_cap + shunt * c_pa
                c_ej = lv_eject(c_pv, c_ra)
                q_art = q_ecmo * (1.0 - x.vav_fraction)
                q_systemic = q_lv + q_art
                q_upper = p.upper_body_flow_fraction * q_systemic
                # Femoral return: native LV output reaches the arch first. Upper-body return: ECMO first.
                native_to_upper = max(0.0, q_upper - q_art) if x.upper_body_return else min(q_lv, q_upper)
                native_to_upper = min(native_to_upper, q_lv)
                c_upper = (native_to_upper * c_ej + (q_upper - native_to_upper) * c_post) / max(q_upper, 1e-6)
                q_lower = q_systemic - q_upper
                native_to_lower = q_lv - native_to_upper
                c_lower = (native_to_lower * c_ej + (q_lower - native_to_lower) * c_post) / max(q_lower, 1e-6)
                if q_art <= 1e-6:
                    c_lower = c_ej
                c_art_mean = (q_upper * c_upper + q_lower * c_lower) / max(q_systemic, 1e-6)
            elif x.femoral_pump_flow_lpm > 0.0:
                c_pa = vsd_pa(c_v, max(x.pulmonary_flow_lpm, 0.1))
                c_pv = c_ej = (1.0 - shunt) * c_cap + shunt * c_pa
                f = x.femoral_pump_venous_fraction
                c_pump = (1.0 - f) * c_pv + f * c_v
                if x.femoral_pump_oxygenator is not None:
                    pre = c_pump
                    c_pump = content(x.femoral_pump_oxygenator(po2_from_content(c_pump, hb), hb), hb)
                    post = c_pump
                q_art = x.femoral_pump_flow_lpm
                q_systemic = q_lv + q_art
                q_upper = p.upper_body_flow_fraction * q_systemic
                native_to_upper = min(q_lv, q_upper)  # LV ejection reaches the arch first
                c_upper = (native_to_upper * c_pv + (q_upper - native_to_upper) * c_pump) / max(q_upper, 1e-6)
                q_lower = q_systemic - q_upper
                native_to_lower = q_lv - native_to_upper
                c_lower = (native_to_lower * c_pv + (q_lower - native_to_lower) * c_pump) / max(q_lower, 1e-6)
                c_art_mean = (q_upper * c_upper + q_lower * c_lower) / max(q_systemic, 1e-6)
                # The smaller femoral cannula jet mixes more in the descending aorta than VA-ECMO return:
                # stream halfway, mix halfway.
                c_upper = 0.5 * (c_upper + c_art_mean)
                c_lower = 0.5 * (c_lower + c_art_mean)
            else:
                c_pa = vsd_pa(c_v, max(x.pulmonary_flow_lpm, 0.1))
                c_pv = (1.0 - shunt) * c_cap + shunt * c_pa
                c_upper = c_lower = c_ej = lv_eject(c_pv, c_v)
                q_systemic = q_lv
                c_art_mean = c_upper
            c_pv_prev = c_pv
            c_v_new = max(content(8.0, hb), c_art_mean - vo2_dl / max(q_systemic, 0.3))
            if abs(c_v_new - c_v) < 1e-4:
                c_v = c_v_new
                break
            c_v = 0.5 * c_v + 0.5 * c_v_new

        # CO2: lung clearance requires pulmonary blood flow as well as ventilation.
        lung_va = p.alveolar_ventilation_lpm * p.ventilation_scale * (1.0 - shunt) * min(1.0, x.pulmonary_flow_lpm / 2.5)
        paco2_ss = 0.863 * p.vco2_ml_min / max(lung_va + x.membrane_co2_clearance_lpm, 0.3)
        return GasExchangeResult(
            po2_upper=po2_from_content(c_upper, hb),
            po2_lower=po2_from_content(c_lower, hb),
            po2_venous=po2_from_content(c_v, hb),
            paco2=min(paco2_ss, 150.0),
            pre_oxy_po2=None if pre is None else po2_from_content(pre, hb),
            post_oxy_po2=None if post is None else po2_from_content(post, hb),
            po2_native=po2_from_content(c_ej, hb),
            po2_pa=po2_from_content(c_pa, hb),
            po2_pv=po2_from_content(c_pv, hb),
        )

    def update(self, x: GasExchangeInputs, elapsed_s: float) -> None:
        ss = self._steady_state(x, self.paco2)
        if not self._initialised:
            a_o2 = a_co2 = 1.0
            self._initialised = True
        else:
            a_o2 = 1.0 - math.exp(-elapsed_s / self.tau_o2)
            a_co2 = 1.0 - math.exp(-elapsed_s / self.tau_co2)
        self.po2_upper += a_o2 * (ss.po2_upper - self.po2_upper)
        self.po2_lower += a_o2 * (ss.po2_lower - self.po2_lower)
        self.po2_venous += a_o2 * (ss.po2_venous - self.po2_venous)
        self.paco2 += a_co2 * (ss.paco2 - self.paco2)
        self.pre_oxy_po2 = ss.pre_oxy_po2
        self.post_oxy_po2 = ss.post_oxy_po2
        self.po2_native += a_o2 * (ss.po2_native - self.po2_native)
        if ss.po2_pa is not None:
            self.po2_pa += a_o2 * (ss.po2_pa - self.po2_pa)
        if ss.po2_pv is not None:
            self.po2_pv += a_o2 * (ss.po2_pv - self.po2_pv)

    @property
    def spo2_upper(self) -> float:
        return saturation(self.po2_upper)

    @property
    def spo2_lower(self) -> float:
        return saturation(self.po2_lower)

    @property
    def svo2(self) -> float:
        return saturation(self.po2_venous)
