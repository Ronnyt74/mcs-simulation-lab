"""Physiological variability, the arterial dicrotic notch, and the temporary pacemaker (conduction,
capture, sensing, AV synchrony), its voice tools, guardrails and the pacing drill rubric."""

from __future__ import annotations

import asyncio
import statistics
from dataclasses import replace

import pytest

from app.ai.agent_core import CareTeamAgent, LocalRoomPort
from app.ai.debriefer import generate_debrief
from app.ai.guardrails import review
from app.ai.orders import ToolIntent, interpret
from app.ai.rubrics import SCENARIO_RUBRICS
from app.engine.mcs_coupling import MCSSimulation
from app.engine.patients import PRESETS
from app.engine.sim_runner import TICK_HZ, SimRunner
from app.models.commands import ConnectPacemaker, InjectFault, PacemakerAction, SetPacemaker, SetPatient
from app.models.timeline import Actor
from app.scenarios.loader import build_simulation, load_scenario

DR = Actor(name="Dr Okafor", role="attending", kind="human")


def _patient(rhythm: str = "sinus", hr: float = 75.0, variability: float = 0.0, lv_ees: float | None = None, settle: float = 15.0) -> MCSSimulation:
    p = PRESETS["healthy_adult"]()
    circ = replace(p.circulation, rhythm=rhythm, heart_rate=hr, variability=variability)
    if lv_ees is not None:
        circ = replace(circ, lv=replace(circ.lv, ees=lv_ees))
    sim = MCSSimulation(circ, p.respiratory)
    sim.circ.add_volume(p.extra_volume_ml)
    sim.run(settle)
    return sim


def _beats(sim: MCSSimulation, seconds: float) -> list:
    n0 = sim.circ.beat_index
    sim.run(seconds)
    return list(sim.history)[-(sim.circ.beat_index - n0):]


def _mean(sim: MCSSimulation, attr: str, seconds: float = 15.0) -> float:
    return statistics.mean(getattr(h, attr) for h in _beats(sim, seconds))


# ------------------------------------------------------------------ variability
@pytest.mark.variability
def test_sinus_rate_and_pressure_vary_beat_to_beat_but_stay_physiological() -> None:
    sim = _patient(variability=1.0)
    beats = _beats(sim, 60)
    hr = [h.heart_rate for h in beats]
    sbp = [h.systolic_bp for h in beats]
    assert statistics.pstdev(hr) > 0.8  # not a metronome
    assert max(hr) - min(hr) < 0.2 * statistics.mean(hr)  # small: about +/- 5 %
    assert 2.0 < max(sbp) - min(sbp) < 25.0  # respiratory and vasomotor swings in systolic pressure


@pytest.mark.variability
def test_ventilated_patient_shows_respiratory_pulse_pressure_variation() -> None:
    r = build_simulation(load_scenario("vv_ards_membrane_failure"))
    assert r.sim.vent.intubated and r.sim.circ.params.variability == 1.0
    beats = _beats(r.sim, 30)
    pp = [h.pulse_pressure for h in beats]
    assert max(pp) - min(pp) > 2.0


def test_variability_is_deterministic_and_off_when_set_to_zero() -> None:
    a, b = _patient(variability=1.0, settle=10), _patient(variability=1.0, settle=10)
    assert a.circ.v == b.circ.v  # replayable rooms
    flat = _patient(variability=0.0)
    hr = [h.heart_rate for h in _beats(flat, 10)]
    assert max(hr) - min(hr) < 0.2
    flat.apply_command(SetPatient(variability=1.0))
    assert flat.circ.params.variability == 1.0


@pytest.mark.variability
def test_paced_rhythm_is_regular() -> None:
    sim = _patient("complete_heart_block", 35, variability=1.0)
    sim.apply_command(ConnectPacemaker(mode="VVI", rate=80))
    sim.run(5)
    hr = [h.heart_rate for h in _beats(sim, 20)]
    assert max(hr) - min(hr) < 0.5 and statistics.mean(hr) == pytest.approx(80, abs=0.5)


# ------------------------------------------------------------------ dicrotic notch
def _abp(sim: MCSSimulation, seconds: float = 2.0) -> list[float]:
    sim.frame()
    sim.run(seconds)
    return sim.frame().waveforms.abp


def _notch_depth(sim: MCSSimulation) -> float:
    """Largest dip-then-rebound on the arterial trace after systolic peaks (mmHg)."""
    abp = _abp(sim)
    best = 0.0
    for i in range(3, len(abp) - 12):
        if abp[i] < abp[i - 1] and abp[i] <= abp[i + 1]:  # local minimum
            rebound = max(abp[i + 1 : i + 10]) - abp[i]
            if abp[i] > min(abp) + 5:  # in the upper half of the pulse, not end-diastole
                best = max(best, rebound)
    return best


def test_arterial_line_shows_a_dicrotic_notch_with_brisk_ejection() -> None:
    assert _notch_depth(_patient()) > 1.0


def test_no_notch_when_the_aortic_valve_stays_shut_on_full_va_ecmo() -> None:
    r = build_simulation(load_scenario("preset_va_ecmo_lv_distension"))
    r.run(10)
    if r.sim.hemodynamics.aortic_valve_closed:
        assert _notch_depth(r.sim) < 0.5


# ------------------------------------------------------------------ pacemaker: conduction & capture
def test_ventricular_pacing_rescues_complete_heart_block_and_ddd_keeps_the_atrial_kick() -> None:
    sim = _patient("complete_heart_block", 35, lv_ees=1.3)
    escape_map = _mean(sim, "mean_arterial_pressure", 10)
    sim.apply_command(ConnectPacemaker(mode="VVI", rate=80))
    sim.run(10)
    vvi_co = _mean(sim, "total_systemic_flow")
    assert sim.vitals().heart_rate == 80 and _mean(sim, "mean_arterial_pressure", 10) > escape_map + 15
    sim.apply_command(SetPacemaker(mode="DDD"))
    sim.run(10)
    ddd_co = _mean(sim, "total_systemic_flow")
    assert ddd_co > vvi_co * 1.03  # AV synchrony restores atrial filling


def test_aai_cannot_reach_the_ventricles_in_heart_block_but_works_in_sinus_bradycardia() -> None:
    chb = _patient("complete_heart_block", 35)
    chb.apply_command(ConnectPacemaker(mode="AAI", rate=80))
    chb.run(10)
    assert chb.vitals().heart_rate < 40
    brady = _patient("sinus", 45)
    brady.apply_command(ConnectPacemaker(mode="AAI", rate=80))
    brady.run(10)
    assert brady.vitals().heart_rate == 80 and not brady.vitals().paced  # atrial-paced, conducted (narrow) QRS


def test_output_below_threshold_loses_capture_and_alarms() -> None:
    sim = _patient("complete_heart_block", 35)
    sim.apply_command(ConnectPacemaker(mode="VVI", rate=80, v_output_ma=1.0))  # epicardial threshold 2.5 mA
    sim.run(10)
    assert sim.vitals().heart_rate < 40
    assert {"pacer.not_capture", "patient.brady"} <= {a.code for a in sim.alarms()}
    sim.apply_command(SetPacemaker(v_output_ma=8))
    sim.run(6)
    assert sim.vitals().heart_rate == 80 and "pacer.not_capture" not in {a.code for a in sim.alarms()}


def test_rising_threshold_fault_and_threshold_test() -> None:
    sim = _patient("complete_heart_block", 35)
    sim.apply_command(ConnectPacemaker(mode="VVI", rate=80, v_output_ma=10))
    sim.apply_command(InjectFault(fault="pacing_threshold_rise", severity=0.7))  # 2.5 -> 11.25 mA
    sim.run(8)
    assert sim.vitals().heart_rate < 40
    sim.apply_command(PacemakerAction(action="threshold_test", chamber="V"))
    assert "11.2" in sim.pacemaker.last_test or "11.3" in sim.pacemaker.last_test
    sim.apply_command(SetPacemaker(v_output_ma=25))
    sim.run(6)
    assert sim.vitals().heart_rate == 80


def test_oversensing_inhibits_a_dependent_patient_and_asynchronous_pacing_fixes_it() -> None:
    sim = _patient("complete_heart_block", 35)
    sim.apply_command(ConnectPacemaker(mode="DDD", rate=80))
    sim.run(5)
    sim.apply_command(InjectFault(fault="pacing_oversensing", severity=0.6))  # 2.4 mV noise > 2.0 mV sensitivity
    sim.run(8)
    assert sim.vitals().heart_rate < 40
    sim.apply_command(SetPacemaker(v_sensitivity_mv=5))  # less sensitive than the noise
    sim.run(6)
    assert sim.vitals().heart_rate == 80
    sim.apply_command(SetPacemaker(v_sensitivity_mv=2, mode="DOO"))
    sim.run(6)
    assert sim.vitals().heart_rate == 80


def test_t_wave_oversensing_slows_vvi_pacing() -> None:
    sim = _patient("complete_heart_block", 30)
    sim.apply_command(ConnectPacemaker(mode="VVI", rate=80))
    sim.run(5)
    sim.apply_command(SetPacemaker(v_sensitivity_mv=0.8))  # T wave on the epicardial lead ~1.2 mV
    sim.run(10)
    assert 50 < sim.vitals().heart_rate < 65  # each T wave restarts the lower-rate timer


def test_undersensing_gives_competitive_pacing() -> None:
    sim = _patient("sinus", 85)
    sim.apply_command(ConnectPacemaker(mode="VVI", rate=60))
    sim.run(8)
    assert sim.pacemaker.status().v_paced_percent == 0  # sensed and inhibited
    sim.apply_command(SetPacemaker(v_sensitivity_mv=20))  # R wave ~6 mV no longer sensed
    sim.run(15)
    assert sim.pacemaker.last_v_pace > sim.time - 2.0  # spikes keep firing over the native rhythm


def test_ddd_tracks_atrial_fibrillation_up_to_the_upper_rate() -> None:
    sim = _patient("afib_rvr", 50)
    sim.apply_command(ConnectPacemaker(mode="DDD", rate=70))
    sim.run(10)
    assert sim.vitals().heart_rate > 100  # fibrillatory waves tracked; VVI would be the fix
    sim.apply_command(SetPacemaker(mode="VVI"))
    sim.run(10)
    assert sim.vitals().heart_rate < 90


def test_transvenous_wire_takes_time_and_has_no_atrial_modes() -> None:
    sim = _patient("complete_heart_block", 30)
    sim.apply_command(ConnectPacemaker(lead_type="transvenous", rate=80))
    assert sim.pacemaker.mode == "VVI"
    with pytest.raises(ValueError):
        sim.apply_command(SetPacemaker(mode="DDD"))
    sim.run(30)
    assert sim.vitals().heart_rate < 40 and sim.pacemaker.status().placement_remaining_s > 0
    sim.run(70)
    assert sim.vitals().heart_rate == 80


def test_pacing_spikes_are_drawn_on_the_ecg() -> None:
    sim = _patient("complete_heart_block", 35)
    sim.apply_command(ConnectPacemaker(mode="VVI", rate=80))
    sim.run(4)
    sim.frame()
    sim.run(2)
    ecg = sim.frame().waveforms.ecg
    assert sum(1 for x in ecg if x > 1.2) >= 2  # spikes rise above the QRS height


def test_cable_disconnect_stops_pacing_and_reconnect_restores_it() -> None:
    sim = _patient("complete_heart_block", 35)
    sim.apply_command(ConnectPacemaker(mode="VVI", rate=80))
    sim.apply_command(InjectFault(fault="pacing_cable_disconnect"))
    sim.run(8)
    assert sim.vitals().heart_rate < 40 and "pacer.not_pacing" in {a.code for a in sim.alarms()}
    sim.apply_command(PacemakerAction(action="reconnect_cables"))
    sim.run(5)
    assert sim.vitals().heart_rate == 80


def test_asystole_is_detected_when_nothing_beats() -> None:
    sim = _patient("complete_heart_block", 20)
    sim.apply_command(ConnectPacemaker(mode="VVI", rate=80))
    sim.run(4)
    sim.apply_command(SetPatient(heart_rate=20))
    sim.apply_command(InjectFault(fault="pacing_oversensing", severity=1.0))
    sim.run(6)
    assert sim.hemodynamics.heart_rate < 25  # escape only every 3 s
    assert {"patient.brady", "patient.asystole"} & {a.code for a in sim.alarms()}


# ------------------------------------------------------------------ voice, guardrails, drill
def test_orders_parse_pacing() -> None:
    r = build_simulation(load_scenario("preset_pacing_post_cardiotomy"))
    f = r.sim.frame()
    assert interpret("switch the pacer to DDD rate 80", f).intents == [ToolIntent("adjust_pacemaker", {"mode": "DDD", "rate": 80.0})]
    assert interpret("ventricular output 20 mA", f).intents == [ToolIntent("adjust_pacemaker", {"v_output_ma": 20.0})]
    assert interpret("check the ventricular threshold", f).intents == [ToolIntent("pacemaker_check", {"test": "threshold_test", "chamber": "V"})]
    assert interpret("pace asynchronously", f).intents == [ToolIntent("adjust_pacemaker", {"mode": "DOO"})]


def test_guardrails_question_risky_pacing_orders() -> None:
    sim = _patient("complete_heart_block", 30)
    sim.apply_command(ConnectPacemaker(mode="VVI", rate=80))
    sim.run(8)
    f = sim.frame()
    assert review(SetPacemaker(pacing_on=False), f) is not None  # pacer-dependent
    assert review(SetPacemaker(v_output_ma=1.0), f) is not None
    assert review(SetPacemaker(mode="AAI"), f) is not None  # cannot reach the ventricles in CHB
    assert review(SetPacemaker(v_output_ma=15), f) is None
    assert review(ConnectPacemaker(), f) is not None


def test_ai_nurse_programs_the_pacer_and_reports_a_threshold() -> None:
    async def run() -> list:
        room = SimRunner("pace-ai", "preset_pacing_post_cardiotomy")
        for _ in range(int(2 * TICK_HZ)):
            room.tick()
        agent = CareTeamAgent(LocalRoomPort(room))
        out = await agent.handle("pacer to DDD rate 80", DR)
        out += await agent.handle("check the ventricular threshold", DR)
        return [o.speech for o in out] + [room.sim.pacemaker.mode]

    speech = asyncio.run(run())
    assert speech[-1] == "DDD"
    assert "mode AAI to DDD" in speech[0]
    assert "threshold 2.5 mA" in speech[1]


def test_pacing_drill_rubric_scores_a_good_run() -> None:
    assert "preset_pacing_post_cardiotomy" in SCENARIO_RUBRICS

    async def run() -> dict:
        r = SimRunner("pace", "preset_pacing_post_cardiotomy")
        script = {
            60: SetPacemaker(mode="DDD"),
            150: PacemakerAction(action="threshold_test", chamber="V"),
            240: SetPacemaker(v_output_ma=25),
            420: SetPacemaker(v_sensitivity_mv=5),
        }
        for tick in range(int(470 * TICK_HZ)):
            sec = tick / TICK_HZ
            if tick % TICK_HZ == 0 and int(sec) in script:
                await r.submit(script.pop(int(sec)), DR, "ui")
            r.tick()
        return r.end_session()

    session = asyncio.run(run())
    rep = asyncio.run(generate_debrief(session, use_env_llm=False))
    items = {a.id: a for a in rep.critical_actions}
    assert items["pace_block_treated"].status == "pass"
    assert items["pace_av_synchrony"].status == "pass"
    assert items["pace_capture_restored"].status == "pass"
    assert items["pace_threshold_checked"].status == "pass"
    assert items["pace_oversensing_fixed"].status == "pass"
