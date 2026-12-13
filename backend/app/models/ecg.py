"""Scenario-authored ECG substrate: the fixed electrical background of the synthetic patient.

The live engine supplies everything that changes during a case (rhythm, rate, pacing, potassium,
pericardial pressure, pulmonary pressures, perfusion, devices). This block adds what the circulation
model does not know: an infarct and its age, a bundle branch block, LV hypertrophy, myocarditis-type
low voltage, post-operative pericarditis. Leave it out and the patient has a structurally normal ECG.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

InfarctTerritory = Literal[
    "anterior", "anteroseptal", "anterolateral", "lateral", "inferior", "inferior_rv", "inferoposterior", "posterior"
]
InfarctStage = Literal["hyperacute", "acute", "evolving", "old"]


class ECGSubstrate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    infarct_territory: InfarctTerritory | None = Field(default=None, description="Culprit territory, if any.")
    infarct_stage: InfarctStage = Field(
        default="acute",
        description="hyperacute (tall T, early ST), acute (ST elevation), evolving (Q waves, residual ST, T inversion), old (Q waves only).",
    )
    conduction: Literal["normal", "lbbb", "rbbb", "lafb"] = "normal"
    lvh: bool = Field(default=False, description="LV hypertrophy with strain (e.g. aortic stenosis, hypertension).")
    myocarditis: bool = Field(default=False, description="Low QRS voltage with diffuse T-wave inversion.")
    pericarditis: bool = Field(default=False, description="Diffuse concave ST elevation and PR depression (early after cardiac surgery).")
