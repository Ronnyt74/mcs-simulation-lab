import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def test_health_and_scenarios() -> None:
    client = TestClient(app)
    assert client.get("/health").json()["status"] == "ok"
    assert len(client.get("/scenarios").json()) >= 7
