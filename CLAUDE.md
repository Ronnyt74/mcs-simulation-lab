# CLAUDE.md — Multiplayer Mechanical Circulatory Support (MCS) Simulation Platform

## 1. Project Overview & Core Mission
You are building a **cloud-hosted, browser-accessible, multiplayer Mechanical Circulatory Support (MCS) virtual simulation lab**. 
The platform trains multidisciplinary Cardiac ICU (CICU) teams—**Attendings, Fellows, Advanced Practice Providers (APPs), ICU Nurses, and Perfusionists**—on complex hemodynamic crises involving **VA-ECMO, VV-ECMO, Impella (CP / 5.5), Intra-Aortic Balloon Pump (IABP), and Durable LVADs (HeartMate 3)**.

**Core Architectural Mandate:**
- Never use static "choose-your-own-adventure" branching trees for patient physiology. All vital signs, waveforms, and device parameters must be driven by a **continuous, closed-loop mathematical hemodynamic engine** coupled with device-specific flow-pressure physics.
- Maintain strict **Zero-PHI** compliance. All patient scenarios use synthetic identities.

---

## 2. Monorepo Directory Structure
Maintain this exact separation of concerns across the repository:

```text
/
├── CLAUDE.md                  # Architectural & clinical specification (this file)
├── docker-compose.yml         # Local orchestration (Backend, Frontend, Redis)
├── backend/                   # Python 3.11+ FastAPI + Physiology Coupling Engine
│   ├── app/
│   │   ├── main.py            # FastAPI entrypoint & WebSocket room manager
│   │   ├── engine/
│   │   │   ├── pulse_wrapper.py    # Kitware Pulse Physiology Engine integration
│   │   │   ├── mcs_coupling.py     # Multi-device hemodynamic coupling equations
│   │   │   └── devices/            # Device-specific mathematical models
│   │   │       ├── va_vv_ecmo.py
│   │   │       ├── impella.py
│   │   │       ├── iabp.py
│   │   │       └── heartmate3.py
│   │   ├── scenarios/         # JSON/YAML clinical scenario initial states & triggers
│   │   ├── ai/
│   │   │   ├── voice_agent.py # LiveKit + Realtime Voice clinical role-play prompts
│   │   │   └── debriefer.py   # Post-session ELSO/ISHLT rubric evaluator
│   │   └── models/            # Pydantic schemas for telemetry & state mutations
│   └── tests/                 # Pytest physiological unit & coupling sanity tests
└── frontend/                  # Next.js 14+ (App Router) + TypeScript + Tailwind
    ├── src/
    │   ├── app/               # Lobby, Role Selection, and Active Simulation Room
    │   ├── components/
    │   │   ├── monitors/      # 60Hz HTML5 Canvas ICU bedside monitor (ABP, PAP, CVP, SpO2)
    │   │   ├── consoles/      # Interactive replicas (AIC, Cardiohelp, Cardiosave, HM3)
    │   │   ├── imaging/       # Dynamic TEE/TTE & Fluoroscopy viewport controller
    │   │   └── comms/         # LiveKit WebRTC voice & closed-loop order log
    │   ├── hooks/             # WebSocket telemetry sync & role-permission hooks
    │   └── store/             # Zustand state store synced with backend Redis ticks
```

---

## 3. Clinical & Physiological Coupling Rules (Strict Validation)
Whenever writing or modifying `backend/app/engine/`, enforce these physiological relationships:

### A. VA-ECMO & ECPELLA Coupling (`va_vv_ecmo.py` + `impella.py`)
1. **Retrograde Arterial Flow & Afterload:** Increasing VA-ECMO RPM/flow increases mean arterial pressure (MAP) and LV afterload. Without adequate LV contractility or venting, LV end-diastolic pressure (LVEDP) and PCWP must rise, arterial pulse pressure must narrow (< 10–15 mmHg), and aortic valve opening duration must decrease until complete closure (triggering stasis/smoke on TEE).
2. **LV Venting (ECPELLA):** Activating or increasing Impella P-levels (P1–P9) concurrently with VA-ECMO must unload the LV—reducing LVEDP/PCWP, restoring pulmonary venous drainage, and increasing total systemic flow while decreasing native arterial pulsatility if completely unloaded.
3. **Harlequin (North-South) Syndrome:** When native LV recovers contractility in the setting of severe respiratory failure (poor pulmonary oxygenation) and femoral VA-ECMO, upper-body/right-radial SpO₂ and PaO₂ must drop relative to lower-body femoral arterial oxygenation.

### B. VV-ECMO Dynamics (`va_vv_ecmo.py`)
1. **Oxygenation & Sweep Gas:** Arterial oxygenation (SaO₂) is governed by the ratio of ECMO blood flow to native cardiac output ($Q_{ECMO} / Q_{native}$). PaCO₂ is inversely proportional to sweep gas flow rate (L/min).
2. **Recirculation:** Excessive pump RPM relative to venous return or malpositioned cannulae increases venous saturation ($S_{pre}O_2$) while dropping patient SaO₂.
3. **Membrane Failure:** Elevated transmembrane pressure gradient ($\Delta P = P_{pre} - P_{post} > 50\text{ mmHg}$) degrades oxygen transfer efficiency.

### C. Impella CP / 5.5 Mechanics (`impella.py`)
1. **Waveforms & Signals:** Render real-time Placement Signal (aortic pressure waveform on CP/5.5 + LV pressure waveform on SmartAssist) and Motor Current (pulsatile during normal native contraction; flattened during severe LV failure or complete unloading).
2. **Suction Events:** Triggered by hypovolemia, RV failure, tamponade, or inlet malposition against the papillary muscle/septum. Must drop flow, flatten/spike motor current, and trigger a `"Suction"` alarm until P-level is reduced, volume/inotropes are given, or position is corrected.
3. **Purge System:** Track purge flow (2–30 mL/hr) and purge pressure (300–1100 mmHg). High purge pressure (> 1100 mmHg) or blocked purge triggers escalating alarms.

### D. Intra-Aortic Balloon Pump (`iabp.py`)
1. **Timing Landmarks:** Inflation must occur at the dicrotic notch (aortic valve closure); deflation must occur immediately prior to systolic upstroke.
2. **Timing Errors:** Explicitly model waveform distortions for **Early Inflation** (premature aortic valve closure, elevated LVEDP), **Late Inflation** (blunted diastolic augmentation), **Early Deflation** (loss of afterload reduction, retrograde coronary flow), and **Late Deflation** (increased afterload, elevated assisted systole).
3. **Helium Leak:** Trigger high-priority alarm, drop augmentation plateau, and require immediate removal/escalation.

### E. Durable LVAD — HeartMate 3 (`heartmate3.py`)
1. **HQ Curve & Parameters:** Display Speed (RPM, typical 4800–6200), Estimated Flow (L/min), Pulsatility Index (PI, typical 2.0–5.0), and Power (Watts, typical 3.5–6.5W).
2. **Low-Flow & Suction:** Low preload (RV failure, hypovolemia, tamponade) drops Flow and PI; acute suction causes sudden speed drops (artificial pulse wash cycle interruption) and low-flow alarms.
3. **Outflow Graft Twist / Thrombosis:** Causes progressive drop in Flow and PI with abnormally high or erratic Power spikes.

---

## 4. Multiplayer & Role-Based Access Control (RBAC)
Every simulation room supports up to **8 concurrent users** synchronized via Redis Pub/Sub and WebSockets at **30 Hz** telemetry broadcast:
- **Attending / Fellow:** Full diagnostic access (TEE/TTE, fluoroscopy, ABGs, Swan-Ganz), medication orders, cannulation/escalation triggers, and debrief override.
- **Perfusionist:** Direct control over ECMO console (RPM, sweep gas, FiO₂, clamp/de-air actions) and intraoperative/hybrid pump coordination.
- **ICU Nurse / APP:** Direct control over bedside IV infusions (vasopressors, inotropes, heparin/bivalirudin), Impella purge cassette management, IABP console timing/ratio, and HeartMate 3 controller checks.
- **AI Role-Play Fallback:** Any unstaffed clinical role is automatically assigned to a LiveKit WebRTC AI voice agent constrained by clinical guardrails (never invent fictitious drug doses or override physics).

---

## 5. Coding Standards & Development Workflow
1. **Backend (Python/FastAPI):**
   - Use strict type hints and Pydantic v2 models for all WebSocket payloads.
   - Keep simulation tick math deterministic and unit-tested (`pytest`). Every physiological PR must include tests verifying hemodynamic conservation (e.g., increasing afterload without changing contractility decreases stroke volume).
2. **Frontend (Next.js/TypeScript):**
   - Render all real-time physiological waveforms (ECG, ABP, PAP, CVP, Impella Motor Current, IABP Balloon Pressure) using **HTML5 `<canvas>` with `requestAnimationFrame`**—never use heavy DOM/SVG chart libraries for 60Hz streaming waveforms.
   - Replicate authentic alarm colors (Red = High Priority/Critical, Yellow = Advisory) and auditory alarm cues (toggleable mute button required).
3. **Incremental Build Order:**
   - **Step 1:** Build the standalone Python hemodynamic engine + unit tests.
   - **Step 2:** Build WebSocket state broadcaster + single-player browser bedside monitor & Impella/ECMO console.
   - **Step 3:** Add multi-user room sync, role-based UI views, dynamic imaging viewports, and AI voice/debriefing endpoints.
