"""Reports for the accredited provider: completions, MOC (PARS) upload, outcomes, content audit, readiness."""

from __future__ import annotations

import csv
import io
import statistics
from datetime import date

from app.cme import content as C
from app.cme.models import BOARDS_NEED_DOB, BOARDS_NEED_ID, Activity, Enrollment, Learner, Program
from app.cme.service import CREDIT_LABEL, TRADE_NAMES, activities, disclosure_problems


def _csv(rows: list[list[object]]) -> str:
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return buf.getvalue()


def completions_csv(enrollments: list[Enrollment], learners: dict[str, Learner], acts: dict[str, Activity]) -> str:
    rows: list[list[object]] = [[
        "certificate_id", "completion_date", "first_name", "last_name", "email", "profession", "degree", "npi",
        "activity_id", "activity_title", "credit_type", "credits", "pre_score", "post_score", "debrief_score",
        "time_on_task_min", "evaluation_done", "bias_reported",
    ]]
    for e in enrollments:
        if e.claim is None:
            continue
        lr = learners.get(e.learner_id)
        act = acts.get(e.activity_id)
        if lr is None:
            continue
        post = e.best_post
        rows.append([
            e.claim.certificate_id, e.claim.claimed_at.date().isoformat(), lr.first_name, lr.last_name, lr.email,
            lr.profession, lr.degree, lr.npi, e.activity_id, act.title if act else e.scenario_id,
            CREDIT_LABEL[e.claim.credit_type], e.claim.credits,
            e.pretest.score if e.pretest else "", post.score if post else "", e.debrief_score if e.debrief_score is not None else "",
            round((e.active_seconds + (e.session_duration_s or 0)) / 60, 1), e.evaluation is not None,
            bool(e.evaluation and not e.evaluation.free_of_commercial_bias),
        ])
    return _csv(rows)


def pars_csv(enrollments: list[Enrollment], learners: dict[str, Learner], program: Program) -> str:
    """One row per learner per board, the fields ACCME's PARS batch upload asks for (CME for MOC Program Guide)."""
    rows: list[list[object]] = [[
        "pars_activity_id", "first_name", "last_name", "board", "board_id", "dob_month", "dob_day", "npi",
        "completion_date", "credits", "credit_type",
    ]]
    for e in enrollments:
        lr = learners.get(e.learner_id)
        if e.claim is None or lr is None or not lr.moc_consent or e.claim.credit_type == "PARTICIPATION":
            continue
        post = e.best_post
        if post is None or post.score < program.passing_score:
            continue
        mm, _, dd = lr.dob_month_day.partition("-")
        for board in lr.moc_boards:
            if board not in program.moc_boards:
                continue
            rows.append([
                program.pars_activity_id, lr.first_name, lr.last_name, board,
                lr.board_ids.get(board, "") if board in BOARDS_NEED_ID or lr.board_ids.get(board) else "",
                mm if board in BOARDS_NEED_DOB else "", dd if board in BOARDS_NEED_DOB else "", lr.npi,
                e.claim.claimed_at.date().isoformat(), e.claim.credits, "MOC points (medical knowledge / lifelong learning)",
            ])
    return _csv(rows)


def _mean(xs: list[float]) -> float | None:
    return round(statistics.fmean(xs), 3) if xs else None


def outcomes(enrollments: list[Enrollment], acts: list[Activity]) -> dict:
    """Moore levels 3-5 per activity and overall: knowledge change, evaluation, commitment, follow-up."""
    by_act: dict[str, list[Enrollment]] = {}
    for e in enrollments:
        by_act.setdefault(e.activity_id, []).append(e)
    out_acts = []
    for act in acts:
        es = by_act.get(act.id, [])
        if not es:
            continue
        paired = [(e.pretest.score, e.best_post.score) for e in es if e.pretest and e.best_post]
        items = []
        for it in act.items:
            pre = [e.pretest.answers.get(it.id) == C.ITEMS_BY_ID[it.id].answer for e in es if e.pretest]
            post = [e.best_post.answers.get(it.id) == C.ITEMS_BY_ID[it.id].answer for e in es if e.best_post]
            items.append({"id": it.id, "stem": it.stem, "pre_correct": _mean([float(x) for x in pre]),
                          "post_correct": _mean([float(x) for x in post])})
        evs = [e.evaluation for e in es if e.evaluation]
        out_acts.append({
            "activity_id": act.id,
            "title": act.title,
            "enrolled": len(es),
            "completed": sum(1 for e in es if e.claim),
            "credits_awarded": round(sum(e.claim.credits for e in es if e.claim), 2),
            "pre_mean": _mean([p for p, _ in paired]),
            "post_mean": _mean([q for _, q in paired]),
            "knowledge_change": _mean([q - p for p, q in paired]),
            "items": items,
            "debrief_score_mean": _mean([e.debrief_score for e in es if e.debrief_score is not None]),
            "evaluation": {
                "responses": len(evs),
                "objectives_met_mean": [_mean([float(ev.objectives_met[i]) for ev in evs if i < len(ev.objectives_met)])
                                        for i in range(len(act.objectives))],
                "relevance": _mean([float(ev.relevance) for ev in evs]),
                "quality": _mean([float(ev.quality) for ev in evs]),
                "realism": _mean([float(ev.realism) for ev in evs]),
                "debrief_value": _mean([float(ev.debrief_value) for ev in evs]),
                "bias_reports": [ev.bias_comment or "(no comment)" for ev in evs if not ev.free_of_commercial_bias],
                "intends_to_change": _mean([1.0 if ev.intends_to_change == "yes" else 0.0 for ev in evs]),
                "commitments": [ev.commitment_to_change for ev in evs if ev.commitment_to_change.strip()],
                "barriers": [ev.barriers for ev in evs if ev.barriers.strip()],
            },
            "followup": {
                "responses": sum(1 for e in es if e.followup),
                "implemented": _mean([1.0 if e.followup.implemented in ("fully", "partly") else 0.0
                                      for e in es if e.followup and e.followup.implemented != "not_applicable"]),
            },
        })
    paired_all = [(e.pretest.score, e.best_post.score) for e in enrollments if e.pretest and e.best_post]
    return {
        "generated": date.today().isoformat(),
        "learners": len({e.learner_id for e in enrollments}),
        "enrollments": len(enrollments),
        "completions": sum(1 for e in enrollments if e.claim),
        "pre_mean": _mean([p for p, _ in paired_all]),
        "post_mean": _mean([q for _, q in paired_all]),
        "knowledge_change": _mean([q - p for p, q in paired_all]),
        "bias_reports": sum(1 for e in enrollments if e.evaluation and not e.evaluation.free_of_commercial_bias),
        "activities": out_acts,
    }


def learner_facing_text(entry_title: str, act: Activity) -> str:
    parts = [entry_title, *act.objectives, *act.devices]
    parts += [f"{g.gap} {g.need}" for g in act.gaps]
    parts += [" ".join([i.stem, *i.options]) for i in act.items]
    return " ".join(parts)


def content_audit(program: Program) -> list[dict]:
    """Per activity: review status, references, test items and trade names in learner-facing text."""
    out = []
    today = date.today()
    for act in activities(program):
        text = learner_facing_text(act.title, act)
        names = sorted({n for n in TRADE_NAMES if n.lower() in text.lower()})
        review = act.review
        out.append({
            "activity_id": act.id,
            "title": act.title,
            "level": act.level,
            "reviewed_on": review.reviewed_on.isoformat() if review else None,
            "reviewed_by": review.reviewed_by if review else None,
            "decision": review.decision if review else None,
            "review_due": (review.reviewed_on.replace(year=review.reviewed_on.year + 3).isoformat() if review else None),
            "overdue": bool(review and (today - review.reviewed_on).days > 3 * 365),
            "objectives": len(act.objectives),
            "references": len(act.references),
            "test_items": len(act.items),
            "trade_names": [{"name": n, "generic": TRADE_NAMES[n]} for n in names],
            "designated_credits": act.designated_credits,
            "credit_available": act.credit_available,
        })
    return out


def readiness(program: Program, acts: list[Activity]) -> list[dict]:
    """Checklist for the coordinator: what the platform provides and what the provider/owner must supply."""
    reviewed = sum(1 for a in acts if a.review and a.review.decision == "approved")
    disc = disclosure_problems(program)
    today = date.today()
    item = lambda key, label, done, owner, detail="": {"key": key, "label": label, "done": done, "owner": owner, "detail": detail}  # noqa: E731
    return [
        item("objectives", "Learning objectives, practice gaps and competencies for every activity", True, "platform",
             f"{len(acts)} activities"),
        item("assessment", "Pre/post test, simulated-case performance score and feedback", True, "platform"),
        item("evaluation", "Learner evaluation with commercial-bias question and commitment to change", True, "platform"),
        item("time", "Time-on-task tracking and credit claim capped by measured time", True, "platform"),
        item("certificates", "Certificates with verification ID; records kept as files", True, "platform"),
        item("reports", "Completions, PARS (MOC) and outcomes exports", True, "platform"),
        item("provider", "Accredited provider named (ACCME / Joint Accreditation / state society)", bool(program.provider_name), "owner"),
        item("accredited", "Provider has approved the activity and switched on credit", program.accredited, "provider"),
        item("statements", "Accreditation and credit designation statements entered",
             bool(program.accreditation_statement and any(o.statement for o in program.credit_offers)), "provider"),
        item("dates", "Release and expiration dates set (enduring material, review at least every 3 years)",
             bool(program.release_date and program.expiration_date and program.expiration_date > today), "provider"),
        item("disclosures", "All planners, authors and reviewers disclosed and relationships mitigated", not disc, "owner",
             "; ".join(disc[:4])),
        item("content_review", "Content validated by the planning committee", reviewed == len(acts) and bool(acts), "owner",
             f"{reviewed} of {len(acts)} approved"),
        item("pars", "PARS activity ID entered (only if MOC is offered)", bool(program.pars_activity_id) or not program.moc_boards, "provider"),
    ]
