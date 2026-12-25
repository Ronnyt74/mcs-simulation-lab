"""Before / after snapshots of each support device for the "Device physiology" page.

The charts and numbers on ``/devices`` are not drawings: this module puts each device into a virtual
patient, lets the engine settle, and records the pressure-volume loop, the arterial line and the key
numbers. The website reads the result as a static file, so the page needs no running case.

Regenerate after any change to the engine that moves these numbers (``tests/test_device_snapshots.py``
fails when the file is out of date)::

    cd backend && python -m app.engine.device_snapshots

Every left-sided temporary device is placed in the *same* patient, so the devices can be compared.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from app.engine.devices.va_vv_ecmo import ECMOMode
from app.engine.mcs_coupling import MCSSimulation
from app.engine.patients import PRESETS
from app.models.commands import SetImpella
from app.scenarios.loader import build_simulation, load_scenario

OUTPUT = Path(__file__).resolve().parents[3] / "frontend" / "src" / "data" / "deviceSnapshots.json"

BASELINE_S = 25.0  # patient alone, before the device goes in
SETTLE_S = 60.0  # after the device starts
TRACE_S = 3.0  # arterial line shown
TRACE_HZ = 60.0
LOOP_POINTS = 60


def _patient(preset: str, extra_volume_ml: float | None = None) -> MCSSimulation:
    p = PRESETS[preset]()
    sim = MCSSimulation(p.circulation, p.respiratory)
    sim.circ.add_volume(p.extra_volume_ml if extra_volume_ml is None else extra_volume_ml)
    return sim


def _shock() -> MCSSimulation:
    return _patient("cardiogenic_shock", 700.0)


def _advanced_hf() -> MCSSimulation:
    return _patient("advanced_heart_failure")


def _rv_infarct() -> MCSSimulation:
    sim = build_simulation(load_scenario("preset_rv_failure_impella_rp")).sim
    sim.remove_device("impella_rp")
    return sim


def _rv_infarct_sick_lungs() -> MCSSimulation:
    sim = _rv_infarct()
    sim.gas.params.shunt_fraction = 0.35
    return sim


def _ejecting_sick_lungs() -> MCSSimulation:
    """Shock, but the heart still ejects, and the blood it ejects comes from sick lungs."""
    sim = _patient("cardiogenic_shock", 300.0)
    sim.gas.params.shunt_fraction = 0.45
    sim.gas.params.fio2 = 0.6
    return sim


def _ards() -> MCSSimulation:
    p = PRESETS["severe_ards"]()
    p.respiratory.shunt_fraction = 0.5
    p.respiratory.fio2 = 1.0
    p.respiratory.alveolar_ventilation_lpm = 4.0
    return MCSSimulation(p.circulation, p.respiratory)


PATIENTS: dict[str, Callable[[], MCSSimulation]] = {
    "shock": _shock,
    "advanced_hf": _advanced_hf,
    "rv_infarct": _rv_infarct,
    "rv_infarct_sick_lungs": _rv_infarct_sick_lungs,
    "ejecting_sick_lungs": _ejecting_sick_lungs,
    "ards": _ards,
}


def _va(sim: MCSSimulation) -> None:
    sim.attach_ecmo(ECMOMode.VA, 3300)


def _va_vented(sim: MCSSimulation) -> None:
    _va(sim)
    sim.attach_impella("5.5", 6)


def _central(sim: MCSSimulation) -> None:
    sim.attach_ecmo(ECMOMode.VA, 3300, return_site="central")


def _central_vented(sim: MCSSimulation) -> None:
    _central(sim)
    sim.attach_lv_vent("rspv_lv", size_fr=24.0, open_pct=100.0, immediate=True)


def _rvad(sim: MCSSimulation) -> None:
    sim.attach_temporary_vad("RVAD", 3000)


def _rvad_oxygenator(sim: MCSSimulation) -> None:
    _rvad(sim)
    assert sim.rvad is not None
    sim.rvad.set_oxygenator(True)
    sim.rvad.set_sweep(2.0)


def _right_microaxial(sim: MCSSimulation) -> None:
    sim.attach_impella_rp(4)
    sim.apply_command(SetImpella(device="impella_rp", p_level=8))


@dataclass(frozen=True)
class Setup:
    patient: str
    attach: Callable[[MCSSimulation], object] | None
    setting: str


SETUPS: dict[str, Setup] = {
    "shock": Setup("shock", None, "No device"),
    "va_ecmo": Setup("shock", _va, "3,300 RPM"),
    "va_ecmo_vented": Setup("shock", _va_vented, "3,300 RPM + surgical microaxial pump P6"),
    "central_va_ecmo": Setup("shock", _central, "3,300 RPM"),
    "central_va_ecmo_vented": Setup("shock", _central_vented, "3,300 RPM + 24 Fr vent, open"),
    "femoral_return_sick_lungs": Setup("ejecting_sick_lungs", lambda s: s.attach_ecmo(ECMOMode.VA, 2800), "2,800 RPM"),
    "central_return_sick_lungs": Setup("ejecting_sick_lungs", lambda s: s.attach_ecmo(ECMOMode.VA, 2800, return_site="central"), "2,800 RPM"),
    "microaxial": Setup("shock", lambda s: s.attach_impella("CP", 8), "P8"),
    "microaxial_surgical": Setup("shock", lambda s: s.attach_impella("5.5", 8), "P8"),
    "iabp": Setup("shock", lambda s: s.attach_iabp(), "1:1"),
    "la_fa": Setup("shock", lambda s: s.attach_percutaneous_lvad(6500), "6,500 RPM"),
    "temp_lvad": Setup("shock", lambda s: s.attach_temporary_vad("LVAD", 3400, "lv"), "3,400 RPM"),
    "advanced_hf": Setup("advanced_hf", None, "No device"),
    "durable_lvad": Setup("advanced_hf", lambda s: s.attach_heartmate3(5400), "5,400 RPM"),
    "rv_infarct": Setup("rv_infarct", None, "No device"),
    "right_microaxial": Setup("rv_infarct", _right_microaxial, "P8"),
    "right_microaxial_weak_lv": Setup("shock", _right_microaxial, "P8"),
    "rvad": Setup("rv_infarct", _rvad, "3,000 RPM"),
    "rvad_sick_lungs": Setup("rv_infarct_sick_lungs", _rvad, "3,000 RPM, no oxygenator"),
    "rvad_oxygenator": Setup("rv_infarct_sick_lungs", _rvad_oxygenator, "3,000 RPM, sweep 2 L/min"),
    "ards": Setup("ards", None, "No device"),
    "vv_ecmo": Setup("ards", lambda s: s.attach_ecmo(ECMOMode.VV, 3400), "3,400 RPM, sweep 3 L/min"),
}


def _thin(points: list[list[float]], n: int) -> list[list[float]]:
    step = max(1.0, len(points) / n)
    return [[round(v, 1), round(p, 1)] for v, p in (points[int(i * step)] for i in range(int(len(points) / step)))]


def _trace(abp: list[float], rate_hz: float) -> list[float]:
    """The last ``TRACE_S`` seconds starting at the foot of a beat, resampled to ``TRACE_HZ``."""
    n = int(TRACE_S * rate_hz)
    window = abp[-n - int(rate_hz):]
    start = min(range(int(rate_hz)), key=lambda i: window[i])
    every = rate_hz / TRACE_HZ
    return [round(window[start + int(i * every)], 1) for i in range(int(TRACE_S * TRACE_HZ))]


def snapshot(key: str) -> dict:
    setup = SETUPS[key]
    sim = PATIENTS[setup.patient]()
    sim.run(BASELINE_S)
    if setup.attach:
        setup.attach(sim)
    sim.run(SETTLE_S - TRACE_S - 1.5)
    sim.clear_waveforms()
    abp: list[float] = []
    beats = []
    rate_hz = 0.0
    for _ in range(int((TRACE_S + 1.5) * 2)):  # short steps: the engine only buffers about a second
        wave = sim.advance(0.5).waveforms
        abp += wave.abp
        beats.append(sim.hemodynamics)
        rate_hz = wave.sample_rate_hz
    h, lv = sim.hemodynamics, sim.pv.last_lv
    assert h is not None and lv is not None

    def mean(field: str) -> float:  # over the trace, so one breath or one artificial pulse does not decide the number
        return sum(getattr(b, field) for b in beats) / len(beats)

    o = sim.frame().oxygenation
    return {
        "patient": setup.patient,
        "setting": setup.setting,
        "map": round(mean("mean_arterial_pressure")),
        "pulse_pressure": round(mean("pulse_pressure")),
        "cvp": round(mean("cvp")),
        "pcwp": round(mean("pcwp")),
        "native_co": round(mean("native_cardiac_output"), 1),
        "total_flow": round(mean("total_systemic_flow"), 1),
        "aortic_valve_opens": not h.aortic_valve_closed,
        "pva": lv.pva_mmhg_ml,
        "sao2": round(100 * o.spo2_right_radial),
        "paco2": round(o.paco2),
        "svo2": round(100 * o.svo2),
        "lv": _thin(lv.points, LOOP_POINTS),
        "abp": _trace(abp, rate_hz),
    }


def build_all() -> dict[str, dict]:
    with ProcessPoolExecutor() as pool:
        return dict(zip(SETUPS, pool.map(snapshot, SETUPS), strict=True))


if __name__ == "__main__":
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    data = build_all()
    OUTPUT.write_text("{\n" + ",\n".join(f"{json.dumps(k)}: {json.dumps(v)}" for k, v in data.items()) + "\n}\n")
    for k, v in data.items():
        print(k, {a: b for a, b in v.items() if a not in ("lv", "abp")})
