"""Synthetic patient physiology presets (no real patient data, Zero-PHI).

Each preset returns circulation parameters, extra stressed blood volume above the
default adult (mL), and respiratory parameters. Scenarios reference presets by
name and may override individual values.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.engine.circulation import CirculationParams, VentricleParams
from app.engine.oxygenation import RespiratoryParams


@dataclass(frozen=True)
class PatientPreset:
    circulation: CirculationParams
    extra_volume_ml: float = 0.0
    respiratory: RespiratoryParams = field(default_factory=RespiratoryParams)


_DILATED_LV = dict(v0=40.0, edpvr_a=0.45, edpvr_b=0.018)


def healthy_adult() -> PatientPreset:
    """~70 kg adult: MAP ~90, CO ~5.6 L/min, PCWP ~10, CVP ~3, LVEF ~55%."""
    return PatientPreset(CirculationParams())


def cardiogenic_shock() -> PatientPreset:
    """Biventricular failure (SCAI C/D): MAP ~60, CI ~1.9, PCWP ~32, CVP ~10, LVEF ~15%."""
    return PatientPreset(
        CirculationParams(
            heart_rate=95.0,
            lv=VentricleParams(ees=0.35, **_DILATED_LV),
            rv=VentricleParams(ees=0.35, v0=25.0, edpvr_a=0.30, edpvr_b=0.022),
            svr=0.85,
        ),
        extra_volume_ml=1000.0,
    )


def moderate_lv_failure() -> PatientPreset:
    """LV failure with preserved RV (typical IABP candidate): MAP ~90, PCWP ~30."""
    return PatientPreset(
        CirculationParams(heart_rate=85.0, lv=VentricleParams(ees=0.6, **_DILATED_LV), svr=1.1),
        extra_volume_ml=600.0,
    )


def advanced_heart_failure() -> PatientPreset:
    """Advanced HFrEF suitable for durable LVAD support."""
    return PatientPreset(
        CirculationParams(heart_rate=80.0, lv=VentricleParams(ees=0.4, **_DILATED_LV), svr=0.9),
        extra_volume_ml=300.0,
    )


def severe_ards() -> PatientPreset:
    """Severe ARDS with normal heart: large intrapulmonary shunt, low effective ventilation."""
    return PatientPreset(
        CirculationParams(),
        respiratory=RespiratoryParams(shunt_fraction=0.8, fio2=0.5, alveolar_ventilation_lpm=1.5, compliance_ml_cmh2o=22.0, tidal_volume_ml=380.0),
    )


PRESETS = {
    "healthy_adult": healthy_adult,
    "cardiogenic_shock": cardiogenic_shock,
    "moderate_lv_failure": moderate_lv_failure,
    "advanced_heart_failure": advanced_heart_failure,
    "severe_ards": severe_ards,
}
