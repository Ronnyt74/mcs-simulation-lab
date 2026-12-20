"""WebSocket integration: /ws/room/{room_id} streams 30 Hz ticks and accepts commands.
Redis Pub/Sub publishing is tested against a real redis-server when one is installed."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import app
from app.models.telemetry import CommandAck, CommandError, RoomWelcome, SimTick


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.delenv("REDIS_URL", raising=False)
    with TestClient(app) as c:
        yield c


def _next(ws, kind: str, limit: int = 200) -> dict:
    for _ in range(limit):
        msg = json.loads(ws.receive_text())
        if msg["type"] == kind:
            return msg
    raise AssertionError(f"no {kind} message")


def _command(ws, request_id: str, **command) -> dict:
    ws.send_text(json.dumps({"request_id": request_id, "command": command}))
    for _ in range(200):
        msg = json.loads(ws.receive_text())
        if msg["type"] in ("ack", "error") and msg["request_id"] == request_id:
            return msg
    raise AssertionError("no reply")


def test_server_health_and_scenarios(client: TestClient) -> None:
    assert client.get("/health").json()["status"] == "ok"
    ids = {s["id"] for s in client.get("/scenarios").json()}
    assert "ecpella_shock" in ids


def test_room_streams_ticks_at_30hz(client: TestClient) -> None:
    with client.websocket_connect("/ws/room/r1?scenario=ecpella_shock") as ws:
        welcome = RoomWelcome.model_validate_json(ws.receive_text())
        assert welcome.scenario_id == "ecpella_shock" and welcome.tick_hz == 30
        first = SimTick.model_validate(_next(ws, "tick"))
        start = time.monotonic()
        for _ in range(30):
            last = SimTick.model_validate(_next(ws, "tick"))
        elapsed = time.monotonic() - start
    assert last.tick == first.tick + 30
    assert 0.7 < elapsed < 1.6  # paced to wall clock
    f = last.frame
    assert f.vitals is not None and f.ecmo is not None
    assert f.ecmo.rpm == 3800
    assert len(f.waveforms.ecg) >= 3 and len(f.waveforms.abp) >= 3


def test_commands_mutate_state_in_real_time(client: TestClient) -> None:
    with client.websocket_connect("/ws/room/r2") as ws:
        _next(ws, "tick")
        ack = CommandAck.model_validate(_command(ws, "a1", type="set_ecmo", rpm=3200, sweep_lpm=4.5, fio2=0.8))
        assert ack.command_type == "set_ecmo"
        tick = SimTick.model_validate(_next(ws, "tick"))
        assert tick.tick > ack.applied_at_tick
        assert (tick.frame.ecmo.rpm, tick.frame.ecmo.sweep_lpm, tick.frame.ecmo.fio2) == (3200, 4.5, 0.8)

        assert _command(ws, "a2", type="insert_impella", model="CP", p_level=2)["type"] == "ack"
        assert _command(ws, "a3", type="set_impella", p_level=7)["type"] == "ack"
        assert _command(ws, "a4", type="set_impella", position="too_deep")["type"] == "ack"
        assert _command(ws, "a5", type="set_impella_purge", action="flush")["type"] == "ack"
        assert _command(ws, "a6", type="set_impella_purge", dextrose_percent=10)["type"] == "ack"
        assert _command(ws, "a7", type="administer_bolus", fluid="crystalloid", ml=500)["type"] == "ack"
        assert _command(ws, "a8", type="set_infusion", drug="norepinephrine", rate_mcg_kg_min=0.1)["type"] == "ack"
        assert _command(ws, "a9", type="set_infusion", drug="dobutamine", rate_mcg_kg_min=5)["type"] == "ack"
        f = SimTick.model_validate(_next(ws, "tick")).frame
        assert f.impella is not None and f.impella.p_level == 7 and f.impella.position == "too_deep"
        assert f.impella.purge_dextrose_percent == 10
        assert f.infusions == {"norepinephrine": 0.1, "dobutamine": 5}


def test_invalid_commands_return_errors_and_room_keeps_running(client: TestClient) -> None:
    with client.websocket_connect("/ws/room/r3") as ws:
        err = CommandError.model_validate(_command(ws, "e1", type="set_impella", p_level=12))
        assert "p_level" in err.detail
        err = CommandError.model_validate(_command(ws, "e2", type="set_impella", p_level=3))
        assert "No microaxial pump" in err.detail
        err = CommandError.model_validate(_command(ws, "e3", type="set_infusion", drug="norepinephrine", rate_mcg_kg_min=4))
        assert "rate" in err.detail
        ws.send_text("not json")
        assert _next(ws, "error")["request_id"] is None
        _next(ws, "tick")


def test_clients_in_same_room_share_one_simulation(client: TestClient) -> None:
    with client.websocket_connect("/ws/room/shared") as a, client.websocket_connect("/ws/room/shared") as b:
        _next(a, "tick")
        _next(b, "tick")
        assert _command(a, "x", type="set_ecmo", rpm=3333)["type"] == "ack"
        tick_b = SimTick.model_validate(_next(b, "tick"))
        for _ in range(3):
            tick_b = SimTick.model_validate(_next(b, "tick"))
        assert tick_b.frame.ecmo.rpm == 3333


def test_unknown_scenario_is_rejected(client: TestClient) -> None:
    with client.websocket_connect("/ws/room/bad?scenario=nope") as ws:
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_text()
    assert exc.value.code == 4404


# ---------------------------------------------------------------- Redis
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def redis_url() -> Iterator[str]:
    if shutil.which("redis-server") is None:
        pytest.skip("redis-server not installed")
    port = _free_port()
    proc = subprocess.Popen(
        ["redis-server", "--port", str(port), "--save", "", "--appendonly", "no"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        import redis

        r = redis.Redis(port=port)
        for _ in range(50):
            try:
                r.ping()
                break
            except redis.ConnectionError:
                time.sleep(0.05)
        yield f"redis://127.0.0.1:{port}/0"
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_ticks_and_commands_published_to_redis(monkeypatch: pytest.MonkeyPatch, redis_url: str) -> None:
    import redis

    sub = redis.Redis.from_url(redis_url).pubsub()
    sub.subscribe("mcs:room:rr:tick", "mcs:room:rr:events")
    monkeypatch.setenv("REDIS_URL", redis_url)
    with TestClient(app) as c, c.websocket_connect("/ws/room/rr") as ws:
        _next(ws, "tick")
        assert _command(ws, "r1", type="set_ecmo", rpm=3600)["type"] == "ack"
        got: dict[str, list[bytes]] = {"tick": [], "events": []}
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and (len(got["tick"]) < 5 or not got["events"]):
            m = sub.get_message(timeout=0.5)
            if m and m["type"] == "message":
                got[m["channel"].decode().rsplit(":", 1)[1]].append(m["data"])
    assert len(got["tick"]) >= 5
    SimTick.model_validate_json(got["tick"][-1])
    event = json.loads(got["events"][0])
    assert event["command"] == {"type": "set_ecmo", "rpm": 3600.0, "sweep_lpm": None, "fio2": None, "clamped": None, "venous_return_fraction": None}


def test_draw_abg_returns_the_sampled_gas_in_the_ack(client: TestClient) -> None:
    with client.websocket_connect("/ws/room/abg?scenario=preset_harlequin") as ws:
        _next(ws, "welcome")
        reply = _command(ws, "g1", type="draw_abg", site="right_radial")
        assert reply["type"] == "ack" and reply["command_type"] == "draw_abg"
        gas = reply["result"]
        assert gas["site"] == "right_radial"
        assert set(gas) >= {"ph", "paco2", "pao2", "hco3", "lactate", "base_excess"}
        tick = _next(ws, "tick")
        assert tick["frame"]["ventilator"]["fio2"] == 0.6
        assert len(tick["frame"]["waveforms"]["lv_volume"]) > 0
