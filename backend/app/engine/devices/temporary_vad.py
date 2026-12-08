"""Temporary extracorporeal centrifugal VAD (short-term surgical or percutaneous support).

Two configurations share one pump model:

* **RVAD** (right atrium -> pulmonary artery). Percutaneous dual-lumen cannula placed from the
  right internal jugular vein (``RVAD_Dual_Lumen``: inflow ports in the RA, outflow tip in the
  main PA) or surgical RA/PA cannulae. If the outflow tip falls back into the RV outflow tract
  the pump delivers into the RV instead of the PA (``outlet_in_rv``).
* **LVAD** (left atrium or LV apex -> ascending aorta), surgical cannulae.

Both may run at once (temporary BiVAD). The pump has a flat H-Q curve,

    Q = (a * rpm^2 - (P_out - P_in)) / (b + R_cannulae + R_thrombus)

so flow is very preload and afterload sensitive. The pump is non-occlusive: stopped (power
failure, no hand crank) it lets blood run backwards from the outflow vessel to the inlet chamber.

* Inlet suction / chatter: when the inlet chamber empties towards its collapse volume
  (hypovolaemia, bleeding, tamponade, a pump set faster than the chamber can fill) the inlet
  is obstructed, flow falls and becomes erratic ("line chatter"), and inlet pressure goes very
  negative. Treated by reducing the speed and giving volume.
* Circuit thrombus raises resistance (flow falls at the same speed).
* Power failure stops the pump until power is restored or the hand crank is used (fixed
  2500 rpm, no flow display alarms).

Speed / flow / pressure constants are approximate values for simulation, not manufacturer data.
"""

from __future__ import annotations

from app.models.telemetry import Alarm, AlarmPriority, TemporaryVADStatus

ML_S_PER_LPM = 1000.0 / 60.0
HEAD_COEFF = 300.0 / 4000.0**2  # ~300 mmHg shut-off head at 4000 rpm
PUMP_SLOPE = 0.6  # mmHg per mL/s, pump alone
CANNULA_R = {"RVAD": 1.8, "LVAD": 1.0}  # dual-lumen RA/PA cannula is the narrower path
HAND_CRANK_RPM = 2500.0
INLET_TAU_S = 2.0
MAX_RPM = 5500.0


def _smooth(x: float) -> float:
    return 1.0 if x >= 1.0 else (0.0 if x <= 0.0 else x * x * (3.0 - 2.0 * x))


class TemporaryVAD:
    def __init__(self, config: str = "LVAD", speed_rpm: float = 3200.0, inflow_site: str | None = None) -> None:
        if config not in ("RVAD", "LVAD"):
            raise ValueError("config must be RVAD or LVAD")
        self.config = config
        self.inflow_site = inflow_site or ("ra" if config == "RVAD" else "la")
        if self.config == "LVAD" and self.inflow_site not in ("la", "lv"):
            raise ValueError("LVAD inflow must be la or lv")
        self.cannula = "RVAD_Dual_Lumen" if config == "RVAD" else ("LA_to_aorta" if self.inflow_site == "la" else "LV_apex_to_aorta")
        self.speed_set = 0.0
        self.set_speed(speed_rpm)
        self.low_flow_alarm_lpm = 2.0 if config == "RVAD" else 2.5
        self.position = "correct"  # RVAD: correct | outlet_in_rv
        self.thrombus = 0.0  # 0-1 circuit thrombus
        self.powered = True
        self.hand_crank = False
        # Instantaneous
        self.speed = self.speed_set
        self.flow = 0.0
        self.inlet_pressure = 0.0
        self.outlet_pressure = 0.0
        self.inlet_patency = 1.0
        self._vol_slow: float | None = None
        # Beat-averaged display values
        self.mean_flow = 0.0
        self.mean_inlet_pressure = 0.0
        self.mean_outlet_pressure = 0.0
        self.flow_min = 0.0
        self.flow_max = 0.0
        self.chatter = False
        self.suction_events = 0
        self._chatter_latched = False
        self._reset_acc()

    def _reset_acc(self) -> None:
        self._t = 0.0
        self._q = 0.0
        self._pin = 0.0
        self._pout = 0.0
        self._qmin = float("inf")
        self._qmax = float("-inf")
        self._obstructed_t = 0.0

    # --------------------------------------------------------------- controls
    def set_speed(self, rpm: float) -> None:
        if not 0.0 <= rpm <= MAX_RPM:
            raise ValueError(f"Speed must be 0-{MAX_RPM:.0f} rpm")
        self.speed_set = rpm

    @property
    def tag(self) -> str:
        return "rvad" if self.config == "RVAD" else "temp_lvad"

    @property
    def label(self) -> str:
        return "Temporary RVAD" if self.config == "RVAD" else "Temporary LVAD"

    @property
    def running_speed(self) -> float:
        if self.hand_crank:
            return HAND_CRANK_RPM
        return self.speed_set if self.powered else 0.0

    # ---------------------------------------------------------------- physics
    def compute_flow(self, p_in: float, p_out: float, inlet_volume: float, inlet_v0: float, dt: float) -> float:
        """Flow from the inlet chamber to the outlet vessel (mL/s; negative = backflow)."""
        self.speed = self.running_speed
        head = HEAD_COEFF * self.speed**2
        r = PUMP_SLOPE + CANNULA_R[self.config] + 4.0 * self.thrombus
        q = (head - (p_out - p_in)) / r
        # The inlet collapses when the chamber empties. Sustained limitation follows the chamber over
        # ~2 s (a preload-limited pump runs at low flow); the instantaneous chamber volume gives the
        # beat-to-beat chatter seen on the flow trace.
        if self._vol_slow is None:
            self._vol_slow = inlet_volume
        self._vol_slow += (inlet_volume - self._vol_slow) * min(1.0, dt / INLET_TAU_S)
        if q > 0.0:
            # The atrial wall's own collapse (steeply negative pressure below its unstressed volume)
            # already limits drainage; the inlet obstruction adds on top and never fully stops flow.
            collapse = inlet_v0
            sustained = 0.2 + 0.8 * _smooth((self._vol_slow - collapse) / 15.0)
            touch = _smooth((inlet_volume - collapse) / 10.0)
            patency = sustained * (0.6 + 0.4 * touch)
            q *= patency
        else:
            patency = 1.0
        self.inlet_patency = patency
        self.flow = q
        # Pressure at the pump inlet: chamber pressure minus the drop across the inflow cannula and
        # the obstructed inlet (very negative during suction).
        r_in = 0.5 * CANNULA_R[self.config]
        self.inlet_pressure = p_in - r_in * max(q, 0.0) - 120.0 * (1.0 - patency) * (self.speed / 3000.0) ** 2
        self.outlet_pressure = p_out + 0.5 * CANNULA_R[self.config] * q
        return q

    def accumulate(self, dt: float) -> None:
        self._t += dt
        self._q += dt * self.flow
        self._pin += dt * self.inlet_pressure
        self._pout += dt * self.outlet_pressure
        self._qmin = min(self._qmin, self.flow)
        self._qmax = max(self._qmax, self.flow)
        if self.inlet_patency < 0.7:
            self._obstructed_t += dt

    def end_beat(self) -> None:
        if self._t > 0.0:
            self.mean_flow = self._q / self._t
            self.mean_inlet_pressure = self._pin / self._t
            self.mean_outlet_pressure = self._pout / self._t
            self.flow_min = self._qmin
            self.flow_max = self._qmax
            chatter = self._obstructed_t / self._t > 0.05
            if chatter and not self._chatter_latched:
                self.suction_events += 1
            self._chatter_latched = chatter
            self.chatter = chatter
        self._reset_acc()

    # -------------------------------------------------------------- reporting
    @property
    def flow_lpm(self) -> float:
        return self.mean_flow / ML_S_PER_LPM

    @property
    def delivers_to_pa(self) -> bool:
        return self.config == "RVAD" and self.position == "correct"

    def alarms(self) -> list[Alarm]:
        out: list[Alarm] = []
        src = self.tag
        if not self.powered and not self.hand_crank:
            out.append(Alarm(code=f"{src}.power_failure", message=f"{self.label} stopped (power failure): backflow through the pump. Restore power or hand crank now, clamp if neither.", priority=AlarmPriority.HIGH, source=src))
        elif self.hand_crank:
            out.append(Alarm(code=f"{src}.hand_crank", message=f"{self.label} on hand crank: restore console power.", priority=AlarmPriority.MEDIUM, source=src))
        if self.chatter:
            where = "right atrium" if self.inflow_site == "ra" else ("left atrium" if self.inflow_site == "la" else "LV")
            out.append(Alarm(code=f"{src}.suction", message=f"{self.label} inlet suction / line chatter: {where} underfilled. Reduce speed, give volume, look for bleeding or tamponade.", priority=AlarmPriority.HIGH, source=src))
        if self.mean_inlet_pressure < -50.0 and not self.chatter:
            out.append(Alarm(code=f"{src}.inlet_pressure_low", message=f"{self.label} inlet pressure {self.mean_inlet_pressure:.0f} mmHg: preload limited.", priority=AlarmPriority.MEDIUM, source=src))
        if self.powered and self.flow_lpm < self.low_flow_alarm_lpm:
            out.append(Alarm(code=f"{src}.low_flow", message=f"{self.label} flow {self.flow_lpm:.1f} L/min below alarm limit {self.low_flow_alarm_lpm:g}.", priority=AlarmPriority.MEDIUM, source=src))
        if self.position == "outlet_in_rv":
            out.append(Alarm(code=f"{src}.position", message="RVAD outflow not in the PA (fallen back into the RV): check cannula depth on imaging and reposition.", priority=AlarmPriority.HIGH, source=src))
        if self.thrombus >= 0.3:
            out.append(Alarm(code=f"{src}.circuit_thrombus", message=f"{self.label} flow falling at constant speed: inspect circuit for thrombus, check anticoagulation.", priority=AlarmPriority.MEDIUM, source=src))
        return out

    def status(self) -> TemporaryVADStatus:
        return TemporaryVADStatus(
            config=self.config,  # type: ignore[arg-type]
            cannula=self.cannula,
            inflow_site=self.inflow_site,
            speed_set_rpm=self.speed_set,
            speed_rpm=self.speed,
            flow_lpm=round(self.flow_lpm, 2),
            flow_min_lpm=round(self.flow_min / ML_S_PER_LPM, 2),
            flow_max_lpm=round(self.flow_max / ML_S_PER_LPM, 2),
            inlet_pressure_mmhg=round(self.mean_inlet_pressure, 0),
            outlet_pressure_mmhg=round(self.mean_outlet_pressure, 0),
            low_flow_alarm_lpm=self.low_flow_alarm_lpm,
            chatter=self.chatter,
            suction_events=self.suction_events,
            position=self.position,
            powered=self.powered,
            hand_crank=self.hand_crank,
            thrombus=round(self.thrombus, 2),
        )
