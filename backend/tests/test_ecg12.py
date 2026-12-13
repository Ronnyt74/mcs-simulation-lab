"""12-lead EKG: generated from the live rhythm, pacing, electrolytes and pressures plus the scenario substrate."""

from __future__ import annotations

from app.ai.orders import ToolIntent, interpret
from app.engine import ecg12
from app.engine.ecg12 import ECGContext, build_templates, lead_axis, lead_value
from app.engine.mcs_coupling import MCSSimulation
from app.engine.patients import PRESETS
from app.engine.sim_runner import TICK_HZ, SimRunner
from app.models.commands import ConnectPacemaker, OrderECG, SetPatient
from app.models.ecg import ECGSubstrate
from app.models.telemetry import ECGBeat, ECGStudy, ECGTracing
from app.scenarios.loader import build_simulation, load_scenario

WAIT = ecg12.EKG_ACQUIRE_DELAY_S + ecg12.EKG_PRINT_S + 4


def _record(sim: MCSSimulation) -> ECGStudy:
    sim.apply_command(OrderECG())
    first = sim.ecg_out(sim.ecg_studies[-1])
    assert not first.resulted and first.tracing is None  # leads going on
    sim.run(WAIT)
    st = sim.ecg_out(sim.ecg_studies[-1])
    assert st.resulted and st.tracing is not None and st.measurements is not None
    return st


def _case(sid: str) -> ECGStudy:
    r = build_simulation(load_scenario(sid))
    r.run(2)
    return _record(r.sim)


def _patient(rhythm: str = "sinus", hr: float = 75.0) -> MCSSimulation:
    sim = MCSSimulation(PRESETS["healthy_adult"]().circulation)
    sim.apply_command(SetPatient(rhythm=rhythm, heart_rate=hr))  # type: ignore[arg-type]
    sim.run(6)
    return sim


def _st(st: ECGStudy) -> dict[str, float]:
    return {lm.lead: lm.st_mv for lm in st.leads}


def _text(st: ECGStudy) -> str:
    return " | ".join(st.impression)


# ------------------------------------------------------------------ lead system
def test_limb_leads_obey_einthoven_and_goldberger() -> None:
    templates, _ = build_templates(ECGContext(substrate=ECGSubstrate(infarct_territory="inferior", infarct_stage="acute")))
    tr = ECGTracing(templates=templates, beats=[ECGBeat(t=0.2, ch="A", kind="native"), ECGBeat(t=0.36, ch="V", kind="native", rr=0.8)])
    for i in range(0, 900, 7):
        t = i / 1000
        I, II, III = (lead_value(tr, x, t) for x in ("I", "II", "III"))
        assert abs(III - (II - I)) < 1e-9
        assert abs(lead_value(tr, "aVR", t) + (I + II) / 2) < 1e-9
        assert abs(lead_value(tr, "aVL", t) - (I - II / 2)) < 1e-9
        assert abs(lead_value(tr, "aVF", t) - (II - I / 2)) < 1e-9
    assert lead_axis("V6")[2] < lead_axis("V1")[2]


# ------------------------------------------------------------------ live rhythm
def test_normal_sinus_rhythm_with_normal_intervals() -> None:
    st = _case("healthy_baseline")
    m = st.measurements
    assert m is not None
    assert st.rhythm == "Normal sinus rhythm"
    assert 60 <= m.vent_rate <= 100 and m.atrial_rate == m.vent_rate
    assert m.pr_ms == 160 and 80 <= m.qrs_ms <= 110 and 360 <= m.qtc_ms <= 450
    assert -30 <= m.qrs_axis <= 90 and 0 <= (m.p_axis or 0) <= 75
    assert max(abs(v) for v in _st(st).values()) < 0.1
    assert "Otherwise normal ECG" in st.impression


def test_rate_matches_the_engine_heart_rate() -> None:
    sim = _patient("sinus", 118)
    st = _record(sim)
    assert st.rhythm == "Sinus tachycardia" and abs(st.measurements.vent_rate - 118) <= 3  # type: ignore[union-attr]


def test_atrial_fibrillation_is_irregular_without_p_waves() -> None:
    st = _record(_patient("afib_rvr", 130))
    assert st.rhythm and st.rhythm.startswith("Atrial fibrillation with rapid ventricular response")
    assert st.measurements.pr_ms is None and st.measurements.p_axis is None  # type: ignore[union-attr]
    v = [b.t for b in st.tracing.beats if b.ch == "V"]  # type: ignore[union-attr]
    rr = [b - a for a, b in zip(v, v[1:])]
    assert max(rr) - min(rr) > 0.12 and st.tracing.af_mv > 0  # type: ignore[union-attr]


def test_complete_heart_block_shows_dissociated_p_waves() -> None:
    st = _record(_patient("complete_heart_block", 38))
    m = st.measurements
    assert st.rhythm and "Complete heart block" in st.rhythm
    assert m is not None and m.pr_ms is None and m.atrial_rate and m.atrial_rate > m.vent_rate + 25


def test_ventricular_tachycardia_is_wide() -> None:
    st = _record(_patient("vtach", 165))
    assert st.rhythm and st.rhythm.startswith("Monomorphic ventricular tachycardia")
    assert st.measurements.qrs_ms >= 160  # type: ignore[union-attr]


def test_ventricular_pacing_shows_spikes_and_wide_paced_complexes() -> None:
    sim = _patient("complete_heart_block", 35)
    sim.apply_command(ConnectPacemaker(mode="VVI", rate=80))
    sim.run(8)
    st = _record(sim)
    assert st.rhythm and st.rhythm.startswith("Ventricular-paced rhythm")
    assert st.measurements.vent_rate == 80 and st.measurements.qrs_ms >= 150  # type: ignore[union-attr]
    assert sum(1 for _, ch in st.tracing.spikes if ch == "V") >= 12  # type: ignore[union-attr]


def test_loss_of_capture_is_reported() -> None:
    sim = _patient("complete_heart_block", 35)
    sim.apply_command(ConnectPacemaker(mode="VVI", rate=80, v_output_ma=1.0))  # below the epicardial threshold
    sim.run(8)
    st = _record(sim)
    assert "without capture" in _text(st)


def test_paced_scenario_reads_atrial_pacing() -> None:
    st = _case("preset_pacing_post_cardiotomy")
    assert st.rhythm == "Atrial-paced rhythm" and st.measurements.pr_ms == 200  # type: ignore[union-attr]
    assert any(ch == "A" for _, ch in st.tracing.spikes)  # type: ignore[union-attr]
    assert "hypertrophy" in _text(st)


# ------------------------------------------------------------------ scenario substrate
def test_anterior_stemi_scenario() -> None:
    st = _case("ecpella_stemi_lv_distension_suction")
    s = _st(st)
    assert s["V2"] >= 0.2 and s["V3"] >= 0.2 and s["aVL"] > 0.05
    assert s["III"] < -0.05 and s["aVF"] < 0  # reciprocal inferior depression
    assert "acute anterior STEMI" in _text(st)


def test_inferior_rv_infarct_scenario() -> None:
    st = _case("preset_rv_failure_impella_rp")
    s = _st(st)
    assert s["III"] > s["II"] > 0.08 and s["aVL"] < -0.05 and s["V1"] > 0.05
    assert "right ventricular infarction" in _text(st)


def test_evolving_anterior_infarct_has_q_waves_and_hyperkalaemia_peaks_the_t() -> None:
    st = _case("preset_crrt_aki_overload")  # day 3 after anterior MI, K 6.2
    q = {lm.lead for lm in st.leads if lm.q_wave}
    assert {"V2", "V3"} <= q
    assert "Peaked" in _text(st) and "hyperkalaemia" in _text(st)


def test_lbbb_and_lvad_interference_on_heartmate_patients() -> None:
    st = _case("hm3_pump_thrombosis")
    assert st.measurements.qrs_ms >= 140 and "Left bundle branch block" in st.impression  # type: ignore[union-attr]
    assert any(a.kind == "lvad_emi" for a in st.tracing.artifacts)  # type: ignore[union-attr]


def test_myocarditis_has_low_voltage() -> None:
    st = _case("va_ecmo_weaning_rv_failure")
    limb = max(lm.qrs_pp_mv for lm in st.leads if not lm.lead.startswith("V"))
    assert limb < 0.75
    assert "T-wave" in _text(st)


# ------------------------------------------------------------------ live physiology
def test_tamponade_lowers_voltage_and_causes_alternans() -> None:
    base = _record(_patient("sinus", 90))
    sim = _patient("sinus", 90)
    sim.apply_command(SetPatient(pericardial_pressure=16))
    sim.run(10)
    tamp = _record(sim)
    pp = lambda s: max(lm.qrs_pp_mv for lm in s.leads)  # noqa: E731
    assert pp(tamp) < 0.8 * pp(base)
    assert tamp.tracing.alternans > 0 and "alternans" in _text(tamp)  # type: ignore[union-attr]


def test_potassium_changes_the_t_wave() -> None:
    ctx = ECGContext()
    normal, _ = build_templates(ctx)
    ctx.potassium = 7.2
    high, _ = build_templates(ctx)
    ctx.potassium = 2.8
    low, _ = build_templates(ctx)
    ax = lead_axis("V3")

    def t_peak(tpl: dict) -> float:  # noqa: ANN001
        return max(ecg12.template_value(tpl["V:native"], ax, i / 1000) - ecg12.template_value(
            tpl["V:native"].model_copy(update={"comps": [c for c in tpl["V:native"].comps if c.qrs]}), ax, i / 1000) for i in range(120, 500))

    assert t_peak(high) > 1.6 * t_peak(normal) > 1.6 * t_peak(low) * 0.8
    assert high["V:native"].qrs_s > normal["V:native"].qrs_s  # widening above 6.5
    assert any(c.anchor == "qt" and c.t > 0 for c in low["V:native"].comps)  # U wave


def test_crrt_pump_artifact_and_order_logging() -> None:
    r = build_simulation(load_scenario("preset_crrt_aki_overload"))
    from app.models.commands import StartCRRT

    r.sim.apply_command(StartCRRT(access="ecmo"))
    r.run(60)
    st = _record(r.sim)
    assert any(a.kind == "crrt_pump" for a in st.tracing.artifacts)  # type: ignore[union-attr]


def test_voice_order_and_timeline() -> None:
    assert interpret("can we get a 12-lead", None).intents == [ToolIntent("request_diagnostic_update", {"type": "ecg"})]
    assert interpret("grab a stat EKG please", None).intents == [ToolIntent("request_diagnostic_update", {"type": "ecg"})]
    room = SimRunner("ekg-room", "healthy_baseline")
    room.apply(OrderECG())  # type: ignore[arg-type]
    for _ in range(int(WAIT * TICK_HZ)):
        room.tick()
    texts = [e.text for e in room.timeline]
    assert any(t.startswith("EKG #1: 12-lead printed") for t in texts)
    log = room.end_session()
    assert any(d["type"] == "ecg" for d in log["diagnostics"])
    assert log["ecg_reads"] and log["ecg_reads"][0]["rhythm"] == "Normal sinus rhythm"


# ------------------------------------------------------------------ bedside monitor lead II
def _monitor_st(sid: str) -> float:
    """Mean ST level on the monitor's lead II, 20 ms after the J point, relative to the PR segment."""
    r = build_simulation(load_scenario(sid))
    sim = r.sim
    sim.run(3)
    mon = sim.monitor_ecg
    assert mon is not None
    tpl = mon.templates["V:native"]
    rate = sim.waveform_rate_hz
    sim.frame()
    sim.run(4)
    ecg = sim.frame().waveforms.ecg
    period = 60.0 / sim.hemodynamics.heart_rate  # type: ignore[union-attr]
    peaks = [i for i in range(1, len(ecg) - 1) if ecg[i] == max(ecg[max(0, i - int(0.2 * rate)):i + int(0.2 * rate)]) and ecg[i] > 0.3]
    j = int((tpl.qrs_s + 0.02 - 0.035) * rate)  # R peak sits ~35 ms after QRS onset
    pr = int(0.05 * rate)
    vals = [ecg[p + j] - ecg[p - pr] for p in peaks if p - pr >= 0 and p + j < len(ecg)]
    assert vals and period > 0
    return sum(vals) / len(vals)


def test_monitor_lead_ii_shows_the_same_st_changes_as_the_12_lead() -> None:
    healthy = _monitor_st("healthy_baseline")
    inferior = _monitor_st("preset_rv_failure_impella_rp")  # inferior + RV STEMI: ST up in II
    assert inferior > healthy + 0.08


def test_monitor_follows_hyperkalaemia_and_tamponade() -> None:
    sim = _patient("sinus", 90)
    base = max(sim.frame().waveforms.ecg)
    sim.apply_command(SetPatient(pericardial_pressure=16))
    sim.run(10)
    sim.frame()
    sim.run(2)
    assert max(sim.frame().waveforms.ecg) < 0.85 * base  # low voltage on the monitor too
    assert sim.monitor_ecg is not None and sim.monitor_ecg.alternans > 0


def test_monitor_lead_can_be_switched_to_see_an_anterior_stemi() -> None:
    from app.models.commands import SetMonitorLead

    r = build_simulation(load_scenario("ecpella_stemi_lv_distension_suction"))
    sim = r.sim
    sim.run(3)
    sim.apply_command(SetMonitorLead(lead="V2"))
    sim.frame()
    sim.run(3)
    f = sim.frame()
    assert f.ecg_lead == "V2" and sim.monitor_ecg is not None and sim.monitor_ecg.lead == "V2"
    assert min(f.waveforms.ecg) < -0.8  # deep S wave of V2, not lead II
