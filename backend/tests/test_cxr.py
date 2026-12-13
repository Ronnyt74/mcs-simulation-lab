"""Portable chest X-ray: findings follow the physiology and the devices, the film results after a delay."""

from __future__ import annotations

from app.ai.orders import ToolIntent, interpret
from app.engine.cxr import CXR_TURNAROUND_S
from app.models.commands import InsertImpella, OrderCXR, StartCRRT
from app.scenarios.loader import build_simulation, load_scenario


def _film(sid: str, setup=None):  # noqa: ANN001
    r = build_simulation(load_scenario(sid))
    r.run(3)
    if setup:
        setup(r.sim)
        r.run(2)
    r.sim.apply_command(OrderCXR())
    study = r.sim.cxr_out(r.sim.cxr_studies[-1])
    assert not study.resulted and study.findings is None  # still processing
    r.run(CXR_TURNAROUND_S + 1)
    study = r.sim.cxr_out(r.sim.cxr_studies[-1])
    assert study.resulted and study.findings is not None
    return r.sim, study.findings


def test_healthy_film_is_clear() -> None:
    _, f = _film("healthy_baseline")
    assert f.oedema < 0.4 and f.ards < 0.05 and f.effusion_right < 0.2
    assert f.ctr < 0.5 and f.silhouette == "normal"
    assert "No acute cardiopulmonary change." in f.impression
    assert [d.kind for d in f.devices] == ["pa_catheter_right"]


def test_lv_distension_on_va_ecmo_shows_alveolar_oedema_and_cardiomegaly() -> None:
    _, f = _film("cs_va_ecmo_lv_distension")
    assert f.oedema > 2.2 and f.ctr > 0.55
    assert any("Alveolar pulmonary oedema" in line for line in f.impression)
    assert {"ett", "ecmo_drainage_fem"} <= {d.kind for d in f.devices}


def test_ards_and_vv_cannulae() -> None:
    _, f = _film("vv_ards_membrane_failure")
    assert f.ards > 0.6
    kinds = {d.kind for d in f.devices}
    assert {"ecmo_drainage_fem", "ecmo_return_ij", "pa_catheter_left"} <= kinds


def test_fluid_overload_shows_effusions() -> None:
    _, f = _film("preset_crrt_aki_overload")
    assert f.effusion_right > 0.25 and f.effusion_right >= f.effusion_left
    assert any("pleural effusions" in line for line in f.impression)


def test_device_malposition_and_new_devices_appear() -> None:
    def setup(sim) -> None:  # noqa: ANN001
        sim.apply_command(InsertImpella(model="CP", p_level=4))
        sim.impella.position = type(sim.impella.position)("in_aorta")
        sim.apply_command(StartCRRT(access="catheter"))

    _, f = _film("healthy_baseline", setup)
    imp = next(d for d in f.devices if d.kind == "impella_cp")
    assert not imp.ok and "pulled back" in imp.tip
    assert any(d.kind == "dialysis_catheter" for d in f.devices)
    assert any("microaxial pump" in line.lower() for line in f.impression)


def test_cxr_voice_order() -> None:
    assert interpret("Get me a portable chest x-ray", None).intents == [ToolIntent("request_diagnostic_update", {"type": "cxr"})]


def test_film_carries_patient_sex_for_breast_shadows() -> None:
    _, f = _film("preset_rv_failure_impella_rp")
    _, m = _film("preset_crrt_aki_overload")
    assert f.sex == "F" and m.sex == "M"


def test_post_cardiotomy_scenarios_show_their_chest_tubes() -> None:
    _, f = _film("preset_temporary_bivad_bleeding")
    kinds = [d.kind for d in f.devices]
    for site in ("mediastinal", "pericardial", "right_pleural", "left_pleural"):
        assert f"chest_tube_{site}" in kinds
    assert all(d.position == "subxiphoid" for d in f.devices if d.kind.startswith("chest_tube"))
    assert "sternal_wires" in kinds
    _, f = _film("preset_iabp_timing_helium")
    kinds = {d.kind for d in f.devices}
    assert {"chest_tube_mediastinal", "chest_tube_pericardial", "chest_tube_left_pleural", "sternal_wires"} <= kinds
    assert "chest_tube_right_pleural" not in kinds


def test_bedside_pleural_drain_is_lateral_and_drains_the_effusion() -> None:
    from app.models.commands import ChestTube

    _, before = _film("preset_crrt_aki_overload")
    sim, after = _film("preset_crrt_aki_overload", lambda s: s.apply_command(ChestTube(site="right_pleural")))
    tube = next(d for d in after.devices if d.kind == "chest_tube_right_pleural")
    assert tube.position == "lateral"
    assert "sternal_wires" not in {d.kind for d in after.devices}  # a pleural drain alone implies no sternotomy
    assert after.effusion_right < 0.5 * before.effusion_right
    assert after.effusion_left == before.effusion_left
    sim.apply_command(ChestTube(site="right_pleural", action="remove"))
    assert "right_pleural" not in sim.chest_tubes
    import pytest

    with pytest.raises(ValueError):
        sim.apply_command(ChestTube(site="right_pleural", action="remove"))
