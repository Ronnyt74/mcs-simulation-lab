"""12-lead EKG generated from the live engine state.

What is live (read from the engine at the moment of acquisition):
    * every atrial and ventricular depolarisation of the last 10 s from the conduction system
      (``rhythm.ConductionSystem.history``): sinus, AF, complete heart block, junctional, VT, paced beats,
      pauses, and the temporary pacemaker's delivered stimuli (with or without capture);
    * potassium (peaked T, wide QRS and flat P when high; flat T, ST sag and U waves when low);
    * pericardial pressure (low voltage, electrical alternans with a large free effusion);
    * pulmonary artery and filling pressures (RV strain pattern, P pulmonale, left atrial abnormality);
    * perfusion (diffuse subendocardial ischaemia with ST elevation in aVR when MAP is low and demand high);
    * devices: pacing artifact size from the lead type, durable LVAD electromagnetic interference,
      CRRT roller-pump artifact that can mimic flutter.

What is scenario-authored (``models.ecg.ECGSubstrate``): infarct territory and age, bundle branch
block, LVH, myocarditis, post-operative pericarditis.

Model. Every wave of a beat is a cardiac dipole: an asymmetric Gaussian in time pointing along a 3-D
vector (x = patient's left, y = inferior, z = anterior). A limb lead sees the projection of the vector
on its frontal-plane axis (III, aVR, aVL and aVF therefore obey Einthoven's and Goldberger's laws
exactly); a precordial lead sees the projection on its horizontal-plane direction times a proximity
gain. Infarcts subtract early forces pointing at the territory (Q waves) and add an injury current
toward it (ST elevation there, reciprocal depression opposite). Teaching model, not a forward
solution of the torso. The engine does not draw the tracing: it sends the templates and the beat
timeline and the browser renders the paper (components/imaging/ekgRender.ts) with the same maths.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from statistics import median
from typing import TYPE_CHECKING

from app.models.ecg import ECGSubstrate
from app.models.telemetry import (
    ECGArtifact,
    ECGBeat,
    ECGComponent,
    ECGLeadMeasure,
    ECGMeasurements,
    ECGTemplate,
    ECGTracing,
)

if TYPE_CHECKING:  # pragma: no cover
    from app.engine.mcs_coupling import MCSSimulation

EKG_ACQUIRE_DELAY_S = 25.0  # RN places the 10 electrodes; the cart records the 10 s ending here
EKG_PRINT_S = 5.0  # cart analyses and prints
WINDOW_S = 10.0

LEADS = ("I", "II", "III", "aVR", "aVL", "aVF", "V1", "V2", "V3", "V4", "V5", "V6")
_LIMB_ANGLE = {"I": 0.0, "II": 60.0, "III": 120.0, "aVR": -150.0, "aVL": -30.0, "aVF": 90.0}
_AUG = math.sqrt(3.0) / 2.0  # Goldberger augmented leads: aVR = -(I+II)/2 etc.
_PRECORDIAL = {"V1": (115.0, 1.45), "V2": (92.0, 2.2), "V3": (72.0, 2.2), "V4": (55.0, 1.95), "V5": (30.0, 1.55), "V6": (5.0, 1.2)}
SPIKE_V = {"A": (0.2, 0.8, 0.3), "V": (0.3, -0.8, -0.3)}
AF_V = (0.1, 0.4, 0.6)

Vec = tuple[float, float, float]


def lead_axis(lead: str) -> Vec:
    """Unit direction (times gain) that a lead projects the dipole onto."""
    if lead in _LIMB_ANGLE:
        a = math.radians(_LIMB_ANGLE[lead])
        g = _AUG if lead.startswith("aV") else 1.0
        return (g * math.cos(a), g * math.sin(a), 0.0)
    phi, g = _PRECORDIAL[lead]
    p = math.radians(phi)
    return (g * math.cos(p), 0.0, g * math.sin(p))


def _dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _add(a: Vec, b: Vec, k: float = 1.0) -> Vec:
    return (a[0] + k * b[0], a[1] + k * b[1], a[2] + k * b[2])


def _scale(a: Vec, k: float) -> Vec:
    return (a[0] * k, a[1] * k, a[2] * k)


def _unit(a: Vec) -> Vec:
    n = math.sqrt(_dot(a, a)) or 1.0
    return _scale(a, 1.0 / n)


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return min(hi, max(lo, x))


TERRITORY: dict[str, Vec] = {
    "anterior": _unit((0.45, -0.45, 0.85)),
    "anteroseptal": _unit((-0.15, 0.0, 1.0)),
    "anterolateral": _unit((0.75, -0.25, 0.6)),
    "lateral": _unit((0.9, -0.4, 0.05)),
    "inferior": _unit((-0.15, 1.0, -0.05)),
    "inferior_rv": _unit((-0.5, 1.0, 0.3)),
    "inferoposterior": _unit((0.2, 0.85, -0.55)),
    "posterior": _unit((0.2, 0.05, -1.0)),
}
TERRITORY_LABEL = {
    "anterior": "anterior", "anteroseptal": "anteroseptal", "anterolateral": "anterolateral", "lateral": "lateral",
    "inferior": "inferior", "inferior_rv": "inferior with right ventricular involvement",
    "inferoposterior": "inferoposterior", "posterior": "posterior",
}


# ----------------------------------------------------------------------------- live context
@dataclass
class ECGContext:
    substrate: ECGSubstrate = field(default_factory=ECGSubstrate)
    potassium: float = 4.0
    pericardial_pressure: float = 0.0
    post_op_collection: bool = False
    pa_mean: float = 15.0
    pcwp: float = 10.0
    cvp: float = 6.0
    map: float = 90.0
    heart_rate: float = 75.0
    lactate: float = 1.0
    hemoglobin: float = 13.0
    sex: str = "M"
    age: int = 58
    pacer_lead: str | None = None  # epicardial | transvenous
    seed: int = 1


def _g(t: float, w1: float, w2: float, v: Vec, qrs: bool = False) -> ECGComponent:
    return ECGComponent(t=round(t, 4), w1=round(w1, 4), w2=round(w2, 4), v=(round(v[0], 4), round(v[1], 4), round(v[2], 4)), qrs=qrs)


def _qt(t: float, w1: float, w2: float, v: Vec) -> ECGComponent:
    return ECGComponent(t=round(t, 4), w1=round(w1, 4), w2=round(w2, 4), v=(round(v[0], 4), round(v[1], 4), round(v[2], 4)), anchor="qt")


def _plateau(start: float, end_from_qt: float, v: Vec) -> ECGComponent:
    return ECGComponent(t=round(start, 4), w1=0.012, w2=0.012, v=(round(v[0], 4), round(v[1], 4), round(v[2], 4)), t1=round(end_from_qt, 4))


def _voltage(ctx: ECGContext) -> float:
    """QRS voltage scaling: sex, age, pericardial fluid, myocarditis, a little patient-to-patient spread."""
    v = 1.0
    if ctx.sex == "F":
        v *= 0.88
    if ctx.age > 70:
        v *= 0.92
    pp = ctx.pericardial_pressure
    if pp > 4.0:
        v *= 1.0 - (0.30 if ctx.post_op_collection else 0.5) * _clamp((pp - 4.0) / 14.0)
    if ctx.substrate.myocarditis:
        v *= 0.5
    v *= 0.93 + 0.14 * ((ctx.seed * 37) % 100) / 100.0
    return v


def _injury(ctx: ECGContext) -> tuple[Vec, Vec, Vec, float]:
    """ST injury vector, extra T vector, Q (early force removal) vector, and the ST scaling used."""
    s = ctx.substrate
    st: Vec = (0.0, 0.0, 0.0)
    tw: Vec = (0.0, 0.0, 0.0)
    q: Vec = (0.0, 0.0, 0.0)
    if s.infarct_territory:
        u = TERRITORY[s.infarct_territory]
        st_k, t_k, q_k = {"hyperacute": (0.12, 0.42, 0.0), "acute": (0.28, 0.22, 0.12), "evolving": (0.09, -0.55, 0.5), "old": (0.0, -0.12, 0.55)}[s.infarct_stage]
        st, tw, q = _scale(u, st_k), _scale(u, t_k), _scale(u, -q_k)
    if s.pericarditis:
        st = _add(st, _unit((0.5, 0.65, 0.45)), 0.10)
    # demand (subendocardial) ischaemia: ST vector toward the base / aVR
    demand = _clamp((64.0 - ctx.map) / 18.0) * _clamp(max((ctx.heart_rate - 95.0) / 30.0, (ctx.lactate - 3.0) / 4.0, (8.0 - ctx.hemoglobin) / 2.0))
    if demand > 0.05:
        st = _add(st, _unit((-0.55, -0.65, -0.25)), 0.14 * demand)
    k = ctx.potassium
    if k < 3.4:
        st = _add(st, _unit((0.45, 0.55, 0.3)), -0.05 * _clamp((3.4 - k) / 0.8))
    return st, tw, q, demand


def build_templates(ctx: ECGContext) -> tuple[dict[str, ECGTemplate], float]:
    """Beat templates keyed 'A:native', 'V:paced', ... and the alternans fraction."""
    s = ctx.substrate
    volt = _voltage(ctx)
    k = ctx.potassium
    hyper = _clamp((k - 5.3) / 2.0, 0.0, 1.5)  # peaked T from ~5.5
    widen = 1.0 + 0.22 * _clamp((k - 6.5) / 1.5, 0.0, 1.2)  # QRS widening > 6.5
    hypo = _clamp((3.5 - k) / 1.0)
    rv_strain = _clamp((ctx.pa_mean - 30.0) / 18.0)
    p_pulm = max(rv_strain, _clamp((ctx.cvp - 14.0) / 8.0))
    lae = _clamp((ctx.pcwp - 20.0) / 10.0)
    st_v, t_extra, q_v, _ = _injury(ctx)

    # ---------------- atria
    p_flat = 1.0 - _clamp((k - 6.5) / 1.5)  # P waves fade with severe hyperkalaemia
    ra = _scale((0.02, 0.11 * (1 + 1.3 * p_pulm), 0.05 * (1 + 0.6 * p_pulm)), p_flat)
    la = _scale((0.085, 0.045, -0.055 * (1 + 1.6 * lae)), p_flat)
    p_dir = _unit(_add(ra, la))
    ta_k = 0.035 if s.pericarditis else 0.012
    a_native = ECGTemplate(comps=[_g(0.035, 0.018, 0.02, ra), _g(0.068, 0.02, 0.022, la), _g(0.12, 0.05, 0.05, _scale(p_dir, -ta_k))])
    a_paced = ECGTemplate(comps=[_g(0.045, 0.02, 0.022, _scale(ra, 0.9)), _g(0.08, 0.022, 0.024, _scale(la, 1.05)), _g(0.13, 0.05, 0.05, _scale(p_dir, -ta_k))])
    a_retro = ECGTemplate(comps=[_g(0.04, 0.02, 0.025, _scale((-0.03, -0.12, 0.03), p_flat))])

    # ---------------- native ventricular (supraventricular conduction)
    t_norm: Vec = (0.36, 0.42, 0.2)
    st_extra: Vec = (0.0, 0.0, 0.0)
    qrs_s = 0.092
    qt_extra = 0.0
    if s.conduction == "lbbb":
        comps = [_g(0.032, 0.018, 0.018, (0.38, 0.12, -0.3), True), _g(0.078, 0.024, 0.024, (0.75, 0.28, -0.85), True),
                 _g(0.122, 0.02, 0.022, (0.68, 0.22, -0.45), True)]
        qrs_s, qt_extra = 0.152, 0.04
        t_norm = (-0.28, -0.1, 0.38)
        st_extra = (-0.09, -0.02, 0.13)
    else:
        sept: Vec = (-0.15, 0.08, 0.2)
        ant: Vec = (0.42, 0.55, 0.32)
        fw: Vec = (0.92, 0.5, -0.5)
        bas: Vec = (-0.15, -0.22, -0.45)
        if s.conduction == "lafb":
            sept, ant, fw = (-0.12, 0.25, 0.18), (0.45, 0.2, 0.32), (0.8, -0.62, -0.45)
            qrs_s = 0.102
        if s.lvh:
            fw, bas = _scale(fw, 1.75), _scale(bas, 1.35)
        comps = [_g(0.014, 0.009, 0.008, sept, True), _g(0.033, 0.012, 0.011, ant, True), _g(0.048, 0.012, 0.012, fw, True),
                 _g(0.07, 0.011, 0.012, bas, True)]
        if s.conduction == "rbbb":
            comps.append(_g(0.106, 0.018, 0.024, (-0.42, 0.05, 0.55), True))
            qrs_s, qt_extra = 0.132, 0.02
            t_extra = _add(t_extra, (0.08, 0.0, -0.22))
        if rv_strain > 0.0 and s.conduction != "rbbb":
            comps.append(_g(0.076, 0.012, 0.014, _scale((-0.5, 0.4, 0.55), 0.55 * rv_strain), True))
            t_extra = _add(t_extra, _scale((0.15, 0.05, -0.45), 0.6 * rv_strain))
    if s.lvh:
        strain = _unit((0.85, 0.2, -0.4))
        t_extra = _add(t_extra, strain, -0.55)
        st_extra = _add(st_extra, strain, -0.07)
    if s.myocarditis:
        t_extra = _add(t_extra, _unit(t_norm), -0.42)
    if any(q_v):
        comps.append(_g(0.022, 0.012, 0.016, q_v, True))

    def finish(qcomps: list[ECGComponent], t_vec: Vec, qrs: float, qtx: float, st_vec: Vec) -> ECGTemplate:
        out: list[ECGComponent] = []
        for c in qcomps:  # voltage + potassium widening
            out.append(c.model_copy(update={"t": round(c.t * widen, 4), "w1": round(c.w1 * widen, 4), "w2": round(c.w2 * widen, 4),
                                            "v": tuple(round(x * volt, 4) for x in c.v)}))
        qrs_w = qrs * widen
        tv = _scale(t_vec, (0.55 + 0.45 * volt) * (1.0 + 1.5 * hyper) * (1.0 - 0.6 * hypo))
        tw1, tw2 = (0.056 - 0.02 * min(hyper, 1.0), 0.04 - 0.012 * min(hyper, 1.0))
        out.append(_qt(-0.085 + 0.01 * min(hyper, 1.0), tw1, tw2, tv))
        if hypo > 0.0:
            out.append(_qt(0.075, 0.04, 0.05, _scale(_unit(t_norm), 0.13 * hypo)))
        if any(abs(x) > 1e-4 for x in st_vec):
            out.append(_plateau(qrs_w + 0.004, -0.085, st_vec))
        return ECGTemplate(comps=out, qrs_s=round(qrs_w, 3), qt_extra_s=round(qtx + 0.06 * hypo + 0.015 * (widen - 1.0) * 4, 3))

    v_native = finish(comps, _add(t_norm, t_extra), qrs_s, qt_extra, _add(st_v, st_extra))

    # ---------------- paced ventricular beats
    if ctx.pacer_lead == "transvenous":  # RV apex: superior axis, LBBB-like
        pc = [_g(0.055, 0.03, 0.03, (0.25, -0.6, -0.5), True), _g(0.118, 0.035, 0.03, (0.5, -0.4, -0.5), True)]
        pt: Vec = (-0.2, 0.32, 0.36)
    else:  # epicardial wires on the RV free wall: LBBB-like, normal-to-left axis
        pc = [_g(0.055, 0.03, 0.03, (0.5, 0.1, -0.6), True), _g(0.118, 0.035, 0.03, (0.62, -0.12, -0.42), True)]
        pt = (-0.32, -0.05, 0.36)
    v_paced = finish(pc, pt, 0.16, 0.05, _scale(_unit(pt), 0.06))
    # ---------------- ventricular tachycardia (scar-related, RBBB-like, superior axis)
    vt = [_g(0.065, 0.035, 0.035, (-0.35, -0.9, 0.75), True), _g(0.14, 0.04, 0.035, (-0.15, -0.5, 0.35), True)]
    v_vt = finish(vt, (0.25, 0.5, -0.4), 0.18, 0.06, (0.0, 0.0, 0.0))

    alternans = 0.24 if ctx.pericardial_pressure > 12.0 and not ctx.post_op_collection else 0.0
    return {"A:native": a_native, "A:paced": a_paced, "A:retro": a_retro, "V:native": v_native, "V:paced": v_paced, "V:vt": v_vt}, alternans


# ----------------------------------------------------------------------------- synthesis
def _asym(x: float, c: float, w1: float, w2: float) -> float:
    w = w1 if x < c else w2
    z = (x - c) / max(w, 1e-4)
    return math.exp(-0.5 * z * z) if abs(z) < 6.0 else 0.0


def _sig(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-40.0, min(40.0, x))))


def qt_of(tpl: ECGTemplate, rr: float) -> float:
    return tpl.qt_k * math.sqrt(max(0.25, min(rr, 2.5))) + tpl.qt_extra_s


def template_value(tpl: ECGTemplate, axis: Vec, d: float, rr: float = 0.8, qrs_scale: float = 1.0) -> float:
    """Value of one beat in one lead, d seconds after its depolarisation."""
    qt = qt_of(tpl, rr)
    v = 0.0
    for c in tpl.comps:
        amp = _dot(c.v, axis) * (qrs_scale if c.qrs else 1.0)
        if amp == 0.0:
            continue
        if c.t1 is not None:
            end = qt + c.t1
            v += amp * _sig((d - c.t) / c.w1) * _sig((end - d) / c.w1)
        else:
            centre = c.t + (qt if c.anchor == "qt" else 0.0)
            v += amp * _asym(d, centre, c.w1, c.w2)
    return v


def lead_value(tr: ECGTracing, lead: str, t: float) -> float:
    """Lead voltage (mV) at time t of the acquisition (noise-free; the browser adds artifact)."""
    axis = lead_axis(lead)
    v = 0.0
    for b in tr.beats:
        d = t - b.t
        if d < -0.05 or d > 1.4:
            continue
        tpl = tr.templates.get(f"{b.ch}:{b.kind}")
        if tpl is None:
            continue
        v += template_value(tpl, axis, d, b.rr, 1.0 - tr.alternans if b.alt else 1.0)
    for ts, ch in tr.spikes:
        if 0.0 <= t - ts < 0.004:
            p = _dot(SPIKE_V[ch], axis)
            v += tr.spike_mv * (0.35 + 0.65 * abs(p)) * (1 if p >= 0 else -1)
    if tr.af_mv > 0:
        p = _dot(AF_V, axis)
        v += tr.af_mv * p * (math.sin(2 * math.pi * 6.1 * t) + 0.6 * math.sin(2 * math.pi * 8.7 * t + 1.3) + 0.4 * math.sin(2 * math.pi * 5.3 * t + 0.4))
    return v


# ----------------------------------------------------------------------------- bedside monitor lead II
@dataclass
class MonitorECG:
    """Beat templates the bedside monitor draws lead II from, refreshed every beat, so the monitor shows
    the same ST segments, T waves, voltage, alternans and paced morphology as a 12-lead taken now."""

    templates: dict[str, ECGTemplate]
    alternans: float = 0.0
    af_mv: float = 0.0
    lead: str = "II"


def monitor_templates(sim: MCSSimulation) -> MonitorECG | None:
    if sim.hemodynamics is None:
        return None
    ctx = context_from_sim(sim)
    templates, alternans = build_templates(ctx)
    return MonitorECG(templates=templates, alternans=alternans, af_mv=0.06 if sim.circ.params.rhythm == "afib_rvr" else 0.0,
                      lead=getattr(sim, "monitor_lead", "II"))


def monitor_value(cond, t: float, mon: MonitorECG) -> float:  # noqa: ANN001 - rhythm.ConductionSystem
    """Monitor lead II (mV) at time t from the recent depolarisations; pacing spikes drawn upward once each,
    as monitors with pacer enhancement do."""
    axis = lead_axis(mon.lead)
    v = 0.0
    v_seen = 0
    for ev in reversed(cond.events):
        d = t - ev.t
        if d < -0.05 or d > 1.4:
            continue
        tpl = mon.templates.get(f"{ev.chamber}:{ev.kind}")
        if tpl is None:
            continue
        alt = False
        if ev.chamber == "V":
            alt = mon.alternans > 0 and (cond.v_count - v_seen) % 2 == 0
            v_seen += 1
        v += template_value(tpl, axis, d, ev.period if ev.chamber == "V" else 0.8, 1.0 - mon.alternans if alt else 1.0)
    if mon.af_mv > 0:
        p = _dot(AF_V, axis)
        v += mon.af_mv * p * (math.sin(2 * math.pi * 6.1 * t) + 0.6 * math.sin(2 * math.pi * 8.7 * t + 1.3) + 0.4 * math.sin(2 * math.pi * 5.3 * t + 0.4))
    if cond.spikes:
        v += 1.3 if "V" in cond.spikes else 0.9
        cond.spikes.clear()
    return v


# ----------------------------------------------------------------------------- measurements and read
def _area_vec(tpl: ECGTemplate, which: str) -> Vec:
    acc: Vec = (0.0, 0.0, 0.0)
    for c in tpl.comps:
        if c.t1 is not None:
            continue
        if which == "qrs" and not c.qrs:
            continue
        if which == "t" and (c.qrs or c.anchor != "qt" or c.t > 0.0):
            continue
        if which == "p" and (c.qrs or c.anchor == "qt" or c.v == (0.0, 0.0, 0.0) or c.t > 0.1):
            continue
        acc = _add(acc, c.v, (c.w1 + c.w2))
    return acc


def _frontal_axis(v: Vec) -> int:
    a = round(math.degrees(math.atan2(v[1], v[0])))
    return a - 360 if a > 180 else a


def lead_measures(tpl: ECGTemplate, rr: float) -> list[ECGLeadMeasure]:
    out = []
    j = tpl.qrs_s
    qt = qt_of(tpl, rr)
    st_at = j + 0.02  # near the J point, before the T upstroke (STEMI criteria are J-point criteria)
    for lead in LEADS:
        ax = lead_axis(lead)
        qrs_only = ECGTemplate(comps=[c for c in tpl.comps if c.qrs], qrs_s=tpl.qrs_s)
        xs = [template_value(qrs_only, ax, i * 0.002, rr) for i in range(int((j + 0.02) / 0.002))]
        hi, lo = max(xs), min(xs)
        first = next((i for i, x in enumerate(xs) if abs(x) > 0.05), None)
        q = False
        if first is not None and xs[first] < 0:
            back = next((i for i in range(first, len(xs)) if xs[i] > 0.0), len(xs))
            q = (back - first) * 0.002 >= 0.03 and min(xs[first:back]) < -0.1
        st = template_value(tpl, ax, st_at, rr) - template_value(qrs_only, ax, st_at, rr)
        out.append(ECGLeadMeasure(lead=lead, st_mv=round(st, 3), qrs_pp_mv=round(hi - lo, 2), q_wave=q))
    return out


def _rhythm_name(sim_rhythm: str, beats: list[ECGBeat], spikes: list[tuple[float, str]], rate: int) -> tuple[str, list[str]]:
    notes: list[str] = []
    v = [b for b in beats if b.ch == "V" and 0.0 <= b.t <= WINDOW_S]
    a = [b for b in beats if b.ch == "A" and 0.0 <= b.t <= WINDOW_S]
    if not v:
        return "Ventricular asystole" + (" with P waves only" if a else ""), notes
    kinds = [b.kind for b in v]
    n_paced = kinds.count("paced")
    a_paced = sum(1 for b in a if b.kind == "paced")
    s_v = [t for t, ch in spikes if ch == "V" and 0 <= t <= WINDOW_S]
    s_a = [t for t, ch in spikes if ch == "A" and 0 <= t <= WINDOW_S]
    v_times = [b.t for b in v if b.kind == "paced"]
    a_times = [b.t for b in a if b.kind == "paced"]
    lost_v = sum(1 for t in s_v if not any(abs(t - x) < 0.01 for x in v_times))
    lost_a = sum(1 for t in s_a if not any(abs(t - x) < 0.01 for x in a_times))
    if lost_v:
        notes.append(f"Ventricular pacing spikes without capture ({lost_v} of {len(s_v)})")
    if lost_a and sim_rhythm != "afib_rvr":
        notes.append(f"Atrial pacing spikes without capture ({lost_a} of {len(s_a)})")
    gaps = [b2.t - b1.t for b1, b2 in zip(v, v[1:])]
    if gaps and max(gaps) > 2.5:
        notes.append(f"Ventricular pause of {max(gaps):.1f} s")
    if n_paced >= 0.6 * len(v):
        if a_paced >= 0.6 * len(a) and a:
            name = "AV sequential (dual-chamber) paced rhythm"
        elif sim_rhythm == "afib_rvr":
            name = "Atrial fibrillation with ventricular pacing"
        else:
            name = "Ventricular-paced rhythm"
            if sim_rhythm == "complete_heart_block" or (a and sim_rhythm != "sinus"):
                name += " with AV dissociation (underlying complete heart block)"
        return name, notes
    if n_paced:
        notes.append(f"Intermittent ventricular pacing ({n_paced} of {len(v)} beats)")
    if kinds.count("vt") >= 0.5 * len(v):
        return "Monomorphic ventricular tachycardia" + (" with AV dissociation" if a else ""), notes
    if sim_rhythm == "afib_rvr":
        return "Atrial fibrillation " + ("with rapid ventricular response" if rate > 100 else "with controlled ventricular response" if rate >= 60 else "with slow ventricular response"), notes
    if sim_rhythm == "complete_heart_block":
        if a_paced:
            notes.append("Atrial pacing spikes capture the atrium, but the paced P waves do not conduct to the ventricles")
        return f"Complete heart block with a {'narrow-complex junctional' if rate >= 40 else 'slow'} escape rhythm", notes
    if sim_rhythm == "junctional":
        if a_paced >= 0.6 * max(1, len(a)) and a_paced:
            return "Atrial-paced rhythm", notes
        return "Junctional rhythm" + (" with retrograde P waves" if any(b.kind == "retro" for b in a) else ""), notes
    if a_paced >= 0.6 * max(1, len(a)) and a_paced:
        return "Atrial-paced rhythm", notes
    if rate > 100:
        return "Sinus tachycardia", notes
    if rate < 60:
        return "Sinus bradycardia", notes
    return "Normal sinus rhythm", notes


def _lead_list(leads: list[str]) -> str:
    order = [lead for lead in LEADS if lead in leads]
    pre = [lead for lead in order if lead.startswith("V")]
    limb = [lead for lead in order if not lead.startswith("V")]
    parts = []
    if len(pre) >= 3 and [int(x[1]) for x in pre] == list(range(int(pre[0][1]), int(pre[-1][1]) + 1)):
        parts.append(f"{pre[0]}-{pre[-1]}")
    else:
        parts += pre
    parts += limb
    return ", ".join(parts)


def interpret(ctx: ECGContext, tr: ECGTracing, m: ECGMeasurements, leads: list[ECGLeadMeasure], rhythm: str,
              rhythm_notes: list[str], dominant: str, demand: float) -> list[str]:
    s = ctx.substrate
    out = [rhythm + (f", ventricular rate {m.vent_rate}" if m.vent_rate else "")]
    out += rhythm_notes
    wide = dominant != "V:native"
    if dominant == "V:native":
        if s.conduction == "lbbb":
            out.append("Left bundle branch block")
        elif s.conduction == "rbbb":
            out.append("Right bundle branch block")
        elif s.conduction == "lafb":
            out.append("Left anterior fascicular block")
        if m.qrs_ms >= 120 and s.conduction == "normal":
            out.append(f"Wide QRS ({m.qrs_ms} ms), nonspecific intraventricular conduction delay")
        if m.qrs_axis < -30 and s.conduction != "lafb":
            out.append("Left axis deviation")
        elif m.qrs_axis > 100:
            out.append("Right axis deviation")
    by = {lm.lead: lm for lm in leads}
    limb_pp = [by[x].qrs_pp_mv for x in ("I", "II", "III", "aVR", "aVL", "aVF")]
    pre_pp = [by[x].qrs_pp_mv for x in ("V1", "V2", "V3", "V4", "V5", "V6")]
    if dominant == "V:native" and max(limb_pp) < 0.5 and max(pre_pp) < 1.0:
        out.append("Low QRS voltage in limb and precordial leads")
    elif dominant == "V:native" and max(limb_pp) < 0.5:
        out.append("Low QRS voltage in the limb leads")
    if tr.alternans > 0:
        out.append("Electrical alternans: with low voltage and tachycardia, consider a large pericardial effusion / tamponade")
    if dominant == "V:native" and s.lvh and by["V1"].qrs_pp_mv > 0:
        out.append("Left ventricular hypertrophy with repolarisation abnormality (strain)")
    if not wide:
        ste = [lm.lead for lm in leads if lm.lead != "aVR" and lm.st_mv >= (0.15 if lm.lead in ("V2", "V3") else 0.1)]
        std = [lm.lead for lm in leads if lm.lead != "aVR" and lm.st_mv <= -0.05]
        qw = [lm.lead for lm in leads if lm.q_wave and lm.lead not in ("aVR", "III", "V1")] if s.infarct_territory else []
        if s.infarct_territory and s.infarct_stage in ("acute", "hyperacute") and ste:
            label = TERRITORY_LABEL[s.infarct_territory]
            line = f"ST elevation in {_lead_list(ste)}"
            if std:
                line += f" with reciprocal ST depression in {_lead_list(std)}"
            line += f": acute {label} STEMI" if s.infarct_stage == "acute" else f": hyperacute T waves, early {label} injury"
            out.append(line)
        elif s.infarct_territory and s.infarct_territory in ("posterior", "inferoposterior") and std and s.infarct_stage in ("acute", "hyperacute"):
            out.append(f"ST depression in {_lead_list(std)} (posterior injury: obtain V7-V9)")
        elif s.pericarditis and len(ste) >= 4:
            out.append(f"Diffuse ST elevation ({_lead_list(ste)}) with PR depression: post-pericardiotomy pericarditis pattern")
        elif demand > 0.15 and by["aVR"].st_mv >= 0.05 and len(std) >= 4:
            out.append(f"Diffuse ST depression ({_lead_list(std)}) with ST elevation in aVR: diffuse subendocardial ischaemia (supply/demand)")
        elif std and ctx.potassium >= 3.4 and not s.lvh:
            out.append(f"ST depression in {_lead_list(std)}")
        if qw:
            out.append(f"Pathological Q waves in {_lead_list(qw)}" + (f": {TERRITORY_LABEL[s.infarct_territory]} infarct, " + ("age undetermined" if s.infarct_stage == "old" else "evolving") if s.infarct_stage in ("evolving", "old") else ""))
        if s.infarct_territory and s.infarct_stage == "evolving":
            out.append("T-wave inversion in the infarct territory (evolving infarct)")
        if s.infarct_territory == "inferior_rv" and s.infarct_stage in ("acute", "hyperacute"):
            out.append("ST elevation in III greater than II and in V1: suspect right ventricular infarction (obtain right-sided leads V4R)")
    if ctx.potassium >= 5.6:
        line = "Peaked, narrow-based T waves"
        if ctx.potassium >= 6.5:
            line += ", flattened P waves and QRS widening"
        out.append(line + f": consistent with hyperkalaemia (K {ctx.potassium:.1f})")
    elif ctx.potassium < 3.4:
        out.append(f"Flattened T waves with U waves and ST sagging: consistent with hypokalaemia (K {ctx.potassium:.1f})")
    if s.myocarditis and not wide:
        out.append("Diffuse T-wave flattening / inversion")
    if not wide and ctx.pa_mean > 34.0 and s.conduction == "normal":
        out.append("Right ventricular strain pattern (rightward terminal forces, T inversion V1-V3)")
    if m.p_axis is not None and max(ctx.cvp - 14.0, ctx.pa_mean - 30.0) > 4.0 and "afib" not in rhythm.lower():
        out.append("Right atrial abnormality (P pulmonale)")
    if ctx.pcwp > 24.0 and m.p_axis is not None:
        out.append("Left atrial abnormality (deep terminal P negativity in V1)")
    qtc_lim = 470 if ctx.sex == "F" else 460
    if m.qtc_ms > qtc_lim and not wide:
        out.append(f"Prolonged QTc ({m.qtc_ms} ms)")
    for a in tr.artifacts:
        if a.kind in ("lvad_emi", "crrt_pump"):
            out.append(a.label)
    if len(out) == 1 + len(rhythm_notes) and not wide:
        out.append("Otherwise normal ECG" if "Normal sinus" in rhythm else "No acute ST-T changes")
    return out


# ----------------------------------------------------------------------------- acquisition from the engine
def context_from_sim(sim: MCSSimulation) -> ECGContext:
    h = sim.hemodynamics
    if h is None:
        raise ValueError("No completed heartbeat yet; record again in a moment")
    post_op = bool(sim.chest_tubes) or getattr(sim, "_sternotomy", False)
    pm = sim.pacemaker
    return ECGContext(
        substrate=getattr(sim, "ecg_substrate", None) or ECGSubstrate(),
        potassium=sim.labs.potassium,
        pericardial_pressure=h.pericardial_pressure,
        post_op_collection=post_op,
        pa_mean=h.pa_mean,
        pcwp=h.pcwp,
        cvp=h.cvp,
        map=h.mean_arterial_pressure,
        heart_rate=h.heart_rate,
        lactate=sim.lactate or 1.0,
        hemoglobin=sim.labs.hemoglobin,
        sex=sim.labs.sex,
        age=getattr(sim, "patient_age", 58),
        pacer_lead=pm.lead_type if pm is not None else None,
        seed=getattr(sim, "ecg_seed", 1),
    )


def acquire(sim: MCSSimulation) -> dict:
    """Record the last 10 s and analyse it. Returns the fields of a resulted ECGStudy."""
    ctx = context_from_sim(sim)
    c = sim.circ
    cond = c.conduction
    t_end = c.t
    t0 = t_end - WINDOW_S
    templates, alternans = build_templates(ctx)
    beats: list[ECGBeat] = []
    last_v: float | None = None
    v_idx = 0
    for ev in cond.history:
        if ev.chamber == "V":
            rr = (ev.t - last_v) if last_v is not None else ev.period
            last_v = ev.t
        if ev.t < t0 - 1.5 or ev.t > t_end:
            continue
        if ev.chamber == "V":
            v_idx += 1
            kind = ev.kind if ev.kind in ("native", "paced", "vt") else "native"
            beats.append(ECGBeat(t=round(ev.t - t0, 4), ch="V", kind=kind, rr=round(max(0.25, rr), 3), alt=bool(alternans and v_idx % 2 == 0)))
        else:
            kind = ev.kind if ev.kind in ("native", "paced", "retro") else "native"
            beats.append(ECGBeat(t=round(ev.t - t0, 4), ch="A", kind=kind))
    spikes = [(round(t - t0, 4), ch) for t, ch in cond.spike_history if t0 - 0.5 <= t <= t_end]
    rhythm_param = c.params.rhythm
    artifacts = [ECGArtifact(kind="wander", amp_mv=0.05, freq_hz=round(1.0 / max(cond.resp_period, 1.5), 3), label="baseline wander"),
                 ECGArtifact(kind="muscle", amp_mv=0.012, freq_hz=40.0, label="muscle tremor")]
    if sim.hm3 is not None:
        artifacts.append(ECGArtifact(kind="lvad_emi", amp_mv=0.05, freq_hz=round(sim.hm3.speed_set / 60.0, 1),
                                     label="Fine high-frequency artifact from LVAD electromagnetic interference (not a rhythm)"))
    crrt = sim.crrt
    if crrt is not None and crrt.state == "running" and crrt.blood_flow > 0:
        artifacts.append(ECGArtifact(kind="crrt_pump", amp_mv=0.12, freq_hz=round(crrt.blood_flow / 40.0, 2),
                                     label="Regular sawtooth artifact at the CRRT blood-pump rate (pseudo-flutter, not atrial flutter)"))
    tracing = ECGTracing(
        templates=templates, beats=beats, spikes=spikes,
        spike_mv=1.6 if ctx.pacer_lead == "epicardial" else 0.7,
        af_mv=0.06 if rhythm_param == "afib_rvr" else 0.0,
        alternans=alternans, artifacts=artifacts, seed=ctx.seed + int(t_end * 10) % 1000,
    )
    # ---- measurements
    vb = [b for b in beats if b.ch == "V" and 0.0 <= b.t <= WINDOW_S]
    ab = [b for b in beats if b.ch == "A" and 0.0 <= b.t <= WINDOW_S]
    rr_mean = (vb[-1].t - vb[0].t) / (len(vb) - 1) if len(vb) >= 2 else (vb[0].rr if vb else 0.0)
    rate = round(60.0 / rr_mean) if rr_mean > 0 else 0
    a_rate = round(60.0 * (len(ab) - 1) / (ab[-1].t - ab[0].t)) if len(ab) >= 2 and ab[-1].t > ab[0].t else None
    kinds = [f"V:{b.kind}" for b in vb]
    dominant = max(set(kinds), key=kinds.count) if kinds else "V:native"
    tpl = templates[dominant]
    pr_list = []
    if rhythm_param != "complete_heart_block":
        for b in vb:
            prev = [a for a in ab if 0.06 <= b.t - a.t <= 0.32 and a.kind != "retro"]
            if prev:
                pr_list.append(b.t - prev[-1].t)
    pr = round(1000 * median(pr_list)) if len(pr_list) >= max(1, len(vb) // 2) else None
    rr_for_qt = rr_mean if rr_mean > 0 else 0.8
    qt = qt_of(tpl, rr_for_qt)
    p_tpl = templates["A:paced" if ab and sum(a.kind == "paced" for a in ab) > len(ab) / 2 else "A:native"]
    pv = _area_vec(p_tpl, "p")
    has_p = bool(ab) and rhythm_param != "afib_rvr" and math.sqrt(_dot(pv, pv)) > 1e-4
    meas = ECGMeasurements(
        vent_rate=rate, atrial_rate=a_rate if has_p else None, pr_ms=pr if has_p else None,
        qrs_ms=round(1000 * tpl.qrs_s), qt_ms=round(1000 * qt), qtc_ms=round(1000 * qt / math.sqrt(rr_for_qt)),
        p_axis=_frontal_axis(pv) if has_p else None, qrs_axis=_frontal_axis(_area_vec(tpl, "qrs")), t_axis=_frontal_axis(_area_vec(tpl, "t")),
    )
    leads = lead_measures(templates["V:native"] if dominant == "V:native" else tpl, rr_for_qt)
    rhythm, notes = _rhythm_name(rhythm_param, beats, spikes, rate)
    _, _, _, demand = _injury(ctx)
    impression = interpret(ctx, tracing, meas, leads, rhythm, notes, dominant, demand)
    return {"tracing": tracing, "measurements": meas, "leads": leads, "rhythm": rhythm, "impression": impression}
