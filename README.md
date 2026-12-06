# MCS Simulation Lab

Browser-based, multiplayer Mechanical Circulatory Support simulator for CICU team training.
See [CLAUDE.md](CLAUDE.md) for the full architecture and clinical specification.

## Status

- **Step 1:** hemodynamic engine + physiology tests.
- **Step 2:** deterministic 30 Hz room runner, Redis Pub/Sub, WebSocket telemetry and bedside commands;
  browser cockpit with bedside monitor, Impella, VA-ECMO, IABP and LVAD consoles.
- **Vertical prototype:** live schematic echo (TEE ME long axis / PLAX), point-of-care blood gas,
  ventilator FiO2/PEEP, V-AV conversion, and a preset bar with three one-click problem states.
- **Not started:** Step 3 multi-user RBAC, fluoroscopy, AI voice role-play and debriefing.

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
`set_infusion` (norepinephrine 0-1, dobutamine 0-20 mcg/kg/min), `set_iabp`, `set_heartmate3`,
`remove_device`, `draw_abg` (the ack carries the blood gas), `set_ecmo.venous_return_fraction` (V-AV),
`set_patient.ventilator_fio2` / `peep`, plus instructor commands `set_patient`, `give_volume`, `inject_fault`.

Every tick is also published to Redis channel `mcs:room:{room_id}:tick`, and applied commands to
`mcs:room:{room_id}:events`, when `REDIS_URL` is set. A room is fully reproducible from its
scenario and command log (`SimRunner.replay`).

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
