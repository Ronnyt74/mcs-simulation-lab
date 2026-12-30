"""How big the ventricles are, and how often a marginal aortic valve opens.

Both are things an echo shows directly, and both are only weakly visible in a pure
time-varying-elastance model:

* **Size.** The diastolic pressure-volume curve is steep, so a wedge that climbs from 24 to 33 moves
  the LV volume by only a few mL, and a decompressed failing ventricle stays large. A real failing
  ventricle creeps: over minutes it dilates when it is distended and gets smaller when it is unloaded.
  Here that is a shift of the *unstressed volume* V0. Every pressure in the model depends on (V - V0)
  only, so moving V and V0 together, and taking the same amount out of the venous unstressed volume,
  leaves every pressure, every flow and the total blood volume exactly as they were. What changes is the
  size of the cavity: EDV, ESV, EF, the pressure-volume loop, the chest film and the TTE / TEE all
  follow the same number.
  A scenario can also state the size it describes (``lv_edv_ml`` / ``rv_edv_ml``, at the start or at a
  stage); the shift then steers to it and creep continues from there.

* **Intermittent opening.** With identical beats, a ventricle that can just open the valve opens it a
  little on every beat. In a patient, small beat-to-beat differences mean it opens on some beats and
  stays shut on others ("every third beat"). When a pump carries the circulation and the ejected volume
  is small, the valve is held shut on a share of the beats that grows as the ejected volume falls.
  The blood that is not ejected stays in the ventricle and goes out later, so nothing is lost.

Active only in scenario rooms (``start()``), so the bare engine keeps its fixed-V0 behaviour.
Deterministic: no random numbers.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from app.engine.circulation import LV, RV, SV

if TYPE_CHECKING:  # pragma: no cover
    from app.engine.mcs_coupling import MCSSimulation

CREEP_TAU_S = 14.0  # dilation / shrinkage with load (compressed: minutes to hours at the bedside)
STEER_TAU_S = 5.0  # approach to a size stated by the scenario
STEER_HOLD_S = 45.0  # how long a stated size is steered to before creep takes over again
MIN_CAVITY_ML = 18.0  # the walls almost touch: a shift never makes the smallest volume less than this
CREEP_FLOOR_ML = 80.0  # unloading alone does not shrink the end-diastolic volume below this (the model can still empty it)
MAX_STEP_ML = 6.0  # per beat, so the picture grows smoothly

FULL_OPENING_ML = 13.0  # ejected volume at and above which the aortic valve opens on every beat
MIN_OPENING_RATIO = 0.2  # still gets a chance on every fifth beat


@dataclass
class _Chamber:
    """Slow size state of one ventricle. All volumes in mL."""

    gain: float  # mL of dilation per mL of extra filling above the reference
    up: float  # most it can dilate / shrink by creep
    down: float
    shift: float = 0.0  # V0 shift applied so far
    anchor: float = 0.0  # part of the shift that belongs to the stated size
    ref: float | None = None  # filling (EDV - V0) that the anchor belongs to
    filling: float | None = None  # smoothed EDV - V0
    target_edv: float | None = None
    hold_until: float = 0.0

    def creep(self, weight: float) -> float:
        if self.ref is None or self.filling is None:
            return 0.0
        x = self.gain * weight * (self.filling - self.ref)
        cap = self.up if x > 0 else self.down
        return cap * math.tanh(x / cap)


def failing_weight(ees: float, full: float, none: float) -> float:
    """1 for a failing ventricle (dilates and shrinks with load), 0 for a healthy one."""
    return min(1.0, max(0.0, (none - ees) / (none - full)))


def opening_ratio(stroke_volume_ml: float) -> float:
    """Share of beats on which the aortic valve opens, from what it ejects when it does."""
    x = min(1.0, max(0.0, stroke_volume_ml / FULL_OPENING_ML))
    return MIN_OPENING_RATIO + (1.0 - MIN_OPENING_RATIO) * x * x


class ChamberSize:
    def __init__(self) -> None:
        self.active = False
        self.lv = _Chamber(gain=2.4, up=75.0, down=70.0)
        self.rv = _Chamber(gain=2.0, up=55.0, down=40.0)
        self._sv_allowed: float | None = None  # ejected volume on beats when the valve was free to open
        self._phase = 0.0
        self._held = False

    # ------------------------------------------------------------------ control
    def start(self, sim: MCSSimulation, lv_edv_ml: float | None = None, rv_edv_ml: float | None = None) -> None:
        """Begin at the start of a case: this filling is the reference; a stated size applies at once."""
        self.active = True
        for ch, idx, edv in ((self.lv, LV, lv_edv_ml), (self.rv, RV, rv_edv_ml)):
            now, low = self._measured(sim, idx)
            v0 = (sim.baseline_params.lv if idx == LV else sim.baseline_params.rv).v0
            ch.filling = ch.ref = now - v0
            if edv is not None:
                self._shift(sim, idx, ch, max(edv - now, MIN_CAVITY_ML - low), limit=None)
                ch.anchor = ch.shift

    def steer(self, sim: MCSSimulation, chamber: str, edv_ml: float) -> None:
        """A scenario stage states the size the echo shows now."""
        ch = self.lv if chamber == "lv" else self.rv
        ch.target_edv = edv_ml
        ch.hold_until = sim.time + STEER_HOLD_S

    @staticmethod
    def _measured(sim: MCSSimulation, idx: int) -> tuple[float, float]:
        """Largest and smallest volume over the last beat, mL."""
        v = sim.circ.v[idx]
        return sim.cavity_ml.get(idx, (v, v))

    # ------------------------------------------------------------------ per beat
    def end_beat(self, sim: MCSSimulation, elapsed_s: float, stroke_volume_ml: float) -> None:
        if not self.active:
            return
        self._sizes(sim, elapsed_s)
        self._valve(sim, stroke_volume_ml)

    def _sizes(self, sim: MCSSimulation, T: float) -> None:
        b = sim.baseline_params
        for ch, idx, vp, w in ((self.lv, LV, b.lv, failing_weight(b.lv.ees, 0.9, 1.6)),
                               (self.rv, RV, b.rv, failing_weight(b.rv.ees, 0.25, 0.5))):
            edv, low = self._measured(sim, idx)
            f = edv - vp.v0
            ch.filling = f if ch.filling is None else ch.filling + (f - ch.filling) * (1.0 - math.exp(-T / 3.0))
            if ch.target_edv is not None:
                step = (ch.target_edv - edv) * (1.0 - math.exp(-T / STEER_TAU_S))
                if sim.time >= ch.hold_until:
                    ch.target_edv, ch.ref, ch.anchor = None, ch.filling, ch.shift
            else:
                step = (ch.anchor + ch.creep(w) - ch.shift) * (1.0 - math.exp(-T / CREEP_TAU_S))
                step = max(step, min(0.0, CREEP_FLOOR_ML - edv))
            self._shift(sim, idx, ch, max(step, min(0.0, MIN_CAVITY_ML - low)))

    @staticmethod
    def _shift(sim: MCSSimulation, idx: int, ch: _Chamber, dv: float, limit: float | None = MAX_STEP_ML) -> None:
        """Move the chamber's volume and unstressed volume together (pressure and blood volume neutral)."""
        if limit is not None:
            dv = min(limit, max(-limit, dv))
        if abs(dv) < 1e-3:
            return
        ch.shift += dv
        b = sim.baseline_params
        side = "lv" if idx == LV else "rv"
        vp = getattr(b, side)
        sim.circ.v[idx] += dv
        sim.circ.v[SV] -= dv
        sim._set_baseline(**{side: replace(vp, v0=vp.v0 + dv), "v0_sv": b.v0_sv - dv})
        if idx == LV and sim.impella is not None:
            sim.impella._edv_prev += dv

    def _valve(self, sim: MCSSimulation, sv_ml: float) -> None:
        """Decide whether the aortic valve is free to open on the beat that starts now."""
        if not self._held:
            s = max(0.0, sv_ml)
            self._sv_allowed = s if self._sv_allowed is None else 0.5 * (self._sv_allowed + s)
        supported = ((sim.ecmo is not None and sim.ecmo.mode.value == "VA") or sim.impella is not None
                     or sim.hm3 is not None or sim.temp_lvad is not None)
        ratio = opening_ratio(self._sv_allowed or 0.0) if supported else 1.0
        if ratio >= 0.97:
            self._phase, self._held = 0.0, False
            return
        self._phase += ratio
        self._held = self._phase < 1.0
        if self._held:
            sim.circ.hold_aortic_valve_shut()
        else:
            self._phase -= 1.0


def smoke_density(washout_ml: float, edv_ml: float) -> float:
    """Spontaneous echo contrast, 0 (none) to 1 (dense): how little of the LV is renewed each beat."""
    f = max(0.0, washout_ml) / max(edv_ml, 20.0)
    return min(1.0, max(0.0, (0.11 - f) / 0.08))
