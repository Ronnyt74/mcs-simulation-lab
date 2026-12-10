"""Temporary pacemaker: epicardial wires (post-cardiotomy) or a transvenous RV lead.

The pacemaker is a timing machine. It only sees what its leads sense (native P waves and QRS
complexes whose amplitude reaches the programmed sensitivity, plus T waves or noise when it is set
too sensitive) and it only knows when it fired. Whether a pulse captures is decided by the
conduction model (``engine/rhythm.py``): output (mA) at or above the hidden capture threshold, and
myocardium no longer refractory. So loss of capture, undersensing (competitive pacing, spikes
falling on T waves) and oversensing (inhibition, pauses in a pacer-dependent patient) emerge from
the settings rather than being scripted.

Modes (NBPG code, temporary-pacemaker subset):
    AAI, VVI, DDD  - demand (inhibited / tracking) pacing
    AOO, VOO, DOO  - asynchronous (fixed-rate, no sensing)

Constants are typical teaching values, not manufacturer data.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.models.telemetry import Alarm, AlarmPriority, PacemakerStatus

MODES = ("AAI", "VVI", "DDD", "AOO", "VOO", "DOO")
ATRIAL_MODES = {"AAI", "DDD", "AOO", "DOO"}
VENTRICULAR_MODES = {"VVI", "DDD", "VOO", "DOO"}
SENSING_MODES = {"AAI", "VVI", "DDD"}

VRP_S = 0.25  # pacemaker ventricular refractory period (sensing ignored after a V event)
ARP_S = 0.30  # atrial refractory period (AAI)
PVARP_S = 0.25  # post-ventricular atrial refractory period (DDD)
T_WAVE_DELAY_S = 0.30  # T wave reaches the ventricular lead ~300 ms after the QRS
TRANSVENOUS_PLACEMENT_S = 90.0  # floating the wire and confirming capture
EMERGENCY_RATE = 80
EMERGENCY_A_MA = 20.0
EMERGENCY_V_MA = 25.0
BATTERY_DRAIN_PCT_PER_S = 0.0  # battery life is days: only the low-battery fault changes it in a drill

LIMITS = {
    "rate": (30, 180),
    "a_output_ma": (0.1, 20.0),
    "v_output_ma": (0.1, 25.0),
    "a_sensitivity_mv": (0.4, 10.0),
    "v_sensitivity_mv": (0.8, 20.0),
    "av_delay_ms": (20, 300),
    "upper_rate": (80, 180),
}


@dataclass(frozen=True)
class LeadDefaults:
    a_threshold_ma: float
    v_threshold_ma: float
    p_wave_mv: float
    r_wave_mv: float
    t_wave_mv: float  # T wave seen on the ventricular lead (oversensed below this sensitivity)


LEAD_DEFAULTS = {
    # Epicardial wires sutured at surgery: higher thresholds, rise over days (inflammation, oedema).
    "epicardial": LeadDefaults(a_threshold_ma=3.0, v_threshold_ma=2.5, p_wave_mv=2.0, r_wave_mv=6.0, t_wave_mv=1.2),
    # Transvenous RV apical lead: low threshold once in good contact; no atrial lead.
    "transvenous": LeadDefaults(a_threshold_ma=float("inf"), v_threshold_ma=0.8, p_wave_mv=0.0, r_wave_mv=9.0, t_wave_mv=1.0),
}


def _hash01(x: float) -> float:
    n = int(x * 1000.0) * 2654435761 % 4294967296
    return n / 4294967296


def _clamp(name: str, value: float) -> float:
    lo, hi = LIMITS[name]
    if not lo <= value <= hi:
        raise ValueError(f"{name.replace('_', ' ')} must be {lo:g}-{hi:g}")
    return value


class TemporaryPacemaker:
    """Dual-chamber external temporary pulse generator connected to epicardial or transvenous leads."""

    def __init__(
        self,
        lead_type: str = "epicardial",
        atrial_wires: bool | None = None,
        mode: str | None = None,
        rate: float = 80.0,
        a_output_ma: float = 10.0,
        v_output_ma: float = 10.0,
        a_sensitivity_mv: float = 0.5,
        v_sensitivity_mv: float = 2.0,
        av_delay_ms: float = 150.0,
        upper_rate: float = 120.0,
        pacing_on: bool = True,
        t_now: float = 0.0,
    ) -> None:
        if lead_type not in LEAD_DEFAULTS:
            raise ValueError(f"Unknown lead type {lead_type}")
        self.lead_type = lead_type
        self.atrial_wires = (lead_type == "epicardial") if atrial_wires is None else bool(atrial_wires and lead_type == "epicardial")
        d = LEAD_DEFAULTS[lead_type]
        # Hidden truth (read by the conduction model / threshold test, never shown on the console)
        self.base_a_threshold_ma = d.a_threshold_ma
        self.base_v_threshold_ma = d.v_threshold_ma
        self.p_wave_mv = d.p_wave_mv
        self.r_wave_mv = d.r_wave_mv
        self.t_wave_mv = d.t_wave_mv
        self.threshold_rise = 1.0  # ventricular threshold multiplier (fault: exit block / rising epicardial threshold)
        self.undersensing = 0.0  # 0-1 (fault): native signal amplitude falls
        self.noise_mv = 0.0  # fault: lead fracture / loose connection noise on the ventricular channel
        self.dislodged = False  # transvenous lead backed out of the RV apex
        self.cable_disconnected = False
        self.battery_pct = 100.0
        self._now = t_now
        self.placement_done_at = t_now + (TRANSVENOUS_PLACEMENT_S if lead_type == "transvenous" else 0.0)
        # Programmed settings
        self.mode = mode or ("DDD" if self.atrial_wires else "VVI")
        self._check_mode(self.mode)
        self.rate = _clamp("rate", rate)
        self.a_output_ma = _clamp("a_output_ma", a_output_ma)
        self.v_output_ma = _clamp("v_output_ma", v_output_ma)
        self.a_sensitivity_mv = _clamp("a_sensitivity_mv", a_sensitivity_mv)
        self.v_sensitivity_mv = _clamp("v_sensitivity_mv", v_sensitivity_mv)
        self.av_delay_ms = _clamp("av_delay_ms", av_delay_ms)
        self.upper_rate = _clamp("upper_rate", upper_rate)
        self.pacing_on = pacing_on
        self.emergency = False
        # Timing state
        self._t_v = t_now  # last ventricular event (paced or sensed)
        self._t_a = t_now - 0.5  # last atrial event (paced or sensed)
        self._av_deadline: float | None = None
        self._t_wave_due: float | None = None
        self._next_noise_check = t_now
        # Console indicators and counters
        self.last_a_pace = -1e9
        self.last_v_pace = -1e9
        self.last_a_sense = -1e9
        self.last_v_sense = -1e9
        self.v_noncapture_streak = 0
        self.a_noncapture_streak = 0
        self.v_paced_beats = 0
        self.v_total_beats = 0
        self.last_test: str | None = None

    # ------------------------------------------------------------- settings
    def _check_mode(self, mode: str) -> None:
        if mode not in MODES:
            raise ValueError(f"Unknown pacing mode {mode}")
        if mode in ATRIAL_MODES and not self.atrial_wires:
            raise ValueError("No atrial wires connected: only VVI or VOO is possible")

    def program(self, **settings: object) -> None:
        """Change programmed settings (only those given). Raises ValueError when out of range."""
        if "mode" in settings and settings["mode"] is not None:
            self._check_mode(str(settings["mode"]))
        checked: dict[str, float] = {}
        for k in LIMITS:
            v = settings.get(k)
            if v is not None:
                checked[k] = _clamp(k, float(v))  # type: ignore[arg-type]
        if "mode" in settings and settings["mode"] is not None:
            self.mode = str(settings["mode"])
            self._av_deadline = None
        for k, v in checked.items():
            setattr(self, k, v)
        if settings.get("pacing_on") is not None:
            self.pacing_on = bool(settings["pacing_on"])
        if any(k in settings and settings[k] is not None for k in ("mode", *LIMITS)):
            self.emergency = False

    def emergency_pacing(self) -> None:
        """EMERGENCY key: asynchronous dual (or V) pacing, maximum output."""
        self.mode = "DOO" if self.atrial_wires else "VOO"
        self.rate = EMERGENCY_RATE
        self.a_output_ma = EMERGENCY_A_MA
        self.v_output_ma = EMERGENCY_V_MA
        self.pacing_on = True
        self.emergency = True
        self._av_deadline = None

    # ------------------------------------------------------- hidden truth
    @property
    def placed(self) -> bool:
        return self._now >= self.placement_done_at

    @property
    def a_threshold_ma(self) -> float:
        if not self.atrial_wires:
            return float("inf")
        return self.base_a_threshold_ma

    @property
    def v_threshold_ma(self) -> float:
        if self.lead_type == "transvenous" and (self.dislodged or not self.placed):
            return float("inf")
        return self.base_v_threshold_ma * self.threshold_rise

    @property
    def delivering(self) -> bool:
        """Current actually reaches the heart (box on, battery, cable connected)."""
        return self.pacing_on and not self.cable_disconnected and self.battery_pct > 0.0

    def sensed_p_mv(self) -> float:
        return self.p_wave_mv * (1.0 - 0.85 * self.undersensing) if self.atrial_wires else 0.0

    def sensed_r_mv(self) -> float:
        amp = self.r_wave_mv * (1.0 - 0.85 * self.undersensing)
        if self.lead_type == "transvenous" and (self.dislodged or not self.placed):
            amp *= 0.15
        return 0.0 if self.cable_disconnected else amp

    def captures(self, chamber: str) -> bool:
        if not self.delivering:
            return False
        if chamber == "A":
            return self.a_output_ma >= self.a_threshold_ma
        if self.lead_type == "transvenous" and self.dislodged:
            # A backed-out wire flicks in and out of contact: intermittent capture.
            return self.v_output_ma >= self.base_v_threshold_ma * 3.0 * self.threshold_rise and _hash01(self._now * 7.3) < 0.4
        return self.v_output_ma >= self.v_threshold_ma

    # ------------------------------------------------------------- sensing
    def _senses(self, chamber: str) -> bool:
        if not self.pacing_on or self.cable_disconnected:
            return False
        if self.mode not in SENSING_MODES:
            return False
        if chamber == "A":
            return self.mode in ("AAI", "DDD")
        return self.mode in ("VVI", "DDD")

    def native_atrial(self, t: float, scale: float = 1.0) -> None:
        """A native P wave (or, scaled down, a fibrillatory wave) reached the atrial lead."""
        if not self._senses("A") or self.sensed_p_mv() * scale < self.a_sensitivity_mv:
            return
        self._atrial_sensed(t)

    def _atrial_sensed(self, t: float) -> None:
        if self.mode == "AAI":
            if t - self._t_a < ARP_S:
                return
            self._t_a = t
            self.last_a_sense = t
        elif self.mode == "DDD":
            if t - self._t_v < PVARP_S or self._av_deadline is not None:
                return
            self._t_a = t
            self.last_a_sense = t
            uri = 60.0 / self.upper_rate
            self._av_deadline = max(t + self.av_delay_ms / 1000.0, self._t_v + uri)

    def native_ventricular(self, t: float) -> None:
        """A native (or conducted) QRS reached the ventricular lead."""
        self._t_wave_due = t + T_WAVE_DELAY_S
        if self._senses("V") and self.sensed_r_mv() >= self.v_sensitivity_mv:
            self._ventricular_sensed(t)

    def _ventricular_sensed(self, t: float) -> None:
        if t - self._t_v < VRP_S:
            return
        self._t_v = t
        self.last_v_sense = t
        self._av_deadline = None

    def ventricular_depolarised(self, t: float) -> None:
        """Any ventricular depolarisation (paced or native): the T wave follows."""
        self._t_wave_due = t + T_WAVE_DELAY_S

    # -------------------------------------------------------------- timing
    def tick(self, t: float) -> list[str]:
        """Advance the timing cycles to time t; returns outputs fired now ('A' and/or 'V')."""
        self._now = t
        out: list[str] = []
        if not self.pacing_on or self.battery_pct <= 0.0:
            return out
        # Oversensing: T waves (sensitivity set below the T-wave amplitude) and lead noise.
        if self._t_wave_due is not None and t >= self._t_wave_due:
            self._t_wave_due = None
            if self._senses("V") and self.t_wave_mv * (0.0 if self.cable_disconnected else 1.0) >= self.v_sensitivity_mv:
                self._ventricular_sensed(t)
        if self.noise_mv > 0.0 and t >= self._next_noise_check:
            self._next_noise_check = t + 0.12
            if _hash01(t * 3.1) < 0.6:
                if self._senses("V") and self.noise_mv >= self.v_sensitivity_mv:
                    self._ventricular_sensed(t)
                if self._senses("A") and self.noise_mv >= self.a_sensitivity_mv and self.mode == "AAI":
                    self._atrial_sensed(t)
        lri = 60.0 / self.rate
        avd = self.av_delay_ms / 1000.0
        m = self.mode
        if m in ("VVI", "VOO"):
            if t - self._t_v >= lri:
                out.append("V")
        elif m in ("AAI", "AOO"):
            if t - self._t_a >= lri:
                out.append("A")
        else:  # DDD / DOO
            if self._av_deadline is not None and t >= self._av_deadline:
                out.append("V")
            elif self._av_deadline is None and t - self._t_v >= lri - avd:
                out.append("A")
        for ch in out:
            if ch == "A":
                self._t_a = t
                self.last_a_pace = t
                if m in ("DDD", "DOO"):
                    self._av_deadline = t + avd
            else:
                self._t_v = t
                self.last_v_pace = t
                self._av_deadline = None
        return out

    def next_v_output(self, t: float) -> float | None:
        """When the pacemaker would next pace the ventricle if nothing is sensed (for beat prediction)."""
        if not self.pacing_on or self.mode not in VENTRICULAR_MODES:
            return None
        lri = 60.0 / self.rate
        if self.mode in ("VVI", "VOO"):
            return self._t_v + lri
        if self._av_deadline is not None:
            return self._av_deadline
        return self._t_v + lri

    def record_capture(self, chamber: str, captured: bool) -> None:
        if chamber == "V":
            self.v_noncapture_streak = 0 if captured else self.v_noncapture_streak + 1
        else:
            self.a_noncapture_streak = 0 if captured else self.a_noncapture_streak + 1

    def record_beat(self, paced: bool) -> None:
        self.v_total_beats += 1
        if paced:
            self.v_paced_beats += 1
        if self.v_total_beats > 40:  # rolling window
            self.v_total_beats = round(self.v_total_beats * 0.5)
            self.v_paced_beats = round(self.v_paced_beats * 0.5)

    # ------------------------------------------------------------ actions
    def threshold_test(self, chamber: str) -> str:
        """Bedside capture-threshold test: reports the hidden threshold to the nearest 0.1 mA."""
        if chamber == "A" and not self.atrial_wires:
            raise ValueError("No atrial wires to test")
        th = self.a_threshold_ma if chamber == "A" else self.v_threshold_ma
        name = "Atrial" if chamber == "A" else "Ventricular"
        if math.isinf(th) or th > (20.0 if chamber == "A" else 25.0):
            self.last_test = f"{name} threshold test: no capture even at maximum output."
        else:
            out = self.a_output_ma if chamber == "A" else self.v_output_ma
            margin = out / th
            self.last_test = (f"{name} capture threshold {th:.1f} mA; output {out:g} mA is {margin:.1f}x threshold"
                              + (" (below the 2-3x safety margin)." if margin < 2.0 else "."))
        return self.last_test

    def sensing_test(self, chamber: str) -> str:
        """Bedside sensing test (pacing rate briefly below the intrinsic rate)."""
        if chamber == "A" and not self.atrial_wires:
            raise ValueError("No atrial wires to test")
        amp = self.sensed_p_mv() if chamber == "A" else self.sensed_r_mv()
        name = "P wave" if chamber == "A" else "R wave"
        sens = self.a_sensitivity_mv if chamber == "A" else self.v_sensitivity_mv
        if amp <= 0.05:
            self.last_test = f"{name} sensing test: no intrinsic signal sensed (no underlying rhythm or no contact)."
        else:
            verdict = "undersensing: set a lower number (more sensitive)" if sens > amp else "sensing adequately"
            if chamber == "V" and sens <= self.t_wave_mv:
                verdict += "; at this setting T waves are being counted (oversensing)"
            self.last_test = f"{name} sensing threshold about {amp:.1f} mV; programmed {sens:g} mV, {verdict}."
        return self.last_test

    def reposition_lead(self) -> None:
        """Transvenous: re-advance the wire under ECG/fluoroscopy guidance."""
        if self.lead_type != "transvenous":
            raise ValueError("Epicardial wires cannot be repositioned; consider a transvenous wire")
        self.dislodged = False
        self.placement_done_at = self._now + 45.0

    def reconnect(self) -> None:
        self.cable_disconnected = False

    def change_battery(self) -> None:
        self.battery_pct = 100.0

    # ----------------------------------------------------------- reporting
    def _flash(self, t_event: float) -> bool:
        return 0.0 <= self._now - t_event < 0.2

    def status(self) -> PacemakerStatus:
        paced_pct = round(100.0 * self.v_paced_beats / self.v_total_beats) if self.v_total_beats else 0
        return PacemakerStatus(
            lead_type=self.lead_type,  # type: ignore[arg-type]
            atrial_wires=self.atrial_wires,
            mode=self.mode,  # type: ignore[arg-type]
            pacing_on=self.pacing_on,
            emergency=self.emergency,
            rate=round(self.rate),
            a_output_ma=round(self.a_output_ma, 1),
            v_output_ma=round(self.v_output_ma, 1),
            a_sensitivity_mv=round(self.a_sensitivity_mv, 1),
            v_sensitivity_mv=round(self.v_sensitivity_mv, 1),
            av_delay_ms=round(self.av_delay_ms),
            upper_rate=round(self.upper_rate),
            battery_pct=round(self.battery_pct),
            placement_remaining_s=round(max(0.0, self.placement_done_at - self._now)),
            a_pace=self._flash(self.last_a_pace),
            v_pace=self._flash(self.last_v_pace),
            a_sense=self._flash(self.last_a_sense),
            v_sense=self._flash(self.last_v_sense),
            v_paced_percent=paced_pct,
            last_test=self.last_test,
        )

    def alarms(self) -> list[Alarm]:
        out: list[Alarm] = []
        if self.battery_pct < 15.0:
            out.append(Alarm(code="pacer.low_battery", message=f"Temporary pacemaker battery low ({self.battery_pct:.0f}%): change the battery.",
                             priority=AlarmPriority.ADVISORY if self.battery_pct > 0 else AlarmPriority.HIGH, source="pacemaker"))
        if not self.placed:
            out.append(Alarm(code="pacer.placing", message=f"Transvenous wire being floated: {self.placement_done_at - self._now:.0f} s.",
                             priority=AlarmPriority.ADVISORY, source="pacemaker"))
        # Bedside monitor pacer analysis (paced pulses without a following complex)
        if self.v_noncapture_streak >= 3 and self.placed:
            out.append(Alarm(code="pacer.not_capture", message="PACER NOT CAPTURING: ventricular spikes without a following QRS.",
                             priority=AlarmPriority.HIGH, source="pacemaker"))
        elif self.a_noncapture_streak >= 3 and self.mode in ("AAI", "AOO"):
            out.append(Alarm(code="pacer.not_capture_atrial", message="Pacer not capturing the atrium: atrial spikes without P waves.",
                             priority=AlarmPriority.MEDIUM, source="pacemaker"))
        if self.pacing_on and self.cable_disconnected:
            out.append(Alarm(code="pacer.not_pacing", message="PACER NOT PACING: pulses programmed but no pacing spikes detected.",
                             priority=AlarmPriority.MEDIUM, source="pacemaker"))
        return out
