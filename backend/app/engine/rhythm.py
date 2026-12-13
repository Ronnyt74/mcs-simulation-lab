"""Cardiac conduction: when the atria and the ventricles depolarise, and the ECG that results.

The circulation (``circulation.py``) only needs two clocks: the time since the last ventricular
depolarisation (drives ventricular elastance) and the time since the last atrial depolarisation
(drives atrial elastance). This module produces those events from

* the native substrate (``CirculationParams.rhythm`` and ``heart_rate``):
    - ``sinus``: sinus node at heart_rate, P waves conducted after the PR interval;
    - ``afib_rvr``: no organised atrial activity (loss of atrial kick), irregular conducted QRS;
    - ``complete_heart_block``: atria at their own rate, ventricular escape at heart_rate;
    - ``junctional``: junctional escape at heart_rate with retrograde (simultaneous) atrial
      activation (atria contract against closed AV valves), AV node intact for paced atrial beats;
    - ``vtach``: wide regular complexes at heart_rate, atria dissociated;
* an optional temporary pacemaker (``devices/temporary_pacemaker.py``): its pulses depolarise a
  chamber only if the output reaches the capture threshold and the myocardium is not refractory;
* physiological variability: respiratory sinus arrhythmia, slow drift and small beat-to-beat
  jitter of the sinus rate (none for paced or ventricular rhythms; escape rhythms barely vary).

All variability is a deterministic function of time and beat count, so rooms stay replayable.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.engine.circulation import CirculationParams
    from app.engine.devices.temporary_pacemaker import TemporaryPacemaker

PR_INTERVAL_S = 0.16  # P-wave onset to QRS (native)
PACED_PR_S = 0.20  # paced atrial beat conducted through an intact AV node
A_REFRACTORY_S = 0.25  # atrial myocardium refractory after depolarisation
V_REFRACTORY_S = 0.26  # ventricular myocardium refractory after depolarisation
ATRIAL_CONTRACTION_DELAY_S = 0.04  # atrial systole starts ~40 ms after the P wave begins
ATRIAL_ESCAPE_PERIOD_S = {"complete_heart_block": 0.80, "vtach": 0.75}  # independent sinus node
PAUSE_BOUNDARY_S = 2.0  # no ventricular beat for this long: close the beat anyway (asystole bookkeeping)
PACED_BEAT_CONTRACTILITY = 0.92  # RV pacing: dyssynchronous, slightly less effective contraction
AF_WAVE_SCALE = 0.3  # fibrillatory waves seen by an atrial lead, fraction of a P wave
SPONTANEOUS_RESP_RATE = 14.0


def afib_rr_factor(beat_index: int) -> float:
    """Deterministic pseudo-random RR scaling in [0.75, 1.25] for atrial fibrillation (mean ~1)."""
    x = (beat_index * 2654435761 + 97) % 4294967296
    return 0.75 + 0.5 * x / 4294967296


def _jitter(i: int) -> float:
    """Deterministic value in [-1, 1] for beat i."""
    x = (i * 2246822519 + 3266489917) % 4294967296
    return 2.0 * x / 4294967296 - 1.0


def sinus_period_factor(t: float, beat: int, variability: float, resp_period: float) -> float:
    """Sinus node cycle length scaling: respiratory sinus arrhythmia (shorter cycles in inspiration),
    slow drift over minutes and ~1% beat-to-beat jitter. About +/-4-5% overall at variability 1."""
    if variability <= 0.0:
        return 1.0
    rsa = -0.022 * math.sin(2.0 * math.pi * t / resp_period)
    drift = 0.02 * math.sin(2.0 * math.pi * t / 53.0 + 0.4) + 0.014 * math.sin(2.0 * math.pi * t / 181.0 + 1.9)
    return 1.0 + variability * (rsa + drift + 0.008 * _jitter(beat))


def escape_period_factor(t: float, beat: int, variability: float) -> float:
    """Junctional / ventricular escape foci: almost metronomic."""
    if variability <= 0.0:
        return 1.0
    return 1.0 + variability * (0.004 * _jitter(beat) + 0.008 * math.sin(2.0 * math.pi * t / 71.0))


@dataclass
class DepolEvent:
    t: float
    chamber: str  # "A" | "V"
    kind: str  # native | paced | retro | vt
    period: float = 0.8


def _gauss(x: float, centre: float, width: float, amp: float) -> float:
    z = (x - centre) / width
    return amp * math.exp(-0.5 * z * z) if abs(z) < 6.0 else 0.0


class ConductionSystem:
    def __init__(self, params: CirculationParams) -> None:
        self.pacer: TemporaryPacemaker | None = None
        self.events: deque[DepolEvent] = deque(maxlen=16)
        self.spikes: list[str] = []  # pacing spikes not yet drawn on the ECG
        # Longer history for the 12-lead EKG (a 10 s acquisition): depolarisations and delivered pacing spikes.
        self.history: deque[DepolEvent] = deque(maxlen=192)
        self.spike_history: deque[tuple[float, str]] = deque(maxlen=192)
        self.resp_period = 60.0 / SPONTANEOUS_RESP_RATE
        self.v_count = 0
        self.t_last_v = 0.0
        self.last_rr = 60.0 / params.heart_rate  # RR interval that ended with the last ventricular beat
        self.t_last_a = -1e9
        self.v_kind = "vt" if params.rhythm == "vtach" else "native"
        self.pending_v: float | None = None
        self.next_p: float | None = None
        self.rhythm = params.rhythm
        self._escape_factor = 1.0
        self._af_next = 0.0
        self.period = 60.0 / params.heart_rate * (afib_rr_factor(0) if params.rhythm == "afib_rvr" else 1.0)
        self._schedule_atria(params, 0.0, initial=True)
        self._push(DepolEvent(0.0, "V", self.v_kind, self.period))
        if params.rhythm == "junctional":
            self._atrial_depol(0.0, "retro")

    # ------------------------------------------------------------ helpers
    def _atrial_period(self, p: CirculationParams, t: float) -> float:
        if p.rhythm in ATRIAL_ESCAPE_PERIOD_S:
            return ATRIAL_ESCAPE_PERIOD_S[p.rhythm] * escape_period_factor(t, self.v_count, p.variability)
        return 60.0 / p.heart_rate * sinus_period_factor(t, self.v_count, p.variability, self.resp_period)

    def _schedule_atria(self, p: CirculationParams, t: float, initial: bool = False) -> None:
        self.pending_v = None
        if p.rhythm == "sinus":
            if initial:
                self._atrial_depol(-PR_INTERVAL_S, "native")
                self.next_p = -PR_INTERVAL_S + 60.0 / p.heart_rate
            else:
                self.next_p = t + 0.05
        elif p.rhythm in ATRIAL_ESCAPE_PERIOD_S:
            self.next_p = 0.36 if initial else t + 0.1  # atrial systole of the first free beat at 0.40 s
        else:
            self.next_p = None

    def _atrial_depol(self, t: float, kind: str) -> None:
        self.t_last_a = t
        self._push(DepolEvent(t, "A", kind))

    def _push(self, ev: DepolEvent) -> None:
        self.events.append(ev)
        self.history.append(ev)

    def on_params_changed(self, old: CirculationParams, new: CirculationParams, t: float) -> None:
        if old.rhythm != new.rhythm:
            self.rhythm = new.rhythm
            self._schedule_atria(new, t)

    @property
    def atrial_contraction_start(self) -> float:
        return self.t_last_a + ATRIAL_CONTRACTION_DELAY_S

    def native_v_due(self, p: CirculationParams) -> float | None:
        r = p.rhythm
        if r == "sinus":
            return self.pending_v
        if r == "afib_rvr":
            return self.t_last_v + 60.0 / p.heart_rate * afib_rr_factor(self.v_count)
        escape = self.t_last_v + 60.0 / p.heart_rate * self._escape_factor
        if r == "junctional" and self.pending_v is not None:
            return min(self.pending_v, escape)
        return escape

    def _predict_next_v(self, p: CirculationParams, t: float) -> float:
        cands: list[float] = []
        if p.rhythm == "sinus":
            if self.pending_v is not None and self.pending_v > t:
                cands.append(self.pending_v)
            elif self.next_p is not None:
                cands.append(self.next_p + PR_INTERVAL_S)
        else:
            nv = self.native_v_due(p)
            if nv is not None:
                cands.append(nv)
        pc = self.pacer
        if pc is not None and pc.pacing_on:
            nv = pc.next_v_output(t)
            if nv is not None:
                cands.append(nv)
            elif pc.mode in ("AAI", "AOO") and p.rhythm in ("sinus", "junctional"):
                cands.append(pc._t_a + 60.0 / pc.rate + PACED_PR_S)
        if not cands:
            return t + 60.0 / p.heart_rate
        return min(cands)

    def _ventricular_depol(self, t: float, kind: str, p: CirculationParams) -> None:
        self.last_rr = t - self.t_last_v
        self.t_last_v = t
        self.v_kind = kind
        self.v_count += 1
        self._escape_factor = escape_period_factor(t, self.v_count, p.variability)
        if self.pending_v is not None and self.pending_v <= t + 0.05:
            self.pending_v = None
        pc = self.pacer
        if pc is not None:
            if kind == "paced":
                pc.ventricular_depolarised(t)
            pc.record_beat(kind == "paced")
        self.period = min(3.0, max(0.25, self._predict_next_v(p, t) - t))
        self._push(DepolEvent(t, "V", kind, self.period))
        if p.rhythm == "junctional" and t - self.t_last_a >= A_REFRACTORY_S:
            self._atrial_depol(t, "retro")

    # ------------------------------------------------------------- advance
    def advance(self, t: float, p: CirculationParams) -> bool:
        """Process everything due at time t. Returns True when the ventricles depolarised."""
        r = p.rhythm
        pc = self.pacer
        new_v = False
        # 1. Native atrial activity
        if self.next_p is not None and t >= self.next_p:
            if t - self.t_last_a >= A_REFRACTORY_S:
                self._atrial_depol(t, "native")
                if pc is not None:
                    pc.native_atrial(t)
                if r == "sinus" and self.pending_v is None:
                    self.pending_v = t + PR_INTERVAL_S
            self.next_p = t + self._atrial_period(p, t)
        if r == "afib_rvr" and pc is not None and t >= self._af_next:
            self._af_next = t + 0.15
            pc.native_atrial(t, AF_WAVE_SCALE)  # fibrillatory waves every ~150 ms
        # 2. Native ventricular activity (conducted, escape or VT)
        nv = self.native_v_due(p)
        if nv is not None and t >= nv:
            if r in ("sinus", "junctional") and self.pending_v is not None and t >= self.pending_v:
                self.pending_v = None
            if t - self.t_last_v >= V_REFRACTORY_S:
                if pc is not None:
                    pc.native_ventricular(t)
                self._ventricular_depol(t, "vt" if r == "vtach" else "native", p)
                new_v = True
        # 3. Temporary pacemaker
        if pc is not None:
            for ch in pc.tick(t):
                delivering = pc.delivering
                if delivering:
                    self.spikes.append(ch)
                    self.spike_history.append((t, ch))
                if ch == "A":
                    cap = delivering and pc.captures("A") and r != "afib_rvr" and t - self.t_last_a >= A_REFRACTORY_S
                    pc.record_capture("A", cap)
                    if cap:
                        self._atrial_depol(t, "paced")
                        if r in ("sinus", *ATRIAL_ESCAPE_PERIOD_S):
                            self.next_p = t + self._atrial_period(p, t)  # overdrive resets the sinus node
                        if r in ("sinus", "junctional"):
                            self.pending_v = t + PACED_PR_S
                else:
                    cap = delivering and pc.captures("V") and t - self.t_last_v >= V_REFRACTORY_S
                    pc.record_capture("V", cap)
                    if cap:
                        self._ventricular_depol(t, "paced", p)
                        new_v = True
        return new_v

    # ----------------------------------------------------------------- ECG
    def ecg(self, t: float, rhythm: str) -> float:
        """Lead II (mV) from recent depolarisations; pacing spikes drawn once each."""
        v = 0.0
        for ev in self.events:
            d = t - ev.t
            if d < 0.0 or d > 1.2:
                continue
            if ev.chamber == "A":
                if ev.kind == "retro":
                    v += _gauss(d, 0.07, 0.02, -0.08)
                elif ev.kind == "paced":
                    v += _gauss(d, 0.06, 0.03, 0.13)
                else:
                    v += _gauss(d, 0.05, 0.025, 0.15)
                continue
            qt = 0.40 * math.sqrt(ev.period)
            if ev.kind == "paced":  # wide, negative in II (RV apical pacing), discordant T
                v += _gauss(d, 0.05, 0.02, -0.85) + _gauss(d, 0.11, 0.03, 0.30) + _gauss(d, qt + 0.02, 0.06, 0.32)
            elif ev.kind == "vt":
                v += _gauss(d, 0.09, 0.035, 1.4) + _gauss(d, 0.15, 0.04, -0.6) + _gauss(d, qt + 0.04, 0.06, -0.45)
            else:
                v += (_gauss(d, 0.02, 0.008, -0.10) + _gauss(d, 0.04, 0.010, 1.10) + _gauss(d, 0.062, 0.010, -0.25)
                      + _gauss(d, qt - 0.04, 0.045, 0.30))
        if rhythm == "afib_rvr":
            v += 0.05 * math.sin(2 * math.pi * 6.3 * t) + 0.03 * math.sin(2 * math.pi * 8.9 * t + 1.0)
        if self.spikes:
            v += 1.3 if "V" in self.spikes else 0.9
            self.spikes.clear()
        return v
