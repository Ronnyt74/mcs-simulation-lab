"""Pressure-volume loops for the left and right ventricles (teaching view).

The ventricles are time-varying elastance chambers (``circulation.py``), so their pressure-volume
loops are not drawn from a template: they are the engine's own LV/RV pressure and volume, sampled
at the waveform rate and closed at each ventricular depolarisation (QRS = end-diastole).

For every closed beat this module derives the classic Suga/Sagawa quantities a trainee reads off
a loop:

* end-diastolic point (EDV, EDP), taken at the QRS;
* end-systolic point (ESV, ESP), the point of maximal (P - P_ext) / (V - V0), i.e. where the loop
  touches the end-systolic pressure-volume relation (ESPVR);
* ESPVR (slope Ees = contractility, intercept V0) and EDPVR (exponential passive filling curve),
  both from the chamber's *current* parameters (inotropes, ischaemia and pacing change them);
* effective arterial elastance Ea = ESP / SV (afterload), and ventriculo-arterial coupling Ea/Ees
  (about 0.6-1.0 in a normal ventricle; it rises as the ventricle fails or the load climbs);
* stroke work (loop area), potential energy and pressure-volume area (PVA = SW + PE, the
  best index of myocardial oxygen consumption), mechanical efficiency SW / PVA;
* valve events (mitral closure, aortic opening, aortic closure, mitral opening) so the four
  phases can be labelled. On VA-ECMO with a closed aortic valve the isovolumic corners vanish,
  and with a microaxial pump or LVAD pulling blood out of the LV in "isovolumic" contraction the
  loop loses its rectangular shape and becomes triangular.

Two reference loops are kept: the patient at case start (T+00:00) and a normal adult heart, so a
change in device settings or drugs can be read as a shift of the loop against a fixed ghost.

P_ext (pericardial + mean intrathoracic pressure) is added to both relations, because the loop is
drawn from cavity pressure, as a conductance catheter would measure it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.models.telemetry import PVLoop, PVLoopSet, PVMetrics, PVReference

if TYPE_CHECKING:  # pragma: no cover
    from app.engine.circulation import VentricleParams

MMHG_ML_TO_J = 1.33322e-4  # 1 mmHg*mL = 133.322 Pa * 1e-6 m3
MAX_POINTS = 120  # per loop sent to the browser
AV_FLOW_THRESHOLD = 5.0  # mL/s: valve counted open above this (same order as the engine's AV threshold)
CAPTURE_DELAY_S = 3.0  # case-start reference loop: first full beat this long after T+00:00


@dataclass
class _Trace:
    v: list[float] = field(default_factory=list)
    p: list[float] = field(default_factory=list)
    inflow: list[float] = field(default_factory=list)  # mitral / tricuspid flow, mL/s
    outflow: list[float] = field(default_factory=list)  # aortic / pulmonic flow, mL/s

    def add(self, v: float, p: float, q_in: float, q_out: float) -> None:
        self.v.append(v)
        self.p.append(p)
        self.inflow.append(q_in)
        self.outflow.append(q_out)


def _first(xs: list[float], start: int, pred) -> int | None:  # type: ignore[no-untyped-def]
    for i in range(start, len(xs)):
        if pred(xs[i]):
            return i
    return None


def shoelace_area(v: list[float], p: list[float]) -> float:
    """Area enclosed by the (closed) loop, mmHg*mL."""
    n = len(v)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        j = (i + 1) % n
        s += v[i] * p[j] - v[j] * p[i]
    return abs(s) / 2.0


def edpvr(vol: float, vp: "VentricleParams", p_ext: float) -> float:
    dv = vol - vp.v0
    return vp.edpvr_a * (math.exp(min(vp.edpvr_b * dv, 50.0)) - 1.0) + p_ext


def _edpvr_integral(v_to: float, vp: "VentricleParams") -> float:
    """Integral of the passive (EDPVR) pressure from V0 to v_to, mmHg*mL."""
    x = max(0.0, v_to - vp.v0)
    b = vp.edpvr_b
    if b <= 0.0:
        return 0.0
    return vp.edpvr_a * ((math.exp(min(b * x, 50.0)) - 1.0) / b - x)


def analyse(trace: _Trace, vp: "VentricleParams", p_ext: float, ees_scale: float = 1.0, chamber: str = "lv",
            valve_opened: bool | None = None) -> PVLoop | None:
    """Turn one beat's samples into a loop with its derived quantities."""
    v, p = trace.v, trace.p
    n = len(v)
    if n < 8:
        return None
    ees = vp.ees * ees_scale
    edv, edp = v[0], p[0]
    # End-systole: maximal (P - P_ext) / (V - V0) during the first half of the beat or so.
    best_i, best_e = 0, -1e9
    for i in range(n):
        dv = v[i] - vp.v0
        if dv <= 1.0:
            continue
        e = (p[i] - p_ext) / dv
        if e > best_e:
            best_e, best_i = e, i
    esv, esp = v[best_i], p[best_i]
    v_max, v_min = max(v), min(v)
    sv = max(0.0, v_max - v_min)
    sw = shoelace_area(v, p)
    pe = max(0.0, 0.5 * max(0.0, esp - p_ext) * max(0.0, esv - vp.v0) - _edpvr_integral(esv, vp))
    pva = sw + pe
    ea = esp / sv if sv >= 8.0 else None  # no meaningful Ea line when the chamber barely ejects
    # Valve events (indices into the full trace)
    i_ao = _first(trace.outflow, 0, lambda q: q > AV_FLOW_THRESHOLD)
    i_ac = _first(trace.outflow, i_ao, lambda q: q <= AV_FLOW_THRESHOLD) if i_ao is not None else None
    i_mo = _first(trace.inflow, i_ac if i_ac is not None else max(best_i, 1), lambda q: q > AV_FLOW_THRESHOLD)
    ejected = i_ao is not None if valve_opened is None else valve_opened
    if not ejected:
        i_ao = i_ac = None

    # Downsample (keep the event samples so the corners stay sharp)
    keep = {0, n - 1, best_i} | {i for i in (i_ao, i_ac, i_mo) if i is not None}
    step = max(1, math.ceil(n / MAX_POINTS))
    idx = sorted(set(range(0, n, step)) | keep)
    pos = {i: k for k, i in enumerate(idx)}
    pts = [[round(v[i], 1), round(p[i], 1)] for i in idx]

    def ev(i: int | None) -> int | None:
        return pos.get(i) if i is not None else None

    return PVLoop(
        chamber=chamber,  # type: ignore[arg-type]
        points=pts,
        edv=round(edv, 1),
        edp=round(edp, 1),
        esv=round(esv, 1),
        esp=round(esp, 1),
        stroke_volume=round(sv, 1),
        ejection_fraction=round(sv / edv, 3) if edv > 1.0 else 0.0,
        ees=round(ees, 3),
        v0=round(vp.v0, 1),
        p_ext=round(p_ext, 1),
        edpvr_a=vp.edpvr_a,
        edpvr_b=vp.edpvr_b,
        ea=None if ea is None else round(ea, 3),
        coupling=None if ea is None or ees <= 0 else round(ea / ees, 2),  # Ea/Ees, the usual convention
        stroke_work_mmhg_ml=round(sw),
        stroke_work_j=round(sw * MMHG_ML_TO_J, 3),
        potential_energy_mmhg_ml=round(pe),
        pva_mmhg_ml=round(pva),
        efficiency=round(sw / pva, 2) if pva > 1.0 else None,
        peak_pressure=round(max(p), 1),
        valve_opened=ejected,
        i_valve_open=ev(i_ao),
        i_end_systole=ev(best_i),
        i_valve_close=ev(i_ac),
        i_inflow_open=ev(i_mo),
    )


def _metrics(lv: PVLoop | None, rv: PVLoop | None) -> PVMetrics:
    def g(loop: PVLoop | None, k: str) -> float | None:
        return None if loop is None else getattr(loop, k)

    return PVMetrics(
        lv_edv=g(lv, "edv"), lv_edp=g(lv, "edp"), lv_esv=g(lv, "esv"), lv_esp=g(lv, "esp"),
        lv_sv=g(lv, "stroke_volume"), lv_ees=g(lv, "ees"), lv_ea=g(lv, "ea"), lv_coupling=g(lv, "coupling"),
        lv_sw_j=g(lv, "stroke_work_j"), lv_pva=g(lv, "pva_mmhg_ml"), lv_efficiency=g(lv, "efficiency"),
        lv_valve_opened=bool(lv.valve_opened) if lv is not None else None,
        rv_edv=g(rv, "edv"), rv_edp=g(rv, "edp"), rv_esv=g(rv, "esv"), rv_esp=g(rv, "esp"),
        rv_sv=g(rv, "stroke_volume"), rv_ees=g(rv, "ees"), rv_ea=g(rv, "ea"), rv_coupling=g(rv, "coupling"),
        rv_sw_j=g(rv, "stroke_work_j"),
    )


_NORMAL: PVReference | None = None


def normal_reference() -> PVReference:
    """Loops of a healthy adult at rest (default parameters, no variability), computed once."""
    global _NORMAL
    if _NORMAL is None:
        from app.engine.circulation import CirculationParams
        from app.engine.mcs_coupling import MCSSimulation

        sim = MCSSimulation(CirculationParams(variability=0.0))
        sim.run(10.0)
        lv, rv = sim.pv.last_lv, sim.pv.last_rv
        _NORMAL = PVReference(label="Normal heart", lv=lv, rv=rv)
    return _NORMAL


class PVLoopRecorder:
    """Collects LV/RV pressure-volume samples and closes a loop at every ventricular beat."""

    def __init__(self) -> None:
        self._lv = _Trace()
        self._rv = _Trace()
        self.last_lv: PVLoop | None = None
        self.last_rv: PVLoop | None = None
        self.beat_seq = 0  # closed loops so far
        self._sent_seq = 0
        self.case_start: PVReference | None = None

    def sample(self, v_lv: float, p_lv: float, q_mitral: float, q_aortic: float,
               v_rv: float, p_rv: float, q_tricuspid: float, q_pulmonic: float) -> None:
        self._lv.add(v_lv, p_lv, q_mitral, q_aortic)
        self._rv.add(v_rv, p_rv, q_tricuspid, q_pulmonic)

    def close_beat(self, lv_params: "VentricleParams", rv_params: "VentricleParams", p_ext: float,
                   ees_scale: float, pause: bool, sim_time: float, time_origin: float, lv_valve_opened: bool | None = None) -> None:
        lv_t, rv_t = self._lv, self._rv
        self._lv, self._rv = _Trace(), _Trace()
        if pause:
            return
        lv = analyse(lv_t, lv_params, p_ext, ees_scale, "lv", lv_valve_opened)
        rv = analyse(rv_t, rv_params, p_ext, ees_scale, "rv")
        if lv is None:
            return
        self.last_lv, self.last_rv = lv, rv
        self.beat_seq += 1
        if self.case_start is None and time_origin > 0.0 and sim_time >= time_origin + CAPTURE_DELAY_S:
            self.case_start = PVReference(label="Case start", lv=lv, rv=rv, at_s=round(sim_time - time_origin, 1))

    def reset_case_start(self) -> None:
        self.case_start = None

    def metrics(self) -> PVMetrics | None:
        if self.last_lv is None:
            return None
        return _metrics(self.last_lv, self.last_rv)

    def take_new(self) -> PVLoopSet | None:
        """The newest closed loops, once (None if no beat closed since the last call)."""
        if self.beat_seq == self._sent_seq or self.last_lv is None:
            return None
        self._sent_seq = self.beat_seq
        return PVLoopSet(seq=self.beat_seq, lv=self.last_lv, rv=self.last_rv, case_start=self.case_start, normal=normal_reference())
