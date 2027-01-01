"""LiveKit realtime voice worker: AI Perfusionist + AI Bedside ICU Nurse + AI Respiratory Therapist.

Run as its own process (docker-compose service ``voice-worker``)::

    python -m app.ai.voice_agent start      # production worker
    python -m app.ai.voice_agent dev        # hot-reload dev worker

How it fits together

* A browser asks the backend for ``POST /api/livekit/token``; the token joins LiveKit
  room ``room_{room_id}`` and dispatches this worker (agent name ``mcs-care-team``)
  into it.
* The worker joins with a realtime speech-to-speech model: OpenAI Realtime when
  ``OPENAI_API_KEY`` is set, otherwise Gemini Live with ``GEMINI_API_KEY``.
* Telemetry: subscribes to Redis ``mcs:room:{room_id}:tick`` and ``:timeline`` when
  ``REDIS_URL`` is set, otherwise follows the backend WebSocket. A short bedside
  summary refreshes the model's instructions every few seconds, and a
  ``get_bedside_status`` tool returns it on demand.
* Actions: the model's tool calls go through ``ToolBridge`` (guardrails, read-back,
  persona ownership) and reach the simulator via ``POST /api/rooms/{room_id}/commands``
  with the AI team member as actor, so they appear on the room timeline and every
  monitor in the room updates on the next 30 Hz tick.
* Voices: each teammate has the name, gender and voice of the case's cast (``cast.py``). With
  OpenAI the realtime model answers in text and a TTS voice per teammate reads it (the reply's
  "RN:" / "Perfusion:" / "RT:" tag picks the voice and is not spoken); MCS_MULTI_VOICE=0, or
  Gemini, keeps one realtime voice for the whole team.
* Escalation: the backend raises callouts for alarms ignored > 20 s; the worker
  speaks each one verbatim.
* Transcripts: final user transcripts and the AI's spoken replies are logged on the
  room timeline (``POST /api/rooms/{room_id}/timeline``) for the debrief.

Without LiveKit or model keys the worker logs what is missing and exits 0; rooms
then use the offline agent (``agent_core.py``) through the browser's speech
recognition and typed orders.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import sys
from typing import Any

from app.models.commands import Command
from app.models.telemetry import BloodGas, CommandAck, LabReportOut, PacemakerStatus, TelemetryFrame
from app.models.timeline import AI_NURSE, AI_PERFUSIONIST, AI_RT, Actor, Channel, EntryKind, TimelineEntry

from .cast import CareTeamCast, build_cast, prompt_roster, split_speaker
from .livekit_token import AGENT_NAME_DEFAULT, livekit_config, llm_provider
from .prompts import SYSTEM_PROMPT, telemetry_summary
from .tools import ToolBridge

log = logging.getLogger("mcs.voice")

BACKEND_HTTP_URL = os.environ.get("BACKEND_HTTP_URL", "http://localhost:8000").rstrip("/")
STATUS_REFRESH_S = 8.0
ROLES_REFRESH_S = 5.0
HUMAN_ROLES = {"attending", "fellow", "resident", "perfusionist", "app", "nurse", "instructor"}


def missing_config() -> list[str]:
    missing = [k for k in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET") if not os.environ.get(k)]
    if llm_provider() is None:
        missing.append("OPENAI_API_KEY or GEMINI_API_KEY")
    return missing


def room_id_from(job_metadata: str | None, livekit_room: str) -> str:
    with contextlib.suppress(ValueError, TypeError, AttributeError):
        rid = json.loads(job_metadata or "{}").get("room_id")
        if rid:
            return str(rid)
    return livekit_room.removeprefix("room_")


def speaker_actor(attributes: dict[str, str], name: str) -> Actor:
    role = attributes.get("role", "attending")
    return Actor(name=(name or role.capitalize())[:60], role=role if role in HUMAN_ROLES else "attending", kind="human")


# ------------------------------------------------------------------ remote room port
class RemoteRoomPort:
    """``RoomPort`` over the network: telemetry in from Redis/WebSocket, actions out over HTTP."""

    def __init__(self, room_id: str, http: Any, backend_url: str = BACKEND_HTTP_URL) -> None:
        self.room_id = room_id
        self.http = http  # aiohttp.ClientSession
        self.base = f"{backend_url}/api/rooms/{room_id}"
        self.backend_url = backend_url
        self.latest: TelemetryFrame | None = None
        self.roles = {"ai_perfusionist": True, "ai_nurse": True, "ai_rt": True}
        self.timeline_listeners: list[Any] = []
        self.cast: CareTeamCast = build_cast("ecpella_shock")  # replaced by the room's cast on the first poll

    # RoomPort
    def frame(self) -> TelemetryFrame | None:
        return self.latest

    def ai_covers(self, actor: Actor) -> bool:
        return self.roles.get(actor.role, False)

    async def submit(self, command: Command, actor: Actor, channel: Channel) -> BloodGas | LabReportOut | PacemakerStatus | None:
        body = {"command": command.model_dump(mode="json", exclude_none=True), "actor": actor.model_dump(), "channel": channel}
        async with self.http.post(f"{self.base}/commands", json=body) as resp:
            data = await resp.json()
            if resp.status >= 400:
                raise ValueError(data.get("detail", f"HTTP {resp.status}"))
        return CommandAck.model_validate(data).result

    async def log(self, kind: EntryKind, actor: Actor, text: str, channel: Channel) -> None:
        body = {"kind": kind, "text": text[:500], "actor": actor.model_dump(), "channel": channel}
        try:
            async with self.http.post(f"{self.base}/timeline", json=body) as resp:
                await resp.read()
        except Exception as exc:  # noqa: BLE001 - transcript logging must not kill the call
            log.warning("timeline log failed: %s", exc)

    # inbound
    def _on_message(self, raw: str | bytes) -> None:
        try:
            data = json.loads(raw)
        except ValueError:
            return
        kind = data.get("type")
        if kind == "tick":
            self.latest = TelemetryFrame.model_validate(data["frame"])
        elif kind == "timeline":
            entry = TimelineEntry.model_validate(data["entry"])
            for cb in self.timeline_listeners:
                cb(entry)

    async def follow(self) -> None:
        url = os.environ.get("REDIS_URL")
        if url:
            await self._follow_redis(url)
        else:
            await self._follow_ws()

    async def _follow_redis(self, url: str) -> None:
        import redis.asyncio as aioredis

        client = aioredis.from_url(url)
        pubsub = client.pubsub()
        await pubsub.subscribe(f"mcs:room:{self.room_id}:tick", f"mcs:room:{self.room_id}:timeline")
        log.info("following room %s via Redis", self.room_id)
        try:
            async for msg in pubsub.listen():
                if msg.get("type") == "message":
                    self._on_message(msg["data"])
        finally:
            with contextlib.suppress(Exception):
                await pubsub.aclose()
                await client.aclose()

    async def _follow_ws(self) -> None:
        ws_url = self.backend_url.replace("http", "ws", 1) + f"/ws/room/{self.room_id}"
        while True:
            # Only attach once a person has created the room (so the scenario is theirs).
            async with self.http.get(self.base) as resp:
                if resp.status != 200:
                    await asyncio.sleep(2.0)
                    continue
            try:
                async with self.http.ws_connect(ws_url, heartbeat=20) as ws:
                    log.info("following room %s via WebSocket", self.room_id)
                    async for msg in ws:
                        self._on_message(msg.data)
            except Exception as exc:  # noqa: BLE001
                log.warning("telemetry socket dropped (%s); reconnecting", exc)
            await asyncio.sleep(2.0)

    async def poll_roles(self) -> None:
        while True:
            with contextlib.suppress(Exception):
                async with self.http.get(f"{self.base}/ai-roles") as resp:
                    if resp.status == 200:
                        self.roles = await resp.json()
                async with self.http.get(f"{self.base}/cast") as resp:
                    if resp.status == 200:
                        self.cast = CareTeamCast.model_validate(await resp.json())
            await asyncio.sleep(ROLES_REFRESH_S)


# ------------------------------------------------------------------ LiveKit glue
def multi_voice() -> bool:
    """One voice per teammate (OpenAI only): the realtime model answers in text and a TTS voice
    picked from the case's cast reads each reply. MCS_MULTI_VOICE=0 keeps the single realtime voice."""
    return llm_provider() == "openai" and os.environ.get("MCS_MULTI_VOICE", "1") != "0"


TTS_INSTRUCTIONS = ("Calm, experienced ICU clinician at the bedside. Clear, matter-of-fact, unhurried; "
                    "report numbers plainly without dramatic emphasis.")


def build_tts() -> Any:
    from livekit.plugins import openai as oai

    return oai.TTS(model=os.environ.get("OPENAI_TTS_MODEL", "gpt-4o-mini-tts"), voice="marin", instructions=TTS_INSTRUCTIONS)


def build_realtime_model() -> Any:
    provider = llm_provider()
    if provider == "openai":
        from livekit.plugins.openai import realtime

        if multi_voice():
            return realtime.RealtimeModel(
                model=os.environ.get("OPENAI_REALTIME_MODEL", "gpt-realtime"), modalities=["text"], temperature=0.6)
        return realtime.RealtimeModel(
            model=os.environ.get("OPENAI_REALTIME_MODEL", "gpt-realtime"),
            voice=os.environ.get("OPENAI_REALTIME_VOICE", "marin"),
            temperature=0.6,
        )
    if provider == "gemini":
        from livekit.plugins.google import realtime as grealtime

        key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        kwargs: dict[str, Any] = {"api_key": key, "voice": os.environ.get("GEMINI_VOICE", "Puck"), "temperature": 0.6}
        if os.environ.get("GEMINI_LIVE_MODEL"):
            kwargs["model"] = os.environ["GEMINI_LIVE_MODEL"]
        return grealtime.RealtimeModel(**kwargs)
    raise RuntimeError("Set OPENAI_API_KEY or GEMINI_API_KEY for the realtime voice model")


def build_agent(bridge: ToolBridge, port: RemoteRoomPort) -> Any:
    from livekit.agents import Agent, function_tool

    class CareTeamVoiceAgent(Agent):
        def __init__(self) -> None:
            super().__init__(instructions=SYSTEM_PROMPT + "\n" + prompt_roster(port.cast) + "\n" + telemetry_summary(port.frame()))
            self.speaker = "ai_nurse"  # who spoke last: an untagged reply keeps that voice

        async def tts_node(self, text: Any, model_settings: Any) -> Any:
            """Multi-voice mode: read the role tag at the start of a reply, switch to that teammate's
            voice, and speak the reply without the tag."""
            tts = getattr(self.session, "tts", None)

            async def untagged() -> Any:
                head, decided = "", False
                async for chunk in text:
                    if decided:
                        yield chunk
                        continue
                    head += chunk
                    if len(head) < 24 and ":" not in head:
                        continue
                    role, rest = split_speaker(head)
                    if role is None and bridge.last is not None:
                        role = bridge.last.actor.role
                    self.speaker = role or self.speaker
                    member = port.cast.get(self.speaker)
                    if tts is not None and member is not None:
                        with contextlib.suppress(Exception):
                            tts.update_options(voice=member.openai_voice)
                    decided = True
                    if rest:
                        yield rest
                if not decided and head:
                    yield split_speaker(head)[1]

            async for frame in Agent.default.tts_node(self, untagged(), model_settings):
                yield frame

        @function_tool()
        async def adjust_ecmo_settings(
            self,
            rpm: float | None = None,
            sweep_gas: float | None = None,
            fdo2: float | None = None,
            clamp: bool | None = None,
            confirmed: bool = False,
        ) -> str:
            """Perfusion. Change ECMO pump speed (RPM 0-5000), sweep gas (L/min 0-15), blender FdO2 (0.21-1.0) or clamp/unclamp.

            Args:
                rpm: new pump speed in RPM; omit to leave unchanged
                sweep_gas: new sweep gas flow in L/min
                fdo2: blender oxygen fraction 0.21-1.0
                clamp: true to clamp the circuit, false to unclamp
                confirmed: true only after the clinician confirmed a flagged order
            """
            return (await bridge.adjust_ecmo_settings(rpm, sweep_gas, fdo2, clamp, confirmed)).for_llm()

        @function_tool()
        async def adjust_impella_settings(
            self,
            p_level: int | None = None,
            reposition_cannula: bool = False,
            reset_purge: bool = False,
            device: str | None = None,
            confirmed: bool = False,
        ) -> str:
            """RN. Microaxial pump: set P-level (0-9), reposition the cannula, or reset (flush / replace) the purge.

            Args:
                p_level: new P-level 0-9
                reposition_cannula: true to correct a malpositioned pump
                reset_purge: true to flush the purge, or replace the cassette if blocked
                device: "impella" (left-sided CP / 5.5) or "impella_rp" (right-sided, RA to PA); omit if only one is in place
                confirmed: true only after the clinician confirmed a flagged order
            """
            return (await bridge.adjust_impella_settings(p_level, reposition_cannula, reset_purge, device=device, confirmed=confirmed)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def adjust_crrt(
            self,
            start: bool = False,
            access: str | None = None,
            modality: str | None = None,
            blood_flow_ml_min: float | None = None,
            dialysate_ml_h: float | None = None,
            replacement_ml_h: float | None = None,
            replacement_site: str | None = None,
            net_uf_ml_h: float | None = None,
            anticoagulation: str | None = None,
            action: str | None = None,
            confirmed: bool = False,
        ) -> str:
            """RN. CRRT: start it, change the prescription, or a circuit action. Only the fields given change.

            Args:
                start: true to start CRRT (prime and connect)
                access: "ecmo" (in line with the ECMO circuit) or "catheter" (dialysis catheter), start only
                modality: CVVH, CVVHD, CVVHDF or SCUF
                blood_flow_ml_min: CRRT blood pump, 50-400 mL/min
                dialysate_ml_h: dialysate rate, mL/h
                replacement_ml_h: replacement fluid rate, mL/h
                replacement_site: "pre" or "post" filter
                net_uf_ml_h: net fluid removal, mL/h
                anticoagulation: none, systemic_heparin or regional_citrate
                action: pause, resume, change_filter, clear_air, reverse_lines, reposition_catheter, stop_return_blood or stop_no_return
                confirmed: true only after the clinician confirmed a flagged order
            """
            return (await bridge.adjust_crrt(start, access, modality, blood_flow_ml_min, dialysate_ml_h, replacement_ml_h,  # type: ignore[arg-type]
                                             replacement_site, net_uf_ml_h, anticoagulation, action, confirmed)).for_llm()

        @function_tool()
        async def adjust_pacemaker(
            self,
            connect: str | None = None,
            mode: str | None = None,
            rate: float | None = None,
            a_output_ma: float | None = None,
            v_output_ma: float | None = None,
            a_sensitivity_mv: float | None = None,
            v_sensitivity_mv: float | None = None,
            av_delay_ms: float | None = None,
            pacing_on: bool | None = None,
            action: str | None = None,
            confirmed: bool = False,
        ) -> str:
            """RN. Temporary pacemaker: connect it, program it, or an action. Only the fields given change.

            Args:
                connect: "epicardial" (connect the box to the surgical wires) or "transvenous" (set up a transvenous wire, about 90 s)
                mode: AAI, VVI, DDD, AOO, VOO or DOO
                rate: lower rate per minute, 30-180
                a_output_ma: atrial output, 0.1-20 mA
                v_output_ma: ventricular output, 0.1-25 mA
                a_sensitivity_mv: atrial sensitivity, 0.4-10 mV (lower = more sensitive)
                v_sensitivity_mv: ventricular sensitivity, 0.8-20 mV (lower = more sensitive)
                av_delay_ms: AV delay, 20-300 ms
                pacing_on: false to pause pacing, true to resume
                action: emergency_pacing, change_battery, reconnect_cables or reposition_lead
                confirmed: true only after the clinician confirmed a flagged order
            """
            return (await bridge.adjust_pacemaker(connect, mode, rate, a_output_ma, v_output_ma, a_sensitivity_mv,  # type: ignore[arg-type]
                                                  v_sensitivity_mv, av_delay_ms, pacing_on, action, confirmed)).for_llm()

        @function_tool()
        async def pacemaker_check(self, test: str = "status", chamber: str = "V") -> str:
            """RN. Read out the temporary pacemaker, or do a capture threshold or sensing test.

            Args:
                test: "status", "threshold_test" or "sensing_test"
                chamber: "A" (atrial) or "V" (ventricular)
            """
            return (await bridge.pacemaker_check(test, chamber)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def administer_diuretic(self, drug: str = "furosemide", dose_mg: float = 40.0, confirmed: bool = False) -> str:
            """RN. IV loop diuretic bolus.

            Args:
                drug: furosemide or bumetanide
                dose_mg: dose in mg
                confirmed: true only after the clinician confirmed a flagged order
            """
            return (await bridge.administer_diuretic(drug, dose_mg, confirmed)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def administer_drug_dose(self, drug: str, dose: float | None = None, confirmed: bool = False) -> str:
            """RN. A drug given as a dose over minutes rather than titrated: methylene blue (1-2 mg/kg over ~30 min)
            or hydroxocobalamin (5 g over ~15 min).

            Args:
                drug: methylene_blue or hydroxocobalamin
                dose: mg/kg for methylene blue, g for hydroxocobalamin; omit for the usual dose
                confirmed: true only after the clinician confirmed a flagged order
            """
            name = drug.strip().lower().replace(" ", "_")
            if name not in ("methylene_blue", "hydroxocobalamin"):
                return f"NOT executed. {drug} is not available as a dose here; ask which drug."
            return (await bridge.administer_drug_dose(name, dose, confirmed)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def relieve_tamponade(self, method: str = "surgical_reexploration", confirmed: bool = False) -> str:
            """RN, on the physician's order. Call cardiac surgery for bedside re-exploration, or set up pericardiocentesis.

            Args:
                method: "surgical_reexploration" or "pericardiocentesis"
                confirmed: true only after the clinician confirmed a flagged order
            """
            return (await bridge.relieve_tamponade(method, confirmed)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def adjust_temporary_vad(
            self,
            vad: str | None = None,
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
            infusate_action: str | None = None,
        ) -> str:
            """Perfusionist. Temporary centrifugal VAD console (RVAD: RA to PA dual-lumen cannula; LVAD: LA or LV apex to aorta,
            or the percutaneous transseptal LA to femoral artery pump).

            Args:
                vad: "rvad" or "lvad"; omit if only one is running
                target_rpm: new pump speed in RPM (0-5500; percutaneous LA-FA pump 3000-7500; change in 200-300 RPM steps)
                hand_crank: true to drive the pump by hand after a console power failure
                restore_power: true once console power is back
                reposition_cannula: true to bring the RVAD outflow tip back into the PA under fluoro, or (LA-FA pump) readvance the transseptal cannula into the left atrium
                low_flow_alarm_lpm: new low-flow alarm limit
                confirmed: true only after the clinician confirmed a flagged order
                oxygenator: true to splice a membrane oxygenator into the RVAD or LA-FA circuit, false to take it out
                sweep_gas: oxy-RVAD sweep gas flow in L/min (0-10); more sweep clears more CO2
                fdo2: oxy-RVAD sweep gas oxygen fraction 0.21-1.0
                exchange_oxygenator: true to change out a clotted circuit oxygenator (pump off about 45 s)
                distal_perfusion: LA-FA pump, true to place a distal perfusion catheter in the cannulated leg
                infusate_rate_ml_h: LA-FA pump infusate (heparinised saline to the pump seal) rate, 0-30 mL/h
                infusate_action: LA-FA pump, "clear_line" for an occluded infusate line or "change_bag" for an empty bag / disconnection
            """
            return (await bridge.adjust_temporary_vad(vad, target_rpm, hand_crank, restore_power, reposition_cannula,  # type: ignore[arg-type]
                                                      low_flow_alarm_lpm, confirmed=confirmed, oxygenator=oxygenator,
                                                      sweep_gas=sweep_gas, fdo2=fdo2, exchange_oxygenator=exchange_oxygenator,
                                                      distal_perfusion=distal_perfusion, infusate_rate_ml_h=infusate_rate_ml_h,
                                                      infusate_action=infusate_action)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def adjust_iabp_settings(
            self,
            ratio: str | None = None,
            inflation_offset_ms: int | None = None,
            deflation_offset_ms: int | None = None,
            standby: bool | None = None,
            confirmed: bool = False,
        ) -> str:
            """RN. IABP console: assist ratio, inflation/deflation timing offsets, standby or resume.

            Args:
                ratio: "1:1", "1:2" or "1:3"
                inflation_offset_ms: inflation offset from the dicrotic notch, -100..100 ms (negative = earlier)
                deflation_offset_ms: deflation offset from the systolic upstroke, -100..100 ms (negative = earlier)
                standby: true for standby, false to resume pumping
                confirmed: true only after the clinician confirmed a flagged order
            """
            if ratio is not None and ratio not in ("1:1", "1:2", "1:3"):
                return "NOT executed. Ask which ratio: 1:1, 1:2 or 1:3."
            return (await bridge.adjust_iabp_settings(ratio, inflation_offset_ms, deflation_offset_ms, standby, confirmed)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def adjust_hm3_settings(self, target_rpm: int | None = None, perform_speed_ramp: bool | None = None, confirmed: bool = False) -> str:
            """RN. LVAD controller: set a new fixed speed, or start/abort the echo-guided speed ramp study.

            Args:
                target_rpm: new fixed speed in RPM (typical 4800-6200)
                perform_speed_ramp: true to start the ramp study, false to abort a running ramp
                confirmed: true only after the clinician confirmed a flagged order
            """
            return (await bridge.adjust_hm3_settings(target_rpm, perform_speed_ramp, confirmed)).for_llm()

        @function_tool()
        async def administer_fluid_bolus(self, volume_ml: float, fluid_type: str = "crystalloid", confirmed: bool = False) -> str:
            """RN. Give an IV bolus.

            Args:
                volume_ml: volume in mL, 50-1000
                fluid_type: crystalloid, albumin or prbc
                confirmed: true only after the clinician confirmed a flagged order
            """
            if fluid_type not in ("crystalloid", "albumin", "prbc"):
                return "NOT executed. Ask which fluid: crystalloid, albumin or packed red cells."
            return (await bridge.administer_fluid_bolus(volume_ml, fluid_type, confirmed)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def titrate_infusion(self, drug_name: str, rate: float, confirmed: bool = False) -> str:
            """RN. Set an infusion rate; 0 stops it. Units: norepinephrine, dobutamine, epinephrine and dopamine in mcg/kg/min;
            vasopressin in units/min; heparin in units/kg/hr; bivalirudin in mg/kg/hr; furosemide in mg/hr; methylene blue in mg/kg/hr.

            Args:
                drug_name: norepinephrine, dobutamine, epinephrine, dopamine, vasopressin, milrinone, esmolol, nicardipine, inhaled_nitric_oxide, furosemide, methylene_blue, heparin or bivalirudin
                rate: the new rate in the drug's unit
                confirmed: true only after the clinician confirmed a flagged order
            """
            drug = drug_name.strip().lower()
            if drug not in ("norepinephrine", "dobutamine", "epinephrine", "vasopressin", "milrinone", "esmolol", "nicardipine", "inhaled_nitric_oxide", "heparin", "bivalirudin",
                            "dopamine", "furosemide", "methylene_blue"):
                return f"NOT executed. {drug_name} is not available; ask which drug."
            return (await bridge.titrate_infusion(drug, rate, confirmed)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def request_diagnostic_update(self, type: str, site: str = "right_radial") -> str:  # noqa: A002
            """Get a diagnostic: abg (RN draws an arterial blood gas), tee_status (current echo findings),
            circuit_check (Perfusion reads out the ECMO circuit; without ECMO the RN reads the LVAD, IABP or CRRT console)
            or renal_check (RN reads the urine output, fluid balance and CRRT), cxr (portable chest X-ray), or ecg (12-lead EKG).

            Args:
                type: abg, tee_status, circuit_check, renal_check, cxr or ecg
                site: right_radial or femoral, for abg only
            """
            if type not in ("abg", "tee_status", "circuit_check", "renal_check", "cxr", "ecg"):
                return "NOT executed. Ask whether they want an ABG, echo status, a circuit check or the urine output."
            site_ = "femoral" if site.startswith("fem") else "right_radial"
            return (await bridge.request_diagnostic_update(type, site_)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def order_lab_panel(self, panel: str, stat: bool = False) -> str:
            """Send a lab panel. Gases and the DO2/VO2 calculation are point-of-care (read back at once);
            CBC, coags and the hemolysis/chemistry panel take 1-2 minutes unless stat.

            Args:
                panel: abg_radial, abg_left_radial, abg_femoral, vbg (PA / mixed venous gas), ecmo_circuit_gas
                    (pre/post-oxygenator), oxygen_transport (DO2I, VO2I, O2 extraction), cardiac_output_study
                    (PA catheter thermodilution + Fick: CO, CI, SVR, PVR, cardiac power), cbc, coags_act
                    (ACT, aPTT, anti-Xa, INR, fibrinogen) or hemolysis_bmp (pfHb, LDH, bilirubin, creatinine, AST/ALT, K)
                stat: true for a stat / point-of-care run
            """
            allowed = ("abg_radial", "abg_left_radial", "abg_femoral", "vbg", "ecmo_circuit_gas", "oxygen_transport",
                       "cardiac_output_study", "cbc", "coags_act", "hemolysis_bmp")
            if panel not in allowed:
                return "NOT executed. Ask which labs: gas, PA gas, circuit gases, DO2 calculation, cardiac output study, CBC, coags or hemolysis panel."
            return (await bridge.order_lab_panel(panel, stat)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def transfuse_blood_product(self, product: str, units: int = 1, confirmed: bool = False) -> str:
            """RN. Transfuse blood products.

            Args:
                product: prbc, platelets, ffp or cryo
                units: 1-4 (cryo = pooled doses)
                confirmed: true only after the clinician confirmed a flagged order
            """
            if product not in ("prbc", "platelets", "ffp", "cryo"):
                return "NOT executed. Ask which product: packed red cells, platelets, FFP or cryo."
            return (await bridge.transfuse_blood_product(product, units, confirmed)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def adjust_ventilator(
            self,
            mode: str | None = None,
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
        ) -> str:
            """RT. Change ventilator settings; give only the ones ordered. intubate=true intubates the patient, false extubates.

            Args:
                mode: VC (volume control) or PC (pressure control)
                fio2: fraction 0.21-1.0
                peep: cmH2O 0-24
                tidal_volume_ml: VC tidal volume 150-900 mL
                rate: breaths/min 4-40
                inspiratory_pressure: PC pressure above PEEP, 5-40 cmH2O
                ti_s: inspiratory time 0.4-3 s
                ett_id_mm: endotracheal tube internal diameter 5-9 mm
                atc_percent: automatic tube compensation 0-100 (pressure control)
                intubate: true to intubate and ventilate, false to extubate
                confirmed: true only after the clinician confirmed a flagged order
            """
            if mode is not None and mode.upper() not in ("VC", "PC"):
                return "NOT executed. Ask whether they want volume control or pressure control."
            return (await bridge.adjust_ventilator(None if mode is None else mode.upper(), fio2, peep, tidal_volume_ml, rate,  # type: ignore[arg-type]
                                                   inspiratory_pressure, ti_s, ett_id_mm, atc_percent, intubate, confirmed)).for_llm()

        @function_tool()
        async def airway_procedure(self, action: str, confirmed: bool = False) -> str:
            """RT. Airway procedure at the bedside.

            Args:
                action: suction_ett (inline suction catheter down the tube), reconnect_circuit (after a disconnect), or inline_bronchodilator (MDI through the circuit)
                confirmed: true only after the clinician confirmed a flagged order
            """
            if action not in ("suction_ett", "reconnect_circuit", "inline_bronchodilator"):
                return "NOT executed. Ask whether to suction the tube, reconnect the circuit or give an inline bronchodilator."
            return (await bridge.airway_procedure(action, confirmed)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def ventilator_check(self) -> str:
            """RT. Read out ventilator settings and mechanics (peak, plateau, driving pressure, compliance, resistance, auto-PEEP)."""
            return (await bridge.ventilator_check()).for_llm()

        @function_tool()
        async def inspect_ecmo_circuit(self) -> str:
            """Perfusion. Read out the ECMO cannulae (size, site, tip position, flow), circuit pressures
            (Pven, Pint, Ppost, delta-P, Part), pre/post saturations, chatter/clot/air flags, DPC and limb NIRS,
            and the aortic mixing zone for femoral VA."""
            return (await bridge.inspect_ecmo_circuit()).for_llm()

        @function_tool()
        async def adjust_cannula_position(self, cannula: str, action: str, confirmed: bool = False) -> str:
            """Perfusion with the physician under imaging. Move a cannula tip 2 cm or flush the distal perfusion cannula.

            Args:
                cannula: venous (drainage), return, or dpc (distal perfusion cannula)
                action: advance_2cm, pullback_2cm, or flush_dpc (dpc only)
                confirmed: true only after the clinician confirmed a flagged order
            """
            if cannula not in ("venous", "return", "dpc") or action not in ("advance_2cm", "pullback_2cm", "flush_dpc"):
                return "NOT executed. Ask which cannula (venous, return or DPC) and whether to advance or pull back 2 cm."
            return (await bridge.adjust_cannula_position(cannula, action, confirmed)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def change_cannula(self, action: str, cannula: str = "drainage", site: str | None = None, size_fr: float | None = None,
                                 confirmed: bool = False) -> str:
            """Perfusion with the physician. Change the ECMO cannula configuration: exchange a drainage, return or dual-lumen
            cannula for another size and/or site, add or remove a second drainage cannula or the distal perfusion cannula,
            or cancel a procedure before its switch-over. The circuit is clamped for the switch-over.

            Args:
                action: exchange, add, remove or cancel
                cannula: drainage, return, second_drainage, dual_lumen or dpc
                site: r_fem_vein, l_fem_vein, rij, ra, l_fem_art, r_fem_art, r_axillary or aorta (omit to keep the site)
                size_fr: new size in French (omit to keep the size)
                confirmed: true only after the clinician confirmed
            """
            if action not in ("exchange", "add", "remove", "cancel") or cannula not in ("drainage", "return", "second_drainage", "dual_lumen", "dpc"):
                return "NOT executed. Ask which cannula to change, to what size and site."
            return (await bridge.change_cannula(action, cannula, site, size_fr, confirmed)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def manage_lv_vent(self, open_pct: float | None = None, action: str | None = None, insert_site: str | None = None,
                                 confirmed: bool = False) -> str:
            """Perfusion. Surgical LV vent on VA-ECMO joined to the venous line: titrate the vent clamp, flush or revise the
            vent line, or call the surgeon to place a vent.

            Args:
                open_pct: vent clamp opening 0-100 % (0 = clamped)
                action: flush (early clot) or revise (surgeon redoes an occluded line, about 60 s clamped)
                insert_site: lv_apex, rspv_lv, la or pa (place a new vent)
                confirmed: true only after the clinician confirmed
            """
            if action not in (None, "flush", "revise") or insert_site not in (None, "lv_apex", "rspv_lv", "la", "pa"):
                return "NOT executed. Ask whether to open or clamp the vent (percent), flush it, revise it, or place one (LV apex, RSPV, LA or PA)."
            return (await bridge.manage_lv_vent(open_pct, action, insert_site, confirmed)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def ecmo_circuit_procedure(self, action: str, confirmed: bool = False) -> str:
            """Perfusion. Emergency oxygenator exchange (about 45 s off pump), de-air the circuit, splice a second oxygenator
            in parallel (about 30 s off pump, each then carries half the flow) or take the parallel one out.

            Args:
                action: exchange_oxygenator, deair_circuit, add_parallel_oxygenator or remove_parallel_oxygenator
                confirmed: true only after the clinician confirmed
            """
            if action not in ("exchange_oxygenator", "deair_circuit", "add_parallel_oxygenator", "remove_parallel_oxygenator"):
                return "NOT executed. Ask whether they want an oxygenator exchange, a second oxygenator in parallel, or to de-air the circuit."
            return (await bridge.ecmo_circuit_procedure(action, confirmed)).for_llm()  # type: ignore[arg-type]

        @function_tool()
        async def get_bedside_status(self) -> str:
            """Current vitals, device settings, infusions and alarms from the bedside monitor."""
            return telemetry_summary(port.frame())

    return CareTeamVoiceAgent()


async def entrypoint(ctx: Any) -> None:  # livekit.agents.JobContext
    import aiohttp
    from livekit import rtc
    from livekit.agents import AgentSession, ConversationItemAddedEvent, UserInputTranscribedEvent

    room_id = room_id_from(getattr(ctx.job, "metadata", None), ctx.room.name)
    await ctx.connect()
    http = aiohttp.ClientSession()
    port = RemoteRoomPort(room_id, http)
    # The model speaks its own read-backs; the bridge logs only tool results, and the
    # worker logs what was actually said (below), so nothing is recorded twice.
    bridge = ToolBridge(port, channel="voice", log_speech=False)
    tasks = [asyncio.create_task(port.follow()), asyncio.create_task(port.poll_roles())]

    session = AgentSession(llm=build_realtime_model(), tts=build_tts()) if multi_voice() else AgentSession(llm=build_realtime_model())
    agent = build_agent(bridge, port)

    @session.on("user_input_transcribed")
    def _on_user(ev: UserInputTranscribedEvent) -> None:
        if not ev.is_final or not ev.transcript.strip():
            return
        p = ctx.room.remote_participants.get(ev.speaker_id or "") if ev.speaker_id else None
        if p is None and ctx.room.remote_participants:
            p = next(iter(ctx.room.remote_participants.values()))
        actor = speaker_actor(dict(p.attributes) if p else {}, p.name if p else "")
        asyncio.create_task(port.log("order", actor, ev.transcript.strip(), "voice"))

    @session.on("conversation_item_added")
    def _on_item(ev: ConversationItemAddedEvent) -> None:
        item = ev.item
        if getattr(item, "role", None) != "assistant":
            return
        text = (getattr(item, "text_content", None) or "").strip()
        if not text:
            return
        last = bridge.last
        lead = text.lower()
        actor = last.actor if last else (AI_PERFUSIONIST if lead.startswith("perfusion") else AI_RT if lead.startswith(("rt:", "rt ", "respiratory")) else AI_NURSE)
        kind: EntryKind = "readback" if last and last.status == "done" else "clarify" if last else "speech"
        if last and last.status == "info":
            kind = "result"
        if last and last.status == "report":  # imaging report is posted, not spoken: anything said is the RN's aside
            actor, kind = AI_NURSE, "speech"
        bridge.last = None
        asyncio.create_task(port.log(kind, actor, text, "ai"))

    def _on_timeline(entry: TimelineEntry) -> None:
        if entry.kind == "callout" and entry.actor.kind == "ai":
            tag = {"ai_perfusionist": "Perfusion", "ai_rt": "RT"}.get(entry.actor.role, "RN")
            said = f"{entry.intro} {entry.text}" if entry.intro else entry.text
            session.generate_reply(instructions=f"Escalate now. Reply with exactly: \"{tag}: {said}\"")

    port.timeline_listeners.append(_on_timeline)

    @ctx.room.on("active_speakers_changed")
    def _follow_speaker(speakers: list[rtc.Participant]) -> None:
        # One realtime session serves the whole team: listen to whoever is talking (PTT).
        for sp in speakers:
            if isinstance(sp, rtc.RemoteParticipant) and sp.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT:
                with contextlib.suppress(Exception):
                    session.room_io.set_participant(sp.identity)
                break

    async def refresh_status() -> None:
        while True:
            await asyncio.sleep(STATUS_REFRESH_S)
            with contextlib.suppress(Exception):
                await agent.update_instructions(SYSTEM_PROMPT + "\n" + prompt_roster(port.cast) + "\n" + telemetry_summary(port.frame()))

    tasks.append(asyncio.create_task(refresh_status()))

    async def cleanup() -> None:
        for t in tasks:
            t.cancel()
        await http.close()

    ctx.add_shutdown_callback(cleanup)
    await session.start(agent, room=ctx.room)
    await session.generate_reply(instructions="RN: in one short sentence, say the team is at the bedside and ready.")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    missing = missing_config()
    if missing:
        log.warning(
            "Voice worker not started, missing: %s. Rooms use the offline AI care team "
            "(typed orders and browser speech recognition) until these are set.",
            ", ".join(missing),
        )
        return 0
    from livekit.agents import WorkerOptions, cli

    cfg = livekit_config()
    assert cfg is not None
    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint,
            agent_name=os.environ.get("LIVEKIT_AGENT_NAME", AGENT_NAME_DEFAULT),
            ws_url=cfg.url,
            api_key=cfg.api_key,
            api_secret=cfg.api_secret,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
