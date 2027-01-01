"""Small talk and bedside questions for the offline AI care team.

When a clinician says something that is not an order ("hi team", "how's she doing?", "what's the
wedge?", "thanks", "what do you think?"), the teammate answers like a colleague at the bedside instead
of asking for a drug and a number. Answers stay inside the training rules:

* only what that teammate can see: the monitor, their console, the vent, the lines and the patient;
  no echo or imaging findings;
* describe, don't lead: numbers, trends, alarms and what is running, never a diagnosis or a suggestion;
* no redundancy: things that are off or absent are not listed, units are said once.

To sound like people rather than a readout, each teammate has a speaking style drawn from the case's
cast (some chatty, some clipped), uses the patient's pronoun, the short drug names nurses use
("norepi", "vaso"), says how a number has moved over the last few minutes, and varies its wording.
Wording varies with ``turn`` (the room's timeline length), so replays of a room stay deterministic.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

from app.models.telemetry import TelemetryFrame
from app.models.timeline import AI_NURSE, AI_PERFUSIONIST, AI_RT, Actor

from .cast import CareTeamCast
from .describe import DRUG_LABEL, fmt_rate
from .recall import diff, remember, since


@dataclass(frozen=True)
class ChatReply:
    actor: Actor
    text: str


@dataclass
class Ctx:
    """What a teammate knows when answering: the monitor, the room and who is talking."""

    frame: TelemetryFrame | None
    cast: CareTeamCast | None = None
    addressed: Actor | None = None
    turn: int = 0
    sex: str = "M"  # the virtual patient's, for "she" / "he"
    trends: list[dict[str, Any]] = field(default_factory=list)  # 1 Hz samples from the session logger
    clinician: str | None = None  # who is talking, e.g. "Dr Patel"
    memory: dict[str, dict[str, Any]] | None = None  # this teammate's last reports (recall.py)
    greeted: bool = False  # the reply already opens with a greeting: no second lead-in
    asks_change: bool = False  # "how's he doing now?", "any change?"

    @property
    def p(self) -> str:
        return "She" if self.sex == "F" else "He"

    def name(self, role: str, fallback: str) -> str:
        m = self.cast.get(role) if self.cast is not None else None
        return m.first_name if m is not None else fallback

    def style(self, actor: Actor) -> int:
        """0 warm and chatty, 1 brisk and clipped, 2 easy-going: fixed per character in a case."""
        key = (self.cast.scenario_id if self.cast is not None else "") + actor.role
        return hashlib.sha256(key.encode()).digest()[0] % 3


def _pick(options: tuple[str, ...], turn: int) -> str:
    return options[turn % len(options)]


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


OPENERS: dict[int, tuple[str, ...]] = {
    0: ("Sure.", "", "Okay.", "", "Okay, so"),
    1: ("", "", "Yep.", ""),
    2: ("Yeah,", "", "So,", "", "Alright,"),
}


def opener(ctx: Ctx, actor: Actor, body: str) -> str:
    """Prefix a natural lead-in ("Sure.", "Yeah, ...") now and then, in that character's style."""
    lead = "" if ctx.greeted else _pick(OPENERS[ctx.style(actor)], ctx.turn)
    if not lead:
        return body
    if lead.endswith((",", "so")):
        return f"{lead} {body[:1].lower()}{body[1:]}" if not body[:2].isupper() else f"{lead} {body}"
    return f"{lead} {body}"


# ------------------------------------------------------------------ what each teammate can see
SHORT_DRUG = {
    "norepinephrine": "norepi", "epinephrine": "epi", "vasopressin": "vaso", "dobutamine": "dobutamine",
    "milrinone": "milrinone", "esmolol": "esmolol", "nicardipine": "nicardipine", "inhaled_nitric_oxide": "nitric", "bivalirudin": "bival",
    "dopamine": "dopamine", "furosemide": "a furosemide drip", "methylene_blue": "methylene blue",
}


def drips(frame: TelemetryFrame) -> str:
    """'norepinephrine 0.1 mcg/kg/min and vasopressin 0.04 units/min', or '' when nothing is running."""
    on = [f"{DRUG_LABEL.get(k, k).lower()} {fmt_rate(k, v)}" for k, v in sorted(frame.infusions.items()) if v > 0 and k != "heparin"]
    return on[0] if len(on) == 1 else (", ".join(on[:-1]) + " and " + on[-1]) if on else ""


def drips_spoken(frame: TelemetryFrame) -> str:
    """'norepi at 0.1 mcg/kg/min and vaso at 0.04 units/min', as a nurse would say it."""
    on = [f"{SHORT_DRUG.get(k, k)} at {fmt_rate(k, v)}" for k, v in sorted(frame.infusions.items()) if v > 0 and k != "heparin"]
    return on[0] if len(on) == 1 else (", ".join(on[:-1]) + " and " + on[-1]) if on else ""


def _drip_line(frame: TelemetryFrame, turn: int) -> str:
    d = drips_spoken(frame)
    if not d:
        return ""
    many = " and " in d
    return _pick((f"{_cap(d)}{' running' if many else ''}.", f"We've got {d} going.", f"On {d}."), turn)


def trend_line(ctx: Ctx, window_s: float = 150.0) -> str:
    """How MAP, heart rate and sats have moved over the last few minutes, only when it's a real change."""
    tr = ctx.trends
    if len(tr) < 30:
        return ""
    now = tr[-1]
    then = next((s for s in tr if s["t_s"] >= now["t_s"] - window_s), tr[0])
    mins = max(1, round((now["t_s"] - then["t_s"]) / 60))
    span = "the last minute" if mins == 1 else f"the last {('two', 'three')[min(mins, 3) - 2]} minutes" if mins <= 3 else "the last few minutes"
    bits = []
    for key, label, thresh in (("map", "MAP", 6), ("hr", "Heart rate", 15), ("spo2", "Sats", 4), ("cvp", "CVP", 4)):
        a, b = then.get(key), now.get(key)
        if a is None or b is None or abs(b - a) < thresh:
            continue
        verb = _pick(("drifted down", "come down") if b < a else ("come up", "crept up"), ctx.turn)
        bits.append((label, verb, a))
    if not bits:
        if ctx.asks_change and now["t_s"] - then["t_s"] >= 45:
            return _pick(("About the same as a couple of minutes ago.", "Not much change over the last couple of minutes."), ctx.turn)
        return ""
    label, verb, a = bits[0]
    first = f"{label}'s {verb} from {a} over {span}"
    if len(bits) > 1:
        l2, v2, a2 = bits[1]
        return f"{first}, and {l2.lower() if l2 != 'MAP' else l2}'s {v2} from {a2}."
    return first + "."


def bedside_numbers(frame: TelemetryFrame, ctx: Ctx | None = None) -> str:
    ctx = ctx or Ctx(frame)
    v = frame.vitals
    if v is None:
        return "Monitor's still settling."
    cur = {"map": v.mean_arterial_pressure, "hr": v.heart_rate, "spo2": v.spo2, "cvp": v.cvp, "drips": drips_spoken(frame)}
    prev = ctx.memory.get("bedside") if ctx.memory else None
    d = diff(prev, cur, (("map", "MAP", 3), ("hr", "Heart rate", 8), ("spo2", "Sats", 2), ("cvp", "CVP", 2)), frame.sim_time_s)
    remember(ctx.memory, "bedside", cur, frame.sim_time_s)
    if d is not None:
        changes, when = d
        drip_now = _drip_line(frame, ctx.turn // 3) if prev and prev.get("drips") != cur["drips"] else ""
        if not changes:
            line = _pick((f"About the same as {when}. MAP {v.mean_arterial_pressure}, heart rate {v.heart_rate}.",
                          f"Not much change since {when}, MAP's {v.mean_arterial_pressure}.",
                          f"Pretty much where {ctx.p.lower()} was, MAP {v.mean_arterial_pressure}, heart rate {v.heart_rate}."), ctx.turn)
        else:
            rest = "" if len(changes) >= 3 else _pick((" Everything else is about the same.", " Rest is unchanged.", ""), ctx.turn)
            line = f"{_cap(changes[0])}{(', and ' + changes[1][:1].lower() + changes[1][1:]) if len(changes) > 1 else ''} {since(when)}.{rest}"
            if len(changes) > 2:
                line += " " + _cap("; ".join(changes[2:])) + "."
        return " ".join(p for p in (line, drip_now) if p)
    split = abs(v.spo2 - v.spo2_lower_body) >= 5
    if v.systolic_bp - v.diastolic_bp <= 5:  # no pulse pressure: a nurse says the line is flat, not "41 over 41"
        core = _pick((f"MAP {v.mean_arterial_pressure}, and the art line's pretty much flat. Heart rate {v.heart_rate}.",
                      f"Art line's flat, MAP {v.mean_arterial_pressure}. Heart rate {v.heart_rate}."), ctx.turn)
        sats_ = f"Sats {v.spo2} on the right hand, {v.spo2_lower_body} on the foot" if split else f"Sats {v.spo2}"
        parts = [core, f"{sats_}, CVP {v.cvp}.", trend_line(ctx), _drip_line(frame, ctx.turn // 3)]
        return " ".join(p for p in parts if p)
    sats = f"sats {v.spo2} on the right hand, {v.spo2_lower_body} on the foot" if split else f"sats {v.spo2}"
    core = _pick((
        f"{ctx.p}'s {v.systolic_bp} over {v.diastolic_bp}, MAP {v.mean_arterial_pressure}, heart rate {v.heart_rate}. {_cap(sats)}, CVP {v.cvp}.",
        f"Pressure's {v.systolic_bp} over {v.diastolic_bp}, MAP {v.mean_arterial_pressure}. Heart rate {v.heart_rate}, {sats}, CVP {v.cvp}.",
        f"Heart rate {v.heart_rate}, {v.systolic_bp} over {v.diastolic_bp} with a MAP {v.mean_arterial_pressure}. {_cap(sats)}, CVP {v.cvp}.",
    ), ctx.turn)
    parts = [core, trend_line(ctx), _drip_line(frame, ctx.turn // 3)]
    return " ".join(p for p in parts if p)


def alarm_names(frame: TelemetryFrame, skip_vitals: bool = False) -> list[str]:
    return list(dict.fromkeys(
        a.message.split(":")[0].rstrip(".") for a in frame.alarms if not a.code.startswith("patient.av_closed")
        and not (skip_vitals and a.code.startswith("patient.") and re.match(r"(MAP|SpO2|HR|Heart rate|CVP)\b", a.message))))


def _spoken_alarm(name: str) -> str:
    """'PCWP 36 mmHg' -> 'PCWP 36', 'Low drainage pressure / line chatter' -> 'low drainage pressure with line chatter'."""
    name = re.sub(r"\s*(mmHg|cmH2O)\b", "", name).replace(" / ", " with ").replace(" 0 mL/h", " zero").replace(" mL/h", " an hour")
    return name if name[1:2].isupper() or name[1:2].isdigit() else name[:1].lower() + name[1:]


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def alarms_line(frame: TelemetryFrame, skip_vitals: bool = False, turn: int = 0) -> str:
    """Active alarms, said the way a nurse would. With skip_vitals, leave out the monitor numbers just read out."""
    names = [_spoken_alarm(n) for n in alarm_names(frame, skip_vitals)]
    if not names:
        return "" if skip_vitals else _pick(("Nothing's alarming right now.", "Quiet at the moment.", "No alarms going."), turn)
    if len(names) == 1:
        return _pick((f"The {names[0]} alarm's going.", f"We've got a {names[0]} alarm.", f"{_cap(names[0])} is alarming."), turn)
    lead = "Alarms for" if skip_vitals else _pick(("We're alarming for", "Monitor's going off for", "Alarms for"), turn)
    return f"{lead} {_and(names)}."


def perfusion_numbers(frame: TelemetryFrame, turn: int = 0) -> str | None:
    e = frame.ecmo
    if e is not None:
        text = _pick((
            f"Pump's at {e.rpm:.0f} RPM giving {e.flow_lpm:.1f} litres. Venous pressure {e.p_ven:.0f}, sweep's {e.sweep_lpm:g}",
            f"{e.rpm:.0f} RPM for {e.flow_lpm:.1f} litres, venous pressure {e.p_ven:.0f}, sweep {e.sweep_lpm:g}",
            f"We're running {e.rpm:.0f} RPM, flows {e.flow_lpm:.1f}. Venous pressure's {e.p_ven:.0f} and sweep's at {e.sweep_lpm:g}",
        ), turn)
        if e.clamped:
            text = "Circuit's clamped. " + text
        if e.circuit is not None and e.circuit.nodes.chatter:
            text += ", and the lines are chattering"
        return text + "."
    for name, vad in (("RVAD", frame.rvad), ("LVAD", frame.temp_lvad)):
        if vad is not None:
            return f"{name}'s at {vad.speed_rpm:.0f} RPM for {vad.flow_lpm:.1f} litres" + (", and the lines are chattering." if vad.chatter else ".")
    return None


def rt_numbers(frame: TelemetryFrame, turn: int = 0) -> str | None:
    v = frame.ventilator
    if v is None:
        return None
    if not v.intubated:
        sats = frame.vitals.spo2 if frame.vitals else None
        return f"Not intubated. {round(v.fio2 * 100)}% oxygen" + (f", sats {sats}." if sats is not None else ".")
    n = lambda x: "n/a" if x is None else f"{x:.0f}"  # noqa: E731
    return _pick((
        f"Peaks around {n(v.peak_pressure)}, plateau {n(v.plateau_pressure)}, and I'm getting {n(v.exhaled_tidal_volume_ml)} back. "
        f"That's on {round(v.fio2 * 100)}% and a PEEP of {v.peep:g}.",
        f"Vent's on FiO2 {round(v.fio2 * 100)}, PEEP {v.peep:g}. Peak {n(v.peak_pressure)}, plateau {n(v.plateau_pressure)}, "
        f"exhaled volumes about {n(v.exhaled_tidal_volume_ml)}.",
    ), turn)


def looks(frame: TelemetryFrame, ctx: Ctx | None = None) -> str:
    """What the nurse sees and feels at the bedside, from the circulation (no numbers invented)."""
    ctx = ctx or Ctx(frame)
    v = frame.vitals
    if v is None:
        return "Still getting settled in here."
    poor = v.mean_arterial_pressure < 60 or v.cardiac_index < 2.0
    p = ctx.p
    skin = _pick((f"{p}'s cool to the touch, knees are mottled, and cap refill's slow.",
                  "Hands and feet are cold, there's mottling on the knees, cap refill's sluggish."), ctx.turn) if poor else \
        _pick((f"{p}'s warm and pink, cap refill's brisk.", "Feels warm, good cap refill, skin looks okay."), ctx.turn)
    vent = frame.ventilator
    mind = _pick(("Sedated, settled on the vent.", "Comfortable on the vent, sedated.", "Sedated, not fighting the vent."), ctx.turn) \
        if vent is not None and vent.intubated else _pick(("Awake, a bit anxious.", f"Awake and talking, {'she' if ctx.sex == 'F' else 'he'} seems anxious."), ctx.turn)
    return f"{skin} {mind}"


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


def specific(frame: TelemetryFrame, key: str, turn: int = 0) -> str | None:
    v = frame.vitals
    if v is None:
        return None
    if key == "map":
        return _pick((f"MAP's {v.mean_arterial_pressure}.", f"{v.mean_arterial_pressure} right now.", f"Sitting at a MAP of {v.mean_arterial_pressure}."), turn)
    if key == "bp":
        if v.systolic_bp - v.diastolic_bp <= 5:
            return f"Line's flat, MAP {v.mean_arterial_pressure}."
        return _pick((f"{v.systolic_bp} over {v.diastolic_bp}, MAP {v.mean_arterial_pressure}.",
                      f"Last one's {v.systolic_bp} over {v.diastolic_bp}, mean {v.mean_arterial_pressure}."), turn)
    if key == "hr":
        rhythm = {"sinus": "sinus", "afib_rvr": "irregular", "vtach": "wide and fast", "complete_heart_block": "slow", "junctional": "narrow, no P waves"}[v.rhythm]
        return f"{v.heart_rate}, {rhythm}" + (", paced." if v.paced else ".")
    if key == "spo2":
        if abs(v.spo2 - v.spo2_lower_body) >= 3:
            return f"{v.spo2} on the right hand, {v.spo2_lower_body} on the foot."
        return _pick((f"{v.spo2} on the right hand.", f"Sats are {v.spo2}."), turn)
    if key == "cvp":
        return _pick((f"CVP's {v.cvp}.", f"{v.cvp}."), turn)
    if key == "pcwp":
        return _pick((f"Wedge is {v.pcwp}.", f"Last wedge was {v.pcwp}."), turn)
    if key == "pa":
        return f"PA's {v.pa_systolic} over {v.pa_diastolic}, mean {v.pa_mean}."
    if key == "svo2":
        return f"Mixed venous is {v.svo2}."
    if key == "urine":
        r = frame.renal
        return _pick((f"{r.urine_ml_h} an hour.", f"About {r.urine_ml_h} mL over the last hour."), turn) if r is not None else "Haven't got a urine number yet."
    if key == "drips":
        d = drips_spoken(frame)
        return _pick((f"{_cap(d)}.", f"Just {d}." if " and " not in d else f"{_cap(d)}."), turn) if d else "Nothing's running yet."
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

THANKS_REPLIES = {0: ("Of course.", "Anytime.", "Sure thing.", "Happy to."), 1: ("Yep.", "Sure.", "Got it."), 2: ("You got it.", "No problem.", "Anytime.")}
HOW_ARE_YOU_REPLIES = ("Doing alright, thanks for asking. Busy one today.", "Good, thanks. Coffee's kicking in.",
                       "Not bad. Glad you're here.", "Hanging in there. You?")
OPINION_LEADS = ("That's your call, but here's what I'm seeing.", "I'll tell you what I've got in front of me.",
                 "Just going by what I see.", "Here's where we are.")


def respond(text: str, frame: TelemetryFrame | None, cast: CareTeamCast | None, addressed: Actor | None, turn: int,
            *, sex: str = "M", trends: list[dict[str, Any]] | None = None, clinician: str | None = None,
            memory: dict[str, dict[str, Any]] | None = None) -> list[ChatReply] | None:
    """A conversational answer, or None when the text is not chat (then it is an unclear order).

    memory: the team's last reports (kept by the agent), so asking again gets what changed."""
    ctx = Ctx(frame, cast, addressed, turn, sex, trends or [], clinician, memory)
    return _respond(text, ctx)


def _respond(text: str, ctx: Ctx) -> list[ChatReply] | None:
    t = text.strip().lower().rstrip(".! ")
    ctx.asks_change = bool(re.search(r"\b(now|since|any change|changed|better|worse|improv|respond)", t))
    frame, addressed, turn = ctx.frame, ctx.addressed, ctx.turn
    who = addressed or AI_NURSE
    rn, perf, rt = ctx.name("ai_nurse", "the RN"), ctx.name("ai_perfusionist", "perfusion"), ctx.name("ai_rt", "the RT")

    if not t:
        return None
    if ACK.match(t):
        return []  # nothing to add: silence is the natural answer to "okay"
    if THANKS.search(t) and len(t) < 40:
        return [ChatReply(who, _pick(THANKS_REPLIES[ctx.style(who)], turn))]
    if WHO.search(t):
        if addressed is not None:
            name = {"ai_nurse": rn, "ai_perfusionist": perf, "ai_rt": rt}[addressed.role]
            title = {"ai_nurse": "I'm your nurse today", "ai_perfusionist": "I've got the pump", "ai_rt": "I'm on the vent"}[addressed.role]
            return [ChatReply(who, f"It's {name}, {title}.")]
        tail = f"and {rt}'s got the vent." if frame is None or frame.ventilator is not None else f"and {rt}'s around for the airway."
        return [ChatReply(AI_NURSE, f"I'm {rn}, I've got the bedside. {perf}'s running the pump, {tail}")]
    if GREETING.match(t) and frame is not None and (STATUS.search(t) or re.search(r"\?$", t) or "how" in t):
        rest = GREETING.sub("", t, count=1).lstrip(" ,!.-")
        rest = re.sub(r"^(team|everyone|everybody|guys|all|folks|y'?all)\b[ ,!.-]*", "", rest)
        ctx.greeted = True
        inner = _respond(rest, ctx) if rest else None
        hi = "Hey." if addressed is not None else _pick(("Hi.", "Hey.", "Hi there."), turn)
        if inner:
            return [ChatReply(inner[0].actor, f"{hi} {inner[0].text}"), *inner[1:]]
    if GREETING.match(t) and len(t) < 40:
        doc = f", {ctx.clinician}" if ctx.clinician and ctx.clinician.startswith("Dr") else ""
        if addressed is not None:
            return [ChatReply(who, _pick((f"Hey{doc}.", "Hi there.", "Hey, I'm right here."), turn))]
        return [ChatReply(AI_NURSE, _pick((f"Hi{doc}. We're all here and ready.", "Hey, good to have you. We're set up.",
                                           "Hi. Everyone's here, ready when you are."), turn))]
    if HOW_ARE_YOU.search(t) and not STATUS.search(t):
        return [ChatReply(who, _pick(HOW_ARE_YOU_REPLIES, turn + ctx.style(who)))]
    if frame is None:
        return [ChatReply(who, "Monitor's still coming up, give me a second.")] if QUESTION.search(t) or STATUS.search(t) else None

    # Questions about the patient: each teammate answers from what they can see.
    if OPINION.search(t):
        if who is AI_PERFUSIONIST and perfusion_numbers(frame, turn):
            return [ChatReply(who, "From the pump side, all I can give you is numbers. " + perfusion_numbers(frame, turn))]  # type: ignore[operator]
        if who is AI_RT and rt_numbers(frame, turn):
            return [ChatReply(who, "From the vent side: " + rt_numbers(frame, turn))]  # type: ignore[operator]
        extra = alarms_line(frame, skip_vitals=True)
        return [ChatReply(AI_NURSE, _pick(OPINION_LEADS, turn) + " " + bedside_numbers(frame, ctx) + (" " + extra if extra else ""))]
    if who is AI_NURSE and re.search(r"\b(look|looking|exam|skin|mottl|cap refill|perfus)", t) and not re.search(r"\bnumbers\b", t):
        return [ChatReply(AI_NURSE, looks(frame, ctx))]
    if ALARMS.search(t):
        return [ChatReply(who, alarms_line(frame, turn=turn))]
    if STATUS.search(t):
        if who is AI_PERFUSIONIST and perfusion_numbers(frame, turn):
            return [ChatReply(who, opener(ctx, who, perfusion_numbers(frame, turn)))]  # type: ignore[arg-type]
        if who is AI_RT and rt_numbers(frame, turn):
            return [ChatReply(who, opener(ctx, who, rt_numbers(frame, turn)))]  # type: ignore[arg-type]
        return [ChatReply(AI_NURSE, opener(ctx, AI_NURSE, bedside_numbers(frame, ctx)))]
    if LOOKS.search(t) and who is AI_NURSE:
        return [ChatReply(AI_NURSE, looks(frame, ctx))]
    if QUESTION.search(t):
        for pattern, key in SPECIFIC:
            if re.search(pattern, t):
                ans = specific(frame, key, turn)
                if ans:
                    return [ChatReply(AI_NURSE if who is not AI_RT or key != "spo2" else AI_RT, ans)]
        if who is AI_PERFUSIONIST and perfusion_numbers(frame, turn):
            return [ChatReply(who, perfusion_numbers(frame, turn))]  # type: ignore[arg-type]
        if who is AI_RT and rt_numbers(frame, turn):
            return [ChatReply(who, rt_numbers(frame, turn))]  # type: ignore[arg-type]
        return [ChatReply(who, _pick(("Sorry, I'm not sure I follow. What do you need?", "Sorry, say that another way?"), turn))]
    return None
