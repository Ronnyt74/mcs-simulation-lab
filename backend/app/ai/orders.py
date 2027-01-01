"""Offline, deterministic interpreter for spoken or typed bedside orders.

Turns phrases such as "norepi up to 0.15", "perfusion, RPM 3800 and sweep 4",
"give 500 of albumin" or "send a femoral gas" into tool calls. It needs no API key,
which makes it the fallback for rooms without LiveKit/OpenAI/Gemini and the test
harness for the tool layer. Ambiguous orders ("turn up the pressor", "give some
fluid") come back as a clarifying question that quotes the current values, never
as a guessed action.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.models.telemetry import TelemetryFrame
from app.models.timeline import AI_NURSE, AI_PERFUSIONIST, AI_RT, Actor

from .describe import DRUG_LABEL, fmt_rate

PRBC_UNIT_ML = 300.0


@dataclass(frozen=True)
class ToolIntent:
    tool: str
    args: dict[str, Any]


@dataclass(frozen=True)
class Clarify:
    actor: Actor
    text: str


@dataclass(frozen=True)
class Confirm:
    pass


@dataclass(frozen=True)
class Cancel:
    pass


Intent = ToolIntent | Clarify | Confirm | Cancel


@dataclass
class Interpretation:
    intents: list[Intent] = field(default_factory=list)
    addressed: Actor | None = None
    unparsed: bool = False  # nothing recognised as an order (may be conversation)
    remainder: str = ""  # the text after any "RN," / first-name address


NUM = r"(\d+(?:\.\d+)?|\.\d+)"
_WORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9", "ten": "10", "a half": "0.5", "half": "0.5",
}
DRUGS: dict[str, str] = {
    "norepinephrine": r"nor-?epinephrine|norepi|nor epi|levophed|levo|norepinephrine|norad",
    "dobutamine": r"dobutamine|dobut|dobu|dobutrex",
    "epinephrine": r"(?<!nor)(?<!nor-)(?<!nor )epinephrine|(?<!nor)(?<!nor-)(?<!nor )\bepi\b|epinephrine",
    "vasopressin": r"vasopressin|\bvaso\b",
    "heparin": r"heparin|\bhep\b",
    "bivalirudin": r"bivalirudin|\bbival\b|\bbivi\b",
    "milrinone": r"milrinone|\bmilri\b|primacor",
    "esmolol": r"esmolol|brevibloc",
    "nicardipine": r"nicardipine|\bcardene\b|\bnicard\b",
    "inhaled_nitric_oxide": r"nitric oxide|\bi-?no\b|inhaled no\b",
    "dopamine": r"dopamine|\bdopa\b|intropin",
}
# Given as a dose over minutes, not titrated: "methylene blue 2 mig per kig", "5 grams of hydroxocobalamin".
DOSE_DRUGS: dict[str, str] = {
    "methylene_blue": r"methylene blue|methyline blue|\bmethylene\b",
    "hydroxocobalamin": r"hydroxo-?cobalamin|hydroxy-?cobalamin|cyanokit|hydroxo\b",
}
INFUSION_WORDS = r"\b(drip|infusion|infuse|continuous|gtt|per hour|an hour|/hr|/hour|mg ?/ ?h|hourly)\b"
GENERIC_PRESSOR = r"\b(pressors?|vasopressors?|inotropes?|drips?|the pressure med)\b"
UP = r"\b(up|increase|increasing|higher|bump|titrate up|go up|turn up|raise|more)\b"
DOWN = r"\b(down|decrease|decreasing|lower|wean|reduce|titrate down|go down|turn down|less)\b"
STOP = r"\b(stop|off|discontinue|d/?c|hold|pause)\b"
VERB_SPLIT = (
    r"give|start|increase|decrease|turn|go|send|draw|get|check|bump|wean|stop|set|put|bolus|flush|"
    r"reposition|clamp|unclamp|titrate|hang|run|drop|bring|come|lower|raise|reset|replace|pull"
)
CONFIRM = re.compile(r"^(yes|yeah|yep|confirm(ed)?|affirmative|do it|go ahead|proceed|correct|that'?s correct|i confirm)\b")
CANCEL = re.compile(r"^(no|nope|negative|cancel|hold off|don'?t|never ?mind|scratch that)\b")
ADDRESS = re.compile(r"^(?:hey\s+)?(perfusion(?:ist)?|perf|pump|nurse|rn|bedside|rt|respiratory therap(?:y|ist)|resp therapy|therapist)\b[,:]?\s*")


def normalise(text: str) -> str:
    t = text.lower().strip()
    t = t.replace("’", "'")
    # Generic device names (CME wording) map onto the same device words the parser knows.
    t = re.sub(r"\b(right[- ]sided|rv|right) micro-?axial( flow)? pump\b", "impella rp", t)
    t = re.sub(r"\b((percutaneous|surgical|transvalvular) )?micro-?axial( flow)? pump\b|\bmafp\b", "impella", t)
    for w, d in _WORDS.items():
        t = re.sub(rf"\b{w}\b", d, t)
    t = re.sub(r"\bpoint\s*((?:\d\b\s*)+)", lambda m: "." + re.sub(r"\s+", "", m.group(1)) + " ", t)
    t = re.sub(r"(\d)\s+\.(\d)", r"\1.\2", t)
    t = re.sub(r"\bp\s*-\s*(\d)", r"p\1", t)
    t = re.sub(r"(\d),(\d{3})\b", r"\1\2", t)
    return t


def split_clauses(text: str) -> list[str]:
    parts = re.split(rf"(?<!\d)\.(?!\d)\s*|\.(?=\s)\s*|[;!?]\s*|\s*,?\s*\band then\b\s*|\s*,?\s*\bthen\b\s*|\s*,?\s+and\s+(?=(?:{VERB_SPLIT})\b)|,\s+(?=(?:{VERB_SPLIT})\b)", text)
    return [p.strip(" ,") for p in parts if p and p.strip(" ,")]


def _num(s: str) -> float | None:
    m = re.search(NUM, s)
    return float(m.group(1)) if m else None


def _target(clause: str, current: float, *, after: str = "") -> tuple[float | None, str]:
    """(target value, how) for 'to N' / 'by N' / bare N phrasing; how in {'abs','up','down','none'}."""
    tail = clause.split(after, 1)[1] if after and after in clause else clause
    by = re.search(rf"\bby\s+{NUM}", tail)
    to = re.search(rf"\b(?:to|at|of)\s+{NUM}", tail)
    if by:
        d = float(by.group(1))
        if re.search(DOWN, clause):
            return current - d, "down"
        return current + d, "up"
    if to:
        return float(to.group(1)), "abs"
    n = _num(tail)
    if n is not None:
        return n, "abs"
    if re.search(UP, clause):
        return None, "up"
    if re.search(DOWN, clause):
        return None, "down"
    return None, "none"


# ------------------------------------------------------------------ clause parsers
def _infusion(clause: str, frame: TelemetryFrame | None) -> Intent | None:
    drug = next((d for d, pat in DRUGS.items() if re.search(pat, clause)), None)
    running = frame.infusions if frame else {}
    if drug is None:
        if re.search(GENERIC_PRESSOR, clause):
            now = ", ".join(f"{DRUG_LABEL[d].lower()} {fmt_rate(d, r)}" for d, r in running.items() if d != "heparin" and r > 0)
            return Clarify(AI_NURSE, f"Which drip, and to what? {'We have ' + now + ' on.' if now else 'Nothing running yet.'}")
        return None
    current = running.get(drug, 0.0)
    label = DRUG_LABEL[drug]
    if re.search(STOP, clause) and _num(clause) is None:
        return ToolIntent("titrate_infusion", {"drug_name": drug, "rate": 0.0})
    pat = DRUGS[drug]
    m = re.search(pat, clause)
    rest = clause[m.end():] if m else clause
    before = clause[: m.start()] if m else ""
    rate, how = _target(rest if _num(rest) is not None else clause, current)
    if rate is None and _num(before) is not None:
        rate, how = _num(before), "abs"
    if rate is None:
        unit = fmt_rate(drug, 0).split(" ", 1)[1]
        if not current:
            return Clarify(AI_NURSE, f"{label} isn't running. Start it at how many {unit}?")
        if how in ("up", "down"):
            return Clarify(AI_NURSE, f"{label}'s at {fmt_rate(drug, current)}. {how.capitalize()} to what?")
        return Clarify(AI_NURSE, f"{label}'s at {fmt_rate(drug, current)}. To what?")
    return ToolIntent("titrate_infusion", {"drug_name": drug, "rate": round(max(0.0, rate), 3)})


_FLUID_WORDS = r"\b(bolus|fluids?|saline|ns|lr|lactated ringer'?s?|ringers?|crystalloid|albumin|prbcs?|blood|red cells|units? of|volume|plasma-?lyte)\b"


def _fluid(clause: str, frame: TelemetryFrame | None) -> Intent | None:
    if not re.search(_FLUID_WORDS, clause):
        return None
    if re.search(r"\bvolume\b", clause) and re.search(r"\b(ecmo|circuit|pump)\b", clause):
        return None
    if re.search(r"\b(albumin)\b", clause):
        fluid = "albumin"
    elif re.search(r"\b(prbcs?|blood|red cells|units? of)\b", clause):
        fluid = "prbc"
    else:
        fluid = "crystalloid"
    ml = None
    m = re.search(rf"{NUM}\s*(ml|cc|mls|milliliters?|millilitres?)\b", clause)
    if m:
        ml = float(m.group(1))
    elif (m := re.search(rf"{NUM}\s*(l|liters?|litres?)\b", clause)) is not None:
        ml = float(m.group(1)) * 1000
    elif fluid == "prbc" and (m := re.search(rf"{NUM}\s*units?\b", clause)) is not None:
        ml = float(m.group(1)) * PRBC_UNIT_ML
    elif (n := _num(clause)) is not None and n >= 50:
        ml = n
    if ml is None:
        h = frame.hemodynamics if frame else None
        ctx = f" CVP is {h.cvp:.0f} and PCWP {h.pcwp:.0f}." if h else ""
        return Clarify(AI_NURSE, f"How much and which fluid?{ctx}")
    return ToolIntent("administer_fluid_bolus", {"volume_ml": ml, "fluid_type": fluid})


_ECMO_WORDS = r"\b(ecmo|circuit|rpm|rpms|revs|sweep|fdo2|fd o2|fio2|blender|membrane|oxygenator|clamp|unclamp|the pump)\b"


def _ecmo(clause: str, frame: TelemetryFrame | None, addressed: Actor | None) -> Intent | None:
    perf = addressed is AI_PERFUSIONIST
    mentions_flow = re.search(r"\bflow\b", clause) and not re.search(r"\bimpella|p-?level\b", clause)
    if not (re.search(_ECMO_WORDS, clause) or (perf and (mentions_flow or re.search(r"\b(speed|fio2|o2)\b", clause)))):
        return None
    if re.search(r"\b(vent|ventilator|peep)\b", clause) and not re.search(r"\b(ecmo|circuit|blender|sweep)\b", clause):
        return Clarify(AI_RT, "That's a ventilator setting, that's mine: which one, and to what? Perfusion has the ECMO blender.")
    e = frame.ecmo if frame else None
    if e is None:
        return Clarify(AI_PERFUSIONIST, "There is no ECMO circuit on this patient.")
    if re.search(r"\bunclamp|clamps? off|off the clamp|remove the clamp", clause):
        return ToolIntent("adjust_ecmo_settings", {"clamp": False})
    if re.search(r"\bclamp", clause):
        return ToolIntent("adjust_ecmo_settings", {"clamp": True})
    args: dict[str, Any] = {}
    if re.search(r"\bsweep\b", clause):
        seg = clause.split("sweep", 1)[1]
        v, how = _target(seg if _num(seg) is not None else clause, e.sweep_lpm)
        if v is None:
            return Clarify(AI_PERFUSIONIST, f"Sweep is {e.sweep_lpm:g} liters; {'to what' if how == 'none' else how + ' to what'}?")
        args["sweep_gas"] = round(max(0.0, v), 1)
    if re.search(r"\b(fdo2|fd o2|blender|fio2)\b", clause):
        seg = clause[list(re.finditer(r"\b(?:fdo2|fd o2|blender|fio2)\b", clause))[-1].end():]
        v = _num(seg)
        if re.search(r"\bfio2\b", clause) and not re.search(r"\b(ecmo|circuit|blender|sweep|membrane)\b", clause) and not perf:
            return Clarify(AI_PERFUSIONIST, "Do you mean the ECMO blender FdO2 or the ventilator FiO2?")
        if v is None:
            return Clarify(AI_PERFUSIONIST, f"FdO2 is {round(e.fio2 * 100)}%; to what?")
        args["fdo2"] = v / 100 if v > 1 else v
    if re.search(r"\b(rpm|rpms|revs|speed)\b", clause) or (mentions_flow and "sweep" not in clause):
        flow_target = re.search(rf"(?:flow\s+(?:to|of|at)\s+){NUM}|{NUM}\s*(?:l|liters?|litres?)\b(?:\s*(?:/|per)\s*min)?", clause)
        rpm_target = re.search(rf"{NUM}\s*(?:rpm|revs)|(?:rpm|revs|speed)\s+(?:to\s+|at\s+|by\s+)?{NUM}", clause)
        if rpm_target and "sweep" not in clause.split(rpm_target.group(0))[0][-12:]:
            v, how = _target(clause, e.rpm)
            raw = float(rpm_target.group(1) or rpm_target.group(2))
            if how in ("up", "down") and raw < 1500:
                args["rpm"] = round(v) if v is not None else None
            else:
                args["rpm"] = round(raw)
        elif flow_target and e.flow_lpm > 0.3 and "sweep" not in clause:
            target = float(flow_target.group(1) or flow_target.group(2))
            if target > 8:
                return Clarify(AI_PERFUSIONIST, f"{target:g} liters is more than this circuit gives; what flow did you want?")
            rpm = round(e.rpm * target / e.flow_lpm / 50) * 50
            args["rpm"] = max(0, min(5000, rpm))
        elif "rpm" in args or args:
            pass
        else:
            how = "up" if re.search(UP, clause) else "down" if re.search(DOWN, clause) else "to"
            return Clarify(AI_PERFUSIONIST, f"We're at {e.rpm:.0f} RPM, {e.flow_lpm:.1f} L/min; {how} to what RPM or flow?")
    if not args:
        if re.search(r"\b(check|look|numbers|pressures|how)\b", clause):
            return ToolIntent("request_diagnostic_update", {"type": "circuit_check"})
        return Clarify(AI_PERFUSIONIST, f"What change on the circuit? We're at {e.rpm:.0f} RPM, {e.flow_lpm:.1f} L/min, sweep {e.sweep_lpm:g}.")
    return ToolIntent("adjust_ecmo_settings", args)


def _impella(clause: str, frame: TelemetryFrame | None) -> Intent | None:
    mentions = re.search(r"\b(impella|p-?level|purge|cassette)\b|\bp\d\b", clause)
    if not mentions:
        return None
    rp_named = re.search(r"\b(rp|right(-sided)?( side)? impella|impella rp)\b", clause)
    left = frame.impella if frame else None
    rp = frame.impella_rp if frame else None
    use_rp = rp is not None and (rp_named is not None or left is None)
    imp = rp if use_rp else left
    if imp is None:
        return Clarify(AI_NURSE, "There is no right-sided microaxial pump in place." if rp_named else "There is no microaxial pump in place.")
    args: dict[str, Any] = {"device": "impella_rp"} if use_rp else {}
    if re.search(r"\bpurge|cassette\b", clause):
        args["reset_purge"] = True
    if re.search(r"\b(reposition|re-position|pull (it )?back|advance|fix the position)\b", clause):
        args["reposition_cannula"] = True
    m = re.search(r"\bp-?level\s*(?:to|of|at)?\s*(\d)\b|\bp(\d)\b|\bto\s+p\s*(\d)\b", clause)
    if m:
        args["p_level"] = int(next(g for g in m.groups() if g is not None))
    elif re.search(r"\b(level|p-?level|impella)\b", clause) and not args:
        by = re.search(r"\bby\s+(\d)\b", clause)
        step = int(by.group(1)) if by else None
        if re.search(UP, clause) and step:
            args["p_level"] = min(9, imp.p_level + step)
        elif re.search(DOWN, clause) and step:
            args["p_level"] = max(0, imp.p_level - step)
        elif re.search(UP + "|" + DOWN, clause):
            return Clarify(AI_NURSE, f"{'Right-sided microaxial pump' if use_rp else 'Microaxial pump'} is at P{imp.p_level}, {imp.flow_lpm:.1f} L/min; to which P-level?")
    if not [k for k in args if k != "device"]:
        return Clarify(AI_NURSE, f"What do you want on the {'Right-sided microaxial pump' if use_rp else 'Microaxial pump'}? It's at P{imp.p_level}, {imp.flow_lpm:.1f} L/min.")
    return ToolIntent("adjust_impella_settings", args)


def _offset(clause: str, word: str, current: float) -> float | None:
    """'inflation earlier by 40', 'deflate later 20', 'inflation to minus 30', 'deflation 0'."""
    m = re.search(rf"\b{word}\w*\b(.*?)(?=\b(?:inflat|deflat)\w*\b|$)", clause)
    if not m:
        return None
    seg = m.group(1)
    n = re.search(r"(minus|-)?\s*(\d+)", seg)
    if n is None:
        return None
    v = float(n.group(2))
    if re.search(r"\bearl(y|ier)\b", seg):
        return current - v
    if re.search(r"\blater?\b", seg):
        return current + v
    return -v if n.group(1) else v


def _iabp(clause: str, frame: TelemetryFrame | None) -> Intent | None:
    if not re.search(r"\b(iabp|balloon|inflat\w*|deflat\w*|augmentation|standby)\b|\b1\s*(?::|to)\s*[123]\b", clause):
        return None
    b = frame.iabp if frame else None
    if b is None:
        return Clarify(AI_NURSE, "There is no balloon pump in place.")
    args: dict[str, Any] = {}
    r = re.search(r"\b1\s*(?::|to)\s*([123])\b", clause)
    if r:
        args["ratio"] = f"1:{r.group(1)}"
    if re.search(r"\b(standby|pause|stop pumping|hold the balloon)\b", clause):
        args["standby"] = True
    elif re.search(r"\b(resume|start pumping|back on)\b", clause):
        args["standby"] = False
    inf = _offset(clause, "inflat", b.inflate_offset_ms)
    if inf is not None:
        args["inflation_offset_ms"] = int(round(inf))
    dfl = _offset(clause, "deflat", b.deflate_offset_ms)
    if dfl is not None:
        args["deflation_offset_ms"] = int(round(dfl))
    if not args:
        return Clarify(
            AI_NURSE,
            f"What change on the balloon? We're {'pumping' if b.pumping else 'in standby'} 1:{b.ratio}, inflation {b.inflate_offset_ms:+.0f}, deflation {b.deflate_offset_ms:+.0f} ms.",
        )
    return ToolIntent("adjust_iabp_settings", args)


def _tamponade(clause: str) -> Intent | None:
    if re.search(r"\bpericardiocentesis\b|\btap the (pericardium|effusion)\b", clause):
        return ToolIntent("relieve_tamponade", {"method": "pericardiocentesis"})
    if re.search(r"\bre-?explor\w*\b|\bback to the (or|operating room)\b|\bopen the chest\b|\bevacuate (the )?clot\b|\bwash ?out\b", clause):
        return ToolIntent("relieve_tamponade", {"method": "surgical_reexploration"})
    return None


def _oxy_rvad(clause: str, frame: TelemetryFrame | None) -> Intent | None:
    """RVAD oxygenator (oxy-RVAD): splice in / out, sweep, FdO2, exchange. Only when it is the RVAD that is meant."""
    r = frame.rvad if frame else None
    if r is None:
        return None
    says_r = re.search(r"\b(rvad|right vad|oxy-?rvad)\b", clause)
    oxy_words = re.search(r"\b(sweep|fdo2|fd o2|blender|membrane|oxygenator)\b", clause)
    if not oxy_words or not (says_r or (frame is not None and frame.ecmo is None)):
        return None
    if not r.oxygenator and re.search(r"\b(splice|add|put|insert|convert|start|need)\b", clause) and re.search(r"\b(oxygenator|membrane)\b", clause):
        return ToolIntent("adjust_temporary_vad", {"vad": "rvad", "oxygenator": True})
    if not r.oxygenator:
        return Clarify(AI_PERFUSIONIST, "There is no oxygenator in the RVAD circuit; do you want one spliced in?")
    if re.search(r"\b(take|remove|splice)\b.*\b(oxygenator|membrane)\b.*\bout\b|\b(remove|take out)\b.*\b(oxygenator|membrane)\b", clause):
        return ToolIntent("adjust_temporary_vad", {"vad": "rvad", "oxygenator": False})
    if re.search(r"\b(exchange|change out|swap|replace)\b.*\b(oxygenator|membrane|oxy)\b", clause):
        return ToolIntent("adjust_temporary_vad", {"vad": "rvad", "exchange_oxygenator": True})
    args: dict[str, Any] = {"vad": "rvad"}
    if re.search(r"\bsweep\b", clause):
        seg = clause.split("sweep", 1)[1]
        v, how = _target(seg if _num(seg) is not None else clause, r.sweep_lpm or 0.0)
        if v is None:
            return Clarify(AI_PERFUSIONIST, f"RVAD oxygenator sweep is {r.sweep_lpm:g} liters; {'to what' if how == 'none' else how + ' to what'}?")
        args["sweep_gas"] = round(max(0.0, v), 1)
    if re.search(r"\b(fdo2|fd o2|blender)\b", clause):
        seg = clause[list(re.finditer(r"\b(?:fdo2|fd o2|blender)\b", clause))[-1].end():]
        v = _num(seg)
        if v is None:
            return Clarify(AI_PERFUSIONIST, f"RVAD oxygenator FdO2 is {round((r.fio2 or 1.0) * 100)}%; to what?")
        args["fdo2"] = v / 100 if v > 1 else v
    if len(args) == 1:
        return ToolIntent("request_diagnostic_update", {"type": "circuit_check"})
    return ToolIntent("adjust_temporary_vad", args)


LA_FA_WORDS = r"\b(tandem ?heart|tandem|la-?fa|la to fa|transseptal|trans-septal|percutaneous lvad|perc lvad|left atrial (to femoral )?pump)\b"


def _la_fa(clause: str, frame: TelemetryFrame | None) -> Intent | None:
    """Percutaneous transseptal LA -> femoral artery VAD: cannula, infusate, distal perfusion, circuit oxygenator, speed."""
    lv = frame.temp_lvad if frame else None
    if lv is None or lv.percutaneous is None:
        return None
    pc = lv.percutaneous
    if re.search(r"\bimpella\b", clause):
        return None
    named = re.search(LA_FA_WORDS, clause) or re.search(r"\b(lvad|left vad)\b", clause)
    infusate = re.search(r"\b(infusate|seal (line|flush))\b", clause) or (
        re.search(r"\bpurge\b", clause) and (frame is None or (frame.impella is None and frame.impella_rp is None)))
    dpc = re.search(r"\b(distal perfusion|reperfusion|dpc|antegrade (perfusion )?(sheath|cannula|catheter))\b", clause)
    septal = re.search(r"\b(left atrium|la|septum|transseptal|inflow cannula|cannula)\b", clause) and re.search(
        r"\b(reposition|re-position|readvance|re-advance|advance|push|back (in|into|across)|fix)\b", clause)
    oxy = re.search(r"\b(sweep|fdo2|fd o2|blender|membrane|oxygenator)\b", clause)
    if not (named or infusate or dpc or septal or (oxy and (frame is None or (frame.ecmo is None and not (frame.rvad and frame.rvad.oxygenator))))):
        return None
    args: dict[str, Any] = {"vad": "lvad"}
    if infusate:
        if re.search(r"\b(bag|hang|new|empty|reconnect|connect)\b", clause):
            args["infusate_action"] = "change_bag"
        elif re.search(r"\b(clear|unkink|kink|occlu|block|flush|open)\w*", clause):
            args["infusate_action"] = "clear_line"
        v = _num(clause)
        if v is not None and 0 <= v <= 30 and re.search(r"\b(rate|ml|mls|cc)\b", clause):
            args["infusate_rate_ml_h"] = v
        if len(args) == 1:
            if re.search(r"\b(check|read|numbers|status|how|pressure)\b", clause):
                return ToolIntent("request_diagnostic_update", {"type": "circuit_check"})
            return Clarify(AI_PERFUSIONIST, f"Infusate is running {pc.infusate_rate_ml_h:g} mL/h at {pc.infusate_pressure_mmhg:.0f} mmHg; clear the line, hang a new bag, or change the rate?")
        return ToolIntent("adjust_temporary_vad", args)
    if dpc:
        if pc.distal_perfusion:
            return Clarify(AI_PERFUSIONIST, f"There is already a distal perfusion catheter; leg NIRS is {pc.limb_nirs:.0f}%.")
        return ToolIntent("adjust_temporary_vad", {"vad": "lvad", "distal_perfusion": True})
    if septal:
        return ToolIntent("adjust_temporary_vad", {"vad": "lvad", "reposition_cannula": True})
    if oxy:
        if not lv.oxygenator and re.search(r"\b(splice|add|put|insert|start|need)\b", clause):
            return ToolIntent("adjust_temporary_vad", {"vad": "lvad", "oxygenator": True})
        if not lv.oxygenator:
            return Clarify(AI_PERFUSIONIST, "There is no oxygenator in the LA-FA circuit; do you want one spliced in?")
        if re.search(r"\b(remove|take out)\b.*\b(oxygenator|membrane)\b|\b(oxygenator|membrane)\b.*\bout\b", clause):
            return ToolIntent("adjust_temporary_vad", {"vad": "lvad", "oxygenator": False})
        if re.search(r"\b(exchange|change out|swap|replace)\b", clause):
            return ToolIntent("adjust_temporary_vad", {"vad": "lvad", "exchange_oxygenator": True})
        if re.search(r"\bsweep\b", clause):
            seg = clause.split("sweep", 1)[1]
            v, _ = _target(seg if _num(seg) is not None else clause, lv.sweep_lpm or 0.0)
            if v is None:
                return Clarify(AI_PERFUSIONIST, f"LA-FA oxygenator sweep is {lv.sweep_lpm:g} liters; to what?")
            args["sweep_gas"] = round(max(0.0, v), 1)
        if re.search(r"\b(fdo2|fd o2|blender)\b", clause):
            seg = clause[list(re.finditer(r"\b(?:fdo2|fd o2|blender)\b", clause))[-1].end():]
            v = _num(seg)
            if v is None:
                return Clarify(AI_PERFUSIONIST, f"LA-FA oxygenator FdO2 is {round((lv.fio2 or 1.0) * 100)}%; to what?")
            args["fdo2"] = v / 100 if v > 1 else v
        if len(args) == 1:
            return ToolIntent("request_diagnostic_update", {"type": "circuit_check"})
        return ToolIntent("adjust_temporary_vad", args)
    if re.search(r"\b(turn (it )?off|stop|clamp)\b", clause):
        return Clarify(AI_PERFUSIONIST, "Stopping the LA-FA pump lets arterial blood run backwards into the left atrium; clamp both lines first. Do you want it at 3000 RPM instead?")
    target, _ = _target(clause, lv.speed_set_rpm)
    if target is not None and target >= 500:
        args["target_rpm"] = int(round(target))
        return ToolIntent("adjust_temporary_vad", args)
    if re.search(r"\b(check|read|numbers|status|how|flow)\b", clause):
        return ToolIntent("request_diagnostic_update", {"type": "circuit_check"})
    return Clarify(AI_PERFUSIONIST, f"LA-FA pump is at {lv.speed_set_rpm:.0f} RPM, {lv.flow_lpm:.1f} L/min; what change?")


def _tvad(clause: str, frame: TelemetryFrame | None) -> Intent | None:
    """Temporary centrifugal RVAD / LVAD (perfusionist console)."""
    r = frame.rvad if frame else None
    lv = frame.temp_lvad if frame else None
    says_r = re.search(r"\b(rvad|right vad|right-sided vad)\b", clause)
    says_l = re.search(r"\b(temp(orary)? lvad|left vad|lvad)\b", clause) and (frame is None or frame.heartmate3 is None)
    crank = re.search(r"\b(hand ?crank|crank)\b", clause)
    if not (says_r or (says_l and lv is not None) or ((crank or re.search(r"\bbivad\b", clause)) and (r or lv))):
        return None
    if says_r and r is None:
        return Clarify(AI_PERFUSIONIST, "There is no RVAD on this patient.")
    vad = "rvad" if says_r else ("lvad" if says_l else None)
    if vad is None:
        down = [v for v in (r, lv) if v is not None and not v.powered]
        vad = ("rvad" if down[0].config == "RVAD" else "lvad") if down else ("rvad" if r is not None else "lvad")
    v = r if vad == "rvad" else lv
    assert v is not None
    args: dict[str, Any] = {"vad": vad}
    if crank:
        args["hand_crank"] = not re.search(r"\b(off|stop)\b", clause)
    if re.search(r"\b(restore|reconnect|plug|back on) (the )?(power|mains|console)\b|\bpower back\b", clause):
        args["restore_power"] = True
        args.pop("hand_crank", None)
    if re.search(r"\b(reposition|re-position|advance|fix the position)\b", clause):
        args["reposition_cannula"] = True
    target, _ = _target(clause, v.speed_set_rpm)
    if target is not None and target >= 500:
        args["target_rpm"] = int(round(target))
    if len(args) == 1:
        if re.search(r"\b(check|read|numbers|status|how)\b", clause):
            return ToolIntent("request_diagnostic_update", {"type": "circuit_check"})
        name = "RVAD" if vad == "rvad" else "LVAD"
        return Clarify(AI_PERFUSIONIST, f"{name} is at {v.speed_set_rpm:.0f} RPM, {v.flow_lpm:.1f} L/min; what change?")
    return ToolIntent("adjust_temporary_vad", args)


def _lvad(clause: str, frame: TelemetryFrame | None) -> Intent | None:
    m = frame.heartmate3 if frame else None
    lvad_words = re.search(r"\b(lvad|heartmate|hm ?3|vad|ramp)\b", clause)
    bare_speed = m is not None and (frame is None or frame.ecmo is None) and re.search(r"\b(speed|rpm)\b", clause)
    if not lvad_words and not bare_speed:
        return None
    if m is None:
        return Clarify(AI_NURSE, "There is no LVAD on this patient.")
    if re.search(r"\bramp\b", clause):
        stop = re.search(r"\b(abort|stop|cancel|end)\b", clause)
        return ToolIntent("adjust_hm3_settings", {"perform_speed_ramp": not stop})
    target, how = _target(clause, m.speed_set_rpm)
    if target is not None and target >= 1000:
        return ToolIntent("adjust_hm3_settings", {"target_rpm": int(round(target))})
    if re.search(r"\b(check|read|numbers|status)\b", clause):
        return ToolIntent("request_diagnostic_update", {"type": "circuit_check"})
    return Clarify(AI_NURSE, f"LVAD is at {m.speed_set_rpm:.0f} RPM, {m.flow_lpm:.1f} L/min, PI {m.pulsatility_index:.1f}; to which speed?")


def _labs(clause: str) -> Intent | None:
    """Lab panels beyond the plain arterial gas."""
    stat = bool(re.search(r"\bstat\b|point[- ]of[- ]care", clause))
    panel = None
    if re.search(r"\b(thermodilution|co study|(hemo|haemo)dynamic profile|swan numbers|fick (co|cardiac output)|cardiac output study)\b", clause) or (
            re.search(r"\b(cardiac outputs?|cardiac index|svr|systemic vascular resistance)\b", clause)
            and re.search(r"\b(check|get|measure|shoot|run|do|send|need|what)\b", clause)):
        panel = "cardiac_output_study"
    elif re.search(r"\b(do2|vo2|oxygen delivery|o2 delivery|delivery and consumption|extraction)\b", clause):
        panel = "oxygen_transport"
    elif re.search(r"\b(pre ?(and|&|/) ?post (oxygenator )?gas(es)?|circuit gas(es)?|post[- ]oxygenator gas|oxygenator gas(es)?)\b", clause):
        panel = "ecmo_circuit_gas"
    elif re.search(r"\b(vbg|venous gas|mixed venous|pa gas|svo2)\b", clause):
        panel = "vbg"
    elif re.search(r"\bleft radial\b", clause):
        panel = "abg_left_radial"
    elif re.search(r"\b(hemolysis|haemolysis|ldh|free (hb|hemoglobin|haemoglobin)|pfhb|bmp|chem(istry|s)?|potassium|creatinine|lfts?)\b", clause):
        panel = "hemolysis_bmp"
    elif re.search(r"\b(coags?|coagulation|act|ptt|aptt|anti-?xa|inr|fibrinogen)\b", clause):
        panel = "coags_act"
    elif re.search(r"\b(cbc|blood count|h ?(and|&) ?h|hemoglobin|haemoglobin|hgb|platelets? count|plt count)\b", clause) and not re.search(r"\b(transfuse|give|hang|units?)\b", clause):
        panel = "cbc"
    if panel is None:
        return None
    return ToolIntent("order_lab_panel", {"panel": panel, "stat": stat})


def _transfuse(clause: str) -> Intent | None:
    if not re.search(r"\b(transfuse|transfusion|hang|units? of|platelets|ffp|fresh frozen|cryo(precipitate)?)\b", clause):
        return None
    if re.search(r"\b(platelets?|plts?)\b", clause):
        product = "platelets"
    elif re.search(r"\b(ffp|fresh frozen|plasma)\b", clause):
        product = "ffp"
    elif re.search(r"\bcryo", clause):
        product = "cryo"
    elif re.search(r"\b(prbcs?|blood|red cells|rbcs?|units?)\b", clause):
        product = "prbc"
    else:
        return None
    m = re.search(rf"{NUM}\s*(units?|bags?|doses?|pools?)\b", clause)
    units = int(float(m.group(1))) if m else 1
    if re.search(r"\bml\b", clause) and product == "prbc" and not m:
        return None  # "500 ml of blood": a bolus, handled by _fluid
    return ToolIntent("transfuse_blood_product", {"product": product, "units": max(1, min(units, 4))})


def _airway(clause: str, frame: TelemetryFrame | None) -> Intent | None:
    """RT airway procedures: suction the tube, reconnect the circuit, inline bronchodilator."""
    if re.search(r"\b(albuterol|salbutamol|bronchodilator|neb(uli[sz]er)?|inhaler|mdi|duoneb|ipratropium)\b", clause):
        return ToolIntent("airway_procedure", {"action": "inline_bronchodilator"})
    if re.search(r"\bsuction\b", clause) and re.search(r"\b(tube|ett|et tube|endotracheal|airway|secretions|patient)\b", clause) \
            and not re.search(r"\b(impella|lvad|vad|ecmo|cannula|vent line|lv vent)\b", clause):
        return ToolIntent("airway_procedure", {"action": "suction_ett"})
    if re.search(r"\b(reconnect|re-?attach|hook (them|him|her|it) back|connect)\b.*\b(vent|ventilator|circuit|tube)\b|\bback on the vent\b", clause) \
            and not re.search(r"\b(pacer|pacemaker|cables|power|crrt|ecmo)\b", clause):
        return ToolIntent("airway_procedure", {"action": "reconnect_circuit"})
    return None


def _vent(clause: str, frame: TelemetryFrame | None, addressed: Actor | None = None) -> Intent | None:
    """Ventilator orders: tidal volume, rate, PEEP, ventilator FiO2, pressure control, Ti, tube compensation, mechanics check."""
    if re.search(r"\bextubat", clause):
        return ToolIntent("adjust_ventilator", {"intubate": False})
    if re.search(r"\bintubat", clause):
        return ToolIntent("adjust_ventilator", {"intubate": True})
    vent_ctx = re.search(r"\b(vent|ventilator|peep|tidal volume|tidal|vt|resp(iratory)? rate|plateau|pressure control|volume control|atc|tube compensation|driving pressure|compliance|auto-?peep|i:e|inspiratory)\b", clause)
    no_ecmo_fio2 = (addressed is AI_RT or (frame is not None and frame.ecmo is None)) and re.search(r"\bfio2\b", clause)
    if not vent_ctx and not no_ecmo_fio2 and not (addressed is AI_RT and re.search(r"\b(rate|rr|fio2|o2|oxygen|volume|pressure|mode|settings|mechanics)\b", clause)):
        return None
    if re.search(r"\b(ecmo|circuit|blender|sweep|fdo2|membrane|oxygenator)\b", clause):
        return None
    if re.search(r"\b(check|read|numbers|mechanics|what('s| is| are)|how)\b", clause) and not re.search(r"\b(set|increase|decrease|go|change|to)\b\s*\d", clause):
        return ToolIntent("ventilator_check", {})
    args: dict[str, Any] = {}
    def after(word: str) -> float | None:
        m = re.search(rf"\b{word}\b[^0-9]*?{NUM}", clause)
        return float(m.group(m.lastindex)) if m else None
    if re.search(r"\bpressure control\b|\bpc mode\b", clause):
        args["mode"] = "PC"
    elif re.search(r"\bvolume control\b|\bvc mode\b|\bac ?vc\b", clause):
        args["mode"] = "VC"
    if (x := after(r"(tidal volume|tidal|vt)")) is not None:
        args["tidal_volume_ml"] = x
    if (x := after(r"(rate|resp rate|respiratory rate|rr)")) is not None:
        args["rate"] = x
    if (x := after(r"peep")) is not None:
        args["peep"] = x
    if (x := after(r"fio2")) is not None:
        args["fio2"] = x / 100.0 if x > 1 else x
    if (x := after(r"(inspiratory pressure|pinsp|driving pressure|pressure control|pc)")) is not None and x >= 5:
        args["inspiratory_pressure"] = x
    if (x := after(r"(inspiratory time|ti|i time)")) is not None:
        args["ti_s"] = x
    if (x := after(r"(atc|tube compensation)")) is not None:
        args["atc_percent"] = x
    elif re.search(r"\b(atc|tube compensation)\b", clause) and re.search(r"\b(off|stop|disable)\b", clause):
        args["atc_percent"] = 0.0
    elif re.search(r"\b(atc|tube compensation)\b", clause) and re.search(r"\b(on|start|enable|use)\b", clause):
        args["atc_percent"] = 100.0
    if not args:
        v = frame.ventilator if frame else None
        now = "" if v is None else f" It is {v.mode} rate {v.set_rate}, PEEP {v.peep:g}, FiO2 {round(v.fio2 * 100)}%."
        return Clarify(AI_RT, "Which ventilator setting, and to what?" + now)
    return ToolIntent("adjust_ventilator", args)


_LV_VENT_WORDS = r"\b(lv vent|la vent|pa vent|surgical vent|apical vent|left (ventricular|atrial|heart) vent|vent line|vent flow|vent clamp|rspv)\b"


def _lv_vent(clause: str, frame: TelemetryFrame | None) -> Intent | None:
    """Surgical LV vent on VA-ECMO: place, titrate the clamp, flush, revise."""
    e = frame.ecmo if frame else None
    has_vent = e is not None and e.surgical_vent is not None
    named = re.search(_LV_VENT_WORDS, clause)
    if not named and not (has_vent and re.search(r"\bthe vent\b", clause) and re.search(r"\b(flush|revis|clamp|open|turn|reduce|increase|%)", clause)):
        return None
    if re.search(r"\b(place|insert|put in|add|need|get)\b", clause) and not has_vent:
        site = None
        if re.search(r"\b(rspv|pulmonary vein)\b", clause):
            site = "rspv_lv"
        elif re.search(r"\b(apex|apical|lv vent|left ventricular)\b", clause):
            site = "lv_apex"
        elif re.search(r"\b(la vent|left atri|atrial)\b", clause):
            site = "la"
        elif re.search(r"\b(pa vent|pulmonary artery)\b", clause):
            site = "pa"
        if site is None:
            return Clarify(AI_PERFUSIONIST, "Where do you want the vent: LV apex, RSPV to the LV, left atrium or PA?")
        return ToolIntent("manage_lv_vent", {"insert_site": site})
    if re.search(r"\bflush", clause):
        return ToolIntent("manage_lv_vent", {"action": "flush"})
    if re.search(r"\b(revis|redo|re-?do|replace)", clause):
        return ToolIntent("manage_lv_vent", {"action": "revise"})
    m = re.search(r"(\d+(?:\.\d+)?)\s*(%|percent)", clause)
    if m:
        return ToolIntent("manage_lv_vent", {"open_pct": float(m.group(1))})
    if re.search(r"\b(fully open|open (it )?(up )?fully|wide open|all the way open)\b", clause):
        return ToolIntent("manage_lv_vent", {"open_pct": 100.0})
    if re.search(r"\bunclamp\b", clause):
        return ToolIntent("manage_lv_vent", {"open_pct": 50.0})
    if re.search(r"\bclamp\b", clause) and not re.search(r"\bpartial", clause):
        return ToolIntent("manage_lv_vent", {"open_pct": 0.0})
    v = e.surgical_vent if has_vent else None
    now = "" if v is None else f" The vent clamp is {v.open_pct}% open, vent flow {v.flow_lpm:.1f} L/min."
    return Clarify(AI_PERFUSIONIST, "How far open do you want the vent clamp, in percent?" + now)


_SITE_WORDS = (
    (r"\baxillary\b", "r_axillary"),
    (r"\b(ascending )?aort(a|ic)\b|\bcentral\b", "aorta"),
    (r"\bright femoral arter", "r_fem_art"),
    (r"\bleft femoral arter", "l_fem_art"),
    (r"\bleft femoral vein\b|\bleft fem(oral)? ?vein\b", "l_fem_vein"),
    (r"\bright femoral vein\b", "r_fem_vein"),
    (r"\b(jugular|ij|rij)\b", "rij"),
    (r"\bright atri(um|al)\b", "ra"),
)


def _cannula_change(clause: str) -> Intent | None:
    """Cannula exchange / upsizing, a second drainage cannula, dual-lumen conversion, placing or removing a DPC."""
    m = re.search(r"\b(\d{1,2})\s*(fr\b|french\b)?", clause)
    size = float(m.group(1)) if m and 6 <= float(m.group(1)) <= 32 else None
    site = next((key for pat, key in _SITE_WORDS if re.search(pat, clause)), None)
    if re.search(r"\bdual[- ]?lumen\b", clause) and re.search(r"\b(convert|change|switch|exchange|swap|upsize|downsize|place|put)\b", clause):
        return ToolIntent("change_cannula", {"action": "exchange", "cannula": "dual_lumen", "size_fr": size})
    if re.search(r"\b(second|another|additional|extra)\b.*\b(drainage|venous|inflow)\b.*\bcannula", clause):
        if re.search(r"\b(remove|pull|take out|clamp out)\b", clause):
            return ToolIntent("change_cannula", {"action": "remove", "cannula": "second_drainage"})
        if re.search(r"\b(add|place|put in|insert|need)\b", clause):
            return ToolIntent("change_cannula", {"action": "add", "cannula": "second_drainage", "site": site if site in ("rij", "r_fem_vein", "l_fem_vein") else None, "size_fr": size})
    if re.search(r"\b(dpc|distal perfusion|reperfusion) (cannula|catheter)?", clause) and re.search(r"\b(place|put in|insert|add|remove|pull)\b", clause):
        action = "remove" if re.search(r"\b(remove|pull)\b", clause) else "add"
        return ToolIntent("change_cannula", {"action": action, "cannula": "dpc"})
    if re.search(r"\bcancel\b.*\bcannula|\bstop the cannula", clause):
        return ToolIntent("change_cannula", {"action": "cancel"})
    if re.search(r"\b(upsize|downsize|exchange|swap|replace|change( out)?|move|recannulate|re-cannulate)\b", clause) and re.search(r"\bcannula|\breturn\b|\bdrainage\b", clause):
        if re.search(r"\b(return|arterial|reinfusion)\b", clause) or site in ("r_axillary", "aorta", "r_fem_art", "l_fem_art"):
            which = "return"
        elif re.search(r"\b(drainage|venous|inflow)\b", clause):
            which = "drainage"
        else:
            return Clarify(AI_PERFUSIONIST, "Which cannula, the drainage or the return, and to what size and site?")
        if size is None and site is None:
            return Clarify(AI_PERFUSIONIST, f"What size and site for the new {which} cannula?")
        return ToolIntent("change_cannula", {"action": "exchange", "cannula": which, "site": site, "size_fr": size})
    return None


def _cannula(clause: str) -> Intent | None:
    """Cannula inspection, 2 cm moves, DPC flush, oxygenator exchange, de-air."""
    if re.search(r"\b(exchange|change out|swap|replace)\b.*\b(oxygenator|membrane|oxy)\b", clause):
        return ToolIntent("ecmo_circuit_procedure", {"action": "exchange_oxygenator"})
    if re.search(r"\bde-?air\b", clause):
        return ToolIntent("ecmo_circuit_procedure", {"action": "deair_circuit"})
    if re.search(r"\bflush\b.*\b(dpc|distal perfusion|reperfusion)\b|\b(dpc|distal perfusion)\b.*\bflush\b", clause):
        return ToolIntent("adjust_cannula_position", {"cannula": "dpc", "action": "flush_dpc"})
    changed = _cannula_change(clause)
    if changed is not None:
        return changed
    if re.search(r"\b(cannula|cannulae|cannulas)\b", clause):
        move = None
        if re.search(r"\b(pull|withdraw|back)\b", clause):
            move = "pullback_2cm"
        elif re.search(r"\b(advance|push|forward|deeper)\b", clause):
            move = "advance_2cm"
        if move is not None:
            if re.search(r"\b(venous|drainage|inflow|draining|femoral vein)\b", clause):
                return ToolIntent("adjust_cannula_position", {"cannula": "venous", "action": move})
            if re.search(r"\b(return|arterial|reinfusion|jugular)\b", clause):
                return ToolIntent("adjust_cannula_position", {"cannula": "return", "action": move})
            return Clarify(AI_PERFUSIONIST, "Which cannula, the venous drainage or the return?")
        return ToolIntent("inspect_ecmo_circuit", {})
    if re.search(r"\b(inspect|look at) the circuit\b|\bwhere (are|is) the (tips?|cannula)", clause):
        return ToolIntent("inspect_ecmo_circuit", {})
    return None


def _litres_or_ml(v: float) -> float:
    return v * 1000.0 if v <= 10 else v


def _after_word(clause: str, pattern: str) -> float | None:
    m = re.search(pattern, clause)
    return None if m is None else _num(clause[m.end():])


CRRT_WORDS = r"\b(crrt|cvvh\w*|scuf|dialysis|dialyze|dialyse|renal replacement|hemofiltration|haemofiltration|the filter|filter set|net uf|ultrafiltration|uf)\b"


def _dose_drug(clause: str, frame: TelemetryFrame | None) -> Intent | None:
    """Methylene blue and hydroxocobalamin: a dose over minutes (methylene blue can also run as a drip)."""
    drug = next((d for d, pat in DOSE_DRUGS.items() if re.search(pat, clause)), None)
    if drug is None:
        return None
    if drug == "methylene_blue" and re.search(INFUSION_WORDS, clause):
        running = (frame.infusions if frame else {}).get("methylene_blue", 0.0)
        if re.search(STOP, clause) and _num(clause) is None:
            return ToolIntent("titrate_infusion", {"drug_name": "methylene_blue", "rate": 0.0})
        rate, _how = _target(clause, running)
        if rate is None:
            return Clarify(AI_NURSE, "Methylene blue drip at how many mg per kg per hour?")
        return ToolIntent("titrate_infusion", {"drug_name": "methylene_blue", "rate": round(max(0.0, rate), 3)})
    args: dict[str, Any] = {"drug": drug}
    dose = _num(clause)
    if dose is not None:
        args["dose"] = dose
    return ToolIntent("administer_drug_dose", args)


def _crrt(clause: str, frame: TelemetryFrame | None) -> Intent | None:
    """CRRT machine (bedside RN), loop diuretics and urine output / fluid balance questions."""
    if re.search(r"\b(12[- ]?leads?|twelve[- ]leads?|(an? |the )?(ekg|ecg)s?|electrocardiograms?)\b", clause) and not re.search(r"\b(monitor|leads? off|telemetry)\b", clause):
        return ToolIntent("request_diagnostic_update", {"type": "ecg"})
    if re.search(r"\b(cxr|chest (x ?-?ray|xray|film|radiograph)|portable (film|x ?-?ray|xray)|x ?-?ray|xray)\b", clause):
        return ToolIntent("request_diagnostic_update", {"type": "cxr"})
    m = re.search(r"\b(furosemide|lasix|bumetanide|bumex)\b", clause)
    if m:
        drug = "bumetanide" if m.group(1) in ("bumetanide", "bumex") else "furosemide"
        if drug == "furosemide" and re.search(INFUSION_WORDS, clause):
            running = (frame.infusions if frame else {}).get("furosemide", 0.0)
            if re.search(STOP, clause) and _num(clause) is None:
                return ToolIntent("titrate_infusion", {"drug_name": "furosemide", "rate": 0.0})
            rate, _how = _target(clause[m.end():] if _num(clause[m.end():]) is not None else clause, running)
            if rate is None:
                return Clarify(AI_NURSE, "Furosemide drip at how many milligrams an hour?")
            return ToolIntent("titrate_infusion", {"drug_name": "furosemide", "rate": round(max(0.0, rate), 3)})
        dose = _num(clause[m.end():]) or _num(clause[:m.start()])
        if dose is None:
            return Clarify(AI_NURSE, f"How much {drug}, in milligrams?")
        return ToolIntent("administer_diuretic", {"drug": drug, "dose_mg": dose})
    if re.search(r"\b(urine|urine output|uop|u/o|ins and outs|i ?& ?o|fluid balance|how much has he made|making urine|foley|urimeter)\b", clause):
        return ToolIntent("request_diagnostic_update", {"type": "renal_check"})
    c = frame.crrt if frame else None
    crrt_named = re.search(CRRT_WORDS, clause) or (c is not None and re.search(r"\b(pull|take off|net negative|blood flow|dialysate|replacement)\b", clause)
                                                    and not re.search(r"\b(ecmo|rpm|sweep|impella|vad|balloon)\b", clause))
    if not crrt_named:
        return None
    args: dict[str, Any] = {}
    if c is None:
        if not re.search(r"\b(start|begin|initiate|put|need|go on|set up|hook|connect|run)\b", clause):
            return Clarify(AI_NURSE, "CRRT is not running; do you want me to start it?")
        args["start"] = True
        if re.search(r"\b(ecmo|circuit|in ?line|inline|off the circuit)\b", clause):
            args["access"] = "ecmo"
        elif re.search(r"\b(catheter|line|quinton|trialysis|shiley|vascath)\b", clause):
            args["access"] = "catheter"
    else:
        actions = [
            (r"\b(stop|end|come off|disconnect|discontinue)\b.*\b(without|don'?t) return", "stop_no_return"),
            (r"\b(stop|end|come off|disconnect|discontinue|take (him|her|them) off)\b", "stop_return_blood"),
            (r"\b(change|replace|new)\b.*\b(filter|set|circuit)\b", "change_filter"),
            (r"\b(clear|remove)\b.*\bair\b", "clear_air"),
            (r"\b(reverse|swap|flip)\b.*\blines?\b", "reverse_lines"),
            (r"\b(reposition|adjust|pull back|advance)\b.*\b(catheter|line)\b", "reposition_catheter"),
            (r"\b(pause|hold)\b", "pause"),
            (r"\b(resume|restart|continue)\b", "resume"),
        ]
        for pat, act in actions:
            if re.search(pat, clause):
                args["action"] = act
                break
    if re.search(r"\b(cvvhdf)\b", clause):
        args["modality"] = "CVVHDF"
    elif re.search(r"\b(cvvhd)\b", clause):
        args["modality"] = "CVVHD"
    elif re.search(r"\b(cvvh)\b", clause):
        args["modality"] = "CVVH"
    elif re.search(r"\bscuf\b", clause):
        args["modality"] = "SCUF"
    if re.search(r"\bcitrate\b", clause):
        args["anticoagulation"] = "regional_citrate"
    elif re.search(r"\b(no|without) (anticoag\w*|heparin)\b", clause):
        args["anticoagulation"] = "none"
    elif re.search(r"\bheparin\b", clause):
        args["anticoagulation"] = "systemic_heparin"
    if re.search(r"\bpre-?(dilution|filter)\b", clause):
        args["replacement_site"] = "pre"
    elif re.search(r"\bpost-?(dilution|filter)\b", clause):
        args["replacement_site"] = "post"
    v = _after_word(clause, r"\b(blood flow|qb|blood pump)\b")
    if v is not None:
        args["blood_flow_ml_min"] = v
    v = _after_word(clause, r"\b(dialysate|qd)\b")
    if v is not None:
        args["dialysate_ml_h"] = _litres_or_ml(v)
    v = _after_word(clause, r"\b(replacement|qr|pre-?filter fluid|post-?filter fluid)\b")
    if v is not None:
        args["replacement_ml_h"] = _litres_or_ml(v)
    v = _after_word(clause, r"\b(net uf|net ultrafiltration|ultrafiltration|uf|net negative|pull|take off|remove)\b")
    if v is not None:
        args["net_uf_ml_h"] = _litres_or_ml(v) if v <= 1 else v
    elif re.search(r"\b(even|net zero|zero balance|no fluid removal)\b", clause):
        args["net_uf_ml_h"] = 0.0
    if not args:
        if c is not None and re.search(r"\b(check|read|numbers|status|how|pressures?)\b", clause):
            return ToolIntent("request_diagnostic_update", {"type": "renal_check"})
        if c is not None:
            return Clarify(AI_NURSE, f"CRRT {c.modality}: blood flow {c.blood_flow_set_ml_min}, dialysate {c.dialysate_ml_h}, replacement {c.replacement_ml_h}, net UF {c.net_uf_ml_h} mL/h; what change?")
    return ToolIntent("adjust_crrt", args)


PACER_WORDS = r"\b(pacer|pacemaker|pacing|pace|wires?|aai|vvi|ddd|aoo|voo|doo|asynchron\w*|async|capture|threshold|sensitivity|sensing|av delay|milliamps?|\d+\s*ma)\b"


def _pacer(clause: str, frame: TelemetryFrame | None) -> Intent | None:
    """Temporary pacemaker (bedside RN): connect, program, threshold / sensing tests."""
    if not re.search(PACER_WORDS, clause) or re.search(r"\b(impella|ecmo|sweep|vad|balloon|ventilator|vent rate|resp)\b", clause):
        return None
    pm = frame.pacemaker if frame else None
    chamber = "A" if re.search(r"\b(atri\w*|a wire|a-wire|a output|a sensitivity)\b", clause) else "V"
    if re.search(r"\bthreshold\b", clause) and re.search(r"\b(check|test|do|run|what|find)\b", clause):
        return ToolIntent("pacemaker_check", {"test": "threshold_test", "chamber": chamber})
    if re.search(r"\bsensing (test|threshold)\b|\b(check|test) (the )?sensing\b", clause):
        return ToolIntent("pacemaker_check", {"test": "sensing_test", "chamber": chamber})
    args: dict[str, Any] = {}
    if re.search(r"\b(transvenous|tvp|floating wire|float a wire)\b", clause):
        if pm is None:
            args["connect"] = "transvenous"
        elif pm.lead_type == "transvenous" and re.search(r"\b(reposition|advance|re-?float)\b", clause):
            args["action"] = "reposition_lead"
        elif pm.lead_type == "epicardial":
            return Clarify(AI_NURSE, "The box is on the epicardial wires. To pace transvenously we disconnect it and float a wire: do you want that?")
    elif pm is None and re.search(r"\b(connect|hook|start|begin|turn on|put)\b", clause):
        args["connect"] = "epicardial"
    elif pm is None:
        return Clarify(AI_NURSE, "No pacing box is connected yet; connect it to the epicardial wires, or set up a transvenous wire?")
    if re.search(r"\bemergency\b", clause):
        args["action"] = "emergency_pacing"
    elif re.search(r"\b(reconnect|check the (cables|connections)|tighten)\b", clause):
        args["action"] = "reconnect_cables"
    elif re.search(r"\b(battery|batteries)\b", clause):
        args["action"] = "change_battery"
    m = re.search(r"\b(aai|vvi|ddd|aoo|voo|doo)\b", clause)
    if m:
        args["mode"] = m.group(1).upper()
    elif re.search(r"\b(asynchron\w*|async)\b", clause) and pm is not None:
        args["mode"] = "DOO" if pm.atrial_wires else "VOO"
    if re.search(r"\b(pause|hold|standby|turn off)\b", clause) and "connect" not in args:
        args["pacing_on"] = False
    elif re.search(r"\b(resume|turn (it )?back on)\b", clause):
        args["pacing_on"] = True
    v = _after_word(clause, r"\brate\b") or _after_word(clause, r"\b(pace|pacing|aai|vvi|ddd|aoo|voo|doo) at\b")
    if v is not None:
        args["rate"] = v
    v = _after_word(clause, r"\bav delay\b")
    if v is not None:
        args["av_delay_ms"] = v
    out_m = re.search(rf"\boutputs?\b[^\d]*{NUM}|{NUM}\s*(?:ma|milliamps?)\b", clause)
    if out_m and not re.search(r"\bsensitiv", clause):
        val = float(out_m.group(1) or out_m.group(2))
        if re.search(r"\bboth\b", clause):
            args["a_output_ma"] = args["v_output_ma"] = val
        else:
            args["a_output_ma" if chamber == "A" else "v_output_ma"] = val
    elif re.search(r"\b(max(imum)?|full) output\b", clause):
        args["v_output_ma"] = 25.0 if chamber == "V" else None
        if chamber == "A":
            args["a_output_ma"] = 20.0
        args = {k: v for k, v in args.items() if v is not None}
    v = _after_word(clause, r"\bsensitivity\b")
    if v is not None:
        args["a_sensitivity_mv" if chamber == "A" else "v_sensitivity_mv"] = v
    if not args:
        if re.search(r"\b(check|read|settings|status|what|how)\b", clause) or pm is not None:
            return ToolIntent("pacemaker_check", {"test": "status"})
    return ToolIntent("adjust_pacemaker", args)


def _diagnostic(clause: str) -> Intent | None:
    if re.search(r"\b(abg|blood gas|art(erial)? gas|gas|vbg)\b", clause) and not re.search(r"\bsweep\b", clause):
        site = "femoral" if re.search(r"\bfem(oral)?\b|lower body|groin", clause) else "right_radial"
        return ToolIntent("request_diagnostic_update", {"type": "abg", "site": site})
    if re.search(r"\b(tee|tte|echo|valve opening|av opening|aortic valve|look at the (heart|lv))\b", clause):
        return ToolIntent("request_diagnostic_update", {"type": "tee_status"})
    if re.search(r"\b(circuit check|check the circuit|pre and post|pre-?post|circuit pressures|delta-?p)\b", clause):
        return ToolIntent("request_diagnostic_update", {"type": "circuit_check"})
    return None


_BY_ROLE = {"ai_perfusionist": AI_PERFUSIONIST, "ai_nurse": AI_NURSE, "ai_rt": AI_RT}


def interpret(text: str, frame: TelemetryFrame | None, names: dict[str, str] | None = None) -> Interpretation:
    """``names`` maps a teammate's first name (lower case) to their AI role, so "Maria, norepi to 0.1" is addressed."""
    t = normalise(text)
    out = Interpretation()
    for first, role in (names or {}).items():
        nm = re.match(rf"^(?:hey\s+)?{re.escape(first)}\b[\s,:]*", t)
        if nm and role in _BY_ROLE:
            out.addressed = _BY_ROLE[role]
            t = t[nm.end():]
            break
    m = ADDRESS.match(t) if out.addressed is None else None
    if m:
        g = m.group(1)
        out.addressed = AI_PERFUSIONIST if g.startswith(("perf", "pump")) else AI_RT if g.startswith(("rt", "resp", "therapist")) else AI_NURSE
        t = t[m.end():]
    out.remainder = t
    if CONFIRM.match(t):
        out.intents.append(Confirm())
        return out
    if CANCEL.match(t):
        out.intents.append(Cancel())
        return out
    for clause in split_clauses(t):
        intent = (
            _pacer(clause, frame)
            or _dose_drug(clause, frame)
            or _crrt(clause, frame)
            or _la_fa(clause, frame)
            or _oxy_rvad(clause, frame)
            or _lv_vent(clause, frame)
            or _cannula(clause)
            or _airway(clause, frame)
            or _vent(clause, frame, out.addressed)
            or _labs(clause)
            or _transfuse(clause)
            or _diagnostic(clause)
            or _iabp(clause, frame)
            or _tamponade(clause)
            or _tvad(clause, frame)
            or _lvad(clause, frame)
            or _impella(clause, frame)
            or _ecmo(clause, frame, out.addressed)
            or _infusion(clause, frame)
            or _fluid(clause, frame)
        )
        if intent is not None:
            out.intents.append(intent)
    if not out.intents:
        who = out.addressed or AI_NURSE
        out.unparsed = True
        out.remainder = t
        out.intents.append(Clarify(who, "Sorry, didn't catch that. What do you need, and how much?"))
    return out
