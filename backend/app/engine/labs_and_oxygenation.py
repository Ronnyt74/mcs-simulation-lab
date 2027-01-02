"""Closed-loop clinical laboratory engine: oxygen transport, haematology, coagulation, haemolysis.

Every value here is computed from the running physiology; nothing is scripted.

Oxygen transport (each beat, from the gas-exchange and flow state)
    Q_total = native aortic-valve output + VA-ECMO arterial return + microaxial pump + LVAD flow   (L/min)
    CaO2  = 1.34 * Hb * SaO2 + 0.0031 * PaO2        (mL O2/dL; flow-weighted upper/lower body on femoral VA)
    CvO2  = 1.34 * Hb * SvO2 + 0.0031 * PvO2
    DO2I  = Q_total * CaO2 * 10 / BSA               (critical < 280 mL/min/m2)
    VO2I  = Q_total * (CaO2 - CvO2) * 10 / BSA
    O2ER  = (CaO2 - CvO2) / CaO2 * 100              (critical dysoxia > 50 %)

Hb, platelets, fibrinogen and clotting factors are tracked as *amounts* in the circulating blood
volume, so bleeding removes them in proportion, crystalloid dilutes them, the crystalloid that
leaves the vessels concentrates them again, and blood products add them. Hb feeds straight back
into gas exchange (``RespiratoryParams.hemoglobin``), so anaemia lowers CaO2, SvO2 and DO2 and
raises lactate through the existing extraction-driven lactate model.

Time scales: haemolysis markers, heparin / bivalirudin levels, creatinine (driven by GFR + CRRT
clearance from app.engine.renal) and transaminases are
deliberately compressed (minutes instead of hours) so they move within a 15-30 minute drill. The
constants are teaching approximations, not validated pharmacokinetics; see the README.

Results: ``order()`` samples the values at the moment of the draw. Point-of-care panels (gases,
DO2 calculator) result immediately; central-lab panels result after ``TURNAROUND_S`` unless
ordered stat.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from app.engine.oxygenation import O2_CAPACITY, saturation

if TYPE_CHECKING:  # pragma: no cover
    from app.engine.mcs_coupling import MCSSimulation

O2_SOLUBILITY_CLINICAL = 0.0031  # mL O2 / dL / mmHg (bedside formula)
DO2I_CRITICAL = 280.0  # mL/min/m2
O2ER_CRITICAL = 50.0  # %
PFHB_CRITICAL = 40.0  # mg/dL
ANTI_XA_RANGE = (0.3, 0.7)  # IU/mL

LabPanel = Literal[
    "abg_radial", "abg_left_radial", "abg_femoral", "vbg", "ecmo_circuit_gas",
    "oxygen_transport", "cbc", "coags_act", "hemolysis_bmp", "cardiac_output_study", "oximetry_run",
]
POINT_OF_CARE: frozenset[str] = frozenset({"abg_radial", "abg_left_radial", "abg_femoral", "vbg", "ecmo_circuit_gas", "oxygen_transport",
                                           "cardiac_output_study", "oximetry_run"})
TURNAROUND_S: dict[str, float] = {"cbc": 60.0, "coags_act": 90.0, "hemolysis_bmp": 120.0}
PANEL_LABEL: dict[str, str] = {
    "abg_radial": "Right radial ABG",
    "abg_left_radial": "Left radial ABG",
    "abg_femoral": "Femoral ABG",
    "vbg": "Mixed venous (PA) gas",
    "ecmo_circuit_gas": "ECMO pre/post-oxygenator gases",
    "oxygen_transport": "DO2 / VO2 calculation",
    "cbc": "CBC",
    "coags_act": "Coagulation panel",
    "hemolysis_bmp": "Haemolysis and chemistry panel",
    "cardiac_output_study": "PA catheter cardiac output study",
    "oximetry_run": "Oximetry run (shunt run)",
}

# Blood products, per unit: volume (mL) and what it adds.
PRBC_UNIT_ML = 300.0
PRBC_HB_G = 60.0  # ~1 g/dL rise in a 5-6 L blood volume
PLATELET_UNIT_ML = 250.0
PLATELET_UNIT_AMOUNT = 200.0  # k/uL * L: ~+30 k/uL in a 6.5 L circulating volume
FFP_UNIT_ML = 250.0
FFP_FIBRINOGEN_MG_DL = 250.0
CRYO_POOL_ML = 100.0
CRYO_POOL_FIBRINOGEN_MG = 1500.0  # one pooled dose (5 units x ~300 mg)
PRODUCT_ML = {"prbc": PRBC_UNIT_ML, "platelets": PLATELET_UNIT_ML, "ffp": FFP_UNIT_ML, "cryo": CRYO_POOL_ML}

# Kinetics (s)
ANTICOAG_TAU_S = 600.0
PFHB_CLEAR_TAU_S = 1800.0
OXY_THROMBUS_PFHB_GEN = 5.5  # mg/dL per minute at full oxygenator thrombus burden, at the reference operating point
# Shear across a thrombosed blood path rises with both the pressure drop across the clot and the flow being forced
# through it, so the same clot haemolyses harder when the pump is pushed. The reference point is the one the constant
# above was calibrated at (a heavily thrombosed membrane running about 110 mmHg of gradient at 4.8 L/min).
OXY_THROMBUS_REF_DP = 110.0  # mmHg
OXY_THROMBUS_REF_FLOW = 4.8  # L/min
OXY_THROMBUS_SHEAR_MAX = 3.0
LDH_TAU_S = 600.0
BILI_TAU_S = 2400.0
K_TAU_S = 90.0
CREATININE_BASELINE = 1.0  # mg/dL with normal GFR
CREATININE_K = 0.02 / 60.0 / 100.0  # per (mL/min x s): compressed kinetics, anuric rise 0.02 mg/dL/min
CRRT_BATH_K = 4.0
CRRT_K_TAU_S = 480.0
HIT_TAU_S = 600.0
AST_DECAY_TAU_S = 3 * 3600.0


@dataclass
class OxygenTransportState:
    q_native: float
    q_va_ecmo: float
    q_impella: float
    q_lvad: float
    q_total: float
    hgb: float
    sao2: float  # flow-weighted systemic arterial
    pao2: float
    svo2: float
    pvo2: float
    cao2: float
    cvo2: float
    bsa: float
    do2i: float
    vo2i: float
    o2er: float
    do2_vo2_ratio: float

    def as_dict(self) -> dict[str, float]:
        return {k: round(v, 3 if k in ("sao2", "svo2") else 2) for k, v in self.__dict__.items()}


def bsa_mosteller(height_cm: float, weight_kg: float) -> float:
    return math.sqrt(height_cm * weight_kg / 3600.0)


def oxygen_content(hb: float, so2: float, po2: float) -> float:
    return O2_CAPACITY * hb * so2 + O2_SOLUBILITY_CLINICAL * po2


def oxygen_transport(q_total: float, hb: float, sao2: float, pao2: float, svo2: float, pvo2: float, bsa: float) -> dict[str, float]:
    """The bedside equations, for the calculator (manual entry) and the engine alike."""
    cao2 = oxygen_content(hb, sao2, pao2)
    cvo2 = oxygen_content(hb, svo2, pvo2)
    do2i = q_total * cao2 * 10.0 / bsa
    vo2i = q_total * (cao2 - cvo2) * 10.0 / bsa
    o2er = (cao2 - cvo2) / cao2 * 100.0 if cao2 > 0 else 0.0
    return {"cao2": cao2, "cvo2": cvo2, "do2i": do2i, "vo2i": vo2i, "o2er": o2er,
            "do2_vo2_ratio": do2i / vo2i if vo2i > 1e-6 else float("inf")}


@dataclass
class LabReport:
    id: int
    panel: str
    label: str
    ordered_at_s: float
    result_at_s: float
    stat: bool
    values: dict[str, Any] = field(default_factory=dict)

    def resulted(self, now_s: float) -> bool:
        return now_s >= self.result_at_s - 1e-9


class LabEngine:
    """Lab state for one simulated patient. ``update`` is called once per beat by MCSSimulation."""

    def __init__(self, hemoglobin: float = 12.0, platelets: float = 220.0, fibrinogen: float = 300.0) -> None:
        self.weight_kg = 80.0
        self.sex = "M"
        self.height_cm = 175.0
        self._hb0 = hemoglobin
        self._plt0 = platelets
        self._fib0 = fibrinogen
        self._volume_ml: float | None = None  # circulating volume when amounts were last reconciled
        self.hb_g = 0.0
        self.plt_amount = 0.0
        self.fib_mg = 0.0
        self.factor_amount = 0.0  # clotting-factor activity * L (1.0 = normal plasma)
        self.anti_xa = 0.0
        self.bivalirudin = 0.0  # effect-site mg/kg/hr equivalent
        self.pfhb = 3.0
        self.ldh = 200.0
        self.bilirubin = 0.7
        self.creatinine = 1.0
        self.ast = 30.0
        self.alt = 25.0
        self.potassium = 4.0
        self.hit = False
        self._plt_hit_floor: float | None = None
        self.transfused: dict[str, int] = {"prbc": 0, "platelets": 0, "ffp": 0, "cryo": 0}
        self.transport: OxygenTransportState | None = None
        self.reports: list[LabReport] = []
        self._next_id = 1
        self._suction_s = 0.0

    # ------------------------------------------------------------ setup
    def seed_hemolysis(self, pfhb: float | None = None, ldh: float | None = None) -> None:
        """Start a case with haemolysis already under way (markers then follow the live sources)."""
        if pfhb is not None:
            self.pfhb = pfhb
        if ldh is not None:
            self.ldh = ldh

    @staticmethod
    def membrane_pco2(sim: MCSSimulation) -> tuple[float, float]:
        """PCO2 going into and coming out of the ECMO membrane, mmHg."""
        e = sim.ecmo
        assert e is not None
        pre = max(sim.gas.paco2, 5.0) + 6.0
        flow = max(e.flow_lpm, 0.0)
        # Post-membrane PCO2 follows what the membrane actually clears (equivalent ventilation), not the sweep setting.
        post = pre * flow / (flow + e.co2_clearance_lpm()) if flow > 0.05 else pre
        return pre, max(post, 12.0)

    def configure(self, weight_kg: float, sex: str, hemoglobin: float | None = None, platelets: float | None = None) -> None:
        self.weight_kg = weight_kg
        self.sex = sex
        self.height_cm = 175.0 if sex == "M" else 162.0
        if hemoglobin is not None:
            self._hb0 = hemoglobin
            if self._volume_ml is not None:
                self.hb_g = hemoglobin * self._volume_ml / 100.0
        if platelets is not None:
            self._plt0 = platelets
            if self._volume_ml is not None:
                self.plt_amount = platelets * self._volume_ml / 1000.0

    @property
    def bsa(self) -> float:
        return bsa_mosteller(self.height_cm, self.weight_kg)

    def _ensure(self, volume_ml: float) -> None:
        if self._volume_ml is None:
            self._volume_ml = volume_ml
            self.hb_g = self._hb0 * volume_ml / 100.0
            self.plt_amount = self._plt0 * volume_ml / 1000.0
            plasma = volume_ml * (1.0 - self._hb0 * 3.0 / 100.0)
            self.fib_mg = self._fib0 * plasma / 100.0
            self.factor_amount = 1.0 * plasma / 1000.0

    # ------------------------------------------------------------ concentrations
    def _vol(self) -> float:
        return max(self._volume_ml or 5000.0, 500.0)

    @property
    def hemoglobin(self) -> float:
        return self.hb_g / self._vol() * 100.0 if self._volume_ml else self._hb0

    @property
    def platelets(self) -> float:
        return self.plt_amount / self._vol() * 1000.0 if self._volume_ml else self._plt0

    def _plasma(self) -> float:
        """Plasma volume (mL): fibrinogen and clotting factors are measured in plasma."""
        return self._vol() * max(0.3, 1.0 - self.hemoglobin * 3.0 / 100.0)

    @property
    def fibrinogen(self) -> float:
        return self.fib_mg / self._plasma() * 100.0 if self._volume_ml else self._fib0

    @property
    def factor_activity(self) -> float:
        return self.factor_amount / self._plasma() * 1000.0 if self._volume_ml else 1.0

    @property
    def inr(self) -> float:
        return 1.05 * max(self.factor_activity, 0.15) ** -1.4 + 1.6 * self.bivalirudin

    @property
    def aptt(self) -> float:
        return 28.0 * max(self.factor_activity, 0.15) ** -0.8 + 110.0 * self.anti_xa + 300.0 * self.bivalirudin

    @property
    def act(self) -> float:
        act = 110.0 + 220.0 * self.anti_xa + 500.0 * self.bivalirudin + 30.0 * max(0.0, 1.0 - self.factor_activity)
        if self.fibrinogen < 150:
            act += 15.0
        return act

    # ------------------------------------------------------------ volume bookkeeping
    def set_hemoglobin(self, hb: float) -> None:
        """Change red-cell mass at constant volume (scripted occult bleeding replaced by crystalloid, haemolysis)."""
        if self._volume_ml is None:
            self._hb0 = hb
            return
        self.hb_g = hb * self._vol() / 100.0

    def on_volume_change(self, ml: float, composition: str, volume_after_ml: float) -> None:
        """Called after the circulation gained or lost ``ml``.

        composition: ``blood`` (haemorrhage / whole-blood loss: everything leaves in proportion),
        ``free`` (crystalloid, albumin, refill, crystalloid leaving the vessels: no cells or factors),
        or a blood product name (prbc, platelets, ffp, cryo; per ``ml`` of product).
        """
        if self._volume_ml is None:
            return  # amounts are initialised from the first beat's volume
        before = self._volume_ml
        if composition == "blood" and ml < 0:
            frac = min(1.0, -ml / max(before, 1.0))
            self.hb_g *= 1.0 - frac
            self.plt_amount *= 1.0 - frac
            self.fib_mg *= 1.0 - frac
            self.factor_amount *= 1.0 - frac
        elif composition == "returned_blood" and ml > 0:
            frac = ml / max(before, 1.0)  # blood from an extracorporeal circuit, same composition as the patient's
            self.hb_g *= 1.0 + frac
            self.plt_amount *= 1.0 + frac
            self.fib_mg *= 1.0 + frac
            self.factor_amount *= 1.0 + frac
        elif composition == "prbc":
            self.hb_g += PRBC_HB_G * ml / PRBC_UNIT_ML
        elif composition == "platelets":
            self.plt_amount += PLATELET_UNIT_AMOUNT * ml / PLATELET_UNIT_ML
            self.factor_amount += 0.7 * ml / 1000.0
        elif composition == "ffp":
            self.fib_mg += FFP_FIBRINOGEN_MG_DL * ml / 100.0
            self.factor_amount += 1.0 * ml / 1000.0
        elif composition == "cryo":
            self.fib_mg += CRYO_POOL_FIBRINOGEN_MG * ml / CRYO_POOL_ML
        self._volume_ml = volume_after_ml

    # ------------------------------------------------------------ per-beat update
    def update(self, sim: MCSSimulation, elapsed_s: float) -> None:
        h = sim.hemodynamics
        if h is None:
            return
        volume = sim.circ.total_volume
        self._ensure(volume)
        self._volume_ml = volume
        sim.gas.params.hemoglobin = self.hemoglobin
        self.transport = self._transport(sim)
        dt = elapsed_s
        tr = self.transport
        mins = dt / 60.0

        # Anticoagulants
        infusions = sim.drugs.infusions
        from app.engine.pharmacology import Drug

        a = 1.0 - math.exp(-dt / ANTICOAG_TAU_S)
        heparin = infusions[Drug.HEPARIN].rate
        biva = infusions[Drug.BIVALIRUDIN].rate
        self.anti_xa += a * (0.028 * heparin - self.anti_xa)
        self.bivalirudin += a * (biva - self.bivalirudin)

        # Haemolysis sources (pfHb generation, mg/dL per minute)
        gen = 0.0
        if sim.impella is not None:
            if sim.impella.suction:
                self._suction_s += dt
                gen += 12.0
            gen += 0.05 * max(0, sim.impella.p_level - 6)
            gen += 9.0 * sim.impella.thrombus  # shear across a thrombosed rotor
        if sim.ecmo is not None and sim.ecmo.flow_lpm > 0.2 and sim.ecmo.mean_inlet < -80.0:
            gen += 0.15 * (-80.0 - sim.ecmo.mean_inlet)
        if sim.hm3 is not None:
            gen += 6.0 * sim.hm3.thrombus_burden
        if sim.ecmo is not None and sim.ecmo.flow_lpm > 0.2:
            # Shear across a thrombosed oxygenator: the clot burden, the pressure drop across it and the flow forced
            # through it. Pushing pump speed to hold the flow therefore costs red cells as well as gradient.
            shear = ((sim.ecmo.thrombus_pressure_drop / OXY_THROMBUS_REF_DP)
                     * (sim.ecmo.flow_per_oxygenator_lpm / OXY_THROMBUS_REF_FLOW))
            gen += OXY_THROMBUS_PFHB_GEN * sim.ecmo.thrombus_burden * min(OXY_THROMBUS_SHEAR_MAX, shear)
        if sim.impella_rp is not None and sim.impella_rp.suction:
            gen += 8.0
        for vad in (sim.rvad, sim.temp_lvad):
            if vad is not None:
                gen += (6.0 if vad.chatter else 0.0) + 4.0 * vad.thrombus
        lafa = sim.la_fa_vad
        if lafa is not None:  # shear at very high speed through the small cannulae
            gen += 1.5 * max(0.0, (lafa.speed - 7000.0) / 500.0)
        self.pfhb += gen * mins
        self.pfhb += (3.0 - self.pfhb) * (1.0 - math.exp(-dt / PFHB_CLEAR_TAU_S))
        free_hb_excess = max(0.0, self.pfhb - 3.0)

        # End-organ markers (compressed time scale)
        # Creatinine follows filtration (native GFR + CRRT clearance), see app.engine.renal.
        crrt = sim.crrt
        crrt_cl = crrt.clearance_ml_min(self.hemoglobin * 3.0 / 100.0) if crrt is not None and crrt.state != "stopped" else 0.0
        clearance = sim.renal.gfr + crrt_cl
        # Generation (100 at normal GFR, Cr 1.0) minus clearance x concentration; anuria adds ~0.02 mg/dL per minute.
        self.creatinine += CREATININE_K * (100.0 * CREATININE_BASELINE - clearance * self.creatinine) * dt
        self.creatinine = min(12.0, max(0.3, self.creatinine))
        if tr.do2i < DO2I_CRITICAL or h.mean_arterial_pressure < 55 or h.cvp > 18:
            self.ast += 40.0 * mins
            self.alt += 25.0 * mins
        decay = 1.0 - math.exp(-dt / AST_DECAY_TAU_S)
        self.ast += (30.0 - self.ast) * decay
        self.alt += (25.0 - self.alt) * decay
        ldh_target = 200.0 + 15.0 * free_hb_excess + 0.5 * max(0.0, self.ast - 30.0)
        self.ldh += (ldh_target - self.ldh) * (1.0 - math.exp(-dt / LDH_TAU_S))
        bili_target = 0.7 + 0.015 * free_hb_excess
        self.bilirubin += (bili_target - self.bilirubin) * (1.0 - math.exp(-dt / BILI_TAU_S))
        ph, _ = sim.acid_base()
        uo_kg = (sim.renal.urine_ml_h or 80.0) / max(self.weight_kg, 1.0)
        k_target = (4.0 + 0.6 * max(0.0, (7.4 - ph) / 0.1) + 0.012 * free_hb_excess
                    + 0.4 * max(0.0, self.creatinine - 1.2) + 0.05 * self.transfused["prbc"]
                    + 0.9 * max(0.0, 0.5 - uo_kg) / 0.5)
        if crrt_cl > 0.0:  # dialysate / replacement fluid (K 4) pulls K toward the bath
            w = crrt_cl / (crrt_cl + 15.0)
            k_target = k_target * (1.0 - w) + CRRT_BATH_K * w
        k_tau = K_TAU_S if crrt_cl <= 0.0 else CRRT_K_TAU_S  # dialysis lowers total-body K over (compressed) hours
        self.potassium += (k_target - self.potassium) * (1.0 - math.exp(-dt / k_tau))

        # Platelets: slow circuit consumption, faster with haemolysis / pump thrombus; HIT drops them fast.
        consumption_per_h = (0.03 if sim.ecmo is not None else 0.0) + (0.02 if sim.impella is not None else 0.0)
        consumption_per_h += 0.002 * free_hb_excess
        if sim.ecmo is not None:
            consumption_per_h += 0.4 * sim.ecmo.thrombus_burden  # platelets consumed on oxygenator thrombus
        self.plt_amount *= math.exp(-consumption_per_h * dt / 3600.0)
        if self.hit:
            floor = self._plt_hit_floor if self._plt_hit_floor is not None else 0.4 * self.plt_amount
            self._plt_hit_floor = floor
            self.plt_amount += (floor - self.plt_amount) * (1.0 - math.exp(-dt / HIT_TAU_S))
        fib_consumption_per_h = 0.02 if sim.ecmo is not None else 0.0
        self.fib_mg *= math.exp(-fib_consumption_per_h * dt / 3600.0)

    def start_hit(self) -> None:
        self.hit = True
        self._plt_hit_floor = None

    def _transport(self, sim: MCSSimulation) -> OxygenTransportState:
        h = sim.hemodynamics
        assert h is not None
        g = sim.gas
        hb = self.hemoglobin
        q_native = max(0.0, h.native_cardiac_output)
        q_va = 0.0
        if sim.ecmo is not None and sim.ecmo.mode.value == "VA":
            q_va = max(0.0, sim.ecmo.flow_lpm) * (1.0 - sim.ecmo.venous_return_fraction)
        q_imp = max(0.0, sim.impella.status().flow_lpm) if sim.impella is not None else 0.0
        q_lvad = max(0.0, sim.hm3.status().flow_lpm) if sim.hm3 is not None else 0.0
        if sim.temp_lvad is not None:
            q_lvad += max(0.0, sim.temp_lvad.flow_lpm)
        q_total = q_native + q_va + q_imp + q_lvad
        up = g.params.upper_body_flow_fraction
        s_up, s_low = saturation(g.po2_upper), saturation(g.po2_lower)
        sao2 = up * s_up + (1.0 - up) * s_low
        pao2 = up * g.po2_upper + (1.0 - up) * g.po2_lower
        pvo2 = min(g.po2_venous, pao2)  # the lagged venous value can overshoot arterial in a no-flow state
        svo2 = saturation(pvo2)
        o = oxygen_transport(q_total, hb, sao2, pao2, svo2, pvo2, self.bsa)
        return OxygenTransportState(q_native=q_native, q_va_ecmo=q_va, q_impella=q_imp, q_lvad=q_lvad, q_total=q_total,
                                    hgb=hb, sao2=sao2, pao2=pao2, svo2=svo2, pvo2=pvo2, bsa=self.bsa,
                                    cao2=o["cao2"], cvo2=o["cvo2"], do2i=o["do2i"], vo2i=o["vo2i"], o2er=o["o2er"],
                                    do2_vo2_ratio=o["do2_vo2_ratio"])

    # ------------------------------------------------------------ orders
    def order(self, sim: MCSSimulation, panel: str, stat: bool = False) -> LabReport:
        if panel == "ecmo_circuit_gas" and sim.ecmo is None:
            raise ValueError("No ECMO circuit to sample")
        if sim.hemodynamics is None:
            raise ValueError("No completed heartbeat yet; draw again in a moment")
        now = sim.time
        delay = 0.0 if (stat or panel in POINT_OF_CARE) else TURNAROUND_S[panel]
        report = LabReport(id=self._next_id, panel=panel, label=PANEL_LABEL[panel], ordered_at_s=round(now, 1),
                           result_at_s=round(now + delay, 1), stat=stat or panel in POINT_OF_CARE,
                           values=self.sample(sim, panel))
        self._next_id += 1
        self.reports.append(report)
        return report

    def sample(self, sim: MCSSimulation, panel: str) -> dict[str, Any]:
        g = sim.gas
        r1 = lambda x: round(x, 1)  # noqa: E731
        if panel in ("abg_radial", "abg_left_radial", "abg_femoral"):
            site = {"abg_radial": "right_radial", "abg_left_radial": "left_radial", "abg_femoral": "femoral"}[panel]
            gas = sim.blood_gas(site)
            return {**gas.model_dump(exclude={"sim_time_s"}), "hgb": r1(self.hemoglobin), "k": r1(self.potassium)}
        if panel == "vbg":
            ph, hco3 = sim.acid_base()
            pvco2 = max(g.paco2, 5.0) + 6.0
            ph_v = 6.1 + math.log10(hco3 / (0.0307 * pvco2))
            po2_pa = g.po2_pa if sim.has_vsd else g.po2_venous  # a VSD shunt steps the PA sample up
            return {"site": "pulmonary_artery", "ph": round(ph_v, 2), "pco2": round(pvco2), "po2": round(po2_pa),
                    "so2": round(saturation(po2_pa), 3), "hco3": r1(hco3), "lactate": r1(sim.lactate or 1.0),
                    "hgb": r1(self.hemoglobin)}
        if panel == "ecmo_circuit_gas":
            e = sim.ecmo
            assert e is not None
            hb = self.hemoglobin
            pre = g.pre_oxy_po2 if g.pre_oxy_po2 is not None else g.po2_venous
            post = g.post_oxy_po2 if g.post_oxy_po2 is not None else pre
            c_pre = oxygen_content(hb, saturation(pre), pre)
            c_post = oxygen_content(hb, saturation(post), post)
            pvco2, post_pco2 = self.membrane_pco2(sim)
            flow = max(e.flow_lpm, 0.0)
            return {"pre_po2": round(pre), "pre_so2": round(saturation(pre), 3), "pre_pco2": round(pvco2),
                    "post_po2": round(post), "post_so2": round(saturation(post), 3), "post_pco2": round(post_pco2),
                    "o2_transfer_ml_min": round(flow * (c_post - c_pre) * 10.0), "flow_lpm": round(flow, 2),
                    "sweep_lpm": e.sweep_lpm, "fdo2": e.fio2, "delta_p": round(e.transmembrane_pressure),
                    "pre_membrane_pressure": round(e.mean_pre), "post_membrane_pressure": round(e.mean_post),
                    "resistance_mmhg_per_lpm": round(e.transmembrane_pressure / flow, 1) if flow > 0.3 else None}
        if panel == "oxygen_transport":
            tr = self.transport
            if tr is None:
                raise ValueError("No completed heartbeat yet")
            abg = sim.blood_gas("right_radial")
            return {**tr.as_dict(), "abg_radial": abg.model_dump(exclude={"sim_time_s"}),
                    "radial_sao2": abg.sao2, "radial_pao2": abg.pao2, "lactate": r1(sim.lactate or 1.0),
                    "map": r1(sim.hemodynamics.mean_arterial_pressure) if sim.hemodynamics else None}
        if panel == "cardiac_output_study":
            from app.engine.hemodynamic_profile import cardiac_output_study

            return cardiac_output_study(sim, salt=self._next_id)
        if panel == "oximetry_run":
            return oximetry_run(sim)
        if panel == "cbc":
            hb = self.hemoglobin
            return {"hgb": r1(hb), "hct": round(hb * 3.0), "platelets": round(self.platelets)}
        if panel == "coags_act":
            return {"act": round(self.act), "aptt": round(self.aptt), "anti_xa": round(self.anti_xa, 2),
                    "inr": round(self.inr, 2), "fibrinogen": round(self.fibrinogen)}
        if panel == "hemolysis_bmp":
            _, hco3 = sim.acid_base()
            return {"pfhb": r1(self.pfhb), "ldh": round(self.ldh), "bilirubin": r1(self.bilirubin), "creatinine": round(self.creatinine, 2),
                    "ast": round(self.ast), "alt": round(self.alt), "k": r1(self.potassium), "hco3": r1(hco3),
                    "lactate": r1(sim.lactate or 1.0)}
        raise ValueError(f"Unknown panel {panel}")

    def resulted(self, now_s: float) -> list[LabReport]:
        return [r for r in self.reports if r.resulted(now_s)]

    def resulted_count(self, now_s: float) -> int:
        return sum(1 for r in self.reports if r.resulted(now_s))

    def live(self) -> dict[str, float] | None:
        """Ground-truth values for the instructor / debrief (not shown to learners)."""
        tr = self.transport
        if tr is None:
            return None
        return {"do2i": round(tr.do2i), "vo2i": round(tr.vo2i), "o2er": round(tr.o2er, 1), "q_total": round(tr.q_total, 2),
                "hgb": round(self.hemoglobin, 1), "pfhb": round(self.pfhb, 1), "platelets": round(self.platelets),
                "anti_xa": round(self.anti_xa, 2), "act": round(self.act), "potassium": round(self.potassium, 1),
                "creatinine": round(self.creatinine, 2)}


def oximetry_run(sim: MCSSimulation) -> dict[str, Any]:
    """Saturation run through the PA catheter (SVC, IVC, RA, RV, PA) plus systemic arterial and, by wedge /
    pulmonary vein estimate, pulmonary venous saturations. Mixed venous = (3 x SVC + IVC) / 4. Qp/Qs =
    (SaO2 - SvO2) / (SpvO2 - SpaO2): a left-to-right shunt (post-MI VSD) steps the saturation up from the
    RA to the RV / PA, so the PA saturation overstates the true mixed venous saturation."""
    g = sim.gas
    mv = saturation(min(g.po2_venous, g.po2_upper))
    # Superior vena cava drains brain / upper body (higher extraction); IVC carries renal blood (lower extraction).
    svc = max(0.05, mv - 0.02)
    ivc = min(0.99, mv + 0.06)
    ra = mv
    pa = saturation(g.po2_pa) if sim.has_vsd else (saturation(g.po2_pa) if sim.ecmo is not None and sim.ecmo.mode.value == "VV" else mv)
    rv = pa
    up = g.params.upper_body_flow_fraction
    art = up * saturation(g.po2_upper) + (1.0 - up) * saturation(g.po2_lower)
    pv = saturation(g.po2_pv)
    mixed = (3.0 * svc + ivc) / 4.0
    denom = pv - pa
    qp_qs = (art - mixed) / denom if denom > 0.01 else None
    pct = lambda x: round(100.0 * x)  # noqa: E731
    return {
        "svc": pct(svc), "ivc": pct(ivc), "ra": pct(ra), "rv": pct(rv), "pa": pct(pa),
        "arterial_right_radial": pct(saturation(g.po2_upper)), "arterial_femoral": pct(saturation(g.po2_lower)),
        "pulmonary_venous": pct(pv), "mixed_venous_estimate": pct(mixed),
        "step_up_ra_to_pa": pct(pa - ra),
        "qp_qs": None if qp_qs is None else round(qp_qs, 2),
        "hgb": round(sim.labs.hemoglobin, 1),
    }

