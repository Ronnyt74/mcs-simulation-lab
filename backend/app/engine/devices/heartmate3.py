"""HeartMate 3 durable LVAD (LV apex -> ascending aorta), centrifugal maglev pump.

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
  in flow and PI.

Speed/flow/power constants are approximate values for simulation, not
manufacturer data.
"""

from __future__ import annotations

import math
import random

from app.models.telemetry import Alarm, AlarmPriority, HeartMate3Status

ML_S_PER_LPM = 1000.0 / 60.0
REFERENCE_RPM = 5400.0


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
        self.suction_events = 0
        # Instantaneous
        self.speed = speed_rpm
        self.flow = 0.0
        self._flow_filtered = 0.0
        self.power = 0.0
        self.inlet_patency = 1.0
        self._modulated = False
        # Beat stats
        self.mean_flow = 0.0
        self.mean_power = 0.0
        self.pulsatility_index = 0.0
        self._initialised = False
        self._reset_acc()
        self._thrombus_noise = 0.0

    def _reset_acc(self) -> None:
        self._t = 0.0
        self._q = 0.0
        self._p = 0.0
        self._qmin = float("inf")
        self._qmax = float("-inf")

    def set_speed(self, rpm: float, low_speed_limit_rpm: float | None = None) -> None:
        self.speed_set = rpm
        self.low_speed_limit = low_speed_limit_rpm if low_speed_limit_rpm is not None else rpm - 400.0

    def _commanded_speed(self, t: float) -> float:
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
        if self.speed != self.speed_set:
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
        patency = 1.0
        if q > 0.0:
            x = (lv_volume - (lv_v0 + 10.0)) / 20.0
            patency = 1.0 if x >= 1.0 else (0.0 if x <= 0.0 else x * x * (3.0 - 2.0 * x))
            q *= patency
        # Suction detection -> drop to low speed limit for 4 s (interrupts artificial pulse).
        if patency < 0.6 and not self._suction_latched:
            self._suction_latched = True
            self.suction_events += 1
            self._suction_hold_until = t + 4.0
        elif patency > 0.9:
            self._suction_latched = False
        self.inlet_patency = patency
        self.flow = q
        s = self.speed / REFERENCE_RPM
        friction = self.thrombus_burden * (4.0 + self._thrombus_noise)
        self.power = 1.0 + 2.4 * s**3 + 0.0135 * max(q, 0.0) * s * s + friction
        return q

    def accumulate(self, dt: float) -> None:
        self._t += dt
        self._q += dt * self.flow
        self._p += dt * self.power
        self._qmin = min(self._qmin, self.flow)
        self._qmax = max(self._qmax, self.flow)

    def end_beat(self, beat_s: float) -> None:
        """Update displayed values. Like the controller, average over several seconds and
        exclude beats containing artificial-pulse or suction speed changes from PI."""
        if self._t > 0.0:
            a = 1.0 - math.exp(-beat_s / 3.0)
            beat_flow = self._q / self._t
            beat_power = self._p / self._t
            if not self._initialised:
                self.mean_flow, self.mean_power, a = beat_flow, beat_power, 1.0
            self.mean_flow += a * (beat_flow - self.mean_flow)
            self.mean_power += a * (beat_power - self.mean_power)
            if not self._modulated and self._qmax >= self._qmin:
                pi_beat = 10.0 * (self._qmax - self._qmin) / beat_flow if beat_flow > 1.0 else 0.0
                if not self._initialised:
                    self.pulsatility_index = pi_beat
                self.pulsatility_index += a * (pi_beat - self.pulsatility_index)
            self._initialised = True
        # Erratic friction from thrombus (deterministic, seeded).
        self._thrombus_noise = self._rng.uniform(-1.0, 3.0) if self.thrombus_burden > 0 else 0.0
        self._modulated = False
        self._reset_acc()

    @property
    def flow_lpm(self) -> float:
        return self.mean_flow / ML_S_PER_LPM

    @property
    def in_suction_response(self) -> bool:
        return self.speed == self.low_speed_limit and self.speed < self.speed_set

    def alarms(self) -> list[Alarm]:
        out: list[Alarm] = []
        if self.flow_lpm < 2.5:
            out.append(Alarm(code="hm3.low_flow", message="LVAD low flow (<2.5 L/min): assess volume, RV, tamponade, graft.", priority=AlarmPriority.HIGH, source="heartmate3"))
        if self._suction_latched or self.in_suction_response:
            out.append(Alarm(code="hm3.suction", message="Suction event: speed dropped to low speed limit.", priority=AlarmPriority.MEDIUM, source="heartmate3"))
        if self.mean_power > 7.0:
            out.append(Alarm(code="hm3.high_power", message=f"High pump power {self.mean_power:.1f} W: evaluate for pump thrombosis.", priority=AlarmPriority.MEDIUM, source="heartmate3"))
        return out

    def status(self) -> HeartMate3Status:
        return HeartMate3Status(
            speed_set_rpm=self.speed_set,
            speed_rpm=self.speed,
            flow_lpm=round(self.flow_lpm, 2),
            pulsatility_index=round(self.pulsatility_index, 1),
            power_w=round(self.mean_power, 1),
            suction_events=self.suction_events,
            artificial_pulse=self.artificial_pulse,
            low_speed_limit_rpm=self.low_speed_limit,
        )
