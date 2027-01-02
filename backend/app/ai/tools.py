"""Deterministic tool calls the AI team members use to act on the simulator.

The same ``ToolBridge`` is used by

* the LiveKit realtime voice worker (``voice_agent.py``), whose LLM calls these
  tools by name, against a remote room (HTTP/WebSocket to the backend), and
* the offline order interpreter (``agent_core.py``), in-process against a
  ``SimRunner``, for typed orders and browser speech recognition without API keys.

Every call goes through the safety review (``guardrails.py``) and returns what the
AI should say back. Executed changes are logged on the room timeline with the AI
team member as actor; read-backs and clarifications are logged too, so the
debrief sees the full closed loop.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from collections.abc import Callable
from typing import Any, Literal, Protocol

from pydantic import ValidationError

from app.engine.narration import status_flow_phrase
from app.engine.pharmacology import Drug
from app.models.commands import (
    AdministerBolus,
    AdministerDiuretic,
    AdministerDrugDose,
    CRRTAction,
    ConnectPacemaker,
    PacemakerAction,
    SetPacemaker,
    SetCRRT,
    StartCRRT,
    Command,
    AdjustCannula,
    ChangeCannula,
    DrawABG,
    EcmoCircuitAction,
    InsertLVVent,
    SetLVVent,
    OrderCXR,
    OrderECG,
    OrderLabPanel,
    SetECMO,
    SetHeartMate3,
    SetIABP,
    SetImpella,
    SetImpellaPurge,
    SetInfusion,
    RelieveTamponade,
    SetTemporaryVAD,
    SetVentilator,
    TransfuseBloodProduct,
)
from app.engine.labs_and_oxygenation import PANEL_LABEL, TURNAROUND_S
from app.models.telemetry import BloodGas, Hemodynamics, LabReportOut, PacemakerStatus, TelemetryFrame
from app.models.timeline import AI_NURSE, AI_PERFUSIONIST, AI_RT, ECHO_REPORT, Actor, Channel, EntryKind

from app.engine.devices.heartmate3 import lvedd_cm, septal_position

from app.engine.pharmacology import DOSE_DEFAULT, DOSE_UNITS, DoseDrug

from .describe import DOSE_DRUG_LABEL, DRUG_LABEL, FLUID_LABEL, describe_cannula_change, fdo2_pct, fmt_rate
from .guardrails import has_alarm, review

ToolStatus = Literal["done", "needs_confirmation", "refused", "info", "not_ai", "report"]
DrugName = Literal["norepinephrine", "dobutamine", "epinephrine", "vasopressin", "milrinone", "esmolol", "nicardipine", "inhaled_nitric_oxide", "heparin", "bivalirudin",
                   "dopamine", "furosemide", "methylene_blue"]
DoseDrugName = Literal["methylene_blue", "hydroxocobalamin"]
LabPanelName = Literal["abg_radial", "vbg", "ecmo_circuit_gas", "coags_act", "hemolysis_bmp", "cbc", "abg_left_radial", "abg_femoral", "oxygen_transport", "cardiac_output_study"]
BloodProduct = Literal["prbc", "platelets", "ffp", "cryo"]
FluidType = Literal["crystalloid", "albumin", "prbc"]
DiagnosticType = Literal["abg", "tee_status", "circuit_check", "renal_check", "cxr", "ecg"]
IabpRatio = Literal["1:1", "1:2", "1:3"]
IABP_OFFSET_LIMIT_MS = 100
HM3_TYPICAL_RPM = (4800, 6200)

# Which AI team member owns each tool (persona switching).
TOOL_OWNER: dict[str, Actor] = {
    "adjust_ecmo_settings": AI_PERFUSIONIST,
    "adjust_impella_settings": AI_NURSE,
    "administer_fluid_bolus": AI_NURSE,
    "titrate_infusion": AI_NURSE,
    "adjust_iabp_settings": AI_NURSE,
    "adjust_hm3_settings": AI_NURSE,
    "adjust_ventilator": AI_RT,
    "ventilator_check": AI_RT,
    "airway_procedure": AI_RT,
    "request_diagnostic_update:abg": AI_RT,
    "request_diagnostic_update:tee_status": AI_NURSE,
    "request_diagnostic_update:circuit_check": AI_PERFUSIONIST,
    "order_lab_panel": AI_NURSE,
    "order_lab_panel:ecmo_circuit_gas": AI_PERFUSIONIST,
    "order_lab_panel:abg_radial": AI_RT,
    "order_lab_panel:abg_left_radial": AI_RT,
    "order_lab_panel:abg_femoral": AI_RT,
    "order_lab_panel:vbg": AI_RT,
    "transfuse_blood_product": AI_NURSE,
    "inspect_ecmo_circuit": AI_PERFUSIONIST,
    "adjust_cannula_position": AI_PERFUSIONIST,
    "change_cannula": AI_PERFUSIONIST,
    "ecmo_circuit_procedure": AI_PERFUSIONIST,
    "adjust_temporary_vad": AI_PERFUSIONIST,
    "manage_lv_vent": AI_PERFUSIONIST,
    "relieve_tamponade": AI_NURSE,
    "adjust_crrt": AI_NURSE,
    "administer_diuretic": AI_NURSE,
    "administer_drug_dose": AI_NURSE,
    "request_diagnostic_update:renal_check": AI_NURSE,
    "request_diagnostic_update:cxr": AI_NURSE,
    "request_diagnostic_update:ecg": AI_NURSE,
    "adjust_pacemaker": AI_NURSE,
    "pacemaker_check": AI_NURSE,
}


def diagnostic_owner(type: str, frame: TelemetryFrame | None) -> Actor:  # noqa: A002
    """Circuit checks belong to Perfusion when there is ECMO; LVAD / IABP console readouts to the RN; blood gases to the RT."""
    if type == "circuit_check" and frame is not None and frame.ecmo is None and not (frame.rvad or frame.temp_lvad) and (frame.heartmate3 or frame.iabp or frame.impella_rp):
        return AI_NURSE
    return TOOL_OWNER[f"request_diagnostic_update:{type}"]


GAS_PANELS = ("abg_radial", "abg_left_radial", "abg_femoral", "vbg")


def covering(owner: Actor, ai_covers: Callable[[Actor], bool]) -> Actor:
    """Blood gases are the RT's job; when a person staffs the RT role the AI RN still draws them."""
    if owner is AI_RT and not ai_covers(AI_RT) and ai_covers(AI_NURSE):
        return AI_NURSE
    return owner


class RoomPort(Protocol):
    """How the bridge reaches a room: in-process ``SimRunner`` or the backend over the network."""

    def frame(self) -> TelemetryFrame | None: ...

    def ai_covers(self, actor: Actor) -> bool: ...

    async def submit(self, command: Command, actor: Actor, channel: Channel) -> BloodGas | LabReportOut | PacemakerStatus | None:
        """Apply the command (raise ValueError if rejected). Returns the ABG for draw_abg, the report for order_lab_panel."""
        ...

    async def log(self, kind: EntryKind, actor: Actor, text: str, channel: Channel) -> None: ...


@dataclass
class ToolResult:
    status: ToolStatus
    actor: Actor
    speech: str
    commands: list[dict[str, Any]] = field(default_factory=list)
    pending: dict[str, Any] | None = None  # tool + args to re-run with confirmed=True

    def for_llm(self) -> str:
        """Compact string returned to the realtime model as the tool output."""
        hint = {
            "done": "Executed. Read this back to the team in one short sentence:",
            "needs_confirmation": "NOT executed. Say this concern and wait for the clinician to confirm (then call again with confirmed=true):",
            "refused": "NOT executed. Tell the team:",
            "info": "Report this result in at most two short sentences:",
            "not_ai": "NOT executed, a human team member holds this role. Tell the team:",
            "report": "The official report is now posted for the team to review. Do NOT read it out or summarise it; "
                      "at most say the report is up. For your own reference only:",
        }[self.status]
        return f"{hint} {self.speech}"


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _pct(fraction: float | None) -> str:
    return "n/a" if fraction is None else f"{round(fraction * 100)}%"


class ToolBridge:
    def __init__(self, port: RoomPort, channel: Channel = "voice", log_speech: bool = True) -> None:
        self.port = port
        self.channel = channel
        self.log_speech = log_speech
        self.last: ToolResult | None = None
        self.memory: dict[str, dict[str, Any]] = {}  # teammates' last reports (recall.py), shared with chat

    # ------------------------------------------------------------ plumbing
    async def _say(self, kind: EntryKind, result: ToolResult) -> ToolResult:
        self.last = result
        if self.log_speech:
            await self.port.log(kind, result.actor, result.speech, "ai")
        return result

    async def _run(
        self,
        tool: str,
        args: dict[str, Any],
        commands: list[Command],
        readback: str,
        confirmed: bool,
        owner: Actor,
    ) -> ToolResult:
        if not self.port.ai_covers(owner):
            return await self._say(
                "clarify",
                ToolResult("not_ai", owner, f"{owner.name.replace('AI ', '')} is staffed by a team member; please direct that order to them."),
            )
        frame = self.port.frame()
        if not confirmed:
            for cmd in commands:
                concern = review(cmd, frame)
                if concern is not None:
                    status: ToolStatus = "refused" if concern.level == "refuse" else "needs_confirmation"
                    pending = {"tool": tool, "args": {**args, "confirmed": True}} if status == "needs_confirmation" else None
                    return await self._say("clarify", ToolResult(status, owner, concern.text, pending=pending))
        else:
            for cmd in commands:
                concern = review(cmd, frame)
                if concern is not None and concern.level == "refuse":
                    return await self._say("clarify", ToolResult("refused", owner, concern.text))
        if self.log_speech:
            await self.port.log("readback", owner, readback, "ai")
        done: list[dict[str, Any]] = []
        for cmd in commands:
            try:
                await self.port.submit(cmd, owner, self.channel)
            except ValueError as exc:
                res = ToolResult("refused", owner, f"Unable: {exc}", commands=done)
                return await self._say("clarify", res)
            done.append(cmd.model_dump(mode="json", exclude_none=True))
        self.last = ToolResult("done", owner, readback, commands=done)
        return self.last

    @staticmethod
    def _invalid(owner: Actor, exc: ValidationError) -> ToolResult:
        e = exc.errors()[0]
        field_ = ".".join(str(p) for p in e["loc"]) or "value"
        return ToolResult("refused", owner, f"I can't do that: {field_} {e['msg'].lower()}.")

    # ------------------------------------------------------------ tools
    async def adjust_ecmo_settings(
        self,
        rpm: float | None = None,
        sweep_gas: float | None = None,
        fdo2: float | None = None,
        clamp: bool | None = None,
        confirmed: bool = False,
    ) -> ToolResult:
        """Perfusionist: ECMO pump speed (RPM), sweep gas (L/min), blender FdO2 (0.21-1.0 or %), clamp."""
        owner = AI_PERFUSIONIST
        args = {"rpm": rpm, "sweep_gas": sweep_gas, "fdo2": fdo2, "clamp": clamp}
        frame = self.port.frame()
        e = frame.ecmo if frame else None
        if e is None:
            return await self._say("clarify", ToolResult("refused", owner, "There is no ECMO circuit on this patient."))
        if fdo2 is not None and fdo2 > 1.0:
            fdo2 = fdo2 / 100.0
        if all(v is None for v in (rpm, sweep_gas, fdo2, clamp)):
            return await self._say(
                "clarify",
                ToolResult("needs_confirmation", owner, f"What change on the circuit? We are at {e.rpm:.0f} RPM, {e.flow_lpm:.1f} L/min, sweep {e.sweep_lpm:g}."),
            )
        try:
            cmd = SetECMO(rpm=rpm, sweep_lpm=sweep_gas, fio2=fdo2, clamped=clamp)
        except ValidationError as exc:
            return await self._say("clarify", self._invalid(owner, exc))
        parts = []
        if rpm is not None:
            parts.append(f"RPM from {e.rpm:.0f} to {rpm:.0f}")
        if sweep_gas is not None:
            parts.append(f"sweep from {e.sweep_lpm:g} to {sweep_gas:g} liters")
        if fdo2 is not None:
            parts.append(f"FdO2 from {fdo2_pct(e.fio2)} to {fdo2_pct(fdo2)}")
        if clamp is not None:
            parts.append("clamping the circuit" if clamp else "unclamping, flow back on")
        readback = _cap(", ".join(parts) + ", going now.")
        return await self._run("adjust_ecmo_settings", args, [cmd], readback, confirmed, owner)

    async def adjust_impella_settings(
        self,
        p_level: int | None = None,
        reposition_cannula: bool = False,
        reset_purge: bool = False,
        device: Literal["impella", "impella_rp"] | None = None,
        confirmed: bool = False,
    ) -> ToolResult:
        """RN: Microaxial pump P-level (0-9), reposition to correct position, reset/flush purge. device picks the
        left-sided microaxial pump or the right-sided microaxial pump (default: whichever is in place, left first)."""
        owner = AI_NURSE
        frame = self.port.frame()
        if device is None:
            device = "impella_rp" if frame is not None and frame.impella is None and frame.impella_rp is not None else "impella"
        args = {"p_level": p_level, "reposition_cannula": reposition_cannula, "reset_purge": reset_purge, "device": device}
        imp = (frame.impella_rp if device == "impella_rp" else frame.impella) if frame else None
        name = "Right-sided microaxial pump" if device == "impella_rp" else "Microaxial pump"
        if imp is None:
            return await self._say("clarify", ToolResult("refused", owner, f"There is no {name} in place."))
        if p_level is None and not reposition_cannula and not reset_purge:
            return await self._say(
                "clarify", ToolResult("needs_confirmation", owner, f"What do you want on the {name}? It is at P{imp.p_level}, {status_flow_phrase(imp)} L/min.")
            )
        commands: list[Command] = []
        parts = []
        try:
            if p_level is not None or reposition_cannula:
                commands.append(SetImpella(device=device, p_level=p_level, position="correct" if reposition_cannula else None))
        except ValidationError as exc:
            return await self._say("clarify", self._invalid(owner, exc))
        if p_level is not None:
            parts.append(f"{name} P{imp.p_level} to P{p_level}")
        if reposition_cannula:
            parts.append(f"repositioning the {name} under {'fluoro' if device == 'impella_rp' else 'echo'}")
        if reset_purge:
            blocked = has_alarm(frame, f"{device}.purge_blocked")
            commands.append(SetImpellaPurge(device=device, action="replace_cassette" if blocked else "flush"))
            parts.append("replacing the purge cassette" if blocked else "flushing the purge")
        readback = _cap(", ".join(parts) + ".")
        return await self._run("adjust_impella_settings", args, commands, readback, confirmed, owner)

    async def adjust_temporary_vad(
        self,
        vad: Literal["rvad", "lvad"] | None = None,
        target_rpm: int | None = None,
        hand_crank: bool | None = None,
        restore_power: bool | None = None,
        reposition_cannula: bool = False,
        low_flow_alarm_lpm: float | None = None,
        confirmed: bool = False,
        oxygenator: bool | None = None,
        sweep_gas: float | None = None,
        fdo2: float | None = None,
        exchange_oxygenator: bool = False,
        distal_perfusion: bool = False,
        infusate_rate_ml_h: float | None = None,
        infusate_action: Literal["clear_line", "change_bag"] | None = None,
    ) -> ToolResult:
        """Perfusionist: temporary centrifugal RVAD / LVAD console: speed, hand crank, power, cannula reposition
        (RVAD outflow into the PA; LA-FA transseptal inflow back into the LA), the circuit oxygenator (oxy-RVAD or
        LA-FA: splice in / out, sweep, FdO2, exchange), and for the percutaneous LA-FA pump the infusate and a
        distal perfusion catheter."""
        owner = AI_PERFUSIONIST
        frame = self.port.frame()
        if vad is None and frame is not None:
            vad = "rvad" if frame.rvad is not None and frame.temp_lvad is None else ("lvad" if frame.temp_lvad is not None and frame.rvad is None else None)
        args = {"vad": vad, "target_rpm": target_rpm, "hand_crank": hand_crank, "restore_power": restore_power,
                "reposition_cannula": reposition_cannula, "low_flow_alarm_lpm": low_flow_alarm_lpm,
                "oxygenator": oxygenator, "sweep_gas": sweep_gas, "fdo2": fdo2, "exchange_oxygenator": exchange_oxygenator,
                "distal_perfusion": distal_perfusion, "infusate_rate_ml_h": infusate_rate_ml_h, "infusate_action": infusate_action}
        if fdo2 is not None and fdo2 > 1:
            fdo2 = fdo2 / 100.0
        oxy_args = (oxygenator, sweep_gas, fdo2)
        lafa_args = distal_perfusion or infusate_rate_ml_h is not None or infusate_action is not None
        has_lafa = frame is not None and frame.temp_lvad is not None and frame.temp_lvad.percutaneous is not None
        if vad is None and lafa_args:
            vad = "lvad"
        if vad is None and (any(x is not None for x in oxy_args) or exchange_oxygenator):
            vad = "lvad" if has_lafa and not (frame and frame.rvad and frame.rvad.oxygenator) else "rvad"
        if frame is None or (frame.rvad is None and frame.temp_lvad is None):
            return await self._say("clarify", ToolResult("refused", owner, "There is no temporary VAD on this patient."))
        if vad is None:
            r, lv = frame.rvad, frame.temp_lvad
            return await self._say("clarify", ToolResult("needs_confirmation", owner,
                f"Which pump? RVAD {r.speed_set_rpm:.0f} RPM {r.flow_lpm:.1f} L/min, LVAD {lv.speed_set_rpm:.0f} RPM {lv.flow_lpm:.1f} L/min."))  # type: ignore[union-attr]
        v = frame.rvad if vad == "rvad" else frame.temp_lvad
        name = "RVAD" if vad == "rvad" else "LVAD"
        if v is None:
            return await self._say("clarify", ToolResult("refused", owner, f"There is no temporary {name} on this patient."))
        pc = v.percutaneous
        if pc is not None:
            name = "LA-FA pump"
        if lafa_args and pc is None:
            return await self._say("clarify", ToolResult("refused", owner, "Infusate and distal perfusion belong to the percutaneous LA-FA pump; there isn't one on this patient."))
        if (any(x is not None for x in (sweep_gas, fdo2)) or exchange_oxygenator) and not v.oxygenator and not oxygenator:
            return await self._say("clarify", ToolResult("refused", owner, f"There is no oxygenator in the {name} circuit. Splice one in first?"))
        if all(x is None for x in (target_rpm, hand_crank, restore_power, low_flow_alarm_lpm, *oxy_args)) and not reposition_cannula and not exchange_oxygenator and not lafa_args:
            return await self._say("clarify", ToolResult("needs_confirmation", owner,
                f"What change on the {name}? {v.speed_set_rpm:.0f} RPM, {v.flow_lpm:.1f} L/min, inlet {v.inlet_pressure_mmhg:.0f} mmHg."))
        try:
            cmd = SetTemporaryVAD(vad=vad, speed_rpm=target_rpm, hand_crank=hand_crank, restore_power=restore_power,
                                  reposition=reposition_cannula or None, low_flow_alarm_lpm=low_flow_alarm_lpm,
                                  oxygenator=oxygenator, sweep_lpm=sweep_gas, fio2=fdo2, exchange_oxygenator=exchange_oxygenator or None,
                                  distal_perfusion=distal_perfusion or None, infusate_rate_ml_h=infusate_rate_ml_h, infusate_action=infusate_action)
        except ValidationError as exc:
            return await self._say("clarify", self._invalid(owner, exc))
        parts = []
        if restore_power:
            parts.append(f"{name} console back on power")
        if hand_crank:
            parts.append(f"hand cranking the {name} at about 2500 RPM")
        elif hand_crank is False:
            parts.append(f"off the hand crank on the {name}")
        if target_rpm is not None:
            parts.append(f"{name} from {v.speed_set_rpm:.0f} to {target_rpm} RPM")
        if reposition_cannula:
            parts.append("readvancing the transseptal cannula into the left atrium under TEE and fluoro, about 90 seconds" if pc is not None
                         else "repositioning the RVAD cannula into the PA under fluoro")
        if distal_perfusion:
            parts.append("placing a distal perfusion catheter in the cannulated leg")
        if infusate_action == "clear_line":
            parts.append("clearing the infusate line")
        elif infusate_action == "change_bag":
            parts.append("hanging a new infusate bag and reconnecting")
        if infusate_rate_ml_h is not None and pc is not None:
            parts.append(f"infusate from {pc.infusate_rate_set_ml_h:g} to {infusate_rate_ml_h:g} mL/h")
        if low_flow_alarm_lpm is not None:
            parts.append(f"{name} low-flow alarm at {low_flow_alarm_lpm:g} L/min")
        if oxygenator:
            parts.append(f"splicing an oxygenator into the {name} circuit")
        elif oxygenator is False:
            parts.append(f"taking the oxygenator out of the {name} circuit")
        if sweep_gas is not None:
            parts.append(f"{name} oxygenator sweep {'from ' + format(v.sweep_lpm, 'g') + ' ' if v.sweep_lpm is not None else ''}to {sweep_gas:g} L/min")
        if fdo2 is not None:
            parts.append(f"{name} oxygenator FdO2 to {round(fdo2 * 100)}%")
        if exchange_oxygenator:
            parts.append(f"changing out the {name} oxygenator, pump off about 45 seconds")
        readback = _cap(", ".join(parts) + ".")
        return await self._run("adjust_temporary_vad", args, [cmd], readback, confirmed, owner)

    async def relieve_tamponade(self, method: Literal["surgical_reexploration", "pericardiocentesis"] = "surgical_reexploration",
                                confirmed: bool = False) -> ToolResult:
        """RN: call cardiac surgery for bedside re-exploration (or set up pericardiocentesis) on the physician's order."""
        owner = AI_NURSE
        args = {"method": method}
        cmd = RelieveTamponade(method=method)
        what = "bedside chest re-exploration" if method == "surgical_reexploration" else "pericardiocentesis"
        readback = f"Calling cardiac surgery for {what}; setting up now, about a minute."
        return await self._run("relieve_tamponade", args, [cmd], readback, confirmed, owner)

    async def adjust_iabp_settings(
        self,
        ratio: IabpRatio | None = None,
        inflation_offset_ms: int | None = None,
        deflation_offset_ms: int | None = None,
        standby: bool | None = None,
        confirmed: bool = False,
    ) -> ToolResult:
        """RN: IABP assist ratio, inflation/deflation timing offsets (ms, -100..+100 around the
        dicrotic notch / systolic upstroke; negative = earlier) and standby/resume."""
        owner = AI_NURSE
        args = {"ratio": ratio, "inflation_offset_ms": inflation_offset_ms, "deflation_offset_ms": deflation_offset_ms, "standby": standby}
        frame = self.port.frame()
        b = frame.iabp if frame else None
        if b is None:
            return await self._say("clarify", ToolResult("refused", owner, "There is no balloon pump in place."))
        if all(v is None for v in (ratio, inflation_offset_ms, deflation_offset_ms, standby)):
            return await self._say(
                "clarify",
                ToolResult("needs_confirmation", owner, f"What change on the balloon? We are {'pumping' if b.pumping else 'in standby'} 1:{b.ratio}, "
                           f"inflation {b.inflate_offset_ms:+.0f} ms, deflation {b.deflate_offset_ms:+.0f} ms."),
            )
        for name, v in (("inflation", inflation_offset_ms), ("deflation", deflation_offset_ms)):
            if v is not None and abs(v) > IABP_OFFSET_LIMIT_MS:
                return await self._say(
                    "clarify", ToolResult("refused", owner, f"The console moves {name} by at most {IABP_OFFSET_LIMIT_MS} ms either way; what offset do you want?")
                )
        if ratio is not None and ratio not in ("1:1", "1:2", "1:3"):
            return await self._say("clarify", ToolResult("refused", owner, "The ratio can be 1:1, 1:2 or 1:3."))
        try:
            cmd = SetIABP(
                ratio=int(ratio.split(":")[1]) if ratio else None,  # type: ignore[arg-type]
                inflate_offset_ms=inflation_offset_ms,
                deflate_offset_ms=deflation_offset_ms,
                pumping=None if standby is None else not standby,
            )
        except ValidationError as exc:
            return await self._say("clarify", self._invalid(owner, exc))
        parts = []
        if standby is True:
            parts.append("balloon to standby")
        elif standby is False:
            parts.append("balloon pumping again")
        if ratio is not None:
            parts.append(f"ratio 1:{b.ratio} to {ratio}")
        if inflation_offset_ms is not None:
            parts.append(f"inflation from {b.inflate_offset_ms:+.0f} to {inflation_offset_ms:+d} ms")
        if deflation_offset_ms is not None:
            parts.append(f"deflation from {b.deflate_offset_ms:+.0f} to {deflation_offset_ms:+d} ms")
        readback = _cap(", ".join(parts) + ".")
        return await self._run("adjust_iabp_settings", args, [cmd], readback, confirmed, owner)

    async def adjust_hm3_settings(
        self, target_rpm: int | None = None, perform_speed_ramp: bool | None = None, confirmed: bool = False
    ) -> ToolResult:
        """RN: LVAD fixed speed (RPM) and the echo-guided speed ramp study (true starts it, false aborts it)."""
        owner = AI_NURSE
        args = {"target_rpm": target_rpm, "perform_speed_ramp": perform_speed_ramp}
        frame = self.port.frame()
        m = frame.heartmate3 if frame else None
        if m is None:
            return await self._say("clarify", ToolResult("refused", owner, "There is no LVAD on this patient."))
        if target_rpm is None and perform_speed_ramp is None:
            return await self._say(
                "clarify",
                ToolResult("needs_confirmation", owner, f"What change on the LVAD? Speed {m.speed_set_rpm:.0f}, flow {m.flow_lpm:.1f}, PI {m.pulsatility_index:.1f}, power {m.power_w:.1f} watts."),
            )
        if target_rpm is not None and perform_speed_ramp:
            return await self._say("clarify", ToolResult("needs_confirmation", owner, "A ramp study runs its own speeds; do you want the ramp or a new fixed speed?"))
        try:
            if perform_speed_ramp is not None:
                cmd = SetHeartMate3(speed_ramp="start" if perform_speed_ramp else "abort")
            else:
                cmd = SetHeartMate3(speed_rpm=target_rpm)
        except ValidationError as exc:
            return await self._say("clarify", self._invalid(owner, exc))
        if perform_speed_ramp:
            readback = f"Starting the speed ramp from 4800 RPM in 200 RPM steps with echo at each step; I'll stop on suction and go back to {m.speed_set_rpm:.0f}."
        elif perform_speed_ramp is False:
            readback = f"Stopping the ramp, back to {m.speed_set_rpm:.0f} RPM."
        else:
            readback = f"LVAD speed from {m.speed_set_rpm:.0f} to {target_rpm} RPM."
        return await self._run("adjust_hm3_settings", args, [cmd], readback, confirmed, owner)

    async def administer_fluid_bolus(
        self, volume_ml: float, fluid_type: FluidType = "crystalloid", confirmed: bool = False
    ) -> ToolResult:
        """RN: IV fluid bolus (crystalloid, albumin or packed red cells), 50-1000 mL."""
        owner = AI_NURSE
        args = {"volume_ml": volume_ml, "fluid_type": fluid_type}
        if volume_ml > 1000:
            return await self._say("clarify", ToolResult("refused", owner, "I give boluses up to 1000 mL at a time; how much for this one?"))
        try:
            cmd = AdministerBolus(ml=volume_ml, fluid=fluid_type)
        except ValidationError as exc:
            return await self._say("clarify", self._invalid(owner, exc))
        readback = f"{volume_ml:.0f} mL {FLUID_LABEL[fluid_type]} bolus, going in now."
        return await self._run("administer_fluid_bolus", args, [cmd], readback, confirmed, owner)

    async def titrate_infusion(self, drug_name: DrugName, rate: float, confirmed: bool = False) -> ToolResult:
        """RN: set an infusion rate in the drug's unit (rate 0 stops it)."""
        owner = AI_NURSE
        args = {"drug_name": drug_name, "rate": rate}
        try:
            Drug(drug_name)
            cmd = SetInfusion(drug=drug_name, rate=rate)
        except (ValueError, ValidationError):
            return await self._say("clarify", ToolResult("refused", owner, f"{drug_name} at {rate:g} is outside what I can run here."))
        frame = self.port.frame()
        current = frame.infusions.get(drug_name, 0.0) if frame else 0.0
        label = DRUG_LABEL[drug_name]
        if rate == 0 and not current:
            return await self._say("result", ToolResult("info", owner, f"{label} is not running."))
        if rate == 0:
            readback = f"{label} off."
        elif current == 0:
            readback = f"Starting {label.lower()} at {fmt_rate(drug_name, rate)}."
        else:
            readback = f"{label} from {fmt_rate(drug_name, current)} to {fmt_rate(drug_name, rate)}."
        return await self._run("titrate_infusion", args, [cmd], readback, confirmed, owner)

    async def request_diagnostic_update(
        self, type: DiagnosticType, site: Literal["right_radial", "femoral"] = "right_radial"  # noqa: A002
    ) -> ToolResult:
        """abg: draw a blood gas; tee_status: current echo findings; circuit_check: device circuit readout."""
        owner = covering(diagnostic_owner(type, self.port.frame()), self.port.ai_covers)
        if not self.port.ai_covers(owner):
            return await self._say("clarify", ToolResult("not_ai", owner, "That role is staffed by a team member; please ask them."))
        frame = self.port.frame()
        if type == "abg":
            try:
                gas = await self.port.submit(DrawABG(site=site), owner, self.channel)
            except ValueError as exc:
                return await self._say("clarify", ToolResult("refused", owner, f"Unable: {exc}"))
            if gas is None:
                return await self._say("result", ToolResult("info", owner, "Gas sent, waiting on the result."))
            where = "Right radial" if site == "right_radial" else "Femoral"
            text = (
                f"{where} gas: pH {gas.ph:.2f}, CO2 {gas.paco2:.0f}, O2 {gas.pao2:.0f}, "
                f"bicarb {gas.hco3:.0f}, lactate {gas.lactate:.1f}."
            )
            if owner is AI_RT and frame is not None:
                text += vent_context(frame)
            return await self._say("result", ToolResult("info", owner, text))
        if type == "cxr":
            try:
                await self.port.submit(OrderCXR(), owner, self.channel)
            except ValueError as exc:
                return await self._say("clarify", ToolResult("refused", owner, f"Unable: {exc}"))
            return await self._say("readback", ToolResult("ok", owner, "Portable chest film shot; images up in about a minute."))
        if type == "ecg":
            try:
                await self.port.submit(OrderECG(), owner, self.channel)
            except ValueError as exc:
                return await self._say("clarify", ToolResult("refused", owner, f"Unable: {exc}"))
            return await self._say("readback", ToolResult("ok", owner, "Getting a 12-lead now; leads on, it will print in about thirty seconds."))
        if frame is None or frame.hemodynamics is None:
            return await self._say("result", ToolResult("info", owner, "No reading yet, give me a few seconds."))
        h = frame.hemodynamics
        if type == "tee_status":
            if h.lv_stasis and has_alarm(frame, "patient.av_closed_vented"):
                av = "aortic valve staying closed while the LV device empties the ventricle"
            else:
                av = aortic_valve_words(h)
                if h.lv_smoke > 0.4 and lv_device_flow(frame) < 1.0:
                    av += " with smoke in the LV"
            size = lv_size_words(h.lvedv)
            ef = h.lv_ejection_fraction
            function = "barely contracting" if ef < 0.1 else f"EF about {round(ef * 100)}%"
            extra = ""
            if frame.impella is not None:
                extra = " Microaxial pump in good position." if frame.impella.position == "correct" else " Microaxial pump inlet looks malpositioned."
                if frame.impella.suction:
                    extra = " Septum and walls are sucking in around the microaxial pump inlet."
            vent = frame.ecmo.surgical_vent if frame.ecmo else None
            if vent is not None and vent.inserting_s is None:
                where = {"lv_apex": "at the LV apex", "rspv_lv": "across the mitral valve from the RSPV", "la": "in the left atrium", "pa": "in the main PA"}[vent.site]
                extra += f" Surgical vent {where}"
                if vent.suction:
                    extra += ", the walls are collapsing onto the vent tip."
                elif vent.flow_lpm < 0.3 or vent.open_pct <= 0:
                    extra += ", little or no flow into it" + (", echogenic material in the cannula." if vent.thrombus > 0.4 else ".")
                else:
                    extra += ", draining well."
                if vent.chamber == "la" and h.lv_stasis:
                    extra += " Smoke in the LV."
            extra += septal_defect_words(frame)
            extra += right_heart_echo(frame)
            if h.pericardial_pressure > 5:
                extra += " Pericardial collection with clot compressing the atria" + (", chambers collapsing in diastole." if h.pericardial_pressure > 10 else ".")
            if frame.heartmate3 is not None:
                hm = frame.heartmate3
                sept = septal_position(h)
                extra += f" LVAD inflow cannula at the apex, septum {sept}, LVEDD about {lvedd_cm(h.lvedv):.1f} cm."
                if hm.ramp is not None and hm.ramp.state == "running":
                    extra += f" Ramp step {hm.ramp.step} of {hm.ramp.steps} at {hm.ramp.target_rpm:.0f} RPM."
            text = f"Echo: {av}, LV {size} and {function}.{extra}"
            # The official read is posted for the team; no teammate reads it aloud.
            return await self._say("result", ToolResult("report", ECHO_REPORT, text.strip()))
        if type == "renal_check":
            return await self._say("result", ToolResult("info", owner, renal_summary(frame)))
        # circuit_check
        support = support_summary(frame)
        if frame.crrt is not None:
            support = (support + " " if support else "") + crrt_summary(frame)
        e = frame.ecmo
        if e is None and support:
            return await self._say("result", ToolResult("info", owner, support))
        if e is not None:
            text = circuit_check_line(frame, self.memory)
            if e.oxygenator_count >= 2:
                text += f" Two oxygenators in parallel, about {e.flow_per_oxygenator_lpm:.1f} litres through each."
            elif e.flow_lpm > e.rated_flow_lpm:
                text += f" We're above this oxygenator's rated flow of {e.rated_flow_lpm:.0f} litres."
            if e.surgical_vent is not None:
                text += " " + surgical_vent_summary(e.surgical_vent, e.flow_lpm)
            if support:
                text += " " + support
            return await self._say("result", ToolResult("info", owner, text))
        if frame.impella is not None:
            i = frame.impella
            return await self._say(
                "result",
                ToolResult(
                    "info",
                    owner,
                    f"No ECMO. Microaxial pump P{i.p_level} {status_flow_phrase(i)} L/min, purge {i.purge_flow_ml_hr:.0f} mL/hr at {i.purge_pressure_mmhg:.0f} mmHg.",
                ),
            )
        if frame.heartmate3 is not None:
            m = frame.heartmate3
            text = (
                # The teammate reads the console, which displays the flow it computes from power and speed.
                f"LVAD: {m.speed_set_rpm:.0f} RPM, flow {(m.estimated_flow_lpm if m.estimated_flow_lpm is not None else m.flow_lpm):.1f} L/min, "
                f"PI {m.pulsatility_index:.1f}, power {m.power_w:.1f} watts, "
                f"{m.suction_events} suction events, driveline {'connected' if m.driveline_connected else 'DISCONNECTED'}, on {m.power_source}"
                + (f" at {m.battery_pct:.0f}%" if m.power_source == "batteries" else "") + "."
            )
            if m.ramp is not None and m.ramp.interpretation:
                text += f" Ramp result: {m.ramp.interpretation}"
            return await self._say("result", ToolResult("info", owner, text))
        if frame.iabp is not None:
            b = frame.iabp
            aug = "n/a" if b.diastolic_augmentation is None else f"{b.diastolic_augmentation:.0f}"
            end_dia = " / ".join(
                "n/a" if x is None else f"{x:.0f}" for x in (b.assisted_aortic_end_diastolic, b.unassisted_aortic_end_diastolic)
            )
            text = (
                f"IABP: {'pumping' if b.pumping else 'standby'} 1:{b.ratio}, {b.trigger.upper() if b.trigger == 'ecg' else 'pressure'} trigger, "
                f"augmentation {aug}, assisted / unassisted end-diastole {end_dia}, helium {b.helium_volume_ml:.0f} of {b.nominal_volume_ml:.0f} mL"
                + (", GAS LOSS" if b.gas_loss else "") + (", TRIGGER LOST" if b.trigger_lost else "")
                + (", blood in the shuttle-gas line" if b.blood_in_gas_line else "")
                + (f", insertion depth {b.depth_change_cm:+.0f} cm against the recorded depth" if abs(b.depth_change_cm) >= 1 else "")
                + (", left radial pulse diminished" if b.left_radial_pulse == "diminished" else "") + "."
            )
            return await self._say("result", ToolResult("info", owner, text))
        return await self._say("result", ToolResult("info", owner, "There is no extracorporeal circuit on this patient."))

    async def order_lab_panel(self, panel: LabPanelName, stat: bool = False) -> ToolResult:
        """RN (Perfusion for circuit gases): send a lab panel; point-of-care results are read back at once."""
        owner = covering(TOOL_OWNER.get(f"order_lab_panel:{panel}", TOOL_OWNER["order_lab_panel"]), self.port.ai_covers)
        if not self.port.ai_covers(owner):
            return await self._say("clarify", ToolResult("not_ai", owner, "That role is staffed by a team member; please ask them."))
        try:
            cmd = OrderLabPanel(panel=panel, stat=stat)
        except ValidationError as exc:
            return await self._say("clarify", self._invalid(owner, exc))
        try:
            report = await self.port.submit(cmd, owner, self.channel)
        except ValueError as exc:
            return await self._say("clarify", ToolResult("refused", owner, f"Unable: {exc}"))
        if not isinstance(report, LabReportOut):
            return await self._say("result", ToolResult("info", owner, f"{PANEL_LABEL[panel]} sent."))
        if report.status == "pending":
            mins = max(1, round(TURNAROUND_S.get(panel, 60) / 60))
            text = f"{report.label} sent to the lab, results in about {mins} minute{'s' if mins > 1 else ''}."
            return await self._say("result", ToolResult("info", owner, text, commands=[cmd.model_dump(mode='json')]))
        text = lab_summary(report)
        frame = self.port.frame()
        if owner is AI_RT and panel in GAS_PANELS and frame is not None:
            text += vent_context(frame)
        return await self._say("result", ToolResult("info", owner, text, commands=[cmd.model_dump(mode='json')]))

    async def transfuse_blood_product(self, product: BloodProduct, units: int = 1, confirmed: bool = False) -> ToolResult:
        """RN: hang blood products (checked against the order; pRBC with a normal Hb needs confirmation)."""
        owner = TOOL_OWNER["transfuse_blood_product"]
        args = {"product": product, "units": units}
        try:
            cmd = TransfuseBloodProduct(product=product, units=units)
        except ValidationError as exc:
            return await self._say("clarify", self._invalid(owner, exc))
        name = {"prbc": "packed red cells", "platelets": "platelets", "ffp": "FFP", "cryo": "cryo"}[product]
        unit = "pooled dose" if product == "cryo" else "unit"
        readback = f"{units} {unit}{'s' if units > 1 else ''} of {name}, checked and hanging now."
        return await self._run("transfuse_blood_product", args, [cmd], readback, confirmed, owner)

    async def inspect_ecmo_circuit(self) -> ToolResult:
        """Perfusion: cannula sizes, tip positions, circuit pressures and saturations, limb NIRS, mixing zone."""
        owner = TOOL_OWNER["inspect_ecmo_circuit"]
        if not self.port.ai_covers(owner):
            return await self._say("clarify", ToolResult("not_ai", owner, "Perfusion is staffed by a team member; please ask them."))
        frame = self.port.frame()
        if frame is None or frame.ecmo is None or frame.ecmo.circuit is None:
            return await self._say("result", ToolResult("info", owner, "There is no ECMO circuit on this patient."))
        return await self._say("result", ToolResult("info", owner, circuit_summary(frame)))

    async def adjust_cannula_position(
        self, cannula: Literal["venous", "return", "dpc"], action: Literal["advance_2cm", "pullback_2cm", "flush_dpc"], confirmed: bool = False
    ) -> ToolResult:
        """Perfusion (with the physician under imaging): move a cannula 2 cm or flush the DPC."""
        owner = TOOL_OWNER["adjust_cannula_position"]
        args = {"cannula": cannula, "action": action}
        try:
            cmd = AdjustCannula(cannula=cannula, action=action)
        except ValidationError as exc:
            return await self._say("clarify", self._invalid(owner, exc))
        if action == "flush_dpc":
            readback = "Flushing the distal perfusion cannula."
        else:
            which = "drainage" if cannula == "venous" else "return"
            readback = f"{'Advancing' if action == 'advance_2cm' else 'Pulling back'} the {which} cannula 2 centimetres under echo."
        return await self._run("adjust_cannula_position", args, [cmd], readback, confirmed, owner)

    async def change_cannula(
        self,
        action: Literal["exchange", "add", "remove", "cancel"],
        cannula: Literal["drainage", "return", "second_drainage", "dual_lumen", "dpc"] = "drainage",
        site: str | None = None,
        size_fr: float | None = None,
        confirmed: bool = False,
    ) -> ToolResult:
        """Perfusion with the physician: exchange a drainage / return / dual-lumen cannula (size and/or site), add or
        remove a second drainage cannula or the DPC, or stop a procedure before its switch-over."""
        owner = TOOL_OWNER["change_cannula"]
        args = {"action": action, "cannula": cannula, "site": site, "size_fr": size_fr}
        try:
            cmd = ChangeCannula(action=action, cannula=cannula, site=site, size_fr=size_fr)  # type: ignore[arg-type]
        except ValidationError as exc:
            return await self._say("clarify", self._invalid(owner, exc))
        said = describe_cannula_change(cmd).removesuffix(" ordered")
        if action == "cancel":
            readback = "Stopping the cannula procedure before the switch-over."
        elif cannula == "dpc" or action == "remove":
            readback = said + "."
        else:
            readback = f"{said}. The lines get clamped for the switch-over; I'll call it when we clamp and when flow is back."
        return await self._run("change_cannula", args, [cmd], readback, confirmed, owner)

    async def ecmo_circuit_procedure(
        self, action: Literal["exchange_oxygenator", "deair_circuit", "add_parallel_oxygenator", "remove_parallel_oxygenator"], confirmed: bool = False
    ) -> ToolResult:
        """Perfusion: emergency oxygenator exchange, de-air, or a second oxygenator in parallel."""
        owner = TOOL_OWNER["ecmo_circuit_procedure"]
        args = {"action": action}
        cmd = EcmoCircuitAction(action=action)
        readback = {
            "exchange_oxygenator": "Clamping and changing out the oxygenator, about 45 seconds off pump.",
            "deair_circuit": "Clamped, de-airing the circuit and restarting the pump.",
            "add_parallel_oxygenator": "Splicing a second oxygenator in parallel, about 30 seconds off pump. Each one will carry half the flow.",
            "remove_parallel_oxygenator": "Clamping out the parallel oxygenator; all the flow goes through one membrane again.",
        }[action]
        return await self._run("ecmo_circuit_procedure", args, [cmd], readback, confirmed, owner)

    async def manage_lv_vent(
        self,
        open_pct: float | None = None,
        action: Literal["flush", "revise"] | None = None,
        insert_site: Literal["lv_apex", "rspv_lv", "la", "pa"] | None = None,
        confirmed: bool = False,
    ) -> ToolResult:
        """Perfusion: the surgical LV vent joined to the VA-ECMO venous line. Titrate the vent clamp (% open), flush the
        vent line, ask the surgeon to revise an occluded line, or (insert_site) call the surgeon to place a vent."""
        owner = TOOL_OWNER["manage_lv_vent"]
        args = {"open_pct": open_pct, "action": action, "insert_site": insert_site}
        frame = self.port.frame()
        e = frame.ecmo if frame else None
        if e is None or e.mode != "VA":
            return await self._say("clarify", ToolResult("refused", owner, "A surgical vent drains into a VA-ECMO venous line, and there is no VA circuit."))
        v = e.surgical_vent
        where = {"lv_apex": "LV apex", "rspv_lv": "right superior pulmonary vein to the LV", "la": "left atrium", "pa": "pulmonary artery"}
        if insert_site is not None:
            if v is not None:
                return await self._say("clarify", ToolResult("refused", owner, "There is already a vent in; do you want it opened up, flushed or revised?"))
            try:
                cmd: Command = InsertLVVent(site=insert_site, open_pct=open_pct if open_pct is not None else 50)
            except ValidationError as exc:
                return await self._say("clarify", self._invalid(owner, exc))
            how = "through the open chest, about 30 seconds" if e.return_site == "central" else "about a minute and a half, they need to open"
            readback = f"Calling the surgeon for a {where[insert_site]} vent into the venous line, {how}."
            return await self._run("manage_lv_vent", args, [cmd], readback, confirmed, owner)
        if v is None:
            return await self._say("clarify", ToolResult("refused", owner, "There is no surgical vent on this circuit. Do you want the surgeon to place one, and where?"))
        if open_pct is None and action is None:
            return await self._say("clarify", ToolResult("needs_confirmation", owner, surgical_vent_summary(v, e.flow_lpm) + " What change on the vent?"))
        cmds: list[Command] = []
        parts: list[str] = []
        try:
            if action is not None:
                cmds.append(SetLVVent(action=action))
                parts.append("flushing the vent line" if action == "flush" else "asking the surgeon to revise the vent line, vent clamped about a minute")
            if open_pct is not None:
                cmds.append(SetLVVent(open_pct=open_pct))
                parts.append("clamping the vent" if open_pct <= 0 else f"vent clamp from {v.open_pct}% to {open_pct:.0f}% open")
        except ValidationError as exc:
            return await self._say("clarify", self._invalid(owner, exc))
        readback = _cap(", then ".join(parts)) + "."
        return await self._run("manage_lv_vent", args, cmds, readback, confirmed, owner)

    async def adjust_crrt(
        self,
        start: bool = False,
        access: Literal["catheter", "ecmo"] | None = None,
        modality: Literal["CVVH", "CVVHD", "CVVHDF", "SCUF"] | None = None,
        blood_flow_ml_min: float | None = None,
        dialysate_ml_h: float | None = None,
        replacement_ml_h: float | None = None,
        replacement_site: Literal["pre", "post"] | None = None,
        net_uf_ml_h: float | None = None,
        anticoagulation: Literal["none", "systemic_heparin", "regional_citrate"] | None = None,
        action: Literal["pause", "resume", "change_filter", "clear_air", "reverse_lines", "reposition_catheter", "stop_return_blood", "stop_no_return"] | None = None,
        confirmed: bool = False,
    ) -> ToolResult:
        """RN: start CRRT, change the prescription, or a circuit action. Only the fields given change."""
        owner = TOOL_OWNER["adjust_crrt"]
        frame = self.port.frame()
        c = frame.crrt if frame else None
        settings = {k: v for k, v in dict(modality=modality, blood_flow_ml_min=blood_flow_ml_min, dialysate_ml_h=dialysate_ml_h,
                                           replacement_ml_h=replacement_ml_h, replacement_site=replacement_site, net_uf_ml_h=net_uf_ml_h,
                                           anticoagulation=anticoagulation).items() if v is not None}
        args: dict[str, Any] = {**settings, **({"start": True} if start else {}), **({"access": access} if access else {}),
                                **({"action": action} if action else {})}
        cmds: list[Command] = []
        try:
            if start:
                if c is not None:
                    return await self._say("clarify", ToolResult("refused", owner, "CRRT is already running."))
                acc = access or ("ecmo" if frame is not None and frame.ecmo is not None else "catheter")
                cmds.append(StartCRRT(access=acc, **settings))
                p = cmds[0]
                assert isinstance(p, StartCRRT)
                via = "in line with the ECMO circuit" if acc == "ecmo" else "through the dialysis catheter"
                readback = (f"Starting {p.modality} {via}: blood flow {p.blood_flow_ml_min:g}, dialysate {p.dialysate_ml_h:g}, "
                            f"replacement {p.replacement_ml_h:g} {p.replacement_site}-filter, net UF {p.net_uf_ml_h:g} mL/h, "
                            f"{p.anticoagulation.replace('_', ' ')}. Priming, about 30 seconds.")
            else:
                if c is None:
                    return await self._say("clarify", ToolResult("needs_confirmation", owner, "CRRT is not running; do you want me to start it?"))
                parts = []
                if settings:
                    cmds.append(SetCRRT(**settings))
                    names = {"blood_flow_ml_min": ("blood flow", c.blood_flow_set_ml_min, "mL/min"), "dialysate_ml_h": ("dialysate", c.dialysate_ml_h, "mL/h"),
                             "replacement_ml_h": ("replacement", c.replacement_ml_h, "mL/h"), "net_uf_ml_h": ("net UF", c.net_uf_ml_h, "mL/h")}
                    for k, v in settings.items():
                        if k in names:
                            n, cur, unit = names[k]
                            parts.append(f"{n} from {cur} to {v:g} {unit}")
                        else:
                            parts.append(f"{k.replace('_', ' ')} {str(v).replace('_', ' ')}")
                if action:
                    cmds.append(CRRTAction(action=action))
                    parts.append({"pause": "pausing the CRRT", "resume": "resuming the CRRT", "change_filter": "returning the blood and changing the filter set, about a minute",
                                  "clear_air": "clearing the air from the return line", "reverse_lines": "reversing the catheter lines",
                                  "reposition_catheter": "repositioning the dialysis catheter", "stop_return_blood": "returning the blood and stopping CRRT",
                                  "stop_no_return": "stopping CRRT without returning the circuit blood"}[action])
                if not cmds:
                    return await self._say("clarify", ToolResult("needs_confirmation", owner,
                                                                 f"CRRT {c.modality} at blood flow {c.blood_flow_set_ml_min}, net UF {c.net_uf_ml_h} mL/h; what change?"))
                readback = "CRRT: " + ", ".join(parts) + "."
        except ValidationError as exc:
            return await self._say("clarify", self._invalid(owner, exc))
        return await self._run("adjust_crrt", args, cmds, _cap(readback), confirmed, owner)

    async def adjust_pacemaker(
        self,
        connect: Literal["epicardial", "transvenous"] | None = None,
        mode: Literal["AAI", "VVI", "DDD", "AOO", "VOO", "DOO"] | None = None,
        rate: float | None = None,
        a_output_ma: float | None = None,
        v_output_ma: float | None = None,
        a_sensitivity_mv: float | None = None,
        v_sensitivity_mv: float | None = None,
        av_delay_ms: float | None = None,
        pacing_on: bool | None = None,
        action: Literal["emergency_pacing", "change_battery", "reconnect_cables", "reposition_lead"] | None = None,
        confirmed: bool = False,
    ) -> ToolResult:
        """RN: temporary pacemaker. Connect the box (epicardial wires, or set up a transvenous wire), program it, or an action."""
        owner = TOOL_OWNER["adjust_pacemaker"]
        frame = self.port.frame()
        pm = frame.pacemaker if frame else None
        settings = {k: v for k, v in dict(mode=mode, rate=rate, a_output_ma=a_output_ma, v_output_ma=v_output_ma, a_sensitivity_mv=a_sensitivity_mv,
                                           v_sensitivity_mv=v_sensitivity_mv, av_delay_ms=av_delay_ms, pacing_on=pacing_on).items() if v is not None}
        args: dict[str, Any] = {**settings, **({"connect": connect} if connect else {}), **({"action": action} if action else {})}
        cmds: list[Command] = []
        try:
            if connect:
                if pm is not None:
                    return await self._say("clarify", ToolResult("refused", owner, f"A pacemaker is already connected, {pm.mode} at {pm.rate}."))
                extra = {k: settings[k] for k in ("mode", "rate", "a_output_ma", "v_output_ma", "pacing_on") if k in settings}
                cmd = ConnectPacemaker(lead_type=connect, **extra)
                cmds.append(cmd)
                m = cmd.mode or ("DDD" if connect == "epicardial" else "VVI")
                readback = (f"Connecting the pacing box to the epicardial wires: {m} at {cmd.rate:g}, outputs {cmd.a_output_ma:g} and {cmd.v_output_ma:g} mA."
                            if connect == "epicardial" else
                            f"Setting up for a transvenous wire, VVI at {cmd.rate:g}, output {cmd.v_output_ma:g} mA; about 90 seconds to float it and confirm capture.")
                rest = {k: v for k, v in settings.items() if k not in extra}
                if rest:
                    cmds.append(SetPacemaker(**rest))
            else:
                if pm is None:
                    return await self._say("clarify", ToolResult("needs_confirmation", owner, "No pacemaker is connected; epicardial wires or a transvenous wire?"))
                parts = []
                if settings:
                    cmds.append(SetPacemaker(**settings))
                    names = {"rate": ("rate", pm.rate, "per minute"), "a_output_ma": ("atrial output", pm.a_output_ma, "mA"),
                             "v_output_ma": ("ventricular output", pm.v_output_ma, "mA"), "a_sensitivity_mv": ("atrial sensitivity", pm.a_sensitivity_mv, "mV"),
                             "v_sensitivity_mv": ("ventricular sensitivity", pm.v_sensitivity_mv, "mV"), "av_delay_ms": ("AV delay", pm.av_delay_ms, "ms")}
                    for k, v in settings.items():
                        if k in names:
                            n, cur, unit = names[k]
                            parts.append(f"{n} from {cur:g} to {v:g} {unit}")
                        elif k == "mode":
                            parts.append(f"mode {pm.mode} to {v}")
                        else:
                            parts.append("pacing on" if v else "pacing paused")
                if action:
                    cmds.append(PacemakerAction(action=action))
                    parts.append({"emergency_pacing": "EMERGENCY pacing, asynchronous at 80, maximum output", "change_battery": "changing the battery",
                                  "reconnect_cables": "checking and reconnecting the pacing cables", "reposition_lead": "re-advancing the transvenous wire"}[action])
                if not cmds:
                    return await self._say("clarify", ToolResult("needs_confirmation", owner, f"Pacing {pm.mode} at {pm.rate}, V output {pm.v_output_ma:g} mA; what change?"))
                readback = "Pacer: " + ", ".join(parts) + "."
        except ValidationError as exc:
            return await self._say("clarify", self._invalid(owner, exc))
        return await self._run("adjust_pacemaker", args, cmds, _cap(readback), confirmed, owner)

    async def pacemaker_check(self, test: Literal["status", "threshold_test", "sensing_test"] = "status",
                              chamber: Literal["A", "V"] = "V") -> ToolResult:
        """RN: read the pacing box, or do a capture-threshold / sensing test on one chamber."""
        owner = TOOL_OWNER["pacemaker_check"]
        if not self.port.ai_covers(owner):
            return await self._say("clarify", ToolResult("not_ai", owner, "That role is staffed by a team member; please ask them."))
        frame = self.port.frame()
        if frame is None or frame.pacemaker is None:
            return await self._say("result", ToolResult("info", owner, "No temporary pacemaker is connected."))
        if test == "status":
            return await self._say("result", ToolResult("info", owner, pacemaker_summary(frame)))
        try:
            res = await self.port.submit(PacemakerAction(action=test, chamber=chamber), owner, self.channel)
        except ValueError as exc:
            return await self._say("clarify", ToolResult("refused", owner, f"Unable: {exc}"))
        text = res.last_test if isinstance(res, PacemakerStatus) and res.last_test else "Test done, see the pacing box."
        return await self._say("result", ToolResult("info", owner, text))

    async def administer_diuretic(self, drug: Literal["furosemide", "bumetanide"] = "furosemide", dose_mg: float = 40.0,
                                  confirmed: bool = False) -> ToolResult:
        """RN: IV loop diuretic bolus."""
        owner = TOOL_OWNER["administer_diuretic"]
        try:
            cmd = AdministerDiuretic(drug=drug, dose_mg=dose_mg)
        except ValidationError as exc:
            return await self._say("clarify", self._invalid(owner, exc))
        return await self._run("administer_diuretic", {"drug": drug, "dose_mg": dose_mg}, [cmd], f"{drug.capitalize()} {dose_mg:g} mg IV going in now.", confirmed, owner)

    async def administer_drug_dose(self, drug: DoseDrugName, dose: float | None = None, confirmed: bool = False) -> ToolResult:
        """RN: a drug given as a dose over minutes (methylene blue mg/kg, hydroxocobalamin g)."""
        owner = TOOL_OWNER["administer_drug_dose"]
        try:
            cmd = AdministerDrugDose(drug=drug, dose=dose)
        except ValidationError as exc:
            return await self._say("clarify", self._invalid(owner, exc))
        given = dose if dose is not None else DOSE_DEFAULT[DoseDrug(drug)]
        unit = DOSE_UNITS[DoseDrug(drug)]
        over = "over about 30 minutes" if drug == "methylene_blue" else "over about 15 minutes"
        readback = f"{DOSE_DRUG_LABEL[drug]} {given:g} {unit}, running in {over}."
        return await self._run("administer_drug_dose", {"drug": drug, "dose": given}, [cmd], readback, confirmed, owner)

    async def adjust_ventilator(
        self,
        mode: Literal["VC", "PC"] | None = None,
        fio2: float | None = None,
        peep: float | None = None,
        tidal_volume_ml: float | None = None,
        rate: float | None = None,
        inspiratory_pressure: float | None = None,
        ti_s: float | None = None,
        ett_id_mm: float | None = None,
        atc_percent: float | None = None,
        intubate: bool | None = None,
        confirmed: bool = False,
    ) -> ToolResult:
        """RN / RT: ventilator settings (intubate=true starts ventilation, false extubates). FiO2 as a fraction (0.21-1.0)."""
        owner = TOOL_OWNER["adjust_ventilator"]
        if fio2 is not None and fio2 > 1.0:
            fio2 = fio2 / 100.0  # "FiO2 60" means 60%
        args = {k: v for k, v in dict(mode=mode, fio2=fio2, peep=peep, tidal_volume_ml=tidal_volume_ml, rate=rate,
                                       inspiratory_pressure=inspiratory_pressure, ti_s=ti_s, ett_id_mm=ett_id_mm, atc_percent=atc_percent,
                                       intubate=intubate).items() if v is not None}
        frame = self.port.frame()
        v = frame.ventilator if frame else None
        if not args:
            now = "" if v is None else f" Now {v.mode} {v.set_tidal_volume_ml if v.mode == 'VC' else f'{v.inspiratory_pressure:g} over PEEP'}, rate {v.set_rate}, PEEP {v.peep:g}, FiO2 {round(v.fio2 * 100)}%."
            return await self._say("clarify", ToolResult("needs_confirmation", owner, "Which ventilator setting, and to what?" + now))
        try:
            cmd = SetVentilator(**args)
        except ValidationError as exc:
            return await self._say("clarify", self._invalid(owner, exc))
        return await self._run("adjust_ventilator", args, [cmd], "Ventilator: " + describe_vent_change(cmd, v) + ".", confirmed, owner)

    async def airway_procedure(
        self, action: Literal["suction_ett", "reconnect_circuit", "inline_bronchodilator"], confirmed: bool = False
    ) -> ToolResult:
        """RT: pass an inline suction catheter down the tube, reconnect the circuit, or give an inline bronchodilator."""
        owner = TOOL_OWNER["airway_procedure"]
        args = {"action": action}
        cmd = {
            "suction_ett": SetVentilator(suction_ett=True),
            "reconnect_circuit": SetVentilator(reconnect=True),
            "inline_bronchodilator": SetVentilator(bronchodilator=True),
        }[action]
        readback = {
            "suction_ett": "Passing the inline suction catheter down the tube now.",
            "reconnect_circuit": "Reconnecting the circuit at the tube and checking the connections.",
            "inline_bronchodilator": "Inline bronchodilator going in through the circuit; I'll watch peak pressure and resistance.",
        }[action]
        return await self._run("airway_procedure", args, [cmd], readback, confirmed, owner)

    async def ventilator_check(self) -> ToolResult:
        """RT: read out the ventilator settings and mechanics."""
        owner = TOOL_OWNER["ventilator_check"]
        frame = self.port.frame()
        if frame is None or frame.ventilator is None:
            return await self._say("result", ToolResult("info", owner, "No ventilator reading yet."))
        return await self._say("result", ToolResult("info", owner, ventilator_summary(frame, self.memory)))

    async def call(self, tool: str, args: dict[str, Any]) -> ToolResult:
        fn = getattr(self, tool, None)
        if tool not in TOOL_SPECS or fn is None:
            raise ValueError(f"Unknown tool {tool}")
        return await fn(**args)


def describe_vent_change(cmd: SetVentilator, v: Any) -> str:
    parts = []
    def frm(cur: Any, unit: str = "") -> str:
        return "" if cur is None else f" from {cur:g}{unit}"
    if cmd.intubate is True:
        parts.append("patient intubated, on the ventilator")
    elif cmd.intubate is False:
        parts.append("patient extubated")
    if cmd.mode is not None:
        parts.append("pressure control" if cmd.mode == "PC" else "volume control")
    if cmd.tidal_volume_ml is not None:
        parts.append(f"tidal volume{frm(v.set_tidal_volume_ml if v else None)} to {cmd.tidal_volume_ml:g} mL")
    if cmd.inspiratory_pressure is not None:
        parts.append(f"inspiratory pressure{frm(v.inspiratory_pressure if v else None)} to {cmd.inspiratory_pressure:g} over PEEP")
    if cmd.rate is not None:
        parts.append(f"rate{frm(v.set_rate if v else None)} to {cmd.rate:g}")
    if cmd.peep is not None:
        parts.append(f"PEEP{frm(v.peep if v else None)} to {cmd.peep:g}")
    if cmd.fio2 is not None:
        parts.append(f"FiO2{'' if v is None else f' from {round(v.fio2 * 100)}%'} to {round(cmd.fio2 * 100)}%")
    if cmd.ti_s is not None:
        parts.append(f"inspiratory time {cmd.ti_s:g} s")
    if cmd.ett_id_mm is not None:
        parts.append(f"tube size set to {cmd.ett_id_mm:g}")
    if cmd.atc_percent is not None:
        parts.append(f"tube compensation {cmd.atc_percent:g}%")
    if cmd.reconnect:
        parts.append("circuit reconnected")
    if cmd.suction_ett:
        parts.append("tube suctioned")
    if cmd.bronchodilator:
        parts.append("inline bronchodilator given")
    return ", ".join(parts) or "no change"


def vent_context(frame: TelemetryFrame) -> str:
    """RT adds what the gas was drawn on (settings and minute ventilation), so the team reads it against the vent."""
    v = frame.ventilator
    if v is None:
        return ""
    if not v.intubated:
        return f" Drawn on supplemental oxygen, FiO2 about {round(v.fio2 * 100)}%."
    if v.disconnected:
        return " Drawn while the circuit was disconnected."
    setting = f"volume control {v.set_tidal_volume_ml}" if v.mode == "VC" else f"pressure control {v.inspiratory_pressure:g} over PEEP"
    mv = "" if v.minute_ventilation_lpm is None else f", minute ventilation {v.minute_ventilation_lpm:.1f} litres"
    return f" That's on {setting}, rate {v.set_rate}, PEEP {v.peep:g}, FiO2 {round(v.fio2 * 100)}%{mv}."


def circuit_check_line(frame: TelemetryFrame, memory: dict[str, dict[str, Any]] | None = None) -> str:
    """Perfusionist's circuit check, said like a person: the three core numbers, then only what's out of the
    usual range (described, not interpreted), else that the rest is unremarkable. Starts with "Circuit's"."""
    e, o = frame.ecmo, frame.oxygenation
    assert e is not None
    from .recall import diff, remember, since

    cur = {"rpm": e.rpm, "flow": round(e.flow_lpm, 1), "pven": e.p_ven, "dp": e.transmembrane_pressure,
           "pre": round(100 * (o.pre_oxygenator_saturation or 0)), "post": round(100 * (o.post_oxygenator_saturation or 0))}
    d = diff(memory.get("circuit") if memory else None, cur,
             (("flow", "Flow", 0.2), ("rpm", "RPM", 100), ("pven", "Venous pressure", 15), ("dp", "Delta-P", 8),
              ("pre", "Pre-oxygenator sat", 4), ("post", "Post-oxygenator sat", 3)), frame.sim_time_s)
    remember(memory, "circuit", cur, frame.sim_time_s)
    if d is not None:
        changes, when = d
        if not changes:
            return f"Circuit's the same as {when}, {e.rpm:.0f} RPM for {e.flow_lpm:.1f} litres."
        return f"Circuit's changed {since(when)}: {'; '.join(c[:1].lower() + c[1:] if not c.startswith(('RPM', 'Delta')) else c for c in changes)}."
    text = f"Circuit's running {e.rpm:.0f} RPM for {e.flow_lpm:.1f} litres, venous pressure {e.p_ven:.0f}."
    pre, post = o.pre_oxygenator_saturation, o.post_oxygenator_saturation
    notes = []
    if e.transmembrane_pressure > 40:
        notes.append(f"delta-P is up at {e.transmembrane_pressure:.0f}")
    if pre is not None and (pre > 0.80 or pre < 0.60):
        notes.append(f"sats going in are {_pct(pre)}")
    if post is not None and post < 0.95:
        notes.append(f"only {_pct(post)} coming out of the oxygenator")
    if notes:
        text += " " + _cap(notes[0]) + (", " + ", ".join(notes[1:-1]) if len(notes) > 2 else "") + (f" and {notes[-1]}" if len(notes) > 1 else "") + "."
    else:
        text += f" Delta-P {e.transmembrane_pressure:.0f}, gases across the oxygenator look normal."
    return text


def ventilator_summary(frame: TelemetryFrame, memory: dict[str, dict[str, Any]] | None = None) -> str:
    """RN / RT spoken ventilator readout (starts with "Vent's" for the debrief): settings, peak and plateau,
    then only the mechanics that are out of the usual range, the way an RT reports at the bedside."""
    v = frame.ventilator
    assert v is not None
    if not v.intubated:
        return f"Vent's not on, not intubated. Breathing on their own with about {round(v.fio2 * 100)}% oxygen."
    if v.disconnected:
        return "Vent's disconnected from the tube, no exhaled volume."
    setting = f"volume control {v.set_tidal_volume_ml}" if v.mode == "VC" else f"pressure control {v.inspiratory_pressure:g} over PEEP"
    f = lambda x, d=0: "n/a" if x is None else f"{x:.{d}f}"  # noqa: E731
    from .recall import diff, remember, since

    cur = {"setting": setting, "peep": v.peep, "fio2": round(v.fio2 * 100), "peak": v.peak_pressure, "plat": v.plateau_pressure,
           "vte": v.exhaled_tidal_volume_ml}
    prev = memory.get("vent") if memory else None
    d = diff(prev, cur, (("peak", "Peak", 3), ("plat", "Plateau", 2), ("vte", "Exhaled volume", 40), ("peep", "PEEP", 1),
                         ("fio2", "FiO2", 5)), frame.sim_time_s) if prev is None or prev.get("setting") == setting else None
    remember(memory, "vent", cur, frame.sim_time_s)
    if d is not None:
        changes, when = d
        if not changes:
            return f"Vent's the same as {when}, peaks {f(v.peak_pressure)}, plateau {f(v.plateau_pressure)}."
        return f"Vent's changed {since(when)}: {'; '.join(changes)}."
    text = f"Vent's on {setting}, PEEP {v.peep:g}, FiO2 {round(v.fio2 * 100)}%. Peaks {f(v.peak_pressure)}, plateau {f(v.plateau_pressure)}."
    notes = []
    if v.driving_pressure is not None and v.driving_pressure > 15:
        notes.append(f"driving pressure {f(v.driving_pressure)}")
    if v.exhaled_tidal_volume_ml is not None and v.mode == "VC" and v.exhaled_tidal_volume_ml < 0.85 * v.set_tidal_volume_ml:
        notes.append(f"only getting {f(v.exhaled_tidal_volume_ml)} back")
    elif v.mode == "PC" and v.exhaled_tidal_volume_ml is not None:
        notes.append(f"getting {f(v.exhaled_tidal_volume_ml)} back")
    if v.resistance is not None and v.resistance > 20:
        notes.append(f"resistance {f(v.resistance)}")
    if v.static_compliance is not None and v.static_compliance < 30:
        notes.append(f"compliance {f(v.static_compliance)}")
    if v.auto_peep is not None and v.auto_peep >= 2:
        notes.append(f"auto-PEEP {v.auto_peep:.0f}")
    if notes:
        text += " " + _cap(", ".join(notes)) + "."
    else:
        text += " Volumes are coming back fine."
    return text


def surgical_vent_summary(v: Any, pump_flow_lpm: float) -> str:
    """Perfusionist read-out of the surgical vent (no ground-truth clot burden)."""
    where = {"lv_apex": "LV apex", "rspv_lv": "RSPV-to-LV", "la": "LA", "pa": "PA"}[v.site]
    if v.inserting_s is not None:
        return f"{where} vent going in, about {v.inserting_s:.0f} seconds."
    if v.revision_s is not None:
        return f"{where} vent line being revised, clamped for about {v.revision_s:.0f} seconds."
    if v.open_pct <= 0:
        return f"{where} vent is clamped."
    text = f"{where} vent {v.flow_lpm:.1f} L/min of the {pump_flow_lpm:.1f}, clamp {v.open_pct}% open, vent line {v.line_pressure:.0f}."
    if v.suction:
        text += " Vent line is chattering."
    return text


def circuit_summary(frame: TelemetryFrame) -> str:
    """Perfusionist's spoken circuit and cannula readout (starts with 'Cannulae:' for the debrief)."""
    e = frame.ecmo
    assert e is not None and e.circuit is not None
    c, n = e.circuit.cannulae, e.circuit.nodes
    parts = [f"Cannulae: {c.drainage.size_fr:.0f} French {c.drainage.site.lower()} drainage, tip at {c.drainage.tip}"
             + (f" ({c.drainage.depth_offset_cm:+.0f} cm)" if c.drainage.depth_offset_cm else "")
             + f"; {c.ret.size_fr:.0f} French {c.ret.site.lower()} return, tip at {c.ret.tip}"
             + (f" ({c.ret.depth_offset_cm:+.0f} cm)" if c.ret.depth_offset_cm else "") + "."]
    if c.configuration == "VV_Dual_Lumen":
        parts = [f"Cannulae: {c.drainage.size_fr:.0f} French dual-lumen right internal jugular cannula, drainage tip at {c.drainage.tip}"
                 + (f" ({c.drainage.depth_offset_cm:+.0f} cm)" if c.drainage.depth_offset_cm else "") + "."]
    if c.drainage2 is not None:
        parts.append(f"Second drainage cannula {c.drainage2.size_fr:.0f} French {c.drainage2.site.lower()}, tip at {c.drainage2.tip}.")
    if c.procedure is not None:
        phase = "lines clamped, off pump" if c.procedure.phase == "off_pump" else "placing it, pump running"
        parts.append(f"{c.procedure.label}: {phase}, {c.procedure.remaining_s:.0f} s to go.")
    if c.tip_separation_cm is not None and c.configuration != "VV_Dual_Lumen":
        parts.append(f"Tips about {c.tip_separation_cm:.0f} cm apart.")
    if c.dpc is not None:
        parts.append(f"Distal perfusion cannula {c.dpc.size_fr:.0f} French, {'flowing' if c.dpc.patent else 'NOT flowing'}.")
    if c.limb_nirs is not None:
        parts.append(f"Cannulated leg NIRS {c.limb_nirs:.0f}%.")
    parts.append(f"Flow {n.pump_flow_lpm:.1f} at {n.pump_rpm:.0f} RPM, venous pressure {n.venous_p:.0f}"
                 + (" with line chatter" if n.chatter else "") + f", drainage cannula good for about {c.drainage_max_flow_lpm:.1f} litres.")
    parts.append(f"Delta-P {n.delta_p:.0f}" + (", fibrin on the membrane" if n.clot else "") + ".")
    if n.air:
        parts.append("AIR IN THE CIRCUIT, pump de-primed.")
    return " ".join(parts)


def renal_summary(frame: TelemetryFrame) -> str:
    """RN: urimeter and fluid balance readout (starts with 'Urine:' for the debrief). No lab values."""
    r = frame.renal
    if r is None:
        return "Urine: no reading yet."
    text = (f"Urine: {r.urine_ml_h} mL per hour, {r.urine_ml_kg_h:.1f} mL/kg/h. Balance since the start of the shift "
            f"{'+' if r.net_balance_ml >= 0 else ''}{r.net_balance_ml} mL: in {r.intake_ml}, out {r.output_ml}"
            + (f" including {r.crrt_uf_total_ml} mL off on CRRT" if r.crrt_uf_total_ml else "") + ".")
    if frame.crrt is not None:
        text += " " + crrt_summary(frame)
    return text


def crrt_summary(frame: TelemetryFrame) -> str:
    """Spoken CRRT console readout."""
    c = frame.crrt
    if c is None:
        return ""
    state = {"running": "running", "priming": f"priming, {c.state_remaining_s or 0:.0f} s", "paused": f"PAUSED ({c.pause_reason})",
             "clotted": "FILTER CLOTTED", "changing_filter": f"filter change, {c.state_remaining_s or 0:.0f} s"}.get(c.state, c.state)
    text = (f"CRRT {c.modality} {state}{' via the ECMO circuit' if c.access == 'ecmo' else ''}: blood flow {c.blood_flow_set_ml_min}, "
            f"dialysate {c.dialysate_ml_h}, replacement {c.replacement_ml_h} {c.replacement_site}, net UF {c.net_uf_ml_h} mL/h, "
            f"dose {c.dose_ml_kg_h:.0f} mL/kg/h. Access {c.p_access}, return {c.p_return}, pre-filter {c.p_prefilter}, TMP {c.tmp}.")
    if c.tmp > 200 or c.filter_drop > 150:
        text += " Filter pressures climbing."
    return text


def pacemaker_summary(frame: TelemetryFrame) -> str:
    """Spoken temporary pacemaker readout (settings and the rhythm on the monitor)."""
    pm = frame.pacemaker
    if pm is None:
        return ""
    if not pm.pacing_on:
        state = "PAUSED"
    elif pm.placement_remaining_s:
        state = f"wire still being floated, {pm.placement_remaining_s} s"
    else:
        state = "pacing"
    wires = "epicardial A and V wires" if pm.lead_type == "epicardial" and pm.atrial_wires else ("epicardial V wires" if pm.lead_type == "epicardial" else "transvenous wire")
    text = (f"Pacer on {wires}, {state}: {pm.mode} at {pm.rate}"
            + (f", A output {pm.a_output_ma:g} mA, A sensitivity {pm.a_sensitivity_mv:g} mV" if pm.atrial_wires else "")
            + f", V output {pm.v_output_ma:g} mA, V sensitivity {pm.v_sensitivity_mv:g} mV"
            + (f", AV delay {pm.av_delay_ms} ms" if pm.mode in ("DDD", "DOO") else "")
            + f", battery {pm.battery_pct}%.")
    v = frame.vitals
    if v is not None:
        text += f" Monitor heart rate {v.heart_rate}, {'paced' if v.paced else 'not paced'} beats, about {pm.v_paced_percent}% ventricular paced."
    return text


def lab_summary(r: LabReportOut) -> str:
    """One spoken sentence for a resulted lab report."""
    v = r.values or {}
    p = r.panel
    if p.startswith("abg"):
        return (f"{r.label}: pH {v['ph']:.2f}, CO2 {v['paco2']:.0f}, O2 {v['pao2']:.0f}, bicarb {v['hco3']:.0f}, "
                f"lactate {v['lactate']:.1f}, hemoglobin {v['hgb']:.1f}, potassium {v['k']:.1f}.")
    if p == "vbg":
        return f"PA gas: venous sat {round(v['so2'] * 100)}%, PvO2 {v['po2']:.0f}, pH {v['ph']:.2f}, lactate {v['lactate']:.1f}."
    if p == "ecmo_circuit_gas":
        return (f"Circuit gases: pre-oxygenator PO2 {v['pre_po2']:.0f}, sat {round(v['pre_so2'] * 100)}%; post PO2 {v['post_po2']:.0f}, "
                f"PCO2 {v['post_pco2']:.0f}; oxygen transfer about {v['o2_transfer_ml_min']:.0f} mL per minute, delta-P {v['delta_p']:.0f}.")
    if p == "oxygen_transport":
        return (f"DO2 index about {v['do2i']:.0f}, VO2 index {v['vo2i']:.0f}, extraction {v['o2er']:.0f}%, "
                f"total flow {v['q_total']:.1f} L/min, hemoglobin {v['hgb']:.1f}.")
    if p == "cardiac_output_study":
        return co_study_summary(v)
    if p == "cbc":
        return f"CBC: hemoglobin {v['hgb']:.1f}, hematocrit {v['hct']:.0f}, platelets {v['platelets']:.0f}."
    if p == "coags_act":
        return (f"Coags: ACT {v['act']:.0f}, aPTT {v['aptt']:.0f}, anti-Xa {v['anti_xa']:.2f}, INR {v['inr']:.1f}, "
                f"fibrinogen {v['fibrinogen']:.0f}.")
    if p == "hemolysis_bmp":
        return (f"Hemolysis labs: plasma-free hemoglobin {v['pfhb']:.0f}, LDH {v['ldh']:.0f}, bilirubin {v['bilirubin']:.1f}, "
                f"creatinine {v['creatinine']:.1f}, potassium {v['k']:.1f}, AST {v['ast']:.0f}, ALT {v['alt']:.0f}.")
    return f"{r.label} resulted."


def co_study_summary(v: dict) -> str:
    """Spoken read-back of a PA-catheter cardiac output study, with the MCS caveat when it applies."""
    runs = ", ".join(f"{x:.1f}" for x in v.get("td_runs", []))
    text = (f"Cardiac output study: thermodilution {runs}, average {v['td_co']:.1f} L/min, index {v['td_ci']:.1f}, "
            f"SVR {v['svr_td']:.0f}. Estimated Fick {v['fick_co']:.1f} L/min, index {v['fick_ci']:.1f}.")
    if v.get("on_support"):
        text += (f" On support: device flow {v['device_flow']:.1f} plus native about {v['native_echo_co']:.1f} gives total systemic "
                 f"flow {v['support_total_co']:.1f} L/min, index {v['support_total_ci']:.1f}, SVR {v['svr_support']:.0f}.")
    text += f" PVR {v['pvr']:.0f}, PAPi {v['papi']:.1f}, cardiac power {v['cpo']:.2f} watts."
    if v.get("td_reliability") == "unreliable":
        text += " Caution: thermodilution is not valid here. " + (v.get("td_note") or "")
    elif v.get("td_reliability") == "caution":
        text += " Interpret thermodilution with caution. " + (v.get("td_note") or "")
    return text


def aortic_valve_words(h: Hemodynamics) -> str:
    """How often and how long the aortic valve opens, over the last beats (as on the picture)."""
    ratio = h.aortic_valve_opening_ratio
    if ratio < 0.07:
        return "aortic valve not opening"
    if ratio < 0.3:
        return "aortic valve opening only now and then, about every fourth or fifth beat"
    if ratio < 0.42:
        return "aortic valve opening on about every third beat"
    if ratio < 0.62:
        return "aortic valve opening on about every other beat"
    if ratio < 0.95:
        return "aortic valve opening on most beats but not all"
    return f"aortic valve opening on every beat, about {h.aortic_valve_open_ms:.0f} ms"


def lv_size_words(edv_ml: float) -> str:
    if edv_ml < 70:
        return "small and underfilled"
    if edv_ml < 100:
        return "small"
    if edv_ml <= 155:
        return "normal-sized"
    if edv_ml < 210:
        return "moderately dilated"
    return "markedly dilated"


def lv_device_flow(frame: TelemetryFrame) -> float:
    return sum(d.flow_lpm for d in (frame.impella, frame.heartmate3) if d is not None)


def septal_defect_words(frame: TelemetryFrame) -> str:
    """What colour Doppler shows across a ventricular septal defect: direction only."""
    h = frame.hemodynamics
    if h is None or h.vsd_severity <= 0:
        return ""
    lr, rl = h.vsd_left_to_right_lpm, h.vsd_right_to_left_lpm
    text = f" Septal defect about {2.15 * h.vsd_severity ** 0.5:.1f} cm"
    if lr + rl < 0.15:
        return text + ", little flow across it on color."
    if rl < 0.15 * lr:
        return text + ", color flow across it left to right."
    if lr < 0.15 * rl:
        return text + ", color flow across it right to left."
    return text + ", color flow across it in both directions."


def right_heart_echo(frame: TelemetryFrame) -> str:
    """Echo / fluoro sentence for the right-sided pumps and temporary VAD cannulae."""
    h = frame.hemodynamics
    out = ""
    if h is not None and (frame.impella_rp is not None or frame.rvad is not None):
        rv = "dilated RV" if h.cvp > h.pcwp + 3 else "RV not dilated"
        out += f" {rv}, CVP {h.cvp:.0f} with PCWP {h.pcwp:.0f}."
    rp = frame.impella_rp
    if rp is not None:
        if rp.position == "outlet_in_rv":
            out += " Right-sided microaxial pump outlet has fallen back below the pulmonic valve, into the RV outflow tract."
        elif rp.position == "inlet_against_wall":
            out += " Right-sided microaxial pump inflow sits against the RA wall."
        else:
            out += " Right-sided microaxial pump across the tricuspid and pulmonic valves, outlet in the main PA."
        if rp.suction:
            out += " RA small and collapsing around the RP inflow."
    r = frame.rvad
    if r is not None:
        out += " RVAD dual-lumen cannula: outflow tip " + ("in the main PA." if r.position == "correct" else "pulled back into the RV outflow tract.")
        if r.chatter:
            out += " RA collapsing on the inflow ports."
    lv = frame.temp_lvad
    if lv is not None and lv.percutaneous is not None:
        pos = lv.percutaneous.inflow_position
        if pos == "la":
            out += " Transseptal LA-FA cannula crosses the interatrial septum, tip in the left atrium" + (
                ", LA collapsing around it." if lv.chatter else ", LA decompressed.")
        elif pos == "partial_ra":
            out += " Transseptal cannula has slipped back: tip at the septum with side holes in the right atrium; colour Doppler shows right atrial blood entering the cannula, LA fuller."
        else:
            out += " Transseptal cannula tip is back in the RIGHT ATRIUM, nothing across the septum; the LA is distended, a residual septal puncture with left-to-right flow."
    elif lv is not None:
        site = {"la": "left atrial", "lv": "LV apical"}.get(lv.inflow_site, lv.inflow_site)
        out += f" Temporary LVAD {site} inflow cannula" + (" with the chamber collapsing around it." if lv.chatter else " unobstructed.")
    return out


def support_summary(frame: TelemetryFrame) -> str:
    """Spoken console readout of the right-sided microaxial pump and temporary VADs ('' if none)."""
    parts = []
    rp = frame.impella_rp
    if rp is not None:
        pos = {"correct": "position OK", "outlet_in_rv": "OUTLET IN THE RV", "inlet_against_wall": "inflow against the wall"}.get(rp.position, rp.position)
        parts.append(f"Right-sided microaxial pump P{rp.p_level} at {rp.flow_lpm:.1f} L/min, placement signal {rp.placement_signal_systolic:.0f}/{rp.placement_signal_diastolic:.0f}, "
                     f"{pos}, purge {rp.purge_flow_ml_hr:.0f} mL/hr at {rp.purge_pressure_mmhg:.0f} mmHg" + (", SUCTION" if rp.suction else "") + ".")
    for v in (frame.rvad, frame.temp_lvad):
        if v is None:
            continue
        name = "RVAD" if v.config == "RVAD" else ("LA-FA pump" if v.percutaneous is not None else "LVAD")
        state = "" if v.powered else (" ON HAND CRANK" if v.hand_crank else " STOPPED, NO POWER")
        parts.append(f"{name}{state}: {v.speed_rpm:.0f} RPM, {v.flow_lpm:.1f} L/min, inlet {v.inlet_pressure_mmhg:.0f}, outlet {v.outlet_pressure_mmhg:.0f} mmHg"
                     + (", line chatter" if v.chatter else "") + (", outflow in the RV" if v.position == "outlet_in_rv" else "") + ".")
        pc = v.percutaneous
        if pc is not None:
            sat = pc.inflow_saturation
            colour = "" if sat is None else (" Blood in the inflow line is DARK, like venous blood." if sat < 0.85 else " Inflow blood bright red.")
            leg = f" Cannulated leg NIRS {pc.limb_nirs:.0f}%" + (", distal perfusion catheter in" if pc.distal_perfusion else ", no distal perfusion catheter") + (
                ", leg cool and mottled." if pc.limb_nirs < 45 else ".")
            inf = f" Infusate {pc.infusate_rate_ml_h:g} mL/h at {pc.infusate_pressure_mmhg:.0f} mmHg, bag {pc.infusate_bag_ml:.0f} mL"
            if pc.infusate_rate_ml_h < 2:
                inf += ", NOT FLOWING"
            elif pc.infusate_pressure_mmhg > 1100:
                inf += ", pressure HIGH"
            parts.append(inf + "." + colour + leg + (" Repositioning under way." if pc.reposition_remaining_s else ""))
        if v.oxygenator:
            if v.oxygenator_exchange_remaining_s:
                parts.append(f"{name} oxygenator being changed, pump off {v.oxygenator_exchange_remaining_s:.0f} s.")
            else:
                sats = ""
                if v.pre_oxygenator_saturation is not None and v.post_oxygenator_saturation is not None:
                    sats = f", pre {round(v.pre_oxygenator_saturation * 100)}% post {round(v.post_oxygenator_saturation * 100)}%"
                parts.append(f"{name} oxygenator: sweep {v.sweep_lpm:g} L/min, FdO2 {round((v.fio2 or 0) * 100)}%, delta-P {v.transmembrane_pressure_mmhg or 0:.0f}{sats}"
                             + (", SWEEP OFF" if (v.sweep_lpm or 0) < 0.2 else "") + ".")
    r, lv, h = frame.rvad, frame.temp_lvad, frame.hemodynamics
    if r is not None and lv is not None and h is not None and r.flow_lpm >= lv.flow_lpm - 0.3 and h.pcwp > 20:
        parts.append(f"RVAD flow {r.flow_lpm:.1f} with LVAD flow {lv.flow_lpm:.1f}, PCWP {h.pcwp:.0f}.")
    return ("Temporary support: " + " ".join(parts)) if parts else ""


TOOL_SPECS: dict[str, dict[str, Any]] = {
    "adjust_ecmo_settings": {
        "description": "Perfusionist. Change ECMO pump speed, sweep gas or blender FdO2, or clamp/unclamp. Only the fields given change.",
        "parameters": {
            "rpm": "number, 0-5000",
            "sweep_gas": "number, L/min 0-15",
            "fdo2": "number, 0.21-1.0",
            "clamp": "boolean",
            "confirmed": "boolean, true only after the clinician confirmed a flagged order",
        },
    },
    "adjust_impella_settings": {
        "description": "Bedside RN. Microaxial pump P-level, reposition the cannula, or reset (flush/replace) the purge. device impella (left, CP/5.5) or impella_rp (right-sided, RA to PA).",
        "parameters": {"p_level": "integer 0-9", "reposition_cannula": "boolean", "reset_purge": "boolean", "device": "impella|impella_rp", "confirmed": "boolean"},
    },
    "relieve_tamponade": {
        "description": "Bedside RN, on the physician's order. Call cardiac surgery for bedside re-exploration (or pericardiocentesis) to relieve tamponade; takes about a minute to set up.",
        "parameters": {"method": "surgical_reexploration|pericardiocentesis", "confirmed": "boolean"},
    },
    "adjust_temporary_vad": {
        "description": "Perfusionist. Temporary centrifugal VAD console: vad rvad (RA to PA dual-lumen) or lvad (LA/LV to aorta, or the percutaneous transseptal LA to femoral artery pump); speed RPM, hand crank on power failure, restore power, reposition the cannula (RVAD outflow into the PA; LA-FA transseptal tip back into the LA, ~90 s), low-flow alarm. Circuit oxygenator (RVAD or LA-FA): splice in/out, sweep gas L/min, FdO2, oxygenator exchange. LA-FA pump only: distal perfusion catheter, infusate rate mL/h, infusate clear_line / change_bag.",
        "parameters": {"vad": "rvad|lvad", "target_rpm": "integer 0-7500", "hand_crank": "boolean", "restore_power": "boolean",
                       "reposition_cannula": "boolean", "low_flow_alarm_lpm": "number", "oxygenator": "boolean",
                       "sweep_gas": "number 0-10 L/min", "fdo2": "number 0.21-1.0", "exchange_oxygenator": "boolean",
                       "distal_perfusion": "boolean", "infusate_rate_ml_h": "number 0-30", "infusate_action": "clear_line|change_bag", "confirmed": "boolean"},
    },
    "adjust_crrt": {
        "description": "Bedside RN. CRRT: start=true starts it (access ecmo = in line with the ECMO circuit, catheter = dialysis catheter); otherwise change the prescription (modality, blood flow mL/min, dialysate / replacement mL/h, replacement site, net UF mL/h, anticoagulation) or do a circuit action (pause, resume, change_filter, clear_air, reverse_lines, reposition_catheter, stop_return_blood, stop_no_return).",
        "parameters": {"start": "boolean", "access": "catheter|ecmo", "modality": "CVVH|CVVHD|CVVHDF|SCUF", "blood_flow_ml_min": "number 50-400",
                       "dialysate_ml_h": "number 0-6000", "replacement_ml_h": "number 0-6000", "replacement_site": "pre|post",
                       "net_uf_ml_h": "number 0-1000", "anticoagulation": "none|systemic_heparin|regional_citrate",
                       "action": "pause|resume|change_filter|clear_air|reverse_lines|reposition_catheter|stop_return_blood|stop_no_return", "confirmed": "boolean"},
    },
    "adjust_pacemaker": {
        "description": "Bedside RN. Temporary pacemaker: connect=epicardial (to the surgical wires) or transvenous (set up a wire, ~90 s); otherwise program mode (AAI, VVI, DDD, AOO, VOO, DOO), rate, atrial/ventricular output mA, sensitivity mV (lower number = more sensitive), AV delay ms, pause/resume; or action emergency_pacing, change_battery, reconnect_cables, reposition_lead.",
        "parameters": {"connect": "epicardial|transvenous", "mode": "AAI|VVI|DDD|AOO|VOO|DOO", "rate": "number 30-180", "a_output_ma": "number 0.1-20",
                       "v_output_ma": "number 0.1-25", "a_sensitivity_mv": "number 0.4-10", "v_sensitivity_mv": "number 0.8-20", "av_delay_ms": "number 20-300",
                       "pacing_on": "boolean", "action": "emergency_pacing|change_battery|reconnect_cables|reposition_lead", "confirmed": "boolean"},
    },
    "pacemaker_check": {
        "description": "Bedside RN. Read out the pacing box (status), or do a capture threshold_test / sensing_test on chamber A or V.",
        "parameters": {"test": "status|threshold_test|sensing_test", "chamber": "A|V"},
    },
    "administer_diuretic": {
        "description": "Bedside RN. IV loop diuretic bolus (furosemide or bumetanide, mg).",
        "parameters": {"drug": "furosemide|bumetanide", "dose_mg": "number", "confirmed": "boolean"},
    },
    "administer_drug_dose": {
        "description": "Bedside RN. A drug given as a dose over minutes rather than titrated: methylene blue (1-2 mg/kg over ~30 min) or hydroxocobalamin (5 g over ~15 min).",
        "parameters": {"drug": "methylene_blue|hydroxocobalamin", "dose": "number (mg/kg for methylene blue, g for hydroxocobalamin; omit for the usual dose)", "confirmed": "boolean"},
    },
    "adjust_iabp_settings": {
        "description": "Bedside RN. IABP assist ratio, inflation/deflation timing offsets (ms around the dicrotic notch / systolic upstroke, negative = earlier, -100..100), standby or resume.",
        "parameters": {
            "ratio": "1:1|1:2|1:3",
            "inflation_offset_ms": "integer -100..100",
            "deflation_offset_ms": "integer -100..100",
            "standby": "boolean (true = standby, false = resume pumping)",
            "confirmed": "boolean",
        },
    },
    "adjust_hm3_settings": {
        "description": "Bedside RN. LVAD fixed speed (RPM) or start (true) / abort (false) the echo-guided speed ramp study.",
        "parameters": {"target_rpm": "integer 3000-9000 (typical 4800-6200)", "perform_speed_ramp": "boolean", "confirmed": "boolean"},
    },
    "administer_fluid_bolus": {
        "description": "Bedside RN. IV bolus.",
        "parameters": {"volume_ml": "number 50-1000", "fluid_type": "crystalloid|albumin|prbc", "confirmed": "boolean"},
    },
    "titrate_infusion": {
        "description": "Bedside RN. Set an infusion rate. Units: norepinephrine/dobutamine/epinephrine/dopamine mcg/kg/min, vasopressin units/min, heparin units/kg/hr, bivalirudin mg/kg/hr, furosemide mg/hr, methylene blue mg/kg/hr. 0 stops it.",
        "parameters": {"drug_name": "norepinephrine|dobutamine|epinephrine|vasopressin|dopamine|heparin|bivalirudin|milrinone|esmolol|nicardipine|inhaled_nitric_oxide|furosemide|methylene_blue", "rate": "number", "confirmed": "boolean"},
    },
    "order_lab_panel": {
        "description": "RN sends labs (the RT runs arterial / venous gases, Perfusion the circuit gases): abg_radial, abg_left_radial, abg_femoral, vbg (PA gas), ecmo_circuit_gas (pre/post oxygenator), oxygen_transport (DO2/VO2 calculation), cardiac_output_study (PA catheter thermodilution x3 + estimated Fick + CI/SVR/PVR/CPO profile), cbc, coags_act (ACT, aPTT, anti-Xa, INR, fibrinogen), hemolysis_bmp (pfHb, LDH, bilirubin, creatinine, AST/ALT, K). Gases are point-of-care; the rest take 1-2 min unless stat.",
        "parameters": {"panel": "abg_radial|abg_left_radial|abg_femoral|vbg|ecmo_circuit_gas|oxygen_transport|cardiac_output_study|cbc|coags_act|hemolysis_bmp", "stat": "boolean"},
    },
    "transfuse_blood_product": {
        "description": "RN. Transfuse blood products: prbc (1 unit ~ +1 g/dL Hb), platelets, ffp, cryo (pooled dose).",
        "parameters": {"product": "prbc|platelets|ffp|cryo", "units": "integer 1-4", "confirmed": "boolean"},
    },
    "airway_procedure": {
        "description": "Respiratory therapist. suction_ett (inline suction catheter down the tube: clears secretions / mucus plug), reconnect_circuit (after a disconnect), inline_bronchodilator (MDI through the circuit; lowers airway resistance over a couple of minutes).",
        "parameters": {"action": "suction_ett|reconnect_circuit|inline_bronchodilator", "confirmed": "boolean"},
    },
    "adjust_ventilator": {
        "description": "Respiratory therapist. Ventilator settings; only the ones named change. mode VC (set tidal volume) or PC (set inspiratory pressure above PEEP).",
        "parameters": {"mode": "VC|PC", "fio2": "number 0.21-1.0", "peep": "number 0-24 cmH2O", "tidal_volume_ml": "number 150-900",
                       "rate": "number 4-40", "inspiratory_pressure": "number 5-40 cmH2O", "ti_s": "number 0.4-3 s",
                       "ett_id_mm": "number 5-9", "atc_percent": "number 0-100", "intubate": "boolean (true intubate, false extubate)", "confirmed": "boolean"},
    },
    "ventilator_check": {
        "description": "Respiratory therapist. Read out ventilator settings and mechanics: peak, plateau, driving pressure, exhaled Vt, minute ventilation, static/dynamic compliance, resistance, auto-PEEP.",
        "parameters": {},
    },
    "inspect_ecmo_circuit": {
        "description": "Perfusionist. Read out cannula sizes, sites and tip positions, DPC and cannulated-limb NIRS, circuit pressures, delta-P and the aortic mixing zone.",
        "parameters": {},
    },
    "adjust_cannula_position": {
        "description": "Perfusionist with the physician under echo/fluoro. Move the venous (drainage) or return cannula 2 cm, or flush the distal perfusion cannula.",
        "parameters": {"cannula": "venous|return|dpc", "action": "advance_2cm|pullback_2cm|flush_dpc", "confirmed": "boolean"},
    },
    "manage_lv_vent": {
        "description": "Perfusionist. Surgical LV vent on VA-ECMO (LV apex, RSPV to LV, LA or PA) joined to the venous line: titrate the vent clamp open_pct (0 = clamped), flush the vent line (early clot), revise (surgeon redoes an occluded line, ~60 s clamped), or insert_site to call the surgeon to place one.",
        "parameters": {"open_pct": "number 0-100", "action": "flush|revise", "insert_site": "lv_apex|rspv_lv|la|pa", "confirmed": "boolean"},
    },
    "change_cannula": {
        "description": "Perfusionist with the physician (imaging at the bedside). exchange a drainage, return or dual_lumen cannula for another size_fr and/or site (same site = over a wire, about 90 s off pump; new site = placed with the pump running, then about 40 s off pump; ascending aorta needs a sternotomy). On VV the return site sets the configuration: rij = femoral-jugular, l_fem_vein = femoro-femoral; dual_lumen converts to a right IJ dual-lumen cannula (20-32 Fr). add/remove a second_drainage cannula (Y onto the venous line, about 30 s off pump) or the dpc. cancel stops a procedure before the switch-over. Sizes: drainage 19-29, second drainage 15-25, arterial return 15-24, venous return 17-25 Fr.",
        "parameters": {"action": "exchange|add|remove|cancel", "cannula": "drainage|return|second_drainage|dual_lumen|dpc",
                       "site": "r_fem_vein|l_fem_vein|rij|ra|l_fem_art|r_fem_art|r_axillary|aorta (optional)", "size_fr": "number (optional)", "confirmed": "boolean"},
    },
    "ecmo_circuit_procedure": {
        "description": "Perfusionist. exchange_oxygenator (about 45 s off pump), deair_circuit after an air lock, add_parallel_oxygenator (about 30 s off pump; helps only when flow exceeds one oxygenator's rated flow) or remove_parallel_oxygenator.",
        "parameters": {"action": "exchange_oxygenator|deair_circuit|add_parallel_oxygenator|remove_parallel_oxygenator", "confirmed": "boolean"},
    },
    "request_diagnostic_update": {
        "description": "abg (RT draws an arterial gas and says what vent settings it was on), tee_status (current echo findings), circuit_check (perfusionist reads out the circuit, or the RN reads the LVAD / IABP / CRRT console), renal_check (RN reads the urine output, fluid balance and CRRT), cxr (portable chest X-ray), ecg (12-lead EKG).",
        "parameters": {"type": "abg|tee_status|circuit_check|renal_check|cxr|ecg", "site": "right_radial|femoral (abg only)"},
    },
}
