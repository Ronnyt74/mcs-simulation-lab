"""Automated clinical debrief and competency scoring.

Pipeline for a finished session log (``SimRunner.end_session``):

1. ``compute_metrics``: deterministic time-to-action latencies and closed-loop
   communication compliance (``app/engine/event_logger.py``).
2. Scenario rubric (``rubrics.py``): Pass / Partial / Missed for gold-standard
   actions with ``T+MM:SS`` evidence, grounded in ELSO / ISHLT / AHA-ACC.
3. Counterfactual: the highest-leverage late or missed intervention is re-run
   through the physiology engine (same scenario, same command log, the gold
   action moved to 30 s after onset) and the two trajectories are compared.
4. ``deterministic_report`` builds a complete ``DebriefReport`` from 1-3.
5. When ``ANTHROPIC_API_KEY`` (Claude) or ``GEMINI_API_KEY`` (Gemini) is set, an
   LLM writes the narrative (summary, role feedback, coaching) as a structured
   ``DebriefReport``. Facts stay deterministic: the checklist, evidence, latencies
   and the simulated counterfactual numbers are copied from steps 1-3, and the
   LLM's domain scores may differ from the deterministic ones by at most 5 points.
   Any LLM failure falls back to the deterministic report.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any

from pydantic import TypeAdapter, ValidationError

from app.engine.event_logger import BREACH_LABEL, compute_metrics, fmt_duration, fmt_t
from app.models.commands import Command
from app.models.debrief import (
    DOMAINS,
    Counterfactual,
    CriticalAction,
    DebriefNarrative,
    DebriefReport,
    DomainScore,
    LatencyBadge,
    RoleFeedback,
    TeamCommsReport,
)
from app.models.timeline import Actor

from .decision_nodes import KIND_LABEL, decision_path
from .orders import DRUGS
from .shock_framework import shock_framework
from .team_debrief import team_comms_report
from .rubrics import (GOLD, NO_WORK_NOTE, REFERENCES, SCENARIO_GOLD, _engaged, circuit_rubric, hemodynamic_rubric, oxygen_rubric,
                      renal_rubric, rubric_for)

log = logging.getLogger(__name__)

TICK_HZ = 30
CF_DELAY_S = 30.0
CF_WINDOW_S = 300.0
LLM_SCORE_TOLERANCE = 5.0
# The debrief page waits on one HTTP request: the physiology replay plus this writing step must fit inside the
# frontend proxy's patience, and the writing step has to give up first so a slow model falls back to the
# rule-based report rather than showing an error. Measured: about 38 s of writing, plus 20-25 s of replay.
LLM_TIMEOUT_S = 75.0
STATUS_VALUE = {"pass": 1.0, "partial": 0.5, "missed": 0.0}
LATENCY_TARGETS = {"time_to_first_diagnostic": 120.0, "time_to_lv_venting": 180.0, "time_to_suction_correction": 120.0,
                   "time_to_iabp_timing_correction": 180.0, "time_to_helium_response": 60.0}
DEVICE_LATENCIES = ("time_to_iabp_timing_correction", "time_to_helium_response")
ROLE_OF = {"attending": "physician", "fellow": "physician", "resident": "physician", "perfusionist": "perfusionist", "app": "nursing", "nurse": "nursing",
           "ai_perfusionist": "perfusionist", "ai_nurse": "nursing", "ai_rt": "nursing"}
ROLE_TITLE = {"physician": "Physicians (attending / fellow / resident)", "perfusionist": "Perfusionist", "nursing": "ICU nurses / APPs"}

_command_adapter: TypeAdapter[Command] = TypeAdapter(Command)  # type: ignore[arg-type]

# ------------------------------------------------------------------ closed-loop classification
_TARGET = re.compile(
    r"\b(" + "|".join(p for p in DRUGS.values()) + r"|rpm|revs|speed|sweep|fdo2|fio2|blender|peep|p-?level|p\d|impella|bolus|ml|cc|"
    r"liters?|albumin|prbc|blood|crystalloid|saline|lr|flow|ratio|inflat\w*|deflat\w*|clamp\w*)\b",
    re.I,
)
_DIAG = re.compile(r"\b(abg|blood gas|gas|echo|tee|tte|circuit check|check the circuit|pre and post)\b", re.I)
_NUMBER = re.compile(r"\d|\b(zero|one|two|three|four|five|six|seven|eight|nine|ten|point)\b", re.I)


def classify_order(text: str) -> list[str]:
    """'tool' when the order is explicit (target + value, or a named diagnostic), else 'clarify'."""
    t = text.lower()
    if _DIAG.search(t):
        return ["tool"]
    if re.search(r"\b(clamp|unclamp|reposition|flush|stop|off)\b", t) and _TARGET.search(t):
        return ["tool"]
    return ["tool"] if (_TARGET.search(t) and _NUMBER.search(t)) else ["clarify"]


# ------------------------------------------------------------------ counterfactual replay
def _mean(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 1) if xs else None


def simulate_counterfactual(session: dict, metrics: dict) -> Counterfactual | None:
    """Re-run the drill with the gold-standard action 30 s after onset and compare trajectories."""
    from app.engine.sim_runner import SimRunner  # local import: sim_runner imports the AI package

    key = SCENARIO_GOLD.get(session["scenario_id"])
    if key is None and any(b["key"] == "map_low" for b in session["breaches"]):
        key = "hypotension"
    if key is None:
        return None
    breach_keys, metric_key, build, metric, higher_better = GOLD[key]
    episodes = [b for b in session["breaches"] if b["key"] in breach_keys]
    if not episodes:
        return None
    onset = min(b["onset_s"] for b in episodes)
    primary = next(k for k in breach_keys if any(b["key"] == k for b in episodes))
    latency = metrics[metric_key]["seconds"] if metric_key else None
    took = latency is not None or (metric_key is None and all(b["resolved_s"] is not None for b in episodes))
    if latency is not None and latency <= CF_DELAY_S + 15:
        return Counterfactual(
            inflection_t=fmt_t(onset),
            observed=f"{BREACH_LABEL[episodes[0]['key']]} at {fmt_t(onset)} was corrected after {fmt_duration(latency)}.",
            alternative="No earlier intervention was available: the team acted within the first minute.",
            expected_effect="The highest-leverage step was already taken on time; focus on the remaining checklist items.",
            simulated=False,
        )
    end_tick = session["end_tick"]
    t_int = int((onset + CF_DELAY_S) * TICK_HZ)
    if t_int >= end_tick:
        return None
    stop = min(end_tick, t_int + int(CF_WINDOW_S * TICK_HZ))
    runner = SimRunner(f"{session['room_id']}-whatif", session["scenario_id"])
    pending = list(session["command_log"])
    gold_cmds: list[dict] = []
    for tick in range(stop):
        while pending and pending[0]["tick"] == runner.tick_index:
            c = pending.pop(0)
            try:
                runner.apply(_command_adapter.validate_python(c["command"]), Actor(**c["actor"]) if c["actor"] else None)
            except (ValueError, ValidationError):
                pass
        if tick == t_int:
            f = runner.last_frame
            state = {"impella_p": f.impella.p_level if f.impella else None, "norepi": f.infusions.get("norepinephrine"),
                     "epi": f.infusions.get("epinephrine"), "hm3_speed": f.heartmate3.speed_set_rpm if f.heartmate3 else None}
            for cmd in build(state):
                try:
                    runner.apply(_command_adapter.validate_python(cmd))
                    gold_cmds.append(cmd)
                except (ValueError, ValidationError):
                    pass
        runner.tick()
    t0, t1 = t_int / TICK_HZ, stop / TICK_HZ
    obs = _mean([p[metric] for p in session["trends"] if t0 <= p["t_s"] <= t1])
    cf_log = runner.events.finalize(t1)
    cf = _mean([p[metric] for p in cf_log["trends"] if t0 <= p["t_s"] <= t1])
    obs_breach = sum(min(t1, b["resolved_s"] or t1) - max(t0, b["onset_s"]) for b in session["breaches"]
                     if b["key"] == primary and b["onset_s"] < t1 and (b["resolved_s"] or t1) > t0)
    cf_breach = sum(min(t1, b["resolved_s"] or t1) - max(t0, b["onset_s"]) for b in cf_log["breaches"]
                    if b["key"] == primary and b["onset_s"] < t1 and (b["resolved_s"] or t1) > t0)
    unit = {"pcwp": "mmHg", "map": "mmHg", "total_flow": "L/min", "spo2": "%"}[metric]
    label = {"pcwp": "mean PCWP", "map": "mean MAP", "total_flow": "mean total flow", "spo2": "mean right radial SpO2"}[metric]
    from .describe import describe

    alt = "; ".join(describe(_command_adapter.validate_python(c)) for c in gold_cmds) or "the gold-standard intervention"
    observed = (
        f"{BREACH_LABEL[episodes[0]['key']]} began at {fmt_t(onset)}; "
        + (f"the corrective action came after {fmt_duration(latency)}." if latency is not None
           else "it was resolved without the gold-standard action." if took else "no corrective action was taken.")
    )
    return Counterfactual(
        inflection_t=fmt_t(onset),
        observed=observed,
        alternative=f"{alt} at {fmt_t(t0)} (30 s after onset).",
        expected_effect=(
            f"Engine replay over {fmt_t(t0)} to {fmt_t(t1)}: {label} {obs} → {cf} {unit}; "
            f"time with {BREACH_LABEL[primary]} {round(max(0.0, obs_breach))} s → {round(max(0.0, cf_breach))} s."
        ),
        simulated=True,
        metric=metric,
        observed_value=obs,
        counterfactual_value=cf,
    )


# ------------------------------------------------------------------ deterministic report
def _latency_badges(metrics: dict) -> list[LatencyBadge]:
    out = []
    for key in ("time_to_first_diagnostic", "time_to_lv_venting", "time_to_suction_correction"):
        m = metrics[key]
        out.append(LatencyBadge(key=key, label=m["label"], seconds=m["seconds"], applicable=m["applicable"],
                                display=fmt_duration(m["seconds"]) if m["applicable"] else "not triggered",
                                target_s=LATENCY_TARGETS[key]))
    for key in DEVICE_LATENCIES:  # device-specific badges only when the problem occurred
        m = metrics.get(key)
        if m and m["applicable"]:
            out.append(LatencyBadge(key=key, label=m["label"], seconds=m["seconds"], applicable=True,
                                    display=fmt_duration(m["seconds"]), target_s=LATENCY_TARGETS[key]))
    c = metrics["closed_loop_compliance"]
    out.append(LatencyBadge(key="closed_loop_compliance", label=c["label"], seconds=None, applicable=c["verbal_orders"] > 0,
                            display=f"{round(c['rate'] * 100)}% ({c['explicit_orders']}/{c['verbal_orders']})" if c["rate"] is not None else "no verbal orders"))
    return out


def _latency_factor(m: dict) -> float:
    if not m["applicable"]:
        return 1.0
    s = m["seconds"]
    if s is None:
        return 0.0  # a critical alarm with no diagnostic at all earns nothing
    return 1.0 if s <= 60 else 0.8 if s <= 120 else 0.5 if s <= 300 else 0.3


def _domain_scores(items: list[CriticalAction], domains_of: dict[str, str], metrics: dict,
                   weights: dict[str, float] | None = None, team: TeamCommsReport | None = None) -> list[DomainScore]:
    scores = []
    weights = weights or {}
    for d in DOMAINS:
        # Points are earned, never granted: items that did not apply ("n/a") are left out of the average,
        # and a domain with nothing in play scores 0 rather than a default.
        mine = [i for i in items if domains_of[i.id] == d and i.status != "n/a"]
        skipped = [i for i in items if domains_of[i.id] == d and i.status == "n/a"]
        total_w = sum(weights.get(i.id, 1.0) for i in mine)
        avg = sum(weights.get(i.id, 1.0) * STATUS_VALUE[i.status] for i in mine) / total_w if mine and total_w else None
        why = [f"{i.action}: {i.status}" for i in mine]
        if skipped:
            why.append(f"{len(skipped)} item(s) not scored (never applied)")
        if d == "Hemodynamic Recognition":
            applicable = metrics["time_to_first_diagnostic"]["applicable"]
            lf = _latency_factor(metrics["time_to_first_diagnostic"]) if applicable else None
            parts = [x for x in (avg, lf) if x is not None]
            value = 25 * (sum(parts) / len(parts)) if parts else 0.0
            why.append(f"alarm-to-diagnostic {fmt_duration(metrics['time_to_first_diagnostic']['seconds'])}"
                       if applicable else "no critical alarm needed a diagnostic")
        elif d == "Safety & Complications Avoidance":
            value = 25 * (avg if avg is not None else 0.0) - 3 * len(metrics["unresolved_breaches"])
            if metrics["unresolved_breaches"]:
                why.append("unresolved at end: " + ", ".join(BREACH_LABEL[k] for k in metrics["unresolved_breaches"]))
        elif d == "Crisis Resource Management & Closed-Loop Communication" and team is not None and team.score is not None:
            # Human-to-human closed loop: 30% of the domain when the team used directed orders / callouts.
            value = 25 * (0.7 * avg + 0.3 * team.score) if avg is not None else 25 * 0.3 * team.score
            why.append(f"team orders acknowledged {team.orders_acknowledged}/{team.orders_sent}"
                       + (f", callouts answered {team.callouts_answered}/{team.callouts}" if team.callouts else ""))
        else:
            value = 25 * (avg if avg is not None else 0.0)
        scores.append(DomainScore(domain=d, score=round(max(0.0, min(25.0, value)), 1), rationale="; ".join(why) or "no scored items"))
    return scores


def _actor_role(a: dict | None) -> str | None:
    return ROLE_OF.get((a or {}).get("role", ""))


def _role_feedback(session: dict, items: list[CriticalAction], metrics: dict) -> list[RoleFeedback]:
    out = []
    for role in ("physician", "perfusionist", "nursing"):
        mine = [i for i in items if i.owner == role]
        acts = [a for a in session["actions"] if _actor_role(a.get("actor")) == role]
        ai_acts = [a for a in acts if (a.get("actor") or {}).get("kind") == "ai"]
        strengths = [f"{i.action} ({i.evidence[-1]})" for i in mine if i.status == "pass" and i.evidence]
        improvements = [f"{i.action}: {i.status}. {i.evidence[-1] if i.evidence else ''}".strip() for i in mine if i.status != "pass"]
        if role == "physician":
            c = metrics["closed_loop_compliance"]
            if c["verbal_orders"] and c["rate"] < 0.8:
                improvements.append("State the drug or device, the parameter and the target in every order (e.g. \"norepinephrine to 0.1 mcg/kg/min\"): "
                                    + ", ".join(f"\"{t}\"" for t in c["non_explicit_examples"][:2]) + " needed clarification.")
            elif c["verbal_orders"]:
                strengths.append(f"Closed-loop orders were explicit {round(c['rate'] * 100)}% of the time.")
        if role == "nursing" and metrics["escalation_callouts"]:
            improvements.append(f"{metrics['escalation_callouts']} alarm(s) ran 20 s without a response until the AI escalated; call out and act on critical alarms at once.")
        if ai_acts and len(ai_acts) == len(acts):
            strengths.append(f"Role covered by the AI team member ({len(ai_acts)} actions on team orders).")
        met = sum(1 for i in mine if i.status == "pass")
        headline = f"{met}/{len(mine)} critical actions met" if mine else f"{len(acts)} actions recorded"
        out.append(RoleFeedback(role=role, headline=headline, strengths=strengths[:5] or ["No specific strengths recorded for this role."],
                                improvements=improvements[:5] or ["No gaps found for this role in this drill."]))
    return out


def deterministic_report(session: dict, metrics: dict | None = None, counterfactual: Counterfactual | None = None) -> DebriefReport:
    metrics = metrics or compute_metrics(session, classify_order)
    rubric = rubric_for(session["scenario_id"]) + oxygen_rubric(session) + hemodynamic_rubric(session) + renal_rubric(session) + circuit_rubric(session)
    items, domains_of, weights = [], {}, {}
    worked = _engaged(session)
    for r in rubric:
        status, evidence = r.evaluate(session, metrics)
        if not worked and status in ("pass", "partial"):
            # Nothing was done in this drill, so nothing can be credited: no item may stand above "missed".
            status, evidence = "missed", [*evidence, NO_WORK_NOTE]
        items.append(CriticalAction(id=r.id, action=r.action, status=status, evidence=evidence, guideline=r.guideline, owner=r.owner))  # type: ignore[arg-type]
        domains_of[r.id] = r.domain
        weights[r.id] = r.weight
    team = team_comms_report(session)
    domains = _domain_scores(items, domains_of, metrics, weights, team)
    overall = round(sum(d.score for d in domains), 1)
    scored = [i for i in items if i.status != "n/a"]
    passed = sum(1 for i in scored if i.status == "pass")
    worst = min(scored, key=lambda i: STATUS_VALUE[i.status]) if scored else None
    summary = (
        f"{session['scenario_title']}: {passed}/{len(scored)} critical actions met, overall {overall:.0f}/100 over {fmt_duration(session['duration_s'])}. "
        + ("Nothing was done in this drill, so no action could be scored." if not scored
           else f"Biggest gap: {worst.action.lower()} ({worst.status})." if worst is not None and worst.status != "pass"
           else "All gold-standard actions were completed.")
    )
    if team is not None and team.orders_sent:
        summary += (f" Teammates sent {team.orders_sent} directed order(s); {team.orders_acknowledged} acknowledged"
                    + (f" (median {team.median_ack_s:.0f} s)." if team.median_ack_s is not None else "."))
    return DebriefReport(
        session_id=session["session_id"], scenario_id=session["scenario_id"], scenario_title=session["scenario_title"],
        generated_by="deterministic", overall_score=overall, domains=domains, critical_actions=items,
        latencies=_latency_badges(metrics), team_summary=summary, role_feedback=_role_feedback(session, items, metrics),
        counterfactual=counterfactual, guideline_references=REFERENCES, team_comms=team, shock_framework=shock_framework(session),
        decision_path=decision_path(session),
    )


# ------------------------------------------------------------------ LLM analyser
SYSTEM_PROMPT = """You are an experienced cardiac ICU / ECMO simulation debriefer (attending intensivist and ECMO specialist).
You write the post-drill debrief for a multidisciplinary team (physicians, perfusionists, ICU nurses / APPs) after a SIMULATED,
virtual-patient crisis drill. Ground every judgement in ELSO, ISHLT and AHA/ACC cardiogenic shock principles.

Rules:
- Use ONLY facts in the session data. Cite times as T+MM:SS exactly as they appear. Never invent events, values or doses.
- critical_actions, latencies, the counterfactual numbers and the decision path are computed by the simulator and are
  not yours to write: you return only the domain scores with their rationales, the team summary, the role feedback and
  the wording of the counterfactual.
- Domain scores: start from the deterministic scores given; adjust by at most 5 points and say why in the rationale.

- team_summary: 3-4 sentences, specific, constructive (debriefing with good judgement).
- role_feedback: one card per role (physician, perfusionist, nursing), 2-4 strengths and 2-4 improvements each, tied to that role's
  actions or omissions; say so when the AI team member covered the role.
- counterfactual: explain the single highest-leverage inflection point in plain clinical language, keeping the simulated numbers.
"""


def _llm_payload(session: dict, metrics: dict, base: DebriefReport) -> str:
    slim = {k: session[k] for k in ("session_id", "scenario_id", "scenario_title", "duration_s", "breaches", "diagnostics", "scenario_events")}
    slim["actions"] = [{k: a[k] for k in ("t", "actor", "command_type", "delta", "response")} for a in session["actions"]]
    slim["communications"] = [{k: c[k] for k in ("t", "kind", "actor", "text")} for c in session["communications"]]
    slim["trends_every_10s"] = session["trends"][::10]
    slim["pv_loops"] = [{k: v for k, v in {**snap, "lv": {k2: v2 for k2, v2 in (snap.get("lv") or {}).items() if k2 != "points"},
                                           "rv": {k2: v2 for k2, v2 in (snap.get("rv") or {}).items() if k2 != "points"}}.items()}
                        for snap in session.get("pv_snapshots", [])]
    return json.dumps({"session": slim, "metrics": metrics, "deterministic_report": base.model_dump()}, default=str)


LlmFn = Callable[[str, str], Awaitable[DebriefNarrative]]


def llm_provider() -> tuple[str, str] | None:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "claude", os.environ.get("DEBRIEF_CLAUDE_MODEL", "claude-sonnet-5-5")
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        return "gemini", os.environ.get("DEBRIEF_GEMINI_MODEL", "gemini-2.5-pro")
    return None


async def _claude(system: str, user: str, model: str) -> DebriefNarrative:
    import anthropic

    # Shorter than the frontend proxy's timeout, so a slow model shows the rule-based report rather than an error.
    client = anthropic.AsyncAnthropic(timeout=LLM_TIMEOUT_S)
    resp = await client.messages.parse(
        model=model,
        max_tokens=16000,
        system=system,
        messages=[{"role": "user", "content": user}],
        output_format=DebriefNarrative,
    )
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        raise RuntimeError(f"no structured debrief (stop_reason={resp.stop_reason})")
    return resp.parsed_output


async def _gemini(system: str, user: str, model: str) -> DebriefNarrative:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
    resp = await client.aio.models.generate_content(
        model=model,
        contents=user,
        config=types.GenerateContentConfig(system_instruction=system, response_mime_type="application/json", response_schema=DebriefNarrative),
    )
    return DebriefNarrative.model_validate_json(resp.text)


def merge_llm(base: DebriefReport, llm: DebriefNarrative, model_label: str) -> DebriefReport:
    """Keep the simulator's facts; take the LLM's narrative and bounded score adjustments."""
    llm_scores = {d.domain: d for d in llm.domains}
    domains = []
    for d in base.domains:
        o = llm_scores.get(d.domain)
        if o is None:
            domains.append(d)
            continue
        score = max(d.score - LLM_SCORE_TOLERANCE, min(d.score + LLM_SCORE_TOLERANCE, o.score))
        domains.append(DomainScore(domain=d.domain, score=round(max(0.0, min(25.0, score)), 1), rationale=o.rationale or d.rationale))
    cf = base.counterfactual
    if cf is not None and llm.counterfactual is not None:
        cf = cf.model_copy(update={"observed": llm.counterfactual.observed or cf.observed,
                                   "alternative": llm.counterfactual.alternative or cf.alternative,
                                   "expected_effect": (llm.counterfactual.expected_effect or cf.expected_effect)
                                   + ("" if not cf.simulated else f" [engine replay: {cf.expected_effect}]")})
    roles = {r.role: r for r in llm.role_feedback}
    return base.model_copy(update={
        "generated_by": model_label,
        "domains": domains,
        "overall_score": round(sum(d.score for d in domains), 1),
        "team_summary": llm.team_summary or base.team_summary,
        "role_feedback": [roles.get(r.role, r) for r in base.role_feedback],
        "counterfactual": cf,
    })


async def generate_debrief(session: dict, llm: LlmFn | None = None, use_env_llm: bool = True) -> DebriefReport:
    metrics = compute_metrics(session, classify_order)
    cf = await asyncio.to_thread(simulate_counterfactual, session, metrics) if session.get("command_log") is not None else None
    base = deterministic_report(session, metrics, cf)
    label = "llm:custom"
    if llm is None and use_env_llm:
        provider = llm_provider()
        if provider is not None:
            kind, model = provider
            label = f"llm:{model}"

            async def llm(system: str, user: str) -> DebriefReport:  # noqa: F811
                return await (_claude(system, user, model) if kind == "claude" else _gemini(system, user, model))
    if llm is None:
        return base
    try:
        out = await asyncio.wait_for(llm(SYSTEM_PROMPT, _llm_payload(session, metrics, base)), LLM_TIMEOUT_S + 10.0)
        if not isinstance(out, DebriefNarrative):
            out = DebriefNarrative.model_validate(out)
        return merge_llm(base, out, label)
    except Exception as exc:  # noqa: BLE001 - the debrief must always be produced
        log.warning("LLM debrief failed (%s); using the deterministic report", exc)
        return base.model_copy(update={"generated_by": f"deterministic (LLM unavailable: {type(exc).__name__})"})


# ------------------------------------------------------------------ exports
def to_markdown(report: DebriefReport, session: dict) -> str:
    icon = {"pass": "✅ Pass", "partial": "🟡 Partial", "missed": "❌ Missed", "n/a": "➖ Not scored"}
    lines = [
        f"# Simulation debrief: {report.scenario_title}",
        "",
        f"Session `{report.session_id}` · duration {fmt_duration(session['duration_s'])} · generated by {report.generated_by} · virtual patient (zero PHI)",
        "",
        f"## Overall score: {report.overall_score:.0f} / 100",
        "",
        "| Domain | Score (/25) | Rationale |",
        "| --- | --- | --- |",
        *[f"| {d.domain} | {d.score:.1f} | {d.rationale} |" for d in report.domains],
        "",
        "## Response times",
        "",
        *[f"- **{b.label}:** {b.display}" + (f" (target ≤ {fmt_duration(b.target_s)})" if b.target_s and b.applicable else "") for b in report.latencies],
        "",
        "## Team summary",
        "",
        report.team_summary,
        "",
        "## Critical action checklist",
        "",
    ]
    ordered = [a for a in report.critical_actions if a.status != "n/a"] + [a for a in report.critical_actions if a.status == "n/a"]
    if any(a.status == "n/a" for a in report.critical_actions):
        lines += ["Items marked *Not scored* never applied in this run: they are left out of the score rather than passed.", ""]
    for a in ordered:
        lines += [f"### {icon[a.status]} · {a.action}", "", *[f"- {e}" for e in a.evidence], f"- *Guideline:* {a.guideline}", ""]
    if report.shock_framework:
        f = report.shock_framework
        mark = {"met": "✅ Done", "partial": "🟡 Partly", "not_met": "❌ Not seen", "info": "ℹ️ For discussion"}
        lines += ["## Cardiogenic shock framework (SCAI stages and society guidelines)", "",
                  f"SCAI stage at the start {f.start_stage}, worst {f.worst_stage}, end {f.end_stage}. {f.phenotype}.", "",
                  *[f"- {p.t}: stage {p.stage}, {p.why}" for p in f.stages], ""]
        for s in f.steps:
            lines += [f"### {mark[s.status]} · {s.title}", "", *[f"- {e}" for e in s.evidence],
                      f"- *Guidance:* {s.recommendation}" + (f" **{s.grade}.**" if s.grade else "") + f" ({s.source})", ""]
        lines += [f"_{f.note}_", "", *[f"- {r}" for r in f.references], ""]
    if report.decision_path:
        dp = report.decision_path
        mark = {"pass": "✅ Optimal", "partial": "🟡 Partly", "missed": "❌ Not taken", "not_reached": "⏭ Not reached"}
        lines += ["## Decision path", "", "| Learning objective | Decisions | Outcome |", "| --- | --- | --- |",
                  *[f"| {o.objective} | {', '.join(o.node_keys)} | {mark[o.status]} |" for o in dp.objectives], ""]
        for n in dp.nodes:
            lines += [f"### {mark[n.status]} · {n.title}" + (f" (opened {n.opens_t})" if n.opens_t else ""), "",
                      f"*Objective:* {n.objective}", "", f"*Decision:* {n.question}", "", n.summary, ""]
            lines += [f"- **{KIND_LABEL[b.kind]} — {b.label}** · {b.evidence}" + (f" → {b.consequence}" if b.consequence else "")
                      for b in n.taken]
            for o in n.options:
                if any(b.label == o.label for b in n.taken):
                    continue
                tail = " ".join(x for x in (o.consequence, o.teaching) if x)
                lines.append(f"- *Branch not taken ({KIND_LABEL[o.kind].lower()}) — {o.label}" + (f":* {tail}" if tail else "*"))
            lines += ["", *[f"- {k}" for k in n.key_points], ""]
            if n.source:
                lines += [f"*Guidance:* {n.source}", ""]
        lines += ["### Structured debriefing points", ""]
        for a in dp.anchors:
            lines += [f"- **{a.title}:** {a.text}" + (f" ({a.source})" if a.source else "")]
        lines += ["", f"_{dp.note}_", ""]
    lines += ["## Role-specific feedback", ""]
    for r in report.role_feedback:
        lines += [f"### {ROLE_TITLE[r.role]}: {r.headline}", "", "**Strengths**", "", *[f"- {s}" for s in r.strengths], "",
                  "**To improve**", "", *[f"- {s}" for s in r.improvements], ""]
    if report.team_comms:
        t = report.team_comms
        lines += ["## Team communication (person to person)", "",
                  f"- **Directed orders:** {t.orders_sent} sent, {t.orders_acknowledged} acknowledged, {t.orders_done} done, {t.orders_unable} can't do"
                  + (f"; median acknowledgement {t.median_ack_s:.0f} s" if t.median_ack_s is not None else ""),
                  f"- **Callouts:** {t.callouts} raised, {t.callouts_answered} answered"
                  + (f"; median response {t.median_callout_response_s:.0f} s" if t.median_callout_response_s is not None else ""),
                  f"- **Team chat / voice:** {t.chat_messages} messages, {t.voice_lines} voice lines", "",
                  "| Person | Role | Orders sent | Received | Ack'd | Done | Median ack | Callouts raised / answered |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- |",
                  *[f"| {p.name} | {p.role} | {p.orders_sent} | {p.orders_received} | {p.acknowledged} | {p.done} | "
                    f"{'n/a' if p.median_ack_s is None else f'{p.median_ack_s:.0f} s'} | {p.callouts_raised} / {p.callouts_answered} |"
                    for p in t.participants], ""]
        lines += [*[f"- ✓ {x}" for x in t.strengths], *[f"- ▲ {x}" for x in t.improvements],
                  *[f"- ✗ {x}" for x in t.unanswered + t.unanswered_callouts], ""]
    if report.counterfactual:
        c = report.counterfactual
        lines += ["## What if? (highest-leverage moment)", "", f"- **When:** {c.inflection_t}", f"- **Observed:** {c.observed}",
                  f"- **Alternative:** {c.alternative}", f"- **Expected effect:** {c.expected_effect}",
                  "- " + ("Re-simulated in the physiology engine." if c.simulated else "Not re-simulated."), ""]
    lines += ["## Event log", "", "| Time | Event |", "| --- | --- |"]
    events = [(b["onset_s"], f"⚠ {b['label']} began (worst {b['worst']})") for b in session["breaches"]]
    events += [(b["resolved_s"], f"✓ {b['label']} resolved") for b in session["breaches"] if b["resolved_s"] is not None]
    events += [(a["t_s"], f"{(a.get('actor') or {}).get('name', '?')}: {a['command_type']} " + ", ".join(
        f"{k} {d['from']}→{d['to']}" for k, d in a["delta"].items())) for a in session["actions"]]
    events += [(c["t_s"], f"{c['actor']['name']} [{c['kind']}]: {c['text']}") for c in session["communications"]]
    for t, text in sorted(events, key=lambda e: e[0]):
        lines.append(f"| {fmt_t(t)} | {text.replace('|', '/')} |")
    lines += ["", "## References", "", *[f"- {r}" for r in report.guideline_references], ""]
    return "\n".join(lines)


XAPI_COMPLETED = {"id": "http://adlnet.gov/expapi/verbs/completed", "display": {"en-US": "completed"}}
XAPI_ACTIVITY_TYPE = "http://adlnet.gov/expapi/activities/simulation"


def to_xapi(report: DebriefReport, session: dict, platform: str = "MCS Simulation Lab") -> dict:
    """xAPI 1.0.3 statements: one for the team and one per human participant (by role)."""
    participants: dict[tuple[str, str], dict] = {}
    for item in session["communications"] + session["actions"]:
        a = item.get("actor") or {}
        if a.get("kind") == "human":
            participants[(a["name"], a["role"])] = a
    ts = datetime.now(timezone.utc).isoformat()
    ext = "https://mcs-sim-lab.local/xapi/extensions/"
    base_result = {
        "score": {"scaled": round(report.overall_score / 100, 3), "raw": report.overall_score, "min": 0, "max": 100},
        "success": report.overall_score >= 70,
        "completion": True,
        "duration": f"PT{int(session['duration_s'])}S",
        "extensions": {
            ext + "domain-scores": {d.domain: d.score for d in report.domains},
            ext + "latencies-s": {b.key: b.seconds for b in report.latencies},
            ext + "critical-actions": {a.id: a.status for a in report.critical_actions},
            **({ext + "decision-nodes": {n.key: n.status for n in report.decision_path.nodes},
                ext + "objectives": {o.objective: o.status for o in report.decision_path.objectives}}
               if report.decision_path else {}),
        },
    }
    activity = {
        "objectType": "Activity",
        "id": f"https://mcs-sim-lab.local/scenarios/{report.scenario_id}",
        "definition": {"type": XAPI_ACTIVITY_TYPE, "name": {"en-US": report.scenario_title},
                       "description": {"en-US": "Mechanical circulatory support team crisis simulation (virtual patient)."}},
    }
    context = {"platform": platform, "extensions": {ext + "session-id": report.session_id, ext + "generated-by": report.generated_by}}

    def statement(actor: dict) -> dict:
        return {"actor": actor, "verb": XAPI_COMPLETED, "object": activity, "result": base_result, "context": context, "timestamp": ts}

    team = {"objectType": "Group", "name": f"Team {session['room_id']}",
            "member": [{"objectType": "Agent", "account": {"homePage": "https://mcs-sim-lab.local", "name": f"{n} ({r})"}, "name": n}
                       for n, r in sorted(participants)]}
    stmts = [statement(team)] + [
        statement({"objectType": "Agent", "name": n, "account": {"homePage": "https://mcs-sim-lab.local", "name": f"{n} ({r})"}})
        for n, r in sorted(participants)
    ]
    return {"version": "1.0.3", "statements": stmts}
