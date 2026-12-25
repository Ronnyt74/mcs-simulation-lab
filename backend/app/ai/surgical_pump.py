"""Debrief answer key for ``surgical_microaxial_day_six``.

One pump alarm sounds twice. The first time the inlet has moved against the ventricular wall after a
walk (filling pressures unchanged); the second time the ventricle is empty because the axillary graft
site is bleeding on heparin (filling pressures and haemoglobin down). The item grades whether the team
told the two apart, then prints the reasoning either way.
"""

from __future__ import annotations

from app.ai.masterclass import _act, _any, _event_time, _first, _is, _row_at, _said, snapshot
from app.engine.event_logger import fmt_t

SCENARIO_ID = "surgical_microaxial_day_six"

GUIDELINE = ("Suction on a microaxial pump is a question about the inlet and the filling, not a request for speed: read CVP, wedge and "
             "haemoglobin, image the position, and lower the P-level while the cause is treated.")

_RAISED = lambda a: a["command_type"] == "set_impella" and (a["command"].get("p_level") or 0) >= 8
_BLOOD = _any(_is("transfuse_blood_product", product="prbc"), _is("administer_bolus", fluid="prbc"))
_HEPARIN_OFF = lambda a: (a["command_type"] == "set_infusion" and a["command"].get("drug") == "heparin"
                          and a["command"].get("rate") == 0)

KEY = (
    ("Flat line, first minutes: MAP near 70, lactate normal, making urine. The pump carries the whole output and the aortic valve stays "
    "shut, so there is almost no pulse. A cuff and sometimes a pulse oximeter will not read. This is expected at this level of support. "
    "Follow MAP, lactate and urine, and look for thrombus at the aortic valve and root on routine echo."),
    ("First alarm, after the walk: CVP and wedge did not change, so the ventricle was still full. The inlet had moved against the wall. "
    "This pump comes from the axillary artery and has no pigtail to hold it off the wall, so arm and shoulder movement can shift it. "
    "Image it, reposition under imaging, and lower the P-level if the alarm persists while you wait. Fluid does not help a full ventricle."),
    ("Second alarm, three hours later: heart rate up, CVP and wedge down to low single digits, haemoglobin down more than 2 g/dL. The inlet was "
    "in a good position and the ventricle was empty. The blood was in the shoulder: the axillary graft site is a surgical wound in an "
    "anticoagulated patient. Hold heparin, transfuse, call the surgeon, and tell the team what the pump purge contains, because a heparin "
    "purge still delivers heparin."),
    ("Lowering the P-level is a trade. This heart ejects almost nothing on its own, so MAP falls when the pump is turned down. A step to P5 or "
    "P6 quiets the suction for the minutes it takes to get blood in. Return to the earlier level once the ventricle has filled."),
    ("Bedside pearl: the same alarm does not mean the same problem. Look at CVP and wedge first. Unchanged means check the position; falling "
    "means find the blood."),
)


def evaluate(log: dict, _m: dict) -> tuple[str, list[str]]:
    lines: list[str] = []
    faults = 0
    walk = _event_time(log, "The pump shifted")
    bleed = _event_time(log, "Time jump")
    for label, t0 in (("First alarm", walk), ("Second alarm", bleed)):
        row = _row_at(log, t0 + 45.0) if t0 is not None else None
        if row:
            lines.append(f"{label}: {fmt_t(row['t_s'])} {snapshot(row)}")
    if walk is None:
        return "missed", ["The session ended before the first alarm.", *KEY]

    fixed = _first(log, _is("set_impella", position="correct"), after=walk, before=bleed if bleed is not None else float("inf"))
    if fixed:
        lines.append(f"Inlet repositioned after the walk ({_act(fixed)}).")
    else:
        lines.append("The inlet was not repositioned after the walk." + (" The time jump corrected it." if bleed is not None else ""))
        faults += 1

    if bleed is None:
        lines.append("The session ended before the second alarm, so the bleeding was not reached.")
        faults += 1
    else:
        blood, off = _first(log, _BLOOD, after=bleed), _first(log, _HEPARIN_OFF, after=bleed)
        lines.append(f"Red cells given ({_act(blood)})." if blood else "No red cells were given for the second alarm.")
        lines.append(f"Heparin stopped ({_act(off)})." if off else "Heparin kept running into a bleeding surgical site.")
        faults += (blood is None) + (off is None)
        said = _said(log, "bleed", "hematoma", "haematoma", "axillary", "shoulder", after=bleed)
        lines.append(f"Bleeding site named out loud at {said['t']}." if said else "Nobody named the bleeding site out loud.")

    raised = _first(log, _RAISED)
    if raised:
        lines.append(f"The pump was turned up ({_act(raised)}). With the inlet against the wall or the ventricle empty, more speed pulls the "
                     "wall in harder: more suction, less flow, more haemolysis.")
        faults += 1
    return ("pass" if faults == 0 else "partial" if faults == 1 else "missed"), lines + list(KEY)


def items(rubric_item: type) -> dict[str, list]:
    """SCENARIO_EXTRAS entry, built with rubrics.RubricItem (passed in to avoid an import cycle)."""
    return {SCENARIO_ID: [rubric_item("same_alarm_two_causes", "Tell the two suction alarms apart: moved inlet first, empty ventricle second",
                                      GUIDELINE, "physician", "Hemodynamic Recognition", evaluate)]}
