"""HTTP API for continuing education: ``/api/cme/*``.

Learner side (the learner id is an unguessable key kept in the learner's browser):

* ``GET  /api/cme/program``: public programme info (provider, statements, disclosures, dates)
* ``GET  /api/cme/activities`` / ``/{activity_id}``: activity front matter (objectives, gaps, test items without answers)
* ``POST /api/cme/learners`` / ``GET|PUT /api/cme/learners/{id}`` and ``GET .../transcript``
* ``POST /api/cme/enrollments`` then, in order: ``/acknowledge``, ``/pretest``, ``/session``, ``/posttest``,
  ``/evaluation``, ``/claim``; ``/followup`` 30 days later; ``GET /api/cme/enrollments/{id}``
* ``GET  /api/cme/certificates/{certificate_id}``: public verification of a certificate

Coordinator side (header ``X-CME-Admin`` must match ``CME_ADMIN_TOKEN`` when that is set):

* ``GET|PUT /api/cme/admin/program``, ``PUT /api/cme/admin/reviews/{scenario_id}``
* ``GET /api/cme/admin/readiness``, ``/audit``, ``/outcomes``, ``/completions.csv``, ``/pars.csv``
"""

from __future__ import annotations

import os
import secrets
from datetime import datetime

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from app.cme import reports
from app.cme import service as S
from app.cme.models import (
    Activity,
    ContentReview,
    CreditType,
    Enrollment,
    Evaluation,
    FollowUp,
    Learner,
    LearnerIn,
    Program,
    TestItemKey,
)

router = APIRouter(prefix="/api/cme", tags=["cme"])


def store() -> S.CMEStore:
    return S.CMEStore()


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- public
class ProgramPublic(BaseModel):
    program: Program
    disclosure_summary: str
    credit_labels: dict[str, str]


def _public_program(p: Program) -> Program:
    # Learners see everything except internal review notes.
    q = p.model_copy(deep=True)
    for r in q.content_reviews.values():
        r.notes = ""
    return q


def disclosure_summary(p: Program) -> str:
    """ACCME Standard 3.5 wording: names, companies, nature, and that relationships were mitigated."""
    if not p.people:
        return "The planning committee and authors have not yet been named; disclosures will be listed here before credit is offered."
    with_rel = [x for x in p.people if x.relationships]
    if not with_rel:
        return "None of the planners, faculty, authors or reviewers of this activity have relevant financial relationships with ineligible companies."
    parts = ["; ".join(f"{x.name} ({x.credentials}) has a relevant financial relationship with "
                       + ", ".join(f"{r.company} ({r.nature})" for r in x.relationships) for x in with_rel)]
    others = [x.name for x in p.people if not x.relationships]
    if others:
        parts.append(f"All other individuals in control of content ({', '.join(others)}) have no relevant financial relationships")
    parts.append("All relevant financial relationships have been mitigated")
    return ". ".join(parts) + "."


@router.get("/program")
def get_program() -> ProgramPublic:
    p = store().program()
    return ProgramPublic(program=_public_program(p), disclosure_summary=disclosure_summary(p), credit_labels=S.CREDIT_LABEL)


@router.get("/activities")
def list_activities() -> list[Activity]:
    return S.activities(store().program())


@router.get("/activities/{activity_id}")
def get_activity(activity_id: str) -> Activity:
    return S.get_activity(activity_id, store().program())


# ---------------------------------------------------------------- learners
@router.post("/learners")
def create_learner(body: LearnerIn) -> Learner:
    st = store()
    return st.save_learner(S.new_learner(body))


@router.get("/learners/{learner_id}")
def get_learner(learner_id: str) -> Learner:
    return store().learner(learner_id)


@router.put("/learners/{learner_id}")
def update_learner(learner_id: str, body: LearnerIn) -> Learner:
    st = store()
    old = st.learner(learner_id)
    return st.save_learner(S.new_learner(body, learner_id=old.learner_id, created=old.created_at))


class TranscriptRow(BaseModel):
    enrollment: Enrollment
    activity_title: str
    designated_credits: float
    next_step: str
    followup_due: bool


def next_step(e: Enrollment) -> str:
    if e.claim:
        return "complete"
    if e.disclosures_acknowledged_at is None:
        return "front_matter"
    if e.pretest is None:
        return "pretest"
    if e.session_id is None:
        return "case"
    if not e.posttests:
        return "posttest"
    if e.evaluation is None:
        return "evaluation"
    return "claim"


@router.get("/learners/{learner_id}/transcript")
def transcript(learner_id: str) -> list[TranscriptRow]:
    st = store()
    st.learner(learner_id)
    program = st.program()
    acts = {a.id: a for a in S.activities(program)}
    rows = []
    for e in sorted((e for e in st.enrollments() if e.learner_id == learner_id), key=lambda e: e.started_at, reverse=True):
        a = acts.get(e.activity_id)
        rows.append(TranscriptRow(enrollment=e, activity_title=a.title if a else e.scenario_id,
                                  designated_credits=a.designated_credits if a else 0, next_step=next_step(e),
                                  followup_due=S.followup_due(e)))
    return rows


# ---------------------------------------------------------------- enrollment flow
class EnrollIn(_In):
    learner_id: str
    activity_id: str


class EnrollmentView(BaseModel):
    enrollment: Enrollment
    activity: Activity
    next_step: str
    problems: list[str]
    credit_types: list[CreditType]
    max_credits: dict[str, float]
    measured_minutes: float
    #: The answer key and explanations, shown only after the first post-test.
    answer_key: list[TestItemKey] | None = None


def _view(st: S.CMEStore, e: Enrollment) -> EnrollmentView:
    program = st.program()
    act = S.get_activity(e.activity_id, program)
    learner = st.learner(e.learner_id)
    types = S.credit_types_for(learner, program, act.scenario_id)
    return EnrollmentView(
        enrollment=e, activity=act, next_step=next_step(e), problems=S.completion_problems(e, act, program),
        credit_types=types, max_credits={t: S.max_claimable(e, act, program, t) for t in types},
        measured_minutes=round(S.measured_minutes(e), 1), answer_key=S.answer_key(act) if e.posttests else None,
    )


def _owned(st: S.CMEStore, enrollment_id: str, learner_id: str) -> Enrollment:
    e = st.enrollment(enrollment_id)
    if not secrets.compare_digest(e.learner_id, learner_id):
        raise HTTPException(404, "Unknown enrollment")
    return e


@router.post("/enrollments")
def enroll(body: EnrollIn) -> EnrollmentView:
    st = store()
    learner = st.learner(body.learner_id)
    act = S.get_activity(body.activity_id, st.program())
    # Resume an unfinished enrollment for the same activity instead of starting a second one.
    for e in st.enrollments():
        if e.learner_id == learner.learner_id and e.activity_id == act.id and e.claim is None:
            return _view(st, e)
    e = st.save_enrollment(S.new_enrollment(learner, act))
    return _view(st, e)


@router.get("/enrollments/{enrollment_id}")
def get_enrollment(enrollment_id: str, learner_id: str) -> EnrollmentView:
    st = store()
    return _view(st, _owned(st, enrollment_id, learner_id))


class LearnerRef(_In):
    learner_id: str


@router.post("/enrollments/{enrollment_id}/acknowledge")
def acknowledge(enrollment_id: str, body: LearnerRef) -> EnrollmentView:
    """The learner has seen objectives, disclosures and the credit statement before starting (Standard 3.5)."""
    st = store()
    e = _owned(st, enrollment_id, body.learner_id)
    if e.disclosures_acknowledged_at is None:
        S.add_step_time(e, "front_matter", e.started_at)
        e.disclosures_acknowledged_at = S.now()
        S.mark(e, "front_matter")
    return _view(st, st.save_enrollment(e))


class AnswersIn(_In):
    learner_id: str
    answers: dict[str, int]


@router.post("/enrollments/{enrollment_id}/pretest")
def pretest(enrollment_id: str, body: AnswersIn) -> EnrollmentView:
    st = store()
    e = _owned(st, enrollment_id, body.learner_id)
    if e.disclosures_acknowledged_at is None:
        raise HTTPException(409, "Read the activity information first.")
    if e.pretest is not None:
        raise HTTPException(409, "The pre-test has already been taken.")
    act = S.get_activity(e.activity_id, st.program())
    e.pretest = S.attempt(body.answers, act, e.disclosures_acknowledged_at)
    e.active_seconds += e.pretest.seconds
    S.mark(e, "pretest")
    return _view(st, st.save_enrollment(e))


class SessionLinkIn(_In):
    learner_id: str
    session_id: str


@router.get("/enrollments/{enrollment_id}/sessions")
def candidate_sessions(enrollment_id: str, learner_id: str) -> list[dict]:
    """Finished drills of this case that ended after the pre-test (team rooms included)."""
    from app.main import _sessions

    st = store()
    e = _owned(st, enrollment_id, learner_id)
    since = e.pretest.submitted_at if e.pretest else e.started_at
    out = []
    for s in _sessions().list():
        if s["scenario_id"] != e.scenario_id:
            continue
        full = _sessions().get(s["session_id"])
        ended = full.get("ended_at")
        if ended and datetime.fromisoformat(ended) < since:
            continue
        out.append({**s, "ended_at": ended})
    return sorted(out, key=lambda s: s.get("ended_at") or "", reverse=True)


@router.post("/enrollments/{enrollment_id}/session")
async def link_session(enrollment_id: str, body: SessionLinkIn) -> EnrollmentView:
    """Attach the finished drill (and its debrief score) to the enrollment."""
    from app.main import _sessions, debrief

    st = store()
    e = _owned(st, enrollment_id, body.learner_id)
    if e.pretest is None:
        raise HTTPException(409, "Take the pre-test before the case.")
    session = _sessions().get(body.session_id)
    if session["scenario_id"] != e.scenario_id:
        raise HTTPException(422, "That drill was a different case.")
    ended = session.get("ended_at")
    if ended and datetime.fromisoformat(ended) < e.pretest.submitted_at:
        raise HTTPException(422, "That drill ended before your pre-test.")
    report = await debrief(body.session_id)
    e.session_id = body.session_id
    e.session_duration_s = float(session.get("duration_s") or 0)
    e.debrief_score = report.overall_score
    S.mark(e, "case")
    return _view(st, st.save_enrollment(e))


@router.post("/enrollments/{enrollment_id}/posttest")
def posttest(enrollment_id: str, body: AnswersIn) -> EnrollmentView:
    st = store()
    e = _owned(st, enrollment_id, body.learner_id)
    if e.session_id is None:
        raise HTTPException(409, "Finish the case and its debrief before the post-test.")
    if e.claim is not None:
        raise HTTPException(409, "Credit has already been claimed.")
    act = S.get_activity(e.activity_id, st.program())
    first = not e.posttests
    if first:
        # Debrief review time: from linking the case to the first post-test, capped.
        S.add_step_time(e, "debrief", S._step_at(e, "case"))
    started = S._step_at(e, "posttest_open") or S.now()
    att = S.attempt(body.answers, act, started)
    e.posttests.append(att)
    e.active_seconds += att.seconds
    S.mark(e, "posttest")
    return _view(st, st.save_enrollment(e))


@router.post("/enrollments/{enrollment_id}/open/{step}")
def open_step(enrollment_id: str, step: str, body: LearnerRef) -> EnrollmentView:
    """Start the clock on a test or the evaluation (time on task)."""
    if step not in ("posttest", "evaluation"):
        raise HTTPException(404, "Unknown step")
    st = store()
    e = _owned(st, enrollment_id, body.learner_id)
    S.mark(e, f"{step}_open")
    return _view(st, st.save_enrollment(e))


class EvaluationIn(_In):
    learner_id: str
    evaluation: Evaluation


@router.post("/enrollments/{enrollment_id}/evaluation")
def evaluate(enrollment_id: str, body: EvaluationIn) -> EnrollmentView:
    st = store()
    e = _owned(st, enrollment_id, body.learner_id)
    if not e.posttests:
        raise HTTPException(409, "Take the post-test first.")
    act = S.get_activity(e.activity_id, st.program())
    S.evaluation_ok(body.evaluation, act)
    if e.evaluation is None:
        S.add_step_time(e, "evaluation", S._step_at(e, "evaluation_open"))
    ev = body.evaluation.model_copy(update={"submitted_at": S.now()})
    e.evaluation = ev
    S.mark(e, "evaluation")
    return _view(st, st.save_enrollment(e))


class ClaimIn(_In):
    learner_id: str
    credit_type: CreditType
    credits: float = Field(gt=0)
    attest: bool


@router.post("/enrollments/{enrollment_id}/claim")
def claim(enrollment_id: str, body: ClaimIn) -> EnrollmentView:
    st = store()
    e = _owned(st, enrollment_id, body.learner_id)
    if e.claim is not None:
        raise HTTPException(409, "Credit has already been claimed for this activity.")
    program = st.program()
    act = S.get_activity(e.activity_id, program)
    problems = S.completion_problems(e, act, program)
    if problems:
        raise HTTPException(409, "Not complete yet: " + " ".join(problems))
    if not body.attest:
        raise HTTPException(422, "Attest that you claim only the time you actually spent.")
    learner = st.learner(e.learner_id)
    if body.credit_type not in S.credit_types_for(learner, program, act.scenario_id):
        raise HTTPException(422, "That credit type is not available for this activity.")
    cap = S.max_claimable(e, act, program, body.credit_type)
    credits = round(body.credits * 4) / 4
    if credits > cap + 1e-9 or credits <= 0:
        raise HTTPException(422, f"You can claim up to {cap:g} for this activity.")
    e.claim = S.new_claim(body.credit_type, credits)
    S.mark(e, "claimed")
    return _view(st, st.save_enrollment(e))


class FollowUpIn(_In):
    learner_id: str
    followup: FollowUp


@router.post("/enrollments/{enrollment_id}/followup")
def followup(enrollment_id: str, body: FollowUpIn) -> EnrollmentView:
    st = store()
    e = _owned(st, enrollment_id, body.learner_id)
    if e.claim is None:
        raise HTTPException(409, "Follow-up opens after the activity is complete.")
    S.record_followup(e, body.followup)
    return _view(st, st.save_enrollment(e))


# ---------------------------------------------------------------- certificates
class Certificate(BaseModel):
    certificate_id: str
    learner_name: str
    degree: str
    activity_id: str
    activity_title: str
    completed_on: str
    credit_type: CreditType
    credit_label: str
    credits: float
    program_title: str
    provider_name: str
    accreditation_statement: str
    credit_statement: str
    moc_boards: list[str]
    valid: bool = True


@router.get("/certificates/{certificate_id}")
def certificate(certificate_id: str) -> Certificate:
    st = store()
    program = st.program()
    for e in st.enrollments():
        if e.claim and e.claim.certificate_id == certificate_id:
            lr = st.learner(e.learner_id)
            try:
                title = S.get_activity(e.activity_id, program).title
            except HTTPException:
                title = e.scenario_id
            offer = next((o for o in program.credit_offers if o.type == e.claim.credit_type), None)
            try:
                designated = S.get_activity(e.activity_id, program).designated_credits
            except HTTPException:
                designated = e.claim.credits
            accredited = e.claim.credit_type != "PARTICIPATION"
            boards = [b for b in lr.moc_boards if b in program.moc_boards and lr.moc_consent] if accredited else []
            return Certificate(
                certificate_id=certificate_id, learner_name=f"{lr.first_name} {lr.last_name}", degree=lr.degree,
                activity_id=e.activity_id, activity_title=title, completed_on=e.claim.claimed_at.date().isoformat(),
                credit_type=e.claim.credit_type, credit_label=S.CREDIT_LABEL[e.claim.credit_type], credits=e.claim.credits,
                program_title=program.title, provider_name=program.provider_name if accredited else "",
                accreditation_statement=program.accreditation_statement.replace("{credits}", f"{designated:g}") if accredited else "",
                credit_statement=offer.statement.replace("{credits}", f"{designated:g}") if (offer and accredited) else "",
                moc_boards=boards,
            )
    raise HTTPException(404, "No certificate with that ID")


# ---------------------------------------------------------------- coordinator
def _admin(token: str | None) -> None:
    expected = os.environ.get("CME_ADMIN_TOKEN", "")
    if expected and not secrets.compare_digest(token or "", expected):
        raise HTTPException(401, "Coordinator key required")


@router.get("/admin/program")
def admin_program(x_cme_admin: str | None = Header(default=None)) -> Program:
    _admin(x_cme_admin)
    return store().program()


@router.put("/admin/program")
def admin_save_program(body: Program, x_cme_admin: str | None = Header(default=None)) -> Program:
    _admin(x_cme_admin)
    return store().save_program(body)


@router.put("/admin/reviews/{scenario_id}")
def admin_review(scenario_id: str, body: ContentReview, x_cme_admin: str | None = Header(default=None)) -> Program:
    _admin(x_cme_admin)
    st = store()
    program = st.program()
    S.get_activity(S.activity_id(scenario_id), program)  # 404 for unknown cases
    program.content_reviews[scenario_id] = body
    return st.save_program(program)


@router.get("/admin/readiness")
def admin_readiness(x_cme_admin: str | None = Header(default=None)) -> list[dict]:
    _admin(x_cme_admin)
    program = store().program()
    return reports.readiness(program, S.activities(program))


@router.get("/admin/audit")
def admin_audit(x_cme_admin: str | None = Header(default=None)) -> list[dict]:
    _admin(x_cme_admin)
    return reports.content_audit(store().program())


@router.get("/admin/outcomes")
def admin_outcomes(x_cme_admin: str | None = Header(default=None)) -> dict:
    _admin(x_cme_admin)
    st = store()
    return reports.outcomes(st.enrollments(), S.activities(st.program()))


def _csv_response(text: str, name: str) -> PlainTextResponse:
    return PlainTextResponse(text, media_type="text/csv; charset=utf-8",
                             headers={"content-disposition": f'attachment; filename="{name}"'})


@router.get("/admin/completions.csv", response_class=PlainTextResponse)
def admin_completions(x_cme_admin: str | None = Header(default=None), key: str | None = None) -> PlainTextResponse:
    _admin(x_cme_admin or key)
    st = store()
    learners = {lr.learner_id: lr for lr in st.learners()}
    acts = {a.id: a for a in S.activities(st.program())}
    return _csv_response(reports.completions_csv(st.enrollments(), learners, acts), "cme_completions.csv")


@router.get("/admin/pars.csv", response_class=PlainTextResponse)
def admin_pars(x_cme_admin: str | None = Header(default=None), key: str | None = None) -> PlainTextResponse:
    _admin(x_cme_admin or key)
    st = store()
    learners = {lr.learner_id: lr for lr in st.learners()}
    return _csv_response(reports.pars_csv(st.enrollments(), learners, st.program()), "pars_moc_upload.csv")
