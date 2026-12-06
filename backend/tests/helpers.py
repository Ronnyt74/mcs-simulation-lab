"""Shared builders and readouts for physiology tests."""

from __future__ import annotations

from dataclasses import replace

from app.engine.mcs_coupling import MCSSimulation
from app.engine.patients import (
    PatientPreset,
    advanced_heart_failure,
    cardiogenic_shock,
    healthy_adult,
    moderate_lv_failure,
)
from app.models.telemetry import Hemodynamics


def build(preset: PatientPreset, warmup_s: float = 15.0) -> MCSSimulation:
    sim = MCSSimulation(preset.circulation, replace(preset.respiratory))
    sim.circ.add_volume(preset.extra_volume_ml)
    if warmup_s:
        sim.run(warmup_s)
    return sim


def healthy(warmup_s: float = 15.0) -> MCSSimulation:
    return build(healthy_adult(), warmup_s)


def shock(warmup_s: float = 15.0) -> MCSSimulation:
    return build(cardiogenic_shock(), warmup_s)


def lv_failure(warmup_s: float = 10.0) -> MCSSimulation:
    return build(moderate_lv_failure(), warmup_s)


def advanced_hf(warmup_s: float = 0.0) -> MCSSimulation:
    return build(advanced_heart_failure(), warmup_s)


def hemo(sim: MCSSimulation) -> Hemodynamics:
    assert sim.hemodynamics is not None
    return sim.hemodynamics


def settle(sim: MCSSimulation, seconds: float = 15.0) -> Hemodynamics:
    sim.run(seconds)
    return hemo(sim)


def alarm_codes(sim: MCSSimulation) -> set[str]:
    return {a.code for a in sim.alarms()}
