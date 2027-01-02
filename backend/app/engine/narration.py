"""Live readings in scripted teammate lines.

Whatever an AI teammate reads out must be what the learner can see on the monitor and consoles at that
moment. Scripted handoffs and callouts therefore do not carry typed-in current values: they carry
placeholders, filled from the simulation when the line is spoken.

* ``{map}`` is the reading now, rounded exactly as the monitor or console rounds it.
* ``{cvp@start}`` is the same reading when the case opened and ``{cvp@nurse_reports}`` when that event
  fired, for "was 22, now 16".
* ``{imp_flow}`` describes what the flow number has been doing for the last seconds: "steady at 2.6" or
  "swinging between 1.7 and 3.6". ``{imp_alarm}`` says whether the suction alarm is on.

If a reading does not exist any more (the team took the device out), the sentence that quotes it is left
out; if nothing is left, the line is not spoken.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.engine.devices.flow_window import FlowWindow
    from app.engine.mcs_coupling import MCSSimulation

#: Displayed flow moving by more than this (L/min) over the window is a swing, not a reading.
SWING_LPM = 0.5
START = "start"
VASOACTIVE = ("norepinephrine", "epinephrine", "vasopressin", "dobutamine", "milrinone", "dopamine", "nicardipine")

_TOKEN = re.compile(r"\{([a-z0-9_]+)(?:@([a-z0-9_]+))?\}")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z{0-9])")

Reading = Callable[["MCSSimulation"], "str | None"]


def _vital(name: str, fmt: str = "{:.0f}") -> Reading:
    def read(sim: MCSSimulation) -> str | None:
        v = sim.vitals()
        return None if v is None else fmt.format(getattr(v, name))

    return read


def _pair(a: str, b: str) -> Reading:
    def read(sim: MCSSimulation) -> str | None:
        v = sim.vitals()
        return None if v is None else f"{getattr(v, a)} over {getattr(v, b)}"

    return read


def _hemo(fn: Callable[[object], float], fmt: str = "{:.0f}") -> Reading:
    return lambda sim: None if sim.hemodynamics is None else fmt.format(fn(sim.hemodynamics))


def _dev(dev: str, field: str, fmt: str = "{:.1f}") -> Reading:
    """A field of a device's console status."""

    def read(sim: MCSSimulation) -> str | None:
        d = getattr(sim, dev)
        if d is None:
            return None
        value = getattr(d.status(), field)
        return None if value is None else fmt.format(value)

    return read


def _dev_pair(dev: str, a: str, b: str, sep: str = " over ") -> Reading:
    def read(sim: MCSSimulation) -> str | None:
        d = getattr(sim, dev)
        if d is None:
            return None
        st = d.status()
        return f"{getattr(st, a):.0f}{sep}{getattr(st, b):.0f}"

    return read


def flow_phrase(low: float, high: float) -> str:
    """What the flow number has been doing, in the words a nurse would use."""
    if high - low > SWING_LPM:
        return f"swinging between {low:.1f} and {high:.1f}"
    return f"steady at {0.5 * (low + high):.1f}"


def status_flow_phrase(status: Any, fallback_lpm: float | None = None) -> str:
    """The same phrase from a telemetry status (what a teammate reading the console would say)."""
    lo = getattr(status, "flow_recent_low_lpm", None)
    hi = getattr(status, "flow_recent_high_lpm", None)
    if lo is None or hi is None:
        q = fallback_lpm if fallback_lpm is not None else getattr(status, "flow_lpm", 0.0)
        return f"steady at {q:.1f}"
    return flow_phrase(lo, hi)


def _flow(dev: str) -> Reading:
    def read(sim: MCSSimulation) -> str | None:
        d = getattr(sim, dev)
        if d is None:
            return None
        w: FlowWindow = d.recent_flow
        return None if w.low is None or w.high is None else flow_phrase(w.low, w.high)

    return read


def _flow_edge(dev: str, edge: str) -> Reading:
    def read(sim: MCSSimulation) -> str | None:
        d = getattr(sim, dev)
        v = None if d is None else getattr(d.recent_flow, edge)
        return None if v is None else f"{v:.1f}"

    return read


def _alarm(dev: str, active: Callable[[object], bool], on: str, off: str) -> Reading:
    def read(sim: MCSSimulation) -> str | None:
        d = getattr(sim, dev)
        return None if d is None else (on if active(d) else off)

    return read


def _lab(name: str, fmt: str) -> Reading:
    return lambda sim: fmt.format(getattr(sim.labs, name))


def _gas(name: str, fmt: str = "{:.0f}") -> Reading:
    return lambda sim: fmt.format(getattr(sim.blood_gas(), name))


def _urine(sim: MCSSimulation) -> str | None:
    u = sim.renal.urine_ml_h
    return None if u is None else f"{u:.0f}"


def _profile(name: str, fmt: str) -> Reading:
    def read(sim: MCSSimulation) -> str | None:
        from app.engine.hemodynamic_profile import compute_profile

        p = compute_profile(sim)
        v = None if p is None else getattr(p, name)
        return None if v is None else fmt.format(v)

    return read


def _minus(read: Reading) -> Reading:
    """Negative pressures the way they are said: 'minus 160'."""

    def spoken(sim: MCSSimulation) -> str | None:
        text = read(sim)
        return None if text is None else text.replace("-", "minus ")

    return spoken


def _oxy(attr: str) -> Reading:
    def read(sim: MCSSimulation) -> str | None:
        v = getattr(sim.gas, attr)
        return None if sim.ecmo is None or v is None else f"{v:.0f}"

    return read


def _oxy_sat(attr: str) -> Reading:
    def read(sim: MCSSimulation) -> str | None:
        from app.engine.oxygenation import saturation

        v = getattr(sim.gas, attr)
        return None if sim.ecmo is None or v is None else f"{100 * saturation(v):.0f}"

    return read


def _drips(sim: MCSSimulation) -> str:
    """The vasoactive infusions actually running: 'norepinephrine 0.1 and dobutamine 5'."""
    on = [f"{name} {rate:g}" for name, rate in sim.drugs.rates().items() if rate > 0 and name in VASOACTIVE]
    if not on:
        return "no pressors or inotropes"
    return on[0] if len(on) == 1 else f"{', '.join(on[:-1])} and {on[-1]}"


def _membrane_co2(side: str) -> Reading:
    def read(sim: MCSSimulation) -> str | None:
        if sim.ecmo is None:
            return None
        pre, post = sim.labs.membrane_pco2(sim)
        return f"{pre if side == 'pre' else post:.0f}"

    return read


READINGS: dict[str, Reading] = {
    # bedside monitor
    "map": _vital("mean_arterial_pressure"),
    "bp": _pair("systolic_bp", "diastolic_bp"),
    "pp": _hemo(lambda h: h.pulse_pressure),  # type: ignore[attr-defined]
    "hr": _vital("heart_rate"),
    "cvp": _vital("cvp"),
    "pcwp": _vital("pcwp"),
    "pa": _pair("pa_systolic", "pa_diastolic"),
    "pa_mean": _vital("pa_mean"),
    "co": _vital("cardiac_output_lpm", "{:.1f}"),
    "ci": _vital("cardiac_index", "{:.1f}"),
    "svr": _vital("svr"),
    "svo2": _vital("svo2"),
    "spo2": _vital("spo2"),
    "spo2_leg": _vital("spo2_lower_body"),
    "lvef": _vital("lvef_percent"),
    "papi": _profile("papi", "{:.1f}"),
    "cpo": _profile("cpo_w", "{:.2f}"),
    "urine": _urine,
    "drips": _drips,
    # laboratory and blood gas
    "lactate": _gas("lactate", "{:.1f}"),
    "ph": _gas("ph", "{:.2f}"),
    "pao2": _gas("pao2"),
    "paco2": _gas("paco2"),
    "hgb": _lab("hemoglobin", "{:.1f}"),
    "platelets": _lab("platelets", "{:.0f}"),
    "pfhb": _lab("pfhb", "{:.0f}"),
    "ldh": _lab("ldh", "{:.0f}"),
    # left-sided microaxial pump
    "imp_p": _dev("impella", "p_level", "{:.0f}"),
    "imp_flow": _flow("impella"),
    "imp_low": _flow_edge("impella", "low"),
    "imp_alarm": _alarm("impella", lambda d: d.suction, "the suction alarm is on", "there is no suction alarm"),  # type: ignore[attr-defined]
    "imp_placement": _dev_pair("impella", "placement_signal_systolic", "placement_signal_diastolic"),
    "imp_motor": _dev_pair("impella", "motor_current_max_ma", "motor_current_min_ma", " over "),
    # right-sided microaxial pump
    "rp_p": _dev("impella_rp", "p_level", "{:.0f}"),
    "rp_flow": _flow("impella_rp"),
    "rp_low": _flow_edge("impella_rp", "low"),
    "rp_alarm": _alarm("impella_rp", lambda d: d.suction, "the suction alarm is on", "there is no suction alarm"),  # type: ignore[attr-defined]
    # temporary centrifugal pumps
    "rvad_rpm": _dev("rvad", "speed_set_rpm", "{:,.0f}"),
    "rvad_flow": _flow("rvad"),
    "rvad_pin": _minus(_dev("rvad", "inlet_pressure_mmhg", "{:.0f}")),
    "rvad_line": _alarm("rvad", lambda d: d.chatter, "the line is chattering", "the line is quiet"),  # type: ignore[attr-defined]
    "lvad_rpm": _dev("temp_lvad", "speed_set_rpm", "{:,.0f}"),
    "lvad_flow": _flow("temp_lvad"),
    "lvad_line": _alarm("temp_lvad", lambda d: d.chatter, "its line is chattering with the suction alarm on", "its line is quiet"),  # type: ignore[attr-defined]
    # durable LVAD controller
    "hm3_rpm": _dev("hm3", "speed_set_rpm", "{:,.0f}"),
    "hm3_flow": _flow("hm3"),
    "hm3_pi": _dev("hm3", "pulsatility_index"),
    "hm3_power": _dev("hm3", "power_w"),
    # balloon pump console
    "iabp_ratio": _dev("iabp", "ratio", "1:{:.0f}"),
    "iabp_aug": _dev("iabp", "diastolic_augmentation", "{:.0f}"),
    "iabp_us": _dev("iabp", "unassisted_systole", "{:.0f}"),
    "iabp_as": _dev("iabp", "assisted_systole", "{:.0f}"),
    "iabp_ud": _dev("iabp", "unassisted_aortic_end_diastolic", "{:.0f}"),
    "iabp_ad": _dev("iabp", "assisted_aortic_end_diastolic", "{:.0f}"),
    # ECMO console
    "ecmo_rpm": lambda sim: None if sim.ecmo is None else f"{sim.ecmo.rpm:,.0f}",
    "ecmo_flow": lambda sim: None if sim.ecmo is None else f"{sim.ecmo.flow_lpm:.1f}",
    "ecmo_sweep": lambda sim: None if sim.ecmo is None else f"{sim.ecmo.sweep_lpm:g}",
    "p_ven": _minus(lambda sim: None if sim.ecmo is None else f"{sim.ecmo.mean_inlet:.0f}"),
    "p_pre": lambda sim: None if sim.ecmo is None else f"{sim.ecmo.mean_pre:.0f}",
    "p_post": lambda sim: None if sim.ecmo is None else f"{sim.ecmo.mean_post:.0f}",
    "delta_p": lambda sim: None if sim.ecmo is None else f"{sim.ecmo.transmembrane_pressure:.0f}",
    "pre_po2": _oxy("pre_oxy_po2"),
    "pre_co2": _membrane_co2("pre"),
    "post_co2": _membrane_co2("post"),
    "post_po2": _oxy("post_oxy_po2"),
    "pre_sat": _oxy_sat("pre_oxy_po2"),
    "post_sat": _oxy_sat("post_oxy_po2"),
}

Snapshot = dict[str, "str | None"]


def tokens(text: str) -> list[tuple[str, str | None]]:
    """Every placeholder in a line as (reading, earlier moment or None)."""
    return [(m.group(1), m.group(2)) for m in _TOKEN.finditer(text)]


def snapshot(sim: MCSSimulation, keys: set[str]) -> Snapshot:
    """The readings as they stand now, kept for later lines that compare with them."""
    return {k: READINGS[k](sim) for k in keys}


def render(text: str, sim: MCSSimulation, earlier: dict[str, Snapshot] | None = None) -> str | None:
    """Fill a line with what the monitor and consoles show. None when nothing is left to say."""
    if "{" not in text:
        return text
    earlier = earlier or {}
    live: Snapshot = {}

    def value(key: str, moment: str | None) -> str | None:
        if moment is None:
            if key not in live:
                live[key] = READINGS[key](sim)
            return live[key]
        return earlier.get(moment, earlier.get(START, {})).get(key)

    kept = []
    for sentence in _SENTENCE.split(text):
        if any(value(k, m) is None for k, m in tokens(sentence)):
            continue
        filled = _TOKEN.sub(lambda m: value(m.group(1), m.group(2)) or "", sentence)
        kept.append(filled[0].upper() + filled[1:] if filled else filled)
    return " ".join(kept) or None
