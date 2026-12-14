"""CME activities, learners and enrollments: build, store and score.

Storage is plain JSON under ``SESSIONS_DIR/cme`` (same Docker volume as the session logs), so the
records survive restarts and can be handed to the accredited provider as files. ACCME requires
providers to keep attendance/credit records for at least six years: back this folder up.
"""

from __future__ import annotations

import json
import math
import os
import re
import secrets
import threading
from datetime import UTC, date, datetime
from pathlib import Path

from fastapi import HTTPException

from app.cme import content as C
from app.cme.models import (
    Activity,
    BOARDS_NEED_DOB,
    BOARDS_NEED_ID,
    Claim,
    CreditType,
    Enrollment,
    Evaluation,
    FollowUp,
    GapOut,
    Learner,
    LearnerIn,
    Program,
    StepTime,
    TestAttempt,
    TestItemKey,
    TestItemOut,
)
from app.engine.scenario_loader import scenario_catalog

_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

#: Caps per step when measuring time on task (a learner who leaves a tab open does not earn time).
STEP_CAP_S = {"front_matter": 15 * 60, "pretest": 15 * 60, "debrief": 30 * 60, "posttest": 15 * 60, "evaluation": 20 * 60}

AUDIENCE = {
    "foundations": ["Residents", "Junior fellows", "Advanced practice providers (NP/PA)"],
    "advanced": ["Senior fellows", "Advanced practice providers (NP/PA)", "Attendings refreshing device skills"],
    "team_crisis": ["Attendings", "Fellows", "Residents", "Advanced practice providers (NP/PA)", "CICU interprofessional team"],
    "masterclass": ["Attendings", "Senior fellows"],
}

#: Learner-facing trade names watched by the commercial-content audit (Standards for Integrity and
#: Independence, Standard 1 and 5). Generic description used alongside each one.
TRADE_NAMES = {
    "Impella": "transvalvular microaxial flow pump",
    "HeartMate 3": "fully magnetically levitated centrifugal durable LVAD",
    "TandemHeart": "percutaneous left atrial-to-femoral artery VAD",
    "CentriMag": "extracorporeal centrifugal blood pump",
    "Cardiohelp": "integrated ECMO pump-oxygenator console",
    "ProtekDuo": "dual-lumen RA-to-PA cannula",
}


def now() -> datetime:
    return datetime.now(UTC)


def _dir() -> Path:
    return Path(os.environ.get("SESSIONS_DIR", "sessions")) / "cme"


class CMEStore:
    """Program settings, learners and enrollments as JSON files."""

    def __init__(self, directory: Path | None = None) -> None:
        self.dir = directory or _dir()
        self._lock = threading.Lock()

    # ------------------------------------------------------------ files
    def _read(self, rel: str) -> dict | None:
        p = self.dir / rel
        return json.loads(p.read_text()) if p.exists() else None

    def _write(self, rel: str, data: str) -> None:
        p = self.dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(data)
        tmp.replace(p)

    # ------------------------------------------------------------ program
    def program(self) -> Program:
        raw = self._read("program.json")
        return Program.model_validate(raw) if raw else Program()

    def save_program(self, program: Program) -> Program:
        with self._lock:
            self._write("program.json", program.model_dump_json(indent=2))
        return program

    # ------------------------------------------------------------ learners
    def learner(self, learner_id: str) -> Learner:
        if not _ID.match(learner_id):
            raise HTTPException(404, "Unknown learner")
        raw = self._read(f"learners/{learner_id}.json")
        if raw is None:
            raise HTTPException(404, "Unknown learner")
        return Learner.model_validate(raw)

    def save_learner(self, learner: Learner) -> Learner:
        with self._lock:
            self._write(f"learners/{learner.learner_id}.json", learner.model_dump_json(indent=2))
        return learner

    def learners(self) -> list[Learner]:
        d = self.dir / "learners"
        return [Learner.model_validate_json(p.read_text()) for p in sorted(d.glob("*.json"))] if d.exists() else []

    # ------------------------------------------------------------ enrollments
    def enrollment(self, enrollment_id: str) -> Enrollment:
        if not _ID.match(enrollment_id):
            raise HTTPException(404, "Unknown enrollment")
        raw = self._read(f"enrollments/{enrollment_id}.json")
        if raw is None:
            raise HTTPException(404, "Unknown enrollment")
        return Enrollment.model_validate(raw)

    def save_enrollment(self, e: Enrollment) -> Enrollment:
        with self._lock:
            self._write(f"enrollments/{e.enrollment_id}.json", e.model_dump_json(indent=2))
        return e

    def enrollments(self) -> list[Enrollment]:
        d = self.dir / "enrollments"
        return [Enrollment.model_validate_json(p.read_text()) for p in sorted(d.glob("*.json"))] if d.exists() else []


# ---------------------------------------------------------------- activities
def activity_id(scenario_id: str) -> str:
    return f"MCS-{scenario_id}"


def scenario_of(act_id: str) -> str:
    return act_id.removeprefix("MCS-")


def disclosure_problems(program: Program, today: date | None = None) -> list[str]:
    """Reasons the planning committee's disclosures do not yet meet Standard 3."""
    today = today or date.today()
    out: list[str] = []
    if not program.people:
        out.append("No planners, authors or reviewers are listed.")
    for p in program.people:
        if p.owner_or_employee_of_ineligible_company:
            out.append(f"{p.name} owns or works for an ineligible company and may not control content.")
        if p.disclosed_on is None:
            out.append(f"{p.name}: no disclosure on file.")
        elif (today - p.disclosed_on).days > 365:
            out.append(f"{p.name}: disclosure is more than 12 months old.")
        for r in p.relationships:
            if not r.mitigated:
                out.append(f"{p.name}: relationship with {r.company} is not yet mitigated.")
    return out


def credit_status(program: Program, scenario_id: str, today: date | None = None) -> tuple[bool, str]:
    today = today or date.today()
    if not program.accredited:
        return False, "Not yet certified for credit: a certificate of participation is issued until an accredited provider approves this activity."
    if not program.credit_offers or not any(o.statement for o in program.credit_offers if o.type != "PARTICIPATION"):
        return False, "Credit designation statements have not been entered by the accredited provider."
    if program.release_date is None or program.release_date > today:
        return False, "This activity has not been released for credit yet."
    if program.expiration_date is None or program.expiration_date <= today:
        return False, "Credit for this activity has expired pending content re-review."
    review = program.content_reviews.get(scenario_id)
    if review is None or review.decision != "approved":
        return False, "Awaiting content validation by the planning committee."
    if disclosure_problems(program, today):
        return False, "Planner and author disclosures are incomplete."
    return True, "Credit available."


def build_activity(entry: dict, program: Program) -> Activity:
    sid = entry["id"]
    level = entry.get("level") or "advanced"
    topics = list(entry.get("topics") or [])
    families = list(entry.get("device_families") or [])
    gaps = C.gaps_for(topics, level)
    items = C.select_items(sid, topics, families, level)
    minutes = C.case_minutes(sid, entry.get("estimated_duration_min"), level)
    total = minutes + C.OVERHEAD_MIN
    designated = C.credit_hours(total)
    ok, note = credit_status(program, sid)
    objectives = [o[:1].lower() + o[1:] if o[:2] != o[:2].upper() else o for o in entry.get("learning_objectives") or []]
    if level == "team_crisis":
        objectives.append("use closed-loop communication and clear role assignment during a device emergency")
    moore = ["3A", "3B", "4", "5"]
    return Activity(
        id=activity_id(sid),
        scenario_id=sid,
        title=entry["title"],
        level=level,
        case_format=entry.get("case_format") or "scenario",
        devices=list(entry.get("devices") or []),
        device_families=families,
        topics=topics,
        target_audience=AUDIENCE.get(level, AUDIENCE["advanced"]),
        objectives=objectives,
        gaps=[GapOut(gap=g.gap, need=g.need) for g in gaps],
        competencies=C.competencies(level),
        moore_levels=[f"Level {k}: {C.MOORE_LEVELS[k]}" for k in moore],
        references=C.references_for(gaps, families, items),
        case_minutes=minutes,
        total_minutes=total,
        designated_credits=designated,
        items=[TestItemOut(id=i.id, stem=i.stem, options=list(i.options)) for i in items],
        review=program.content_reviews.get(sid),
        credit_available=ok,
        status_note=note,
    )


def activities(program: Program) -> list[Activity]:
    return [build_activity(e, program) for e in scenario_catalog() if e.get("valid") and C.is_eligible(e["id"])]


def get_activity(act_id: str, program: Program) -> Activity:
    sid = scenario_of(act_id)
    for e in scenario_catalog():
        if e["id"] == sid and e.get("valid") and C.is_eligible(sid):
            return build_activity(e, program)
    raise HTTPException(404, "Unknown activity")


def answer_key(act: Activity) -> list[TestItemKey]:
    out = []
    for it in act.items:
        item = C.ITEMS_BY_ID[it.id]
        out.append(TestItemKey(id=item.id, stem=item.stem, options=list(item.options), answer=item.answer,
                               explanation=item.explanation, references=[C.REFERENCES[k] for k in item.refs]))
    return out


# ---------------------------------------------------------------- learners and credit types
def new_learner(body: LearnerIn, learner_id: str | None = None, created: datetime | None = None) -> Learner:
    for b in body.moc_boards:
        if b in BOARDS_NEED_ID and not body.board_ids.get(b, "").strip():
            raise HTTPException(422, f"{b} needs your board ID for MOC reporting.")
        if b in BOARDS_NEED_DOB and not body.dob_month_day:
            raise HTTPException(422, f"{b} needs your month and day of birth for MOC reporting.")
    if body.moc_boards and not body.moc_consent:
        raise HTTPException(422, "MOC reporting needs your consent to share completion data with ACCME and your board.")
    return Learner(**body.model_dump(), learner_id=learner_id or secrets.token_urlsafe(16), created_at=created or now())


_PROFESSION_CREDITS: dict[str, tuple[CreditType, ...]] = {
    "physician": ("AMA_PRA_1", "IPCE"),
    "resident_fellow": ("AMA_PRA_1", "IPCE"),
    "pa": ("AAPA_1", "AMA_PRA_1", "IPCE"),
    "np": ("ANCC", "IPCE"),
    "rn": ("ANCC", "IPCE"),
    "perfusionist": ("IPCE",),
    "rt": ("IPCE",),
    "other": ("IPCE",),
}

CREDIT_LABEL: dict[str, str] = {
    "AMA_PRA_1": "AMA PRA Category 1 Credit™",
    "AAPA_1": "AAPA Category 1 CME credit",
    "ANCC": "ANCC nursing contact hours",
    "IPCE": "IPCE credit™",
    "PARTICIPATION": "Hours of participation",
}


def credit_types_for(learner: Learner, program: Program, scenario_id: str) -> list[CreditType]:
    """Credit types this learner may claim for this activity (participation is always available)."""
    ok, _ = credit_status(program, scenario_id)
    offered = {o.type for o in program.credit_offers if o.statement}
    types: list[CreditType] = [t for t in _PROFESSION_CREDITS[learner.profession] if ok and t in offered]
    types.append("PARTICIPATION")
    return types


# ---------------------------------------------------------------- enrollment flow
def mark(e: Enrollment, step: str) -> None:
    e.steps.append(StepTime(step=step, at=now()))


def _step_at(e: Enrollment, step: str) -> datetime | None:
    for s in reversed(e.steps):
        if s.step == step:
            return s.at
    return None


def score(answers: dict[str, int], act: Activity) -> float:
    ids = [i.id for i in act.items]
    if not ids:
        return 1.0
    correct = sum(1 for i in ids if answers.get(i) == C.ITEMS_BY_ID[i].answer)
    return round(correct / len(ids), 3)


def check_answers(answers: dict[str, int], act: Activity) -> None:
    missing = [i.id for i in act.items if i.id not in answers]
    if missing:
        raise HTTPException(422, "Answer every question before submitting.")


def attempt(answers: dict[str, int], act: Activity, started: datetime | None) -> TestAttempt:
    check_answers(answers, act)
    t = now()
    secs = min(STEP_CAP_S["pretest"], (t - started).total_seconds()) if started else 0.0
    return TestAttempt(answers={k: v for k, v in answers.items() if k in {i.id for i in act.items}},
                       score=score(answers, act), submitted_at=t, seconds=max(0.0, secs))


def measured_minutes(e: Enrollment) -> float:
    """Time on task: capped time per step outside the case plus simulated-case time."""
    total = e.active_seconds + (e.session_duration_s or 0.0)
    return total / 60.0


def max_claimable(e: Enrollment, act: Activity, program: Program, credit_type: CreditType) -> float:
    cap = act.designated_credits
    for o in program.credit_offers:
        if o.type == credit_type and o.max_credits is not None:
            cap = min(cap, o.max_credits)
    measured = math.floor(measured_minutes(e) / 15) * 0.25
    return max(0.0, min(cap, measured))


def completion_problems(e: Enrollment, act: Activity, program: Program) -> list[str]:
    out = []
    if e.disclosures_acknowledged_at is None:
        out.append("Read the activity information and disclosures.")
    if e.pretest is None:
        out.append("Take the pre-test.")
    if e.session_id is None:
        out.append("Run the case and end the drill so the debrief is generated.")
    elif (e.session_duration_s or 0) < program.min_case_minutes * 60:
        out.append(f"The linked case ran under {program.min_case_minutes:g} minutes of patient time.")
    best = e.best_post
    if best is None:
        out.append("Take the post-test.")
    elif program.moc_boards and best.score < program.passing_score:
        out.append(f"Score at least {round(program.passing_score * 100)}% on the post-test (retakes allowed).")
    if e.evaluation is None:
        out.append("Complete the activity evaluation.")
    return out


def add_step_time(e: Enrollment, step: str, since: datetime | None) -> None:
    if since is None:
        return
    secs = (now() - since).total_seconds()
    e.active_seconds += max(0.0, min(STEP_CAP_S.get(step, 15 * 60), secs))


def new_enrollment(learner: Learner, act: Activity) -> Enrollment:
    e = Enrollment(enrollment_id=secrets.token_urlsafe(12), learner_id=learner.learner_id, activity_id=act.id,
                   scenario_id=act.scenario_id, started_at=now())
    mark(e, "registered")
    return e


def evaluation_ok(ev: Evaluation, act: Activity) -> None:
    if len(ev.objectives_met) != len(act.objectives) or any(not 1 <= v <= 5 for v in ev.objectives_met):
        raise HTTPException(422, "Rate every objective from 1 to 5.")


def new_claim(credit_type: CreditType, credits: float) -> Claim:
    return Claim(credit_type=credit_type, credits=credits, attested=True, claimed_at=now(),
                 certificate_id=f"MCS-{now():%Y%m%d}-{secrets.token_hex(4).upper()}")


def followup_due(e: Enrollment, days: int = 30) -> bool:
    return e.claim is not None and e.followup is None and (now() - e.claim.claimed_at).days >= days


def record_followup(e: Enrollment, f: FollowUp) -> None:
    f.submitted_at = now()
    e.followup = f
