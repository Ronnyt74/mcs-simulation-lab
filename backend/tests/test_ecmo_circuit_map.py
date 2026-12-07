"""Prompt 11: cannula configuration, circuit node telemetry, limb perfusion and cannula manipulation."""

import json

import pytest

from app.ai.tools import circuit_summary
from app.engine.devices.va_vv_ecmo import CHATTER_PVEN
from app.models.commands import AdjustCannula, EcmoCircuitAction, InjectFault, SetECMO
from app.models.scenario import CannulaConfig
from app.scenarios.loader import SCENARIO_DIR, build_simulation, load_scenario


def _run(sid: str, seconds: float = 5.0):
    r = build_simulation(load_scenario(sid))
    r.run(seconds)
    return r, r.sim


def test_default_cannulae_are_reported_per_configuration() -> None:
    _, va = _run("ecpella_shock")
    m = va.ecmo_circuit_map()
    assert m is not None and m.cannulae.configuration == "VA_Femoral"
    assert m.cannulae.dpc is not None and m.cannulae.dpc.patent
    assert m.mixing is not None and 0.0 <= m.mixing.position <= 1.0
    _, vv = _run("vv_ecmo_recirculation")
    m = vv.ecmo_circuit_map()
    assert m.cannulae.configuration == "VV_Fem_Jugular"
    assert m.cannulae.tip_separation_cm is not None and m.mixing is None
    assert m.nodes.delta_p == pytest.approx(m.nodes.p_int - m.nodes.p_post, abs=0.2)


def test_undersized_venous_cannula_caps_flow_with_negative_pven_and_chatter() -> None:
    r, sim = _run("vv_ecmo_recirculation")
    sim.apply_command(SetECMO(rpm=3500))
    r.run(20)
    good = sim.ecmo_circuit_map()
    assert good.nodes.pump_flow_lpm > 4.8 and not good.nodes.chatter

    r, sim = _run("vv_ecmo_recirculation")
    sim.ecmo.cannulae.drainage.size_fr = 19
    sim.apply_command(SetECMO(rpm=3500))
    r.run(20)
    small = sim.ecmo_circuit_map()
    ceiling = small.cannulae.drainage_max_flow_lpm
    assert ceiling < good.cannulae.drainage_max_flow_lpm - 2.0
    assert small.nodes.pump_flow_lpm <= ceiling + 0.05
    assert small.nodes.pump_flow_lpm < good.nodes.pump_flow_lpm - 0.8
    assert small.nodes.venous_p < CHATTER_PVEN
    assert small.nodes.chatter
    codes = {a.code for a in sim.ecmo.alarms()}
    assert "ecmo.low_venous_pressure" in codes


def test_large_femoral_arterial_cannula_without_patent_dpc_drops_limb_nirs_and_flush_restores() -> None:
    r, sim = _run("ecpella_shock", 30)
    base = sim.ecmo.limb_nirs
    assert base is not None and base > 55
    sim.ecmo.cannulae.ret.size_fr = 19
    sim.apply_command(InjectFault(fault="dpc_occlusion", severity=1.0))
    r.run(240)
    assert sim.ecmo.limb_nirs < 45
    assert "ecmo.limb_ischemia" in {a.code for a in sim.ecmo.alarms()}
    assert sim.ecmo_circuit_map().cannulae.dpc.patent is False
    sim.apply_command(AdjustCannula(cannula="dpc", action="flush_dpc"))
    r.run(240)
    assert sim.ecmo.cannulae.dpc.patent
    assert sim.ecmo.limb_nirs > 55


def test_missing_dpc_with_19fr_return_drops_nirs() -> None:
    r, sim = _run("ecpella_shock", 5)
    sim.ecmo.cannulae.ret.size_fr = 19
    sim.ecmo.cannulae.dpc.present = False
    r.run(240)
    assert sim.ecmo.limb_nirs < 45
    with pytest.raises(ValueError):
        sim.apply_command(AdjustCannula(cannula="dpc", action="flush_dpc"))


def test_pulling_back_malpositioned_vv_cannula_reduces_recirculation() -> None:
    # The scenario's own event at T+60 s migrates the drainage cannula towards the return jet.
    r, sim = _run("vv_ecmo_recirculation", 75)
    assert sim.ecmo.cannula_malposition
    sep0 = sim.ecmo_circuit_map().cannulae.tip_separation_cm
    recirc0 = sim.ecmo.recirculation
    spo2_0 = sim.gas.spo2_lower
    for _ in range(4):
        sim.apply_command(AdjustCannula(cannula="venous", action="pullback_2cm"))
    r.run(60)
    m = sim.ecmo_circuit_map()
    assert m.cannulae.tip_separation_cm == pytest.approx(sep0 + 8.0)
    assert sim.ecmo.recirculation < recirc0 - 0.1
    assert sim.gas.spo2_lower > spo2_0
    assert m.cannulae.drainage.depth_offset_cm == pytest.approx(-8.0)


def test_oxygenator_exchange_stops_flow_then_clears_clot_and_air_needs_deair() -> None:
    r, sim = _run("vv_ecmo_recirculation", 5)
    sim.apply_command(InjectFault(fault="ecmo_membrane_clot", severity=1.0))
    r.run(20)
    assert sim.ecmo_circuit_map().nodes.clot
    sim.apply_command(EcmoCircuitAction(action="exchange_oxygenator"))
    r.run(10)
    assert sim.ecmo.flow_lpm < 0.2
    assert sim.ecmo_circuit_map().nodes.exchange_remaining_s > 0
    r.run(60)
    m = sim.ecmo_circuit_map()
    assert sim.ecmo.membrane_clot == 0 and not m.nodes.clot and m.nodes.pump_flow_lpm > 3.0

    sim.apply_command(InjectFault(fault="circuit_air", severity=1.0))
    r.run(5)
    assert sim.ecmo_circuit_map().nodes.air and sim.ecmo.flow_lpm < 0.2
    sim.apply_command(EcmoCircuitAction(action="deair_circuit"))
    r.run(15)
    assert not sim.ecmo_circuit_map().nodes.air and sim.ecmo.flow_lpm > 3.0


def test_scenario_cannula_spec_validates_and_applies(tmp_path) -> None:
    with pytest.raises(ValueError):
        CannulaConfig.model_validate({"configuration": "VA_Femoral", "drainage": {"site": "R femoral vein", "size_fr": 35, "tip": "RA"},
                                      "ret": {"site": "L femoral artery", "size_fr": 17, "tip": "distal aorta"}})
    data = json.loads((SCENARIO_DIR / "vv_ards_membrane_failure.json").read_text())
    data["scenario_id"] = "vv_small_drain"
    data["initial_devices"]["vv_ecmo"]["cannulae"] = {
        "configuration": "VV_Fem_Jugular",
        "drainage": {"site": "Right Femoral Vein", "size_fr": 19, "tip": "Intrahepatic IVC"},
        "ret": {"site": "Right IJ", "size_fr": 19, "tip": "SVC/RA junction"},
        "tip_separation_cm": 4,
    }
    (tmp_path / "vv_small_drain.json").write_text(json.dumps(data))
    r = build_simulation(load_scenario("vv_small_drain", tmp_path))
    r.run(2)
    m = r.sim.ecmo_circuit_map()
    assert m.cannulae.drainage.size_fr == 19 and m.cannulae.ret.size_fr == 19
    assert m.cannulae.tip_separation_cm == pytest.approx(4.0)
    assert m.cannulae.drainage_max_flow_lpm < 4.5


def test_inspect_summary_reads_cannulae_and_nodes() -> None:
    r, sim = _run("ecpella_shock", 5)
    text = circuit_summary(sim.frame())
    assert text.startswith("Cannulae:")
    assert "25 French" in text and "distal perfusion" in text.lower() and "NIRS" in text
