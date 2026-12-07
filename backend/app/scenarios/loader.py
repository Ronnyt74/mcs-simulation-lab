"""Load clinical scenarios (JSON) and build a running simulation from them.

A scenario defines only the *initial state* (synthetic patient + devices) and
timed *triggers* (instructor events such as haemorrhage or LV recovery). It never
scripts vital signs: everything after t=0 comes from the physiology engine.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from app.engine.mcs_coupling import MCSSimulation
from app.engine.patients import PRESETS
from app.models.commands import Command

SCENARIO_DIR = Path(__file__).parent


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SyntheticIdentity(_Model):
    synthetic_id: str = Field(pattern=r"^SIM-[A-Z0-9-]+$")
    display_name: str
    age_years: int = Field(ge=18, le=100)
    sex: str
    weight_kg: float


class PatientOverrides(_Model):
    heart_rate: float | None = None
    lv_ees: float | None = None
    lv_v0: float | None = Field(default=None, description="LV unstressed volume, mL (smaller = non-dilated LV)")
    lv_edpvr_a: float | None = None
    lv_edpvr_b: float | None = None
    rv_ees: float | None = None
    svr: float | None = None
    pvr: float | None = None
    pericardial_pressure: float | None = None
    extra_volume_ml: float | None = None
    shunt_fraction: float | None = None
    ventilator_fio2: float | None = None
    alveolar_ventilation_lpm: float | None = None
    peep: float | None = Field(default=None, ge=0, le=24, description="cmH2O")
    recruitable_shunt_fraction: float | None = Field(default=None, ge=0, le=1)
    initial_lactate: float | None = Field(default=None, ge=0, le=25, description="mmol/L at scenario start (prior shock).")


class ECMOConfig(_Model):
    mode: str = Field(pattern="^(VA|VV)$")
    rpm: float
    sweep_lpm: float = 3.0
    fio2: float = 1.0
    cannula_resistance_scale: float = Field(default=1.0, gt=0, description=">1 = smaller cannulae")


class ImpellaConfig(_Model):
    model: str = Field(default="CP", pattern="^(CP|5.5)$")
    p_level: int = Field(ge=0, le=9)


class IABPConfig(_Model):
    ratio: int = Field(default=1, ge=1, le=3)
    balloon_volume_ml: float = 40.0
    inflate_offset_ms: float = Field(default=0.0, ge=-250, le=250, description="Starting timing error (instructor).")
    deflate_offset_ms: float = Field(default=0.0, ge=-400, le=250)


class HeartMate3Config(_Model):
    speed_rpm: float = 5400.0


class Devices(_Model):
    ecmo: ECMOConfig | None = None
    impella: ImpellaConfig | None = None
    iabp: IABPConfig | None = None
    heartmate3: HeartMate3Config | None = None


class ScenarioEvent(_Model):
    at_s: float = Field(ge=0)
    note: str
    command: Command


class Scenario(_Model):
    id: str
    title: str
    description: str
    learning_objectives: list[str]
    identity: SyntheticIdentity
    preset: str
    overrides: PatientOverrides = PatientOverrides()
    devices: Devices = Devices()
    warmup_s: float = 20.0
    events: list[ScenarioEvent] = []


def list_scenarios() -> list[str]:
    return sorted(p.stem for p in SCENARIO_DIR.glob("*.json"))


def load_scenario(scenario_id: str) -> Scenario:
    path = SCENARIO_DIR / f"{scenario_id}.json"
    return Scenario.model_validate_json(path.read_text())


def build_simulation(scenario: Scenario, warm_up: bool = True) -> "ScenarioRunner":
    preset = PRESETS[scenario.preset]()
    o = scenario.overrides
    circ = preset.circulation
    if o.heart_rate is not None:
        circ = replace(circ, heart_rate=o.heart_rate)
    for field_name, attr in (("lv_ees", "ees"), ("lv_v0", "v0"), ("lv_edpvr_a", "edpvr_a"), ("lv_edpvr_b", "edpvr_b")):
        value = getattr(o, field_name)
        if value is not None:
            circ = replace(circ, lv=replace(circ.lv, **{attr: value}))
    if o.rv_ees is not None:
        circ = replace(circ, rv=replace(circ.rv, ees=o.rv_ees))
    for name in ("svr", "pvr", "pericardial_pressure"):
        if getattr(o, name) is not None:
            circ = replace(circ, **{name: getattr(o, name)})
    resp = preset.respiratory
    if o.shunt_fraction is not None:
        resp = replace(resp, shunt_fraction=o.shunt_fraction)
    if o.ventilator_fio2 is not None:
        resp = replace(resp, fio2=o.ventilator_fio2)
    if o.alveolar_ventilation_lpm is not None:
        resp = replace(resp, alveolar_ventilation_lpm=o.alveolar_ventilation_lpm)
    if o.peep is not None:
        resp = replace(resp, peep=o.peep)
    if o.recruitable_shunt_fraction is not None:
        resp = replace(resp, recruitable_shunt_fraction=o.recruitable_shunt_fraction)

    sim = MCSSimulation(circ, resp)
    sim.circ.add_volume(o.extra_volume_ml if o.extra_volume_ml is not None else preset.extra_volume_ml)
    d = scenario.devices
    if d.ecmo:
        sim.attach_ecmo(
            d.ecmo.mode,
            rpm=d.ecmo.rpm,
            sweep_lpm=d.ecmo.sweep_lpm,
            fio2=d.ecmo.fio2,
            cannula_resistance_scale=d.ecmo.cannula_resistance_scale,
        )
    if d.impella:
        sim.attach_impella(d.impella.model, p_level=d.impella.p_level)
    if d.iabp:
        sim.attach_iabp(d.iabp.balloon_volume_ml, d.iabp.ratio)
        sim.iabp.set_timing(d.iabp.inflate_offset_ms, d.iabp.deflate_offset_ms)  # type: ignore[union-attr]
    if d.heartmate3:
        sim.attach_heartmate3(d.heartmate3.speed_rpm)
    runner = ScenarioRunner(scenario, sim)
    if warm_up:
        sim.run(scenario.warmup_s)
    if o.initial_lactate is not None:
        sim.lactate = max(o.initial_lactate, sim.lactate or 0.0)
    runner.t0 = sim.time
    return runner


class ScenarioRunner:
    """Advances a simulation and fires scenario triggers at their scheduled times."""

    def __init__(self, scenario: Scenario, sim: MCSSimulation) -> None:
        self.scenario = scenario
        self.sim = sim
        self.t0 = sim.time
        self._pending = sorted(scenario.events, key=lambda e: e.at_s)
        self.fired: list[ScenarioEvent] = []

    @property
    def elapsed(self) -> float:
        return self.sim.time - self.t0

    def run(self, seconds: float) -> None:
        end = self.elapsed + seconds
        while self._pending and self._pending[0].at_s <= end:
            ev = self._pending.pop(0)
            self.sim.run(max(0.0, ev.at_s - self.elapsed))
            self.sim.apply_command(ev.command)
            self.fired.append(ev)
        self.sim.run(max(0.0, end - self.elapsed))
