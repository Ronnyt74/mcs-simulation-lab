"""Continuous renal replacement therapy (CRRT) circuit.

A blood pump draws blood through an access line, through a haemofilter and back through a return
line. Small solutes are cleared by convection (ultrafiltrate replaced by replacement fluid, CVVH),
diffusion (dialysate countercurrent, CVVHD) or both (CVVHDF); SCUF only removes fluid. Net
ultrafiltration (net UF) is the fluid removed from the patient on top of what is replaced.

Access options
* ``catheter``: a double-lumen dialysis catheter (internal jugular or femoral vein). Access
  pressure is negative (the pump pulls), more so at higher blood flow, with a low CVP
  (hypovolaemia) or a kinked / malpositioned catheter. Return pressure is positive.
* ``ecmo``: in line with the ECMO circuit, a common practice on ECMO. Access from the
  post-oxygenator limb and return to the pre-oxygenator limb, so both pressures are *positive*
  and follow the ECMO circuit pressures; the CRRT console needs adapted alarm limits. CRRT
  blood then circulates around the oxygenator, so the flow probe must sit on the patient side.

Pressures (mmHg)
    access     catheter: CVP - k_a * Qb * (1 + 3 * obstruction);   ECMO: post-oxygenator pressure
    return     catheter: CVP + k_r * Qb * (1 + 4 * occlusion);     ECMO: pre-oxygenator pressure + line drop
    pre-filter return + filter drop,  filter drop = k_f * Qb * (1 + 6 * clot^2)
    TMP        ultrafiltration rate / (Kuf * (1 - 0.85 * clot))
    effluent   pre-filter - filter drop / 2 - TMP

Dose = effluent (dialysate + replacement + net UF) / weight, mL/kg/h (target 20-25 delivered).
Small-solute clearance ~ effluent rate, reduced by pre-dilution: x Qp / (Qp + Qrep_pre).
Filtration fraction = (replacement + net UF) / (plasma flow + pre-dilution replacement), > 25 %
concentrates the blood in the filter and speeds clotting.

Filter life depends on anticoagulation (none < systemic heparin < regional citrate), filtration
fraction and blood flow. In a 15-30 minute drill a filter only clots when the instructor injects
``crrt_filter_clotting``: pre-filter pressure and TMP climb; returning the blood and changing the
filter before it clots saves the circuit blood (about 180 mL), otherwise it is lost.

Constants are teaching approximations, not manufacturer data. The fluid removed by net UF is
applied to the circulation time-compressed (see ``app.engine.renal.FLUID_TIME_SCALE``) so that
fluid removal changes filling pressures within a drill; the console shows the prescribed rates.
"""

from __future__ import annotations

from app.engine.renal import FLUID_TIME_SCALE
from app.models.telemetry import Alarm, AlarmPriority, CRRTStatus

CIRCUIT_VOLUME_ML = 180.0
PRIME_S = 30.0  # connect / prime before the blood pump runs
FILTER_CHANGE_S = 60.0
ACCESS_K = 0.45  # mmHg per mL/min, catheter access line
RETURN_K = 0.40
FILTER_K = 0.25
KUF = 30.0  # mL/h per mmHg, clean filter
ACCESS_STOP = -250.0  # machine stops the blood pump below this
RETURN_STOP = 350.0
TMP_HIGH = 200.0
FILTER_DROP_HIGH = 150.0
FF_HIGH = 0.25
MODALITIES = ("CVVH", "CVVHD", "CVVHDF", "SCUF")
ANTICOAG = ("none", "systemic_heparin", "regional_citrate")
# Filter life (h of real time) by anticoagulation, before modifiers.
FILTER_LIFE_H = {"none": 14.0, "systemic_heparin": 30.0, "regional_citrate": 60.0}


class CRRT:
    def __init__(
        self,
        access: str = "catheter",
        modality: str = "CVVHDF",
        blood_flow_ml_min: float = 150.0,
        dialysate_ml_h: float = 1000.0,
        replacement_ml_h: float = 1000.0,
        replacement_site: str = "pre",
        net_uf_ml_h: float = 0.0,
        anticoagulation: str = "systemic_heparin",
        weight_kg: float = 80.0,
    ) -> None:
        if access not in ("catheter", "ecmo"):
            raise ValueError("access must be catheter or ecmo")
        self.access = access
        self.weight_kg = weight_kg
        self.modality = "CVVHDF"
        self.blood_flow_set = 150.0
        self.dialysate_ml_h = 0.0
        self.replacement_ml_h = 0.0
        self.replacement_site = "pre"
        self.net_uf_ml_h = 0.0
        self.anticoagulation = "systemic_heparin"
        self.configure(modality=modality, blood_flow_ml_min=blood_flow_ml_min, dialysate_ml_h=dialysate_ml_h,
                       replacement_ml_h=replacement_ml_h, replacement_site=replacement_site, net_uf_ml_h=net_uf_ml_h,
                       anticoagulation=anticoagulation)
        self.state = "priming"  # priming | running | paused | clotted | changing_filter | stopped
        self.state_remaining_s = PRIME_S
        self.pause_reason: str | None = None
        self.clot = 0.0
        self.clot_rate_extra = 0.0  # per second, instructor fault
        self.access_obstruction = 0.0
        self.return_occlusion = 0.0
        self.lines_reversed = False
        self.air = False
        self.filter_hours = 0.0
        self.net_removed_ml = 0.0  # net UF delivered so far, time-compressed like the fluid balance
        self._access_low_s = 0.0
        # Pressures (mmHg) and flows, updated by tick()
        self.blood_flow = 0.0
        self.p_access = 0.0
        self.p_return = 0.0
        self.p_prefilter = 0.0
        self.p_effluent = 0.0
        self.tmp = 0.0
        self.filter_drop = 0.0
        self.filtration_fraction = 0.0

    # ------------------------------------------------------------ settings
    def configure(self, **kw: object) -> None:
        if (m := kw.get("modality")) is not None:
            if m not in MODALITIES:
                raise ValueError(f"modality must be one of {', '.join(MODALITIES)}")
            self.modality = str(m)
        if (q := kw.get("blood_flow_ml_min")) is not None:
            q = float(q)  # type: ignore[arg-type]
            if not 50.0 <= q <= 400.0:
                raise ValueError("CRRT blood flow must be 50-400 mL/min")
            self.blood_flow_set = q
        for name, hi in (("dialysate_ml_h", 6000.0), ("replacement_ml_h", 6000.0), ("net_uf_ml_h", 1000.0)):
            if (v := kw.get(name)) is not None:
                v = float(v)  # type: ignore[arg-type]
                if not 0.0 <= v <= hi:
                    raise ValueError(f"{name.replace('_ml_h', '').replace('_', ' ')} must be 0-{hi:.0f} mL/h")
                setattr(self, name, v)
        if (s := kw.get("replacement_site")) is not None:
            if s not in ("pre", "post"):
                raise ValueError("replacement site must be pre or post filter")
            self.replacement_site = str(s)
        if (a := kw.get("anticoagulation")) is not None:
            if a not in ANTICOAG:
                raise ValueError("anticoagulation must be none, systemic_heparin or regional_citrate")
            self.anticoagulation = str(a)
        # Modality decides which fluids are used.
        if self.modality == "CVVH":
            self.dialysate_ml_h = 0.0
        elif self.modality == "CVVHD":
            self.replacement_ml_h = 0.0
        elif self.modality == "SCUF":
            self.dialysate_ml_h = 0.0
            self.replacement_ml_h = 0.0

    # ------------------------------------------------------------ derived
    @property
    def running(self) -> bool:
        return self.state == "running"

    @property
    def effluent_ml_h(self) -> float:
        return self.dialysate_ml_h + self.replacement_ml_h + self.net_uf_ml_h

    @property
    def dose_ml_kg_h(self) -> float:
        return self.effluent_ml_h / max(self.weight_kg, 1.0)

    def _plasma_flow_ml_h(self, hct: float) -> float:
        return self.blood_flow * 60.0 * max(0.3, 1.0 - hct)

    def clearance_ml_min(self, hct: float = 0.3) -> float:
        """Small-solute (urea / creatinine / K) clearance delivered right now, mL/min."""
        if not self.running or self.modality == "SCUF":
            return 0.0 if not self.running else self.net_uf_ml_h / 60.0
        eff = self.effluent_ml_h
        qp = self._plasma_flow_ml_h(hct)
        if self.replacement_site == "pre" and self.replacement_ml_h > 0:
            eff *= qp / (qp + self.replacement_ml_h)
        eff = min(eff, qp * 0.9)  # cannot clear more plasma than passes the filter
        if self.lines_reversed:
            eff *= 0.85  # ~15 % recirculation at the catheter tip
        return eff / 60.0

    def actual_net_uf_ml_h(self) -> float:
        return self.net_uf_ml_h if self.running else 0.0

    # ------------------------------------------------------------ actions
    def action(self, action: str) -> float:
        """Console / bedside action. Returns blood volume returned to (+) or lost from (-) the patient, mL."""
        if action == "pause":
            if self.state == "running":
                self.state, self.pause_reason = "paused", "paused by the operator"
            return 0.0
        if action == "resume":
            if self.state != "paused":
                raise ValueError("CRRT is not paused")
            if self.air:
                raise ValueError("Air in the return line: clear the air detector first")
            self.state, self.pause_reason = "running", None
            return 0.0
        if action == "clear_air":
            if not self.air:
                raise ValueError("No air alarm on the CRRT circuit")
            self.air = False
            if self.state == "paused":
                self.pause_reason = "air cleared: resume when ready"
            return 0.0
        if action == "reverse_lines":
            if self.access != "catheter":
                raise ValueError("Lines can only be reversed on a dialysis catheter")
            self.lines_reversed = not self.lines_reversed
            self.access_obstruction *= 0.2
            return 0.0
        if action == "reposition_catheter":
            if self.access != "catheter":
                raise ValueError("No dialysis catheter: CRRT runs through the ECMO circuit")
            self.access_obstruction = 0.0
            self.return_occlusion = 0.0
            self.lines_reversed = False
            return 0.0
        if action == "change_filter":
            if self.state == "changing_filter":
                raise ValueError("Filter change already in progress")
            returned = 0.0 if self.state == "clotted" else CIRCUIT_VOLUME_ML
            self.state, self.state_remaining_s = "changing_filter", FILTER_CHANGE_S
            self.pause_reason = None
            self.clot, self.clot_rate_extra, self.filter_hours = 0.0, 0.0, 0.0
            self.air = False
            # Blood in a working circuit is returned first; the new circuit takes it back when it connects.
            return returned
        raise ValueError(f"Unknown CRRT action {action}")

    def stop(self, return_blood: bool = True) -> float:
        """Disconnect. Returns the blood returned to the patient (mL)."""
        back = CIRCUIT_VOLUME_ML if return_blood and self.state not in ("clotted", "changing_filter") else 0.0
        self.state = "stopped"
        return back

    # ------------------------------------------------------------ physics
    def tick(self, dt: float, cvp: float, hct: float, act: float, anti_xa: float,
             ecmo_pre: float | None, ecmo_post: float | None) -> float:
        """Advance ``dt`` seconds. Returns blood volume change for the patient (mL, negative = taken
        into the circuit or lost)."""
        dv = 0.0
        if self.state in ("priming", "changing_filter"):
            self.state_remaining_s -= dt
            if self.state_remaining_s <= 0.0:
                self.state, self.state_remaining_s = "running", 0.0
                dv -= CIRCUIT_VOLUME_ML  # the circuit fills with the patient's blood (prime discarded)
        running = self.state == "running"
        self.blood_flow = self.blood_flow_set if running else 0.0
        q = self.blood_flow
        if self.access == "ecmo" and ecmo_post is not None and ecmo_pre is not None:
            self.p_access = ecmo_post - 0.05 * q
            self.p_return = ecmo_pre + 0.15 * q * (1.0 + 4.0 * self.return_occlusion)
        else:
            self.p_access = cvp - ACCESS_K * q * (1.0 + 3.0 * self.access_obstruction)
            self.p_return = cvp + RETURN_K * q * (1.0 + 4.0 * self.return_occlusion)
        self.filter_drop = FILTER_K * q * (1.0 + 6.0 * self.clot * self.clot)
        self.p_prefilter = self.p_return + self.filter_drop
        uf_rate = (self.replacement_ml_h + self.net_uf_ml_h) if running else 0.0
        self.tmp = uf_rate / (KUF * max(0.1, 1.0 - 0.85 * self.clot)) + (15.0 if running else 0.0)
        self.p_effluent = self.p_prefilter - self.filter_drop / 2.0 - self.tmp
        qp = self._plasma_flow_ml_h(hct)
        pre = self.replacement_ml_h if self.replacement_site == "pre" else 0.0
        self.filtration_fraction = uf_rate / (qp + pre) if running and qp > 0 else 0.0

        if running:
            self.filter_hours += dt / 3600.0
            self.net_removed_ml += self.net_uf_ml_h * FLUID_TIME_SCALE * dt / 3600.0
            # Clotting: filter life from anticoagulation, worse with high FF, low blood flow, no anticoagulant effect.
            life = FILTER_LIFE_H[self.anticoagulation]
            if self.anticoagulation == "systemic_heparin" and anti_xa < 0.2 and act < 160:
                life = FILTER_LIFE_H["none"]
            if self.filtration_fraction > FF_HIGH:
                life *= 0.5
            if q < 120:
                life *= 0.6
            self.clot = min(1.0, self.clot + dt / (life * 3600.0) + self.clot_rate_extra * dt)
            # Machine safety stops.
            if self.p_access < ACCESS_STOP:
                self._access_low_s += dt
                if self._access_low_s > 10.0:
                    self.state, self.pause_reason = "paused", "access pressure extremely negative"
            else:
                self._access_low_s = 0.0
            if self.p_return > RETURN_STOP:
                self.state, self.pause_reason = "paused", "return pressure too high"
            if self.air:
                self.state, self.pause_reason = "paused", "air detected in the return line"
            if self.clot >= 1.0:
                self.state, self.pause_reason = "clotted", "filter clotted: circuit blood lost"
        return dv

    # ------------------------------------------------------------ alarms / status
    def alarms(self) -> list[Alarm]:
        out: list[Alarm] = []
        src = "crrt"
        if self.state == "clotted":
            out.append(Alarm(code="crrt.clotted", message="CRRT filter clotted: circuit blood lost. Change the filter set; review anticoagulation.", priority=AlarmPriority.HIGH, source=src))
        if self.air:
            out.append(Alarm(code="crrt.air", message="CRRT air detector: blood pump stopped. Clear the air from the return line before resuming.", priority=AlarmPriority.HIGH, source=src))
        if self.state == "paused" and self.pause_reason == "access pressure extremely negative":
            out.append(Alarm(code="crrt.access_low", message=f"CRRT access pressure {self.p_access:.0f} mmHg: pump stopped. Check the catheter (position, kinks), reverse lines, lower blood flow or give volume.", priority=AlarmPriority.HIGH, source=src))
        elif self.running and self.p_access < -200.0:
            out.append(Alarm(code="crrt.access_low", message=f"CRRT access pressure {self.p_access:.0f} mmHg: catheter not drawing well.", priority=AlarmPriority.MEDIUM, source=src))
        if self.state == "paused" and self.pause_reason == "return pressure too high":
            out.append(Alarm(code="crrt.return_high", message=f"CRRT return pressure {self.p_return:.0f} mmHg: pump stopped. Check the return line for kinks or clot.", priority=AlarmPriority.HIGH, source=src))
        if self.running and self.access == "ecmo":
            out.append(Alarm(code="crrt.ecmo_positive_access", message="CRRT in line with ECMO: access pressure positive, alarm limits set for ECMO connection.", priority=AlarmPriority.ADVISORY, source=src))
        if self.running and (self.tmp > TMP_HIGH or self.filter_drop > FILTER_DROP_HIGH):
            out.append(Alarm(code="crrt.filter_clotting", message=f"CRRT filter clotting: TMP {self.tmp:.0f}, filter pressure drop {self.filter_drop:.0f} mmHg. Return the blood and change the filter before it clots.", priority=AlarmPriority.MEDIUM, source=src))
        if self.running and self.filtration_fraction > FF_HIGH:
            out.append(Alarm(code="crrt.ff_high", message=f"Filtration fraction {self.filtration_fraction * 100:.0f}%: blood concentrating in the filter. Raise blood flow or use pre-dilution.", priority=AlarmPriority.ADVISORY, source=src))
        if self.state == "paused" and self.pause_reason == "paused by the operator":
            out.append(Alarm(code="crrt.paused", message="CRRT paused: no clearance or fluid removal; the circuit clots if left stopped.", priority=AlarmPriority.ADVISORY, source=src))
        return out

    def status(self, hct: float = 0.3) -> CRRTStatus:
        return CRRTStatus(
            state=self.state,  # type: ignore[arg-type]
            pause_reason=self.pause_reason,
            state_remaining_s=round(max(0.0, self.state_remaining_s), 0) if self.state in ("priming", "changing_filter") else None,
            access=self.access,  # type: ignore[arg-type]
            modality=self.modality,  # type: ignore[arg-type]
            blood_flow_set_ml_min=round(self.blood_flow_set),
            blood_flow_ml_min=round(self.blood_flow),
            dialysate_ml_h=round(self.dialysate_ml_h),
            replacement_ml_h=round(self.replacement_ml_h),
            replacement_site=self.replacement_site,  # type: ignore[arg-type]
            net_uf_ml_h=round(self.net_uf_ml_h),
            anticoagulation=self.anticoagulation,  # type: ignore[arg-type]
            effluent_ml_h=round(self.effluent_ml_h),
            dose_ml_kg_h=round(self.dose_ml_kg_h, 1),
            clearance_ml_min=round(self.clearance_ml_min(hct), 1),
            filtration_fraction=round(self.filtration_fraction, 3),
            p_access=round(self.p_access),
            p_return=round(self.p_return),
            p_prefilter=round(self.p_prefilter),
            p_effluent=round(self.p_effluent),
            tmp=round(self.tmp),
            filter_drop=round(self.filter_drop),
            clot=round(self.clot, 2),
            filter_hours=round(self.filter_hours, 2),
            net_removed_ml=round(self.net_removed_ml),
            lines_reversed=self.lines_reversed,
            air=self.air,
        )
