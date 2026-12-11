"""Shared pytest set-up.

Physiological variability (respiratory swings, slow drift, beat-to-beat jitter) is on for every
patient in the app. Most engine tests compare single-beat snapshots before and after an
intervention, so the suite runs with a metronomic patient; tests marked ``variability`` switch it
back on.
"""

from __future__ import annotations

import pytest

from app.engine import circulation


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "variability: run with physiological HR/BP variability switched on")
    config.addinivalue_line("markers", "morphology: run with per-case arterial-line morphology switched on")
    circulation.DEFAULT_VARIABILITY = 0.0  # before any session/module fixture builds a patient
    from app.engine import arterial_waveform

    arterial_waveform.MORPHOLOGY_ENABLED = False


@pytest.fixture(autouse=True)
def _variability_when_marked(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if request.node.get_closest_marker("variability") is not None:
        monkeypatch.setattr(circulation, "DEFAULT_VARIABILITY", 1.0)


@pytest.fixture(autouse=True)
def _morphology_when_marked(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.engine import arterial_waveform

    monkeypatch.setattr(arterial_waveform, "MORPHOLOGY_ENABLED", request.node.get_closest_marker("morphology") is not None)
