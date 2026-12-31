"""The echo must show what the case describes: chamber size, how often the aortic valve opens, smoke, shunt."""

from __future__ import annotations

import pytest

from app.ai.tools import aortic_valve_words, lv_size_words, septal_defect_words
from app.engine.chamber_size import MIN_OPENING_RATIO, opening_ratio, smoke_density
from app.engine.circulation import LV, RV
from app.scenarios.loader import build_simulation, load_scenario

VSD = "device_selection_post_mi_vsd_ecpella"


def run(sid: str, seconds: float):
    r = build_simulation(load_scenario(sid))
    r.run(seconds)
    return r


def mean(sim, name: str, beats: int = 12) -> float:
    h = list(sim.history)[-beats:]
    return sum(getattr(b, name) for b in h) / len(h)


# ---------------------------------------------------------------- the size shift is only a size
def test_size_shift_changes_volumes_but_not_pressures_or_flows() -> None:
    a = build_simulation(load_scenario("shock_ami_before_the_pump"))
    b = build_simulation(load_scenario("shock_ami_before_the_pump"))
    blood = float(sum(b.sim.circ.v))
    ch = b.sim.chambers.lv
    b.sim.chambers._shift(b.sim, LV, ch, 50.0, limit=None)
    ch.anchor = ch.shift
    assert float(sum(b.sim.circ.v)) == pytest.approx(blood)
    a.run(12)
    b.run(12)
    assert mean(b.sim, "lvedv") - mean(a.sim, "lvedv") == pytest.approx(50.0, abs=1.5)
    assert mean(b.sim, "lvesv") - mean(a.sim, "lvesv") == pytest.approx(50.0, abs=1.5)
    for name, tol in (("mean_arterial_pressure", 0.3), ("pcwp", 0.3), ("cvp", 0.2), ("native_cardiac_output", 0.05), ("pulse_pressure", 0.4)):
        assert mean(b.sim, name) == pytest.approx(mean(a.sim, name), abs=tol), name


def test_bare_engine_keeps_a_fixed_unstressed_volume() -> None:
    r = build_simulation(load_scenario("pv_loop_lab"))
    v0 = r.sim.baseline_params.lv.v0
    r.run(30)
    assert not r.sim.chambers.active and r.sim.baseline_params.lv.v0 == v0


def test_a_healthy_ventricle_does_not_creep() -> None:
    r = run("healthy_baseline", 60)
    assert abs(r.sim.chambers.lv.shift) < 1.0 and mean(r.sim, "lvedv") == pytest.approx(144, abs=5)


# ---------------------------------------------------------------- aortic valve
def test_opening_ratio_falls_with_ejected_volume() -> None:
    assert opening_ratio(0.0) == MIN_OPENING_RATIO
    assert opening_ratio(5.0) < opening_ratio(9.0) < opening_ratio(13.0) == 1.0


def test_smoke_grows_as_less_of_the_cavity_is_washed_out() -> None:
    assert smoke_density(60, 140) == 0.0
    assert smoke_density(1, 300) > 0.9


def test_valve_opens_about_every_third_beat_and_lv_dilates_when_native_contribution_falls() -> None:
    r = build_simulation(load_scenario("impella_trap_falling_native_contribution"))
    r.run(10)
    before = mean(r.sim, "lvedv")
    r.run(195)
    beats = list(r.sim.history)[-15:]
    opened = sum(not b.aortic_valve_closed for b in beats)
    assert 3 <= opened <= 8, f"opened on {opened} of 15 beats"
    assert mean(r.sim, "lvedv") > before + 40


# ---------------------------------------------------------------- septal rupture, stage by stage
def test_septal_rupture_echo_follows_the_stages() -> None:
    r = run(VSD, 25)
    h = r.sim.frame().hemodynamics
    start = mean(r.sim, "lvedv")
    assert h.vsd_severity == pytest.approx(0.7, abs=0.01)
    assert h.vsd_left_to_right_lpm > 1.0 and h.vsd_right_to_left_lpm < 0.2
    assert "left to right" in septal_defect_words(r.sim.frame())
    assert h.aortic_valve_opening_ratio == 1.0

    # on VA-ECMO: "the LV is bigger and the valve is opening only now and then"
    while r.sim.time < 700:
        r.run(5)
        if any("LV is bigger" in (getattr(e, "callout", None) or "") for e in r.fired):
            break
    h = r.sim.frame().hemodynamics
    assert mean(r.sim, "lvedv") > start + 25
    assert h.aortic_valve_opening_ratio < 0.7
    assert h.vsd_left_to_right_lpm > 1.5


def test_septal_rupture_next_morning_small_lv_and_reversed_shunt() -> None:
    r = run(VSD, 690)
    h = r.sim.frame().hemodynamics
    assert mean(r.sim, "lvedv") < 135
    assert h.vsd_severity == 1.0
    assert h.vsd_right_to_left_lpm > h.vsd_left_to_right_lpm
    words = septal_defect_words(r.sim.frame())
    assert "right to left" in words or "both directions" in words


# ---------------------------------------------------------------- other cases: (case, time of the echo, low, high)
@pytest.mark.parametrize(("sid", "at", "lv", "rv"), [
    ("device_selection_papillary_rupture_mr", 22, (110, 160), None),  # small and vigorous
    ("device_selection_massive_pe", 22, (30, 55), (200, 280)),  # small, underfilled LV; huge RV
    ("device_selection_postcardiotomy_rv_after_root", 102, (70, 110), (210, 280)),
    ("ecpella_unloading_unmasks_the_rv", 182, (45, 85), (210, 280)),  # very small LV, big RV
    ("impella_trap_flat_line_good_perfusion", 172, (70, 110), None),  # small and decompressed
    ("impella_trap_rv_failure_starves_the_pump", 152, (70, 110), (210, 280)),
    ("mixed_biventricular_shock_preserved_lungs", 92, (230, 310), None),  # markedly dilated
    ("impella_trap_normal_pump_inadequate_support", 172, (230, 300), None),
    ("impella_rp_unmasks_the_left_ventricle", 200, (215, 270), (140, 195)),  # RV smaller, LV dilating
    # Balloon pump series: the echo the case describes at the moment it is spoken.
    ("iabp_rv_failure_fluid_question", 360, (115, 175), (250, 320)),  # dilated RV, small LV, leftward septum
    ("iabp_augmentation_falls_rv_failure", 230, (95, 155), (240, 310)),
    ("iabp_support_ceiling_escalation", 70, (290, 360), None),  # markedly dilated LV, EF 10-15%
    # Assist-device teaching series: the echo has to show the chamber each case describes.
    ("lvad_rv_failure_starves_the_pump", 102, (70, 110), (235, 300)),  # small LV, big RV
    ("lvad_afterload_lowers_the_flow", 102, (150, 195), None),  # not small
    ("lvad_power_up_flow_looks_better", 102, (240, 320), None),  # larger than baseline
    ("lvad_aortic_insufficiency_recirculation", 102, (210, 280), None),  # dilated, volume-loaded
    ("lvad_suction_after_diuresis", 102, (45, 85), None),  # small and underfilled
    ("lvad_tamponade_after_implant", 102, (50, 98), None),  # small, constrained
    ("rvad_flow_outruns_the_left_ventricle", 102, (160, 215), (180, 240)),  # LV dilating
    ("rvad_underfilled_after_bleeding", 102, (70, 110), (115, 170)),  # decompressed on both sides
    ("bivad_right_pump_outruns_the_left", 102, (230, 300), None),  # LV filling faster than it empties
    ("bivad_left_pump_thrombosis_bottleneck", 102, (330, 400), None),  # markedly dilated
    ("bivad_right_side_underdelivers", 102, (55, 100), (225, 290)),  # tiny LV, congested RV
])
def test_chamber_size_matches_the_spoken_echo(sid: str, at: float, lv: tuple[float, float], rv: tuple[float, float] | None) -> None:
    r = run(sid, at)
    assert lv[0] <= mean(r.sim, "lvedv") <= lv[1]
    if rv is not None:
        assert rv[0] <= r.sim.cavity_ml[RV][0] <= rv[1]


# ---------------------------------------------------------------- the AI team reads the same picture
def test_ai_wording_uses_the_displayed_valve_and_size() -> None:
    h = run("healthy_baseline", 5).sim.frame().hemodynamics
    assert "every beat" in aortic_valve_words(h)
    assert "third" in aortic_valve_words(h.model_copy(update={"aortic_valve_opening_ratio": 0.33}))
    assert "not opening" in aortic_valve_words(h.model_copy(update={"aortic_valve_opening_ratio": 0.0}))
    assert [lv_size_words(v) for v in (50, 90, 130, 190, 280)] == [
        "small and underfilled", "small", "normal-sized", "moderately dilated", "markedly dilated"]
