"""Case controls: pause freezes the patient clock for the room, resume continues, restart starts over."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.delenv("REDIS_URL", raising=False)
    with TestClient(app) as c:
        yield c


def _next(ws, kind: str, limit: int = 400) -> dict:
    for _ in range(limit):
        msg = json.loads(ws.receive_text())
        if msg["type"] == kind:
            return msg
    raise AssertionError(f"no {kind} message")


def test_pause_resume_and_restart(client: TestClient) -> None:
    with client.websocket_connect("/ws/room/ctl?scenario=ecpella_shock") as ws:
        assert _next(ws, "welcome")["paused"] is False
        for _ in range(20):
            _next(ws, "tick")
        assert client.post("/api/rooms/ctl/pause", json={"paused": True}).json() == {"paused": True}
        assert _next(ws, "room_state")["paused"] is True
        t0 = client.get("/api/rooms/ctl").json()["tick"]
        time.sleep(0.4)
        assert client.get("/api/rooms/ctl").json()["tick"] == t0  # clock frozen
        ws.send_text(json.dumps({"request_id": "x", "command": {"type": "give_volume", "ml": 250}}))
        err = _next(ws, "error")
        assert "paused" in err["detail"]
        client.post("/api/rooms/ctl/pause", json={"paused": False})
        assert _next(ws, "room_state")["paused"] is False
        tick = _next(ws, "tick")["tick"]
        assert tick > t0
        assert client.post("/api/rooms/ctl/restart", json={}).json()["restarted"] is True
        welcome = _next(ws, "welcome")
        assert welcome["tick"] == 0 and welcome["paused"] is False
        assert any("restarted" in e["text"] for e in welcome["timeline"])
        assert _next(ws, "tick")["tick"] < 30  # new run from T+00:00
