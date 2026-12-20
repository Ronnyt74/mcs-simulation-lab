"""Pressure-volume loops: the loop and its derived quantities must behave like the textbook.

Preload, afterload and contractility each move the loop in their own direction, and every
mechanical support device changes it the way it changes the patient:

* VA-ECMO raises arterial elastance: the LV loop moves right and up, narrows, and the aortic
  valve closes;
* a transvalvular microaxial pump unloads the LV: the loop moves left, end-diastolic pressure
  falls and the pressure-volume area (oxygen demand) falls with it;
* a durable LVAD does the same to a chronically dilated LV;
* an IABP lowers end-systolic pressure and widens the loop a little.
"""

from __future__ import annotations

import pytest

from app.engine.pv_loop import analyse, normal_reference, shoelace_area
from app.models.commands import SetImpella, SetInfusion
from app.engine.pharmacology import Drug
from tests.helpers import advanced_hf, healthy, hemo, settle, shock


def lv(sim):  # noqa: ANN001, ANN201
    loop = sim.pv.last_lv
    assert loop is not None
    return loop


def rv(sim):  # noqa: ANN001, ANN201
    loop = sim.pv.last_rv
    assert loop is not None
    return loop


# ------------------------------------------------------------------ the loop itself
def test_normal_loop_is_closed_and_rectangular() -> None:
    loop = normal_reference().lv
    assert loop is not None
    assert 90 < loop.edv < 200 and 60 < loop.esp < 160
    assert loop.edp < 18 and loop.esv < loop.edv
    assert 0.45 < loop.ejection_fraction < 0.75
    # end-diastole is the widest point, end-systole the narrowest
    volumes = [p[0] for p in loop.points]
    assert abs(max(volumes) - loop.edv) < 2.0
    assert abs(min(volumes) - loop.esv) < 2.0
    # the four phases are identifiable: fill, isovolumic contraction, eject, isovolumic relaxation
    assert loop.valve_opened
    assert loop.i_valve_open is not None and loop.i_valve_close is not None and loop.i_inflow_open is not None
    assert loop.i_valve_open < loop.i_valve_close < loop.i_inflow_open
    # isovolumic contraction: pressure rises at (nearly) constant volume
    v_open = loop.points[loop.i_valve_open]
    assert abs(v_open[0] - loop.edv) < 6.0 and v_open[1] > loop.edp + 30


def test_loop_starts_at_end_diastole_and_closes() -> None:
    loop = normal_reference().lv
    assert loop is not None
    first, last = loop.points[0], loop.points[-1]
    assert abs(first[0] - last[0]) < 8.0 and abs(first[1] - last[1]) < 8.0


def test_stroke_work_is_the_loop_area() -> None:
    loop = normal_reference().lv
    assert loop is not None
    area = shoelace_area([p[0] for p in loop.points], [p[1] for p in loop.points])
    # the loop sits inside the box (SV x developed pressure) and fills most of it
    box = loop.stroke_volume * (loop.esp - loop.edp)
    assert 0.6 * box < area < 1.2 * box
    assert loop.stroke_work_j == pytest.approx(area * 1.33322e-4, rel=0.05)
    assert loop.pva_mmhg_ml > loop.stroke_work_mmhg_ml  # PVA = SW + potential energy
    assert 0.4 < (loop.efficiency or 0) <= 1.0


def test_rv_loop_is_lower_pressure_than_the_lv() -> None:
    ref = normal_reference()
    assert ref.lv is not None and ref.rv is not None
    assert ref.rv.esp < 0.4 * ref.lv.esp
    assert ref.rv.stroke_volume == pytest.approx(ref.lv.stroke_volume, rel=0.15)  # the loop is a closed circuit
    assert ref.rv.stroke_work_j < 0.4 * ref.lv.stroke_work_j


def test_empty_trace_gives_no_loop() -> None:
    from app.engine.pv_loop import _Trace
    from app.engine.circulation import CirculationParams

    assert analyse(_Trace(), CirculationParams().lv, 0.0) is None


# ------------------------------------------------- preload / afterload / contractility
def test_volume_widens_the_loop_along_the_edpvr() -> None:
    sim = healthy()
    before = lv(sim)
    sim.circ.add_volume(700)
    settle(sim, 20)
    after = lv(sim)
    assert after.edv > before.edv + 10
    assert after.edp > before.edp
    assert after.stroke_volume > before.stroke_volume
    assert after.ees == pytest.approx(before.ees)  # contractility unchanged


def test_afterload_narrows_the_loop_and_raises_ea() -> None:
    sim = healthy()
    before = lv(sim)
    sim._set_baseline(svr=sim.baseline_params.svr * 1.7)
    settle(sim, 25)
    after = lv(sim)
    assert after.ea is not None and before.ea is not None
    assert after.ea > before.ea * 1.2
    assert after.esp > before.esp + 10
    assert after.stroke_volume < before.stroke_volume
    assert after.esv > before.esv
    assert (after.coupling or 0) > (before.coupling or 0)  # Ea/Ees worsens (rises) as the load climbs


def test_inotrope_steepens_the_espvr_and_shrinks_end_systolic_volume() -> None:
    sim = healthy()
    before = lv(sim)
    sim.apply_command(SetInfusion(drug=Drug.DOBUTAMINE, rate_mcg_kg_min=10))
    settle(sim, 60)
    after = lv(sim)
    assert after.ees > before.ees
    assert after.esv < before.esv
    assert after.stroke_volume > before.stroke_volume


def test_failing_ventricle_loop_is_right_shifted_with_a_flat_espvr() -> None:
    failing = lv(shock())
    normal = normal_reference().lv
    assert normal is not None
    assert failing.ees < 0.5 * normal.ees
    assert failing.edv > normal.edv + 50
    assert failing.edp > normal.edp + 10
    assert failing.esp < normal.esp
    assert (failing.coupling or 0) > 1.5  # uncoupled: Ea well above Ees


# ------------------------------------------------------------------ MCS devices
@pytest.fixture(scope="module")
def va_ecmo_loops():  # noqa: ANN201
    sim = shock()
    before = lv(sim)
    rv_before = rv(sim)
    sim.attach_ecmo("VA", rpm=3000)
    settle(sim, 25)
    low = lv(sim)
    sim.ecmo.rpm = 5400
    settle(sim, 30)
    high = lv(sim)
    return before, low, high, rv_before, rv(sim)


def test_va_ecmo_raises_afterload_and_distends_the_lv(va_ecmo_loops) -> None:  # noqa: ANN001
    before, low, high, _, _ = va_ecmo_loops
    assert high.ea is None or low.ea is None or high.ea > low.ea  # arterial elastance rises with flow
    assert high.esp > before.esp
    assert high.edv > before.edv and high.edp > before.edp
    assert high.stroke_volume < low.stroke_volume < before.stroke_volume


def test_high_va_ecmo_flow_closes_the_aortic_valve_and_flattens_the_loop(va_ecmo_loops) -> None:  # noqa: ANN001
    _, _, high, _, _ = va_ecmo_loops
    assert not high.valve_opened
    assert high.i_valve_open is None and high.i_valve_close is None
    assert high.stroke_volume < 10  # the loop has collapsed to a near-vertical sliver


def test_va_ecmo_shrinks_the_rv_loop(va_ecmo_loops) -> None:  # noqa: ANN001
    _, _, _, rv_before, rv_after = va_ecmo_loops
    assert rv_after.stroke_volume < rv_before.stroke_volume
    assert rv_after.stroke_work_j < rv_before.stroke_work_j


def test_microaxial_pump_unloads_the_lv_and_cuts_oxygen_demand() -> None:
    sim = shock()
    sim.attach_ecmo("VA", rpm=4600)
    settle(sim, 25)
    before = lv(sim)
    sim.attach_impella(p_level=4)
    settle(sim, 20)
    p4 = lv(sim)
    sim.apply_command(SetImpella(p_level=8))
    settle(sim, 20)
    p8 = lv(sim)
    assert p4.edv < before.edv and p4.edp < before.edp
    assert p8.edv < p4.edv and p8.edp < p4.edp  # progressive unloading
    assert p8.pva_mmhg_ml < before.pva_mmhg_ml  # less myocardial oxygen demand


def test_unloading_pump_makes_the_loop_triangular() -> None:
    """With the pump draining the LV there is no isovolumic phase: volume falls as pressure rises."""
    sim = shock()
    sim.attach_impella(p_level=9)
    settle(sim, 25)
    loop = lv(sim)
    assert loop.i_end_systole is not None
    v_ed = loop.points[0][0]
    # a third of the way into contraction the LV has already lost volume
    i = max(1, loop.i_end_systole // 3)
    assert loop.points[i][0] < v_ed - 2.0
    assert loop.points[i][1] > loop.edp + 5.0


def test_durable_lvad_shifts_the_loop_left() -> None:
    sim = advanced_hf(20)
    before = lv(sim)
    sim.attach_heartmate3(5400)
    settle(sim, 25)
    after = lv(sim)
    assert after.edv < before.edv
    assert after.edp < before.edp
    assert after.pva_mmhg_ml < before.pva_mmhg_ml


def test_balloon_pump_lowers_end_systolic_pressure() -> None:
    sim = shock()
    before = lv(sim)
    sim.attach_iabp()
    settle(sim, 25)
    after = lv(sim)
    assert after.esp < before.esp
    assert after.stroke_volume > before.stroke_volume
    assert after.edp <= before.edp + 0.5


def test_tamponade_raises_both_relations_without_changing_contractility() -> None:
    sim = healthy()
    before = lv(sim)
    sim._set_baseline(pericardial_pressure=16.0)
    settle(sim, 25)
    after = lv(sim)
    assert after.p_ext > before.p_ext + 10
    assert after.ees == pytest.approx(before.ees)
    assert after.stroke_volume < before.stroke_volume
    assert after.edp > before.edp


# ------------------------------------------------------------------ telemetry
def test_frame_carries_metrics_every_tick_and_the_loop_once_per_beat() -> None:
    sim = healthy()
    frame = sim.advance(1.0)
    assert frame.pv is not None and frame.pv.lv_edv is not None and frame.pv.lv_ea is not None
    assert frame.pv_loop is not None and frame.pv_loop.lv.points
    assert frame.pv_loop.normal is not None and frame.pv_loop.normal.lv is not None
    seq = frame.pv_loop.seq
    # one loop per closed beat, not one per tick: at 75 bpm, 2 s of 30 Hz frames carry 2-3 loops
    frames = [sim.advance(1.0 / 30.0) for _ in range(60)]
    with_loop = [f for f in frames if f.pv_loop is not None]
    assert 2 <= len(with_loop) <= 4
    assert all(f.pv is not None for f in frames)
    assert [f.pv_loop.seq for f in with_loop] == sorted({f.pv_loop.seq for f in with_loop})  # type: ignore[union-attr]
    assert with_loop[0].pv_loop.seq > seq  # type: ignore[union-attr]


def test_case_start_reference_is_captured_once() -> None:
    sim = healthy()
    sim.time_origin = sim.time
    sim.run(6.0)
    start = sim.pv.case_start
    assert start is not None and start.lv is not None
    sim.circ.add_volume(600)
    sim.run(20.0)
    assert sim.pv.case_start is start  # the ghost does not follow the patient
    assert lv(sim).edv > start.lv.edv


# ------------------------------------------------- shape of the ejection limb
def _ejection_profile(sim):  # noqa: ANN001, ANN202
    """LV pressure and flow through one ejection, sampled from the engine itself."""
    c, dt = sim.circ, sim.dt
    rec = []
    for _ in range(6000):
        pr = c.pressures()
        f = c.native_flows(pr, dt)
        rec.append((c.t, pr.lv, f.aortic, c.v[4]))
        sim.step()
        if len(rec) > 200 and any(r[2] > 1.0 for r in rec[-200:]) and all(r[2] == 0.0 for r in rec[-30:]):
            break
    return [r for r in rec if r[2] > 1.0]


def test_pressure_peaks_past_the_middle_of_ejection() -> None:
    """The loop's top is a dome: the aortic root fills faster than it empties into the rest of the
    arterial tree, so root (and ventricular) pressure peaks with about half the stroke volume gone
    and then falls back to the incisura, where the aortic valve shuts. On the loop, which is drawn
    against volume, the apex sits just past the middle of the ejection limb and the top-left corner
    (aortic valve closure) lies well below it, instead of the straight line rising to end-systole
    that a pure elastance model draws."""
    for patient in (healthy, shock):
        ej = _ejection_profile(patient())
        assert len(ej) > 50
        peak = max(ej, key=lambda r: r[1])
        edv, esv = ej[0][3], ej[-1][3]
        # where the apex sits along the ejection limb, by volume: what the eye reads off the loop
        fraction = (edv - peak[3]) / (edv - esv)
        assert 0.4 < fraction < 0.8, f"{patient.__name__}: apex at {fraction:.0%} of the stroke volume"
        # convex: pressure falls meaningfully between the peak and aortic valve closure
        assert peak[1] - ej[-1][1] > 8.0


def test_flow_peaks_in_early_ejection_and_lags_the_gradient() -> None:
    ej = _ejection_profile(healthy())
    t0, t1 = ej[0][0], ej[-1][0]
    q_peak = max(ej, key=lambda r: r[2])
    p_peak = max(ej, key=lambda r: r[1])
    assert (q_peak[0] - t0) / (t1 - t0) < 0.45  # flow peaks early
    assert q_peak[0] < p_peak[0]  # and before peak pressure
    assert 120.0 < (t1 - t0) * 1000.0 < 280.0  # a plausible ejection time


def test_semilunar_valve_does_not_reopen_within_a_beat() -> None:
    """Once ejection has stopped, the late rise in elastance belongs to isovolumic relaxation."""
    sim = healthy()
    c, dt = sim.circ, sim.dt
    opens, was_open = 0, False
    start_beat = c.beat_index
    while c.beat_index - start_beat < 2:
        f = c.native_flows(c.pressures(), dt)
        now_open = f.aortic > 1.0
        if now_open and not was_open:
            opens += 1
        was_open = now_open
        sim.step()
    assert opens <= 2  # at most one ejection per beat


def test_hemodynamics_stay_physiological_with_the_new_outflow() -> None:
    h = hemo(healthy())
    assert 110 <= h.systolic_bp <= 135 and 65 <= h.diastolic_bp <= 85
    assert 85 <= h.mean_arterial_pressure <= 105
    assert 60 <= h.native_stroke_volume <= 100
    assert 18 <= h.pa_systolic <= 32 and 6 <= h.pa_diastolic <= 18
