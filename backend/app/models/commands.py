"""Pydantic v2 schemas for state mutations (bedside actions and instructor events).

Step 2 will receive these over the WebSocket and pass them to
``MCSSimulation.apply_command``. Role-based permission checks happen before that.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Cmd(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SetECMO(_Cmd):
    type: Literal["set_ecmo"] = "set_ecmo"
    rpm: float | None = Field(default=None, ge=0, le=5000)
    sweep_lpm: float | None = Field(default=None, ge=0, le=15)
    fio2: float | None = Field(default=None, ge=0.21, le=1.0)
    clamped: bool | None = None


class SetImpella(_Cmd):
    type: Literal["set_impella"] = "set_impella"
    p_level: int | None = Field(default=None, ge=0, le=9)
    position: Literal["correct", "inlet_against_wall", "too_deep", "in_aorta"] | None = None


class SetImpellaPurge(_Cmd):
    type: Literal["set_impella_purge"] = "set_impella_purge"
    purge_resistance: float | None = Field(default=None, gt=0, description="1 = normal; >1 occlusion/kink.")
    purge_leak: bool | None = None


class SetIABP(_Cmd):
    type: Literal["set_iabp"] = "set_iabp"
    pumping: bool | None = None
    ratio: Literal[1, 2, 3] | None = None
    inflate_offset_ms: float | None = Field(default=None, ge=-250, le=250)
    deflate_offset_ms: float | None = Field(default=None, ge=-400, le=250)


class SetHeartMate3(_Cmd):
    type: Literal["set_heartmate3"] = "set_heartmate3"
    speed_rpm: float | None = Field(default=None, ge=3000, le=9000)
    low_speed_limit_rpm: float | None = Field(default=None, ge=3000, le=9000)


class GiveVolume(_Cmd):
    type: Literal["give_volume"] = "give_volume"
    ml: float = Field(description="Positive = bolus/transfusion, negative = haemorrhage.")


class SetPatient(_Cmd):
    """Instructor or drug-effect changes to patient physiology."""

    type: Literal["set_patient"] = "set_patient"
    heart_rate: float | None = Field(default=None, ge=20, le=220)
    lv_contractility: float | None = Field(default=None, gt=0, le=5, description="LV Ees, mmHg/mL")
    rv_contractility: float | None = Field(default=None, gt=0, le=3, description="RV Ees, mmHg/mL")
    svr: float | None = Field(default=None, gt=0, le=5, description="mmHg*s/mL")
    pvr: float | None = Field(default=None, gt=0, le=1)
    pericardial_pressure: float | None = Field(default=None, ge=0, le=40)
    shunt_fraction: float | None = Field(default=None, ge=0, le=0.95)
    ventilator_fio2: float | None = Field(default=None, ge=0.21, le=1.0)
    alveolar_ventilation_lpm: float | None = Field(default=None, ge=0, le=20)


class InjectFault(_Cmd):
    type: Literal["inject_fault"] = "inject_fault"
    fault: Literal[
        "ecmo_membrane_clot",
        "vv_cannula_malposition",
        "iabp_helium_leak",
        "hm3_outflow_twist",
        "hm3_thrombosis",
    ]
    severity: float = Field(default=1.0, ge=0, le=1)


Command = Annotated[
    SetECMO | SetImpella | SetImpellaPurge | SetIABP | SetHeartMate3 | GiveVolume | SetPatient | InjectFault,
    Field(discriminator="type"),
]
