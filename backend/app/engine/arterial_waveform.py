"""Per-case arterial line morphology (display layer on the bedside ABP trace).

The lumped aorta gives every patient the same pressure *shape*; only the numbers differ. Real arterial
lines differ case to case. This module adds, on top of the modelled aortic-root pressure:

* **Wave reflection** - a delayed, attenuated copy of the forward (ejection) wave, about its running
  mean so MAP is unchanged. Stiff, older vessels return it early: a late-systolic shoulder/peak and a wider pulse
  pressure. Young, compliant vessels return it late: a diastolic wave after the notch. Vasoconstriction
  strengthens it, vasoplegia weakens it.
* **Upstroke** - a rise-only lag: brisk in a vigorous ventricle, sloped and late-peaking (parvus et
  tardus) in aortic stenosis or a very weak ventricle.
* **Dicrotic notch** - per-case depth and a small delay (more distal line = later, softer notch).
* **Transducer dynamics** - a second-order catheter-transducer system (natural frequency, damping
  ratio). Under-damped lines ring and overshoot the systolic number, over-damped lines round off the
  peak and the notch. MAP (DC gain 1) is unaffected, as at the bedside.

Device effects come through unchanged because every term is proportional to the pulsatile part of
the modelled pressure, and the reflected wave is shaped by native ejection: a closed aortic valve on
full VA-ECMO / durable LVAD support has no reflected wave. While an intra-aortic balloon is in place the
trace is the balloon catheter's central aortic pressure instead (``central_aortic_line``), so the textbook
timing landmarks stay readable.

The profile is chosen deterministically from the case id (seeded) and the virtual patient (age, sex,
SVR, LV function, aortic regurgitation), so a case looks the same every run.
"""

from __future__ import annotations

import hashlib
import math
import random
from collections import deque
from dataclasses import dataclass, replace
from typing import Literal

# Switched off in tests (tests/conftest.py) so beat snapshots stay identical; marker ``morphology`` turns it on.
MORPHOLOGY_ENABLED = True

Damping = Literal["optimal", "underdamped", "overdamped"]


@dataclass(frozen=True)
class ArterialMorphology:
    reflection_gain: float = 0.0  # reflected / forward pulse ratio (augmentation)
    reflection_delay_s: float = 0.15  # foot-to-return transit time
    reflection_width_s: float = 0.03  # smoothing of the returning wave
    upstroke_tau_s: float = 0.0  # rise-only lag (0 = brisk)
    notch_scale: float = 1.0
    notch_delay_s: float = 0.0
    natural_freq_hz: float = 0.0  # 0 = ideal transducer (no filter)
    damping_ratio: float = 0.65
    characteristic_impedance: float = 0.0  # mmHg per mL/s of ejection: the forward wave itself
    runoff_gain: float = 0.0  # mmHg per mL/s of recent ejection, decaying over CENTRAL_RUNOFF_TAU_S
    dicrotic_wave: float = 1.0  # size of the rebound after the incisura
    label: str = "neutral"

    @property
    def damping(self) -> Damping:
        if self.natural_freq_hz <= 0:
            return "optimal"
        if self.damping_ratio < 0.4:
            return "underdamped"
        if self.damping_ratio > 0.9:
            return "overdamped"
        return "optimal"


NEUTRAL = ArterialMorphology()


def _seeded(case_id: str) -> random.Random:
    digest = hashlib.sha256(f"art-line:{case_id}".encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def morphology_for_patient(
    case_id: str,
    age_years: float = 58.0,
    sex: str = "M",
    svr: float = 0.95,
    lv_ees: float = 2.3,
    aortic_regurgitation: bool = False,
    aortic_stenosis: bool = False,
    damping: Damping | None = None,
) -> ArterialMorphology:
    """Deterministic profile from the case id and the patient. ``svr`` / ``lv_ees`` in engine units."""
    rng = _seeded(case_id)
    j = lambda spread: rng.uniform(-spread, spread)
    stiff = min(1.0, max(0.0, (age_years - 30.0) / 50.0))  # 30 y -> 0, 80 y -> 1
    gain = 0.08 + 0.32 * stiff + (0.05 if sex == "F" else 0.0) + j(0.06)  # shorter stature, earlier return
    delay = 0.17 - 0.11 * stiff + j(0.015)
    tone = svr / 0.95
    labels = []
    if tone < 0.75:  # vasoplegia: weak, late reflection; low, shallow notch
        gain *= 0.45
        delay += 0.03
        labels.append("vasoplegic")
    elif tone > 1.25:
        gain *= 1.2
        labels.append("vasoconstricted")
    notch = 1.0 + j(0.3)
    upstroke = 0.002 + rng.uniform(0.0, 0.006)
    if lv_ees < 0.6:  # weak ventricle: slow rise, small notch
        upstroke += 0.008
        notch *= 0.75
        labels.append("low-output")
    if aortic_stenosis:
        upstroke = 0.045 + j(0.01)
        notch *= 0.35
        gain *= 0.6
        labels.append("aortic stenosis")
    if aortic_regurgitation:  # bisferiens: brisk rise, strong early return, faint notch
        gain = max(gain, 0.32)
        delay = min(delay, 0.11)
        upstroke = 0.001
        notch *= 0.4
        labels.append("aortic regurgitation")
    if damping is None:
        roll = rng.random()
        damping = "underdamped" if roll < 0.3 else "overdamped" if roll > 0.88 else "optimal"
    fn, zeta = {
        "underdamped": (rng.uniform(11.0, 15.0), rng.uniform(0.16, 0.26)),
        "overdamped": (rng.uniform(5.0, 7.0), rng.uniform(1.0, 1.3)),
        "optimal": (rng.uniform(16.0, 24.0), rng.uniform(0.55, 0.75)),
    }[damping]
    labels.append(damping if damping != "optimal" else "")
    age_word = "stiff vessels" if stiff > 0.6 else "compliant vessels" if stiff < 0.3 else "average vessels"
    return ArterialMorphology(
        reflection_gain=round(min(0.5, max(0.02, gain)), 3),
        reflection_delay_s=round(min(0.24, max(0.045, delay)), 3),
        reflection_width_s=round(0.025 + rng.uniform(0.0, 0.015), 3),
        upstroke_tau_s=round(upstroke, 4),
        notch_scale=round(min(1.4, max(0.15, notch)), 2),
        notch_delay_s=round(rng.uniform(0.0, 0.012), 3),
        natural_freq_hz=round(fn, 1),
        damping_ratio=round(zeta, 2),
        label=", ".join([age_word, *[x for x in labels if x]]),
    )


CENTRAL_IMPEDANCE = 0.018  # mmHg*s/mL, ascending-aortic characteristic impedance
CENTRAL_RUNOFF_GAIN = 0.03  # mmHg per mL/s: early-diastolic run-off, so diastole falls as a curve, not a line
CENTRAL_RUNOFF_TAU_S = 0.12
CENTRAL_DICROTIC_WAVE = 0.35  # the rebound after the incisura is mostly a peripheral-line feature


def central_aortic_line(profile: ArterialMorphology) -> ArterialMorphology:
    """The same patient read through the balloon catheter's own central aortic sensor.

    With a balloon in place the console and monitor show central aortic pressure, not a radial line: a
    single clean systolic peak that follows ejection flow, a sharp incisura and a smooth diastolic
    run-off, without the reflected late-systolic hump or the ringing of a fluid-filled peripheral line.
    That is what makes the timing landmarks readable. Patient features that arise at the valve (slow
    upstroke of aortic stenosis, faint notch) stay.
    """
    if profile == NEUTRAL:
        return profile
    return replace(
        profile,
        reflection_gain=0.0,
        characteristic_impedance=CENTRAL_IMPEDANCE,
        runoff_gain=CENTRAL_RUNOFF_GAIN,
        dicrotic_wave=CENTRAL_DICROTIC_WAVE,
        notch_delay_s=0.0,
        natural_freq_hz=25.0,
        damping_ratio=0.7,
        label=f"{profile.label}, central aortic (balloon sensor)",
    )


class ArterialLineShaper:
    """Stateful per-step filter: modelled aortic pressure in, displayed arterial-line pressure out."""

    def __init__(self, profile: ArterialMorphology, dt: float) -> None:
        self.profile = profile
        self.dt = dt
        self._mean: float | None = None  # running mean of the reflected wave
        self._flow_mean = 0.0  # running mean of ejection flow
        self._runoff = 0.0  # recent ejection, still running off to the periphery
        self._rise: float | None = None
        n = max(1, round(profile.reflection_delay_s / dt))
        self._buf: deque[float] = deque([0.0] * n, maxlen=n)
        self._refl = 0.0
        self._y: float | None = None
        self._dy = 0.0
        self.gain_scale = 1.0  # set each beat from vascular tone / IABP
        self.wave_scale = 0.0  # mmHg per mL/s of ejection: last beat's pulse pressure / peak flow

    def set_profile(self, profile: ArterialMorphology) -> None:
        if profile.reflection_delay_s != self.profile.reflection_delay_s:
            n = max(1, round(profile.reflection_delay_s / self.dt))
            self._buf = deque(list(self._buf)[-n:] + [0.0] * max(0, n - len(self._buf)), maxlen=n)
        self.profile = profile

    def step(self, p: float, aortic_flow: float) -> float:
        """``p`` modelled aortic-root pressure (mmHg), ``aortic_flow`` forward valve flow (mL/s)."""
        pr = self.profile
        dt = self.dt
        if self._mean is None:
            self._rise = self._y = p
            self._mean = 0.0
        # Upstroke: lag the rise only (falls pass straight through).
        assert self._rise is not None
        if pr.upstroke_tau_s > 0 and p > self._rise:
            self._rise += (p - self._rise) * min(1.0, dt / pr.upstroke_tau_s)
        else:
            self._rise = p
        # Reflection: the forward wave (shaped like ejection flow) returns after the transit delay,
        # smoothed, scaled to the pulse pressure; taken about its own running mean so MAP is unchanged.
        delayed = self._buf[0]
        self._buf.append(aortic_flow * self.wave_scale)
        self._refl += (delayed - self._refl) * min(1.0, dt / pr.reflection_width_s)
        self._mean += (self._refl - self._mean) * dt / 2.0
        self._flow_mean += (aortic_flow - self._flow_mean) * dt / 2.0
        self._runoff += (aortic_flow - self._runoff) * dt / CENTRAL_RUNOFF_TAU_S
        return (
            self._rise
            + pr.reflection_gain * self.gain_scale * (self._refl - self._mean)
            + pr.characteristic_impedance * (aortic_flow - self._flow_mean)
            + pr.runoff_gain * (self._runoff - self._flow_mean)
        )

    def transduce(self, x: float) -> float:
        """Second-order catheter-transducer response (semi-implicit Euler, stable at dt 0.5 ms)."""
        pr = self.profile
        if pr.natural_freq_hz <= 0:
            return x
        assert self._y is not None
        wn = 2.0 * math.pi * pr.natural_freq_hz
        self._dy += (wn * wn * (x - self._y) - 2.0 * pr.damping_ratio * wn * self._dy) * self.dt
        self._y += self._dy * self.dt
        return self._y


def notch_profile(profile: ArterialMorphology, amplitude: float) -> tuple[float, float]:
    """Scaled notch amplitude and onset delay for this line."""
    return amplitude * profile.notch_scale, profile.notch_delay_s


__all__ = ["NEUTRAL", "ArterialLineShaper", "ArterialMorphology", "central_aortic_line", "morphology_for_patient", "notch_profile"]
