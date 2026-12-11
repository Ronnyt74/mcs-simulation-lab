"""Surgical LV vent on VA-ECMO (LV apex / RSPV-to-LV / LA / PA, Y-connected into the venous line).

Checks that venting unloads a distended LV, that an LA vent unloads the lungs but not the LV cavity, that
the vent shares the pump's inflow with the venous cannula, and the vent complications: clot (flush or
revision), a stagnant clamped line clotting, and over-venting suction that entrains air into the pump.
"""

from __future__ import annotations

import pytest

from app.ai.orders import interpret
from app.ai.rubrics import SCENARIO_RUBRICS, VENT_PRESET
from app.engine.devices.surgical_vent import INSERT_CLOSED_CHEST_S, SurgicalVent
from app.engine.event_logger import is_venting_action
from app.models.commands import EcmoCircuitAction, GiveVolume, InjectFault, InsertLVVent, SetECMO, SetLVVent
from app.models.telemetry import Hemodynamics
from app.scenarios.loader import build_simulation, load_scenario
from tests.helpers import alarm_codes, healthy, settle, shock

DISTENSION = "preset_va_ecmo_lv_distension"


def _distended():
    return build_simulation(load_scenario(DISTENSION)).sim


@pytest.fixture(scope="module")
def lv_vented() -> tuple[Hemodynamics, list[tuple[float, Hemodynamics, float, float]]]:
    sim = _distended()
    base = settle(sim, 5)
    sim.attach_lv_vent("lv_apex", open_pct=0, immediate=True)
    steps = []
    for pct in (25, 50, 100):
        sim.apply_command(SetLVVent(open_pct=pct))
        h = settle(sim, 20)
        assert sim.lv_vent is not None and sim.ecmo is not None
        steps.append((pct, h, sim.lv_vent.flow_lpm, sim.ecmo.flow_lpm))
    return base, steps


def test_lv_vent_unloads_the_distended_lv(lv_vented) -> None:
    base, steps = lv_vented
    _, full, vent_flow, _ = steps[-1]
    assert vent_flow > 1.5
    assert full.lvedp < base.lvedp - 7
    assert full.pcwp < base.pcwp - 7
    assert full.lvedv < base.lvedv


def test_opening_the_vent_unloads_progressively(lv_vented) -> None:
    _, steps = lv_vented
    flows = [q for _, _, q, _ in steps]
    pcwp = [h.pcwp for _, h, _, _ in steps]
    assert all(b > a for a, b in zip(flows, flows[1:]))
    assert all(b < a for a, b in zip(pcwp, pcwp[1:]))


def test_vent_flow_is_part_of_the_pump_flow(lv_vented) -> None:
    """Drainage-limited circuit: the vent adds to the pump flow (venous line less negative)."""
    base, steps = lv_vented
    _, full, vent_flow, pump = steps[-1]
    assert pump > vent_flow
    assert full.total_systemic_flow > base.total_systemic_flow


def test_vent_steals_venous_drainage_when_pump_limited() -> None:
    """At a fixed RPM with free venous drainage, the vent takes part of the pump's inflow from the veins."""
    sim = shock()
    sim.attach_ecmo("VA", rpm=4300)
    settle(sim, 20)
    assert sim.ecmo is not None
    p_ven_before = sim.ecmo.mean_inlet
    sim.attach_lv_vent("lv_apex", open_pct=100, immediate=True)
    settle(sim, 20)
    assert sim.lv_vent is not None
    venous = sim.ecmo.flow_lpm - sim.lv_vent.flow_lpm
    assert sim.ecmo.mean_inlet > p_ven_before + 10  # inlet less negative
    assert venous < 5.0  # was ~5.5 L/min all venous


def test_la_vent_unloads_lungs_but_not_the_lv_cavity() -> None:
    sim = _distended()
    base = settle(sim, 5)
    sim.attach_lv_vent("la", open_pct=100, immediate=True)
    h = settle(sim, 25)
    assert h.pcwp < base.pcwp - 5
    assert h.lvedp > h.pcwp + 5  # LV still full behind a closed mitral / aortic valve
    assert "patient.av_closed" in alarm_codes(sim)  # LV stasis stays a high-priority problem
    sim2 = _distended()
    sim2.attach_lv_vent("lv_apex", open_pct=100, immediate=True)
    settle(sim2, 25)
    assert "patient.av_closed" not in alarm_codes(sim2)


def test_pa_vent_diverts_pulmonary_flow() -> None:
    sim = _distended()
    base = settle(sim, 5)
    sim.attach_lv_vent("pa", open_pct=100, immediate=True)
    h = settle(sim, 25)
    assert sim.lv_vent is not None and sim.lv_vent.flow_lpm > 0.8
    assert h.pcwp < base.pcwp - 4
    assert h.pa_mean < base.pa_mean - 4


def test_volume_is_conserved_with_the_vent_running() -> None:
    sim = _distended()
    sim.attach_lv_vent("lv_apex", open_pct=100, immediate=True)
    v0 = sim.circ.total_volume
    settle(sim, 10)
    assert sim.circ.total_volume == pytest.approx(v0, abs=1.0)


def test_vent_thrombus_flush_and_revision() -> None:
    sim = _distended()
    sim.attach_lv_vent("lv_apex", open_pct=100, immediate=True)
    good = settle(sim, 20)
    vent = sim.lv_vent
    assert vent is not None
    q_good = vent.flow_lpm
    sim.apply_command(InjectFault(fault="lv_vent_thrombus", severity=0.8))
    bad = settle(sim, 20)
    assert vent.flow_lpm < 0.5 * q_good
    assert bad.pcwp > good.pcwp + 4
    assert "lv_vent.low_flow" in alarm_codes(sim)
    with pytest.raises(ValueError, match="revision"):
        sim.apply_command(SetLVVent(action="flush"))
    sim.apply_command(SetLVVent(action="revise"))
    settle(sim, 5)
    assert vent.flow_lpm == 0.0 and "lv_vent.revision" in alarm_codes(sim)
    fixed = settle(sim, 80)
    assert vent.thrombus == 0.0
    assert vent.flow_lpm > 0.8 * q_good
    assert fixed.pcwp < bad.pcwp - 4


def test_early_clot_flushes_and_stops_progressing() -> None:
    sim = _distended()
    sim.attach_lv_vent("lv_apex", open_pct=100, immediate=True)
    sim.apply_command(InjectFault(fault="lv_vent_thrombus", severity=0.4))
    settle(sim, 10)
    vent = sim.lv_vent
    assert vent is not None and vent.thrombus > 0.4  # active clot keeps growing
    sim.apply_command(SetLVVent(action="flush"))
    settle(sim, 10)
    assert vent.thrombus == 0.0 and not vent.clot_progressing


def test_clamped_vent_line_clots() -> None:
    v = SurgicalVent("lv_apex", open_pct=0)
    for _ in range(200):
        v.end_beat(1.0)
    assert v.thrombus > 0.3


def test_over_venting_suction_entrains_air() -> None:
    sim = healthy()
    sim.attach_ecmo("VA", rpm=4700, return_site="central")
    sim.attach_lv_vent("rspv_lv", size_fr=24, open_pct=100, immediate=True)
    settle(sim, 20)
    sim.apply_command(GiveVolume(ml=-500))
    suction_seen = False
    for _ in range(30):
        settle(sim, 2)
        suction_seen |= "lv_vent.suction" in alarm_codes(sim)
        assert sim.ecmo is not None
        if sim.ecmo.air_in_circuit:
            break
    assert suction_seen
    assert sim.ecmo.air_in_circuit and "ecmo.air" in alarm_codes(sim)
    assert sim.lv_vent is not None and sim.lv_vent.air_entrained_events == 1
    sim.apply_command(SetLVVent(open_pct=30))
    sim.apply_command(EcmoCircuitAction(action="deair_circuit"))
    settle(sim, 5)
    assert sim.ecmo.flow_lpm > 1.0


def test_insertion_delay_and_rules() -> None:
    sim = shock()
    with pytest.raises(ValueError, match="VA-ECMO"):
        sim.apply_command(InsertLVVent())
    sim.attach_ecmo("VV", rpm=3500)
    with pytest.raises(ValueError, match="VA-ECMO"):
        sim.apply_command(InsertLVVent())
    sim = shock()
    sim.attach_ecmo("VA", rpm=3800)
    sim.apply_command(InsertLVVent(site="lv_apex", open_pct=60))
    vent = sim.lv_vent
    assert vent is not None and vent.insertion_remaining_s == INSERT_CLOSED_CHEST_S
    settle(sim, 10)
    assert vent.flow_lpm == 0.0 and "lv_vent.inserting" in alarm_codes(sim)
    with pytest.raises(ValueError, match="already"):
        sim.apply_command(InsertLVVent())
    sim2 = shock()
    sim2.attach_ecmo("VA", rpm=3800, return_site="central")
    sim2.apply_command(InsertLVVent(site="rspv_lv"))
    assert sim2.lv_vent is not None and sim2.lv_vent.insertion_remaining_s == 30.0


def test_telemetry_map_and_cxr_show_the_vent() -> None:
    sim = _distended()
    sim.attach_lv_vent("rspv_lv", open_pct=70, immediate=True)
    settle(sim, 5)
    f = sim.frame()
    assert f.ecmo is not None and f.ecmo.surgical_vent is not None
    sv = f.ecmo.surgical_vent
    assert sv.site == "rspv_lv" and sv.open_pct == 70 and sv.flow_lpm > 0
    assert f.ecmo.circuit is not None
    assert f.ecmo.circuit.cannulae.vent_limb == "surgical" and f.ecmo.circuit.cannulae.vent_site == "rspv_lv"
    study = sim.order_cxr()
    sim.run(70)
    film = sim.cxr_out(sim.cxr_studies[study.id - 1])
    assert film.findings is not None
    assert any(d.kind == "lv_vent_rspv_lv" for d in film.findings.devices)


def test_preset_12_vent_clot_then_bleeding() -> None:
    runner = build_simulation(load_scenario("preset_central_ecmo_lv_vent"))
    sim = runner.sim
    assert sim.lv_vent is not None and sim.ecmo is not None and sim.ecmo.return_site == "central"
    start = settle(sim, 1)
    assert sim.lv_vent.flow_lpm > 1.5 and start.pcwp < 25
    runner.run(150)
    h = sim.hemodynamics
    assert h is not None and h.pcwp > start.pcwp + 4 and "lv_vent.low_flow" in alarm_codes(sim)
    assert SCENARIO_RUBRICS["preset_central_ecmo_lv_vent"] is VENT_PRESET


def test_venting_actions_and_voice_orders() -> None:
    assert is_venting_action({"command_type": "insert_lv_vent", "command": {}, "delta": {}})
    assert is_venting_action({"command_type": "set_lv_vent", "command": {"action": "flush"}, "delta": {}})
    assert is_venting_action({"command_type": "set_lv_vent", "command": {"open_pct": 80}, "delta": {"open_pct": {"from": 50, "to": 80}}})
    assert not is_venting_action({"command_type": "set_lv_vent", "command": {"open_pct": 20}, "delta": {"open_pct": {"from": 50, "to": 20}}})
    sim = _distended()
    frame = sim.frame()
    it = interpret("perfusion, get the surgeon to place an apical LV vent", frame).intents[0]
    assert getattr(it, "tool", None) == "manage_lv_vent" and it.args == {"insert_site": "lv_apex"}  # type: ignore[union-attr]
    sim.attach_lv_vent("lv_apex", immediate=True)
    settle(sim, 2)
    frame = sim.frame()
    it = interpret("open the LV vent to 80 percent", frame).intents[0]
    assert it.args == {"open_pct": 80.0}  # type: ignore[union-attr]
    it = interpret("flush the vent line", frame).intents[0]
    assert it.args == {"action": "flush"}  # type: ignore[union-attr]
    # "vent" alone still means the ventilator
    it = interpret("set the vent PEEP to 10", frame).intents[0]
    assert getattr(it, "tool", None) == "adjust_ventilator"


def test_set_ecmo_still_works_with_vent() -> None:
    sim = _distended()
    sim.attach_lv_vent("lv_apex", open_pct=50, immediate=True)
    settle(sim, 5)
    sim.apply_command(SetECMO(rpm=3800))
    settle(sim, 5)
    sim.remove_device("ecmo")
    assert sim.lv_vent is None
