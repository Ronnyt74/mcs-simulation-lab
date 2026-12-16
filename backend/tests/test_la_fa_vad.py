"""Percutaneous transseptal left atrial-to-femoral artery centrifugal VAD (LA-FA, generic LA_FA_Transseptal):
LA unloading, afterload, RV / preload dependence, transseptal cannula migration (right-to-left shunt), limb ischaemia,
infusate, circuit oxygenator, commands, voice orders, imaging text and the Preset 15 debrief."""

from __future__ import annotations

import asyncio

import pytest

from app.ai.agent_core import CareTeamAgent, LocalRoomPort
from app.ai.debriefer import deterministic_report
from app.ai.guardrails import review
from app.ai.orders import ToolIntent, interpret
from app.ai.tools import ToolBridge, support_summary
from app.engine.mcs_coupling import MCSSimulation
from app.engine.oxygenation import saturation
from app.engine.patients import PRESETS
from app.engine.sim_runner import TICK_HZ, SimRunner
from app.models.commands import GiveVolume, InjectFault, InsertTemporaryVAD, SetPatient, SetTemporaryVAD, TransfuseBloodProduct
from app.models.timeline import Actor
from app.scenarios.loader import build_simulation, load_scenario
from tests.helpers import alarm_codes

DR = Actor(name="Dr Test", role="attending")


def _shock(extra: float = 400.0) -> MCSSimulation:
    p = PRESETS["cardiogenic_shock"]()
    sim = MCSSimulation(p.circulation, p.respiratory)
    sim.circ.add_volume(extra)
    sim.run(20)
    return sim


def _on_pump(rpm: float = 6500.0, **kw: object) -> MCSSimulation:
    sim = _shock()
    sim.attach_percutaneous_lvad(rpm, **kw)  # type: ignore[arg-type]
    sim.run(25)
    return sim


def _sat_upper(sim: MCSSimulation) -> float:
    return saturation(sim.gas.po2_upper)


# ------------------------------------------------------------------ haemodynamics
def test_la_drainage_unloads_the_left_atrium_and_raises_map() -> None:
    sim = _shock()
    h0 = sim.hemodynamics
    assert h0 is not None
    sim.attach_percutaneous_lvad(6500)
    sim.run(25)
    h1 = sim.hemodynamics
    assert h1 is not None and sim.temp_lvad is not None
    assert sim.temp_lvad.flow_lpm > 2.5
    assert h1.pcwp < h0.pcwp - 3  # LA decompressed
    assert h1.mean_arterial_pressure > h0.mean_arterial_pressure + 5
    assert h1.native_cardiac_output < h0.native_cardiac_output  # LV preload taken by the pump
    assert h1.pulse_pressure < h0.pulse_pressure


def test_more_speed_more_afterload_less_native_ejection_and_av_closing() -> None:
    """Same contractility: more retrograde femoral flow raises afterload and lowers LV preload, so native SV and AV opening fall."""
    sim = _on_pump(5000)
    h_lo = sim.hemodynamics
    sim.apply_command(SetTemporaryVAD(vad="lvad", speed_rpm=7300))
    sim.run(25)
    h_hi = sim.hemodynamics
    assert h_lo is not None and h_hi is not None
    assert h_hi.mean_arterial_pressure > h_lo.mean_arterial_pressure
    assert h_hi.native_stroke_volume < h_lo.native_stroke_volume
    assert h_hi.aortic_valve_open_ms < h_lo.aortic_valve_open_ms
    assert h_hi.pulse_pressure < 10


def test_volume_is_conserved_with_the_right_to_left_shunt() -> None:
    sim = _on_pump()
    v0 = sim.circ.total_volume
    sim.apply_command(InjectFault(fault="la_fa_cannula_migration", severity=1.0))
    sim.run(20)
    assert sim.circ.total_volume == pytest.approx(v0, rel=1e-3)


def test_hypovolaemia_causes_la_suction_and_volume_fixes_it() -> None:
    sim = _on_pump(7000)
    sim.apply_command(GiveVolume(ml=-900))
    sim.run(25)
    assert sim.temp_lvad is not None and sim.temp_lvad.chatter
    assert "temp_lvad.suction" in alarm_codes(sim)
    sim.apply_command(TransfuseBloodProduct(product="prbc", units=3))
    sim.apply_command(SetTemporaryVAD(vad="lvad", speed_rpm=6000))
    sim.run(40)
    assert not sim.temp_lvad.chatter


def test_pump_needs_the_rv_flow_falls_when_the_rv_fails() -> None:
    sim = _on_pump(6500)
    q0 = sim.temp_lvad.flow_lpm  # type: ignore[union-attr]
    # RV infarct with raised PVR: the RV cannot push blood through the lungs to the LA the pump drains.
    sim.apply_command(SetPatient(rv_contractility=0.06, pvr=0.25))
    sim.run(30)
    h = sim.hemodynamics
    assert h is not None and sim.temp_lvad is not None
    assert sim.temp_lvad.flow_lpm < q0 - 0.7
    assert h.cvp > 8 and h.pcwp < 5  # right side backs up, LA empty


# ------------------------------------------------------------------ transseptal migration
def test_cannula_migration_into_the_ra_desaturates_and_floods_the_la_and_reposition_restores() -> None:
    sim = _on_pump(6500)
    s0, p0 = _sat_upper(sim), sim.hemodynamics.pcwp  # type: ignore[union-attr]
    sim.apply_command(InjectFault(fault="la_fa_cannula_migration", severity=0.5))
    sim.run(25)
    st = sim._temp_lvad_status().percutaneous
    assert st is not None and st.inflow_position == "partial_ra"
    assert _sat_upper(sim) < s0 - 0.08
    assert saturation(sim.gas.po2_lower) <= _sat_upper(sim)  # femoral return reaches the lower body first
    assert (st.inflow_saturation or 1.0) < 0.75  # dark blood in the inflow line
    assert st.ra_shunt_lpm > 1.0
    assert sim.hemodynamics.pcwp > p0 + 4  # type: ignore[union-attr]
    # Turning the pump down shrinks the shunt.
    sim.apply_command(SetTemporaryVAD(vad="lvad", speed_rpm=4000))
    sim.run(20)
    assert sim._temp_lvad_status().percutaneous.ra_shunt_lpm < st.ra_shunt_lpm  # type: ignore[union-attr]
    sim.apply_command(SetTemporaryVAD(vad="lvad", reposition=True))
    sim.run(30)
    assert "temp_lvad.repositioning" in alarm_codes(sim)
    sim.run(75)
    assert sim.la_fa_vad is not None and sim.la_fa_vad.inflow_position == "la"
    sim.apply_command(SetTemporaryVAD(vad="lvad", speed_rpm=6500))
    sim.run(30)
    assert _sat_upper(sim) > s0 - 0.02
    with pytest.raises(ValueError):
        sim.apply_command(SetTemporaryVAD(vad="lvad", reposition=True))  # already in the LA


# ------------------------------------------------------------------ limb, infusate, anticoagulation
def test_limb_ischaemia_with_17fr_and_distal_perfusion_restores_the_leg() -> None:
    sim = _on_pump(6000, arterial_fr=17, limb_risk=0.9)
    sim.run(120)
    lafa = sim.la_fa_vad
    assert lafa is not None and lafa.limb_nirs < 45
    assert "temp_lvad.limb_ischemia" in alarm_codes(sim)
    sim.apply_command(SetTemporaryVAD(vad="lvad", distal_perfusion=True))
    sim.run(150)
    assert lafa.limb_nirs > 55
    assert "temp_lvad.limb_ischemia" not in alarm_codes(sim)
    small = _on_pump(6000, arterial_fr=15, limb_risk=0.9)
    small.run(120)
    assert small.la_fa_vad is not None and small.la_fa_vad.limb_nirs > lafa.limb_nirs - 30  # 15 Fr obstructs less
    assert small.temp_lvad is not None and sim.temp_lvad is not None


def test_15fr_return_limits_flow() -> None:
    a, b = _on_pump(7000, arterial_fr=17), _on_pump(7000, arterial_fr=15)
    assert b.temp_lvad.flow_lpm < a.temp_lvad.flow_lpm - 0.3  # type: ignore[union-attr]


def test_infusate_occlusion_alarm_seal_clot_and_clearing() -> None:
    sim = _on_pump(6000)
    sim.apply_command(InjectFault(fault="la_fa_infusate_occlusion", severity=1.0))
    sim.run(5)
    assert "temp_lvad.infusate_high_pressure" in alarm_codes(sim)
    sim.run(60)
    assert "temp_lvad.seal" in alarm_codes(sim)
    lafa = sim.la_fa_vad
    assert lafa is not None
    clot = lafa.thrombus
    assert clot > 0.05
    sim.apply_command(SetTemporaryVAD(vad="lvad", infusate_action="clear_line"))
    sim.run(5)
    assert "temp_lvad.infusate_high_pressure" not in alarm_codes(sim)
    sim.apply_command(InjectFault(fault="la_fa_infusate_disconnect", severity=1.0))
    sim.run(3)
    assert "temp_lvad.infusate_low_pressure" in alarm_codes(sim)
    sim.apply_command(SetTemporaryVAD(vad="lvad", infusate_action="change_bag"))
    sim.run(3)
    assert "temp_lvad.infusate_low_pressure" not in alarm_codes(sim)


def test_no_systemic_anticoagulation_slowly_clots_the_pump() -> None:
    sim = _on_pump(6000)
    lafa = sim.la_fa_vad
    assert lafa is not None
    t0 = lafa.thrombus
    sim.run(120)
    assert lafa.thrombus > t0 + 0.02  # no heparin running in this patient


# ------------------------------------------------------------------ oxygenator
def test_circuit_oxygenator_lifts_lower_body_saturation_in_lung_failure() -> None:
    sim = _on_pump(6500)
    sim.gas.params.shunt_fraction = 0.45
    sim.run(25)
    s_low = saturation(sim.gas.po2_lower)
    sim.apply_command(SetTemporaryVAD(vad="lvad", oxygenator=True))
    sim.apply_command(SetTemporaryVAD(vad="lvad", sweep_lpm=3.0, fio2=1.0))
    sim.run(25)
    st = sim._temp_lvad_status()
    assert st.oxygenator and st.post_oxygenator_saturation is not None and st.post_oxygenator_saturation > 0.97
    assert saturation(sim.gas.po2_lower) > s_low + 0.05


# ------------------------------------------------------------------ commands and scenario
def test_insert_command_limits_and_ecmo_exclusion() -> None:
    sim = _shock()
    sim.apply_command(InsertTemporaryVAD(config="LVAD", cannula="LA_FA_Transseptal", speed_rpm=5000, arterial_fr=15))
    lafa = sim.la_fa_vad
    assert lafa is not None and lafa.arterial_fr == 15 and lafa.cannula == "LA_FA_Transseptal"
    with pytest.raises(ValueError):
        sim.apply_command(SetTemporaryVAD(vad="lvad", speed_rpm=2000))
    sim.apply_command(SetTemporaryVAD(vad="lvad", speed_rpm=7500))
    st = sim.frame().temp_lvad
    assert st is not None and st.outflow_site == "femoral" and st.percutaneous is not None
    other = _shock()
    other.attach_ecmo("VA", 3000)
    with pytest.raises(ValueError):
        other.attach_percutaneous_lvad()
    surgical = _shock()
    surgical.attach_temporary_vad("LVAD", 3000)
    with pytest.raises(ValueError):
        surgical.apply_command(SetTemporaryVAD(vad="lvad", distal_perfusion=True))


def test_preset_15_loads_with_heparin_and_no_pump_clot() -> None:
    r = build_simulation(load_scenario("preset_la_fa_vad_shock"))
    r.run(25)
    lafa = r.sim.la_fa_vad
    assert lafa is not None and lafa.speed_set == 6000 and lafa.arterial_fr == 17
    assert lafa.systemic_anticoag and lafa.thrombus < 0.02


# ------------------------------------------------------------------ voice orders, guardrails, readouts
def test_orders_route_to_the_la_fa_pump() -> None:
    r = build_simulation(load_scenario("preset_la_fa_vad_shock"))
    r.run(5)
    frame = r.sim.frame()
    def first(text: str) -> object:
        return interpret(text, frame).intents[0]
    assert first("readvance the transseptal cannula into the left atrium") == ToolIntent("adjust_temporary_vad", {"vad": "lvad", "reposition_cannula": True})
    assert first("clear the infusate line") == ToolIntent("adjust_temporary_vad", {"vad": "lvad", "infusate_action": "clear_line"})
    assert first("hang a new infusate bag") == ToolIntent("adjust_temporary_vad", {"vad": "lvad", "infusate_action": "change_bag"})
    assert first("place a distal perfusion catheter") == ToolIntent("adjust_temporary_vad", {"vad": "lvad", "distal_perfusion": True})
    assert first("tandem to 5500") == ToolIntent("adjust_temporary_vad", {"vad": "lvad", "target_rpm": 5500})
    assert first("perfusion, check the tandemheart") == ToolIntent("request_diagnostic_update", {"type": "circuit_check"})


def test_guardrail_flags_speed_up_with_a_migrated_cannula() -> None:
    sim = _on_pump(6000)
    sim.apply_command(InjectFault(fault="la_fa_cannula_migration", severity=0.5))
    sim.run(10)
    frame = sim.frame()
    c = review(SetTemporaryVAD(vad="lvad", speed_rpm=6500), frame)
    assert c is not None and "dark" in c.text and "inflow sat" in c.text
    assert "right atrium" not in c.text  # reports what is seen, not where the cannula is


def test_tool_bridge_reads_and_repositions() -> None:
    async def run() -> tuple[str, str, str]:
        r = SimRunner("lafa_t", "preset_la_fa_vad_shock")
        for _ in range(2 * TICK_HZ):
            r.tick()
        await r.submit(InjectFault(fault="la_fa_cannula_migration", severity=1.0), DR, "ui")
        for _ in range(15 * TICK_HZ):
            r.tick()
        bridge = ToolBridge(LocalRoomPort(r))
        chk = await bridge.request_diagnostic_update("circuit_check")
        echo = await bridge.request_diagnostic_update("tee_status")
        res = await bridge.adjust_temporary_vad(vad="lvad", reposition_cannula=True)
        return chk.speech, echo.speech, res.status

    check, echo, status = asyncio.run(run())
    assert "LA-FA pump" in check and "DARK" in check and "Infusate" in check
    assert "RIGHT ATRIUM" in echo
    assert status == "done"


# ------------------------------------------------------------------ preset debrief
def test_preset_15_debrief() -> None:
    async def run() -> dict:
        r = SimRunner("lafa_d", "preset_la_fa_vad_shock")
        agent = CareTeamAgent(LocalRoomPort(r))
        for tick in range(int(470 * TICK_HZ)):
            t = tick / TICK_HZ
            if tick == 55 * TICK_HZ:
                await agent.handle("check the circuit", DR)
            if tick == 60 * TICK_HZ:
                await r.submit(TransfuseBloodProduct(product="prbc", units=3), DR, "ui")
            if tick == 185 * TICK_HZ:
                await agent.handle("echo please", DR)
            if tick == 190 * TICK_HZ:
                await r.submit(SetTemporaryVAD(vad="lvad", speed_rpm=4000), DR, "ui")
            if tick == 195 * TICK_HZ:
                await r.submit(SetTemporaryVAD(vad="lvad", reposition=True), DR, "ui")
            if tick == 300 * TICK_HZ:
                await r.submit(SetTemporaryVAD(vad="lvad", speed_rpm=5600), DR, "ui")
            if t == 360:
                await r.submit(SetTemporaryVAD(vad="lvad", distal_perfusion=True), DR, "ui")
            if t == 420:
                await r.submit(SetTemporaryVAD(vad="lvad", infusate_action="clear_line"), DR, "ui")
            r.tick()
        return r.end_session()

    s = asyncio.run(run())
    keys = {b["key"] for b in s["breaches"]}
    assert {"tvad_suction", "la_fa_malposition", "limb_ischemia", "la_fa_infusate"} <= keys
    rep = deterministic_report(s)
    status = {c.id: c.status for c in rep.critical_actions}
    for item in ("lafa_suction_check", "lafa_preload", "lafa_no_speed_up", "lafa_migration_recognised",
                 "lafa_migration_fixed", "lafa_limb", "lafa_infusate"):
        assert status[item] == "pass", (item, status[item])
