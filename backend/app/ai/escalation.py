"""Proactive escalation: an AI team member speaks up when a critical problem is ignored.

Runs inside the room's deterministic tick loop on *simulation* time. A watched
condition that persists for ``ESCALATE_AFTER_S`` without a relevant intervention
produces a callout from the team member who would notice it at the bedside; it
repeats every ``REPEAT_S`` while still unaddressed (at most ``MAX_CALLOUTS``).
Any relevant command restarts the clock, giving the treatment time to work.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from app.models.commands import Command
from app.models.telemetry import TelemetryFrame
from app.models.timeline import AI_NURSE, AI_PERFUSIONIST, Actor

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


def _codes(f: TelemetryFrame) -> set[str]:
    return {a.code for a in f.alarms}


def _suction_msg(f: TelemetryFrame) -> str:
    imp = f.impella
    flow = f"flow down to {imp.flow_lpm:.1f} L/min at P{imp.p_level}" if imp else "flow is dropping"
    cvp = f", CVP {f.vitals.cvp}" if f.vitals else ""
    return f"Doctor, Impella suction alarm for over 20 seconds, {flow}{cvp}. Do you want me to lower the P-level or give volume?"


def _av_msg(f: TelemetryFrame) -> str:
    h = f.hemodynamics
    pcwp = f"PCWP is {h.pcwp:.0f} and pulse pressure {h.pulse_pressure:.0f}" if h else "the LV is distending"
    if f.temp_lvad is not None and f.temp_lvad.inflow_site == "la":
        return (f"Aortic valve still not opening with the LVAD draining the left atrium, {pcwp}; the LV is static, thrombus risk. "
                "Do you want inotropy to get some ejection, or anticoagulation reviewed?")
    return f"Aortic valve still not opening and {pcwp}, the LV is distending on full flow. Should we vent the LV or come down on flow?"


def _helium_msg(f: TelemetryFrame) -> str:
    return "Balloon pump helium leak alarm still active, possible balloon rupture. The balloon needs to stop and come out, please advise now."


def _map_msg(f: TelemetryFrame) -> str:
    m = f.vitals.mean_arterial_pressure if f.vitals else 0
    drips = ", ".join(f"{k} {v:g}" for k, v in sorted(f.infusions.items()) if k != "heparin") or "no pressors running"
    return f"Doctor, MAP has been {m} for over 20 seconds, {drips}. What do you want for pressure?"


WATCHES: tuple[Watch, ...] = (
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
            due = st.since + self.escalate_after_s if st.last_callout is None else st.last_callout + self.repeat_s
            if t >= due:
                st.last_callout = t
                st.count += 1
                out.append(Callout(w.key, w.actor, w.message(frame)))
        return out
