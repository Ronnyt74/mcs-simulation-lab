"""Continuing education: activity content, the learner flow, credit gating and provider reports."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.cme import content as C
from app.cme import service as S
from app.cme.models import ContentReview, CreditOffer, FinancialRelationship, Person, Program
from app.engine.case_catalog import TOPICS
from app.main import app


# ---------------------------------------------------------------- content
def test_every_topic_has_a_gap_and_test_items() -> None:
    for topic in TOPICS:
        if topic == "Orientation":
            continue
        assert topic in C.TOPIC_GAPS, topic
        assert C.ITEM_BANK.get(topic), topic


def test_item_bank_is_well_formed() -> None:
    ids = [i.id for items in C.ITEM_BANK.values() for i in items]
    assert len(ids) == len(set(ids)), "duplicate item ids"
    for items in C.ITEM_BANK.values():
        for it in items:
            assert len(it.options) == 4 and 0 <= it.answer < 4
            assert len(set(it.options)) == 4
            assert it.explanation and it.refs and all(r in C.REFERENCES for r in it.refs)
    for g in [*C.TOPIC_GAPS.values(), C.TEAM_GAP]:
        assert all(r in C.REFERENCES for r in g.refs)


def test_every_case_except_sandbox_is_a_complete_activity() -> None:
    acts = S.activities(Program())
    ids = {a.scenario_id for a in acts}
    assert "healthy_baseline" not in ids
    assert len(acts) >= 40
    for a in acts:
        assert a.objectives, a.id
        assert a.gaps, a.id
        assert len(a.items) >= 3, a.id
        assert a.references and a.competencies["abms"], a.id
        assert a.designated_credits >= 0.5 and a.designated_credits * 4 == int(a.designated_credits * 4)
        assert not a.credit_available, "credit must stay off until a provider accredits the programme"
        if a.level == "team_crisis":
            assert "tm1" in {i.id for i in a.items}
            assert a.competencies["ipec"]


def test_items_sent_to_learners_carry_no_answers() -> None:
    a = S.activities(Program())[0]
    dumped = a.model_dump()
    assert all(set(i) == {"id", "stem", "options"} for i in dumped["items"])


def test_credit_rounds_down_to_quarter_hours() -> None:
    assert C.credit_hours(15 + C.OVERHEAD_MIN) == 0.75  # 50 min
    assert C.credit_hours(25 + C.OVERHEAD_MIN) == 1.0   # 60 min
    assert C.credit_hours(29 + C.OVERHEAD_MIN) == 1.0   # 64 min


def _accredited(**kw: object) -> Program:
    today = date.today()
    base = dict(
        accredited=True, provider_name="Example Accredited Provider", accreditation_statement="Accredited by ...",
        credit_offers=[CreditOffer(type="AMA_PRA_1", statement="designates ... a maximum of {credits} AMA PRA Category 1 Credit"),
                       CreditOffer(type="ANCC", statement="... contact hours")],
        release_date=today - timedelta(days=1), expiration_date=today + timedelta(days=365),
        people=[Person(name="Dr Planner", credentials="MD", role="planner", disclosed_on=today)],
        content_reviews={"preset_va_ecmo_lv_distension": ContentReview(reviewed_on=today, reviewed_by="Dr Planner")},
        min_case_minutes=0,
    )
    base.update(kw)
    return Program.model_validate(base)


def test_credit_needs_provider_dates_review_and_clean_disclosures() -> None:
    sid = "preset_va_ecmo_lv_distension"
    assert S.credit_status(_accredited(), sid)[0]
    assert not S.credit_status(_accredited(accredited=False), sid)[0]
    assert not S.credit_status(_accredited(), "preset_harlequin")[0]  # not reviewed
    assert not S.credit_status(_accredited(expiration_date=date.today()), sid)[0]
    unmitigated = Person(name="Dr X", disclosed_on=date.today(),
                         relationships=[FinancialRelationship(company="Device Co", nature="consultant")])
    p = _accredited(people=[unmitigated])
    assert not S.credit_status(p, sid)[0]
    assert "not yet mitigated" in S.disclosure_problems(p)[0]
    employee = Person(name="Dr Y", disclosed_on=date.today(), owner_or_employee_of_ineligible_company=True)
    assert any("may not control content" in m for m in S.disclosure_problems(_accredited(people=[employee])))


# ---------------------------------------------------------------- HTTP flow
@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path) -> Iterator[TestClient]:  # noqa: ANN001
    for k in ("REDIS_URL", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "CME_ADMIN_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SESSIONS_DIR", str(tmp_path))
    with TestClient(app) as c:
        app.state.sessions = None
        yield c


SID = "preset_va_ecmo_lv_distension"
AID = f"MCS-{SID}"
LEARNER = {"first_name": "Avery", "last_name": "Test", "email": "avery@example.org", "profession": "physician",
           "degree": "MD", "moc_boards": ["ABIM"], "board_ids": {"ABIM": "123456"}, "dob_month_day": "04-21",
           "moc_consent": True}


def _run_drill(client: TestClient, room: str) -> str:
    with client.websocket_connect(f"/ws/room/{room}?scenario={SID}") as ws:
        for _ in range(15):
            ws.receive_text()
        return client.post(f"/api/rooms/{room}/end").json()["session_id"]


def _answers(client: TestClient, correct: bool) -> dict[str, int]:
    act = client.get(f"/api/cme/activities/{AID}").json()
    return {i["id"]: (C.ITEMS_BY_ID[i["id"]].answer if correct else (C.ITEMS_BY_ID[i["id"]].answer + 1) % 4) for i in act["items"]}


def test_full_learner_flow_participation_then_accredited_claim(client: TestClient) -> None:
    prog = client.get("/api/cme/program").json()
    assert prog["program"]["accredited"] is False and "not yet been named" in prog["disclosure_summary"]
    # Test drills last seconds of patient time.
    client.put("/api/cme/admin/program", json=Program(min_case_minutes=0).model_dump(mode="json"))

    # MOC learner without consent is refused; with the identifiers PARS needs it is accepted.
    assert client.post("/api/cme/learners", json={**LEARNER, "moc_consent": False}).status_code == 422
    assert client.post("/api/cme/learners", json={**LEARNER, "board_ids": {}}).status_code == 422
    lr = client.post("/api/cme/learners", json=LEARNER).json()
    lid = lr["learner_id"]

    v = client.post("/api/cme/enrollments", json={"learner_id": lid, "activity_id": AID}).json()
    eid = v["enrollment"]["enrollment_id"]
    assert v["next_step"] == "front_matter" and v["credit_types"] == ["PARTICIPATION"]
    # Same activity again resumes the open enrollment.
    assert client.post("/api/cme/enrollments", json={"learner_id": lid, "activity_id": AID}).json()["enrollment"]["enrollment_id"] == eid
    # Another learner cannot see it.
    assert client.get(f"/api/cme/enrollments/{eid}", params={"learner_id": "x" * 22}).status_code == 404

    assert client.post(f"/api/cme/enrollments/{eid}/pretest", json={"learner_id": lid, "answers": {}}).status_code == 409
    client.post(f"/api/cme/enrollments/{eid}/acknowledge", json={"learner_id": lid})
    assert client.post(f"/api/cme/enrollments/{eid}/pretest", json={"learner_id": lid, "answers": {}}).status_code == 422
    v = client.post(f"/api/cme/enrollments/{eid}/pretest", json={"learner_id": lid, "answers": _answers(client, False)}).json()
    assert v["enrollment"]["pretest"]["score"] == 0 and v["answer_key"] is None and v["next_step"] == "case"

    session_id = _run_drill(client, "cme1")
    cands = client.get(f"/api/cme/enrollments/{eid}/sessions", params={"learner_id": lid}).json()
    assert [c["session_id"] for c in cands] == [session_id]
    v = client.post(f"/api/cme/enrollments/{eid}/session", json={"learner_id": lid, "session_id": session_id}).json()
    assert v["enrollment"]["debrief_score"] is not None and v["next_step"] == "posttest"

    client.post(f"/api/cme/enrollments/{eid}/open/posttest", json={"learner_id": lid})
    v = client.post(f"/api/cme/enrollments/{eid}/posttest", json={"learner_id": lid, "answers": _answers(client, True)}).json()
    assert v["enrollment"]["posttests"][0]["score"] == 1.0
    assert v["answer_key"] and v["answer_key"][0]["explanation"]

    n_obj = len(v["activity"]["objectives"])
    ev = {"objectives_met": [5] * n_obj, "relevance": 5, "quality": 4, "realism": 4, "debrief_value": 5,
          "free_of_commercial_bias": False, "bias_comment": "One device named often", "intends_to_change": "yes",
          "commitment_to_change": "Check pulse pressure every hour on VA-ECMO"}
    assert client.post(f"/api/cme/enrollments/{eid}/evaluation",
                       json={"learner_id": lid, "evaluation": {**ev, "objectives_met": [5]}}).status_code == 422
    v = client.post(f"/api/cme/enrollments/{eid}/evaluation", json={"learner_id": lid, "evaluation": ev}).json()
    assert v["next_step"] == "claim" and v["problems"] == []

    # Not accredited: only participation hours, never more than the time measured.
    assert client.post(f"/api/cme/enrollments/{eid}/claim", json={"learner_id": lid, "credit_type": "AMA_PRA_1", "credits": 0.25,
                                                                  "attest": True}).status_code == 422
    cap = v["max_credits"]["PARTICIPATION"]
    assert cap < v["activity"]["designated_credits"]  # a test run takes seconds, not an hour

    # The provider accredits the programme: credit types open, still capped by measured time.
    client.put("/api/cme/admin/program", json=_accredited(moc_boards=["ABIM"], pars_activity_id="PARS-1").model_dump(mode="json"))
    v = client.get(f"/api/cme/enrollments/{eid}", params={"learner_id": lid}).json()
    assert v["credit_types"] == ["AMA_PRA_1", "PARTICIPATION"]
    store = S.CMEStore()
    e = store.enrollment(eid)
    e.active_seconds = 50 * 60  # simulate the learner's real time on task
    store.save_enrollment(e)
    v = client.get(f"/api/cme/enrollments/{eid}", params={"learner_id": lid}).json()
    cap = v["max_credits"]["AMA_PRA_1"]
    assert 0.75 <= cap <= v["activity"]["designated_credits"]
    assert client.post(f"/api/cme/enrollments/{eid}/claim", json={"learner_id": lid, "credit_type": "AMA_PRA_1",
                                                                  "credits": cap + 0.25, "attest": True}).status_code == 422
    assert client.post(f"/api/cme/enrollments/{eid}/claim", json={"learner_id": lid, "credit_type": "AMA_PRA_1",
                                                                  "credits": cap, "attest": False}).status_code == 422
    v = client.post(f"/api/cme/enrollments/{eid}/claim", json={"learner_id": lid, "credit_type": "AMA_PRA_1",
                                                               "credits": cap, "attest": True}).json()
    cert_id = v["enrollment"]["claim"]["certificate_id"]

    cert = client.get(f"/api/cme/certificates/{cert_id}").json()
    assert cert["learner_name"] == "Avery Test" and cert["credits"] == cap and cert["moc_boards"] == ["ABIM"]
    assert "AMA PRA Category 1" in cert["credit_statement"]
    assert f"maximum of {v['activity']['designated_credits']:g} AMA" in cert["credit_statement"]
    assert client.get("/api/cme/certificates/NOPE").status_code == 404

    rows = list(csv.DictReader(io.StringIO(client.get("/api/cme/admin/pars.csv").text)))
    assert rows == [rows[0]] and rows[0]["board"] == "ABIM" and rows[0]["board_id"] == "123456"
    assert (rows[0]["dob_month"], rows[0]["dob_day"]) == ("04", "21") and rows[0]["pars_activity_id"] == "PARS-1"
    comp = list(csv.DictReader(io.StringIO(client.get("/api/cme/admin/completions.csv").text)))
    assert comp[0]["certificate_id"] == cert_id and comp[0]["bias_reported"] == "True"

    out = client.get("/api/cme/admin/outcomes").json()
    a = next(x for x in out["activities"] if x["activity_id"] == AID)
    assert a["pre_mean"] == 0 and a["post_mean"] == 1.0 and a["knowledge_change"] == 1.0
    assert a["evaluation"]["bias_reports"] == ["One device named often"]
    assert a["evaluation"]["commitments"] == ["Check pulse pressure every hour on VA-ECMO"]

    tr = client.get(f"/api/cme/learners/{lid}/transcript").json()
    assert tr[0]["next_step"] == "complete"
    assert client.post(f"/api/cme/enrollments/{eid}/followup",
                       json={"learner_id": lid, "followup": {"implemented": "partly"}}).json()["enrollment"]["followup"]


def test_session_from_before_the_pretest_cannot_be_linked(client: TestClient) -> None:
    old = _run_drill(client, "cme-old")
    lid = client.post("/api/cme/learners", json={**LEARNER, "moc_boards": [], "moc_consent": False}).json()["learner_id"]
    eid = client.post("/api/cme/enrollments", json={"learner_id": lid, "activity_id": AID}).json()["enrollment"]["enrollment_id"]
    client.post(f"/api/cme/enrollments/{eid}/acknowledge", json={"learner_id": lid})
    client.post(f"/api/cme/enrollments/{eid}/pretest", json={"learner_id": lid, "answers": _answers(client, True)})
    assert client.get(f"/api/cme/enrollments/{eid}/sessions", params={"learner_id": lid}).json() == []
    r = client.post(f"/api/cme/enrollments/{eid}/session", json={"learner_id": lid, "session_id": old})
    assert r.status_code == 422


def test_admin_token_and_readiness(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    ready = {r["key"]: r for r in client.get("/api/cme/admin/readiness").json()}
    assert ready["objectives"]["done"] and not ready["accredited"]["done"] and ready["accredited"]["owner"] == "provider"
    audit = client.get("/api/cme/admin/audit").json()
    # Generic device names only in learner-facing text (Ronny's CME decision).
    assert audit and all(row["trade_names"] == [] for row in audit), [r for r in audit if r["trade_names"]]
    monkeypatch.setenv("CME_ADMIN_TOKEN", "s3cret")
    assert client.get("/api/cme/admin/readiness").status_code == 401
    assert client.get("/api/cme/admin/readiness", headers={"X-CME-Admin": "s3cret"}).status_code == 200
    review = {"reviewed_on": date.today().isoformat(), "reviewed_by": "Dr Planner"}
    assert client.put(f"/api/cme/admin/reviews/{SID}", json=review, headers={"X-CME-Admin": "s3cret"}).status_code == 200
    assert client.put("/api/cme/admin/reviews/nope", json=review, headers={"X-CME-Admin": "s3cret"}).status_code == 404
    act = client.get(f"/api/cme/activities/{AID}").json()
    assert act["review"]["reviewed_by"] == "Dr Planner"


def test_disclosure_summary_names_companies_and_mitigation() -> None:
    from app.cme.api import disclosure_summary

    p = Program(people=[
        Person(name="Dr A", credentials="MD", relationships=[FinancialRelationship(company="Pump Co", nature="consultant", mitigated=True)]),
        Person(name="Dr B", credentials="DO"),
    ])
    s = disclosure_summary(p)
    assert "Dr A (MD)" in s and "Pump Co (consultant)" in s and "Dr B" in s and "mitigated" in s
    assert "None of the planners" in disclosure_summary(Program(people=[Person(name="Dr B")]))


def test_items_stay_on_the_case_devices() -> None:
    """A microaxial pump suction drill must not quiz on durable LVADs or LA-FA pumps."""
    from app.engine.scenario_loader import scenario_catalog

    s = next(c for c in scenario_catalog() if c["id"] == "preset_impella_suction")
    items = C.select_items(s["id"], s["topics"], s["device_families"], s["level"])
    assert len(items) >= 4
    assert all(C.item_devices(i) <= set(s["device_families"]) for i in items)
