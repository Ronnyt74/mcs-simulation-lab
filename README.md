# MCS Simulation Lab

Browser-based, multiplayer Mechanical Circulatory Support simulator for CICU team training.
See [CLAUDE.md](CLAUDE.md) for the full architecture and clinical specification.

## Status

**Step 1 (this PR): hemodynamic engine + physiology tests.** Steps 2 (WebSocket broadcaster,
bedside monitor, consoles) and 3 (multiplayer, imaging, AI voice/debrief) are not started.

## Run the tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest
```

The engine runs ~60x faster than real time on one CPU core, so the full suite takes under a minute.

## Run the backend + Redis

```bash
docker compose up --build
curl localhost:8000/health
```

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
| `patients.py` | Synthetic patient presets (healthy, cardiogenic shock, LV failure, advanced HF, ARDS) |

Device and patient constants are approximations chosen to give clinically plausible behaviour;
they are not manufacturer data and need clinical review.
