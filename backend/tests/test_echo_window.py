"""Transthoracic echo context: acoustic windows follow ventilation, surgery and habitus; collections follow pressure."""

from __future__ import annotations

from app.engine.echo_window import tte_context
from app.scenarios.loader import build_simulation, load_scenario


def _ctx(sid: str, setup=None):  # noqa: ANN001
    r = build_simulation(load_scenario(sid))
    if setup:
        setup(r.sim)
    r.run(3)
    return r.sim, tte_context(r.sim)


def test_healthy_spontaneous_patient_has_good_windows() -> None:
    sim, c = _ctx("healthy_baseline")
    assert not c.intubated and not c.sternotomy
    for w in (c.parasternal, c.apical, c.subcostal):
        assert w.grade == "good"
    assert c.pericardial_cm == 0.0 and not c.pericardial_clot


def test_ventilation_and_peep_degrade_parasternal_more_than_subcostal() -> None:
    sim, low = _ctx("healthy_baseline", lambda s: (setattr(s.vent, "intubated", True), setattr(s.gas.params, "peep", 5.0)))
    sim2, high = _ctx("healthy_baseline", lambda s: (setattr(s.vent, "intubated", True), setattr(s.gas.params, "peep", 15.0)))
    assert high.parasternal.quality < low.parasternal.quality
    assert high.parasternal.quality < high.subcostal.quality
    assert high.apical.quality < high.subcostal.quality
    assert any("PEEP" in r for r in high.parasternal.reasons)


def test_ventilated_post_cardiotomy_patient_has_poor_parasternal_and_better_subcostal() -> None:
    _, c = _ctx("preset_central_ecmo_lv_vent")
    assert c.sternotomy and c.intubated and "mediastinal" in c.chest_tubes
    assert c.parasternal.grade == "poor"
    assert c.subcostal.quality > c.parasternal.quality
    _, awake = _ctx("preset_hm3_low_flow")  # extubated LVAD patient: subxiphoid drains hurt the subcostal window
    assert awake.sternotomy and any("subxiphoid" in r for r in awake.subcostal.reasons)


def test_tamponade_shows_a_collection_and_post_op_collection_is_clot() -> None:
    def tamponade(sim) -> None:  # noqa: ANN001
        sim._set_baseline(pericardial_pressure=16.0)

    _, c = _ctx("preset_hm3_low_flow", tamponade)
    assert c.pericardial_cm > 1.0 and c.pericardial_clot
    _, c2 = _ctx("healthy_baseline", tamponade)
    assert c2.pericardial_cm > 1.0 and not c2.pericardial_clot
