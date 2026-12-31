# MCS Simulation Lab

Browser-based, multiplayer Mechanical Circulatory Support simulator for CICU team training.
See [CLAUDE.md](CLAUDE.md) for the full architecture and clinical specification.

## Status

- **Step 1:** hemodynamic engine + physiology tests.
- **Step 2:** deterministic 30 Hz room runner, Redis Pub/Sub, WebSocket telemetry and bedside commands;
  browser cockpit with bedside monitor, Impella, VA-ECMO, IABP and LVAD consoles.
- **Vertical prototype:** live schematic echo (TEE ME long axis / PLAX), point-of-care blood gas,
  ventilator FiO2/PEEP, V-AV conversion, and five preset problem states, started from the main menu
  (VA-ECMO LV distension, Impella suction, Harlequin, IABP timing error & helium leak, HeartMate 3 low flow).
- **All five MCS modalities:** VA/VV-ECMO, Impella CP/5.5, IABP and durable LVAD (see "IABP and LVAD" below).
- **AI voice team:** AI Perfusionist + AI Bedside RN with closed-loop read-back, safety pushback,
  proactive escalation and a timestamped order/event transcript (see "AI voice team" below).
- **Debrief:** session event log, deterministic latency metrics, rubric checklist and counterfactual replay
  (`POST /api/sessions/{id}/debrief`), with an optional LLM narrative.
- **Scenario authoring:** strict `ScenarioDefinition` schema, physics dry-run validator and an LLM
  scenario generator CLI with Zero-PHI scrubbing (see "Authoring scenarios" below).
- **Continuing education (`/cme`, `backend/app/cme/`):** every case (except the sandbox) as a CME/CE
  activity: objectives, gaps, competencies, disclosures, pre/post test, evaluation, time on task, credit claim,
  certificates, coordinator page (`/cme/admin`) with content review and PARS / outcomes exports. Credit stays off
  until an accredited provider approves the activity; see [docs/cme-readiness.md](docs/cme-readiness.md).
  Set `CME_ADMIN_TOKEN` to lock the coordinator page.
- **Not started:** Step 3 multi-user RBAC and fluoroscopy.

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

Open http://localhost:3000: the landing page links to the case library (`/cases`) the device physiology page for trainees (`/devices`, anatomical illustrations rendered by `tools/device-art`, charts recorded from the engine with `cd backend && python -m app.engine.device_snapshots`) and the end-user guide (`/guide`). Pick a case, read the briefing and press Begin case. Behind a TLS-intercepting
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
`adjust_ecmo_settings`, `adjust_impella_settings`, `adjust_iabp_settings`, `adjust_hm3_settings`,
`administer_fluid_bolus`, `titrate_infusion`, `request_diagnostic_update`. Every call is reviewed against live telemetry (`guardrails.py`):
clear orders are read back and executed; ambiguous orders ("turn up the pressor", "give some
fluid") get a question quoting current values; risky ones (clamping without a wean, a bolus with
PCWP > 22 or a closed aortic valve, P-level up during suction, big jumps, high doses) wait for
"yes / confirm". A critical alarm left unaddressed for 20 s of sim time (Impella suction, aortic
valve closed / LV distension, IABP helium leak, MAP < 50) triggers a spoken callout (`escalation.py`).
Orders, read-backs, executed actions, results and callouts all go on the room timeline
(Redis `mcs:room:{room_id}:timeline`, `GET /api/rooms/{room_id}/timeline`) for the debrief.

The cockpit's **team panel** (docked on the right, hides to a slim rail) has push-to-talk (hold Space), an open-mic toggle, a live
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
| `circulation.py` | Closed-loop 8-compartment circulation; time-varying elastance LV/RV and atria (atrial kick timed to the P wave, lost in AF, AV dissociation with cannon a waves in complete heart block / VT); CVP trace with a and v waves and x / y descents; valves; bronchial flow; tamponade |
| `pulse_wrapper.py` | Physiology backend interface. Kitware Pulse is not pip-installable, so the lumped model sits behind this interface; a Pulse adapter can be added later |
| `mcs_coupling.py` | Couples devices to the circulation each 0.5 ms step, computes beat metrics, alarms, telemetry frames, applies commands |
| `oxygenation.py` | O2/CO2 balance: lung shunt, VA mixing (Harlequin), VV recirculation, sweep-dependent CO2 clearance |
| `labs_and_oxygenation.py` | Closed-loop lab engine: DO2I / VO2I / O2ER from total (native + pump) flow, Hb as an amount in the circulating volume (bleeding, dilution, transfusion, transcapillary refill) fed back into O2 content and lactate; gases by site (right/left radial, femoral, PA, pre/post oxygenator); CBC, coags (heparin anti-Xa, bivalirudin, dilution, HIT), haemolysis (Impella suction, ECMO drainage < -80 mmHg, LVAD thrombus) and end-organ markers. Point-of-care panels result at once, central-lab panels after 1-2 min unless stat. Haemolysis, anticoagulant levels, creatinine and transaminases run on a compressed time scale so they move within a drill; the constants are teaching approximations, not validated pharmacokinetics. |
| `devices/va_vv_ecmo.py` (cannulae) | Cannula set per configuration (VA femoral / central / axillary, V-AV, VV femoral-jugular, VV dual lumen): resistance scales with (reference / Fr)^4, so an undersized drainage cannula caps flow with P_ven below -85 mmHg (chatter); VV recirculation from tip-to-tip separation; distal perfusion cannula and cannulated-leg NIRS (below 45% with a >= 19 Fr femoral arterial cannula and no patent DPC); aortic mixing zone from the native share of flow; oxygenator exchange (45 s off pump) and air lock. Telemetry `ecmo.circuit`; frontend `imaging/EcmoCircuitAndCannulaMap.tsx`; voice tools `inspect_ecmo_circuit`, `adjust_cannula_position`, `ecmo_circuit_procedure`. Teaching approximations, not manufacturer data. |
| `ventilator.py` | Single-compartment lung on a ventilator: volume or pressure control, set Vt / P insp, rate, Ti (I:E), PEEP, FiO2, ETT size (flow-dependent tube resistance) and automatic tube compensation. Each steady breath gives peak, plateau, mean pressure, total and intrinsic PEEP, driving pressure, Vte, minute ventilation, static and dynamic compliance, resistance and calculated tracheal pressure, plus Paw / flow / volume waveforms. Changes from the scenario's starting settings feed alveolar ventilation (PaCO2), PEEP recruitment, pleural pressure around the heart (venous return, LV afterload) and PVR. Faults `vent_disconnect`, `ett_obstruction`, `bronchospasm`. Teaching approximations. |
| `devices/va_vv_ecmo.py` | Centrifugal pump H-Q curve, cannula and membrane losses, venous collapse, membrane clotting, recirculation |
| `devices/impella.py` | CP / 5.5 H-Q curves by P-level, inlet suction, motor current, placement signal, purge system; also the right-sided Impella RP (RA → PA: suction from RA under-filling, PA placement signal that turns RV-shaped when the outlet falls back into the RV) |
| `devices/temporary_vad.py` | Temporary centrifugal VAD: RVAD (RA → PA, generic `RVAD_Dual_Lumen` cannula) and LVAD (left atrium or LV apex → aorta), alone or as a BiVAD. Flat H-Q curve, inflow chatter / very negative inlet pressure when the chamber empties, non-occlusive backflow on power failure, hand crank, circuit thrombus, RVAD outflow migration into the RV. Optional oxygenator in the RVAD circuit (oxy-RVAD): sweep and FdO2 control PA blood O2 and CO2 (VV physiology, no recirculation), membrane clot raises delta-P, sweep failure, 45 s oxygenator exchange. LA drainage leaves the LV static (aortic valve closed). `relieve_tamponade` models a bedside re-exploration (60 s set-up). Consoles `consoles/TemporaryVadConsole.tsx` and `ImpellaConsole device="impella_rp"`; voice tool `adjust_temporary_vad`; presets 6 and 7. Teaching approximations, not manufacturer data. |
| `devices/iabp.py` | Balloon volume displacement timed to the dicrotic notch and systolic upstroke, 1:1-1:3, ECG/pressure trigger, augmentation volume, timing offsets, waveform landmarks, helium leak / gas loss |
| `devices/heartmate3.py` | HM3 H-Q curve, artificial pulse, PI and PI events, power, suction response, graft twist, thrombosis, driveline/battery, speed ramp study |
| `pharmacology.py` | Norepinephrine and dobutamine infusions with ~1 min onset, Emax effects on SVR, contractility, HR, venous tone |
| `sim_runner.py` | 30 Hz deterministic room runner, command log/replay, WebSocket fan-out, Redis publishing |
| `scenario_loader.py` / `expressions.py` | ScenarioDefinition → engine mapping, timed/conditional scenario events, 60 s physics dry run, safe condition parser |
| `patients.py` | Virtual patient presets (healthy, cardiogenic shock, LV failure, advanced HF, ARDS) |

Device and patient constants are approximations chosen to give clinically plausible behaviour;
they are not manufacturer data and need clinical review.

## Authoring scenarios

Scenario files live in `backend/app/scenarios/*.json`. Two formats load side by side:

* **`ScenarioDefinition`** (`backend/app/models/scenario.py`), the authoring format: synthetic
  patient in clinical units (HR, LVEF/RVEF %, SVR/PVR in dyn·s·cm⁻⁵, total blood volume, rhythm,
  lung compliance, shunt, FiO₂/PEEP, lactate, HCO₃), devices as set up at the bedside (VA-ECMO with
  femoral / axillary / central return, VV-ECMO with recirculation, Impella with position and purge
  pressure, IABP ratio and timing, HeartMate 3 speed and graft obstruction, drips), timed or
  conditional events (`"trigger_condition": "map > 75"`) with parameter changes (`set` / `add` /
  `percent`) and an optional AI nurse or perfusionist callout, the T+00:00 handoff read by the AI
  nurse, and a rubric of critical actions whose `success_condition` is graded on the session log by
  the debrief (`action('set_impella', p_level__gte=4)`, `diagnostic('abg')`, `breach('map_low')`,
  `said('oxygenator')`, trend variables such as `spo2 < 90`). Conditions use a whitelist parser,
  never `eval`. Example: `vv_ards_membrane_failure.json`.
* The older engine-unit format (`preset` + `overrides` + `events` with raw commands), used by the
  built-in scenarios.

`backend/app/engine/scenario_loader.py` maps a definition onto engine parameters (EF to elastance via
tables measured on this engine, 1 mmHg·s/mL = 1333 dyn·s·cm⁻⁵), fires its events while a room runs,
and `validate_scenario_physics()` runs an accelerated 60 s headless dry run that rejects a scenario
when the state goes non-finite, MAP ≤ 0, or SpO₂ is outside 20-100 % at T+00:05.

**Generate a scenario from a vignette** (needs `ANTHROPIC_API_KEY`, or `GEMINI_API_KEY`, in the repo `.env`):

```bash
python backend/scripts/generate_scenario.py \
  --vignette "62M anterior STEMI, cardiogenic shock on femoral VA-ECMO, LV distending, PCWP 30" \
  --difficulty senior_fellow          # junior_fellow | senior_fellow | multidisciplinary_crisis
python backend/scripts/generate_scenario.py --file vignette.txt --difficulty multidisciplinary_crisis
```

The script removes likely PHI (names after titles, DOB and dates, MRN and other record numbers, phone,
e-mail, ages over 89) before anything is sent and warns about it (`--strict-phi` refuses instead),
asks the model for JSON matching `ScenarioDefinition.model_json_schema()`, validates the schema and
the physics, sends any errors back for **one** self-correction pass, and saves
`backend/app/scenarios/{scenario_id}.json`. `GET /api/scenarios` re-reads the folder on every call,
so the new scenario appears in the header Scenario Selector on the next page load. Other flags:
`--dry-run` (print, don't save), `--provider claude|gemini`, `--model`, `--overwrite`. Models default
to `SCENARIO_CLAUDE_MODEL=claude-sonnet-5-5` and `SCENARIO_GEMINI_MODEL=gemini-2.5-pro`. Without a key
the script exits with a message; the tests run the whole pipeline with a mocked LLM.

Mapping limits: EF tables are measured at reference loading, so the monitor's EF then follows preload
and afterload; lung compliance only sets the ventilator's plateau pressure.

## IABP and LVAD

**IABP console:** assist ratio 1:1 / 1:2 / 1:3, ECG or pressure trigger, augmentation volume 10-100 %,
inflation and deflation sliders (±100 ms around the dicrotic notch and the systolic upstroke) and
I / D markers with the balloon-assisted interval shaded on the arterial trace. Readouts: unassisted
systole, augmented diastole, assisted (BAEDP) and unassisted end-diastole (each its own tile; blank at 1:1,
where no beat is unassisted), assisted systole, MAP,
helium. Faults: helium leak (the console stops pumping on gas loss and cannot restart until the
balloon is removed), ECG trigger loss (switch to pressure trigger), no pressure trigger without a
pulse. The console never names a timing error; the timing ground truth is used only by the debrief.

**LVAD console:** flow, speed, PI, power, flow and motor-power traces (artificial pulse every 2 s),
speed / low speed limit / low-flow alarm programming behind a confirm step, driveline and controller
panel (driveline, mains/batteries, battery %), and an echo-guided **speed ramp study** (4800 → 6200 rpm,
200 rpm steps, 12 s each in the simulator) that records flow, PI, power, MAP, LVEDD, aortic valve
opening and septal position, stops on suction and returns to the programmed speed. Alarms: driveline
disconnected and low flow (red); suction, PI event, high power, low battery (yellow).

With a balloon in place the arterial trace is the catheter's central aortic pressure: one clean systolic
peak, a sharp notch, an augmented peak above systole that slopes down, and an assisted end-diastole below
the unassisted one. The five console landmarks are read off that same trace.

Known model limits: early deflation leaves a flat shelf before the next beat and loses only part of the
afterload reduction; an outflow graft twist is modelled with
high, erratic power as CLAUDE.md asks, although a pure outflow obstruction usually lowers power in
practice.
