"""Intra-aortic balloon pump (descending thoracic aorta).

The balloon is a volume displacer inside the systemic arterial compartment, so its
effect on pressure, valve timing and LV ejection comes out of the circulation
physics rather than from drawn waveforms:

* Correct timing: inflate at the dicrotic notch (aortic valve closure, measured
  from the previous beat), deflate just before the next systolic upstroke. This
  augments diastolic pressure and lowers the assisted end-diastolic aortic
  pressure (afterload reduction).
* Early inflation: inflates during ejection -> premature aortic valve closure,
  lower stroke volume, higher LVEDP.
* Late inflation: diastolic augmentation blunted.
* Early deflation: pressure falls back to baseline before systole -> no afterload
  reduction (and retrograde coronary flow risk).
* Late deflation: balloon still inflated as the LV ejects -> higher assisted
  systolic pressure and afterload.
* Helium leak / blood in the gas line: loss of shuttle gas drops the augmentation
  plateau and raises a high-priority alarm; once the console detects gas loss it
  stops pumping (no augmentation) and will not resume until the balloon is removed.
* Trigger: ECG (R wave) or arterial pressure upstroke. ECG trigger is lost when the
  lead is off; pressure trigger is lost when the arterial pulse pressure is too
  small to detect (e.g. a non-pulsatile patient on full VA-ECMO). No trigger, no
  inflation, red "trigger lost" alarm.
* Augmentation volume (10-100 %) sets how much helium is shuttled per inflation.
* Position: the balloon tip belongs just distal to the left subclavian artery origin, with the body
  of the balloon in the descending thoracic aorta. A catheter that migrates proximally sits in the
  arch (left subclavian / arch vessel obstruction: a diminished left radial pulse and a cooler left
  hand) and one that migrates distally sits across the visceral and renal segment (renal
  hypoperfusion, oliguria). Either way the balloon still cycles correctly, and either way it
  displaces blood less effectively than it does in the descending aorta, so augmentation falls while
  the timing stays right. The console cannot see position; the external depth marking changes.
* Balloon size: the balloon is a volume displacer, so what it achieves depends on the volume it
  displaces relative to the aorta it displaces it in. An undersized balloon in a large aorta gives
  both weak augmentation and weak presystolic unloading (the aortic size itself is a patient
  property - the arterial compliance in :mod:`app.engine.circulation`).

Arterial waveform landmarks reported per beat: unassisted systole, dicrotic notch,
diastolic augmentation peak, balloon-assisted aortic end-diastolic pressure (BAEDP)
and assisted systole.

Balloon (shuttle gas) pressure for the console trace is derived from the same state:
when inflated the thin balloon wall transmits aortic pressure (plateau), the fast
helium shuttle adds an inflation overshoot and a deflation undershoot, and a partly
filled balloon (helium leak) shows a lower plateau.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.models.telemetry import Alarm, AlarmPriority, IABPStatus

DEFLATION_LEAD_S = 0.07  # deflation starts this long before the systolic upstroke (~3 time constants)
BALLOON_BASELINE_MMHG = -5.0  # deflated, slight vacuum on the shuttle gas
SHUTTLE_OVERSHOOT_MMHG_S_PER_ML = 0.05  # inflation overshoot / deflation undershoot per mL/s
SHUTTLE_LAG_S = 0.03  # gas transit lag: the overshoot peaks as the balloon reaches full volume
# Dynamic part of the balloon's pressure effect. The displaced blood does not just sit in the aorta: it
# is accelerated away from the balloon and runs off to the periphery, so augmented pressure peaks early
# and slopes down through diastole, and when the balloon collapses it leaves an aorta that has already
# given that blood up. Assisted end-diastole therefore falls below the unassisted level. It is a
# high-pass of balloon volume: zero on average, so it moves no blood and does not shift MAP by itself.
RUNOFF_GAIN = 0.6
RUNOFF_TAU_S = 0.15
RUNOFF_FULL_MAP = 80.0  # mmHg: below this a slack aorta gives a smaller swing (poor augmentation in hypotension)
UPSTROKE_RISE_MMHG = 1.0  # the trace has turned up from its trough: end-diastole is behind us
#: Share of its displacement the balloon still delivers from a migrated position (the arch and the
#: visceral segment are not the straight descending thoracic aorta it is designed to sit in).
POSITION_EFFICIENCY = {"correct": 1.0, "proximal": 0.62, "distal": 0.70}
#: Share of renal arterial inflow a balloon lying across the visceral segment obstructs.
RENAL_OBSTRUCTION_DISTAL = 0.45
GAS_LOSS_ALARM_FRACTION = 0.9  # helium below this fraction of nominal: leak alarm
GAS_LOSS_STOP_FRACTION = 0.8  # console stops pumping (gas loss detected)
PRESSURE_TRIGGER_MIN_PP = 8.0  # mmHg: below this the pressure trigger cannot find the upstroke
# Landmarks come from the last few beats only: enough to hold an assisted and an unassisted beat at 1:3,
# short enough that the unassisted numbers go blank soon after a switch to 1:1.
RECENT_BEATS = 5
OFFSET_LIMIT_MS = 100.0  # console timing adjustment range around each landmark


@dataclass
class _BeatRecord:
    assisted_diastole: bool  # balloon inflated in this beat's diastole
    assisted_systole: bool  # balloon deflated just before this beat's systole
    systolic: float
    end_diastolic: float
    diastolic_peak: float
    notch: float | None = None
    final: bool = False  # end-diastolic value settled (measured at the next beat's upstroke)


class IABP:
    def __init__(self, balloon_volume_ml: float = 40.0, ratio: int = 1) -> None:
        self.nominal_volume = balloon_volume_ml
        self.helium_volume = balloon_volume_ml
        self.helium_leak_ml_per_s = 0.0
        self.ratio = ratio
        self.pumping = True
        self.trigger = "ecg"  # "ecg" | "pressure"
        self.augmentation_pct = 100
        self.ecg_lead_off = False  # fault: ECG trigger signal lost
        self.trigger_lost = False
        self.gas_loss = False  # latched once the console detects helium loss
        self.blood_in_gas_line = False  # membrane rupture: blood tracks back up the shuttle-gas line
        self.position = "correct"  # "correct" | "proximal" (arch) | "distal" (visceral/renal segment)
        self.depth_change_cm = 0.0  # external marking vs the documented insertion depth (+ = pulled back)
        self._last_pulse_pressure: float | None = None
        self._notch_p: float | None = None
        self._prev_t_in_beat = 0.0
        self._upstroke_seen = False
        self._pre_min = float("inf")
        self.inflate_offset_s = 0.0  # relative to the dicrotic notch (negative = early)
        self.deflate_offset_s = 0.0  # relative to ideal deflation (positive = late)
        self.volume = 0.0
        self.balloon_pressure = BALLOON_BASELINE_MMHG
        self._dvdt = 0.0
        self._runoff = 0.0  # mL, transient part of the displacement (see RUNOFF_GAIN)
        self._mean_p = RUNOFF_FULL_MAP  # running mean aortic pressure
        self.tau = 0.025  # inflation/deflation time constant, s
        self._windows: list[tuple[float, float]] = []
        self._notch_phase = 0.30  # last measured aortic valve closure time within the beat
        self._upstroke_phase = 0.06  # last measured aortic valve opening (systolic upstroke) within the beat
        self._beat_counter = 0
        self.records: list[_BeatRecord] = []
        # Within-beat tracking
        self._sys_peak = float("-inf")
        self._dia_peak = float("-inf")
        self._last_p = 0.0
        self._inflated_this_beat = False
        self._assisted_systole = False

    # --------------------------------------------------------------- timing
    def set_timing(self, inflate_offset_ms: float | None = None, deflate_offset_ms: float | None = None) -> None:
        if inflate_offset_ms is not None:
            self.inflate_offset_s = inflate_offset_ms / 1000.0
        if deflate_offset_ms is not None:
            self.deflate_offset_s = deflate_offset_ms / 1000.0

    def set_pumping(self, pumping: bool) -> None:
        if pumping and self.gas_loss:
            raise ValueError("Gas loss detected: the balloon cannot pump; remove or replace it")
        self.pumping = pumping

    def set_trigger(self, trigger: str) -> None:
        if trigger not in ("ecg", "pressure"):
            raise ValueError(trigger)
        self.trigger = trigger

    def exchange_balloon(self, balloon_volume_ml: float) -> None:
        """Swap the balloon for one of a different displacement volume (a procedural act,
        not a console setting): new balloon, new gas, no leak."""
        if balloon_volume_ml <= 0.0:
            raise ValueError("balloon volume must be positive")
        self.nominal_volume = float(balloon_volume_ml)
        self.helium_volume = float(balloon_volume_ml)
        self.helium_leak_ml_per_s = 0.0
        self.gas_loss = False
        self.blood_in_gas_line = False

    def set_position(self, position: str, depth_change_cm: float | None = None) -> None:
        """Where the catheter is sitting. Repositioning is a procedural act, not a console setting."""
        if position not in POSITION_EFFICIENCY:
            raise ValueError(position)
        self.position = position
        if depth_change_cm is not None:
            self.depth_change_cm = depth_change_cm
        elif position == "correct":
            self.depth_change_cm = 0.0
        else:
            self.depth_change_cm = 4.0 if position == "proximal" else -4.0

    @property
    def left_subclavian_obstruction(self) -> bool:
        """Proximal migration: the balloon reaches the arch vessels (left arm first)."""
        return self.position == "proximal"

    @property
    def renal_obstruction(self) -> float:
        return RENAL_OBSTRUCTION_DISTAL if self.position == "distal" else 0.0

    def set_augmentation(self, pct: int) -> None:
        self.augmentation_pct = max(10, min(100, int(pct)))

    def _trigger_available(self) -> bool:
        if self.trigger == "ecg":
            return not self.ecg_lead_off
        pp = self._last_pulse_pressure
        return pp is None or pp >= PRESSURE_TRIGGER_MIN_PP

    def on_beat_start(
        self,
        t_now: float,
        period: float,
        measured_notch_phase: float | None,
        pulse_pressure: float | None = None,
        measured_upstroke_phase: float | None = None,
    ) -> None:
        """Schedule this beat's inflation window from the previous beat's landmarks: inflate at the
        dicrotic notch, deflate so the balloon is empty just before the next systolic upstroke."""
        if measured_notch_phase is not None:
            self._notch_phase = measured_notch_phase
        if measured_upstroke_phase is not None:
            self._upstroke_phase = measured_upstroke_phase
        if pulse_pressure is not None:
            self._last_pulse_pressure = pulse_pressure
        self._beat_counter += 1
        self._windows = [w for w in self._windows if w[1] > t_now]
        self._inflated_this_beat = False
        self.trigger_lost = self.pumping and not self._trigger_available()
        if self.pumping and not self.trigger_lost and self._beat_counter % self.ratio == 0:
            self._inflated_this_beat = True
            inflate_at = t_now + self._notch_phase + self.inflate_offset_s
            deflate_at = t_now + period + self._upstroke_phase - DEFLATION_LEAD_S + self.deflate_offset_s
            if deflate_at > inflate_at:
                self._windows.append((inflate_at, deflate_at))

    @property
    def timing_assessment(self) -> str:
        errors = []
        if self.inflate_offset_s < -0.03:
            errors.append("early_inflation")
        elif self.inflate_offset_s > 0.03:
            errors.append("late_inflation")
        if self.deflate_offset_s < -0.08:
            errors.append("early_deflation")
        elif self.deflate_offset_s > 0.03:
            errors.append("late_deflation")
        return "+".join(errors) if errors else "correct"

    @property
    def retrograde_coronary_flow_risk(self) -> bool:
        return self.pumping and self.deflate_offset_s < -0.08

    # -------------------------------------------------------------- physics
    def update(self, t: float, dt: float) -> float:
        """Advance balloon volume; returns the effective displacement (mL) in the aorta:
        balloon volume plus its transient acceleration / run-off part."""
        if self.helium_leak_ml_per_s > 0.0 and self.pumping:
            self.helium_volume = max(0.0, self.helium_volume - self.helium_leak_ml_per_s * dt)
        if self.helium_volume < GAS_LOSS_STOP_FRACTION * self.nominal_volume and not self.gas_loss:
            self.gas_loss = True  # console detects gas loss: stops pumping, balloon deflated
            self.pumping = False
            self._windows = []
        inflate = self.pumping and any(a <= t < b for a, b in self._windows)
        target = min(self.helium_volume, self.nominal_volume * self.augmentation_pct / 100.0) if inflate else 0.0
        dv = (target - self.volume) * min(1.0, dt / self.tau)
        self.volume += dv
        self._runoff += dv - self._runoff * dt / RUNOFF_TAU_S
        dvdt = dv / dt if dt > 0 else 0.0
        self._dvdt += (dvdt - self._dvdt) * min(1.0, dt / SHUTTLE_LAG_S)
        tone = min(1.0, max(0.2, self._mean_p / RUNOFF_FULL_MAP))
        eff = POSITION_EFFICIENCY[self.position]
        return eff * (self.volume + RUNOFF_GAIN * tone * self._runoff)

    def observe(self, p_aortic: float, t_in_beat: float, aortic_valve_open: bool, dt: float) -> None:
        fill = min(1.0, self.volume / self.nominal_volume) if self.nominal_volume > 0 else 0.0
        self.balloon_pressure = (
            fill * p_aortic
            + (1.0 - fill) * BALLOON_BASELINE_MMHG
            + SHUTTLE_OVERSHOOT_MMHG_S_PER_ML * self._dvdt
        )
        # End-diastole of the previous beat = lowest pressure before this beat's upstroke
        # (the balloon deflates into this window, so BAEDP is read here, not at the ECG R wave).
        if not self._upstroke_seen:
            self._pre_min = min(self._pre_min, p_aortic)
            if aortic_valve_open and p_aortic > self._pre_min + UPSTROKE_RISE_MMHG:
                self._upstroke_seen = True
                self._finalise_previous()
        if self._prev_t_in_beat < self._notch_phase <= t_in_beat:
            self._notch_p = p_aortic
        self._mean_p += (p_aortic - self._mean_p) * dt / 2.0
        self._prev_t_in_beat = t_in_beat
        if aortic_valve_open or t_in_beat < self._notch_phase:
            self._sys_peak = max(self._sys_peak, p_aortic)
        else:
            self._dia_peak = max(self._dia_peak, p_aortic)
        self._last_p = p_aortic

    def _finalise_previous(self) -> None:
        if self.records and not self.records[-1].final:
            prev = self.records[-1]
            prev.end_diastolic = min(prev.end_diastolic, self._pre_min)
            prev.final = True

    def end_beat(self) -> None:
        if not self._upstroke_seen:
            self._finalise_previous()  # valve never opened: settle on what we have
        self._upstroke_seen = False
        self._pre_min = float("inf")
        rec = _BeatRecord(
            assisted_diastole=self._inflated_this_beat,
            assisted_systole=self._assisted_systole,
            systolic=self._sys_peak,
            end_diastolic=self._last_p,
            diastolic_peak=self._dia_peak,
            notch=self._notch_p,
        )
        self._notch_p = None
        self.records = (self.records + [rec])[-12:]
        self._assisted_systole = self._inflated_this_beat
        self._sys_peak = float("-inf")
        self._dia_peak = float("-inf")

    @property
    def outflow_impedance(self) -> float:
        """An inflated balloon occludes most of the descending aortic lumen: if it is still
        inflated when the LV ejects (late deflation) the LV ejects against it."""
        return 0.10 * self.volume / self.nominal_volume

    # ------------------------------------------------------------ reporting
    def _latest(self, pred: str, value: bool) -> _BeatRecord | None:
        for rec in reversed(self.records[-RECENT_BEATS:]):
            if rec.final and getattr(rec, pred) is value:
                return rec
        return None

    def metrics(self) -> dict[str, float | None]:
        if not self.pumping:
            u_sys = self._latest("assisted_systole", False)
            return {
                "diastolic_augmentation": None,
                "assisted_systole": None,
                "unassisted_systole": u_sys.systolic if u_sys else None,
                "assisted_aortic_end_diastolic": None,
                "unassisted_aortic_end_diastolic": self.records[-1].end_diastolic if self.records else None,
                "dicrotic_notch": self.records[-1].notch if self.records else None,
            }
        aug = self._latest("assisted_diastole", True)
        a_sys = self._latest("assisted_systole", True)
        u_sys = self._latest("assisted_systole", False)
        u_dia = self._latest("assisted_diastole", False)
        return {
            "diastolic_augmentation": aug.diastolic_peak if aug else None,
            "assisted_systole": a_sys.systolic if a_sys else None,
            "unassisted_systole": u_sys.systolic if u_sys else None,
            "assisted_aortic_end_diastolic": aug.end_diastolic if aug else None,
            "unassisted_aortic_end_diastolic": u_dia.end_diastolic if u_dia else None,
            "dicrotic_notch": u_dia.notch if u_dia and u_dia.notch is not None else (self.records[-1].notch if self.records else None),
        }

    def alarms(self) -> list[Alarm]:
        out: list[Alarm] = []
        if self.helium_volume < GAS_LOSS_ALARM_FRACTION * self.nominal_volume or self.gas_loss:
            msg = "Helium leak / gas loss: pumping stopped." if self.gas_loss else "Helium leak / loss of shuttle gas."
            if self.blood_in_gas_line:
                msg += " Blood in the shuttle-gas line."
            out.append(Alarm(code="iabp.helium_leak", message=msg, priority=AlarmPriority.HIGH, source="iabp"))
        if self.trigger_lost:
            src = "ECG signal lost (lead off)" if self.trigger == "ecg" else "no detectable arterial pulse"
            out.append(Alarm(code="iabp.trigger_lost", message=f"Trigger lost: {src}. Balloon not inflating.", priority=AlarmPriority.HIGH, source="iabp"))
        if self.pumping and self.timing_assessment != "correct":
            # Consoles cannot name the timing error; trainees must read it off the waveform.
            out.append(Alarm(code="iabp.timing", message="IABP timing alarm.", priority=AlarmPriority.ADVISORY, source="iabp"))
        if not self.pumping and not self.gas_loss:
            out.append(Alarm(code="iabp.standby", message="IABP in standby.", priority=AlarmPriority.ADVISORY, source="iabp"))
        return out

    def status(self) -> IABPStatus:
        m = self.metrics()

        def r(x: float | None) -> float | None:
            return None if x is None else round(x, 1)

        return IABPStatus(
            pumping=self.pumping,
            ratio=self.ratio,
            trigger=self.trigger,
            trigger_lost=self.trigger_lost,
            augmentation_pct=self.augmentation_pct,
            gas_loss=self.gas_loss,
            retrograde_coronary_flow_risk=self.retrograde_coronary_flow_risk,
            dicrotic_notch=r(m["dicrotic_notch"]),
            inflate_offset_ms=round(self.inflate_offset_s * 1000.0, 0),
            deflate_offset_ms=round(self.deflate_offset_s * 1000.0, 0),
            balloon_volume_ml=round(self.volume, 1),
            nominal_volume_ml=self.nominal_volume,
            helium_volume_ml=round(self.helium_volume, 1),
            timing=self.timing_assessment,
            position=self.position,
            depth_change_cm=round(self.depth_change_cm, 1),
            blood_in_gas_line=self.blood_in_gas_line,
            left_radial_pulse="diminished" if self.left_subclavian_obstruction else "normal",
            diastolic_augmentation=r(m["diastolic_augmentation"]),
            assisted_systole=r(m["assisted_systole"]),
            unassisted_systole=r(m["unassisted_systole"]),
            assisted_aortic_end_diastolic=r(m["assisted_aortic_end_diastolic"]),
            unassisted_aortic_end_diastolic=r(m["unassisted_aortic_end_diastolic"]),
        )
