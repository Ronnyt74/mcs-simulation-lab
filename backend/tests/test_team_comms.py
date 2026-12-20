"""Human-to-human team communication: roster, directed orders with read-back, callouts, team
chat / voice lines, WebRTC signalling relay, and the team-communication debrief."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.ai.debriefer import deterministic_report, to_markdown
from app.ai.team_debrief import team_comms_report
from app.engine.sim_runner import SimRunner
from app.main import app
from app.models.team import Callout, CalloutAck, Chat, Hello, OrderUpdate, SendOrder, Talking, VoiceLine

SCENARIO = "ecpella_shock"


def _drain(q: asyncio.Queue[str]) -> list[dict]:
    out = []
    while not q.empty():
        out.append(json.loads(q.get_nowait()))
    return out


def _last_state(q: asyncio.Queue[str]) -> dict:
    states = [m for m in _drain(q) if m["type"] == "team_state"]
    assert states, "no team_state broadcast"
    return states[-1]


def _room_with_two() -> tuple[SimRunner, str, str, asyncio.Queue[str], asyncio.Queue[str]]:
    room = SimRunner("team-test", SCENARIO)
    qa, qb = room.subscribe(), room.subscribe()
    a, b = room.team.connect(qa), room.team.connect(qb)
    asyncio.run(room.team.handle(a, Hello(name="Dr Lee", role="attending")))
    asyncio.run(room.team.handle(b, Hello(name="Sam", role="resident")))
    return room, a, b, qa, qb


def _advance(room: SimRunner, seconds: float) -> None:
    for _ in range(int(round(seconds * 30))):
        room.tick()


def test_roster_shows_everyone_with_roles_and_resident_is_a_role() -> None:
    room, a, b, qa, qb = _room_with_two()
    state = _last_state(qb)
    assert state["you"] == b
    assert {(m["name"], m["role"]) for m in state["members"]} == {("Dr Lee", "attending"), ("Sam", "resident")}
    joins = [e.text for e in room.timeline if e.channel == "team"]
    assert "Sam (Resident) joined the room." in joins

    asyncio.run(room.team.handle(b, Talking(on=True, target="member", to_member=a)))
    talker = next(m for m in _last_state(qa)["members"] if m["member_id"] == b)
    assert talker["talking"] and talker["talk_to"] == a

    asyncio.run(room.team.handle(b, Hello(name="Sam", role="fellow")))
    assert room.timeline[-1].text == "Sam is now Fellow."
    asyncio.run(room.team.disconnect(a))
    state = _last_state(qb)
    assert [m["name"] for m in state["members"]] == ["Sam"]
    assert room.timeline[-1].text == "Dr Lee (Attending) left the room."


def test_directed_order_closed_loop_and_latencies() -> None:
    room, a, b, qa, qb = _room_with_two()
    oid = asyncio.run(room.team.handle(a, SendOrder(to_member=b, text="Microaxial pump to P6")))
    entry = room.timeline[-1]
    assert entry.kind == "team_order" and entry.to is not None and entry.to.name == "Sam" and entry.ref == oid
    assert _last_state(qb)["orders"][0]["status"] == "sent"

    with pytest.raises(ValueError, match="Only the person"):
        asyncio.run(room.team.handle(a, OrderUpdate(order_id=oid, status="acknowledged")))
    with pytest.raises(ValueError, match="not to yourself"):
        asyncio.run(room.team.handle(a, SendOrder(to_member=a, text="x")))

    _advance(room, 4)
    asyncio.run(room.team.handle(b, OrderUpdate(order_id=oid, status="acknowledged")))
    _advance(room, 20)
    asyncio.run(room.team.handle(b, OrderUpdate(order_id=oid, status="done")))
    order = room.team.orders[0]
    assert order.acknowledged_s == pytest.approx(4.0, abs=0.05)
    assert order.done_s == pytest.approx(24.0, abs=0.05)
    assert room.timeline[-1].kind == "team_status" and room.timeline[-1].text == "Done: Microaxial pump to P6"
    assert room.timeline[-1].to is not None and room.timeline[-1].to.name == "Dr Lee"
    with pytest.raises(ValueError, match="already closed"):
        asyncio.run(room.team.handle(b, OrderUpdate(order_id=oid, status="unable")))

    # "Can't do" with a reason closes the loop too, and counts as the acknowledgement
    o2 = asyncio.run(room.team.handle(a, SendOrder(to_member=b, text="Draw an ABG")))
    asyncio.run(room.team.handle(b, OrderUpdate(order_id=o2, status="unable", note="no arterial line")))
    assert room.timeline[-1].text == "Can't do: Draw an ABG (no arterial line)"
    assert room.team.orders[1].acknowledged_s is not None


def test_callouts_need_a_teammate_and_first_answer_wins() -> None:
    room, a, b, qa, qb = _room_with_two()
    cid = asyncio.run(room.team.handle(b, Callout(code="suction")))
    assert room.timeline[-1].kind == "team_callout" and room.timeline[-1].text == "Suction alarm"
    with pytest.raises(ValueError, match="teammate"):
        asyncio.run(room.team.handle(b, CalloutAck(callout_id=cid)))
    _advance(room, 3)
    asyncio.run(room.team.handle(a, CalloutAck(callout_id=cid)))
    assert room.timeline[-1].text == "On it: Suction alarm"
    assert room.team.callouts[0].answered_by is not None and room.team.callouts[0].answered_by.name == "Dr Lee"
    with pytest.raises(ValueError, match="already on it"):
        asyncio.run(room.team.handle(a, CalloutAck(callout_id=cid)))


def test_chat_and_voice_lines_are_logged_with_addressee() -> None:
    room, a, b, *_ = _room_with_two()
    asyncio.run(room.team.handle(a, Chat(text="Get the TEE probe")))
    assert room.timeline[-1].kind == "chat" and room.timeline[-1].to is None
    asyncio.run(room.team.handle(b, VoiceLine(text="PCWP is 28", target="member", to_member=a)))
    e = room.timeline[-1]
    assert e.kind == "speech" and e.channel == "team" and e.to is not None and e.to.name == "Dr Lee"
    with pytest.raises(ValueError, match="hello"):
        asyncio.run(room.team.handle("nobody", Chat(text="hi")))


def test_restart_clears_orders_but_keeps_the_people() -> None:
    room, a, b, qa, qb = _room_with_two()
    asyncio.run(room.team.handle(a, SendOrder(to_member=b, text="Bolus 250")))
    asyncio.run(room.restart())
    assert room.team.orders == [] and len(room.team.members) == 2
    assert _last_state(qa)["orders"] == []


def _session_with_team(ack_after: float | None, callout_answer_after: float | None = 3.0) -> dict:
    room, a, b, *_ = _room_with_two()
    oid = asyncio.run(room.team.handle(a, SendOrder(to_member=b, text="Microaxial pump to P6")))
    cid = asyncio.run(room.team.handle(b, Callout(code="map_low")))
    if ack_after is not None:
        _advance(room, ack_after)
        asyncio.run(room.team.handle(b, OrderUpdate(order_id=oid, status="acknowledged")))
    if callout_answer_after is not None:
        _advance(room, callout_answer_after)
        asyncio.run(room.team.handle(a, CalloutAck(callout_id=cid)))
    asyncio.run(room.team.handle(a, Chat(text="Echo please")))
    _advance(room, 2)
    return room.end_session()


def test_team_debrief_metrics_and_crm_score() -> None:
    good = _session_with_team(ack_after=5)
    tc = team_comms_report(good)
    assert tc is not None
    assert (tc.orders_sent, tc.orders_acknowledged, tc.late_acks, tc.callouts_answered, tc.chat_messages) == (1, 1, 0, 1, 1)
    assert tc.median_ack_s == pytest.approx(5.0, abs=0.1)
    sam = next(p for p in tc.participants if p.name == "Sam")
    assert sam.role == "Resident" and sam.orders_received == 1 and sam.acknowledged == 1 and sam.callouts_raised == 1
    assert tc.score == 1.0

    bad = _session_with_team(ack_after=None, callout_answer_after=None)
    tb = team_comms_report(bad)
    assert tb is not None and tb.score == 0.0
    assert tb.unanswered and "never acknowledged" in tb.unanswered[0] and tb.unanswered_callouts

    crm = "Crisis Resource Management & Closed-Loop Communication"
    good_report, bad_report = deterministic_report(good), deterministic_report(bad)
    crm_score = lambda r: next(d.score for d in r.domains if d.domain == crm)  # noqa: E731
    assert crm_score(good_report) > crm_score(bad_report)
    assert good_report.team_comms is not None and "directed order" in good_report.team_summary
    md = to_markdown(bad_report, bad)
    assert "## Team communication (person to person)" in md and "never acknowledged" in md


def test_single_player_session_has_no_team_section() -> None:
    room = SimRunner("solo", SCENARIO)
    room.team.connect(room.subscribe())
    _advance(room, 1)
    assert deterministic_report(room.end_session()).team_comms is None


# ------------------------------------------------------------------ WebSocket integration
@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.delenv("REDIS_URL", raising=False)
    with TestClient(app) as c:
        yield c


def _until(ws, pred, limit: int = 400) -> dict:
    for _ in range(limit):
        msg = json.loads(ws.receive_text())
        if pred(msg):
            return msg
    raise AssertionError("expected message not received")


def test_two_browsers_see_each_other_and_relay_webrtc_signals(client: TestClient) -> None:
    url = f"/ws/room/team-ws?scenario={SCENARIO}"
    with client.websocket_connect(url) as wa, client.websocket_connect(url) as wb:
        wa.send_text(json.dumps({"request_id": "h1", "team": {"type": "hello", "name": "Dr Lee", "role": "attending"}}))
        wb.send_text(json.dumps({"request_id": "h2", "team": {"type": "hello", "name": "Sam", "role": "resident"}}))
        state = _until(wa, lambda m: m["type"] == "team_state" and len(m["members"]) == 2)
        me = state["you"]
        other = next(m["member_id"] for m in state["members"] if m["member_id"] != me)

        wa.send_text(json.dumps({"team": {"type": "rtc", "to_member": other, "data": {"sdp": "offer"}}}))
        relay = _until(wb, lambda m: m["type"] == "rtc")
        assert relay == {"type": "rtc", "from_member": me, "data": {"sdp": "offer"}}

        wa.send_text(json.dumps({"request_id": "o1", "team": {"type": "order", "to_member": other, "text": "Check the purge"}}))
        ack = _until(wa, lambda m: m["type"] == "team_ack")
        assert ack["action"] == "order" and ack["ref"]
        line = _until(wb, lambda m: m["type"] == "timeline" and m["entry"]["kind"] == "team_order")
        assert line["entry"]["to"]["name"] == "Sam" and line["entry"]["channel"] == "team"

        wa.send_text(json.dumps({"request_id": "bad", "team": {"type": "order", "to_member": "ghost", "text": "x"}}))
        err = _until(wa, lambda m: m["type"] == "error")
        assert err["request_id"] == "bad" and "not in this room" in err["detail"]


def test_livekit_token_accepts_resident_and_member_identity(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIVEKIT_URL", "wss://example.invalid")
    monkeypatch.setenv("LIVEKIT_API_KEY", "key")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "secret-secret-secret-secret-secret")
    r = client.post("/api/livekit/token", json={"room_id": "r1", "role": "resident", "name": "Sam", "member_id": "mabc123"})
    assert r.status_code == 200
    body = r.json()
    assert body["mode"] == "livekit" and body["identity"] == "mabc123"
