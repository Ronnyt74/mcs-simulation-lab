"""Optional Claude-powered conversation for the AI care team (typed chat and browser speech).

The offline teammates (``chat.py``) answer from templates. When a Claude API credential is set
(``ANTHROPIC_API_KEY`` in the root .env), conversation turns (greetings, questions, "what are you
seeing?", anything that is not a clear order) are answered by Claude instead, in character, with the
live bedside status, the case's cast and the last few minutes of the room's timeline as context.

Orders are still executed by the deterministic interpreter and tools (read-back, guardrails, physics):
this layer only talks. It cannot change anything, and its replies are screened for the training rules
(describe, don't lead; no echo findings); a reply that breaks them, an API error or a slow answer
falls back to the offline wording, so a drill never stalls.

Settings (environment): ``MCS_AI_TEAM_LLM`` = ``auto`` (default: Claude when a key is set), ``claude``
or ``off``; ``MCS_AI_TEAM_MODEL`` (default ``claude-opus-5-5``); ``MCS_AI_TEAM_TIMEOUT_S`` (default 12).
"""

from __future__ import annotations

import logging
import os
import re
from typing import Any

from app.models.telemetry import TelemetryFrame
from app.models.timeline import AI_NURSE, AI_PERFUSIONIST, AI_RT, Actor, TimelineEntry

from .cast import CareTeamCast, prompt_roster, split_speaker
from .chat import ChatReply, trend_line, Ctx
from .prompts import telemetry_summary

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-opus-5-5"
ACTOR_FOR = {"ai_nurse": AI_NURSE, "ai_perfusionist": AI_PERFUSIONIST, "ai_rt": AI_RT}

CHAT_PROMPT = """\
You voice the AI members of a cardiac ICU team in a SIMULATION used to train clinicians (attendings, fellows,
residents, APPs). All patients are virtual. The clinicians lead; you are their bedside colleagues.

WHO YOU ARE (names, genders and roles are listed under TODAY'S TEAM):
- "RN": the bedside ICU nurse. Sees the monitor, the infusion pumps, the microaxial pump / IABP / LVAD consoles, the
  lines, dressings, urine and the patient (skin, mottling, cap refill, mental status).
- "Perfusion": the perfusionist. Sees the ECMO circuit and temporary VAD consoles: RPM, flow, venous pressure,
  delta-P, sweep, FdO2, pre/post oxygenator sats, line chatter, clots, the cannulas.
- "RT": the respiratory therapist. Sees the ventilator: mode, settings, peaks, plateau, volumes, the airway, sats.

HOW YOU SOUND. Like real, experienced, friendly people at the bedside, not a script and not a readout:
- Short spoken lines: usually one or two sentences, never a list. Contractions, plain words, the shorthand
  nurses use ("norepi", "vaso", "she's 88 over 54", "flows are 3.2"). Give the two or three numbers that answer
  the question, not every number you have.
- React to what was said like a person would: a greeting gets a greeting, thanks gets a quick "of course",
  "how are you?" gets a short honest human answer (busy shift, coffee, glad you're here), and a joke can get a
  smile. Small talk stays brief and then you let the clinician lead.
- Use the clinician's name now and then, refer to the patient as "he" or "she", and say how things have moved
  when it matters ("MAP's come down from 70 over the last couple of minutes").
- Never repeat what you or a teammate just said (see the recent conversation), and don't list things that are
  off or absent ("no pressors running", "no alarms") unless directly asked.
- Each teammate has their own personality: keep it consistent with how they've spoken so far.

HARD RULES (this is a training drill):
1. DESCRIBE, DON'T LEAD. Report what you see, hear and measure: numbers, trends, alarms, waveforms, what is
   running. Never name a diagnosis, never suggest a treatment, a direction or a next step, never ask leading
   questions ("should we give volume?", "want me to turn it down?"). Asked "what do you think?", give what you
   observe and leave the thinking to them, kindly ("Your call, but here's what I've got...").
2. ONLY WHAT YOU CAN SEE. Never report echo or imaging findings (valve opening, chamber size, function, effusion,
   smoke): those come from the echo and X-ray reports, which are posted for the team; at most say the report's up.
   Lab values only if they appear in the recent conversation as resulted.
3. NEVER MAKE UP NUMBERS. Every number comes from the bedside status or the recent conversation.
4. YOU CANNOT CHANGE ANYTHING in this reply. If the clinician seems to be giving an order you were not able to
   act on, ask briefly and naturally for what's missing (which drug or device, what target) quoting the current
   value. Never say you did something, are doing it, or will do it.
5. Stay in the simulation. No real-world medical advice.

INTRODUCTIONS are added by the app ("This is Joanna, RN." before a teammate's first line), so never introduce
yourself or say your own name or role ("Hi, Nadia on the pump" is wrong).
At most three numbers per line: pick the ones that answer the question.

FORMAT: one line per speaker, starting with the speaker's tag "RN:", "Perfusion:" or "RT:" (the tag picks the
voice and is not read aloud). Usually ONE speaker answers: the one addressed by name or role, otherwise the one
whose area the question is about, otherwise the RN. Use a second speaker only if the question really covers both
areas. No stage directions, no quotation marks, no emoji. If nothing needs saying (e.g. "okay"), reply with
exactly: (silent)
"""

# Phrases that break "describe, don't lead" in a teammate's line.
LEADING = re.compile(
    r"\b(should we|shall we|do you want|want me to|would you like|i('d| would) (suggest|recommend|consider|start|give|go)|"
    r"(you|we) (might|may|could) (want|consider|try)|consider(ing)?|recommend|suggest|let'?s (give|start|try|increase|decrease|turn)|"
    r"(i'?ll|i will|i'?m going to|going to) (start|give|increase|decrease|turn|bump|wean|stop|hang|bolus|change|adjust))\b",
    re.I,
)
ECHO_ONLY = re.compile(r"\b(aortic valve|av (is )?(not )?open|valve (isn'?t|is not|not) opening|smoke|ejection fraction|\bef\b|"
                       r"effusion|dilated|chamber|wall motion|hypokinetic)\b", re.I)

_client: Any = None


def enabled() -> bool:
    mode = os.environ.get("MCS_AI_TEAM_LLM", "auto").lower()
    if mode == "off":
        return False
    if mode == "claude":
        return True
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def _get_client() -> Any:
    global _client
    if _client is None:
        import anthropic

        _client = anthropic.AsyncAnthropic(timeout=float(os.environ.get("MCS_AI_TEAM_TIMEOUT_S", "12")), max_retries=1)
    return _client


def _history(timeline: list[TimelineEntry], limit: int = 16) -> str:
    lines = []
    for e in timeline[-limit:]:
        if e.kind in ("action", "system") or not e.text:
            continue
        who = e.actor.name if e.actor.kind == "human" else e.actor.name.replace("AI ", "")
        lines.append(f"[{int(e.sim_time_s // 60):02d}:{int(e.sim_time_s % 60):02d}] {who}: {(e.intro + ' ') if e.intro else ''}{e.text}")
    return "\n".join(lines) or "(nothing yet)"


def build_user_message(text: str, speaker: Actor, frame: TelemetryFrame | None, cast: CareTeamCast | None,
                       timeline: list[TimelineEntry], sex: str, trends: list[dict[str, Any]], addressed: Actor | None,
                       ai_roles: list[str]) -> str:
    trend = trend_line(Ctx(frame, cast, turn=0, sex=sex, trends=trends)) if frame is not None else ""
    parts = [
        prompt_roster(cast) if cast is not None else "TODAY'S TEAM: RN, Perfusion, RT.",
        f"AI teammates in the room now: {', '.join(ai_roles) or 'none'} (only these may speak).",
        f"Virtual patient: {'female (she)' if sex == 'F' else 'male (he)'}.",
        telemetry_summary(frame),
        f"Recent change: {trend}" if trend else "",
        "RECENT CONVERSATION (oldest first):\n" + _history(timeline),
        f"{'Addressed to: ' + addressed.name.replace('AI ', '') if addressed is not None else 'Not addressed to anyone in particular.'}",
        f"{speaker.name} ({speaker.role}) just said: \"{text.strip()}\"",
    ]
    return "\n\n".join(p for p in parts if p)


_SELF_INTRO = re.compile(r"^(hi|hey|hello)?[,!. ]*(this is|it'?s|i'?m)?\s*\w+,? (here|on the (pump|vent|bedside)|from (perfusion|respiratory)|"
                         r"(the |your )?(rn|nurse|perfusionist|perfusion|rt|respiratory therapist))[.,!]\s*", re.I)


def _strip_self_intro(body: str, role: str) -> str:
    """Drop a self-introduction ("This is Nadia, perfusionist." / "Hi, Nadia on the pump."): the app adds one."""
    stripped = _SELF_INTRO.sub("", body, count=1)
    if stripped != body and re.match(r"^(hi|hey|hello)\b", body, re.I):
        stripped = body.split(",")[0].strip().capitalize() + ". " + stripped if stripped else ""
    return stripped.strip()


def parse_reply(raw: str, allowed: set[str], fallback_role: str) -> list[ChatReply] | None:
    """Tagged lines -> replies. None when the reply breaks a training rule (then the offline answer is used)."""
    raw = raw.strip()
    if not raw or raw.lower().startswith("(silent)"):
        return []
    out: list[ChatReply] = []
    for line in [ln.strip() for ln in raw.splitlines() if ln.strip()]:
        role, body = split_speaker(line)
        if role is None and out:
            out[-1] = ChatReply(out[-1].actor, f"{out[-1].text} {body}")
            continue
        role = role or fallback_role
        body = body.strip().strip('"').strip()
        if not body or role not in allowed:
            continue
        body = _strip_self_intro(body, role)
        if not body:
            continue
        if LEADING.search(body) or ECHO_ONLY.search(body):
            log.info("AI team reply dropped (training rule): %s", body)
            return None
        out.append(ChatReply(ACTOR_FOR[role], body))
    return out[:2]


async def converse(text: str, speaker: Actor, room: Any, addressed: Actor | None) -> list[ChatReply] | None:
    """Claude's in-character answer, or None (then the caller uses the offline wording)."""
    if not enabled():
        return None
    frame: TelemetryFrame | None = room.last_frame
    allowed = {r for r, a in ACTOR_FOR.items() if room.ai_covers(a)}
    if not allowed:
        return None
    sex = getattr(getattr(room.sim, "labs", None), "sex", "M")
    trends = getattr(getattr(room, "events", None), "trends", [])
    user = build_user_message(text, speaker, frame, getattr(room, "cast", None), list(room.timeline), sex, trends,
                              addressed, sorted(allowed))
    try:
        resp = await _get_client().beta.messages.create(
            model=os.environ.get("MCS_AI_TEAM_MODEL", DEFAULT_MODEL),
            max_tokens=1024,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low"},  # short, conversational turns: keep latency down
            cache_control={"type": "ephemeral"},
            system=CHAT_PROMPT,
            messages=[{"role": "user", "content": user}],
        )
    except Exception as exc:  # noqa: BLE001 - any API problem: fall back to the offline teammate
        log.warning("AI team chat via Claude failed, using offline wording: %s", exc)
        return None
    if resp.stop_reason == "refusal":
        return None
    raw = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    fallback = addressed.role if addressed is not None and addressed.role in allowed else ("ai_nurse" if "ai_nurse" in allowed else sorted(allowed)[0])
    return parse_reply(raw, allowed, fallback)
