"""Transthoracic echo: what the acoustic windows allow right now, and what lies around the heart.

The browser draws the transthoracic images from the live waveforms (chamber volumes, valve flows) and
from this context. The engine decides only what a sonographer would meet at the bedside:

- Window quality per window (parasternal, apical, subcostal), 0 = no image, 1 = textbook. Positive
  pressure ventilation and PEEP push inflated lung in front of the heart (parasternal and apical worst,
  subcostal mostly spared); a fresh sternotomy or thoracotomy adds dressings, air and drains; a
  subxiphoid drain or a large habitus degrades the subcostal window.
- Pericardial collection size from the ground-truth pericardial pressure. After cardiac surgery the
  collection is clot (echogenic) rather than free fluid, and it may be regional.
- Pleural effusions (shared with the chest X-ray findings) behind the heart.

Teaching simplifications (flagged): window scores are heuristics for training, not a validated score;
the collection size is a monotonic map of pericardial pressure, not a volume model.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.engine.cxr import cxr_findings
from app.models.telemetry import EchoWindow, TTEContext

if TYPE_CHECKING:  # pragma: no cover
    from app.engine.mcs_coupling import MCSSimulation


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return min(hi, max(lo, x))


def _grade(q: float) -> str:
    return "good" if q >= 0.72 else "limited" if q >= 0.45 else "poor"


def tte_context(sim: "MCSSimulation") -> TTEContext:
    h = sim.hemodynamics
    f = cxr_findings(sim) if h is not None else None
    devices = {d.kind for d in f.devices} if f else set()
    sternotomy = "sternal_wires" in devices
    thoracotomy = "thoracotomy" in devices
    tubes = dict(getattr(sim, "chest_tubes", {}))
    intubated = bool(sim.vent.intubated)
    peep = float(sim.gas.params.peep) if intubated else 0.0
    weight = float(getattr(sim.labs, "weight_kg", 80.0))
    height_m = float(getattr(sim.labs, "height_cm", 175.0)) / 100.0
    bmi = weight / (height_m * height_m)
    sex = "F" if getattr(sim.labs, "sex", "M") == "F" else "M"

    para, apical, sub = 0.92, 0.9, 0.86
    why: dict[str, list[str]] = {"parasternal": [], "apical": [], "subcostal": []}
    if intubated:
        para -= 0.2 + 0.014 * peep
        apical -= 0.14 + 0.01 * peep
        sub -= 0.02
        why["parasternal"].append(f"ventilated lung in front of the heart (PEEP {peep:.0f})")
        why["apical"].append("ventilated lung over the apex")
    if sternotomy:
        para -= 0.24
        apical -= 0.12
        sub -= 0.06
        why["parasternal"].append("sternotomy dressing and mediastinal air")
        why["apical"].append("post-operative dressings")
    if thoracotomy:
        apical -= 0.3
        para -= 0.08
        why["apical"].append("left thoracotomy over the apex")
    if any(route == "subxiphoid" for route in tubes.values()):
        sub -= 0.18
        why["subcostal"].append("subxiphoid drain and dressing")
    if bmi > 30:
        k = _clamp((bmi - 30) / 12)
        para -= 0.12 * k
        apical -= 0.14 * k
        sub -= 0.3 * k
        why["subcostal"].append(f"habitus (BMI {bmi:.0f})")
        why["apical"].append(f"habitus (BMI {bmi:.0f})")
    eff_l = f.effusion_left if f else 0.0
    if eff_l > 0.3:
        apical += 0.05  # fluid instead of lung lateral to the apex
    pp = h.pericardial_pressure if h is not None else 0.0
    collection_cm = 0.0 if pp < 1.0 else _clamp(0.3 + 0.11 * pp, 0.0, 2.6)
    if collection_cm > 0.8:
        sub += 0.06  # fluid makes a window
        para += 0.04

    def window(q: float, key: str) -> EchoWindow:
        q = _clamp(q, 0.12, 0.98)
        return EchoWindow(quality=round(q, 2), grade=_grade(q), reasons=why[key])

    return TTEContext(
        sex=sex,
        weight_kg=round(weight, 1),
        bmi=round(bmi, 1),
        intubated=intubated,
        peep=round(peep, 1),
        sternotomy=sternotomy,
        thoracotomy=thoracotomy,
        chest_tubes=sorted(tubes),
        parasternal=window(para, "parasternal"),
        apical=window(apical, "apical"),
        subcostal=window(sub, "subcostal"),
        pericardial_cm=round(collection_cm, 2),
        pericardial_clot=collection_cm > 0 and (sternotomy or bool(tubes)),
        effusion_left=round(eff_l, 2),
        effusion_right=round(f.effusion_right if f else 0.0, 2),
    )
