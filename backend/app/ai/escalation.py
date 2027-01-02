"""Proactive escalation: an AI team member speaks up when a critical problem is ignored.

Runs inside the room's deterministic tick loop on *simulation* time. A watched
condition that persists for ``ESCALATE_AFTER_S`` without a relevant intervention
produces a callout from the team member who would notice it at the bedside; it
repeats every ``REPEAT_S`` while still unaddressed (at most ``MAX_CALLOUTS``).
Any relevant command restarts the clock, giving the treatment time to work.

Callouts describe what the teammate sees (alarm, numbers, what is running) and never name a
diagnosis or suggest the fix: recognising the problem and choosing the treatment is the learners' job.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from app.models.commands import Command
from app.engine.narration import status_flow_phrase
from app.models.telemetry import TelemetryFrame
from app.models.timeline import AI_NURSE, AI_PERFUSIONIST, AI_RT, Actor

ESCALATE_AFTER_S = 20.0
REPEAT_S = 30.0
MAX_CALLOUTS = 3
MAP_CRITICAL = 50.0


@dataclass(frozen=True)
class Watch:
    key: str
    actor: Actor
    active: Callable[[TelemetryFrame], bool]
    message: Callable[[TelemetryFrame], str]
    relevant: frozenset[str]  # command types that count as addressing it
    after_s: float | None = None  # how long before this team member speaks up (default ESCALATE_AFTER_S)


def _codes(f: TelemetryFrame) -> set[str]:
    return {a.code for a in f.alarms}


def _suction_msg(f: TelemetryFrame) -> str:
    imp = f.impella
    # Suction cycles over seconds, so report the range the console has shown, not one instant.
    flow = f"flow {status_flow_phrase(imp)} L/min at P{imp.p_level}" if imp else "flow dropping"
    v = f.vitals
    nums = f", MAP {v.mean_arterial_pressure}, CVP {v.cvp}" if v else ""
    return f"Microaxial pump suction alarm for over 20 seconds: {flow}{nums}."


def _av_msg(f: TelemetryFrame) -> str:
    h, v = f.hemodynamics, f.vitals
    nums = []
    if h is not None:
        nums += [f"pulse pressure {h.pulse_pressure:.0f}", f"PCWP {h.pcwp:.0f}"]
    if v is not None:
        nums.append(f"MAP {v.mean_arterial_pressure}")
    if f.ecmo is not None:
        nums.append(f"ECMO {f.ecmo.flow_lpm:.1f} litres")
    elif f.temp_lvad is not None:
        nums.append(f"LVAD {f.temp_lvad.flow_lpm:.1f} litres")
    return "Arterial line has gone flat" + (": " + ", ".join(nums) if nums else "") + "."


def _helium_msg(f: TelemetryFrame) -> str:
    b = f.iabp
    state = (" Console is " + ("still pumping" if b.pumping else "in standby") + ".") if b is not None else ""
    return f"Balloon pump helium leak alarm, still active.{state}"


def _map_msg(f: TelemetryFrame) -> str:
    from .chat import drips

    m = f.vitals.mean_arterial_pressure if f.vitals else 0
    on = drips(f)
    return f"MAP's been {m} for over 20 seconds, " + (f"on {on}." if on else "nothing running.")


def _vent_numbers(f: TelemetryFrame) -> str:
    v = f.ventilator
    if v is None:
        return ""
    n = lambda x: "n/a" if x is None else f"{x:.0f}"  # noqa: E731
    return f"peak {n(v.peak_pressure)}, plateau {n(v.plateau_pressure)}, exhaled volume {n(v.exhaled_tidal_volume_ml)} mL"


def _disconnect_msg(f: TelemetryFrame) -> str:
    sat = f" Sats {f.vitals.spo2}%." if f.vitals else ""
    return f"Vent disconnect alarm, no exhaled volume.{sat}"


def _high_peak_msg(f: TelemetryFrame) -> str:
    v = f.ventilator
    res = f", resistance {v.resistance:.0f}" if v is not None and v.resistance is not None else ""
    return f"High airway pressure alarm: {_vent_numbers(f)}{res}."


def _plateau_msg(f: TelemetryFrame) -> str:
    v = f.ventilator
    dp = f", driving pressure {v.driving_pressure:.0f}" if v is not None and v.driving_pressure is not None else ""
    vt = f" on a set volume of {v.set_tidal_volume_ml} mL" if v is not None and v.mode == "VC" else ""
    return f"Plateau above 30: {_vent_numbers(f)}{dp}{vt}."


def _auto_peep_msg(f: TelemetryFrame) -> str:
    v = f.ventilator
    ap = f"{v.auto_peep:.0f}" if v is not None and v.auto_peep is not None else "some"
    rate = f" at a rate of {v.set_rate}, I:E {v.ie_ratio}" if v is not None else ""
    return f"Expiratory flow isn't reaching zero before the next breath: auto-PEEP {ap}{rate}."


def _vent_alarm(code: str) -> Callable[[TelemetryFrame], bool]:
    return lambda f: f.ventilator is not None and f.ventilator.intubated and code in _codes(f)


VENT_FIXES = frozenset({"set_ventilator"})

WATCHES: tuple[Watch, ...] = (
    Watch("vent_disconnect", AI_RT, _vent_alarm("vent.disconnect"), _disconnect_msg, VENT_FIXES, after_s=8.0),
    Watch("vent_high_peak", AI_RT, _vent_alarm("vent.high_peak"), _high_peak_msg, VENT_FIXES | {"set_infusion"}, after_s=12.0),
    Watch("vent_high_plateau", AI_RT, _vent_alarm("vent.high_plateau"), _plateau_msg, VENT_FIXES),
    Watch("vent_auto_peep", AI_RT, _vent_alarm("vent.auto_peep"), _auto_peep_msg, VENT_FIXES),
    Watch(
        "impella_suction",
        AI_NURSE,
        lambda f: "impella.suction" in _codes(f),
        _suction_msg,
        frozenset({"set_impella", "administer_bolus", "give_volume", "set_infusion", "set_ecmo", "remove_device"}),
    ),
    Watch(
        "lv_distension",
        AI_PERFUSIONIST,
        lambda f: "patient.av_closed" in _codes(f),
        _av_msg,
        frozenset({"set_ecmo", "insert_impella", "set_impella", "set_infusion", "set_iabp"}),
    ),
    Watch(
        "helium_leak",
        AI_NURSE,
        lambda f: "iabp.helium_leak" in _codes(f),
        _helium_msg,
        frozenset({"set_iabp", "remove_device"}),
    ),
    Watch(
        "map_critical",
        AI_NURSE,
        lambda f: f.vitals is not None and f.vitals.mean_arterial_pressure < MAP_CRITICAL,
        _map_msg,
        frozenset({"set_infusion", "administer_bolus", "give_volume", "set_ecmo", "set_impella", "set_heartmate3", "set_iabp"}),
    ),
)


@dataclass(frozen=True)
class Callout:
    key: str
    actor: Actor
    text: str
    repeat: bool = False  # same alarm again: no re-introduction


@dataclass
class _State:
    since: float | None = None  # sim time the clock (re)started
    last_callout: float | None = None
    count: int = 0


@dataclass
class AlarmEscalator:
    watches: tuple[Watch, ...] = WATCHES
    escalate_after_s: float = ESCALATE_AFTER_S
    repeat_s: float = REPEAT_S
    _state: dict[str, _State] = field(default_factory=dict)
    _now: float = 0.0

    def note_command(self, cmd: Command) -> None:
        """A relevant intervention restarts the clock for the conditions it addresses."""
        for w in self.watches:
            st = self._state.get(w.key)
            if st is not None and st.since is not None and cmd.type in w.relevant:
                st.since = self._now
                st.last_callout = None

    def observe(self, frame: TelemetryFrame, enabled: Callable[[Actor], bool] = lambda a: True) -> list[Callout]:
        t = frame.sim_time_s
        self._now = t
        out: list[Callout] = []
        for w in self.watches:
            st = self._state.setdefault(w.key, _State())
            if frame.vitals is None or not w.active(frame):
                st.since, st.last_callout, st.count = None, None, 0
                continue
            if st.since is None:
                st.since = t
                continue
            if st.count >= MAX_CALLOUTS or not enabled(w.actor):
                continue
            due = st.since + (w.after_s if w.after_s is not None else self.escalate_after_s) if st.last_callout is None else st.last_callout + self.repeat_s
            if t >= due:
                st.last_callout = t
                st.count += 1
                text = w.message(frame)
                if st.count > 1:  # say it differently the second and third time
                    text = text.replace(" for over 20 seconds", "")
                    lead = text[0].lower() + text[1:] if text[1:2].islower() else text  # keep "MAP", "ECMO"
                    text = ("Still the same: " if st.count == 2 else "Again: ") + lead
                out.append(Callout(w.key, w.actor, text, repeat=st.count > 1))
        return out
