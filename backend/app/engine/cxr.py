"""Portable chest X-ray: radiographic findings derived from the live physiology and the devices in place.

The engine does not render pixels. It decides what a film taken now would show (heart size and shape,
pulmonary oedema, ARDS opacities, effusions, every line, tube and device with its tip position), and
the browser draws a radiograph from those findings (components/imaging/ChestXray.tsx). A film is a
snapshot: it is captured when the portable machine shoots and resulted after ``CXR_TURNAROUND_S``.

Teaching simplifications (flagged): oedema follows the left atrial pressure with a radiographic lag of
a few minutes; effusions follow venous congestion and positive fluid balance; device tips are placed
at their intended landmark, offset by the modelled malposition (ECMO cannula depth, microaxial pump position).
Chest drains (mediastinal, pericardial, pleural) are drawn where the scenario or the team placed them;
a pleural drain empties most of the effusion on its side. There is no pneumothorax model yet.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from app.models.telemetry import CXRDevice, CXRFindings

if TYPE_CHECKING:  # pragma: no cover
    from app.engine.mcs_coupling import MCSSimulation

CXR_TURNAROUND_S = 60.0  # portable film shot, processed and on PACS
OEDEMA_TAU_S = 240.0  # radiographic lag behind the left atrial pressure


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return min(hi, max(lo, x))


class CXRTracker:
    """Slow radiographic state (oedema lags the PCWP), updated once per beat."""

    def __init__(self) -> None:
        self.oedema: float | None = None  # 0-3 grade

    def update(self, sim: "MCSSimulation", dt: float) -> None:
        h = sim.hemodynamics
        if h is None:
            return
        target = _clamp((h.pcwp - 15.0) / 5.0, 0.0, 3.0)
        if self.oedema is None:
            self.oedema = target
        else:
            self.oedema += (target - self.oedema) * (1.0 - math.exp(-dt / OEDEMA_TAU_S))


def _devices(sim: "MCSSimulation") -> list[CXRDevice]:
    out: list[CXRDevice] = []
    rij_used = False
    if sim.vent.intubated:
        out.append(CXRDevice(kind="ett", label="Endotracheal tube", tip="4 cm above the carina", ok=True))
    e = sim.ecmo
    if e is not None:
        c = e.cannulae
        d, r = c.drainage, c.ret
        cfg = c.configuration
        if cfg == "VV_Dual_Lumen":
            rij_used = True
            off = d.depth_offset_cm
            ok = abs(off) < 3.0
            tip = "tip in the intrahepatic IVC, return jet toward the tricuspid valve" if ok else (
                "tip too deep, in a hepatic vein" if off > 0 else "pulled back: tip in the right atrium, return port in the SVC")
            out.append(CXRDevice(kind="ecmo_dual_lumen", label=f"Dual-lumen VV-ECMO cannula {d.size_fr:.0f} Fr (right IJ)", tip=tip, ok=ok, offset_cm=off))
        else:
            off = d.depth_offset_cm
            if "Femoral" in d.site:
                want = "IVC/RA junction" if e.mode.value == "VA" else "intrahepatic IVC"
                ok = abs(off) < 3.0
                if ok:
                    tip = f"tip at the {want}"
                elif off > 0:
                    tip = "tip advanced into the right atrium" if e.mode.value == "VV" else "tip advanced high into the right atrium / SVC"
                else:
                    tip = "tip pulled back into the infrahepatic IVC"
                out.append(CXRDevice(kind="ecmo_drainage_fem", label=f"Femoral venous drainage cannula {d.size_fr:.0f} Fr", tip=tip, ok=ok, offset_cm=off))
            else:
                out.append(CXRDevice(kind="ecmo_drainage_ra", label=f"Right atrial drainage cannula {d.size_fr:.0f} Fr", tip="tip in the right atrium", ok=True))
            roff = r.depth_offset_cm
            if cfg == "VV_Fem_Fem":
                ok = abs(roff) < 3.0
                tip = "tip in the right atrium" if ok else ("tip high in the right atrium near the SVC" if roff > 0 else "tip pulled back into the IVC, close to the drainage tip")
                out.append(CXRDevice(kind="ecmo_return_fem", label=f"Left femoral venous return cannula {r.size_fr:.0f} Fr", tip=tip, ok=ok, offset_cm=roff))
            elif "Jugular" in r.site:
                rij_used = True
                ok = abs(roff) < 3.0
                tip = "tip at the SVC/RA junction" if ok else ("tip deep in the right atrium, close to the drainage tip" if roff > 0 else "tip high in the SVC")
                out.append(CXRDevice(kind="ecmo_return_ij", label=f"Right IJ return cannula {r.size_fr:.0f} Fr", tip=tip, ok=ok, offset_cm=roff))
            elif "Axillary" in r.site:
                out.append(CXRDevice(kind="ecmo_return_axillary", label="Right axillary arterial graft (ECMO return)", tip="graft at the right subclavian artery", ok=True))
            elif r.site == "Ascending Aorta":
                out.append(CXRDevice(kind="ecmo_return_aorta", label=f"Ascending aortic cannula {r.size_fr:.0f} Fr", tip="tip in the ascending aorta", ok=True))
                out.append(CXRDevice(kind="sternal_wires", label="Open / packed sternotomy", tip="", ok=True))
            # femoral arterial return is below the film
        d2 = c.drainage2
        if d2 is not None:
            if "Jugular" in d2.site:
                rij_used = True
                out.append(CXRDevice(kind="ecmo_drainage_ij", label=f"Right IJ second drainage cannula {d2.size_fr:.0f} Fr", tip="tip in the SVC", ok=True))
            else:
                out.append(CXRDevice(kind="ecmo_drainage_fem2", label=f"Second femoral venous drainage cannula {d2.size_fr:.0f} Fr", tip="tip in the infrahepatic IVC", ok=True))
        vent = sim.lv_vent
        if vent is not None and vent.insertion_remaining_s <= 0:
            tips = {"lv_apex": "cannula through the LV apex, tip in the LV cavity",
                    "rspv_lv": "cannula through the right superior pulmonary vein and LA, tip across the mitral valve in the LV",
                    "la": "cannula through the right superior pulmonary vein, tip in the left atrium",
                    "pa": "cannula in the main pulmonary artery"}
            out.append(CXRDevice(kind=f"lv_vent_{vent.site}", label=f"Surgical {vent.chamber.upper()} vent {vent.size_fr:.0f} Fr", tip=tips[vent.site], ok=True))
            if e.return_site != "central" and not any(d.kind == "sternal_wires" for d in out):
                out.append(CXRDevice(kind="sternal_wires" if vent.site != "lv_apex" else "thoracotomy", label="Sternotomy" if vent.site != "lv_apex" else "Left anterior mini-thoracotomy",
                                     tip="", ok=True))
    imp = sim.impella
    if imp is not None:
        pos = imp.position.value
        model = imp.model.value
        tips = {
            "correct": "inlet about 3.5 cm below the aortic valve in the LV, outlet in the ascending aorta",
            "too_deep": "advanced too deep: inlet near the LV apex, outlet at or below the valve",
            "in_aorta": "pulled back: inlet above the aortic valve, pump in the aortic root",
            "inlet_against_wall": "across the aortic valve; inlet position against the wall needs echo",
        }
        out.append(CXRDevice(kind="impella_55" if model == "5.5" else "impella_cp", label=f"{'Surgical' if model == '5.5' else 'Percutaneous'} microaxial pump ({'right axillary' if model == '5.5' else 'femoral'})",
                             tip=tips.get(pos, pos), ok=pos in ("correct", "inlet_against_wall"), position=pos))
    rp = sim.impella_rp
    if rp is not None:
        pos = rp.position.value
        ok = pos == "correct"
        out.append(CXRDevice(kind="impella_rp", label="Right-sided microaxial pump (femoral vein)", tip="outlet in the main pulmonary artery" if ok else "pulled back: outlet in the RV outflow tract",
                             ok=ok, position=pos))
    if sim.iabp is not None:
        pos = sim.iabp.position
        tips = {"correct": "radiopaque tip 2 cm below the aortic knob",
                "proximal": "radiopaque tip at the level of the aortic knob / left subclavian origin: too high",
                "distal": "radiopaque tip below the level of the carina and the diaphragmatic dome, in the upper abdominal aorta: too low"}
        out.append(CXRDevice(kind="iabp", label="Intra-aortic balloon", tip=tips[pos], ok=pos == "correct", position=pos))
    if sim.hm3 is not None:
        out.append(CXRDevice(kind="lvad", label="Durable centrifugal LVAD", tip="pump at the LV apex, outflow graft to the ascending aorta", ok=True))
        out.append(CXRDevice(kind="sternal_wires", label="Sternotomy wires", tip="", ok=True))
    if sim.rvad is not None:
        rij_used = True
        out.append(CXRDevice(kind="rvad_dual_lumen", label="Dual-lumen RVAD cannula (right IJ)", tip="outflow tip in the main pulmonary artery", ok=True))
    lafa = sim.la_fa_vad
    if lafa is not None:
        pos = lafa.inflow_position
        tip = {"la": "transseptal inflow from the right femoral vein, tip across the septum in the left atrium",
               "partial_ra": "transseptal inflow pulled back: tip at the interatrial septum, side holes in the right atrium",
               "ra": "transseptal inflow pulled back into the right atrium (no longer across the septum)"}[pos]
        out.append(CXRDevice(kind="la_fa_transseptal", label="Percutaneous LA-FA VAD transseptal cannula (21 Fr, femoral vein)",
                             tip=tip, ok=pos == "la", position=pos))
    elif sim.temp_lvad is not None:
        la = sim.temp_lvad.inflow_site == "la"
        out.append(CXRDevice(kind="temp_lvad", label="Temporary LVAD cannulae", tip=("left atrial inflow" if la else "LV apical inflow") + ", ascending aortic outflow", ok=True))
        if not any(d.kind == "sternal_wires" for d in out):
            out.append(CXRDevice(kind="sternal_wires", label="Sternotomy", tip="", ok=True))
    crrt = sim.crrt
    if crrt is not None and crrt.state != "stopped" and crrt.access == "catheter":
        out.append(CXRDevice(kind="dialysis_catheter", label="Left IJ dialysis catheter", tip="tip at the cavoatrial junction", ok=True))
    tubes = getattr(sim, "chest_tubes", {})
    if any(s in tubes for s in ("mediastinal", "pericardial")) and not any(d.kind == "sternal_wires" for d in out):
        out.append(CXRDevice(kind="sternal_wires", label="Sternotomy wires", tip="", ok=True))
    labels = {
        "mediastinal": ("Retrosternal mediastinal drain", "tip in the anterior mediastinum at the level of the aortic root"),
        "pericardial": ("Pericardial drain", "along the inferior (diaphragmatic) border of the heart"),
        "left_pleural": ("Left pleural drain", "tip toward the left apex"),
        "right_pleural": ("Right pleural drain", "tip toward the right apex"),
    }
    for site in ("mediastinal", "pericardial", "right_pleural", "left_pleural"):
        if site in tubes:
            route = tubes[site]
            label, tip = labels[site]
            entry = "subxiphoid" if route == "subxiphoid" else "5th intercostal space, mid-axillary line"
            out.append(CXRDevice(kind=f"chest_tube_{site}", label=f"{label} ({entry})", tip=tip, ok=True, position=route))
    side = "left" if rij_used else "right"
    out.append(CXRDevice(kind=f"pa_catheter_{side}", label=f"PA catheter ({side} IJ)", tip="tip in the right pulmonary artery", ok=True))
    return out


def cxr_findings(sim: "MCSSimulation") -> CXRFindings:
    h = sim.hemodynamics
    if h is None:
        raise ValueError("No completed heartbeat yet; shoot again in a moment")
    rv = sim.circ.rv_volume()
    ctr = 0.40 + 0.0011 * (h.lvedv - 110.0) + 0.0005 * (rv - 120.0)
    tamponade = h.pericardial_pressure > 10.0
    if tamponade:
        ctr += 0.05 + 0.004 * (h.pericardial_pressure - 10.0)
    ctr = _clamp(ctr, 0.38, 0.72)
    oedema = sim.cxr_tracker.oedema
    if oedema is None:
        oedema = _clamp((h.pcwp - 15.0) / 5.0, 0.0, 3.0)
    shunt = sim.gas.params.shunt_fraction
    ards = _clamp((shunt - 0.12) / 0.38)
    congestion = _clamp((h.cvp - 10.0) / 10.0)
    balance = _clamp(sim.renal.intake_ml - sim.renal.urine_ml - sim.renal.uf_ml - sim.renal.other_out_ml, 0.0, 4000.0) / 4000.0
    eff = _clamp(0.6 * congestion + 0.5 * balance + 0.15 * _clamp(oedema / 3.0))
    eff_r, eff_l = eff, eff * 0.8
    tubes = getattr(sim, "chest_tubes", {})
    if "right_pleural" in tubes:
        eff_r *= 0.2  # drained
    if "left_pleural" in tubes:
        eff_l *= 0.2
    inflation = 1.0
    if sim.vent.intubated:
        inflation = _clamp(0.9 + 0.012 * sim.gas.params.peep, 0.85, 1.12)
    devices = _devices(sim)

    impression: list[str] = []
    for d in devices:
        if not d.ok:
            impression.append(f"{d.label}: {d.tip}.")
    if tamponade:
        impression.append("Enlarged, globular cardiac silhouette: consider pericardial collection / tamponade (echo).")
    elif ctr >= 0.55:
        impression.append(f"Cardiomegaly (CTR about {ctr:.2f}).")
    if oedema >= 2.2:
        impression.append("Alveolar pulmonary oedema, perihilar 'bat-wing' opacities.")
    elif oedema >= 1.2:
        impression.append("Interstitial oedema: Kerley B lines, peribronchial cuffing, upper-lobe venous diversion.")
    elif oedema >= 0.4:
        impression.append("Upper-lobe venous diversion: raised left atrial pressure.")
    if ards >= 0.25:
        impression.append(("Dense bilateral" if ards > 0.6 else "Patchy bilateral") + " airspace opacities, ARDS pattern.")
    big = max(eff_r, eff_l)
    if big >= 0.25:
        size = "Large" if big > 0.7 else "Moderate" if big > 0.45 else "Small"
        if eff_r >= 0.25 and eff_l >= 0.25:
            impression.append(f"{size} bilateral pleural effusions, right more than left.")
        else:
            impression.append(f"{size} {'right' if eff_r >= eff_l else 'left'} pleural effusion" + (" (drain on the other side)." if tubes else "."))
    if not impression:
        impression.append("No acute cardiopulmonary change.")
    ok_devices = [d for d in devices if d.ok and d.kind != "sternal_wires"]
    if ok_devices:
        impression.append("Lines and devices: " + "; ".join(f"{d.label.split(' (')[0]}, {d.tip}" for d in ok_devices) + ".")
    return CXRFindings(
        ctr=round(ctr, 3),
        silhouette="globular" if tamponade else ("enlarged" if ctr >= 0.55 else "normal"),
        oedema=round(oedema, 2),
        ards=round(ards, 2),
        effusion_right=round(eff_r, 2),
        effusion_left=round(eff_l, 2),
        inflation=round(inflation, 3),
        sex="F" if getattr(sim.labs, "sex", "M") == "F" else "M",
        devices=devices,
        impression=impression,
    )
