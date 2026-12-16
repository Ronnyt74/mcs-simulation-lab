"""IABP + durable LVAD completion (CLAUDE.md 3.D / 3.E): console controls, waveform landmarks,
timing penalties inside the console's +/-100 ms range, trigger / gas-loss faults, LVAD alarms,
driveline, speed ramp study, scenario presets 4 and 5, AI voice tools, debrief rubrics and the
WebSocket path for all five device families."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.ai.agent_core import CareTeamAgent, LocalRoomPort
from app.ai.debriefer import classify_order, deterministic_report
from app.ai.tools import ToolBridge
from app.engine.event_logger import compute_metrics
from app.engine.mcs_coupling import MCSSimulation
from app.engine.sim_runner import TICK_HZ, SimRunner
from app.main import app
from app.models.commands import InjectFault, InsertIABP, RemoveDevice, SetHeartMate3, SetIABP, SetInfusion
from app.models.telemetry import AlarmPriority
from app.models.timeline import AI_NURSE, Actor
from app.scenarios.loader import build_simulation, load_scenario
from tests.helpers import advanced_hf, alarm_codes, hemo, lv_failure

DR = Actor(name="Dr Test", role="attending")


def _run(coro):  # noqa: ANN001, ANN202
    return asyncio.run(coro)


# ================================================================== IABP
def _iabp(inflate: float = 0, deflate: float = 0, ratio: int = 2, seconds: float = 15, **kw) -> MCSSimulation:  # noqa: ANN003
    sim = lv_failure()
    sim.attach_iabp(ratio=ratio)
    sim.apply_command(SetIABP(inflate_offset_ms=inflate, deflate_offset_ms=deflate, **kw))
    sim.run(seconds)
    return sim


def _peak_volume(sim: MCSSimulation, seconds: float = 2.0) -> float:
    peak = 0.0
    for _ in range(int(seconds / sim.dt)):
        sim.step()
        peak = max(peak, sim.iabp.volume)
    return peak


@pytest.fixture(scope="module")
def iabp_ok() -> MCSSimulation:
    return _iabp()


def test_arterial_landmarks_are_reported(iabp_ok: MCSSimulation) -> None:
    s = iabp_ok.frame().iabp
    assert s is not None
    for v in (s.unassisted_systole, s.dicrotic_notch, s.diastolic_augmentation, s.assisted_aortic_end_diastolic, s.assisted_systole):
        assert v is not None
    assert s.diastolic_augmentation > s.dicrotic_notch  # augmentation peak rises above the notch
    assert s.assisted_aortic_end_diastolic < s.unassisted_aortic_end_diastolic  # BAEDP < PAEDP
    assert s.assisted_systole <= s.unassisted_systole  # afterload reduction
    assert s.trigger == "ecg" and s.augmentation_pct == 100 and not s.trigger_lost


def test_timing_penalties_within_console_range(iabp_ok: MCSSimulation) -> None:
    ok = iabp_ok.iabp.metrics()
    ok_h = hemo(iabp_ok)
    early_inf = _iabp(inflate=-100)
    assert hemo(early_inf).native_stroke_volume < 0.8 * ok_h.native_stroke_volume  # premature AV closure
    assert hemo(early_inf).pcwp > ok_h.pcwp + 1 and hemo(early_inf).lvedp > ok_h.lvedp + 1
    late_inf = _iabp(inflate=100)
    assert late_inf.iabp.metrics()["diastolic_augmentation"] < ok["diastolic_augmentation"] - 3  # blunted
    late_def = _iabp(deflate=100)
    m = late_def.iabp.metrics()
    assert m["assisted_systole"] > m["unassisted_systole"]  # elevated assisted systole
    assert m["assisted_aortic_end_diastolic"] > m["unassisted_aortic_end_diastolic"]  # LV ejects against the balloon
    early_def = _iabp(deflate=-100)
    assert early_def.frame().iabp.retrograde_coronary_flow_risk
    assert early_def.iabp.timing_assessment == "early_deflation"


def test_assist_ratio_1_to_3_and_augmentation_volume() -> None:
    sim = _iabp(ratio=3)
    pattern = [r.assisted_diastole for r in sim.iabp.records[-9:]]
    assert pattern.count(True) == 3
    half = _iabp(augmentation_pct=50)
    full = _iabp()
    assert half.iabp.metrics()["diastolic_augmentation"] < full.iabp.metrics()["diastolic_augmentation"] - 3
    assert _peak_volume(half) == pytest.approx(20.0, abs=0.5) and _peak_volume(full) == pytest.approx(40.0, abs=0.5)


def test_ecg_trigger_loss_and_switch_to_pressure_trigger() -> None:
    sim = _iabp(ratio=1, seconds=8)
    sim.apply_command(InjectFault(fault="iabp_trigger_loss", severity=1))
    sim.run(4)
    alarms = {a.code: a for a in sim.alarms()}
    assert alarms["iabp.trigger_lost"].priority is AlarmPriority.HIGH
    assert _peak_volume(sim) < 1.0 and not sim.iabp.records[-1].assisted_diastole
    sim.apply_command(SetIABP(trigger="pressure"))
    sim.run(4)
    assert "iabp.trigger_lost" not in alarm_codes(sim)
    assert sim.iabp.records[-1].assisted_diastole


def test_pressure_trigger_needs_a_pulse() -> None:
    sim = _iabp(ratio=1, seconds=2)
    b = sim.iabp
    b.set_trigger("pressure")
    b.on_beat_start(sim.time, 0.7, None, pulse_pressure=3.0)
    assert b.trigger_lost and not b._inflated_this_beat


def test_helium_leak_stops_pumping_and_requires_removal() -> None:
    sim = _iabp(ratio=1)
    sim.apply_command(InjectFault(fault="iabp_helium_leak", severity=1.0))
    sim.run(8)
    s = sim.frame().iabp
    assert s.gas_loss and not s.pumping and s.diastolic_augmentation is None
    assert "iabp.helium_leak" in alarm_codes(sim) and "iabp.standby" not in alarm_codes(sim)
    with pytest.raises(ValueError):
        sim.apply_command(SetIABP(pumping=True))
    sim.apply_command(RemoveDevice(device="iabp"))
    sim.apply_command(InsertIABP(balloon_volume_ml=40, ratio=1))  # new balloon
    sim.run(5)
    assert sim.iabp.pumping and not sim.iabp.gas_loss


def test_insert_iabp_refused_with_durable_lvad() -> None:
    sim = advanced_hf(1)
    sim.attach_heartmate3()
    with pytest.raises(ValueError):
        sim.apply_command(InsertIABP())


# ================================================================== HeartMate 3
def _hm3(seconds: float = 30) -> MCSSimulation:
    sim = advanced_hf()
    sim.attach_heartmate3(5400)
    sim.run(seconds)
    return sim


@pytest.fixture(scope="module")
def hm3_ok() -> MCSSimulation:
    return _hm3()


def test_hm3_readouts_and_waveforms(hm3_ok: MCSSimulation) -> None:
    s = hm3_ok.frame().heartmate3
    assert 4800 <= s.speed_set_rpm <= 6200
    assert 1.0 <= s.pulsatility_index <= 8.0 and 3.0 <= s.power_w <= 10.0
    assert s.driveline_connected and s.power_source == "mains" and s.low_flow_alarm_lpm == 2.5
    hm3_ok.run(2.5)
    w = hm3_ok.frame().waveforms
    assert w.hm3_flow and w.hm3_power and len(w.hm3_power) == len(w.hm3_flow)


def test_artificial_pulse_modulates_speed_every_2_s(hm3_ok: MCSSimulation) -> None:
    sim = _hm3(5)
    speeds = []
    for _ in range(int(4.0 / sim.dt)):
        sim.step()
        speeds.append(sim.hm3.speed)
    lows = [i for i in range(1, len(speeds)) if speeds[i] < 5400 <= speeds[i - 1]]
    assert len(lows) == 2 and abs((lows[1] - lows[0]) * sim.dt - 2.0) < 0.01
    assert max(speeds) == 7400 and min(speeds) == 3400


def test_rv_failure_preset_low_flow_low_pi_rising_cvp() -> None:
    r = build_simulation(load_scenario("preset_hm3_low_flow"))
    r.run(2)
    cvp0, flow0 = hemo(r.sim).cvp, r.sim.hm3.flow_lpm
    r.run(100)
    hm, h = r.sim.hm3, hemo(r.sim)
    assert hm.flow_lpm < 2.5 and hm.flow_lpm < flow0 - 2
    assert hm.pulsatility_index < 1.6
    assert h.cvp > cvp0 + 1
    codes = alarm_codes(r.sim)
    assert {"hm3.low_flow", "hm3.suction"} <= codes and hm.suction_events >= 1


def test_graft_obstruction_high_erratic_power_and_blunted_speed_response(hm3_ok: MCSSimulation) -> None:
    base = _hm3(20)
    q0 = base.hm3.flow_lpm
    base.apply_command(SetHeartMate3(speed_rpm=5800))
    base.run(15)
    normal_gain = base.hm3.flow_lpm - q0

    sim = _hm3(20)
    sim.apply_command(InjectFault(fault="hm3_outflow_twist", severity=1.0))
    powers = []
    for _ in range(20):
        sim.run(1)
        powers.append(sim.hm3.mean_power)
    q1 = sim.hm3.flow_lpm
    sim.apply_command(SetHeartMate3(speed_rpm=5800))
    sim.run(15)
    assert q1 < q0 - 1.5
    assert max(powers[5:]) > 8.0 and max(powers[5:]) - min(powers[5:]) > 0.5
    assert sim.hm3.flow_lpm - q1 < 0.6 * normal_gain
    assert "hm3.high_power" in alarm_codes(sim)


def test_driveline_disconnect_stops_pump_and_reconnect_restores() -> None:
    sim = _hm3(10)
    sim.apply_command(InjectFault(fault="hm3_driveline_disconnect", severity=1))
    sim.run(12)
    alarms = {a.code: a for a in sim.alarms()}
    assert alarms["hm3.driveline_disconnected"].priority is AlarmPriority.HIGH
    assert sim.hm3.speed == 0 and sim.hm3.flow_lpm < 0.5 and sim.hm3.mean_power < 0.3
    assert "hm3.low_flow" in alarms
    sim.apply_command(SetHeartMate3(reconnect_driveline=True))
    sim.run(10)
    assert sim.hm3.flow_lpm > 4 and "hm3.driveline_disconnected" not in alarm_codes(sim)


def test_low_flow_threshold_and_power_source() -> None:
    sim = _hm3(10)
    sim.apply_command(SetHeartMate3(low_flow_alarm_lpm=4.0))
    sim.apply_command(InjectFault(fault="hm3_outflow_twist", severity=0.6))
    sim.run(15)
    assert 2.5 < sim.hm3.flow_lpm < 4.0 and "hm3.low_flow" in alarm_codes(sim)
    sim.apply_command(SetHeartMate3(power_source="batteries"))
    sim.run(5)
    assert sim.hm3.battery_pct < 100.0


def test_pi_event_on_abrupt_pulsatility_change() -> None:
    from app.models.commands import GiveVolume

    sim = _hm3(30)
    sim.apply_command(GiveVolume(ml=-700))
    sim.run(20)
    assert sim.hm3.pi_events >= 1


@pytest.mark.parametrize(
    ("setup", "state", "phrase"),
    [
        ("normal", "complete", "no obstruction"),
        ("twist", "complete", "outflow graft obstruction"),
        ("rv_failure", "stopped_suction", "preload-limited"),
    ],
)
def test_speed_ramp_differentiates_causes(setup: str, state: str, phrase: str) -> None:
    if setup == "rv_failure":
        r = build_simulation(load_scenario("preset_hm3_low_flow"))
        r.run(100)
        sim = r.sim
    else:
        sim = _hm3(20)
        if setup == "twist":
            sim.apply_command(InjectFault(fault="hm3_outflow_twist", severity=0.8))
            sim.run(20)
    original = sim.hm3.speed_set
    sim.apply_command(SetHeartMate3(speed_ramp="start"))
    assert sim.hm3.speed_set == 4800
    with pytest.raises(ValueError):
        sim.apply_command(SetHeartMate3(speed_rpm=5600))  # no manual changes mid-ramp
    for _ in range(150):
        sim.run(1)
        if sim.hm3.ramp.state != "running":
            break
    ramp = sim.frame().heartmate3.ramp
    assert ramp.state == state and phrase in ramp.interpretation
    assert sim.hm3.speed_set == original
    if state == "complete":
        assert [row.rpm for row in ramp.rows] == [4800, 5000, 5200, 5400, 5600, 5800, 6000, 6200]
        assert ramp.rows[-1].flow_lpm > ramp.rows[0].flow_lpm
    else:
        assert ramp.rows[-1].suction and ramp.rows[-1].septum == "bowed into LV"


# ================================================================== voice tools
@pytest.fixture
def iabp_room() -> SimRunner:
    r = SimRunner("t", "preset_iabp_timing_helium")
    for _ in range(3 * TICK_HZ):
        r.tick()
    return r


@pytest.fixture
def hm3_room() -> SimRunner:
    r = SimRunner("t", "preset_hm3_low_flow")
    for _ in range(3 * TICK_HZ):
        r.tick()
    return r


def test_adjust_iabp_settings_tool(iabp_room: SimRunner) -> None:
    bridge = ToolBridge(LocalRoomPort(iabp_room))
    res = _run(bridge.adjust_iabp_settings(ratio="1:2", inflation_offset_ms=0, deflation_offset_ms=0))
    assert res.status == "done" and res.actor == AI_NURSE
    assert "1:1 to 1:2" in res.speech and "inflation from -90 to +0 ms" in res.speech
    assert iabp_room.sim.iabp.ratio == 2 and iabp_room.sim.iabp.inflate_offset_s == 0
    assert _run(bridge.adjust_iabp_settings(inflation_offset_ms=150)).status == "refused"
    held = _run(bridge.adjust_iabp_settings(standby=True))
    assert held.status == "needs_confirmation" and iabp_room.sim.iabp.pumping
    assert _run(bridge.adjust_iabp_settings(standby=True, confirmed=True)).status == "done"
    assert not iabp_room.sim.iabp.pumping


def test_iabp_resume_refused_after_gas_loss(iabp_room: SimRunner) -> None:
    iabp_room.apply(InjectFault(fault="iabp_helium_leak", severity=1.0))
    for _ in range(8 * TICK_HZ):
        iabp_room.tick()
    res = _run(ToolBridge(LocalRoomPort(iabp_room)).adjust_iabp_settings(standby=False, confirmed=True))
    assert res.status == "refused" and "gas loss" in res.speech.lower()


def test_adjust_hm3_settings_tool(hm3_room: SimRunner) -> None:
    bridge = ToolBridge(LocalRoomPort(hm3_room))
    big = _run(bridge.adjust_hm3_settings(target_rpm=6000))
    assert big.status == "needs_confirmation" and hm3_room.sim.hm3.speed_set == 5400
    ok = _run(bridge.adjust_hm3_settings(target_rpm=5200))
    assert ok.status == "done" and hm3_room.sim.hm3.speed_set == 5200
    ramp = _run(bridge.adjust_hm3_settings(perform_speed_ramp=True))
    assert ramp.status == "done" and hm3_room.sim.hm3.ramp.state == "running"
    stop = _run(bridge.adjust_hm3_settings(perform_speed_ramp=False))
    assert stop.status == "done" and hm3_room.sim.hm3.ramp.state == "aborted" and hm3_room.sim.hm3.speed_set == 5200


def test_lvad_speed_up_during_suction_needs_confirmation() -> None:
    r = SimRunner("t", "preset_hm3_low_flow")
    for _ in range(90 * TICK_HZ):
        r.tick()
    assert "hm3.suction" in {a.code for a in r.last_frame.alarms}
    res = _run(ToolBridge(LocalRoomPort(r)).adjust_hm3_settings(target_rpm=5500))
    assert res.status == "needs_confirmation" and "Suction events" in res.speech and "PI" in res.speech


def test_offline_voice_orders_drive_iabp_and_lvad(iabp_room: SimRunner, hm3_room: SimRunner) -> None:
    agent = CareTeamAgent(LocalRoomPort(iabp_room))
    replies = _run(agent.handle("balloon one to two, inflation to 0 and deflation to 0", DR))
    assert replies and all(x.status == "done" for x in replies)
    assert iabp_room.sim.iabp.ratio == 2 and iabp_room.sim.iabp.deflate_offset_s == 0
    check = _run(agent.handle("check the circuit", DR))
    assert check[0].actor == AI_NURSE and check[0].speech.startswith("IABP:")

    lvad = CareTeamAgent(LocalRoomPort(hm3_room))
    replies = _run(lvad.handle("let's do a speed ramp", DR))
    assert replies[0].status == "done" and hm3_room.sim.hm3.ramp is not None
    for _ in range(TICK_HZ):
        hm3_room.tick()
    echo = _run(lvad.handle("echo please", DR))
    assert "septum" in echo[0].speech and "Ramp step" in echo[0].speech


# ================================================================== debrief
@pytest.fixture(scope="module")
def iabp_session() -> dict:
    async def run() -> dict:
        r = SimRunner("dbi", "preset_iabp_timing_helium")
        agent = CareTeamAgent(LocalRoomPort(r))
        script = {40: "balloon one to two", 70: "inflation to 0 and deflation to 0", 190: "check the circuit"}
        for tick in range(int(230 * TICK_HZ)):
            s = tick / TICK_HZ
            if tick % TICK_HZ == 0 and int(s) in script:
                await agent.handle(script[int(s)], DR)
            if tick == 200 * TICK_HZ:
                await r.submit(RemoveDevice(device="iabp"), DR, "ui")
            if tick == 210 * TICK_HZ:
                await r.submit(SetInfusion(drug="dobutamine", rate=5), DR, "ui")
            r.tick()
        return r.end_session()

    return asyncio.run(run())


def test_iabp_preset_debrief(iabp_session: dict) -> None:
    keys = {b["key"] for b in iabp_session["breaches"]}
    assert {"iabp_timing_error", "iabp_helium_leak"} <= keys
    m = compute_metrics(iabp_session, classify_order)
    assert m["time_to_iabp_timing_correction"]["seconds"] == pytest.approx(70, abs=5)
    assert m["time_to_helium_response"]["seconds"] == pytest.approx(200 - m["time_to_helium_response"]["onset_s"], abs=0.5)
    rep = deterministic_report(iabp_session)
    status = {c.id: c.status for c in rep.critical_actions}
    assert status["iabp_ratio"] == "pass" and status["iabp_timing_fix"] == "pass"
    assert status["iabp_leak"] == "pass" and status["iabp_escalate"] == "pass"
    badges = {b.key for b in rep.latencies}
    assert {"time_to_iabp_timing_correction", "time_to_helium_response"} <= badges
    json.dumps(iabp_session)


def test_hm3_preset_debrief_credits_ramp_and_flags_speed_up() -> None:
    async def run() -> dict:
        r = SimRunner("dbh", "preset_hm3_low_flow")
        agent = CareTeamAgent(LocalRoomPort(r))
        for tick in range(int(150 * TICK_HZ)):
            if tick == 70 * TICK_HZ:
                await agent.handle("echo please", DR)
            if tick == 80 * TICK_HZ:
                await agent.handle("let's do a speed ramp", DR)
            if tick == 120 * TICK_HZ:
                await r.submit(SetInfusion(drug="epinephrine", rate=0.05), DR, "ui")
            r.tick()
        return r.end_session()

    s = asyncio.run(run())
    assert any(d["type"] == "ramp" for d in s["diagnostics"])
    rep = deterministic_report(s)
    status = {c.id: c.status for c in rep.critical_actions}
    assert status["hm3_ramp"] == "pass" and status["hm3_no_speed_up"] == "pass" and status["hm3_rv_support"] == "pass"
    assert status["hm3_assess"] in ("pass", "partial")


# ================================================================== WebSocket: all five device families
@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.delenv("REDIS_URL", raising=False)
    with TestClient(app) as c:
        yield c


def _next_tick(ws) -> dict:  # noqa: ANN001
    for _ in range(200):
        msg = json.loads(ws.receive_text())
        if msg["type"] == "tick":
            return msg["frame"]
    raise AssertionError("no tick")


def _cmd(ws, rid: str, **command) -> dict:  # noqa: ANN001, ANN003
    ws.send_text(json.dumps({"request_id": rid, "command": command}))
    for _ in range(200):
        msg = json.loads(ws.receive_text())
        if msg["type"] in ("ack", "error") and msg["request_id"] == rid:
            return msg
    raise AssertionError("no reply")


@pytest.mark.parametrize(
    ("scenario", "device", "command"),
    [
        ("preset_va_ecmo_lv_distension", "ecmo", {"type": "set_ecmo", "rpm": 3300}),
        ("vv_ecmo_recirculation", "ecmo", {"type": "set_ecmo", "sweep_lpm": 4}),
        ("preset_impella_suction", "impella", {"type": "set_impella", "p_level": 5}),
        ("preset_iabp_timing_helium", "iabp", {"type": "set_iabp", "ratio": 2, "trigger": "pressure", "augmentation_pct": 80}),
        ("preset_hm3_low_flow", "heartmate3", {"type": "set_heartmate3", "speed_ramp": "start"}),
    ],
)
def test_all_devices_stream_and_accept_commands(client: TestClient, scenario: str, device: str, command: dict) -> None:
    with client.websocket_connect(f"/ws/room/ws-{scenario}?scenario={scenario}") as ws:
        frame = _next_tick(ws)
        assert frame[device] is not None
        ack = _cmd(ws, "c1", **command)
        assert ack["type"] == "ack", ack
        frame = _next_tick(ws)
        if device == "iabp":
            assert frame["iabp"]["ratio"] == 2 and frame["iabp"]["trigger"] == "pressure" and frame["iabp"]["augmentation_pct"] == 80
            assert frame["waveforms"]["iabp_balloon_pressure"] is not None
        if device == "heartmate3":
            assert frame["heartmate3"]["ramp"]["state"] == "running"
            assert frame["waveforms"]["hm3_power"] is not None
