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
from dataclasses import dataclass, field
from enum import StrEnum

from app.models.telemetry import Alarm, AlarmPriority, ECMOCircuitMap, ECMOStatus

ML_S_PER_LPM = 1000.0 / 60.0


class ECMOMode(StrEnum):
    VA = "VA"
    VV = "VV"


@dataclass
class ECMOCircuitParams:
    # Calibrated so a clinical operating point reads like a bedside console: about 4.5 L/min at 3800 rpm through a
    # 25 Fr drainage and a 17 Fr femoral arterial return gives a drainage pressure near -50 mmHg, a post-oxygenator
    # (arterial line) pressure in the 230-260 range and a clean transmembrane gradient around 20 mmHg.
    head_coeff: float = 2.30e-5  # mmHg / rpm^2
    pump_slope: float = 0.30  # mmHg per mL/s
    r_drain: float = 0.30  # linear drainage cannula resistance, mmHg*s/mL
    k_drain: float = 0.006  # quadratic drainage cannula loss, mmHg*s^2/mL^2
    # Return cannulae are the circuit's biggest loss: a 17 Fr arterial cannula drops 150 mmHg or so at 4.5 L/min.
    r_return: float = 0.80
    k_return: float = 0.018
    r_membrane: float = 0.25
    collapse_pressure: float = -1.0  # drainage compartment pressure at which the vein collapses, mmHg
    collapse_width: float = 3.0


# ------------------------------------------------------------------ cannulae
# Cannula resistance scales with (reference size / size)^4 (Poiseuille for the linear term, 1/area^2 for
# the inertial term). The reference sizes reproduce the original circuit calibration, so the default
# cannula set leaves every existing scenario unchanged.
REF_DRAIN_FR = 25.0
REF_RETURN_FR = {"VA": 17.0, "VV": 21.0}
CANNULA_DP_MAX = 140.0  # mmHg drop across the drainage cannula at which the vessel chatters onto it (flow ceiling)
CHATTER_PVEN = -85.0  # mmHg: line chatter shown on the drainage line
CAVITATION_PVEN = -150.0  # mmHg: cavitation risk at the pump inlet
# VV tip-to-tip separation (cm): >= SEP_OK gives the baseline positional recirculation, SEP_MIN the worst.
SEP_OK_CM = 10.0
SEP_MIN_CM = 2.0
RECIRC_FLOW_GAIN = 0.16  # extra recirculation per L/min above the knee, at fully close tips
RECIRC_FLOW_KNEE_LPM = 3.5
VA_DRAIN_SHALLOW_CM = -4.0  # drainage tip pulled back this far into the infrahepatic IVC: wall suction
EXCHANGE_DURATION_S = 45.0
SUCTION_ENTRAPMENT_GAIN = 0.4  # per 100 mmHg of inlet pressure beyond the onset
SUCTION_ENTRAPMENT_ONSET = 140.0  # mmHg below zero
VEIN_TAU_S = 1.5  # time constant of drainage-vein collapse / reopening
THROMBUS_R_GAIN = 10.0  # blood-path thrombus: resistance x (1 + 10 * burden)
THROMBUS_GAS_LOSS = 0.50  # share of diffusing capacity lost at full thrombus burden (fibres beyond the clot still work)
CO2_FAILURE_O2_LOSS = 0.12  # O2 diffusing capacity lost at full gas-side CO2 failure
PARALLEL_SPLICE_S = 30.0  # off pump while a second oxygenator is spliced in parallel (clamp, cut, connect, de-air)
DEFAULT_RATED_FLOW_LPM = 7.0
# Rated flow (ISO 7199-style reference blood flow): the flow at which a clean oxygenator, FDO2 1.0, raises
# blood of Hb 12 g/dL from 65% to 95% saturation. Above it, blood leaves the fibre bundle before it has
# equilibrated (transit time), so post-oxygenator saturation and PO2 fall.
RATED_HB = 12.0
RATED_SAT_IN = 0.65
RATED_SAT_OUT = 0.95
GAS_PO2_PER_FDO2 = 450.0  # effective gas-side PO2 at the fibre wall, mmHg per unit FDO2
_EXCHANGER_STEPS = 40

CONFIGURATIONS = ("VA_Femoral", "VA_Central", "V_AV_Hybrid", "VV_Fem_Jugular", "VV_Fem_Fem", "VV_Dual_Lumen")
# A dual-lumen VV cannula is sized by its outer diameter; each lumen behaves like a smaller single cannula.
DUAL_LUMEN_DRAIN_FRACTION = 0.82
DUAL_LUMEN_RETURN_FRACTION = 0.70
FEM_FEM_RECIRC_EXTRA = 0.05  # femoro-femoral VV: both cannulae in the IVC, more streaming back to the drainage holes


@dataclass
class Cannula:
    site: str
    size_fr: float
    tip: str
    depth_offset_cm: float = 0.0  # from the intended tip position; + = advanced, - = pulled back


@dataclass
class DistalPerfusionCannula:
    present: bool = True
    size_fr: float = 7.0
    patent: bool = True


@dataclass
class CannulaSet:
    configuration: str
    drainage: Cannula
    ret: Cannula
    dpc: DistalPerfusionCannula | None = None
    tip_separation_cm: float = 12.0  # VV only: distance between drainage and return tips
    drainage2: Cannula | None = None  # optional second drainage cannula joined to the venous line with a Y

    @property
    def drain_sizes_eff(self) -> list[float]:
        """Effective single-lumen size of each drainage path (dual-lumen: the drainage lumen)."""
        main = self.drainage.size_fr * (DUAL_LUMEN_DRAIN_FRACTION if self.configuration == "VV_Dual_Lumen" else 1.0)
        return [main] + ([self.drainage2.size_fr] if self.drainage2 is not None else [])

    @property
    def return_size_eff(self) -> float:
        if self.configuration == "VV_Dual_Lumen":
            return self.drainage.size_fr * DUAL_LUMEN_RETURN_FRACTION
        return self.ret.size_fr

    @property
    def femoral_drain_share(self) -> float:
        """Share of drainage conductance through femoral (abdominal IVC) cannulae."""
        sizes = [(self.drainage, self.drain_sizes_eff[0])] + ([(self.drainage2, self.drainage2.size_fr)] if self.drainage2 else [])
        total = sum(fr**4 for _, fr in sizes)
        fem = sum(fr**4 for c, fr in sizes if "femoral" in c.site.lower() and self.configuration != "VV_Dual_Lumen")
        return fem / total if total else 0.0

    @staticmethod
    def default(mode: str, return_site: str = "femoral") -> "CannulaSet":
        if mode == "VV":
            return CannulaSet(
                configuration="VV_Fem_Jugular",
                drainage=Cannula("Right Femoral Vein", 25.0, "Intrahepatic IVC"),
                ret=Cannula("Right Internal Jugular Vein", 21.0, "SVC/RA Junction"),
                dpc=None,
            )
        if return_site == "femoral":
            return CannulaSet(
                configuration="VA_Femoral",
                drainage=Cannula("Right Femoral Vein", 25.0, "IVC/RA Junction"),
                ret=Cannula("Left Femoral Artery", 17.0, "Distal Abdominal Aorta"),
                dpc=DistalPerfusionCannula(True, 7.0, True),
            )
        site = "Right Axillary Artery (graft)" if return_site == "axillary" else "Ascending Aorta"
        tip = "Right Subclavian / Innominate" if return_site == "axillary" else "Ascending Aorta"
        return CannulaSet(
            configuration="VA_Central",
            drainage=Cannula("Right Femoral Vein" if return_site == "axillary" else "Right Atrium", 25.0, "IVC/RA Junction" if return_site == "axillary" else "Right Atrium"),
            ret=Cannula(site, 17.0, tip),
            dpc=None,
        )


@dataclass
class CannulaProcedure:
    """A bedside cannula change. ``prep_remaining_s``: the new cannula is being placed with the pump still running
    (a new site under ultrasound / fluoroscopy); then ``off_pump_s`` with the lines clamped while the circuit is
    switched over and de-aired (or, for an exchange at the same site over a wire, the whole procedure)."""

    kind: str  # exchange_drainage | exchange_return | dual_lumen | add_drainage | remove_drainage | insert_dpc | remove_dpc
    label: str
    new_set: CannulaSet
    prep_remaining_s: float
    off_pump_s: float
    blood_loss_ml: float = 0.0
    return_site: str | None = None


@dataclass
class Membrane:
    """One membrane lung. Three independent kinds of dysfunction:

    ``clot`` 0-1: fibrin across the fibre bundle. Raises resistance *and* blocks fibres, so gas exchange falls with
    the gradient (the classic failing membrane: high delta-P, low post-oxygenator PO2).
    ``thrombus`` 0-1: thrombus in the blood path (inlet manifold, blood channels). Mostly hydraulic: resistance and
    delta-P climb, shear haemolyses red cells and consumes platelets, but the fibres that still carry blood keep
    working, so post-oxygenator PO2 falls only slowly (gas-exchange reserve).
    ``co2_failure`` 0-1: gas-side dysfunction (plasma leakage / wetted fibres, condensate in the gas path) that blocks
    CO2 removal while O2 transfer, limited on the blood side, is barely touched. Delta-P stays normal.
    """

    rated_flow_lpm: float = DEFAULT_RATED_FLOW_LPM
    clot: float = 0.0
    thrombus: float = 0.0
    co2_failure: float = 0.0

    def clean(self) -> None:
        self.clot = self.thrombus = self.co2_failure = 0.0


def _sat_and_slope(po2: float) -> tuple[float, float]:
    """Severinghaus saturation and dS/dPO2."""
    p = max(po2, 0.1)
    u = p**3 + 150.0 * p
    s = u / (u + 23400.0)
    return s, 23400.0 * (3.0 * p * p + 150.0) / (u + 23400.0) ** 2


def exchanger_outlet_po2(po2_in: float, hb: float, flow_lpm: float, conductance: float, gas_po2: float) -> float:
    """Outlet PO2 of blood flowing along the fibre bundle.

    dC/dx = (D / Q) * (P_gas - P(C)): diffusion into a blood film along the fibres, where C is O2
    content (Hb-bound + dissolved). Integrated in PO2 with implicit Euler (stiff on the flat part of the
    dissociation curve). ``conductance`` D is in (mL O2/dL) * (L/min) / mmHg; transit time is 1/Q.
    """
    if flow_lpm <= 1e-6 or conductance <= 0.0 or gas_po2 <= po2_in:
        return po2_in
    a = conductance / flow_lpm / _EXCHANGER_STEPS
    p = po2_in
    for _ in range(_EXCHANGER_STEPS):
        _, ds = _sat_and_slope(p)
        g = 1.34 * hb * ds + 0.003  # dC/dP, mL/dL per mmHg
        k = a / g
        p = (p + k * gas_po2) / (1.0 + k)
    return p


def _calibrate_conductance() -> float:
    """Conductance per L/min of rated flow that gives 65% -> 95% at rated flow (Hb 12, FDO2 1.0)."""
    def sat_in_to_po2(sat: float) -> float:
        lo, hi = 1.0, 200.0
        for _ in range(50):
            mid = 0.5 * (lo + hi)
            if _sat_and_slope(mid)[0] < sat:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)

    p_in = sat_in_to_po2(RATED_SAT_IN)
    lo, hi = 1e-4, 10.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        out = exchanger_outlet_po2(p_in, RATED_HB, 1.0, mid, GAS_PO2_PER_FDO2)
        if _sat_and_slope(out)[0] < RATED_SAT_OUT:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


CONDUCTANCE_PER_RATED_LPM = _calibrate_conductance()


# Aortic watershed (femoral VA): cumulative share of systemic flow taken off by each branch, and the
# branch's position along the aorta (0 = root, 1 = bifurcation).
AORTIC_BRANCHES: tuple[tuple[str, float, float], ...] = (
    ("Coronary arteries", 0.05, 0.06),
    ("Innominate (right arm, right brain)", 0.17, 0.18),
    ("Left carotid", 0.24, 0.26),
    ("Left subclavian (left arm)", 0.31, 0.34),
    ("Visceral arteries", 0.55, 0.55),
    ("Renal arteries", 0.80, 0.80),
    ("Legs", 1.0, 1.0),
)


def aortic_watershed(native_fraction: float) -> tuple[float, str, list[str]]:
    """Mixing-zone position for femoral VA-ECMO from the native share of systemic flow."""
    f = min(1.0, max(0.0, native_fraction))
    prev_cum, prev_pos = 0.0, 0.0
    pos = 1.0
    for _, cum, p in AORTIC_BRANCHES:
        if f <= cum:
            pos = prev_pos + (p - prev_pos) * ((f - prev_cum) / max(cum - prev_cum, 1e-9))
            break
        prev_cum, prev_pos = cum, p
    perfused = [name for name, cum, _ in AORTIC_BRANCHES if cum <= f + 1e-9]
    if pos < 0.04:
        label = "Aortic root (circuit blood reaches the coronaries)"
    elif pos < 0.18:
        label = "Ascending aorta"
    elif pos < 0.34:
        label = "Aortic arch"
    elif pos < 0.55:
        label = "Descending thoracic aorta"
    else:
        label = "Abdominal aorta"
    return pos, label, perfused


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
        self.membranes: list[Membrane] = [Membrane()]  # one, or two in parallel
        self.cannula_malposition = False  # VV: drainage and return cannula tips too close
        # VA arterial return: "femoral" (retrograde, Harlequin possible) or an upper-body return
        # ("axillary" / "central") whose oxygenated blood reaches the arch vessels first.
        self._return_site = "femoral"
        self.cannulae = CannulaSet.default(mode.value)
        self.air_in_circuit = False
        self.exchange_remaining_s = 0.0
        self._exchange_kind = "exchange"  # or "splice" (second oxygenator being added) or "cannula"
        self.cannula_procedure: "CannulaProcedure | None" = None  # bedside cannula change being carried out
        self.sweep_delivery_loss = 0.0  # 0-1: share of set sweep lost before the fibres (kinked line, condensate)
        self._vein_open = 1.0  # low-pass drainage fraction (vein wall dynamics)
        self.extrinsic_compression = 0.0  # mmHg added to the drainage vein's collapse pressure (raised abdominal pressure)
        self.capped = False  # flow held at the drainage cannula ceiling this step
        self.mean_capped = 0.0
        self.limb_nirs: float | None = None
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
        self._capped_t = 0.0
        self._min_drain = 1.0

    # ------------------------------------------------------------ cannulae
    @property
    def return_site(self) -> str:
        return self._return_site

    @return_site.setter
    def return_site(self, site: str) -> None:
        self._return_site = site
        if self.mode is ECMOMode.VA:
            self.cannulae = CannulaSet.default("VA", site)

    @property
    def base_recirculation(self) -> float:
        """VV positional recirculation from the tip-to-tip separation (0.05 well apart, 0.35 tips together)."""
        sep = self.cannulae.tip_separation_cm
        frac = min(1.0, max(0.0, (SEP_OK_CM - sep) / (SEP_OK_CM - SEP_MIN_CM)))
        extra = FEM_FEM_RECIRC_EXTRA if self.cannulae.configuration == "VV_Fem_Fem" else 0.0
        if self.cannulae.configuration == "VV_Dual_Lumen":
            extra = 0.0 if abs(self.cannulae.drainage.depth_offset_cm) < 2.0 else 0.08 * abs(self.cannulae.drainage.depth_offset_cm) / 2.0
            frac = 0.0
        return min(0.35, 0.05 + 0.30 * frac + extra)

    @base_recirculation.setter
    def base_recirculation(self, value: float) -> None:
        frac = min(1.0, max(0.0, (value - 0.05) / 0.30))
        self.cannulae.tip_separation_cm = SEP_OK_CM - frac * (SEP_OK_CM - SEP_MIN_CM)
        if frac > 0 and self.cannulae.tip_separation_cm < SEP_OK_CM:
            self.cannulae.tip_separation_cm = round(self.cannulae.tip_separation_cm, 2)

    def _drain_scale(self) -> float:
        # Drainage cannulae in parallel: conductances (size^4) add.
        return REF_DRAIN_FR**4 / sum(fr**4 for fr in self.cannulae.drain_sizes_eff)

    def _return_scale(self) -> float:
        return (REF_RETURN_FR[self.mode.value] / self.cannulae.return_size_eff) ** 4

    @property
    def r_drain(self) -> float:
        return self.params.r_drain * self._drain_scale()

    @property
    def k_drain(self) -> float:
        return self.params.k_drain * self._drain_scale()

    @property
    def r_return(self) -> float:
        return self.params.r_return * self._return_scale()

    @property
    def k_return(self) -> float:
        return self.params.k_return * self._return_scale()

    @property
    def collapse_pressure(self) -> float:
        """A drainage tip pulled back into the infrahepatic IVC sucks onto the wall earlier."""
        c = self.cannulae
        shallow = max(0.0, -c.drainage.depth_offset_cm + VA_DRAIN_SHALLOW_CM) if self.mode is ECMOMode.VA else 0.0
        if c.drainage2 is not None:
            # A second drainage site keeps pulling when the first sucks onto the wall.
            shallow *= c.femoral_drain_share
        return self.params.collapse_pressure + 2.0 * shallow + self.extrinsic_compression

    def max_drainage_flow_lpm(self) -> float:
        """Flow at which the drop across the drainage cannula reaches CANNULA_DP_MAX (the chatter ceiling)."""
        r, k = self.r_drain, self.k_drain
        q = (-r + math.sqrt(r * r + 4.0 * k * CANNULA_DP_MAX)) / (2.0 * k)
        return q / ML_S_PER_LPM

    def adjust_cannula(self, cannula: str, action: str) -> str:
        """Bedside cannula manipulation (under echo / fluoro). Returns what changed, for the read-back."""
        c = self.cannulae
        if cannula == "dpc" or action == "flush_dpc":
            if c.dpc is None or not c.dpc.present:
                raise ValueError("There is no distal perfusion cannula on this circuit")
            was = c.dpc.patent
            c.dpc.patent = True
            return "DPC flushed, now patent" if not was else "DPC flushed, it was already patent"
        step = 2.0 if action == "advance_2cm" else -2.0
        target = c.drainage if cannula == "venous" else c.ret
        target.depth_offset_cm += step
        if self.mode is ECMOMode.VV and c.configuration != "VV_Dual_Lumen":
            # Femoral drainage advancing or jugular return advancing both bring the tips together.
            c.tip_separation_cm = max(0.0, c.tip_separation_cm - step)
            self.cannula_malposition = c.tip_separation_cm < SEP_OK_CM - 1e-6
            return f"tip-to-tip separation now {c.tip_separation_cm:.0f} cm"
        return f"{'drainage' if cannula == 'venous' else 'return'} tip {target.depth_offset_cm:+.0f} cm from the intended position"

    # ------------------------------------------------------------ membranes
    @property
    def membrane_clot(self) -> float:
        """Clot burden of the original (first) oxygenator."""
        return self.membranes[0].clot

    @membrane_clot.setter
    def membrane_clot(self, value: float) -> None:
        self.membranes[0].clot = value

    @property
    def rated_flow_lpm(self) -> float:
        """Rated flow of one oxygenator (the original)."""
        return self.membranes[0].rated_flow_lpm

    @rated_flow_lpm.setter
    def rated_flow_lpm(self, value: float) -> None:
        for m in self.membranes:
            m.rated_flow_lpm = value

    @property
    def oxygenator_count(self) -> int:
        return len(self.membranes)

    def add_parallel_oxygenator(self) -> None:
        if len(self.membranes) >= 2:
            raise ValueError("A second oxygenator is already running in parallel")
        self.membranes.append(Membrane(rated_flow_lpm=self.membranes[0].rated_flow_lpm))
        self.exchange_remaining_s = PARALLEL_SPLICE_S
        self._exchange_kind = "splice"

    def remove_parallel_oxygenator(self) -> None:
        if len(self.membranes) < 2:
            raise ValueError("Only one oxygenator in the circuit")
        # Keep the cleaner membrane.
        self.membranes = [min(self.membranes, key=lambda m: m.clot + m.thrombus + m.co2_failure)]

    def exchange_oxygenator(self) -> None:
        self.exchange_remaining_s = EXCHANGE_DURATION_S
        self._exchange_kind = "exchange"

    def finish_exchange(self) -> None:
        """Called when the off-pump period ends: an exchange replaces every membrane with a clean one; a cannula
        procedure puts the new cannula set in place."""
        if self._exchange_kind == "cannula" and self.cannula_procedure is not None:
            self.apply_cannula_procedure()
            return
        if self._exchange_kind == "exchange":
            for m in self.membranes:
                m.clean()

    def apply_cannula_procedure(self) -> None:
        proc = self.cannula_procedure
        assert proc is not None
        self.cannulae = proc.new_set
        if proc.return_site is not None:
            self._return_site = proc.return_site
        self.cannula_malposition = self.mode is ECMOMode.VV and self.cannulae.configuration != "VV_Dual_Lumen" and self.cannulae.tip_separation_cm < SEP_OK_CM - 1e-6
        self._vein_open = 1.0
        self.cannula_procedure = None

    def _membrane_r(self, m: Membrane) -> float:
        return self.params.r_membrane * (1.0 + 8.0 * m.clot + THROMBUS_R_GAIN * m.thrombus)

    @property
    def oxygenator_thrombus(self) -> float:
        """Blood-path thrombus burden of the original (first) oxygenator."""
        return self.membranes[0].thrombus

    @oxygenator_thrombus.setter
    def oxygenator_thrombus(self, value: float) -> None:
        self.membranes[0].thrombus = value

    @property
    def co2_failure(self) -> float:
        return self.membranes[0].co2_failure

    @co2_failure.setter
    def co2_failure(self, value: float) -> None:
        self.membranes[0].co2_failure = value

    @property
    def thrombus_burden(self) -> float:
        """Flow-weighted blood-path thrombus (drives haemolysis and platelet consumption)."""
        return sum(sh * m.thrombus for sh, m in zip(self.membrane_flow_shares(), self.membranes))

    @property
    def delivered_sweep_lpm(self) -> float:
        """Sweep gas actually reaching the fibres (set sweep minus a kinked / disconnected / water-logged gas line)."""
        return self.sweep_lpm * (1.0 - self.sweep_delivery_loss)

    def check_gas_supply(self) -> str:
        """Perfusionist traces the gas path: wall outlet, blender, flowmeter, gas line, oxygenator inlet and exhaust.

        Fixes a correctable gas-side problem (reconnects / unkinks the line, blows condensate out of the fibres with a
        brief high-flow flush) and reports what was found. A membrane that is itself failing is not fixed by this.
        """
        found = self.sweep_delivery_loss
        self.sweep_delivery_loss = 0.0
        if found > 0.05:
            return (f"Gas path problem found and fixed: only about {100 * (1 - found):.0f}% of the set sweep was reaching the "
                    "oxygenator (kinked line and water in the exhaust port). Line straightened, condensate flushed; full sweep now delivered.")
        if self.co2_failure > 0.2:
            return (f"Gas supply checked end to end: wall O2 and air connected, blender at FDO2 {self.fio2:.2f}, flowmeter reads "
                    f"{self.sweep_lpm:g} L/min, line not kinked, gas reaches the oxygenator inlet, exhaust port open, condensate flush "
                    "done with no change. No correctable gas-side problem: the membrane itself is not clearing CO2.")
        return (f"Gas supply checked: wall gas connected, blender FDO2 {self.fio2:.2f}, flowmeter {self.sweep_lpm:g} L/min, line intact, "
                "exhaust port open. Nothing to correct.")

    def membrane_flow_shares(self) -> list[float]:
        """Share of pump flow through each membrane (parallel limbs split by resistance)."""
        g = [1.0 / self._membrane_r(m) for m in self.membranes]
        tot = sum(g)
        return [x / tot for x in g]

    @property
    def flow_per_oxygenator_lpm(self) -> float:
        """Flow through the busiest oxygenator."""
        return max(0.0, self.flow_lpm) * max(self.membrane_flow_shares())

    # ------------------------------------------------------------ hydraulics
    @property
    def membrane_resistance(self) -> float:
        return 1.0 / sum(1.0 / self._membrane_r(m) for m in self.membranes)

    def compute_flow(self, p_drain_site: float, p_return_site: float, dt: float | None = None) -> float:
        """Instantaneous pump flow (mL/s) for the given drainage and return site pressures."""
        p = self.params
        r_drain, k_drain, r_ret, k_ret = self.r_drain, self.k_drain, self.r_return, self.k_return
        r_lin = r_drain + r_ret + self.membrane_resistance + p.pump_slope
        k_quad = k_drain + k_ret
        if self.clamped or self.rpm <= 0.0 or self.air_in_circuit or self.exchange_remaining_s > 0.0:
            q = 0.0
        else:
            drive = p.head_coeff * self.rpm**2 - (p_return_site - p_drain_site)
            if drive >= 0.0:
                q = (-r_lin + math.sqrt(r_lin * r_lin + 4.0 * k_quad * drive)) / (2.0 * k_quad)
            else:
                q = drive / r_lin  # retrograde flow through a slow pump
        # Venous collapse limits drainage as the drainage site empties.
        x = (p_drain_site - self.collapse_pressure) / p.collapse_width
        fraction = 1.0 if x >= 1.0 else (0.0 if x <= 0.0 else x * x * (3.0 - 2.0 * x))
        share = self.cannulae.femoral_drain_share
        if self.cannulae.drainage2 is not None and share < 1.0 and self.extrinsic_compression > 0.0:
            # A jugular (SVC) drainage cannula is outside the abdomen: only the femoral share sees the squeezed IVC.
            x2 = (p_drain_site - (self.collapse_pressure - self.extrinsic_compression)) / p.collapse_width
            open2 = 1.0 if x2 >= 1.0 else (0.0 if x2 <= 0.0 else x2 * x2 * (3.0 - 2.0 * x2))
            fraction = share * fraction + (1.0 - share) * open2
        if dt is not None:
            # The vein wall does not snap shut and open within a heartbeat: it collapses and refills over about a second,
            # which keeps a suction-limited circuit at a chattering, partly collapsed operating point instead of
            # flipping between fully open and shut.
            # Entrapment: the harder the pump pulls on an already collapsing vein (inlet pressure far beyond the chatter
            # threshold), the more the wall is sucked onto the cannula holes, so extra RPM buys little or no flow.
            if fraction < 1.0 or self.capped:
                fraction /= 1.0 + SUCTION_ENTRAPMENT_GAIN * max(0.0, -self.inlet_pressure - SUCTION_ENTRAPMENT_ONSET) / 100.0
            self._vein_open += (fraction - self._vein_open) * min(1.0, dt / VEIN_TAU_S)
            fraction = self._vein_open
        if q > 0.0:
            q *= fraction
        # Drainage cannula ceiling: demanding more than the cannula can carry sucks the vessel onto it.
        self.capped = False
        if q > 0.0 and r_drain * q + k_drain * q * q > CANNULA_DP_MAX:
            q = (-r_drain + math.sqrt(r_drain * r_drain + 4.0 * k_drain * CANNULA_DP_MAX)) / (2.0 * k_drain)
            self.capped = True
        self.drainage_fraction = fraction
        self.flow = q
        self.post_membrane = p_return_site + r_ret * q + k_ret * q * abs(q)
        self.pre_membrane = self.post_membrane + self.membrane_resistance * q
        self.inlet_pressure = p_drain_site - r_drain * q - k_drain * q * abs(q)
        if q > 0.0 and (fraction < 1.0 or self.capped):
            # Drainage-limited: the vein (or the cannula's ceiling) caps the flow, so the pump's pressure rise is no longer
            # spent on moving blood and the inlet is pulled down to (pre-membrane pressure - pump head at this flow). More
            # RPM then makes the drainage pressure more negative without adding flow (suction, chatter).
            # A vein that is only starting to collapse still passes part of the pump's pull on to the blood, so the shift
            # toward the pump-limited inlet pressure grows with the degree of collapse (full by half collapsed).
            pump_inlet = self.pre_membrane - (p.head_coeff * self.rpm**2 - p.pump_slope * q)
            w = 1.0 if self.capped else min(1.0, (1.0 - fraction) / 0.5)
            self.inlet_pressure += w * min(0.0, pump_inlet - self.inlet_pressure)
        return q

    def add_side_inflow(self, p_side: float, conductance: float, p_return_site: float) -> tuple[float, float]:
        """Join a second inflow (surgical vent) to the venous line at the pump inlet, after compute_flow.

        Linearised around the venous-only operating point: the vent raises the inlet pressure by dP, which
        trims venous drainage (slope of the drainage cannula loss) and loads the pump / return side (slope of
        its losses). A drainage-limited circuit (collapsing vein or cannula ceiling) keeps most of its venous flow,
        so the vent adds to total flow; a pump-limited one gives part of its venous drainage to the vent.
        Returns (venous flow, side flow) in mL/s and updates the pump flow and line pressures.
        """
        q0 = self.flow
        if conductance <= 0.0 or q0 <= 0.0:
            return q0, 0.0
        drive = p_side - self.inlet_pressure
        if drive <= 0.0:
            return q0, 0.0
        s_pump = self.r_return + 2.0 * self.k_return * q0 + self.membrane_resistance + self.params.pump_slope
        # Collapsing vein: venous drainage is only weakly sensitive to the inlet pressure; at the cannula
        # ceiling it is flow-limited regardless.
        s_drain = (self.r_drain + 2.0 * self.k_drain * q0) / max(self.drainage_fraction, 0.05)
        if self.capped:
            s_drain *= 4.0
        dp = s_pump * conductance * drive / (1.0 + s_pump * conductance + s_pump / s_drain)
        q_side = conductance * (drive - dp)
        q_ven = max(0.0, q0 - dp / s_drain)
        q = q_ven + q_side
        self.flow = q
        self.inlet_pressure += dp
        self.post_membrane = p_return_site + self.r_return * q + self.k_return * q * abs(q)
        self.pre_membrane = self.post_membrane + self.membrane_resistance * q
        return q_ven, q_side

    def accumulate(self, dt: float) -> None:
        a = self._acc
        a[0] += dt
        a[1] += dt * self.flow
        a[2] += dt * self.inlet_pressure
        a[3] += dt * self.pre_membrane
        a[4] += dt * self.post_membrane
        self._capped_t += dt if self.capped else 0.0
        self._min_drain = min(self._min_drain, self.drainage_fraction)

    def end_beat(self, native_cardiac_output_lpm: float) -> None:
        a = self._acc
        if a[0] > 0.0:
            self.mean_flow = a[1] / a[0]
            self.mean_inlet = a[2] / a[0]
            self.mean_pre = a[3] / a[0]
            self.mean_post = a[4] / a[0]
        self.min_drainage_fraction = self._min_drain
        self.mean_capped = self._capped_t / a[0] if a[0] > 0.0 else 0.0
        self._acc = [0.0, 0.0, 0.0, 0.0, 0.0]
        self._capped_t = 0.0
        self._min_drain = 1.0
        self.recirculation = self.recirculation_fraction(native_cardiac_output_lpm)

    # ------------------------------------------------------------ gas exchange
    @property
    def flow_lpm(self) -> float:
        return self.mean_flow / ML_S_PER_LPM

    @property
    def transmembrane_pressure(self) -> float:
        return self.mean_pre - self.mean_post

    def _fibre_tmp(self) -> float:
        """Part of the gradient that comes from fibrin across the fibres (blood-path thrombus raises delta-P too, but
        the fibres downstream of it keep exchanging gas)."""
        tmp = self.transmembrane_pressure
        r_tot = sum(1.0 + 8.0 * m.clot + THROMBUS_R_GAIN * m.thrombus for m in self.membranes)
        r_fibre = sum(1.0 + 8.0 * m.clot for m in self.membranes)
        return tmp * r_fibre / r_tot

    @property
    def thrombus_pressure_drop(self) -> float:
        """Part of the transmembrane gradient produced by blood-path thrombus (mmHg).

        Blood is forced through the channels the clot has narrowed, so this drop - together with the flow carried
        through them - is what shears red cells; the fibrin part of the gradient blocks fibres instead.
        """
        return max(0.0, self.transmembrane_pressure - self._fibre_tmp())

    def _tmp_factor(self) -> float:
        """O2 transfer falls once the fibre gradient exceeds 50 mmHg (fibres blocked by clot)."""
        excess = max(0.0, self._fibre_tmp() - 50.0)
        return max(0.25, 1.0 - excess / 110.0)

    def _co2_tmp_factor(self) -> float:
        """CO2 removal falls more steeply with a high fibre gradient (blocked fibres and wetted gas paths)."""
        excess = max(0.0, self._fibre_tmp() - 50.0)
        return max(0.2, 1.0 - excess / 90.0)

    def _sweep_factor(self) -> float:
        return 1.0 - math.exp(-self.delivered_sweep_lpm / 0.4)

    def _membrane_factor(self, m: Membrane) -> float:
        """Share of a clean membrane's diffusing capacity still working (sweep, gradient, fibrin, thrombus, wet fibres)."""
        return (self._sweep_factor() * self._tmp_factor() * (1.0 - 0.35 * min(1.0, m.clot))
                * (1.0 - THROMBUS_GAS_LOSS * min(1.0, m.thrombus)) * (1.0 - CO2_FAILURE_O2_LOSS * min(1.0, m.co2_failure)))

    @property
    def oxygenator_efficiency(self) -> float:
        """Fraction of a clean membrane's gas-transfer capacity (flow-weighted over the oxygenators)."""
        return sum(sh * self._membrane_factor(m) for sh, m in zip(self.membrane_flow_shares(), self.membranes))

    def post_oxygenator_po2(self, po2_in: float, hb: float = 12.0) -> float:
        """Post-oxygenator PO2 for drained blood at ``po2_in``: a diffusion exchanger per membrane.

        Below rated flow blood reaches ~100% saturation and the gas-side PO2; above it (or with a clotted
        membrane) it leaves under-saturated. Parallel membranes each see their share of flow; their outlets
        mix by O2 content.
        """
        from app.engine.oxygenation import content, po2_from_content

        q = max(0.0, self.flow_lpm)
        gas = self.fio2 * GAS_PO2_PER_FDO2
        if q <= 1e-3:
            return po2_in
        key = (round(po2_in, 2), round(hb, 2), round(q, 3), round(gas, 1), round(self.delivered_sweep_lpm, 2), round(self.transmembrane_pressure, 1),
               tuple((round(m.clot, 4), round(m.thrombus, 4), round(m.co2_failure, 4), m.rated_flow_lpm) for m in self.membranes))
        cache = self.__dict__.setdefault("_oxy_cache", {})
        hit = cache.get(key)
        if hit is not None:
            return hit
        outs = []
        for share, m in zip(self.membrane_flow_shares(), self.membranes):
            d = CONDUCTANCE_PER_RATED_LPM * m.rated_flow_lpm * self._membrane_factor(m)
            outs.append((share, exchanger_outlet_po2(po2_in, hb, q * share, d, gas)))
        if len(outs) == 1:
            out = outs[0][1]
        else:
            out = po2_from_content(sum(sh * content(p, hb) for sh, p in outs), hb)
        if len(cache) > 4096:
            cache.clear()
        cache[key] = out
        return out

    def co2_clearance_lpm(self) -> float:
        """Equivalent alveolar ventilation provided by the membrane(s) (L/min): mainly a function of sweep.

        The sweep setting is the total gas flow, split between parallel oxygenators.
        """
        q = max(0.0, self.flow_lpm)
        n = len(self.membranes)
        total = 0.0
        for share, m in zip(self.membrane_flow_shares(), self.membranes):
            qi = q * share
            total += ((self.delivered_sweep_lpm / n) * qi / (qi + 0.5 / n) * self._co2_tmp_factor() * (1.0 - 0.3 * min(1.0, m.clot))
                      * (1.0 - 0.25 * min(1.0, m.thrombus)) * (1.0 - min(1.0, m.co2_failure)))
        return total

    def recirculation_fraction(self, native_cardiac_output_lpm: float) -> float:
        """VV only: fraction of drained blood that is freshly returned oxygenated blood."""
        if self.mode is not ECMOMode.VV or self.flow_lpm <= 0.0:
            return 0.0
        base = self.base_recirculation
        ratio = self.flow_lpm / max(native_cardiac_output_lpm, 0.5)
        # Tips too close: the faster the pump pulls, the more of its own return jet it captures.
        flow_capture = RECIRC_FLOW_GAIN * self.tip_closeness * max(0.0, self.flow_lpm - RECIRC_FLOW_KNEE_LPM)
        return min(0.9, base + flow_capture + 1.2 * max(0.0, ratio - 0.8))

    @property
    def tip_closeness(self) -> float:
        """0 = tips at least SEP_OK_CM apart, 1 = SEP_MIN_CM or closer (femoral-jugular VV)."""
        if self.mode is not ECMOMode.VV or self.cannulae.configuration == "VV_Dual_Lumen":
            return 0.0
        return min(1.0, max(0.0, (SEP_OK_CM - self.cannulae.tip_separation_cm) / (SEP_OK_CM - SEP_MIN_CM)))

    # ------------------------------------------------------------ reporting
    def alarms(self) -> list[Alarm]:
        out: list[Alarm] = []
        if self.mode is ECMOMode.VA and self.mean_flow < -1.0:
            out.append(Alarm(code="ecmo.retrograde_flow", message="Retrograde flow.", priority=AlarmPriority.HIGH, source="ecmo"))
        if self.min_drainage_fraction < 0.8 or self.mean_inlet < -100.0:
            out.append(Alarm(code="ecmo.low_venous_pressure", message="Low drainage pressure / line chatter.", priority=AlarmPriority.MEDIUM, source="ecmo"))
        if self.transmembrane_pressure > 50.0:
            out.append(Alarm(code="ecmo.high_delta_p", message=f"Transmembrane pressure {self.transmembrane_pressure:.0f} mmHg.", priority=AlarmPriority.MEDIUM, source="ecmo"))
        if self.air_in_circuit:
            out.append(Alarm(code="ecmo.air", message="Air in the circuit: flow stopped.", priority=AlarmPriority.HIGH, source="ecmo"))
        proc = self.cannula_procedure
        if proc is not None and proc.prep_remaining_s > 0.0:
            out.append(Alarm(code="ecmo.cannula_procedure", message=f"{proc.label}: pump running, switch-over in {proc.prep_remaining_s:.0f} s.", priority=AlarmPriority.ADVISORY, source="ecmo"))
        if self.exchange_remaining_s > 0.0 and self._exchange_kind == "cannula":
            label = proc.label if proc is not None else "Cannula change"
            out.append(Alarm(code="ecmo.cannula_procedure", message=f"{label}: off pump {self.exchange_remaining_s:.0f} s.", priority=AlarmPriority.HIGH, source="ecmo"))
        elif self.exchange_remaining_s > 0.0:
            what = "Second oxygenator being spliced in" if self._exchange_kind == "splice" else "Oxygenator exchange in progress"
            out.append(Alarm(code="ecmo.oxygenator_exchange", message=f"{what}: off pump {self.exchange_remaining_s:.0f} s.", priority=AlarmPriority.HIGH, source="ecmo"))
        if self.limb_nirs is not None and self.limb_nirs < 45.0:
            out.append(Alarm(code="ecmo.limb_ischemia", message=f"Cannulated limb NIRS {self.limb_nirs:.0f}%.", priority=AlarmPriority.MEDIUM, source="ecmo"))
        if not self.clamped and 0.0 <= self.flow_lpm < 1.0 and not self.air_in_circuit and self.exchange_remaining_s <= 0.0:
            out.append(Alarm(code="ecmo.low_flow", message="ECMO flow below 1 L/min.", priority=AlarmPriority.ADVISORY, source="ecmo"))
        return out

    def status(self, pre_sat: float | None, post_sat: float | None, circuit: "ECMOCircuitMap | None" = None) -> ECMOStatus:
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
            oxygenator_count=self.oxygenator_count,
            rated_flow_lpm=self.rated_flow_lpm,
            flow_per_oxygenator_lpm=round(self.flow_per_oxygenator_lpm, 2),
            exchange_kind=self._exchange_kind if self.exchange_remaining_s > 0 else None,
            circuit=circuit,
        )
