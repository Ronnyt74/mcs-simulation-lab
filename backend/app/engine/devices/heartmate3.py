"""Durable LVAD durable LVAD (LV apex -> ascending aorta), centrifugal maglev pump.

* H-Q curve: ``Q = (a * rpm^2 - dP) / (b + R_graft)``; a flat curve, so flow is very
  preload/afterload sensitive and pulsatile with native LV contraction.
* Pulsatility index (PI) = 10 * (Qmax - Qmin) / Qmean over the beat.
* Power (W) rises with speed and flow; pump thrombosis adds friction (high,
  erratic power).
* Artificial pulse: every 2 s speed drops 2000 rpm for 0.15 s then rises 2000 rpm
  above set speed for 0.2 s.
* Suction (low preload): inflow obstruction triggers a speed drop to the low speed
  limit, interrupting the artificial pulse, plus low-flow alarms.
* Outflow graft twist / thrombosis: added outflow resistance -> progressive fall
  in flow and PI, with high, erratic power that does not settle when the speed is
  raised (CLAUDE.md 3.E). Flow barely responds to speed increases.
* PI event: PI deviates >45 % from its slow running average (advisory).
* Driveline / controller: driveline disconnect stops the rotor (no flow, back-flow
  through the pump), red hazard. Battery vs mains power and battery charge.
* Speed ramp study: echo-guided stepwise speed increase (``SpeedRamp``) recording
  flow, PI, power, MAP, LVEDD, aortic valve opening and septal position per step;
  stops on suction and returns to the original speed.

Speed/flow/power constants are approximate values for simulation, not
manufacturer data.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from app.engine.devices.flow_window import FlowWindow
from app.models.telemetry import Alarm, AlarmPriority, HeartMate3Status, HM3Ramp, HM3RampRow, Hemodynamics

ML_S_PER_LPM = 1000.0 / 60.0
REFERENCE_RPM = 5400.0
SUCTION_TAU_S = 3.0
PI_EVENT_DEVIATION = 0.45
PI_EVENT_HOLD_S = 15.0
BATTERY_WH = 85.0  # a pair of batteries, approximate
# Power model: P = base + speed term + flow term + friction (thrombus / obstructed graft).
POWER_BASE_W = 1.0
POWER_SPEED_W = 2.4
POWER_PER_ML_S = 0.0135
# The controller has no flow probe: it derives the flow it displays from motor power and speed,
# assuming a clean rotor. Friction from a thrombosed rotor or an obstructed graft is therefore read
# as if it were flow, so the displayed number can RISE while effective pump output falls (the
# high-power / "increased flow" trap). Real controllers bound the estimate, so the over-read here is
# capped - an approximate behaviour for teaching, not a manufacturer algorithm.
MAX_FLOW_OVERREAD_LPM = 2.0
RAMP_START_RPM = 4800.0
RAMP_STEP_RPM = 200.0
RAMP_MAX_RPM = 6200.0
RAMP_DWELL_S = 12.0  # simulated dwell per step (clinically ~2 min; compressed for drills)


def lvedd_cm(lvedv_ml: float) -> float:
    """Invert the Teichholz formula V = 7 D^3 / (2.4 + D) to get a schematic LVEDD (cm)."""
    lo, hi = 1.0, 12.0
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if 7.0 * mid**3 / (2.4 + mid) < lvedv_ml:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def septal_position(h: Hemodynamics) -> str:
    if h.cvp > h.lvedp + 2.0:
        return "bowed into LV"
    if h.lvedp > h.cvp + 12.0:
        return "bowed into RV"
    return "midline"


@dataclass
class SpeedRamp:
    original_speed: float
    original_low: float
    started_t: float
    speeds: list[float] = field(default_factory=list)
    index: int = 0
    step_started_t: float = 0.0
    suction_at_step_start: int = 0
    rows: list[HM3RampRow] = field(default_factory=list)
    state: str = "running"  # running | complete | stopped_suction | aborted
    interpretation: str | None = None

    def snapshot(self) -> HM3Ramp:
        return HM3Ramp(
            state=self.state,
            step=self.index + 1 if self.state == "running" else len(self.rows),
            steps=len(self.speeds),
            target_rpm=self.speeds[self.index] if self.state == "running" else None,
            rows=list(self.rows),
            interpretation=self.interpretation,
        )

    def interpret(self) -> str:
        r = self.rows
        if not r:
            return "Ramp aborted before the first step was recorded."
        if self.state == "stopped_suction":
            return (
                f"Suction at {r[-1].rpm:.0f} rpm with a small LV: preload-limited pump (hypovolaemia, RV failure or "
                "tamponade). Do not raise the speed; treat preload and the RV, look for an effusion."
            )
        d_lvedd = r[0].lvedd_cm - r[-1].lvedd_cm
        d_flow = r[-1].flow_lpm - r[0].flow_lpm
        # Obstruction: the LV does not get smaller with speed and flow rises little (high resistance).
        if d_lvedd < 0.2 or (d_lvedd < 0.4 and d_flow < 1.5):
            return (
                f"LV size (LVEDD change {d_lvedd:.1f} cm) and flow (+{d_flow:.1f} L/min) barely change with speed: "
                "consistent with outflow graft obstruction or pump thrombosis. Escalate for imaging (CT angiography) and surgical/VAD review."
            )
        return (
            f"LV decompresses normally with speed (LVEDD falls {d_lvedd:.1f} cm, flow +{d_flow:.1f} L/min): no obstruction. "
            "Choose the speed with a midline septum and intermittent aortic valve opening."
        )


class HeartMate3:
    def __init__(self, speed_rpm: float = 5400.0, low_speed_limit_rpm: float | None = None, seed: int = 3) -> None:
        self.speed_set = speed_rpm
        self.low_speed_limit = low_speed_limit_rpm if low_speed_limit_rpm is not None else speed_rpm - 400.0
        self.head_coeff = 160.0 / REFERENCE_RPM**2  # ~160 mmHg shut-off head at 5400 rpm
        self.slope = 1.0  # mmHg per mL/s (~5 L/min at 75 mmHg differential, 5400 rpm)
        self.artificial_pulse = True
        self.outflow_obstruction = 0.0  # graft twist/kink severity, 0-1
        self.thrombus_burden = 0.0  # 0-1
        self._rng = random.Random(seed)
        self._suction_hold_until = -1.0
        self._suction_latched = False
        self.recent_flow = FlowWindow()
        self.suction_events = 0
        # Instantaneous
        self.speed = speed_rpm
        self.flow = 0.0
        self._flow_filtered = 0.0
        self.power = 0.0
        self.inlet_patency = 1.0
        self._lv_vol_slow = 120.0
        self._modulated = False
        self._beat_speed: float | None = None
        # Beat stats
        self.mean_flow = 0.0
        self.mean_power = 0.0
        self.pulsatility_index = 0.0
        self._initialised = False
        self.mean_estimated_flow = 0.0
        self._beat_flow_estimate = 0.0
        self._reset_acc()
        self._thrombus_noise = 0.0
        # Alarms / controller
        self.low_flow_threshold = 2.5
        self.driveline_connected = True
        self.power_source = "mains"
        self.battery_pct = 100.0
        self._clock = 0.0
        self._pi_ref: float | None = None
        self._pi_event_until = -1.0
        self.pi_events = 0
        self.ramp: SpeedRamp | None = None

    def _reset_acc(self) -> None:
        self._t = 0.0
        self._q = 0.0
        self._p = 0.0
        self._p_noflow = 0.0  # power the motor would draw at this speed with no flow and a clean rotor
        self._s2 = 0.0  # time average of (speed / reference)^2, the flow term's coefficient
        self._qmin = float("inf")
        self._qmax = float("-inf")

    def set_speed(self, rpm: float, low_speed_limit_rpm: float | None = None) -> None:
        self.speed_set = rpm
        self.low_speed_limit = low_speed_limit_rpm if low_speed_limit_rpm is not None else rpm - 400.0

    def _commanded_speed(self, t: float) -> float:
        if not self.driveline_connected:
            return 0.0
        if t < self._suction_hold_until:
            return self.low_speed_limit
        if self.artificial_pulse:
            phase = t % 2.0
            if phase < 0.15:
                return self.speed_set - 2000.0
            if phase < 0.35:
                return self.speed_set + 2000.0
        return self.speed_set

    def compute_flow(self, p_lv: float, p_ao: float, lv_volume: float, lv_v0: float, t: float) -> float:
        self.speed = self._commanded_speed(t)
        head = self.head_coeff * self.speed**2
        # Exclude beats with a speed *change* (artificial pulse, suction drop/recovery) from PI;
        # a beat held entirely at the low speed limit still counts.
        if self._beat_speed is None:
            self._beat_speed = self.speed
        elif self.speed != self._beat_speed:
            self._modulated = True
        r_extra = 2.5 * self.outflow_obstruction + 1.2 * self.thrombus_burden
        q = (head - (p_ao - p_lv)) / (self.slope + r_extra)
        # A kinked graft / thrombus with compliant pump-graft segment upstream damps pulsatile flow.
        damping = 0.25 * max(self.outflow_obstruction, self.thrombus_burden)
        if damping > 0.0:
            self._flow_filtered += (q - self._flow_filtered) * min(1.0, 0.0005 / damping)
            q = self._flow_filtered
        else:
            self._flow_filtered = q
        def smooth(v: float) -> float:
            x = (v - (lv_v0 + 10.0)) / 20.0
            return 1.0 if x >= 1.0 else (0.0 if x <= 0.0 else x * x * (3.0 - 2.0 * x))

        # Inlet obstruction: the controller sees the wall/septum touch the inflow cannula within a
        # beat (suction detection uses the instantaneous cavity), but sustained flow limitation
        # follows the LV cavity over seconds, so a preload-limited pump runs at low flow with low
        # PI instead of clipping every beat to zero.
        self._lv_vol_slow += (lv_volume - self._lv_vol_slow) * min(1.0, 0.0005 / SUCTION_TAU_S)
        patency = smooth(self._lv_vol_slow) if q > 0.0 else 1.0
        q *= patency
        touch = smooth(lv_volume) if q > 0.0 else 1.0
        # Suction detection -> drop to low speed limit for 4 s (interrupts artificial pulse).
        if touch < 0.6 and not self._suction_latched:
            self._suction_latched = True
            self.suction_events += 1
            self._suction_hold_until = t + 4.0
        elif touch > 0.9:
            self._suction_latched = False
        self.inlet_patency = patency
        self.flow = q
        s = self.speed / REFERENCE_RPM
        # Thrombus (rotor friction) and an obstructed outflow both give high, erratic power.
        friction = (self.thrombus_burden * 4.0 + self.outflow_obstruction * 2.5) * (1.0 + 0.4 * self._thrombus_noise)
        self.power = (0.0 if self.speed <= 0.0
                      else POWER_BASE_W + POWER_SPEED_W * s**3 + POWER_PER_ML_S * max(q, 0.0) * s * s + friction)
        return q

    def accumulate(self, dt: float) -> None:
        if self.power_source == "batteries":
            self.battery_pct = max(0.0, self.battery_pct - self.power * dt / (BATTERY_WH * 36.0))
        self._t += dt
        self._q += dt * self.flow
        self._p += dt * self.power
        s = self.speed / REFERENCE_RPM
        self._p_noflow += dt * (POWER_BASE_W + POWER_SPEED_W * s**3 if self.speed > 0.0 else 0.0)
        self._s2 += dt * s * s
        self._qmin = min(self._qmin, self.flow)
        self._qmax = max(self._qmax, self.flow)

    def end_beat(self, beat_s: float) -> None:
        """Update displayed values. Like the controller, average over several seconds and
        exclude beats containing artificial-pulse or suction speed changes from PI."""
        if self._t > 0.0:
            a = 1.0 - math.exp(-beat_s / 3.0)
            beat_flow = self._q / self._t
            beat_power = self._p / self._t
            self._beat_flow_estimate = self._flow_estimate(beat_power, self._p_noflow / self._t, self._s2 / self._t)
            if not self._initialised:
                self.mean_flow, self.mean_power, a = beat_flow, beat_power, 1.0
                self.mean_estimated_flow = self._beat_flow_estimate
            self.mean_flow += a * (beat_flow - self.mean_flow)
            self.mean_power += a * (beat_power - self.mean_power)
            self.mean_estimated_flow += a * (self._beat_flow_estimate - self.mean_estimated_flow)
            if not self._modulated and self._qmax >= self._qmin:
                pi_beat = 10.0 * (self._qmax - self._qmin) / beat_flow if beat_flow > 1.0 else 0.0
                if not self._initialised:
                    self.pulsatility_index = pi_beat
                self.pulsatility_index += a * (pi_beat - self.pulsatility_index)
            self._initialised = True
            self.recent_flow.push(self._t, self.mean_estimated_flow)  # what the controller displays
        self._clock += beat_s
        self._update_pi_event(beat_s)
        # Erratic friction from thrombus / obstruction (deterministic, seeded).
        erratic = self.thrombus_burden > 0 or self.outflow_obstruction > 0
        self._thrombus_noise = self._rng.uniform(-1.0, 3.0) if erratic else 0.0
        self._modulated = False
        self._beat_speed = None
        self._reset_acc()

    def _update_pi_event(self, beat_s: float) -> None:
        pi = self.pulsatility_index
        if self._pi_ref is None or self._clock < 10.0:
            self._pi_ref = pi
            return
        if self._pi_ref > 0.3 and abs(pi - self._pi_ref) / self._pi_ref > PI_EVENT_DEVIATION:
            if self._clock >= self._pi_event_until:
                self.pi_events += 1
            self._pi_event_until = self._clock + PI_EVENT_HOLD_S
        self._pi_ref += (1.0 - math.exp(-beat_s / 60.0)) * (pi - self._pi_ref)

    @property
    def pi_event(self) -> bool:
        return self._clock < self._pi_event_until

    # ------------------------------------------------------------ speed ramp
    def start_ramp(self, t: float) -> None:
        if not self.driveline_connected:
            raise ValueError("Driveline disconnected: reconnect before a ramp study")
        if self.ramp is not None and self.ramp.state == "running":
            raise ValueError("A speed ramp is already running")
        speeds = []
        rpm = RAMP_START_RPM
        while rpm <= RAMP_MAX_RPM + 1e-6:
            speeds.append(rpm)
            rpm += RAMP_STEP_RPM
        self.ramp = SpeedRamp(self.speed_set, self.low_speed_limit, t, speeds, 0, t, self.suction_events)
        self.set_speed(speeds[0], speeds[0] - RAMP_STEP_RPM)

    def abort_ramp(self) -> None:
        if self.ramp is None or self.ramp.state != "running":
            raise ValueError("No speed ramp running")
        self._finish_ramp("aborted")

    def _finish_ramp(self, state: str) -> None:
        r = self.ramp
        assert r is not None
        r.state = state
        r.interpretation = r.interpret()
        self.set_speed(r.original_speed, r.original_low)

    def ramp_tick(self, t: float, h: Hemodynamics | None) -> None:
        """Called once per beat: record the step at the end of its dwell, then advance."""
        r = self.ramp
        if r is None or r.state != "running" or h is None:
            return
        suction = self.suction_events > r.suction_at_step_start
        if t - r.step_started_t < RAMP_DWELL_S and not suction:
            return
        r.rows.append(
            HM3RampRow(
                rpm=r.speeds[r.index],
                flow_lpm=round(self.flow_lpm, 2),
                pulsatility_index=round(self.pulsatility_index, 1),
                power_w=round(self.mean_power, 1),
                map_mmhg=round(h.mean_arterial_pressure, 0),
                lvedd_cm=round(lvedd_cm(h.lvedv), 1),
                aortic_valve_open_ms=round(h.aortic_valve_open_ms, 0),
                septum=septal_position(h),
                suction=suction,
            )
        )
        if suction:
            self._finish_ramp("stopped_suction")
            return
        if r.index + 1 >= len(r.speeds):
            self._finish_ramp("complete")
            return
        r.index += 1
        r.step_started_t = t
        r.suction_at_step_start = self.suction_events
        self.set_speed(r.speeds[r.index], r.speeds[0] - RAMP_STEP_RPM)

    @property
    def flow_lpm(self) -> float:
        return self.mean_flow / ML_S_PER_LPM

    def _flow_estimate(self, power: float, power_no_flow: float, s2: float) -> float:
        """Invert the power model for flow (L/min), as a controller without a flow probe must.

        ``power_no_flow`` and ``s2`` are this beat's averages of the speed-dependent terms, so with a
        clean rotor the inversion returns the true flow even through the artificial-pulse speed
        changes. Friction from a thrombosed rotor or an obstructed graft is not in the model, so it
        is attributed to flow and the estimate over-reads.
        """
        if self.speed <= 0.0 or s2 <= 0.0:
            return 0.0
        q_ml_s = (power - power_no_flow) / (POWER_PER_ML_S * s2)
        est = max(0.0, q_ml_s / ML_S_PER_LPM)
        return min(est, max(self.flow, 0.0) / ML_S_PER_LPM + MAX_FLOW_OVERREAD_LPM)

    @property
    def estimated_flow_lpm(self) -> float:
        """The flow the controller displays: inferred from motor power and speed, not measured."""
        return self.mean_estimated_flow

    @property
    def in_suction_response(self) -> bool:
        return self.speed == self.low_speed_limit and self.speed < self.speed_set

    def alarms(self) -> list[Alarm]:
        out: list[Alarm] = []
        if not self.driveline_connected:
            out.append(Alarm(code="hm3.driveline_disconnected", message="Driveline disconnected: pump stopped.", priority=AlarmPriority.HIGH, source="heartmate3"))
        if self.flow_lpm < self.low_flow_threshold:
            out.append(Alarm(code="hm3.low_flow", message=f"LVAD low flow (<{self.low_flow_threshold:g} L/min).", priority=AlarmPriority.HIGH, source="heartmate3"))
        if self.pi_event:
            out.append(Alarm(code="hm3.pi_event", message="PI event.", priority=AlarmPriority.ADVISORY, source="heartmate3"))
        if self.power_source == "batteries" and self.battery_pct < 15.0:
            out.append(Alarm(code="hm3.low_battery", message=f"Low battery {self.battery_pct:.0f}%.", priority=AlarmPriority.MEDIUM, source="heartmate3"))
        if self._suction_latched or self.in_suction_response:
            out.append(Alarm(code="hm3.suction", message="Suction event: speed dropped to low speed limit.", priority=AlarmPriority.MEDIUM, source="heartmate3"))
        if self.mean_power > 7.0:
            out.append(Alarm(code="hm3.high_power", message=f"High pump power {self.mean_power:.1f} W.", priority=AlarmPriority.MEDIUM, source="heartmate3"))
        return out

    def status(self) -> HeartMate3Status:
        return HeartMate3Status(
            speed_set_rpm=self.speed_set,
            speed_rpm=self.speed,
            flow_lpm=round(self.flow_lpm, 2),
            estimated_flow_lpm=round(self.estimated_flow_lpm, 2),
            pulsatility_index=round(self.pulsatility_index, 1),
            power_w=round(self.mean_power, 1),
            suction_events=self.suction_events,
            artificial_pulse=self.artificial_pulse,
            low_speed_limit_rpm=self.low_speed_limit,
            low_flow_alarm_lpm=self.low_flow_threshold,
            pi_event=self.pi_event,
            driveline_connected=self.driveline_connected,
            power_source=self.power_source,
            battery_pct=round(self.battery_pct, 1),
            ramp=self.ramp.snapshot() if self.ramp is not None else None,
        )
