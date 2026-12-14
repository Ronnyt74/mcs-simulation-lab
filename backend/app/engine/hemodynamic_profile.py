"""Derived hemodynamic profile: cardiac output, cardiac index, SVR / SVRI, PVR, CPO, PAPi.

Everything here is computed from the running engine each beat; nothing is scripted.

Which flow is "cardiac output" on mechanical circulatory support
    native CO          = blood ejected through the aortic valve (L/min)
    LV device flow     = microaxial pump / durable LVAD / LV-inflow temporary VAD / surgical LV vent pumping LV blood out
    VA-ECMO flow       = arterial return of the circuit (minus the venous limb of a V-AV hybrid)
    total systemic flow = flow that actually crosses the systemic vascular bed (native + every device),
                         measured at the systemic resistor of the lumped model, so it conserves by construction.
    pulmonary flow     = RV ejection + right-sided microaxial pump / temporary RVAD flow delivered to the PA.

    CI   = total systemic flow / BSA                    (L/min/m2)
    SVR  = 80 * (MAP - CVP) / total systemic flow       (dyn*s*cm-5)   -- always the TOTAL flow on support
    SVRI = SVR * BSA                                    (dyn*s*cm-5*m2)
    PVR  = 80 * (mPAP - PCWP) / pulmonary flow          (dyn*s*cm-5; / 80 for Wood units)
    CPO  = MAP * total systemic flow / 451              (W)
    PAPi = (PA systolic - PA diastolic) / CVP

Thermodilution (on-demand cardiac output study through the PA catheter)
    Cold injectate goes in the RA port and the thermistor in the PA sees the temperature curve, so the
    method measures *pulmonary* blood flow. That equals systemic flow only when nothing bypasses the
    right heart:
    * VA-ECMO: drained blood never reaches the PA, and part of the cold injectate is aspirated into the
      drainage cannula, so thermodilution reads the small right-heart flow inflated by indicator loss. It
      says nothing about total systemic flow -> flagged UNRELIABLE.
    * VV-ECMO: indicator lost into the drainage cannula and warmed by the circuit -> overestimates -> UNRELIABLE.
    * right-sided microaxial pump / RA-to-PA RVAD: part of the injectate travels through the pump instead of the RV -> CAUTION.
    * Irregular rhythm / very low output -> wider scatter -> CAUTION.
    Estimated Fick (assumed VO2 125 mL/min/m2, right radial ABG + PA mixed venous gas) is offered beside it;
    it reflects total systemic flow on VA-ECMO but is distorted by the assumed VO2 and, with differential
    (north-south) oxygenation, by a radial sample that is not the mixed systemic arterial blood.
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING, Any, Literal

from app.engine.oxygenation import saturation
from app.models.telemetry import HemodynamicProfile

if TYPE_CHECKING:  # pragma: no cover
    from app.engine.mcs_coupling import MCSSimulation

DYN = 80.0  # mmHg*min/L -> dyn*s*cm-5
CPO_K = 451.0
ASSUMED_VO2I = 125.0  # mL/min/m2 (assumed-Fick convention)
TD_INJECTIONS = 3

Reliability = Literal["reliable", "caution", "unreliable"]


def flow_sources(sim: MCSSimulation) -> dict[str, float]:
    """Beat-averaged flow of each source into the systemic circulation, L/min."""
    h = sim.hemodynamics
    assert h is not None
    out = {"native": max(0.0, h.native_cardiac_output), "impella": 0.0, "lvad": 0.0, "va_ecmo": 0.0}
    if sim.impella is not None:
        out["impella"] = max(0.0, sim.impella.flow_lpm)
    if sim.hm3 is not None:
        out["lvad"] += max(0.0, sim.hm3.flow_lpm)
    if sim.temp_lvad is not None:
        out["lvad"] += max(0.0, sim.temp_lvad.flow_lpm)
    if sim.ecmo is not None and sim.ecmo.mode.value == "VA":
        out["va_ecmo"] = max(0.0, sim.ecmo.flow_lpm) * (1.0 - sim.ecmo.venous_return_fraction)
    return out


def rv_device_flow(sim: MCSSimulation) -> float:
    q = 0.0
    if sim.impella_rp is not None:
        q += max(0.0, sim.impella_rp.flow_lpm)
    if sim.rvad is not None:
        q += max(0.0, sim.rvad.flow_lpm)
    return q


def mean_rv_output(sim: MCSSimulation, beats: int = 8) -> float:
    """RV ejection averaged over several beats: a single beat window splits RV ejection unevenly
    (respiratory variation, ejection straddling the ECG boundary), so one-beat values swing +/-30%."""
    hs = list(sim.history)[-beats:]
    if not hs:
        return 0.0
    w = [60.0 / x.heart_rate if x.heart_rate > 0 else 1.5 for x in hs]
    return max(0.0, sum(x.rv_output * t for x, t in zip(hs, w)) / sum(w))


def thermodilution_validity(sim: MCSSimulation) -> tuple[Reliability, str | None]:
    """Whether a PA-catheter thermodilution cardiac output means anything right now, and why not."""
    e = sim.ecmo
    if e is not None and e.flow_lpm > 0.5:
        if e.mode.value == "VA":
            return "unreliable", ("VA-ECMO drains venous blood before the right heart and aspirates cold injectate: thermodilution "
                                  "reads only the right-heart flow, inflated by indicator loss. Use pump flow plus native output "
                                  "(LVOT VTI on echo) as total systemic flow.")
        return "unreliable", ("VV-ECMO: injectate is lost into the drainage cannula and rewarmed in the circuit, so thermodilution "
                              "overestimates cardiac output. Use estimated Fick or echo.")
    if rv_device_flow(sim) > 0.5:
        return "caution", ("Right-sided pump: part of the injectate bypasses the RV through the pump, so curves scatter. "
                           "Read pump flow plus RV output; average several injections.")
    if sim.circ.params.rhythm in ("afib_rvr", "vtach"):
        return "caution", "Irregular rhythm: injection-to-injection scatter is wide; average at least three."
    h = sim.hemodynamics
    if h is not None and h.total_systemic_flow < 2.0:
        return "caution", "Very low output: curves are slow and noisy, thermodilution tends to overestimate."
    return "reliable", None


def compute_profile(sim: MCSSimulation) -> HemodynamicProfile | None:
    h = sim.hemodynamics
    if h is None:
        return None
    bsa = max(sim.labs.bsa, 0.5)
    src = flow_sources(sim)
    total = max(h.total_systemic_flow, 0.0)
    q = max(total, 0.1)
    pulm = mean_rv_output(sim) + rv_device_flow(sim)
    device = src["impella"] + src["lvad"] + src["va_ecmo"]
    svr = DYN * (h.mean_arterial_pressure - h.cvp) / q
    pvr = DYN * (h.pa_mean - h.pcwp) / max(pulm, 0.1)
    hr = h.heart_rate
    sv = 1000.0 * total / hr if hr > 0 else 0.0
    rel, note = thermodilution_validity(sim)
    return HemodynamicProfile(
        bsa_m2=round(bsa, 2),
        total_flow_lpm=round(total, 2),
        cardiac_index=round(total / bsa, 2),
        native_co_lpm=round(src["native"], 2),
        native_ci=round(src["native"] / bsa, 2),
        device_flow_lpm=round(device, 2),
        flow_sources={k: round(v, 2) for k, v in src.items()},
        pulmonary_flow_lpm=round(pulm, 2),
        rv_device_flow_lpm=round(rv_device_flow(sim), 2),
        stroke_volume_ml=round(sv, 1),
        stroke_volume_index=round(sv / bsa, 1),
        native_stroke_volume_ml=round(h.native_stroke_volume, 1),
        svr=round(svr),
        svri=round(svr * bsa),
        pvr=round(pvr),
        pvr_wood=round(pvr / DYN, 2),
        pvri=round(pvr * bsa),
        tpg=round(h.pa_mean - h.pcwp, 1),
        cpo_w=round(h.mean_arterial_pressure * total / CPO_K, 2),
        papi=round((h.pa_systolic - h.pa_diastolic) / max(h.cvp, 1.0), 2),
        rap_pcwp=round(h.cvp / max(h.pcwp, 1.0), 2),
        flow_basis="native_plus_devices" if device > 0.2 else "native",
        thermodilution=rel,
        thermodilution_note=note,
    )


def _rng(sim: MCSSimulation, salt: int) -> random.Random:
    return random.Random(int(round(sim.time * 1000)) * 7919 + salt)


def cardiac_output_study(sim: MCSSimulation, salt: int = 0) -> dict[str, Any]:
    """What the bedside team gets from a PA-catheter cardiac output study: three thermodilution
    injections, an estimated Fick, and the calculated profile from each. Deterministic for a given
    sim time, so a replayed room reproduces the same numbers."""
    p = compute_profile(sim)
    h = sim.hemodynamics
    if p is None or h is None:
        raise ValueError("No completed heartbeat yet; repeat the study in a moment")
    rng = _rng(sim, salt)
    rel, note = p.thermodilution, p.thermodilution_note
    pulm = p.pulmonary_flow_lpm
    loss = 0.0
    e = sim.ecmo
    if e is not None and e.flow_lpm > 0.5:
        ef = max(e.flow_lpm, 0.0)
        share = ef / (ef + max(pulm, 0.3))
        loss = min(0.6, (0.7 if e.mode.value == "VA" else 0.5) * share)
    sd = {"reliable": 0.04, "caution": 0.09, "unreliable": 0.10}[rel]
    runs = [max(0.3, pulm / (1.0 - loss) * (1.0 + rng.gauss(0.0, sd))) for _ in range(TD_INJECTIONS)]
    td = sum(runs) / len(runs)
    spread = (max(runs) - min(runs)) / td if td > 0 else 0.0
    bsa = p.bsa_m2
    map_, cvp = h.mean_arterial_pressure, h.cvp

    # Estimated Fick from the samples the team would actually send: right radial ABG and PA gas.
    hb = sim.labs.hemoglobin
    g = sim.gas
    cao2 = 1.34 * hb * saturation(g.po2_upper) + 0.0031 * g.po2_upper
    pv = min(g.po2_venous, g.po2_upper)
    cvo2 = 1.34 * hb * saturation(pv) + 0.0031 * pv
    avd = max(cao2 - cvo2, 0.3)
    fick = ASSUMED_VO2I * bsa / (avd * 10.0)
    fick_note = "Assumes VO2 125 mL/min/m2; fever, shivering or sepsis raise true VO2 and make Fick underestimate."
    if e is not None and e.mode.value == "VA" and e.flow_lpm > 0.5:
        fick_note += (" On VA-ECMO it reflects total systemic flow, but a right radial sample is not the mixed systemic arterial "
                      "blood when upper and lower body are oxygenated differently.")

    # What the console + echo give: pump flows read off the devices, native output from LVOT VTI (+/-10%).
    native_echo = p.native_co_lpm * (1.0 + rng.gauss(0.0, 0.08))
    support_total = max(0.1, p.device_flow_lpm + native_echo)

    def svr_of(q: float) -> int:
        return round(DYN * (map_ - cvp) / max(q, 0.1))

    td_r = round(td, 2)
    return {
        "td_runs": [round(r, 2) for r in runs],
        "td_co": td_r,
        "td_ci": round(td / bsa, 2),
        "td_spread_pct": round(100 * spread),
        "td_reliability": rel,
        "td_note": note,
        "svr_td": svr_of(td),
        "fick_co": round(fick, 2),
        "fick_ci": round(fick / bsa, 2),
        "fick_note": fick_note,
        "svr_fick": svr_of(fick),
        "on_support": p.flow_basis == "native_plus_devices",
        "native_echo_co": round(native_echo, 2),
        "device_flow": p.device_flow_lpm,
        "support_total_co": round(support_total, 2),
        "support_total_ci": round(support_total / bsa, 2),
        "svr_support": svr_of(support_total),
        "recommended": "support_total" if rel == "unreliable" and p.flow_basis == "native_plus_devices" else
                       ("fick" if rel == "unreliable" else "td"),
        "bsa": bsa,
        "hr": round(h.heart_rate),
        "map": round(map_), "cvp": round(cvp), "pcwp": round(h.pcwp),
        "pa_sys": round(h.pa_systolic), "pa_dia": round(h.pa_diastolic), "pa_mean": round(h.pa_mean),
        "pvr": round(DYN * (h.pa_mean - h.pcwp) / max(td if rel == "reliable" else pulm, 0.1)),
        "tpg": round(h.pa_mean - h.pcwp),
        "papi": p.papi,
        "cpo": round(map_ * (support_total if p.flow_basis == "native_plus_devices" else td) / CPO_K, 2),
        "svo2": round(saturation(pv), 3),
        "sao2_radial": round(saturation(g.po2_upper), 3),
        "hgb": round(hb, 1),
    }


def shock_phenotype(ci: float, svr: float, pcwp: float, cvp: float, on_support: bool = False) -> str:
    """Bedside shock profile from CI / SVR / filling pressures (teaching heuristic, not a diagnosis)."""
    if ci < 2.2:
        if pcwp > 15 and cvp > 12 and cvp / max(pcwp, 1.0) > 0.8:
            label = "biventricular / RV-predominant cardiogenic (low CI, high CVP)"
        elif pcwp > 15:
            label = "cardiogenic, cold and wet (low CI, high PCWP" + (", high SVR)" if svr > 1200 else ")")
        elif cvp > 12:
            label = "RV failure or obstructive (low CI, high CVP, low PCWP)"
        else:
            label = "hypovolaemic, cold and dry (low CI, low filling pressures)"
    elif svr < 800:
        label = "vasodilatory, warm (normal or high CI, low SVR)"
    elif pcwp > 18:
        label = "warm and wet (adequate CI, high PCWP)"
    else:
        label = "compensated (CI and SVR in range)"
    if on_support:
        label += "; on MCS the CI is mostly pump flow, so judge the heart by native output, pulsatility and PCWP"
    return label
