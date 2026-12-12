"""AI Respiratory Therapist: bedside follow-ups that are not answers to an order.

Runs on simulation time inside the room's tick loop, next to ``escalation.py`` (which voices the RT's
unaddressed-alarm callouts). Two jobs:

* After a ventilator change takes effect, the RT reads back the new mechanics once (peak, plateau,
  driving pressure, exhaled volume, minute ventilation), the way an RT reports after re-setting a vent.
  After an inline bronchodilator the readback comes later, once it has had time to work.
* When the team takes the patient off pump for an oxygenator change (ECMO or oxy-RVAD), the RT says
  what the ventilator is giving, so the team knows the lungs are carrying the patient for ~45 s.

The RT never names a diagnosis and never quotes a number the monitor does not show.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.models.commands import Command, EcmoCircuitAction, SetTemporaryVAD, SetVentilator
from app.models.telemetry import TelemetryFrame

FOLLOW_UP_S = 10.0  # new steady breath + a few breaths to read it
BRONCHODILATOR_FOLLOW_UP_S = 90.0
MECHANICS_FIELDS = ("mode", "rate", "tidal_volume_ml", "inspiratory_pressure", "ti_s", "peep", "ett_id_mm", "atc_percent")


def mechanics_line(frame: TelemetryFrame) -> str | None:
    v = frame.ventilator
    if v is None or not v.intubated or v.disconnected:
        return None
    n = lambda x, d=0: "n/a" if x is None else f"{x:.{d}f}"  # noqa: E731
    text = (f"peak {n(v.peak_pressure)}, plateau {n(v.plateau_pressure)}, driving pressure {n(v.driving_pressure)}, "
            f"exhaled volume {n(v.exhaled_tidal_volume_ml)} mL, minute ventilation {n(v.minute_ventilation_lpm, 1)} litres")
    if v.auto_peep is not None and v.auto_peep >= 2:
        text += f", auto-PEEP {v.auto_peep:.0f}"
    return text


@dataclass
class _Due:
    at_s: float
    kind: str  # "settings" | "bronchodilator" | "suction" | "reconnect"


@dataclass
class RespiratoryTherapist:
    _due: list[_Due] = field(default_factory=list)
    _now: float = 0.0

    def note_command(self, cmd: Command, frame: TelemetryFrame | None) -> str | None:
        """Called for every executed command. Returns something the RT says at once, if anything."""
        if isinstance(cmd, SetVentilator):
            if cmd.intubate is not None:
                return None  # (re)intubation: the reference breath is new, nothing to compare
            if cmd.bronchodilator:
                self._schedule(BRONCHODILATOR_FOLLOW_UP_S, "bronchodilator")
            elif any(getattr(cmd, k) is not None for k in MECHANICS_FIELDS) or cmd.suction_ett or cmd.reconnect:
                self._schedule(FOLLOW_UP_S, "suction" if cmd.suction_ett else "reconnect" if cmd.reconnect else "settings")
            return None
        off_pump = (isinstance(cmd, EcmoCircuitAction) and cmd.action in ("exchange_oxygenator", "add_parallel_oxygenator")) or (
            isinstance(cmd, SetTemporaryVAD) and cmd.exchange_oxygenator)
        if off_pump and frame is not None and frame.ventilator is not None:
            v = frame.ventilator
            if not v.intubated:
                return "Heads up, they're not intubated: nothing on my side carries them while the pump is off."
            if frame.ecmo is not None or frame.rvad is not None:
                vt = f"volume control {v.set_tidal_volume_ml}" if v.mode == "VC" else f"pressure control {v.inspiratory_pressure:g} over PEEP"
                ask = " Do you want FiO2 100% while the pump is off?" if v.fio2 < 0.9 else ""
                return f"Off pump: the vent is carrying them now, on {vt}, rate {v.set_rate}, PEEP {v.peep:g}, FiO2 {round(v.fio2 * 100)}%.{ask}"
        return None

    def _schedule(self, delay_s: float, kind: str) -> None:
        self._due = [d for d in self._due if d.kind != kind and not (kind == "settings" and d.kind in ("suction", "reconnect"))]
        self._due.append(_Due(self._now + delay_s, kind))

    def observe(self, frame: TelemetryFrame) -> list[str]:
        self._now = frame.sim_time_s
        out: list[str] = []
        for d in [d for d in self._due if d.at_s <= self._now]:
            self._due.remove(d)
            line = mechanics_line(frame)
            if line is None:
                continue
            lead = {"settings": "Vent change is in", "bronchodilator": "After the bronchodilator",
                    "suction": "Tube suctioned", "reconnect": "Circuit back on"}[d.kind]
            extra = ""
            v = frame.ventilator
            if d.kind == "bronchodilator" and v is not None and v.resistance is not None:
                extra = f", resistance {v.resistance:.0f}"
            out.append(f"{lead}: {line}{extra}.")  # no "Vent:" prefix: an unasked report is not a team vent check
        return out
