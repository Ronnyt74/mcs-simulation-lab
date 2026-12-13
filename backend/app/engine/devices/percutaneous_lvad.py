"""Percutaneous left atrial-to-femoral artery centrifugal VAD (TandemHeart-type, generic).

Configuration (generic name ``LA_FA_Transseptal``):

* Inflow: a long 21 Fr venous cannula from the femoral vein, up the IVC, through the right atrium
  and across the interatrial septum (transseptal puncture). Its tip and side holes sit in the left
  atrium, so the pump drains oxygenated pulmonary venous blood from the LA.
* Pump: an extracorporeal centrifugal pump strapped to the thigh, 3000-7500 rpm.
* Outflow: a 15 or 17 Fr femoral arterial cannula; blood returns retrograde up the iliac artery
  and aorta (like femoral VA-ECMO return, but without an oxygenator).
* Infusate: heparinised saline is pushed through the lower pump housing (about 10 mL/h) to
  lubricate and cool the seal; most of it enters the patient. The console shows rate and pressure.

Physiology that comes out of the closed-loop circulation (no scripting):

* Draining the LA lowers LA pressure / PCWP and LV preload. LV stroke volume falls; with a weak LV
  the aortic valve opens less or not at all (the retrograde femoral flow also raises afterload).
  Draining the LA does not empty the LV, so a closed aortic valve still means LV stasis.
* The pump can only move what the RV delivers through the lungs: RV failure or hypovolaemia empties
  the LA, flow falls and the inflow chatters (LA suction), as with any LA-drained pump.
* Retrograde femoral return raises MAP and LV afterload.

Failure modes modelled here:

* Transseptal cannula migration into the right atrium (``inflow_position``: ``la`` /
  ``partial_ra`` / ``ra``). Side holes in the RA (partial) or the whole tip (full) drain
  deoxygenated venous blood straight to the femoral artery: a right-to-left shunt. Lower-body and
  then upper-body saturation fall, the blood in the inflow line turns dark, the LA is no longer
  decompressed (PCWP rises). Treatment: turn the pump down to limit the shunt and readvance the
  cannula into the LA under TEE / fluoroscopy (about 90 s).
* Limb ischaemia distal to the arterial cannula (17 Fr more than 15 Fr, small or diseased iliofemoral
  vessels); a distal perfusion catheter restores leg flow.
* Infusate failure: line occlusion (pressure high, rate falls) or an empty bag / disconnection
  (pressure and rate fall). Without infusate the seal heats and clot builds in the pump housing.
* Pump thrombus with inadequate systemic anticoagulation; haemolysis with suction, thrombus and
  very high speed (in the lab model).
* Optional membrane oxygenator spliced into the circuit (LA blood oxygenated before the femoral
  artery) for combined lung failure.

Speed / flow / pressure constants are approximate values for simulation, not manufacturer data.
"""

from __future__ import annotations

import math

from app.engine.devices.temporary_vad import ML_S_PER_LPM, PUMP_SLOPE, TemporaryVAD
from app.models.telemetry import Alarm, AlarmPriority, PercutaneousLVADStatus, TemporaryVADStatus

LA_FA_MIN_RPM = 3000.0
LA_FA_MAX_RPM = 7500.0
# ~5 L/min at 7500 rpm with a 17 Fr arterial cannula against a ~60 mmHg LA-to-aorta gradient.
LA_FA_HEAD_COEFF = 4.6e-6
R_TRANSSEPTAL = 0.9  # 21 Fr, ~70 cm transseptal cannula
R_ARTERIAL_17FR = 0.9
REPOSITION_S = 90.0
INFUSATE_DEFAULT_ML_H = 10.0
INFUSATE_PRESSURE_NORMAL = 450.0  # mmHg, displayed only; approximate
SEAL_GRACE_S = 30.0
SEAL_CLOT_PER_S = 0.004  # pump-housing clot build-up once the infusate has stopped
ANTICOAG_CLOT_PER_S = 0.0003  # slow pump clot with no systemic anticoagulant
LIMB_TAU_S = 60.0
INFLOW_RA_FRACTION = {"la": 0.0, "partial_ra": 0.5, "ra": 1.0}


class PercutaneousLAFAVAD(TemporaryVAD):
    max_rpm = LA_FA_MAX_RPM
    head_coeff = LA_FA_HEAD_COEFF

    def __init__(self, speed_rpm: float = 5500.0, arterial_fr: int = 17, distal_perfusion: bool = False,
                 limb_risk: float = 0.0) -> None:
        super().__init__("LVAD", speed_rpm, "la")
        if arterial_fr not in (15, 17):
            raise ValueError("Arterial cannula must be 15 or 17 Fr")
        self.cannula = "LA_FA_Transseptal"
        self.outflow_site = "femoral"
        self.arterial_fr = arterial_fr
        self.distal_perfusion = distal_perfusion
        self.limb_risk = limb_risk  # 0-1: how much the arterial cannula obstructs the iliofemoral artery
        self.limb_nirs = 70.0
        self.inflow_position = "la"
        self.reposition_remaining_s = 0.0
        self.low_flow_alarm_lpm = 2.0
        # Infusate
        self.infusate_set_ml_h = INFUSATE_DEFAULT_ML_H
        self.infusate_occlusion = 0.0  # 0-1
        self.infusate_bag_ml = 500.0
        self.infusate_disconnected = False
        self._no_infusate_s = 0.0
        self.systemic_anticoag = True  # updated from the lab model each beat
        self.inflow_saturation: float | None = None
        self.q_from_ra = 0.0

    # --------------------------------------------------------------- identity
    @property
    def oxygenator_allowed(self) -> bool:
        return True

    @property
    def cannula_r(self) -> float:
        return R_TRANSSEPTAL + R_ARTERIAL_17FR * (17.0 / self.arterial_fr) ** 4

    @property
    def label(self) -> str:
        return "LA-FA VAD"

    @property
    def short(self) -> str:
        return "LA-FA VAD"

    @property
    def ra_fraction(self) -> float:
        return INFLOW_RA_FRACTION[self.inflow_position]

    # --------------------------------------------------------------- controls
    def set_speed(self, rpm: float) -> None:
        if rpm != 0.0 and not LA_FA_MIN_RPM <= rpm <= LA_FA_MAX_RPM:
            raise ValueError(f"Speed must be {LA_FA_MIN_RPM:.0f}-{LA_FA_MAX_RPM:.0f} rpm (0 = pump off, clamp the lines)")
        self.speed_set = rpm

    def migrate(self, severity: float) -> None:
        self.inflow_position = "ra" if severity >= 0.75 else ("partial_ra" if severity > 0.0 else "la")
        if severity > 0.0:
            self.reposition_remaining_s = 0.0

    def start_reposition(self) -> None:
        if self.inflow_position == "la":
            raise ValueError("The transseptal cannula is already in the left atrium")
        if self.reposition_remaining_s > 0.0:
            raise ValueError("Cannula repositioning already under way")
        self.reposition_remaining_s = REPOSITION_S

    def place_distal_perfusion(self) -> None:
        if self.distal_perfusion:
            raise ValueError("A distal perfusion catheter is already in place")
        self.distal_perfusion = True

    def set_infusate_rate(self, ml_h: float) -> None:
        if not 0.0 <= ml_h <= 30.0:
            raise ValueError("Infusate rate must be 0-30 mL/h")
        self.infusate_set_ml_h = ml_h

    def clear_infusate_line(self) -> None:
        self.infusate_occlusion = 0.0
        self.infusate_disconnected = False

    def change_infusate_bag(self) -> None:
        self.infusate_bag_ml = 500.0
        self.infusate_disconnected = False

    # ---------------------------------------------------------------- physics
    def compute_dual(self, p_la: float, v_la: float, la_v0: float, p_ra: float, v_ra: float, ra_v0: float,
                     p_out: float, dt: float) -> tuple[float, float]:
        """Flow drained from (LA, RA) to the femoral artery, mL/s."""
        f = self.ra_fraction
        p_in = (1.0 - f) * p_la + f * p_ra
        if f >= 1.0:
            q = self.compute_flow(p_in, p_out, v_ra, ra_v0, dt)
        else:
            q = self.compute_flow(p_in, p_out, v_la, la_v0, dt)
        q_ra = q * f if q > 0.0 else 0.0
        self.q_from_ra = q_ra
        return q - q_ra, q_ra

    # ------------------------------------------------------------- slow ticks
    @property
    def infusate_rate_ml_h(self) -> float:
        if self.infusate_disconnected or self.infusate_bag_ml <= 0.0:
            return 0.0
        return self.infusate_set_ml_h * max(0.0, 1.0 - self.infusate_occlusion)

    @property
    def infusate_pressure_mmhg(self) -> float:
        if self.infusate_disconnected or self.infusate_bag_ml <= 0.0:
            return 40.0
        if self.infusate_set_ml_h <= 0.0:
            return 120.0
        return INFUSATE_PRESSURE_NORMAL * (self.infusate_set_ml_h / INFUSATE_DEFAULT_ML_H) ** 0.3 + 900.0 * self.infusate_occlusion

    def tick(self, elapsed_s: float, mean_arterial_pressure: float) -> None:
        if self.reposition_remaining_s > 0.0:
            self.reposition_remaining_s = max(0.0, self.reposition_remaining_s - elapsed_s)
            if self.reposition_remaining_s == 0.0:
                self.inflow_position = "la"
        self.infusate_bag_ml = max(0.0, self.infusate_bag_ml - self.infusate_rate_ml_h * elapsed_s / 3600.0)
        running = self.running_speed > 0.0
        if self.infusate_rate_ml_h < 2.0 and running:
            self._no_infusate_s += elapsed_s
        else:
            self._no_infusate_s = max(0.0, self._no_infusate_s - elapsed_s)
        clot = 0.0
        if self._no_infusate_s > SEAL_GRACE_S:
            clot += SEAL_CLOT_PER_S
        if not self.systemic_anticoag and running:
            clot += ANTICOAG_CLOT_PER_S
        if clot > 0.0:
            self.thrombus = min(0.7, self.thrombus + clot * elapsed_s)
        # Leg perfusion below the arterial cannula.
        occlusion = self.limb_risk * (1.0 if self.arterial_fr >= 17 else 0.6)
        if self.distal_perfusion:
            occlusion *= 0.15
        target = 70.0 - 42.0 * occlusion - 0.5 * max(0.0, 60.0 - mean_arterial_pressure)
        self.limb_nirs += (max(15.0, target) - self.limb_nirs) * (1.0 - math.exp(-elapsed_s / LIMB_TAU_S))

    @property
    def seal_at_risk(self) -> bool:
        return self._no_infusate_s > SEAL_GRACE_S

    # -------------------------------------------------------------- reporting
    def alarms(self) -> list[Alarm]:
        out = super().alarms()
        src = self.tag
        if self.reposition_remaining_s > 0.0:
            out.append(Alarm(code=f"{src}.repositioning", message=f"Transseptal cannula being readvanced into the LA under TEE / fluoro: {self.reposition_remaining_s:.0f} s.", priority=AlarmPriority.MEDIUM, source=src))
        if self.infusate_disconnected or self.infusate_bag_ml <= 0.0:
            out.append(Alarm(code=f"{src}.infusate_low_pressure", message="Infusate pressure low, no infusate flow: bag empty or line disconnected. Change the bag / reconnect now: the pump seal runs dry.", priority=AlarmPriority.HIGH, source=src))
        elif self.infusate_occlusion >= 0.5:
            out.append(Alarm(code=f"{src}.infusate_high_pressure", message=f"Infusate pressure {self.infusate_pressure_mmhg:.0f} mmHg, rate {self.infusate_rate_ml_h:.0f} mL/h: line occluded or kinked. Check clamps and stopcocks, clear the line.", priority=AlarmPriority.HIGH, source=src))
        if self.seal_at_risk:
            out.append(Alarm(code=f"{src}.seal", message="No infusate to the pump seal for over 30 s: clot building in the pump housing. Restore infusate; plan a pump change if flow keeps falling.", priority=AlarmPriority.HIGH, source=src))
        if self.limb_nirs < 50.0:
            pri = AlarmPriority.HIGH if self.limb_nirs < 40.0 else AlarmPriority.MEDIUM
            out.append(Alarm(code=f"{src}.limb_ischemia", message=f"Cannulated leg NIRS {self.limb_nirs:.0f}%: limb ischaemia below the arterial cannula. Check pulses / Doppler, place a distal perfusion catheter.", priority=pri, source=src))
        return out

    def status(self, pre_sat: float | None = None, post_sat: float | None = None) -> TemporaryVADStatus:
        base = super().status(pre_sat, post_sat)
        perc = PercutaneousLVADStatus(
            inflow_position=self.inflow_position,  # type: ignore[arg-type]
            reposition_remaining_s=round(self.reposition_remaining_s) if self.reposition_remaining_s > 0.0 else None,
            arterial_cannula_fr=self.arterial_fr,
            transseptal_cannula_fr=21,
            distal_perfusion=self.distal_perfusion,
            limb_nirs=round(self.limb_nirs, 0),
            infusate_rate_set_ml_h=self.infusate_set_ml_h,
            infusate_rate_ml_h=round(self.infusate_rate_ml_h, 1),
            infusate_pressure_mmhg=round(self.infusate_pressure_mmhg, 0),
            infusate_bag_ml=round(self.infusate_bag_ml, 0),
            seal_at_risk=self.seal_at_risk,
            inflow_saturation=None if self.inflow_saturation is None else round(self.inflow_saturation, 3),
            ra_shunt_lpm=round(max(0.0, self.flow_lpm) * self.ra_fraction, 2),
        )
        return base.model_copy(update={"percutaneous": perc, "outflow_site": "femoral"})


__all__ = ["PercutaneousLAFAVAD", "LA_FA_MIN_RPM", "LA_FA_MAX_RPM", "PUMP_SLOPE"]
