# MCS Simulation Lab

Browser-based, multiplayer Mechanical Circulatory Support simulator for CICU team training.
See [CLAUDE.md](CLAUDE.md) for the full architecture and clinical specification.

## Status

- **Step 1:** hemodynamic engine + physiology tests.
- **Step 2:** deterministic 30 Hz room runner, Redis Pub/Sub, WebSocket telemetry and bedside commands;
  browser cockpit with bedside monitor, Impella, VA-ECMO, IABP and LVAD consoles.
- **Vertical prototype:** live schematic echo (TEE ME long axis / PLAX), point-of-care blood gas,
  ventilator FiO2/PEEP, V-AV conversion, and a preset bar with three one-click problem states.
- **AI voice team:** AI Perfusionist + AI Bedside RN with closed-loop read-back, safety pushback,
  proactive escalation and a timestamped order/event transcript (see "AI voice team" below).
- **Not started:** Step 3 multi-user RBAC, fluoroscopy and the debrief evaluator.

## Run the tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest
```

The engine runs ~60x faster than real time on one CPU core, so the full suite takes under a minute.

## Run the whole stack

```bash
docker compose up --build        # Redis + backend :8000 + frontend :3000
curl localhost:8000/health
```

Open http://localhost:3000 and pick a preset from the bar at the top. Behind a TLS-intercepting
corporate proxy, the image builds need that proxy's CA certificate (pip / npm), otherwise package
downloads fail.

## WebSocket protocol (`/ws/room/{room_id}?scenario=ecpella_shock`)

Server to client, in order: one `welcome`, then `tick` messages at 30 Hz (`SimTick` in
`backend/app/models/telemetry.py`). Each tick carries the waveform samples since the previous
tick (ECG, ABP, PAP, CVP, LV pressure, Impella placement signal and motor current at 125 Hz),
monitor numerics, ECMO / Impella / IABP / HM3 console readouts, running infusions and alarms.

Client to server: `{"request_id": "abc", "command": {"type": "set_ecmo", "rpm": 3500}}`.
The reply is an `ack` (with the tick it took effect) or an `error`. Command types
(`backend/app/models/commands.py`): `set_ecmo`, `insert_impella`, `set_impella` (P-level,
position), `set_impella_purge` (flush, replace_cassette, dextrose_percent), `administer_bolus`,
`set_infusion` (`rate` in the drug's unit: norepinephrine 0-1, dobutamine 0-20, epinephrine 0-0.5
mcg/kg/min; vasopressin 0-0.1 units/min; heparin 0-40 units/kg/hr), `set_iabp`, `set_heartmate3`,
`remove_device`, `draw_abg` (the ack carries the blood gas), `set_ecmo.venous_return_fraction` (V-AV),
`set_patient.ventilator_fio2` / `peep`, plus instructor commands `set_patient`, `give_volume`, `inject_fault`.

Commands may carry `"actor": {"name": "...", "role": "nurse"}` for the timeline. Timeline entries
arrive as `{"type": "timeline", "entry": {...}}` and the `welcome` carries recent history.

Every tick is also published to Redis channel `mcs:room:{room_id}:tick`, and applied commands to
`mcs:room:{room_id}:events`, when `REDIS_URL` is set. A room is fully reproducible from its
scenario and command log (`SimRunner.replay`).

## AI voice team (`backend/app/ai/`, `frontend/src/components/comms/`)

Two AI team members fill unstaffed roles: the **AI Perfusionist** (ECMO RPM, sweep, FdO2, clamping,
circuit checks) and the **AI Bedside RN** (drips, boluses, Impella P-level / reposition / purge,
blood gases, echo relay). Their tools (`tools.py`) are deterministic simulator calls:
`adjust_ecmo_settings`, `adjust_impella_settings`, `administer_fluid_bolus`, `titrate_infusion`,
`request_diagnostic_update`. Every call is reviewed against live telemetry (`guardrails.py`):
clear orders are read back and executed; ambiguous orders ("turn up the pressor", "give some
fluid") get a question quoting current values; risky ones (clamping without a wean, a bolus with
PCWP > 22 or a closed aortic valve, P-level up during suction, big jumps, high doses) wait for
"yes / confirm". A critical alarm left unaddressed for 20 s of sim time (Impella suction, aortic
valve closed / LV distension, IABP helium leak, MAP < 50) triggers a spoken callout (`escalation.py`).
Orders, read-backs, executed actions, results and callouts all go on the room timeline
(Redis `mcs:room:{room_id}:timeline`, `GET /api/rooms/{room_id}/timeline`) for the debrief.

The cockpit's bottom **comms bar** has push-to-talk (hold Space), an open-mic toggle, a live
speech visualiser per AI team member, a typed-order box, the scrolling transcript and switches to
hand a role to a person (`PUT /api/rooms/{room_id}/ai-roles`).

Two voice modes:

| Mode | When | How |
| --- | --- | --- |
| **Offline** (default) | no LiveKit keys | Browser speech recognition (Chrome/Edge) and typed orders go to `POST /api/rooms/{room_id}/orders`, interpreted by a deterministic order parser (`orders.py`, `agent_core.py`). AI replies are spoken with the browser's text-to-speech. |
| **LiveKit** | keys in `.env` | `POST /api/livekit/token` signs a join token for LiveKit room `room_{room_id}` and dispatches the `voice-worker` (`voice_agent.py`): a LiveKit Agent with OpenAI Realtime (or Gemini Live) that hears the team, reads telemetry from Redis, calls the same tools and speaks the escalation callouts. |

Keys go in a `.env` file at the repo root (copy `.env.example`; never commit it):

| Variable | Used by | Notes |
| --- | --- | --- |
| `LIVEKIT_URL` | backend, voice-worker | e.g. `wss://<project>.livekit.cloud` |
| `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | backend (signs tokens), voice-worker | LiveKit Cloud project keys or a self-hosted server |
| `OPENAI_API_KEY` | voice-worker | OpenAI Realtime (preferred if both are set); optional `OPENAI_REALTIME_MODEL`, `OPENAI_REALTIME_VOICE` |
| `GEMINI_API_KEY` | voice-worker | Gemini Live; optional `GEMINI_LIVE_MODEL`, `GEMINI_VOICE` |

`docker compose up --build` also builds the `voice-worker`; without keys it logs what is missing
and exits, and the offline mode is used.

## Engine overview (`backend/app/engine/`)

| File | What it does |
|---|---|
| `circulation.py` | Closed-loop 6-compartment circulation; time-varying elastance LV/RV; valves; bronchial flow; tamponade |
| `pulse_wrapper.py` | Physiology backend interface. Kitware Pulse is not pip-installable, so the lumped model sits behind this interface; a Pulse adapter can be added later |
| `mcs_coupling.py` | Couples devices to the circulation each 0.5 ms step, computes beat metrics, alarms, telemetry frames, applies commands |
| `oxygenation.py` | O2/CO2 balance: lung shunt, VA mixing (Harlequin), VV recirculation, sweep-dependent CO2 clearance |
| `devices/va_vv_ecmo.py` | Centrifugal pump H-Q curve, cannula and membrane losses, venous collapse, membrane clotting, recirculation |
| `devices/impella.py` | CP / 5.5 H-Q curves by P-level, inlet suction, motor current, placement signal, purge system |
| `devices/iabp.py` | Balloon volume displacement timed to the dicrotic notch, 1:1-1:3, timing offsets, helium leak |
| `devices/heartmate3.py` | HM3 H-Q curve, artificial pulse, PI, power, suction response, graft twist, thrombosis |
| `pharmacology.py` | Norepinephrine and dobutamine infusions with ~1 min onset, Emax effects on SVR, contractility, HR, venous tone |
| `sim_runner.py` | 30 Hz deterministic room runner, command log/replay, WebSocket fan-out, Redis publishing |
| `patients.py` | Synthetic patient presets (healthy, cardiogenic shock, LV failure, advanced HF, ARDS) |

Device and patient constants are approximations chosen to give clinically plausible behaviour;
they are not manufacturer data and need clinical review.
