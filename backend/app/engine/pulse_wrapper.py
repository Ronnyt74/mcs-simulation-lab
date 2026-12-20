"""Physiology backend interface.

The architecture calls for the Kitware Pulse Physiology Engine. Pulse is not
distributed as a pip-installable Python package (it is built from C++ source with
its own Python bindings), so Step 1 ships a deterministic lumped-parameter
cardiovascular model (``LumpedCirculation``) behind the same interface. A Pulse
adapter can be added later without touching the device or coupling code, as long
as it implements ``PhysiologyBackend``.

What any backend must provide to the MCS coupling layer:
* compartment pressures each step (LV, systemic arterial, systemic venous, ...),
* acceptance of device flows between compartments each step,
* a beat clock (time within the cardiac cycle and ventricular activation),
* patient parameter changes (contractility, SVR, volume, tamponade, ...).
"""

from __future__ import annotations

from typing import Literal, Protocol

from app.engine.circulation import (
    CirculationParams,
    ExternalFlows,
    LumpedCirculation,
    NativeFlows,
    Pressures,
)


class PhysiologyBackend(Protocol):
    params: CirculationParams
    t: float
    t_in_beat: float
    beat_index: int
    arterial_displacement: float
    outflow_impedance: float

    @property
    def period(self) -> float: ...

    @property
    def total_volume(self) -> float: ...

    def activation(self) -> float: ...

    def pressures(self) -> Pressures: ...

    def native_flows(self, pr: Pressures, dt: float | None = None) -> NativeFlows: ...

    def step(self, dt: float, flows: NativeFlows, ext: ExternalFlows) -> bool: ...

    def lv_volume(self) -> float: ...

    def rv_volume(self) -> float: ...

    def add_volume(self, ml: float) -> None: ...

    def set_params(self, **changes: object) -> None: ...


class PulseUnavailableError(RuntimeError):
    pass


def pulse_available() -> bool:
    try:
        import pulse  # type: ignore[import-not-found]  # noqa: F401
        from pulse.engine.PulseEngine import PulseEngine  # type: ignore[import-not-found]  # noqa: F401
    except Exception:
        return False
    return True


def create_physiology_backend(
    params: CirculationParams | None = None,
    backend: Literal["lumped", "pulse"] = "lumped",
) -> PhysiologyBackend:
    if backend == "lumped":
        return LumpedCirculation(params)
    if not pulse_available():
        raise PulseUnavailableError(
            "Kitware Pulse is not installed. Build Pulse with Python bindings "
            "(https://gitlab.kitware.com/physiology/engine) or use backend='lumped'."
        )
    raise PulseUnavailableError("Pulse adapter not implemented yet; use backend='lumped'.")
