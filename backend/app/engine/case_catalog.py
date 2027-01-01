"""Case library tags: training level, device family and topic for every scenario.

The case library (frontend ``/cases``) groups cases by **training level** and filters them by
**device** and **topic**. Tags live here, in one table, so the faculty view of "who is this case
for" can be adjusted without touching scenario files. ``tests/test_case_catalog.py`` fails if a
scenario in ``app/scenarios`` has no entry, so new cases must be placed on purpose.

Scenarios saved later by the generator CLI that are not in the table fall back to a level from
their ``difficulty`` and to device families derived from their initial devices.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Level = Literal["start", "foundations", "advanced", "team_crisis", "masterclass"]
CaseFormat = Literal["sandbox", "drill", "scenario"]

#: Order and wording shared with the frontend (it keeps its own copy of the descriptions).
LEVELS: tuple[Level, ...] = ("start", "foundations", "advanced", "team_crisis", "masterclass")

#: Device families used by the library filter. Headline MCS devices only.
DEVICE_FAMILIES: tuple[str, ...] = (
    "VA-ECMO", "VV-ECMO", "Microaxial pump", "IABP", "Durable LVAD", "Temporary VAD / BiVAD", "LA-FA VAD",
)

#: Topics used by the library filter.
TOPICS: tuple[str, ...] = (
    "Pressure-volume loops",
    "LV distension & venting",
    "Suction & preload",
    "Oxygenation & CO2",
    "Oxygenator & circuit",
    "Recirculation",
    "Differential hypoxaemia",
    "Balloon pump timing",
    "Pump thrombosis",
    "Bleeding & tamponade",
    "RV failure",
    "Post-cardiotomy",
    "Weaning & recovery",
    "Device selection",
    "Valve & structural lesions",
    "Kidneys & CRRT",
    "Pacing & rhythm",
    "Shock states & vasoactive drugs",
    "Orientation",
)


@dataclass(frozen=True)
class CaseTags:
    level: Level
    topics: tuple[str, ...]
    #: Devices the case teaches beyond those in place at the start (for example the device the
    #: team is expected to choose in a device-selection case).
    extra_devices: tuple[str, ...] = field(default=())


_T = CaseTags
CASE_TAGS: dict[str, CaseTags] = {
    # ---------------------------------------------------------------- start here
    "healthy_baseline": _T("start", ("Orientation",)),
    "pv_loop_lab": _T("foundations", ("Pressure-volume loops",)),
    "preset_pv_loops_va_ecmo": _T("foundations", ("Pressure-volume loops", "LV distension & venting"), ("Microaxial pump", "IABP")),
    # ---------------------------------------------------------------- foundations
    # One device, one problem with a textbook presentation: recognise it and fix it.
    "preset_va_ecmo_lv_distension": _T("foundations", ("LV distension & venting",), ("Microaxial pump",)),
    "preset_impella_suction": _T("foundations", ("Suction & preload",)),
    "preset_harlequin": _T("foundations", ("Differential hypoxaemia",)),
    "preset_iabp_timing_helium": _T("foundations", ("Balloon pump timing", "Post-cardiotomy")),
    "iabp_timing": _T("foundations", ("Balloon pump timing",)),
    "preset_hm3_low_flow": _T("foundations", ("Suction & preload", "RV failure")),
    "hm3_low_flow": _T("foundations", ("Suction & preload", "Bleeding & tamponade")),
    "preset_vv_hypercapnia_sweep": _T("foundations", ("Oxygenation & CO2",)),
    "vv_ecmo_recirculation": _T("foundations", ("Recirculation", "Oxygenator & circuit")),
    "preset_pacing_post_cardiotomy": _T("foundations", ("Pacing & rhythm", "Post-cardiotomy")),
    # ---------------------------------------------------------------- advanced
    # Less common devices, two interacting problems, or a diagnosis that needs circuit numbers.
    "preset_rv_failure_impella_rp": _T("advanced", ("RV failure",)),
    "preset_temporary_bivad_bleeding": _T("advanced", ("Bleeding & tamponade", "Post-cardiotomy")),
    "preset_crrt_aki_overload": _T("advanced", ("Kidneys & CRRT",)),
    "preset_vv_oxygenator_failure": _T("advanced", ("Oxygenator & circuit", "Oxygenation & CO2")),
    "preset_central_ecmo_lv_vent": _T("advanced", ("LV distension & venting", "Post-cardiotomy", "Oxygenator & circuit")),
    "preset_vv_oxygenator_thrombosis": _T("advanced", ("Oxygenator & circuit",)),
    "preset_vv_co2_clearance_failure": _T("advanced", ("Oxygenator & circuit", "Oxygenation & CO2")),
    "preset_la_fa_vad_shock": _T("advanced", ("Suction & preload",)),
    "hm3_pump_thrombosis": _T("advanced", ("Pump thrombosis",)),
    "ecpella_suction": _T("team_crisis", ("Suction & preload", "Bleeding & tamponade")),
    "harlequin_lv_recovery": _T("advanced", ("Differential hypoxaemia", "Weaning & recovery")),
    "vv_ards_membrane_failure": _T("advanced", ("Oxygenator & circuit", "Oxygenation & CO2")),
    "vv_ecmo_oxygenation_limits": _T("advanced", ("Oxygenation & CO2", "Oxygenator & circuit")),
    "vv_drainage_chatter_volume_vs_abdomen": _T("advanced", ("Suction & preload", "Oxygenator & circuit")),
    "vv_recirculation_or_high_output": _T("advanced", ("Recirculation", "Oxygenation & CO2")),
    "vv_ecmo_oxygen_content_transfer_delivery": _T("advanced", ("Oxygenation & CO2",)),
    "surgical_microaxial_day_six": _T("advanced", ("Suction & preload", "Bleeding & tamponade")),
    "postcardiotomy_vasoplegia": _T("advanced", ("Shock states & vasoactive drugs", "Post-cardiotomy"), ("IABP",)),
    # ---------------------------------------------------------------- bedside trap series
    # Ronny's tutoring series: the console looks like it is telling you what to do, and it is not.
    "impella_trap_high_wedge_with_suction": _T("advanced", ("Suction & preload", "LV distension & venting")),
    "impella_trap_normal_pump_inadequate_support": _T("advanced", ("LV distension & venting", "Suction & preload")),
    "impella_trap_thrombosis_or_high_speed": _T("advanced", ("Pump thrombosis",)),
    "impella_trap_falling_native_contribution": _T("advanced", ("Weaning & recovery", "LV distension & venting")),
    "impella_trap_ecpella_keep_the_circuit_up": _T("team_crisis", ("Suction & preload", "RV failure"), ("Temporary VAD / BiVAD",)),
    "impella_wean_recruitment_at_a_price": _T("advanced", ("Weaning & recovery", "LV distension & venting")),
    "impella_wean_arrhythmia_at_low_support": _T("advanced", ("Weaning & recovery", "Pacing & rhythm")),
    "impella_wean_map_falls_but_passes": _T("advanced", ("Weaning & recovery",)),
    "impella_wean_rv_fails_the_trial": _T("team_crisis", ("Weaning & recovery", "RV failure"), ("Temporary VAD / BiVAD",)),
    "impella_wean_confounded_by_inotrope": _T("advanced", ("Weaning & recovery", "Shock states & vasoactive drugs")),
    "impella_console_signal_normal": _T("foundations", ("Suction & preload", "LV distension & venting")),
    "impella_console_too_deep": _T("foundations", ("Suction & preload",)),
    # Right-sided microaxial pump series.
    "impella_rp_high_pulmonary_load": _T("advanced", ("RV failure", "Device selection")),
    "impella_rp_unmasks_the_left_ventricle": _T("team_crisis", ("RV failure", "LV distension & venting"), ("Microaxial pump",)),
    "impella_rp_low_preload": _T("advanced", ("RV failure", "Suction & preload")),
    "impella_rp_pump_not_oxygenator": _T("team_crisis", ("RV failure", "Oxygenation & CO2"), ("VV-ECMO",)),
    "impella_rp_deceptive_cvp": _T("advanced", ("RV failure", "Bleeding & tamponade")),
    # Mixed-device shock and device-selection cases.
    "mixed_biventricular_shock_preserved_lungs": _T("team_crisis", ("Device selection", "RV failure"), ("VA-ECMO", "Temporary VAD / BiVAD")),
    "ecpella_unloading_unmasks_the_rv": _T("team_crisis", ("RV failure", "LV distension & venting"), ("Temporary VAD / BiVAD",)),
    "device_selection_postcardiotomy_rv_after_root": _T("team_crisis", ("Device selection", "RV failure", "Post-cardiotomy"), ("Temporary VAD / BiVAD", "VA-ECMO")),
    "device_selection_rvad_rising_pvr": _T("masterclass", ("Device selection", "RV failure", "Oxygenation & CO2"), ("VA-ECMO",)),
    "preset_impella_suction_empty_patient": _T("foundations", ("Suction & preload",)),
    "preset_impella_suction_rv_failure": _T("foundations", ("Suction & preload", "RV failure"), ("Temporary VAD / BiVAD",)),
    "impella_console_backed_out": _T("advanced", ("Suction & preload",)),
    "impella_trap_low_flow_underfilled": _T("advanced", ("Suction & preload",)),
    "impella_trap_rv_failure_starves_the_pump": _T("advanced", ("Suction & preload", "RV failure"), ("Temporary VAD / BiVAD",)),
    "impella_trap_flat_line_good_perfusion": _T("advanced", ("LV distension & venting", "Weaning & recovery")),
    "impella_trap_hemolysis_on_support": _T("advanced", ("Pump thrombosis", "Suction & preload")),
    # ---------------------------------------------------------------- guideline-framework shock series
    # Recognise, stage and decide: the hour before (or instead of) a device.
    "shock_ami_before_the_pump": _T("advanced", ("Shock states & vasoactive drugs", "Device selection"), ("Microaxial pump", "IABP")),
    "shock_normal_blood_pressure": _T("advanced", ("Shock states & vasoactive drugs", "Device selection"), ("Microaxial pump", "IABP")),
    "shock_rv_infarct_clear_lungs": _T("advanced", ("RV failure", "Device selection"), ("Microaxial pump", "Temporary VAD / BiVAD", "VA-ECMO")),
    "shock_low_output_after_cabg": _T("team_crisis", ("Post-cardiotomy", "Shock states & vasoactive drugs", "Device selection"),
                                      ("Microaxial pump", "VA-ECMO", "IABP")),
    "shock_when_not_to_offer_a_pump": _T("team_crisis", ("Device selection", "Shock states & vasoactive drugs"),
                                        ("Microaxial pump", "VA-ECMO", "IABP")),
    # ---------------------------------------------------------------- blueprint decision-node cases
    # Authored as decision nodes with named branches (app/ai/blueprints.py).
    "va_ecmo_cannulation_lv_distension": _T("team_crisis", ("Device selection", "LV distension & venting", "Differential hypoxaemia"),
                                            ("VA-ECMO", "Microaxial pump", "IABP")),
    "lvad_acute_rv_failure_suction": _T("team_crisis", ("RV failure", "Suction & preload", "Device selection"),
                                        ("Durable LVAD", "Temporary VAD / BiVAD")),
    # ---------------------------------------------------------------- team crisis
    # Evolving cases built for the whole team: recognise, escalate, coordinate, debrief.
    "ecpella_shock": _T("team_crisis", ("LV distension & venting",), ("Microaxial pump",)),
    "cs_va_ecmo_lv_distension": _T("team_crisis", ("LV distension & venting",), ("Microaxial pump",)),
    "ecpella_stemi_lv_distension_suction": _T("team_crisis", ("LV distension & venting", "Suction & preload"), ("Microaxial pump",)),
    "va_ecmo_postcardiotomy_persistent_shock": _T("team_crisis", ("Post-cardiotomy", "Bleeding & tamponade")),
    "va_ecmo_weaning_rv_failure": _T("team_crisis", ("Weaning & recovery", "RV failure"), ("Temporary VAD / BiVAD",)),
    "impella_trap_two_pumps_one_circulation": _T("team_crisis", ("LV distension & venting", "Suction & preload"), ("Microaxial pump",)),
    # ---------------------------------------------------------------- masterclass
    # Device strategy: the right device is often not in yet, and the choice is the test.
    "device_selection_postcardiotomy_lv_vent": _T("masterclass", ("Device selection", "LV distension & venting", "Post-cardiotomy"), ("Microaxial pump", "IABP", "LA-FA VAD")),
    "device_selection_rvad_failing_lv_bivad": _T("masterclass", ("Device selection", "RV failure"), ()),
    "device_selection_post_mi_vsd_ecpella": _T("masterclass", ("Device selection", "Valve & structural lesions"), ("VA-ECMO", "Microaxial pump")),
    "device_selection_papillary_rupture_mr": _T("masterclass", ("Device selection", "Valve & structural lesions"), ("VA-ECMO", "IABP")),
    "device_selection_myocarditis_wean": _T("masterclass", ("Device selection", "Weaning & recovery"), ("VA-ECMO", "Microaxial pump")),
    "device_selection_massive_pe": _T("masterclass", ("Device selection", "RV failure"), ("VA-ECMO", "Temporary VAD / BiVAD")),
    "device_selection_aortic_root_failure": _T("masterclass", ("Device selection", "Post-cardiotomy", "LV distension & venting"), ("VA-ECMO",)),
    "device_selection_severe_ai": _T("masterclass", ("Device selection", "Valve & structural lesions"), ("VA-ECMO", "IABP")),
    "device_selection_lvot_obstruction": _T("masterclass", ("Device selection", "Valve & structural lesions"), ("VA-ECMO", "IABP")),
    "device_selection_pah_rv_failure": _T("masterclass", ("Device selection", "RV failure"), ("VA-ECMO",)),
    "device_selection_transplant_pgd": _T("masterclass", ("Device selection", "RV failure", "Post-cardiotomy"), ("VA-ECMO", "Temporary VAD / BiVAD")),
    # Balloon pump teaching series (app/ai/iabp_nodes.py).
    "iabp_late_deflation_post_mi": _T("foundations", ("Balloon pump timing",)),
    "iabp_late_inflation_missed_diastole": _T("foundations", ("Balloon pump timing", "Valve & structural lesions")),
    "iabp_early_deflation_short_augmentation": _T("foundations", ("Balloon pump timing",)),
    "iabp_early_inflation_systolic_load": _T("foundations", ("Balloon pump timing",)),
    "iabp_working_but_not_enough": _T("advanced", ("Balloon pump timing", "Device selection"), ("Microaxial pump",)),
    "iabp_augmentation_falls_vasoplegia": _T("advanced", ("Balloon pump timing", "Shock states & vasoactive drugs")),
    "iabp_variable_augmentation_af": _T("advanced", ("Balloon pump timing", "Pacing & rhythm")),
    "iabp_augmentation_falls_rv_failure": _T("advanced", ("Balloon pump timing", "RV failure")),
    "iabp_rv_failure_fluid_question": _T("team_crisis", ("RV failure", "Balloon pump timing"), ("Temporary VAD / BiVAD",)),
    "iabp_support_ceiling_escalation": _T("team_crisis", ("Device selection", "Balloon pump timing", "Shock states & vasoactive drugs"), ("Microaxial pump", "VA-ECMO")),
    "iabp_acute_mitral_regurgitation": _T("team_crisis", ("Valve & structural lesions", "Balloon pump timing")),
    "iabp_balloon_rupture": _T("team_crisis", ("Balloon pump timing", "Bleeding & tamponade")),
    "iabp_migration_distal_oliguria": _T("advanced", ("Balloon pump timing", "Kidneys & CRRT")),
    "iabp_migration_proximal_left_arm": _T("advanced", ("Balloon pump timing",)),
    "iabp_undersized_balloon": _T("advanced", ("Balloon pump timing",)),
    # ---------------------------------------------------------------- assist-device teaching series
    # A low (or high) pump number is a finding, not a diagnosis: left-sided, right-sided and both.
    "lvad_rv_failure_starves_the_pump": _T("advanced", ("RV failure", "Suction & preload"), ("Temporary VAD / BiVAD",)),
    "lvad_afterload_lowers_the_flow": _T("advanced", ("Shock states & vasoactive drugs",)),
    "lvad_power_up_flow_looks_better": _T("advanced", ("Pump thrombosis",)),
    "lvad_aortic_insufficiency_recirculation": _T("advanced", ("Valve & structural lesions", "LV distension & venting")),
    "lvad_suction_after_diuresis": _T("foundations", ("Suction & preload",)),
    "lvad_tamponade_after_implant": _T("advanced", ("Bleeding & tamponade", "Post-cardiotomy")),
    "rvad_flow_outruns_the_left_ventricle": _T("advanced", ("RV failure", "LV distension & venting")),
    "rvad_underfilled_after_bleeding": _T("advanced", ("Suction & preload", "Bleeding & tamponade")),
    "bivad_right_pump_outruns_the_left": _T("team_crisis", ("RV failure", "LV distension & venting")),
    "bivad_left_pump_thrombosis_bottleneck": _T("team_crisis", ("Pump thrombosis", "RV failure")),
    "bivad_right_side_underdelivers": _T("team_crisis", ("RV failure", "Suction & preload")),
    # Circuit pressure and haemolysis pair (app/ai/ecmo_circuit_cases.py).
    "vv_ecmo_more_speed_no_more_flow": _T("advanced", ("Suction & preload", "Oxygenator & circuit", "Oxygenation & CO2")),
    "va_ecmo_hemolysis_not_the_drainage": _T("advanced", ("Oxygenator & circuit", "Pump thrombosis")),
}

_DIFFICULTY_LEVEL: dict[str, Level] = {
    "junior_fellow": "foundations",
    "senior_fellow": "advanced",
    "multidisciplinary_crisis": "team_crisis",
}


def case_format(scenario_id: str) -> CaseFormat:
    """Quick drill (``preset_*``), sandbox, or evolving scenario."""
    if scenario_id.startswith("preset_"):
        return "drill"
    if scenario_id == "healthy_baseline":
        return "sandbox"
    return "scenario"


def device_family(device: str) -> str | None:
    """Catalogue device label ("Percutaneous microaxial pump", "Temporary RVAD", ...) -> library filter family."""
    if "microaxial pump" in device.lower():
        return "Microaxial pump"
    if device.startswith("Temporary RVAD") or device.startswith("Temporary LVAD"):
        return "Temporary VAD / BiVAD"
    if device == "Percutaneous LA-FA VAD":
        return "LA-FA VAD"
    return device if device in DEVICE_FAMILIES else None


def library_tags(scenario_id: str, devices: list[str], difficulty: str | None) -> dict[str, object]:
    """Level, case format, device families and topics for one catalogue entry."""
    tags = CASE_TAGS.get(scenario_id)
    families = [f for f in (device_family(d) for d in devices) if f]
    if tags:
        families += list(tags.extra_devices)
    ordered = [f for f in DEVICE_FAMILIES if f in families]
    if tags:
        level: Level = tags.level
    elif case_format(scenario_id) == "sandbox":
        level = "start"
    else:
        level = _DIFFICULTY_LEVEL.get(difficulty or "", "advanced")
    return {
        "level": level,
        "case_format": case_format(scenario_id),
        "device_families": ordered,
        "topics": list(tags.topics) if tags else [],
    }
