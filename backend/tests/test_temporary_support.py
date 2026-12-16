"""Right-sided microaxial pump (RA -> PA axial pump) and temporary centrifugal VADs (RVAD dual-lumen RA -> PA, LVAD LA/LV -> aorta):
haemodynamic coupling, conservation, alarms and faults, presets 6 and 7, voice tools and debrief items."""

from __future__ import annotations

import asyncio

import pytest

from app.ai.agent_core import CareTeamAgent, LocalRoomPort
from app.ai.debriefer import deterministic_report
from app.ai.guardrails import review
from app.ai.orders import ToolIntent, interpret
from app.ai.tools import ToolBridge, support_summary
from app.engine.mcs_coupling import MCSSimulation
from app.engine.patients import PRESETS
from app.engine.sim_runner import TICK_HZ, SimRunner
from app.models.commands import (
    GiveVolume,
    InjectFault,
    InsertImpella,
    InsertTemporaryVAD,
    RelieveTamponade,
    SetImpella,
    SetPatient,
    SetTemporaryVAD,
    TransfuseBloodProduct,
)
from app.models.timeline import Actor
from app.scenarios.loader import build_simulation, load_scenario
from tests.helpers import alarm_codes

DR = Actor(name="Dr Test", role="attending")


def _rv_infarct() -> MCSSimulation:
    return build_simulation(load_scenario("preset_rv_failure_impella_rp")).sim


def _bivad_patient(lvad: float | None = 3600, rvad: float | None = 2700, extra: float = 400) -> MCSSimulation:
    p = PRESETS["cardiogenic_shock"]()
    sim = MCSSimulation(p.circulation, p.respiratory)
    sim.circ.add_volume(extra)
    if lvad is not None:
        sim.attach_temporary_vad("LVAD", lvad)
    if rvad is not None:
        sim.attach_temporary_vad("RVAD", rvad)
    sim.run(25)
    return sim


# ------------------------------------------------------------------ Impella RP
def test_impella_rp_unloads_the_ra_and_raises_output_in_rv_failure() -> None:
    sim = _rv_infarct()
    h0 = sim.hemodynamics
    assert h0 is not None and h0.cvp > h0.pcwp + 5 and h0.mean_arterial_pressure < 60  # isolated RV failure
    sim.apply_command(SetImpella(device="impella_rp", p_level=7))
    sim.run(30)
    h1 = sim.hemodynamics
    assert h1 is not None
    assert sim.impella_rp is not None and sim.impella_rp.flow_lpm > 3.0
    assert h1.total_systemic_flow > h0.total_systemic_flow + 0.5
    assert h1.cvp < h0.cvp and h1.pa_mean > h0.pa_mean and h1.pcwp > h0.pcwp  # RA emptied into the PA, LV fills
    assert h1.mean_arterial_pressure > h0.mean_arterial_pressure + 4


def test_impella_rp_migration_shows_rv_signal_loses_effect_and_repositioning_restores_it() -> None:
    sim = _rv_infarct()
    sim.apply_command(SetImpella(device="impella_rp", p_level=6))
    sim.run(25)
    good = sim.hemodynamics
    assert good is not None
    sim.apply_command(InjectFault(fault="impella_rp_migration"))
    sim.run(25)
    bad = sim.hemodynamics
    assert bad is not None and "impella_rp.position" in alarm_codes(sim)
    assert bad.total_systemic_flow < good.total_systemic_flow - 0.3
    st = sim.impella_rp.status()  # type: ignore[union-attr]
    assert st.placement_signal_systolic - st.placement_signal_diastolic > 2  # RV-shaped, not a flat PA signal
    sim.apply_command(SetImpella(device="impella_rp", position="correct"))
    sim.run(25)
    assert sim.hemodynamics.total_systemic_flow == pytest.approx(good.total_systemic_flow, abs=0.2)  # type: ignore[union-attr]
    assert "impella_rp.position" not in alarm_codes(sim)


def test_impella_rp_suction_from_underfilled_ra() -> None:
    sim = _rv_infarct()
    sim.apply_command(SetImpella(device="impella_rp", p_level=9))
    sim.apply_command(GiveVolume(ml=-900))
    sim.run(30)
    assert "impella_rp.suction" in alarm_codes(sim)
    sim.apply_command(SetImpella(device="impella_rp", p_level=3))
    sim.apply_command(GiveVolume(ml=900))
    sim.run(30)
    assert "impella_rp.suction" not in alarm_codes(sim)


def test_left_and_right_impella_coexist_and_commands_target_the_right_pump() -> None:
    sim = _rv_infarct()
    sim.apply_command(InsertImpella(model="CP", p_level=2))
    sim.apply_command(SetImpella(device="impella_rp", p_level=5))
    assert sim.impella is not None and sim.impella.p_level == 2 and sim.impella_rp.p_level == 5  # type: ignore[union-attr]
    with pytest.raises(ValueError):
        sim.apply_command(SetImpella(device="impella_rp", position="in_aorta"))
    with pytest.raises(ValueError):
        sim.attach_temporary_vad("RVAD")  # one right-sided pump at a time


# ------------------------------------------------------------------ temporary VADs
def test_volume_is_conserved_with_all_right_sided_and_temporary_devices() -> None:
    sim = _bivad_patient()
    v0 = sim.circ.total_volume
    sim.run(10)
    assert sim.circ.total_volume == pytest.approx(v0, abs=0.5)


def test_la_drained_lvad_lowers_pcwp_and_raises_flow_but_leaves_lv_stasis() -> None:
    base = _bivad_patient(lvad=None, rvad=None, extra=1000)
    h0 = base.hemodynamics
    assert h0 is not None and h0.mean_arterial_pressure < 70
    sim = _bivad_patient(lvad=3400, rvad=None, extra=1000)
    h = sim.hemodynamics
    assert h is not None
    assert h.mean_arterial_pressure > h0.mean_arterial_pressure + 15 and h.pcwp < h0.pcwp - 5
    assert h.aortic_valve_closed
    # LA drainage does not wash the LV: the unvented stasis alarm stays high priority.
    assert "patient.av_closed" in alarm_codes(sim) and "patient.av_closed_vented" not in alarm_codes(sim)


def test_rvad_outpacing_lvad_floods_the_left_atrium() -> None:
    sim = _bivad_patient()
    p0 = sim.hemodynamics.pcwp  # type: ignore[union-attr]
    sim.apply_command(SetTemporaryVAD(vad="rvad", speed_rpm=4300))
    sim.run(25)
    assert sim.rvad.flow_lpm > 5.0  # type: ignore[union-attr]
    assert sim.hemodynamics.pcwp > p0 + 8  # type: ignore[union-attr]
    assert "patient.pcwp_high" in alarm_codes(sim)
    line = support_summary(sim.frame())
    assert "with LVAD flow" in line and "PCWP" in line and "not keeping up" not in line  # numbers, no interpretation


def test_bleeding_causes_inflow_chatter_and_blood_resolves_it() -> None:
    sim = _bivad_patient()
    sim.apply_command(GiveVolume(ml=-700))
    sim.run(40)
    codes = alarm_codes(sim)
    assert {"rvad.suction", "temp_lvad.suction"} & codes
    assert sim.temp_lvad.mean_inlet_pressure < -60  # type: ignore[union-attr]
    sim.apply_command(TransfuseBloodProduct(product="prbc", units=2))
    sim.run(40)
    codes = alarm_codes(sim)
    assert not {"rvad.suction", "temp_lvad.suction"} & codes


def test_tamponade_on_bivad_equalises_pressures_and_reexploration_relieves_it() -> None:
    sim = _bivad_patient()
    map0 = sim.hemodynamics.mean_arterial_pressure  # type: ignore[union-attr]
    sim.apply_command(SetPatient(pericardial_pressure=12))
    sim.run(30)
    h = sim.hemodynamics
    assert h is not None and abs(h.cvp - h.pcwp) <= 3 and h.mean_arterial_pressure < map0 - 25
    sim.apply_command(RelieveTamponade())
    sim.run(30)
    assert sim.hemodynamics.pericardial_pressure == 12  # type: ignore[union-attr]  # set-up time
    sim.run(45)
    assert sim.hemodynamics.pericardial_pressure == 0 and sim.hemodynamics.mean_arterial_pressure > 75  # type: ignore[union-attr]
    with pytest.raises(ValueError):
        sim.apply_command(RelieveTamponade())


def test_power_failure_backflow_hand_crank_and_restore() -> None:
    sim = _bivad_patient()
    sim.apply_command(InjectFault(fault="temp_lvad_power_failure"))
    sim.run(10)
    assert sim.temp_lvad.flow_lpm < 0  # type: ignore[union-attr]  # non-occlusive pump: aorta -> LA backflow
    assert "temp_lvad.power_failure" in alarm_codes(sim)
    with pytest.raises(ValueError):
        sim.apply_command(SetTemporaryVAD(vad="rvad", hand_crank=True))  # console still powered
    sim.apply_command(SetTemporaryVAD(vad="lvad", hand_crank=True))
    sim.run(10)
    assert sim.temp_lvad.flow_lpm > 2.0 and "temp_lvad.hand_crank" in alarm_codes(sim)  # type: ignore[union-attr]
    sim.apply_command(SetTemporaryVAD(vad="lvad", restore_power=True))
    sim.run(10)
    assert sim.temp_lvad.speed == 3600 and not {"temp_lvad.hand_crank", "temp_lvad.power_failure"} & alarm_codes(sim)  # type: ignore[union-attr]


def test_rvad_outflow_migration_and_circuit_thrombus() -> None:
    sim = _bivad_patient()
    q = sim.rvad.flow_lpm  # type: ignore[union-attr]
    pa = sim.hemodynamics.pa_mean  # type: ignore[union-attr]
    sim.apply_command(InjectFault(fault="rvad_outflow_migration"))
    sim.run(20)
    assert "rvad.position" in alarm_codes(sim) and sim.hemodynamics.pa_mean < pa  # type: ignore[union-attr]
    sim.apply_command(SetTemporaryVAD(vad="rvad", reposition=True))
    sim.apply_command(InjectFault(fault="rvad_circuit_thrombus", severity=0.6))
    sim.run(20)
    assert sim.rvad.position == "correct" and sim.rvad.flow_lpm < q - 0.5  # type: ignore[union-attr]
    assert "rvad.circuit_thrombus" in alarm_codes(sim)


def test_insert_commands_and_limits() -> None:
    sim = _rv_infarct()
    with pytest.raises(ValueError):
        sim.apply_command(InsertTemporaryVAD(config="RVAD"))  # Impella RP already supports the RV
    sim.apply_command(InsertTemporaryVAD(config="LVAD", speed_rpm=3000, inflow_site="lv"))
    assert sim.temp_lvad is not None and sim.temp_lvad.cannula == "LV_apex_to_aorta"
    sim.run(5)
    f = sim.frame()
    assert f.temp_lvad is not None and f.waveforms.temp_lvad_flow


# ------------------------------------------------------------------ AI layer
def test_orders_route_to_the_right_pumps() -> None:
    sim = _bivad_patient()
    f = sim.frame()
    i = interpret("rvad speed to 2900", f).intents[0]
    assert isinstance(i, ToolIntent) and i.tool == "adjust_temporary_vad" and i.args == {"vad": "rvad", "target_rpm": 2900}
    i = interpret("lvad down to 3400", f).intents[0]
    assert isinstance(i, ToolIntent) and i.args == {"vad": "lvad", "target_rpm": 3400}
    i = interpret("re-explore the chest", f).intents[0]
    assert isinstance(i, ToolIntent) and i.tool == "relieve_tamponade"
    rp = _rv_infarct().frame()
    i = interpret("impella to p6", rp).intents[0]
    assert isinstance(i, ToolIntent) and i.tool == "adjust_impella_settings" and i.args == {"device": "impella_rp", "p_level": 6}


def test_guardrails_on_temporary_vads() -> None:
    f = _bivad_patient().frame()
    assert review(SetTemporaryVAD(vad="rvad", speed_rpm=3000), f) is None
    unbalanced = _bivad_patient(lvad=3000, rvad=3600).frame()
    c = review(SetTemporaryVAD(vad="rvad", speed_rpm=3800), unbalanced)
    assert c is not None and "LVAD" in c.text  # right side already at the left-sided flow
    assert review(SetTemporaryVAD(vad="lvad", speed_rpm=0), f) is not None
    assert review(SetTemporaryVAD(vad="lvad", speed_rpm=3800), f) is None
    assert review(SetTemporaryVAD(vad="lvad", speed_rpm=4500), f) is not None  # 900 rpm jump


def test_tool_bridge_reads_and_adjusts_temporary_support() -> None:
    async def run() -> tuple[str, str, str]:
        r = SimRunner("tv", "preset_temporary_bivad_bleeding")
        for _ in range(2 * TICK_HZ):
            r.tick()
        bridge = ToolBridge(LocalRoomPort(r))
        chk = await bridge.request_diagnostic_update("circuit_check")
        res = await bridge.adjust_temporary_vad(vad="lvad", target_rpm=3800)
        echo = await bridge.request_diagnostic_update("tee_status")
        return chk.speech, res.status, echo.speech

    check, status, echo = asyncio.run(run())
    assert check.startswith("Temporary support:") and "RVAD" in check and "LVAD" in check
    assert status == "done"
    assert "left atrial inflow" in echo


# ------------------------------------------------------------------ presets and debrief
def test_bivad_preset_debrief() -> None:
    async def run() -> dict:
        r = SimRunner("dbv", "preset_temporary_bivad_bleeding")
        agent = CareTeamAgent(LocalRoomPort(r))
        for tick in range(int(240 * TICK_HZ)):
            if tick == 75 * TICK_HZ:
                await agent.handle("check the circuit", DR)
            if tick == 80 * TICK_HZ:
                await r.submit(TransfuseBloodProduct(product="prbc", units=2), DR, "ui")
            if tick == 165 * TICK_HZ:
                await agent.handle("echo please", DR)
            if tick == 170 * TICK_HZ:
                await agent.handle("call surgery to re-explore the chest", DR)
            r.tick()
        return r.end_session()

    s = asyncio.run(run())
    keys = {b["key"] for b in s["breaches"]}
    assert {"tvad_suction", "tamponade"} <= keys
    rep = deterministic_report(s)
    status = {c.id: c.status for c in rep.critical_actions}
    assert status["tvad_assess"] == "pass" and status["tvad_preload"] == "pass"
    assert status["tvad_no_speed_up"] == "pass" and status["tvad_tamponade_echo"] == "pass"
    assert status["tvad_reexplore"] == "pass"


def test_rp_preset_loads_and_logs_migration() -> None:
    async def run() -> dict:
        r = SimRunner("dbr", "preset_rv_failure_impella_rp")
        agent = CareTeamAgent(LocalRoomPort(r))
        for tick in range(int(190 * TICK_HZ)):
            if tick == 20 * TICK_HZ:
                await agent.handle("impella rp to p5", DR)
            if tick == 140 * TICK_HZ:
                await agent.handle("check the circuit", DR)
            if tick == 150 * TICK_HZ:
                await agent.handle("reposition the impella", DR)
            r.tick()
        return r.end_session()

    s = asyncio.run(run())
    assert "impella_rp_malposition" in {b["key"] for b in s["breaches"]}
    status = {c.id: c.status for c in deterministic_report(s).critical_actions}
    assert status["rp_escalate"] == "pass" and status["rp_check_position"] == "pass" and status["rp_reposition"] == "pass"


# ------------------------------------------------------------------ oxy-RVAD (oxygenator in the RVAD circuit)
def _hypoxic_rvad(rpm: float = 3000) -> MCSSimulation:
    """RVAD patient with severe ARDS physiology: big shunt, poor ventilation, FiO2 0.6."""
    p = PRESETS["healthy_adult"]()
    sim = MCSSimulation(p.circulation, p.respiratory)
    sim.apply_command(SetPatient(shunt_fraction=0.45, alveolar_ventilation_lpm=2.5, ventilator_fio2=0.6))
    sim.circ.add_volume(300)
    sim.attach_temporary_vad("RVAD", rpm)
    sim.run(30)
    return sim


def test_oxy_rvad_oxygenates_pa_blood_and_sweep_clears_co2() -> None:
    sim = _hypoxic_rvad()
    f0 = sim.frame()
    assert f0.rvad is not None and not f0.rvad.oxygenator and f0.rvad.pre_oxygenator_saturation is None
    q0 = f0.rvad.flow_lpm
    spo2_0, paco2_0 = f0.oxygenation.spo2_right_radial, f0.oxygenation.paco2
    assert spo2_0 < 0.90 and paco2_0 > 60
    sim.apply_command(SetTemporaryVAD(vad="rvad", oxygenator=True, sweep_lpm=3, fio2=1.0))
    sim.run(60)
    f1 = sim.frame()
    r = f1.rvad
    assert r is not None and r.oxygenator
    assert r.flow_lpm < q0  # the membrane adds circuit resistance
    assert r.post_oxygenator_saturation is not None and r.pre_oxygenator_saturation is not None
    assert r.post_oxygenator_saturation > 0.99 > r.pre_oxygenator_saturation
    assert 5 < (r.transmembrane_pressure_mmhg or 0) < 30  # clean membrane
    assert f1.oxygenation.spo2_right_radial > spo2_0 + 0.07
    assert f1.oxygenation.svo2 > f0.oxygenation.svo2
    assert f1.oxygenation.paco2 < paco2_0 - 30
    # More sweep clears more CO2 without changing oxygenation much.
    sim.apply_command(SetTemporaryVAD(vad="rvad", sweep_lpm=6))
    sim.run(60)
    f2 = sim.frame()
    assert f2.oxygenation.paco2 < f1.oxygenation.paco2 - 8
    # Lower FdO2 gives a lower post-oxygenator PO2 / SpO2.
    sim.apply_command(SetTemporaryVAD(vad="rvad", fio2=0.3))
    sim.run(60)
    f3 = sim.frame()
    assert f3.oxygenation.pao2_right_radial < f2.oxygenation.pao2_right_radial - 10
    assert f3.rvad is not None and f3.rvad.fio2 == 0.3


def test_oxy_rvad_membrane_clot_exchange_and_sweep_failure() -> None:
    sim = _hypoxic_rvad()
    sim.apply_command(SetTemporaryVAD(vad="rvad", oxygenator=True, sweep_lpm=3))
    sim.run(60)
    clean = sim.frame()
    sim.apply_command(InjectFault(fault="rvad_oxygenator_clot", severity=0.6))
    sim.run(60)
    f = sim.frame()
    assert f.rvad is not None and (f.rvad.transmembrane_pressure_mmhg or 0) > 50
    assert f.rvad.flow_lpm < clean.rvad.flow_lpm - 0.5  # type: ignore[union-attr]
    assert "rvad.high_delta_p" in alarm_codes(sim)
    assert f.oxygenation.spo2_right_radial < clean.oxygenation.spo2_right_radial
    sim.apply_command(SetTemporaryVAD(vad="rvad", exchange_oxygenator=True))
    with pytest.raises(ValueError):
        sim.apply_command(SetTemporaryVAD(vad="rvad", exchange_oxygenator=True))
    sim.run(10)
    f = sim.frame()
    assert f.rvad is not None and abs(f.rvad.flow_lpm) < 0.05 and "rvad.oxygenator_exchange" in alarm_codes(sim)
    sim.run(60)
    f = sim.frame()
    assert f.rvad is not None and f.rvad.oxygenator_exchange_remaining_s == 0
    assert (f.rvad.transmembrane_pressure_mmhg or 0) < 30 and sim.rvad.membrane_clot == 0.0  # type: ignore[union-attr]
    # Sweep gas failure: no gas exchange, high-priority alarm, SpO2 falls back.
    sim.apply_command(InjectFault(fault="rvad_sweep_failure", severity=1))
    sim.run(60)
    f = sim.frame()
    assert "rvad.sweep_off" in alarm_codes(sim)
    assert f.oxygenation.spo2_right_radial < clean.oxygenation.spo2_right_radial - 0.05
    assert f.rvad.pre_oxygenator_saturation == f.rvad.post_oxygenator_saturation  # type: ignore[union-attr]


def test_oxy_rvad_limits_and_scenario_config() -> None:
    sim = _bivad_patient()
    with pytest.raises(ValueError):
        sim.apply_command(SetTemporaryVAD(vad="lvad", oxygenator=True))  # RVAD circuit only
    with pytest.raises(ValueError):
        sim.apply_command(SetTemporaryVAD(vad="rvad", sweep_lpm=3))  # no oxygenator yet
    sim.apply_command(SetTemporaryVAD(vad="rvad", oxygenator=True))
    sim.apply_command(SetTemporaryVAD(vad="rvad", oxygenator=False))
    assert sim.rvad is not None and not sim.rvad.oxygenator
    from app.scenarios.loader import Scenario

    data = load_scenario("preset_temporary_bivad_bleeding").model_dump()
    data["devices"]["temporary_rvad"].update(oxygenator=True, sweep_lpm=4.0, fio2=0.8)
    built = build_simulation(Scenario.model_validate(data)).sim
    assert built.rvad is not None and built.rvad.oxygenator and built.rvad.sweep_lpm == 4.0 and built.rvad.fio2 == 0.8


def test_oxy_rvad_orders_guardrails_and_readout() -> None:
    sim = _hypoxic_rvad()
    f = sim.frame()
    i = interpret("splice an oxygenator into the rvad", f).intents[0]
    assert isinstance(i, ToolIntent) and i.args == {"vad": "rvad", "oxygenator": True}
    sim.apply_command(SetTemporaryVAD(vad="rvad", oxygenator=True, sweep_lpm=3))
    sim.run(20)
    f = sim.frame()
    i = interpret("rvad sweep to 5", f).intents[0]
    assert isinstance(i, ToolIntent) and i.tool == "adjust_temporary_vad" and i.args == {"vad": "rvad", "sweep_gas": 5.0}
    i = interpret("blender to 80", f).intents[0]  # no ECMO: the blender is the RVAD oxygenator's
    assert isinstance(i, ToolIntent) and i.args == {"vad": "rvad", "fdo2": 0.8}
    i = interpret("change out the oxygenator", f).intents[0]
    assert isinstance(i, ToolIntent) and i.args == {"vad": "rvad", "exchange_oxygenator": True}
    assert review(SetTemporaryVAD(vad="rvad", sweep_lpm=4), f) is None
    assert review(SetTemporaryVAD(vad="rvad", sweep_lpm=0), f) is not None
    assert review(SetTemporaryVAD(vad="rvad", exchange_oxygenator=True), f) is not None
    assert review(SetTemporaryVAD(vad="rvad", oxygenator=False), f) is not None
    text = support_summary(f)
    assert "RVAD oxygenator: sweep 3 L/min" in text and "post 100%" in text
