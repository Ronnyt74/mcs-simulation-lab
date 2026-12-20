"""Surgical LV vent on VA-ECMO: a drainage cannula from the left heart (or PA) Y-connected into the venous limb.

On VA-ECMO a non-ejecting LV keeps filling (bronchial / Thebesian return, aortic regurgitation, residual
pulmonary flow) and distends. Besides a microaxial pump (VA-ECMO + microaxial pump) the surgeon can place a vent cannula and join
it to the ECMO venous (drainage) line, so the pump's negative inlet pressure decompresses the left heart:

* ``lv_apex``  LV apex (left mini-thoracotomy, or through a sternotomy). Drains the LV directly.
* ``rspv_lv``  Right superior pulmonary vein, cannula passed across the mitral valve into the LV.
* ``la``       Left atrium (RSPV / LA roof, sternotomy). Unloads the LA and pulmonary veins but
               does not wash the LV cavity: with a closed aortic valve the LV can still stagnate.
* ``pa``       Main pulmonary artery. Diverts pulmonary blood flow before it reaches the left heart.

Hydraulics: Q_vent = (P_chamber - P_venous_line) / R_vent. The venous line pressure is the ECMO pump
inlet pressure (negative while draining). R_vent rises with a smaller cannula ((20 / Fr)^4), a partly
closed adjustable vent clamp (1 / opening^2) and clot in the vent line. The pump's total flow is set by
its speed and afterload; the vent share is taken from it, so venous (femoral / RA) drainage falls by the
vent flow at the same RPM.

Complications:

* Over-venting / suction: once the vented chamber empties the inlet sucks onto the wall, flow becomes
  erratic and the chamber pressure goes sub-atmospheric. Sustained suction at an LV/LA site entrains air
  around the purse-string, which reaches the venous line and air-locks the centrifugal pump (de-air).
* Vent thrombosis: low flow in a clamped or nearly clamped vent line lets clot form; flow falls and the
  LV re-distends. A flush clears early clot; established clot needs a surgical revision of the line.

Constants are approximate values for simulation, not manufacturer data.
"""

from __future__ import annotations

from app.models.telemetry import Alarm, AlarmPriority, SurgicalVentStatus

ML_S_PER_LPM = 1000.0 / 60.0
R_REF = 2.6  # mmHg*s/mL for a fully open 20 Fr vent line (~1.5 L/min at a 65 mmHg gradient)
REF_FR = 20.0
SITES: dict[str, tuple[str, str]] = {
    "lv_apex": ("LV apex", "lv"),
    "rspv_lv": ("RSPV to LV (across the mitral valve)", "lv"),
    "la": ("Left atrium (RSPV / LA roof)", "la"),
    "pa": ("Main pulmonary artery", "pa"),
}
INSERT_OPEN_CHEST_S = 30.0  # central ECMO: chest already open
INSERT_CLOSED_CHEST_S = 90.0  # peripheral ECMO: mini-thoracotomy (apex) or sternotomy
REVISION_S = 60.0
LOW_FLOW_LPM = 0.15  # below this the vent line is stagnant
LOW_FLOW_ALARM_LPM = 0.5
CLOT_DELAY_S = 60.0  # stagnant this long before clot starts to form
CLOT_RATE = 1.0 / 300.0  # thrombus per second once forming (time-compressed)
PROGRESS_RATE = 1.0 / 600.0  # an established clot nidus keeps growing
AIR_SUCTION_S = 20.0  # sustained suction at an LV/LA purse-string before air is entrained
PATENCY_SUCTION = 0.55
SUCTION_P_MMHG = -1.0  # chamber pressure at which the wall collapses onto the vent tip


def _smooth(x: float) -> float:
    return 1.0 if x >= 1.0 else (0.0 if x <= 0.0 else x * x * (3.0 - 2.0 * x))


class SurgicalVent:
    def __init__(self, site: str = "lv_apex", size_fr: float = 20.0, open_pct: float = 50.0, insertion_s: float = 0.0) -> None:
        if site not in SITES:
            raise ValueError(f"Vent site must be one of {', '.join(SITES)}")
        if not 12.0 <= size_fr <= 28.0:
            raise ValueError("Vent cannula must be 12-28 Fr")
        self.site = site
        self.size_fr = size_fr
        self.open_pct = 0.0
        self.set_open(open_pct)
        self.thrombus = 0.0
        self.clot_progressing = False  # active clot in the line keeps growing until flushed / revised
        self.insertion_remaining_s = insertion_s
        self.revision_remaining_s = 0.0
        self.air_entrained_events = 0
        self._stagnant_s = 0.0
        self._suction_s = 0.0
        # Instantaneous
        self.flow = 0.0
        self.line_pressure = 0.0
        self.patency = 1.0
        self._vol_slow: float | None = None
        self._p_dia = 10.0  # lowest chamber pressure in the last beat (diastolic)
        self._p_min_acc = float("inf")
        # Beat-averaged
        self.mean_flow = 0.0
        self.flow_min = 0.0
        self.flow_max = 0.0
        self.mean_line_pressure = 0.0
        self.suction = False
        self._reset_acc()

    def _reset_acc(self) -> None:
        self._t = 0.0
        self._q = 0.0
        self._p = 0.0
        self._qmin = float("inf")
        self._qmax = float("-inf")
        self._obstructed_t = 0.0

    # ------------------------------------------------------------ controls
    @property
    def chamber(self) -> str:
        return SITES[self.site][1]

    @property
    def label(self) -> str:
        return SITES[self.site][0]

    @property
    def washes_lv(self) -> bool:
        return self.chamber == "lv"

    @property
    def active(self) -> bool:
        return self.insertion_remaining_s <= 0.0 and self.revision_remaining_s <= 0.0

    def set_open(self, pct: float) -> None:
        if not 0.0 <= pct <= 100.0:
            raise ValueError("Vent clamp opening must be 0-100%")
        self.open_pct = pct

    def flush(self) -> str:
        if self.thrombus >= 0.6:
            raise ValueError("Vent line occluded by established clot: a flush will not clear it, it needs a surgical revision")
        was = self.thrombus
        self.thrombus = 0.0
        self.clot_progressing = False
        self._stagnant_s = 0.0
        return "vent line flushed, flow restored" if was > 0.05 else "vent line flushed, it was already clear"

    def revise(self) -> None:
        if self.revision_remaining_s > 0.0:
            raise ValueError("Vent revision already in progress")
        self.revision_remaining_s = REVISION_S

    @property
    def resistance(self) -> float:
        frac = max(self.open_pct / 100.0, 0.05)
        return R_REF * (REF_FR / self.size_fr) ** 4 / frac + 40.0 * self.thrombus**2

    # ------------------------------------------------------------ physics
    def conductance(self, p_chamber: float, chamber_volume: float, chamber_v0: float, dt: float, pump_running: bool) -> float:
        """Vent-line conductance (mL/s per mmHg) this step, including inlet obstruction when the chamber empties."""
        if self._vol_slow is None:
            self._vol_slow = chamber_volume
        self._vol_slow += (chamber_volume - self._vol_slow) * min(1.0, dt / 1.5)
        self._p_min_acc = min(self._p_min_acc, p_chamber)
        if not self.active or not pump_running or self.open_pct <= 0.0 or self.thrombus >= 0.98:
            self.patency = 1.0
            return 0.0
        if self.chamber == "pa":
            patency = 1.0  # the PA does not collapse onto the cannula
        else:
            # An emptied chamber sucks onto the cannula tip: flow nearly stops, the chamber refills, the tip
            # comes free again (erratic "chatter" on the vent flow).
            # Collapse starts once the chamber's diastolic pressure nears zero (the wall falls onto the tip),
            # and is complete when the chamber is empty (volume at its unstressed volume).
            sustained = (0.03 + 0.97 * _smooth((self._p_dia - SUCTION_P_MMHG) / 5.0)) * (0.1 + 0.9 * _smooth((self._vol_slow - chamber_v0) / 20.0))
            touch = _smooth((p_chamber - SUCTION_P_MMHG) / 4.0) * _smooth((chamber_volume - chamber_v0) / 8.0)
            patency = sustained * (0.3 + 0.7 * touch)
        self.patency = patency
        return patency / self.resistance

    def set_flow(self, q: float, p_line: float, p_chamber: float) -> None:
        self.flow = q
        self.line_pressure = p_line - 60.0 * (1.0 - self.patency) if q > 0.0 else p_chamber

    def accumulate(self, dt: float) -> None:
        self._t += dt
        self._q += self.flow * dt
        self._p += self.line_pressure * dt
        self._qmin = min(self._qmin, self.flow)
        self._qmax = max(self._qmax, self.flow)
        if self.patency < PATENCY_SUCTION:
            self._obstructed_t += dt

    def end_beat(self, beat_s: float) -> bool:
        """Close the beat. Returns True when air was entrained this beat (caller air-locks the pump)."""
        if self._t > 0.0:
            self.mean_flow = self._q / self._t
            self.mean_line_pressure = self._p / self._t
            self.flow_min, self.flow_max = self._qmin, self._qmax
        self.suction = self._t > 0.0 and self._obstructed_t / self._t > 0.25
        if self._p_min_acc < float("inf"):
            self._p_dia = self._p_min_acc
        self._p_min_acc = float("inf")
        self._reset_acc()
        for attr in ("insertion_remaining_s", "revision_remaining_s"):
            left = getattr(self, attr)
            if left > 0.0:
                setattr(self, attr, max(0.0, left - beat_s))
                if attr == "revision_remaining_s" and getattr(self, attr) == 0.0:
                    self.thrombus = 0.0
                    self.clot_progressing = False
                    self._stagnant_s = 0.0
        if self.active and self.clot_progressing:
            self.thrombus = min(1.0, self.thrombus + PROGRESS_RATE * beat_s)
        # Stagnant vent line clots.
        if self.active and self.flow_lpm < LOW_FLOW_LPM:
            self._stagnant_s += beat_s
            if self._stagnant_s > CLOT_DELAY_S:
                self.thrombus = min(1.0, self.thrombus + CLOT_RATE * beat_s)
        else:
            self._stagnant_s = max(0.0, self._stagnant_s - 2.0 * beat_s)
        # Sustained suction at a left-heart purse-string entrains air.
        if self.suction and self.chamber != "pa":
            self._suction_s += beat_s
        else:
            self._suction_s = max(0.0, self._suction_s - 0.5 * beat_s)
        if self._suction_s >= AIR_SUCTION_S:
            self._suction_s = 0.0
            self.air_entrained_events += 1
            return True
        return False

    @property
    def flow_lpm(self) -> float:
        return self.mean_flow / ML_S_PER_LPM

    # ------------------------------------------------------------ reporting
    def alarms(self, pump_running: bool) -> list[Alarm]:
        out: list[Alarm] = []
        if self.insertion_remaining_s > 0.0:
            out.append(Alarm(code="lv_vent.inserting", message=f"Surgical vent being placed ({self.label}): {self.insertion_remaining_s:.0f} s.", priority=AlarmPriority.ADVISORY, source="lv_vent"))
            return out
        if self.revision_remaining_s > 0.0:
            out.append(Alarm(code="lv_vent.revision", message=f"Vent line being revised, vent clamped {self.revision_remaining_s:.0f} s.", priority=AlarmPriority.MEDIUM, source="lv_vent"))
            return out
        if self.suction:
            out.append(Alarm(code="lv_vent.suction", message="Vent suction: chamber collapsed on the vent, erratic vent flow. Reduce vent flow (partly clamp) or give volume.", priority=AlarmPriority.HIGH, source="lv_vent"))
        elif pump_running and self.open_pct > 0.0 and self.flow_lpm < LOW_FLOW_ALARM_LPM:
            msg = "Low vent flow: check the vent line for clot or a kink." if self.thrombus > 0.2 else "Low vent flow."
            out.append(Alarm(code="lv_vent.low_flow", message=msg, priority=AlarmPriority.MEDIUM, source="lv_vent"))
        if self.open_pct <= 0.0:
            out.append(Alarm(code="lv_vent.clamped", message="Vent line clamped: stagnant line will clot.", priority=AlarmPriority.ADVISORY, source="lv_vent"))
        return out

    def status(self) -> SurgicalVentStatus:
        return SurgicalVentStatus(
            site=self.site,  # type: ignore[arg-type]
            site_label=self.label,
            chamber=self.chamber,  # type: ignore[arg-type]
            size_fr=self.size_fr,
            open_pct=round(self.open_pct),
            flow_lpm=round(self.flow_lpm, 2),
            flow_min_lpm=round(self.flow_min / ML_S_PER_LPM, 2),
            flow_max_lpm=round(self.flow_max / ML_S_PER_LPM, 2),
            line_pressure=round(self.mean_line_pressure, 1),
            suction=self.suction,
            thrombus=round(self.thrombus, 2),
            inserting_s=round(self.insertion_remaining_s) if self.insertion_remaining_s > 0 else None,
            revision_s=round(self.revision_remaining_s) if self.revision_remaining_s > 0 else None,
            air_entrained_events=self.air_entrained_events,
        )
