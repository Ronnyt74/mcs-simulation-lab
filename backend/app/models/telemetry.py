"""Pydantic v2 schemas for telemetry broadcast to clients (30 Hz in Step 2)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AlarmPriority(StrEnum):
    """Bedside alarm priority. HIGH renders red; MEDIUM and ADVISORY render yellow."""

    HIGH = "high"
    MEDIUM = "medium"
    ADVISORY = "advisory"


class Alarm(_Frozen):
    code: str = Field(description="Stable machine-readable alarm id, e.g. 'impella.suction'.")
    message: str
    priority: AlarmPriority
    source: str = Field(description="'patient', 'ecmo', 'impella', 'iabp' or 'heartmate3'.")


class Hemodynamics(_Frozen):
    """Beat-averaged values from the last completed cardiac cycle."""

    heart_rate: float
    systolic_bp: float
    diastolic_bp: float
    mean_arterial_pressure: float
    pulse_pressure: float
    cvp: float
    pa_systolic: float
    pa_diastolic: float
    pa_mean: float
    pcwp: float
    lvedp: float
    lv_peak_systolic_pressure: float
    lvedv: float
    lvesv: float
    lv_ejection_fraction: float
    native_stroke_volume: float = Field(description="Volume ejected through the aortic valve per beat (mL).")
    native_cardiac_output: float = Field(description="Aortic-valve output (L/min).")
    rv_output: float = Field(description="Pulmonary blood flow through the pulmonic valve (L/min).")
    total_systemic_flow: float = Field(description="Native + all device flow reaching the systemic circulation (L/min).")
    aortic_valve_open_ms: float
    aortic_valve_closed: bool = Field(description="True when the aortic valve did not open during the last beat.")
    lv_stasis: bool = Field(description="Aortic valve closed for several consecutive beats: spontaneous echo contrast ('smoke') expected on TEE.")


class Oxygenation(_Frozen):
    spo2_right_radial: float = Field(description="Upper-body (right radial) saturation, 0-1.")
    spo2_lower_body: float = Field(description="Lower-body (femoral) saturation, 0-1.")
    pao2_right_radial: float
    pao2_lower_body: float
    paco2: float
    svo2: float
    pre_oxygenator_saturation: float | None = None
    post_oxygenator_saturation: float | None = None


class ECMOStatus(_Frozen):
    mode: str
    rpm: float
    flow_lpm: float
    sweep_lpm: float
    fio2: float
    clamped: bool
    drainage_pressure: float = Field(description="Pump inlet (venous line) pressure, mmHg.")
    pre_membrane_pressure: float
    post_membrane_pressure: float
    transmembrane_pressure: float
    oxygenator_efficiency: float
    recirculation_fraction: float


class ImpellaStatus(_Frozen):
    model: str
    p_level: int
    rpm: float
    flow_lpm: float
    position: str
    motor_current_ma: float
    motor_current_min_ma: float
    motor_current_max_ma: float
    placement_signal_systolic: float
    placement_signal_diastolic: float
    suction: bool
    purge_flow_ml_hr: float
    purge_pressure_mmhg: float


class IABPStatus(_Frozen):
    pumping: bool
    ratio: int
    inflate_offset_ms: float
    deflate_offset_ms: float
    balloon_volume_ml: float
    helium_volume_ml: float
    timing: str = Field(description="'correct', 'early_inflation', 'late_inflation', 'early_deflation', 'late_deflation' or combinations.")
    diastolic_augmentation: float | None
    assisted_systole: float | None
    unassisted_systole: float | None
    assisted_aortic_end_diastolic: float | None
    unassisted_aortic_end_diastolic: float | None


class HeartMate3Status(_Frozen):
    speed_set_rpm: float
    speed_rpm: float
    flow_lpm: float
    pulsatility_index: float
    power_w: float
    suction_events: int
    artificial_pulse: bool


class WaveformChunk(_Frozen):
    """Samples recorded since the previous frame, at ``sample_rate_hz``."""

    sample_rate_hz: float
    ecg_phase: list[float] = Field(description="Ventricular activation 0-1 (frontend synthesises ECG from it).")
    abp: list[float]
    pap: list[float]
    cvp: list[float]
    lvp: list[float]
    impella_motor_current: list[float] | None = None
    impella_placement_signal: list[float] | None = None
    iabp_balloon_volume: list[float] | None = None
    hm3_flow: list[float] | None = None


class TelemetryFrame(_Frozen):
    sim_time_s: float
    beat_index: int
    hemodynamics: Hemodynamics | None
    oxygenation: Oxygenation
    ecmo: ECMOStatus | None = None
    impella: ImpellaStatus | None = None
    iabp: IABPStatus | None = None
    heartmate3: HeartMate3Status | None = None
    alarms: list[Alarm]
    waveforms: WaveformChunk
