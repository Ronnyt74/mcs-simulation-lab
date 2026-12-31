"""Structured session event recorder and deterministic time-to-action metrics.

One ``SessionEventLogger`` lives in each room (``SimRunner.events``). It is fed by
the room's deterministic tick loop, so a session log is reproducible from the
scenario and the command log. It records

* **threshold breaches**: onset and resolution (``T+MM:SS`` from session start)
  of critical physiological states, debounced so beat-to-beat noise does not
  open/close them;
* **actions**: every console click or AI tool call that changed the simulator,
  with who did it, the exact parameter delta and the haemodynamic response
  60 s later;
* **communication**: spoken / typed orders, AI read-backs, safety pushbacks,
  results and escalation callouts;
* **trends**: MAP, PCWP, total flow and SpO2 once per simulated second.

``compute_metrics`` turns a finished log into the latency metrics the debrief
uses before any LLM is involved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

from app.models.telemetry import TelemetryFrame
from app.models.timeline import TimelineEntry

RESPONSE_DELAY_S = 60.0
TREND_PERIOD_S = 1.0
OPEN_AFTER_S = 2.0   # condition must hold this long before a breach opens
CLOSE_AFTER_S = 3.0  # ...and be absent this long before it resolves


def fmt_t(seconds: float | None) -> str:
    if seconds is None:
        return "n/a"
    s = max(0, int(round(seconds)))
    return f"T+{s // 60:02d}:{s % 60:02d}"


def fmt_duration(seconds: float | None) -> str:
    if seconds is None:
        return "not done"
    s = max(0, int(round(seconds)))
    return f"{s // 60:02d}m {s % 60:02d}s"


# ------------------------------------------------------------------ breach definitions
@dataclass(frozen=True)
class BreachDef:
    key: str
    label: str
    test: Callable[[TelemetryFrame], float | None]  # returns the tracked value when in breach, else None
    worst: str  # "min" or "max"


def _map_low(f: TelemetryFrame) -> float | None:
    return float(f.vitals.mean_arterial_pressure) if f.vitals and f.vitals.mean_arterial_pressure < 55 else None


def _pcwp_high(f: TelemetryFrame) -> float | None:
    return f.hemodynamics.pcwp if f.hemodynamics and f.hemodynamics.pcwp > 25 else None


def _av_closed(f: TelemetryFrame) -> float | None:
    # Unvented closure only: once an Impella/LVAD empties the LV the engine downgrades it to an advisory.
    h = f.hemodynamics
    return h.pcwp if h and any(a.code == "patient.av_closed" for a in f.alarms) else None


def _suction(f: TelemetryFrame) -> float | None:
    return f.impella.flow_lpm if f.impella and f.impella.suction else None


def _tamponade(f: TelemetryFrame) -> float | None:
    h = f.hemodynamics
    return h.pericardial_pressure if h and h.pericardial_pressure > 5 else None


def _rp_suction(f: TelemetryFrame) -> float | None:
    return f.impella_rp.flow_lpm if f.impella_rp and f.impella_rp.suction else None


def _rp_malposition(f: TelemetryFrame) -> float | None:
    return f.impella_rp.flow_lpm if f.impella_rp and f.impella_rp.position != "correct" else None


def _tvad(attr: str) -> Callable[[TelemetryFrame], float | None]:
    def get(f: TelemetryFrame) -> float | None:
        vals = [v.flow_lpm for v in (f.rvad, f.temp_lvad) if v is not None and getattr(v, attr)]
        return min(vals) if vals else None
    return get


def _tvad_power(f: TelemetryFrame) -> float | None:
    vals = [v.flow_lpm for v in (f.rvad, f.temp_lvad) if v is not None and not v.powered and not v.hand_crank]
    return min(vals) if vals else None


def _rvad_malposition(f: TelemetryFrame) -> float | None:
    return f.rvad.flow_lpm if f.rvad and f.rvad.position != "correct" else None


def _harlequin(f: TelemetryFrame) -> float | None:
    o = f.oxygenation
    if f.ecmo is None or f.ecmo.mode != "VA":
        return None
    up, low = o.spo2_right_radial, o.spo2_lower_body
    return up * 100 if up < 0.90 and low - up >= 0.05 else None


def _delta_p(f: TelemetryFrame) -> float | None:
    if f.ecmo and f.ecmo.transmembrane_pressure > 50:
        return f.ecmo.transmembrane_pressure
    r = f.rvad
    if r is not None and r.oxygenator and (r.transmembrane_pressure_mmhg or 0) > 50:
        return r.transmembrane_pressure_mmhg
    return None


def _iabp_timing(f: TelemetryFrame) -> float | None:
    # Ground truth (the console never names the error); value = worst offset magnitude, ms.
    i = f.iabp
    if i is None or not i.pumping or i.timing == "correct":
        return None
    return max(abs(i.inflate_offset_ms), abs(i.deflate_offset_ms))


def _iabp_malposition(f: TelemetryFrame) -> float | None:
    # Ground truth: the balloon has migrated. Value = the change in external depth marking, cm.
    i = f.iabp
    return abs(i.depth_change_cm) if i is not None and i.position != "correct" else None


def _do2_critical(f: TelemetryFrame) -> float | None:
    return f.labs.do2i if f.labs and f.labs.do2i < 280 else None


def _hemolysis(f: TelemetryFrame) -> float | None:
    return f.labs.pfhb if f.labs and f.labs.pfhb > 40 else None


def _anemia(f: TelemetryFrame) -> float | None:
    return f.labs.hgb if f.labs and f.labs.hgb < 8.0 else None


def _limb_ischemia(f: TelemetryFrame) -> float | None:
    c = f.ecmo.circuit if f.ecmo else None
    nirs = c.cannulae.limb_nirs if c else None
    pc = f.temp_lvad.percutaneous if f.temp_lvad else None
    if nirs is None and pc is not None:
        nirs = pc.limb_nirs
    return nirs if nirs is not None and nirs < 45 else None


def _la_fa_malposition(f: TelemetryFrame) -> float | None:
    pc = f.temp_lvad.percutaneous if f.temp_lvad else None
    return f.oxygenation.spo2_right_radial * 100 if pc is not None and pc.inflow_position != "la" else None


def _la_fa_infusate(f: TelemetryFrame) -> float | None:
    pc = f.temp_lvad.percutaneous if f.temp_lvad else None
    return pc.infusate_rate_ml_h if pc is not None and any(a.code in ("temp_lvad.infusate_high_pressure", "temp_lvad.infusate_low_pressure") for a in f.alarms) else None


def _alarm(code: str, value: Callable[[TelemetryFrame], float]) -> Callable[[TelemetryFrame], float | None]:
    return lambda f: value(f) if any(a.code == code for a in f.alarms) else None


def _bradycardia(f: TelemetryFrame) -> float | None:
    return float(f.vitals.heart_rate) if f.vitals is not None and f.vitals.heart_rate < 40 else None


def _hyperkalemia(f: TelemetryFrame) -> float | None:
    return f.labs.potassium if f.labs and f.labs.potassium > 6.0 else None


BREACHES: tuple[BreachDef, ...] = (
    BreachDef("map_low", "MAP < 55 mmHg", _map_low, "min"),
    BreachDef("pcwp_high", "PCWP > 25 mmHg", _pcwp_high, "max"),
    BreachDef("aortic_valve_closed", "Aortic valve closed (LV stasis)", _av_closed, "max"),
    BreachDef("impella_suction", "Microaxial pump suction", _suction, "min"),
    BreachDef("harlequin_hypoxemia", "Harlequin (upper-body) hypoxaemia", _harlequin, "min"),
    BreachDef("delta_p_high", "Membrane delta-P > 50 mmHg", _delta_p, "max"),
    BreachDef("iabp_helium_leak", "IABP helium leak", _alarm("iabp.helium_leak", lambda f: f.iabp.helium_volume_ml if f.iabp else 0.0), "min"),
    BreachDef("hm3_low_flow", "LVAD low flow", _alarm("hm3.low_flow", lambda f: f.heartmate3.flow_lpm if f.heartmate3 else 0.0), "min"),
    BreachDef("hm3_suction", "LVAD suction", _alarm("hm3.suction", lambda f: f.heartmate3.flow_lpm if f.heartmate3 else 0.0), "min"),
    BreachDef("iabp_timing_error", "IABP timing error", _iabp_timing, "max"),
    BreachDef("iabp_malposition", "Balloon pump migrated in the aorta", _iabp_malposition, "max"),
    BreachDef("do2_critical", "DO2I < 280 mL/min/m² (critical O2 delivery)", _do2_critical, "min"),
    BreachDef("hemolysis", "Plasma-free Hb > 40 mg/dL (haemolysis)", _hemolysis, "max"),
    BreachDef("anemia", "Hb < 8 g/dL", _anemia, "min"),
    BreachDef("limb_ischemia", "Cannulated-limb NIRS < 45%", _limb_ischemia, "min"),
    BreachDef("tamponade", "Pericardial tamponade", _tamponade, "max"),
    BreachDef("impella_rp_suction", "Right-sided microaxial pump suction", _rp_suction, "min"),
    BreachDef("impella_rp_malposition", "Right-sided microaxial pump malposition", _rp_malposition, "min"),
    BreachDef("tvad_suction", "Temporary VAD inflow suction / chatter", _tvad("chatter"), "min"),
    BreachDef("tvad_power_failure", "Temporary VAD stopped (power failure)", _tvad_power, "min"),
    BreachDef("rvad_malposition", "RVAD outflow out of the PA", _rvad_malposition, "min"),
    BreachDef("la_fa_malposition", "LA-FA transseptal cannula slipped into the right atrium (right-to-left shunt)", _la_fa_malposition, "min"),
    BreachDef("la_fa_infusate", "LA-FA pump infusate not flowing (occluded line / empty bag)", _la_fa_infusate, "min"),
    BreachDef("hyperkalemia", "Potassium > 6.0 mmol/L", _hyperkalemia, "max"),
    BreachDef("crrt_filter_clotting", "CRRT filter clotting (rising TMP / filter pressure drop)",
              _alarm("crrt.filter_clotting", lambda f: f.crrt.clot if f.crrt else 0.0), "max"),
    BreachDef("crrt_clotted", "CRRT filter clotted (circuit lost)", _alarm("crrt.clotted", lambda f: 1.0), "max"),
    BreachDef("bradycardia", "Heart rate < 40 / asystole", _bradycardia, "min"),
    BreachDef("pacer_noncapture", "Pacemaker not capturing the ventricle", _alarm("pacer.not_capture", lambda f: f.pacemaker.v_output_ma if f.pacemaker else 0.0), "min"),
    BreachDef("lv_vent_low_flow", "Surgical LV vent low flow (clot / kink)",
              _alarm("lv_vent.low_flow", lambda f: f.ecmo.surgical_vent.flow_lpm if f.ecmo and f.ecmo.surgical_vent else 0.0), "min"),
    BreachDef("lv_vent_suction", "Surgical vent suction (chamber emptied onto the vent)",
              _alarm("lv_vent.suction", lambda f: f.ecmo.surgical_vent.flow_lpm if f.ecmo and f.ecmo.surgical_vent else 0.0), "min"),
    BreachDef("circuit_air", "Air in the ECMO circuit (pump air-locked)", _alarm("ecmo.air", lambda f: 1.0), "max"),
    BreachDef("rvad_sweep_off", "RVAD oxygenator sweep off", _alarm("rvad.sweep_off", lambda f: f.oxygenation.spo2_right_radial * 100), "min"),
)
BREACH_LABEL = {b.key: b.label for b in BREACHES}


@dataclass
class _Open:
    candidate_since: float | None = None
    onset: float | None = None
    absent_since: float | None = None
    worst: float | None = None
    record: dict | None = None


# ------------------------------------------------------------------ parameter deltas
def _snapshot(f: TelemetryFrame | None) -> dict[str, float | None]:
    if f is None or f.vitals is None:
        return {"map": None, "pcwp": None, "total_flow": None, "spo2": None}
    return {
        "map": float(f.vitals.mean_arterial_pressure),
        "pcwp": float(f.vitals.pcwp),
        "total_flow": float(f.vitals.cardiac_output_lpm),
        "spo2": float(f.vitals.spo2),
    }


def _before(f: TelemetryFrame | None, cmd: dict, param: str) -> Any:
    if f is None:
        return None
    t = cmd["type"]
    paths = {
        ("set_ecmo", "rpm"): lambda: f.ecmo.rpm,
        ("set_ecmo", "sweep_lpm"): lambda: f.ecmo.sweep_lpm,
        ("set_ecmo", "fio2"): lambda: f.ecmo.fio2,
        ("set_ecmo", "clamped"): lambda: f.ecmo.clamped,
        ("set_ecmo", "venous_return_fraction"): lambda: f.ecmo.venous_return_fraction,
        ("set_impella", "p_level"): lambda: (f.impella_rp if cmd.get("device") == "impella_rp" else f.impella).p_level,
        ("set_impella", "position"): lambda: (f.impella_rp if cmd.get("device") == "impella_rp" else f.impella).position,
        ("set_temporary_vad", "speed_rpm"): lambda: (f.rvad if cmd.get("vad") == "rvad" else f.temp_lvad).speed_set_rpm,
        ("set_temporary_vad", "low_flow_alarm_lpm"): lambda: (f.rvad if cmd.get("vad") == "rvad" else f.temp_lvad).low_flow_alarm_lpm,
        ("set_temporary_vad", "sweep_lpm"): lambda: f.rvad.sweep_lpm,
        ("set_temporary_vad", "fio2"): lambda: f.rvad.fio2,
        ("set_lv_vent", "open_pct"): lambda: f.ecmo.surgical_vent.open_pct,
        ("set_crrt", "blood_flow_ml_min"): lambda: f.crrt.blood_flow_set_ml_min,
        ("set_crrt", "dialysate_ml_h"): lambda: f.crrt.dialysate_ml_h,
        ("set_crrt", "replacement_ml_h"): lambda: f.crrt.replacement_ml_h,
        ("set_crrt", "net_uf_ml_h"): lambda: f.crrt.net_uf_ml_h,
        ("set_crrt", "modality"): lambda: f.crrt.modality,
        ("set_crrt", "anticoagulation"): lambda: f.crrt.anticoagulation,
        ("set_crrt", "replacement_site"): lambda: f.crrt.replacement_site,
        ("set_pacemaker", "mode"): lambda: f.pacemaker.mode,
        ("set_pacemaker", "rate"): lambda: f.pacemaker.rate,
        ("set_pacemaker", "a_output_ma"): lambda: f.pacemaker.a_output_ma,
        ("set_pacemaker", "v_output_ma"): lambda: f.pacemaker.v_output_ma,
        ("set_pacemaker", "a_sensitivity_mv"): lambda: f.pacemaker.a_sensitivity_mv,
        ("set_pacemaker", "v_sensitivity_mv"): lambda: f.pacemaker.v_sensitivity_mv,
        ("set_pacemaker", "av_delay_ms"): lambda: f.pacemaker.av_delay_ms,
        ("set_pacemaker", "upper_rate"): lambda: f.pacemaker.upper_rate,
        ("set_pacemaker", "pacing_on"): lambda: f.pacemaker.pacing_on,
        ("set_iabp", "pumping"): lambda: f.iabp.pumping,
        ("set_iabp", "ratio"): lambda: f.iabp.ratio,
        ("set_iabp", "inflate_offset_ms"): lambda: f.iabp.inflate_offset_ms,
        ("set_iabp", "deflate_offset_ms"): lambda: f.iabp.deflate_offset_ms,
        ("set_iabp", "trigger"): lambda: f.iabp.trigger,
        ("set_iabp", "augmentation_pct"): lambda: f.iabp.augmentation_pct,
        ("set_iabp", "position"): lambda: f.iabp.position,
        ("set_iabp", "balloon_volume_ml"): lambda: f.iabp.nominal_volume_ml,
        ("set_heartmate3", "speed_rpm"): lambda: f.heartmate3.speed_set_rpm,
        ("set_heartmate3", "low_speed_limit_rpm"): lambda: f.heartmate3.low_speed_limit_rpm,
        ("set_heartmate3", "low_flow_alarm_lpm"): lambda: f.heartmate3.low_flow_alarm_lpm,
        ("set_patient", "ventilator_fio2"): lambda: f.ventilator.fio2,
        ("set_patient", "peep"): lambda: f.ventilator.peep,
        ("set_ventilator", "fio2"): lambda: f.ventilator.fio2,
        ("set_ventilator", "peep"): lambda: f.ventilator.peep,
        ("set_ventilator", "rate"): lambda: f.ventilator.set_rate,
        ("set_ventilator", "tidal_volume_ml"): lambda: f.ventilator.set_tidal_volume_ml,
        ("set_ventilator", "inspiratory_pressure"): lambda: f.ventilator.inspiratory_pressure,
        ("set_ventilator", "mode"): lambda: f.ventilator.mode,
        ("set_ventilator", "ti_s"): lambda: f.ventilator.ti_s,
        ("set_ventilator", "ett_id_mm"): lambda: f.ventilator.ett_id_mm,
        ("set_ventilator", "atc_percent"): lambda: f.ventilator.atc_percent,
    }
    if t == "set_infusion" and param in ("rate", "rate_mcg_kg_min"):
        return f.infusions.get(cmd["drug"], 0.0)
    getter = paths.get((t, param))
    if getter is None:
        return None
    try:
        return getter()
    except AttributeError:  # device absent
        return None


def parameter_delta(cmd: dict, before: TelemetryFrame | None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for k, v in cmd.items():
        if k == "type" or v is None or (cmd["type"] == "set_infusion" and k == "drug"):
            continue
        name = "rate" if k == "rate_mcg_kg_min" else k
        out[name] = {"from": _before(before, cmd, k), "to": v}
    return out


# ------------------------------------------------------------------ pressure-volume loop snapshots
# Actions whose effect on the heart a trainee should see on the PV loop (snapshot 60 s later).
PV_ACTIONS = {
    "set_ecmo": "VA/VV-ECMO", "initiate_ecmo": "ECMO started", "set_impella": "Microaxial pump", "insert_impella": "Microaxial pump inserted",
    "set_temporary_vad": "Temporary VAD", "insert_temporary_vad": "Temporary VAD inserted", "insert_lv_vent": "Surgical LV vent placed",
    "set_lv_vent": "Surgical LV vent", "set_iabp": "IABP", "insert_iabp": "IABP inserted", "set_heartmate3": "Durable LVAD",
    "remove_device": "Device removed", "relieve_tamponade": "Tamponade relieved", "give_volume": "Volume", "administer_bolus": "Bolus",
    "set_infusion": "Infusion", "transfuse_blood_product": "Transfusion", "set_pacemaker": "Pacemaker", "administer_diuretic": "Diuretic",
}
PV_SNAPSHOT_LIMIT = 10  # case start + up to 8 actions + end of drill
PV_COALESCE_S = 30.0  # actions closer together than this share one snapshot


def _compact_loop(loop: Any) -> dict | None:
    """The whole loop (about 120 points): at most ten snapshots are kept per session."""
    return None if loop is None else loop.model_dump()


def pv_action_label(cmd: dict, delta: dict[str, dict[str, Any]]) -> str:
    name = PV_ACTIONS.get(cmd["type"], cmd["type"])
    if cmd["type"] == "set_infusion" and cmd.get("drug"):
        name = str(cmd["drug"]).replace("_", " ")
    parts = []
    for k, d in delta.items():
        if k in ("device", "actor", "note"):
            continue
        a, b = d.get("from"), d.get("to")
        parts.append(f"{k.replace('_', ' ')} {a}→{b}" if a is not None and a != b else f"{k.replace('_', ' ')} {b}")
    return f"{name}: {', '.join(parts[:3])}" if parts else name


# ------------------------------------------------------------------ recorder
def vis_score(infusions: dict[str, float]) -> float:
    """Vasoactive-inotropic score; vasopressin (units/min) is converted at 80 kg."""
    g = lambda k: float(infusions.get(k, 0.0) or 0.0)  # noqa: E731
    return round(g("dopamine") + g("dobutamine") + 100 * g("epinephrine") + 100 * g("norepinephrine") + 10 * g("milrinone")
                 + 10000 * g("vasopressin") / 80.0, 1)


DIAGNOSTIC_PREFIXES = (("Echo:", "tee"), ("Circuit:", "circuit"), ("Circuit's", "circuit"), ("Cannulae:", "circuit"), ("No ECMO.", "circuit"), ("LVAD:", "circuit"), ("IABP:", "circuit"), ("Temporary support:", "circuit"), ("Ramp:", "ramp"), ("Vent:", "vent"), ("Vent's", "vent"), ("Bladder pressure", "iap"), ("Gas supply", "circuit"), ("Gas path", "circuit"))  # CXR is logged from the order_cxr command


class SessionEventLogger:
    def __init__(self, session_id: str, room_id: str, scenario_id: str, scenario_title: str) -> None:
        self.session_id = session_id
        self.room_id = room_id
        self.scenario_id = scenario_id
        self.scenario_title = scenario_title
        self.breaches: list[dict] = []
        self.actions: list[dict] = []
        self.communications: list[dict] = []
        self.diagnostics: list[dict] = []
        self.ecg_reads: list[dict] = []  # 12-lead cart reads, revealed in the debrief
        self.scenario_events: list[dict] = []
        self.trends: list[dict] = []
        self._open: dict[str, _Open] = {b.key: _Open() for b in BREACHES}
        self._pending_response: list[dict] = []
        self._next_trend = 0.0
        self.last_t = 0.0
        # Pressure-volume loops: case start, 60 s after each device / drug / volume action, end of drill.
        self.pv_snapshots: list[dict] = []
        self._pv_last: Any = None  # newest PVLoopSet seen on a frame
        self._pv_pending: list[dict] = []

    # --- inputs -------------------------------------------------------------
    def on_action(self, t: float, command: dict, actor: dict | None, channel: str, before: TelemetryFrame | None) -> None:
        rec = {
            "t_s": round(t, 2),
            "t": fmt_t(t),
            "actor": actor,
            "channel": channel,
            "command_type": command["type"],
            "command": {k: v for k, v in command.items() if v is not None},
            "delta": parameter_delta(command, before),
            "response": {"before": _snapshot(before), "after_60s": None, "at_s": round(t + RESPONSE_DELAY_S, 2)},
        }
        self.actions.append(rec)
        self._pending_response.append(rec)
        if command["type"] in PV_ACTIONS:
            label = pv_action_label(command, rec["delta"])
            if self._pv_pending and t - self._pv_pending[-1]["action_s"] < PV_COALESCE_S:
                self._pv_pending[-1]["label"] += f"; {label}"
                self._pv_pending[-1]["at_s"] = round(t + RESPONSE_DELAY_S, 2)
            else:
                self._pv_pending.append({"action_s": round(t, 2), "label": label, "at_s": round(t + RESPONSE_DELAY_S, 2),
                                         "actor": actor})
        if command["type"] == "draw_abg":
            self.diagnostics.append({"t_s": round(t, 2), "t": fmt_t(t), "type": "abg", "actor": actor, "site": command.get("site")})
        if command["type"] == "order_lab_panel":
            panel = command.get("panel", "")
            kind = ("abg" if panel.startswith("abg") or panel == "vbg" else "circuit" if panel == "ecmo_circuit_gas"
                    else "hemodynamics" if panel == "cardiac_output_study" else "labs")
            self.diagnostics.append({"t_s": round(t, 2), "t": fmt_t(t), "type": kind, "actor": actor, "panel": panel})
        if command["type"] == "order_cxr":
            self.diagnostics.append({"t_s": round(t, 2), "t": fmt_t(t), "type": "cxr", "actor": actor})
        if command["type"] == "order_ecg":
            self.diagnostics.append({"t_s": round(t, 2), "t": fmt_t(t), "type": "ecg", "actor": actor})
        if command["type"] == "set_heartmate3" and command.get("speed_ramp") == "start":
            self.diagnostics.append({"t_s": round(t, 2), "t": fmt_t(t), "type": "ramp", "actor": actor})

    def on_timeline(self, entry: TimelineEntry) -> None:
        t = entry.tick / 30.0
        if entry.kind == "scenario":
            self.scenario_events.append({"t_s": round(t, 2), "t": fmt_t(t), "note": entry.text})
            return
        if entry.kind == "action":
            return  # recorded via on_action with the parameter delta
        self.communications.append(
            {"t_s": round(t, 2), "t": fmt_t(t), "kind": entry.kind, "actor": entry.actor.model_dump(), "text": entry.text, "channel": entry.channel,
             **({"to": entry.to.model_dump()} if entry.to else {}), **({"ref": entry.ref} if entry.ref else {})}
        )
        if entry.kind == "result":
            for prefix, kind in DIAGNOSTIC_PREFIXES:
                if entry.text.startswith(prefix):
                    self.diagnostics.append({"t_s": round(t, 2), "t": fmt_t(t), "type": kind, "actor": entry.actor.model_dump()})

    def _pv_snapshot(self, t: float, label: str, kind: str, extra: dict | None = None) -> None:
        loops = self._pv_last
        if loops is None or len(self.pv_snapshots) >= PV_SNAPSHOT_LIMIT - (0 if kind == "end" else 1):
            return
        self.pv_snapshots.append({"t_s": round(t, 2), "t": fmt_t(t), "kind": kind, "label": label,
                                  "lv": _compact_loop(loops.lv), "rv": _compact_loop(loops.rv), **(extra or {})})

    def on_frame(self, t: float, frame: TelemetryFrame) -> None:
        self.last_t = t
        if frame.pv_loop is not None:
            self._pv_last = frame.pv_loop
            if not self.pv_snapshots and t >= 3.0:
                self._pv_snapshot(t, "Case start", "start")
        while self._pv_pending and self._pv_pending[0]["at_s"] <= t:
            p = self._pv_pending.pop(0)
            self._pv_snapshot(t, p["label"], "action", {"action_s": p["action_s"], "action": fmt_t(p["action_s"]), "actor": p["actor"]})
        if frame.vitals is None:
            return
        if t >= self._next_trend:
            self._next_trend = t + TREND_PERIOD_S
            o = frame.oxygenation
            self.trends.append(
                {
                    "t_s": round(t, 1),
                    "map": frame.vitals.mean_arterial_pressure,
                    "sbp": frame.vitals.systolic_bp,
                    "vis": vis_score(frame.infusions),
                    **({"impella_p": frame.impella.p_level} if frame.impella else {}),
                    **({"iabp_in": True} if frame.iabp else {}),
                    "pcwp": frame.vitals.pcwp,
                    "total_flow": frame.vitals.cardiac_output_lpm,
                    "spo2": frame.vitals.spo2,
                    "spo2_lower": round(o.spo2_lower_body * 100),
                    "hr": frame.vitals.heart_rate,
                    "cvp": frame.vitals.cvp,
                    "pulse_pressure": frame.vitals.systolic_bp - frame.vitals.diastolic_bp,
                    "pa_sys": frame.vitals.pa_systolic, "pa_dia": frame.vitals.pa_diastolic, "pa_mean": frame.vitals.pa_mean,
                    "papi": round((frame.vitals.pa_systolic - frame.vitals.pa_diastolic) / max(frame.vitals.cvp, 1), 2),
                    "svo2": round(100 * o.svo2, 1),
                    **({"lv_edv": frame.pv.lv_edv, "lv_edp": frame.pv.lv_edp, "lv_esp": frame.pv.lv_esp, "lv_sv": frame.pv.lv_sv,
                        "lv_ea": frame.pv.lv_ea, "lv_coupling": frame.pv.lv_coupling, "lv_sw_j": frame.pv.lv_sw_j, "lv_pva": frame.pv.lv_pva,
                        "rv_edv": frame.pv.rv_edv, "rv_esp": frame.pv.rv_esp, "rv_sw_j": frame.pv.rv_sw_j}
                       if frame.pv is not None else {}),
                    **({"ci": frame.profile.cardiac_index, "svr": frame.profile.svr, "pvr": frame.profile.pvr,
                        "cpo": frame.profile.cpo_w, "native_av_co": frame.profile.native_co_lpm,
                        "device_flow": frame.profile.device_flow_lpm, "td_validity": frame.profile.thermodilution}
                       if frame.profile is not None else {}),
                    **({"vent_fio2": frame.ventilator.fio2} if frame.ventilator is not None and frame.ventilator.intubated else {}),
                    **({"do2i": frame.labs.do2i, "o2er": frame.labs.o2er, "lactate": frame.labs.lactate, "hgb": frame.labs.hgb,
                        "pfhb": frame.labs.pfhb, "k": frame.labs.potassium} if frame.labs else {}),
                    **({"urine_ml_h": frame.renal.urine_ml_h, "net_balance_ml": frame.renal.net_balance_ml,
                        "iap": frame.renal.intra_abdominal_pressure} if frame.renal else {}),
                    **({"crrt_net_uf": frame.crrt.net_uf_ml_h if frame.crrt.state == "running" else 0, "crrt_dose": frame.crrt.dose_ml_kg_h}
                       if frame.crrt else {}),
                    **({"paco2": o.paco2, "ecmo_flow": frame.ecmo.flow_lpm, "ecmo_rpm": frame.ecmo.rpm, "ecmo_sweep": frame.ecmo.sweep_lpm,
                        "oxygenators": frame.ecmo.oxygenator_count, "flow_per_oxygenator": frame.ecmo.flow_per_oxygenator_lpm,
                        "rated_flow": frame.ecmo.rated_flow_lpm, "delta_p": frame.ecmo.transmembrane_pressure, "p_ven": frame.ecmo.p_ven,
                        "recirculation": frame.ecmo.recirculation_fraction,
                        "native_co": frame.vitals.cardiac_output_lpm,
                        "pre_sat": None if o.pre_oxygenator_saturation is None else round(100 * o.pre_oxygenator_saturation, 1),
                        "post_sat": None if o.post_oxygenator_saturation is None else round(100 * o.post_oxygenator_saturation, 1),
                        "ecmo_co_ratio": round(frame.ecmo.flow_lpm / max(frame.vitals.cardiac_output_lpm, 0.5), 2) if frame.ecmo.mode == "VV" else None}
                       if frame.ecmo else {}),
                    **({"pacer_mode": frame.pacemaker.mode, "pacer_v_ma": frame.pacemaker.v_output_ma, "pacer_v_sens": frame.pacemaker.v_sensitivity_mv,
                        "pacer_on": frame.pacemaker.pacing_on} if frame.pacemaker else {}),
                }
            )
        snap = None
        while self._pending_response and self._pending_response[0]["response"]["at_s"] <= t:
            snap = snap or _snapshot(frame)
            self._pending_response.pop(0)["response"]["after_60s"] = snap
        for b in BREACHES:
            st = self._open[b.key]
            value = b.test(frame)
            if value is not None:
                st.absent_since = None
                if st.onset is None:
                    if st.candidate_since is None:
                        st.candidate_since = t
                    if t - st.candidate_since >= OPEN_AFTER_S:
                        st.onset = st.candidate_since
                        st.worst = value
                        st.record = {"key": b.key, "label": b.label, "onset_s": round(st.onset, 2), "onset": fmt_t(st.onset),
                                     "resolved_s": None, "resolved": None, "duration_s": None, "worst": round(value, 1)}
                        self.breaches.append(st.record)
                else:
                    st.worst = min(st.worst, value) if b.worst == "min" else max(st.worst, value)  # type: ignore[type-var]
                    assert st.record is not None
                    st.record["worst"] = round(st.worst, 1)
            else:
                st.candidate_since = None
                if st.onset is not None:
                    if st.absent_since is None:
                        st.absent_since = t
                    if t - st.absent_since >= CLOSE_AFTER_S:
                        assert st.record is not None
                        st.record.update(resolved_s=round(st.absent_since, 2), resolved=fmt_t(st.absent_since),
                                         duration_s=round(st.absent_since - st.onset, 1))
                        self._open[b.key] = _Open()

    # --- output -------------------------------------------------------------
    def finalize(self, t_end: float) -> dict:
        if not self.pv_snapshots or self.pv_snapshots[-1]["kind"] != "end":
            self._pv_snapshot(t_end, "End of drill", "end")
        for b in self.breaches:
            if b["resolved_s"] is None:
                b["duration_s"] = round(t_end - b["onset_s"], 1)
        return {
            "session_id": self.session_id,
            "room_id": self.room_id,
            "scenario_id": self.scenario_id,
            "scenario_title": self.scenario_title,
            "duration_s": round(t_end, 1),
            "breaches": self.breaches,
            "actions": self.actions,
            "communications": self.communications,
            "diagnostics": self.diagnostics,
            "ecg_reads": self.ecg_reads,
            "scenario_events": self.scenario_events,
            "trends": self.trends,
            "pv_snapshots": self.pv_snapshots,
        }


# ------------------------------------------------------------------ metrics
CRITICAL_KEYS = ("map_low", "aortic_valve_closed", "impella_suction", "harlequin_hypoxemia", "iabp_helium_leak",
                 "hm3_low_flow", "hm3_suction", "delta_p_high", "pcwp_high")
INOTROPES = ("dobutamine", "epinephrine")


def _first(items: list[dict], after: float, pred: Callable[[dict], bool]) -> dict | None:
    return next((a for a in items if a["t_s"] >= after - 0.01 and pred(a)), None)


def _delta(a: dict, param: str) -> tuple[Any, Any]:
    d = a["delta"].get(param) or {}
    return d.get("from"), d.get("to")


def is_venting_action(a: dict) -> bool:
    c = a["command_type"]
    if c in ("insert_impella", "insert_lv_vent"):
        return True
    if c == "set_lv_vent":
        if a["command"].get("action") in ("flush", "revise"):
            return True
        f, t = _delta(a, "open_pct")
        return t is not None and (f is None or t > f)
    if c == "set_impella":
        f, t = _delta(a, "p_level")
        return t is not None and (f is None or t > f)
    if c == "set_infusion":
        f, t = _delta(a, "rate")
        drug = a["command"].get("drug")
        up = t is not None and (f or 0) < t
        down = t is not None and f is not None and t < f
        return (drug in ("dobutamine", "epinephrine") and up) or (drug in ("norepinephrine", "vasopressin") and down)
    if c == "set_ecmo":
        f, t = _delta(a, "rpm")
        return t is not None and f is not None and t < f
    if c == "set_iabp":
        return a["command"].get("pumping") is True
    return False


def is_suction_correction(a: dict) -> bool:
    """Microaxial pump: lower P-level / reposition; LVAD: lower speed or support the RV; either: volume."""
    c = a["command_type"]
    if c == "set_heartmate3":
        f, t = _delta(a, "speed_rpm")
        return t is not None and f is not None and t < f
    if c == "set_infusion":
        f, t = _delta(a, "rate")
        return a["command"].get("drug") in INOTROPES and t is not None and (f or 0) < t
    if c == "set_impella":
        f, t = _delta(a, "p_level")
        return (t is not None and f is not None and t < f) or a["command"].get("position") == "correct"
    if c == "set_temporary_vad":
        f, t = _delta(a, "speed_rpm")
        return t is not None and f is not None and t < f
    if c in ("administer_bolus", "transfuse_blood_product", "relieve_tamponade"):
        return True
    if c == "give_volume":
        return a["command"].get("ml", 0) > 0
    return False


def _onset(log: dict, *keys: str) -> float | None:
    times = [b["onset_s"] for b in log["breaches"] if b["key"] in keys]
    return min(times) if times else None


def _latency(onset: float | None, action: dict | None) -> dict:
    if onset is None:
        return {"applicable": False, "seconds": None, "onset_s": None, "action_s": None}
    return {"applicable": True, "seconds": None if action is None else round(action["t_s"] - onset, 1), "onset_s": onset,
            "action_s": None if action is None else action["t_s"]}


_NUM = re.compile(r"\d")


_ACK = re.compile(r"^\s*(yes|yeah|yep|confirm|confirmed|affirmative|do it|go ahead|proceed|correct|no|nope|negative|cancel|hold off|ok|okay|thanks?)\b", re.I)


def compute_metrics(log: dict, classify_order: Callable[[str], list[str] | None] | None = None) -> dict:
    actions = log["actions"]
    human_actions = [a for a in actions if not a.get("actor") or a["actor"].get("kind") != "system"]
    onset_any = _onset(log, *CRITICAL_KEYS)
    diag = _first(log["diagnostics"], onset_any or 0.0, lambda d: True) if onset_any is not None else None
    onset_lv = _onset(log, "aortic_valve_closed", "pcwp_high")
    vent = _first(human_actions, onset_lv or 0.0, is_venting_action) if onset_lv is not None else None
    onset_suction = _onset(log, "impella_suction", "hm3_suction")
    corr = _first(human_actions, onset_suction or 0.0, is_suction_correction) if onset_suction is not None else None

    orders = [c for c in log["communications"] if c["kind"] == "order" and c["actor"]["kind"] == "human" and not _ACK.match(c["text"])]
    explicit = []
    for o in orders:
        kinds = classify_order(o["text"]) if classify_order else None
        ok = (bool(kinds) and all(k == "tool" for k in kinds)) if kinds is not None else bool(_NUM.search(o["text"]))
        explicit.append(ok)
    compliance = (sum(explicit) / len(explicit)) if explicit else None
    callouts = [c for c in log["communications"] if c["kind"] == "callout"]
    pushbacks = [c for c in log["communications"] if c["kind"] == "clarify" and c["actor"]["kind"] == "ai"]

    timing = [b for b in log["breaches"] if b["key"] == "iabp_timing_error"]
    t_fix = None
    if timing:
        first = min(timing, key=lambda b: b["onset_s"])
        t_fix = {"applicable": True, "onset_s": first["onset_s"], "action_s": first["resolved_s"],
                 "seconds": None if first["resolved_s"] is None else round(first["resolved_s"] - first["onset_s"], 1)}
    onset_leak = _onset(log, "iabp_helium_leak")
    removal = _first(human_actions, onset_leak or 0.0, lambda a: a["command_type"] == "remove_device" and a["command"].get("device") == "iabp") if onset_leak is not None else None
    return {
        "time_to_iabp_timing_correction": {**(t_fix or _latency(None, None)), "label": "IABP timing error to corrected waveform"},
        "time_to_helium_response": {**_latency(onset_leak, removal), "label": "Helium leak to balloon removal"},
        "time_to_first_diagnostic": {**_latency(onset_any, diag), "label": "Alarm to first diagnostic (ABG / echo)"},
        "time_to_lv_venting": {**_latency(onset_lv, vent), "label": "LV distension to venting / unloading"},
        "time_to_suction_correction": {**_latency(onset_suction, corr), "label": "Suction to preload / P-level / speed correction"},
        "closed_loop_compliance": {
            "rate": None if compliance is None else round(compliance, 3),
            "explicit_orders": sum(explicit),
            "verbal_orders": len(explicit),
            "non_explicit_examples": [o["text"] for o, ok in zip(orders, explicit) if not ok][:5],
            "label": "Orders with explicit drug/parameter + target",
        },
        "safety_pushbacks": len(pushbacks),
        "escalation_callouts": len(callouts),
        "breach_seconds": {b["key"]: b["duration_s"] for b in log["breaches"]},
        "unresolved_breaches": [b["key"] for b in log["breaches"] if b["resolved_s"] is None],
    }
