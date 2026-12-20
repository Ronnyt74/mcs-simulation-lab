"""Small talk and bedside questions for the offline AI care team.

When a clinician says something that is not an order ("hi team", "how's she doing?", "what's the
wedge?", "thanks", "what do you think?"), the teammate answers like a colleague at the bedside instead
of asking for a drug and a number. Answers stay inside the training rules:

* only what that teammate can see: the monitor, their console, the vent, the lines and the patient;
  no echo or imaging findings;
* describe, don't lead: numbers, alarms and what is running, never a diagnosis or a suggestion;
* no redundancy: things that are off or absent are not listed, units are said once.

Wording varies with ``turn`` (the room's timeline length), so replays of a room stay deterministic.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.models.telemetry import TelemetryFrame
from app.models.timeline import AI_NURSE, AI_PERFUSIONIST, AI_RT, Actor

from .cast import CareTeamCast
from .describe import DRUG_LABEL, fmt_rate


@dataclass(frozen=True)
class ChatReply:
    actor: Actor
    text: str


def _pick(options: tuple[str, ...], turn: int) -> str:
    return options[turn % len(options)]


def _first(cast: CareTeamCast | None, role: str, fallback: str) -> str:
    m = cast.get(role) if cast is not None else None
    return m.first_name if m is not None else fallback


# ------------------------------------------------------------------ what each teammate can see
def drips(frame: TelemetryFrame) -> str:
    """'norepinephrine 0.1 mcg/kg/min and vasopressin 0.04 units/min', or '' when nothing is running."""
    on = [f"{DRUG_LABEL.get(k, k).lower()} {fmt_rate(k, v)}" for k, v in sorted(frame.infusions.items()) if v > 0 and k != "heparin"]
    return on[0] if len(on) == 1 else (", ".join(on[:-1]) + " and " + on[-1]) if on else ""


def bedside_numbers(frame: TelemetryFrame) -> str:
    v = frame.vitals
    if v is None:
        return "Monitor's still settling."
    text = f"Heart rate {v.heart_rate}, pressure {v.systolic_bp} over {v.diastolic_bp}, MAP {v.mean_arterial_pressure}, sats {v.spo2}"
    if abs(v.spo2 - v.spo2_lower_body) >= 5:
        text += f" on the right hand, {v.spo2_lower_body} on the foot"
    text += f", CVP {v.cvp}."
    d = drips(frame)
    if d:
        text += f" On {d}."
    return text


def alarms_line(frame: TelemetryFrame, skip_vitals: bool = False) -> str:
    """Active alarm names. With skip_vitals, leave out the monitor numbers just read out (MAP, sats...)."""
    names = [a.message.split(":")[0].rstrip(".") for a in frame.alarms if not a.code.startswith("patient.av_closed")
             and not (skip_vitals and a.code.startswith("patient.") and re.match(r"(MAP|SpO2|HR|Heart rate|CVP)\b", a.message))]
    if not names:
        return "" if skip_vitals else "No alarms right now."
    return "Alarming: " + "; ".join(dict.fromkeys(names)) + "."


def perfusion_numbers(frame: TelemetryFrame) -> str | None:
    e = frame.ecmo
    if e is not None:
        text = f"{e.rpm:.0f} RPM giving {e.flow_lpm:.1f} litres, venous pressure {e.p_ven:.0f}, sweep {e.sweep_lpm:g}"
        if e.clamped:
            text = "Circuit's clamped. " + text
        if e.circuit is not None and e.circuit.nodes.chatter:
            text += ", and the lines are chattering"
        return text + "."
    for name, vad in (("RVAD", frame.rvad), ("LVAD", frame.temp_lvad)):
        if vad is not None:
            return f"{name} at {vad.speed_rpm:.0f} RPM, {vad.flow_lpm:.1f} litres" + (", lines chattering." if vad.chatter else ".")
    return None


def rt_numbers(frame: TelemetryFrame) -> str | None:
    v = frame.ventilator
    if v is None:
        return None
    if not v.intubated:
        return f"Not intubated, on {round(v.fio2 * 100)}% oxygen, sats {frame.vitals.spo2 if frame.vitals else 'n/a'}."
    n = lambda x: "n/a" if x is None else f"{x:.0f}"  # noqa: E731
    return (f"Peaks around {n(v.peak_pressure)}, plateau {n(v.plateau_pressure)}, getting {n(v.exhaled_tidal_volume_ml)} back "
            f"on FiO2 {round(v.fio2 * 100)} and PEEP {v.peep:g}.")


def looks(frame: TelemetryFrame) -> str:
    """What the nurse sees and feels at the bedside, from the circulation (no numbers invented)."""
    v = frame.vitals
    if v is None:
        return "Still getting settled in here."
    poor = v.mean_arterial_pressure < 60 or v.cardiac_index < 2.0
    skin = "Cool, mottled knees, cap refill's slow" if poor else "Warm hands and feet, cap refill brisk"
    vent = frame.ventilator
    mind = "sedated on the vent" if vent is not None and vent.intubated else "awake, a bit anxious"
    return f"{skin}. {mind[0].upper()}{mind[1:]}."


SPECIFIC: tuple[tuple[str, str], ...] = (
    (r"\b(map|mean)\b", "map"),
    (r"\b(bp|blood pressure|pressure)\b", "bp"),
    (r"\b(heart rate|hr|pulse|rate|rhythm)\b", "hr"),
    (r"\b(sats?|spo2|saturation|oxygen(ation)?)\b", "spo2"),
    (r"\b(cvp|central venous)\b", "cvp"),
    (r"\b(wedge|pcwp)\b", "pcwp"),
    (r"\b(pa pressures?|pa numbers|pulmonary artery|pa)\b", "pa"),
    (r"\b(mixed venous|svo2)\b", "svo2"),
    (r"\b(urine|uop|making urine|output)\b", "urine"),
    (r"\b(drips?|pressors?|infusions?|running|on)\b", "drips"),
)


def specific(frame: TelemetryFrame, key: str) -> str | None:
    v = frame.vitals
    if v is None:
        return None
    if key == "map":
        return f"MAP {v.mean_arterial_pressure}."
    if key == "bp":
        return f"{v.systolic_bp} over {v.diastolic_bp}, MAP {v.mean_arterial_pressure}."
    if key == "hr":
        rhythm = {"sinus": "sinus", "afib_rvr": "irregular", "vtach": "wide and fast", "complete_heart_block": "slow", "junctional": "narrow, no P waves"}[v.rhythm]
        return f"{v.heart_rate}, {rhythm}" + (", paced." if v.paced else ".")
    if key == "spo2":
        return f"{v.spo2} on the right hand" + (f", {v.spo2_lower_body} on the foot." if abs(v.spo2 - v.spo2_lower_body) >= 3 else ".")
    if key == "cvp":
        return f"CVP {v.cvp}."
    if key == "pcwp":
        return f"Wedge {v.pcwp}."
    if key == "pa":
        return f"PA {v.pa_systolic} over {v.pa_diastolic}, mean {v.pa_mean}."
    if key == "svo2":
        return f"Mixed venous {v.svo2}."
    if key == "urine":
        r = frame.renal
        return f"{r.urine_ml_h} an hour." if r is not None else "No urine reading yet."
    if key == "drips":
        d = drips(frame)
        return f"{d[0].upper()}{d[1:]}." if d else "Nothing's running yet."
    return None


# ------------------------------------------------------------------ conversation
GREETING = re.compile(r"^(hi|hello|hey|morning|good (morning|afternoon|evening)|evening|what'?s up|yo)\b")
HOW_ARE_YOU = re.compile(r"\bhow are (you|you guys|y'?all|we)( doing)?\b|\bhow'?s it going\b|\byou (ok|okay|good)\b")
THANKS = re.compile(r"\b(thanks?|thank you|cheers|appreciate it|nice work|good job|great job)\b")
ACK = re.compile(r"^(ok(ay)?|got it|copy( that)?|roger|sounds good|understood|perfect|great|cool|alright)\W*$")
WHO = re.compile(r"\b(who'?s (here|on|in the room)|who (am i|are we) working with|introduce|team members|names?)\b")
STATUS = re.compile(r"\b(how'?s (s?he|the patient|he|she|it|everything|things)( doing| looking)?|how (is|does) (s?he|the patient) (doing|look)|"
                    r"update|status|where are we|what'?s going on|catch me up|fill me in|numbers|vitals|give me a (rundown|summary))\b")
LOOKS = re.compile(r"\b(look(s|ing)?|exam|skin|perfus(ed|ion)|mottl|cap refill|feel|warm|cold|cool|mental status|awake|responsive)\b")
OPINION = re.compile(r"\b(what do you think|thoughts|any ideas|what('?s| is) wrong|what should (we|i) do|what would you do|your (take|opinion)|diagnosis)\b")
ALARMS = re.compile(r"\b(alarms?|alarming|beeping)\b")
QUESTION = re.compile(r"\?$|^(what|what'?s|how|is|are|any|do|does|can you tell)\b")


def respond(text: str, frame: TelemetryFrame | None, cast: CareTeamCast | None, addressed: Actor | None, turn: int) -> list[ChatReply] | None:
    """A conversational answer, or None when the text is not chat (then it is an unclear order)."""
    t = text.strip().lower().rstrip(".! ")
    who = addressed or AI_NURSE
    rn, perf, rt = _first(cast, "ai_nurse", "the RN"), _first(cast, "ai_perfusionist", "perfusion"), _first(cast, "ai_rt", "the RT")

    if not t:
        return None
    if ACK.match(t):
        return []  # nothing to add: silence is the natural answer to "okay"
    if THANKS.search(t) and len(t) < 40:
        return [ChatReply(who, _pick(("Sure thing.", "You got it.", "Anytime.", "No problem."), turn))]
    if WHO.search(t):
        team = f"{rn} on the bedside, {perf} on the pump" + (f", {rt} on the vent." if frame is None or frame.ventilator is not None else f", {rt} for airway.")
        if addressed is not None:
            name = {"ai_nurse": rn, "ai_perfusionist": perf, "ai_rt": rt}[addressed.role]
            title = {"ai_nurse": "your nurse", "ai_perfusionist": "perfusion", "ai_rt": "respiratory"}[addressed.role]
            return [ChatReply(who, f"{name}, {title}.")]
        return [ChatReply(AI_NURSE, team[0].upper() + team[1:])]
    if GREETING.match(t) and frame is not None and (STATUS.search(t) or re.search(r"\?$", t) or "how" in t):
        rest = GREETING.sub("", t, count=1).lstrip(" ,!.-")
        rest = re.sub(r"^(team|everyone|everybody|guys|all|folks|y'?all)\b[ ,!.-]*", "", rest)
        inner = respond(rest, frame, cast, addressed, turn) if rest else None
        hi = "Hey." if addressed is not None else _pick(("Hi.", "Hey.", "Hi there."), turn)
        if inner:
            return [ChatReply(inner[0].actor, f"{hi} {inner[0].text}"), *inner[1:]]
    if GREETING.match(t) and len(t) < 40:
        if addressed is not None:
            return [ChatReply(who, _pick(("Hey.", "Hi there.", "Hey, I'm here."), turn))]
        return [ChatReply(AI_NURSE, _pick(("Hi. We're all here and ready.", "Hey. Ready when you are.", "Hi, we're with you."), turn))]
    if HOW_ARE_YOU.search(t) and not STATUS.search(t):
        return [ChatReply(who, _pick(("Doing okay, thanks. Busy one today.", "Good, thanks. Hanging in there.", "Fine, thanks. You?"), turn))]
    if frame is None:
        return [ChatReply(who, "Monitor's still coming up, give me a second.")] if QUESTION.search(t) or STATUS.search(t) else None

    # Questions about the patient: each teammate answers from what they can see.
    if OPINION.search(t):
        if who is AI_PERFUSIONIST and perfusion_numbers(frame):
            return [ChatReply(who, "Here's what I've got on the pump: " + perfusion_numbers(frame))]  # type: ignore[operator]
        if who is AI_RT and rt_numbers(frame):
            return [ChatReply(who, "From the vent side: " + rt_numbers(frame))]  # type: ignore[operator]
        extra = alarms_line(frame, skip_vitals=True)
        return [ChatReply(AI_NURSE, "Here's what I'm seeing. " + bedside_numbers(frame) + (" " + extra if extra else ""))]
    if who is AI_NURSE and re.search(r"\b(look|looking|exam|skin|mottl|cap refill|perfus)", t) and not re.search(r"\bnumbers\b", t):
        return [ChatReply(AI_NURSE, looks(frame))]
    if ALARMS.search(t):
        return [ChatReply(who, alarms_line(frame))]
    if STATUS.search(t):
        if who is AI_PERFUSIONIST and perfusion_numbers(frame):
            return [ChatReply(who, perfusion_numbers(frame))]  # type: ignore[arg-type]
        if who is AI_RT and rt_numbers(frame):
            return [ChatReply(who, rt_numbers(frame))]  # type: ignore[arg-type]
        return [ChatReply(AI_NURSE, bedside_numbers(frame))]
    if LOOKS.search(t) and who is AI_NURSE:
        return [ChatReply(AI_NURSE, looks(frame))]
    if QUESTION.search(t):
        for pattern, key in SPECIFIC:
            if re.search(pattern, t):
                ans = specific(frame, key)
                if ans:
                    return [ChatReply(AI_NURSE if who is not AI_RT or key != "spo2" else AI_RT, ans)]
        if who is AI_PERFUSIONIST and perfusion_numbers(frame):
            return [ChatReply(who, perfusion_numbers(frame))]  # type: ignore[arg-type]
        if who is AI_RT and rt_numbers(frame):
            return [ChatReply(who, rt_numbers(frame))]  # type: ignore[arg-type]
        return [ChatReply(who, _pick(("Not sure I follow. What do you need?", "Sorry, say that another way?"), turn))]
    return None
