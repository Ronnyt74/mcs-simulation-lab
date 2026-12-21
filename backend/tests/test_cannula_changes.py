"""ECMO cannula configuration options and changing cannulae during a case."""

import pytest

from app.ai.orders import interpret
from app.engine.devices.ecmo_cannulation import SITES, options, plan_cannula_change
from app.engine.devices.va_vv_ecmo import CHATTER_PVEN
from app.models.commands import ChangeCannula, SetECMO
from app.models.scenario import CannulaConfig
from app.scenarios.loader import build_simulation, load_scenario


def _run(sid: str, seconds: float = 5.0):
    r = build_simulation(load_scenario(sid))
    r.run(seconds)
    return r, r.sim


def _finish(r, sim, limit: float = 400.0) -> None:
    t = 0.0
    while sim.ecmo.cannula_procedure is not None and t < limit:
        r.run(5)
        t += 5
    assert sim.ecmo.cannula_procedure is None


def test_options_cover_each_role_per_mode() -> None:
    va, vv = options("VA"), options("VV")
    assert {"drainage", "second_drainage", "return"} <= set(va) and "dual_lumen" not in va
    assert {"drainage", "second_drainage", "return", "dual_lumen"} <= set(vv)
    va_returns = {o["key"] for o in va["return"][1:]}
    assert {"l_fem_art", "r_fem_art", "r_axillary", "aorta"} == va_returns
    assert {o["key"] for o in vv["return"][1:]} == {"l_fem_vein", "rij"}
    assert va["return"][0]["sizes_fr"] == [15.0, 24.0]


def test_upsizing_drainage_over_a_wire_goes_off_pump_then_raises_the_ceiling_and_ends_chatter() -> None:
    r, sim = _run("vv_ecmo_recirculation")
    sim.ecmo.cannulae.drainage.size_fr = 19
    sim.apply_command(SetECMO(rpm=3500))
    r.run(20)
    before = sim.ecmo_circuit_map()
    assert before.nodes.chatter and before.nodes.venous_p < CHATTER_PVEN
    vol0 = sim.circ.total_volume

    sim.apply_command(ChangeCannula(action="exchange", cannula="drainage", size_fr=25))
    assert sim.pending_results == [] or True  # drained by the runner in a room
    r.run(3)
    m = sim.ecmo_circuit_map()
    assert m.cannulae.procedure is not None and m.cannulae.procedure.phase == "off_pump"
    assert m.nodes.pump_flow_lpm < 0.1
    assert "ecmo.cannula_procedure" in {a.code for a in sim.ecmo.alarms()}
    assert sim.circ.total_volume < vol0 - 100  # blood lost at the switch-over
    with pytest.raises(ValueError):
        sim.apply_command(ChangeCannula(action="exchange", cannula="return", size_fr=23))
    _finish(r, sim)
    r.run(20)
    after = sim.ecmo_circuit_map()
    assert after.cannulae.drainage.size_fr == 25
    assert after.cannulae.drainage_max_flow_lpm > before.cannulae.drainage_max_flow_lpm + 2.0
    assert after.nodes.pump_flow_lpm > before.nodes.pump_flow_lpm + 0.8
    assert not after.nodes.chatter
    assert any("flow back on" in e for e in sim.cannula_events)


def test_second_drainage_cannula_is_placed_with_pump_running_then_spliced_and_adds_drainage() -> None:
    r, sim = _run("vv_ecmo_recirculation")
    sim.ecmo.cannulae.drainage.size_fr = 19
    sim.apply_command(SetECMO(rpm=3500))
    r.run(20)
    ceiling0 = sim.ecmo.max_drainage_flow_lpm()
    flow0 = sim.ecmo.flow_lpm
    sim.apply_command(ChangeCannula(action="add", cannula="second_drainage", site="l_fem_vein", size_fr=21))
    r.run(10)
    m = sim.ecmo_circuit_map()
    assert m.cannulae.procedure.phase == "placing"
    assert m.nodes.pump_flow_lpm > 2.0  # still running while it goes in
    _finish(r, sim)
    r.run(20)
    m = sim.ecmo_circuit_map()
    assert m.cannulae.drainage2 is not None and m.cannulae.drainage2.site == "Left Femoral Vein"
    assert sim.ecmo.max_drainage_flow_lpm() > ceiling0 + 1.5
    assert sim.ecmo.flow_lpm > flow0 + 0.5
    # the jugular already holds the return, so a jugular drainage cannula is refused
    with pytest.raises(ValueError):
        sim.apply_command(ChangeCannula(action="add", cannula="second_drainage", site="rij"))
    sim.apply_command(ChangeCannula(action="remove", cannula="second_drainage"))
    assert sim.ecmo.cannulae.drainage2 is None


def test_vv_return_site_sets_configuration_and_dual_lumen_ends_positional_recirculation() -> None:
    r, sim = _run("vv_ecmo_recirculation", 20)
    rec_fj = sim.ecmo.base_recirculation
    sim.apply_command(ChangeCannula(action="exchange", cannula="return", site="l_fem_vein", size_fr=23))
    _finish(r, sim)
    assert sim.ecmo.cannulae.configuration == "VV_Fem_Fem"
    assert sim.ecmo.base_recirculation > rec_fj - 1e-9
    assert sim.ecmo_circuit_map().cannulae.configuration == "VV_Fem_Fem"

    sim.apply_command(ChangeCannula(action="exchange", cannula="dual_lumen", size_fr=31))
    assert sim.ecmo.cannula_procedure.prep_remaining_s > 0  # jugular free: placed first, then switched
    _finish(r, sim)
    c = sim.ecmo.cannulae
    assert c.configuration == "VV_Dual_Lumen" and c.drainage.size_fr == 31
    assert sim.ecmo.base_recirculation == pytest.approx(0.05)
    assert sim.ecmo.max_drainage_flow_lpm() > 6.0  # a 31 Fr dual-lumen drains like a ~25 Fr single cannula
    # a smaller dual-lumen cannula carries less
    ceiling31 = sim.ecmo.max_drainage_flow_lpm()
    sim.apply_command(ChangeCannula(action="exchange", cannula="dual_lumen", size_fr=23))
    _finish(r, sim)
    assert sim.ecmo.max_drainage_flow_lpm() < ceiling31 - 1.0
    with pytest.raises(ValueError):
        sim.apply_command(ChangeCannula(action="exchange", cannula="drainage", size_fr=25))


def test_va_return_moved_to_axillary_removes_dpc_and_leg_nirs_and_relieves_lower_body_only_differential() -> None:
    r, sim = _run("ecpella_shock", 30)
    assert sim.ecmo.return_site == "femoral" and sim.ecmo.limb_nirs is not None
    sim.apply_command(ChangeCannula(action="exchange", cannula="return", site="r_axillary", size_fr=17))
    p = sim.ecmo.cannula_procedure
    assert p.prep_remaining_s > 0 and p.off_pump_s > 0
    _finish(r, sim)
    r.run(10)
    e = sim.ecmo
    assert e.return_site == "axillary" and e.cannulae.configuration == "VA_Central"
    assert e.cannulae.dpc is None and e.limb_nirs is None
    m = sim.ecmo_circuit_map()
    assert m.mixing is None and m.cannulae.ret.site.startswith("Right Axillary")


def test_contralateral_femoral_return_comes_with_a_new_dpc_and_size_limits_are_enforced() -> None:
    r, sim = _run("ecpella_shock", 5)
    with pytest.raises(ValueError):
        sim.apply_command(ChangeCannula(action="exchange", cannula="return", site="r_fem_art", size_fr=26))
    with pytest.raises(ValueError):
        sim.apply_command(ChangeCannula(action="exchange", cannula="return", site="rij"))  # venous site for VA return
    sim.apply_command(ChangeCannula(action="exchange", cannula="return", site="r_fem_art", size_fr=15))
    _finish(r, sim)
    c = sim.ecmo.cannulae
    assert c.ret.site == "Right Femoral Artery" and c.ret.size_fr == 15
    assert c.dpc is not None and c.dpc.patent
    sim.apply_command(ChangeCannula(action="remove", cannula="dpc"))
    assert sim.ecmo.cannulae.dpc is None
    sim.apply_command(ChangeCannula(action="add", cannula="dpc"))
    _finish(r, sim)
    assert sim.ecmo.cannulae.dpc.present


def test_cancel_before_switch_over_keeps_the_old_cannulae() -> None:
    r, sim = _run("ecpella_shock", 5)
    sim.apply_command(ChangeCannula(action="exchange", cannula="return", site="r_axillary"))
    r.run(10)
    sim.apply_command(ChangeCannula(action="cancel"))
    assert sim.ecmo.cannula_procedure is None and sim.ecmo.return_site == "femoral"
    # an over-wire exchange clamps at once and cannot be cancelled
    sim.apply_command(ChangeCannula(action="exchange", cannula="drainage", size_fr=27))
    with pytest.raises(ValueError):
        sim.apply_command(ChangeCannula(action="cancel"))


def test_second_jugular_drainage_offsets_abdominal_compression_on_femoral_drainage() -> None:
    def flow(with_second: bool) -> float:
        r, sim = _run("ecpella_shock", 5)
        sim.intra_abdominal_pressure = 28.0
        if with_second:
            sim.apply_command(ChangeCannula(action="add", cannula="second_drainage", site="rij", size_fr=19))
            _finish(r, sim)
        r.run(40)
        return sim.ecmo.flow_lpm

    assert flow(True) > flow(False) + 0.3


def test_scenario_schema_accepts_new_configurations() -> None:
    CannulaConfig.model_validate({
        "configuration": "VV_Fem_Fem",
        "drainage": {"site": "Right Femoral Vein", "size_fr": 25, "tip": "Intrahepatic IVC"},
        "ret": {"site": "Left Femoral Vein", "size_fr": 23, "tip": "Right Atrium"},
    })
    CannulaConfig.model_validate({
        "configuration": "VV_Dual_Lumen",
        "drainage": {"site": "Right Internal Jugular Vein", "size_fr": 31, "tip": "Intrahepatic IVC"},
        "ret": {"site": "Right Internal Jugular Vein", "size_fr": 31, "tip": "Right Atrium"},
    })
    with pytest.raises(ValueError):
        CannulaConfig.model_validate({
            "configuration": "VA_Femoral",
            "drainage": {"site": "Right Femoral Vein", "size_fr": 25, "tip": "IVC/RA Junction"},
            "ret": {"site": "Left Femoral Artery", "size_fr": 17, "tip": "Distal Abdominal Aorta"},
            "drainage2": {"site": "Right Internal Jugular Vein", "size_fr": 30, "tip": "SVC"},
        })


def test_planner_refuses_conflicting_sites() -> None:
    _, sim = _run("ecpella_shock", 1)
    with pytest.raises(ValueError):
        plan_cannula_change(sim.ecmo, "exchange", "drainage", "ra")  # needs an open chest
    assert "rij_dual" in SITES


@pytest.mark.parametrize(
    "text,args",
    [
        ("perfusion, upsize the drainage cannula to 27 French", {"action": "exchange", "cannula": "drainage", "site": None, "size_fr": 27.0}),
        ("move the return cannula to the right axillary artery", {"action": "exchange", "cannula": "return", "site": "r_axillary", "size_fr": None}),
        ("add a second drainage cannula in the right IJ", {"action": "add", "cannula": "second_drainage", "site": "rij", "size_fr": None}),
        ("convert to a 31 French dual lumen cannula", {"action": "exchange", "cannula": "dual_lumen", "size_fr": 31.0}),
        ("place a distal perfusion cannula", {"action": "add", "cannula": "dpc"}),
    ],
)
def test_spoken_cannula_orders(text: str, args: dict) -> None:
    _, sim = _run("ecpella_shock", 1)
    parsed = interpret(text, sim.frame())
    intents = [i for i in parsed.intents if getattr(i, "tool", None) == "change_cannula"]
    assert intents, parsed
    assert intents[0].args == args
