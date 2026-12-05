"""FastAPI entrypoint.

Step 1 exposes only a health check and read-only scenario listing so the
container can start under docker-compose. The WebSocket room manager and 30 Hz
telemetry broadcaster arrive in Step 2.
"""

from __future__ import annotations

from fastapi import FastAPI

from app.scenarios.loader import list_scenarios, load_scenario

app = FastAPI(title="MCS Simulation Lab", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "engine": "lumped-parameter"}


@app.get("/scenarios")
def scenarios() -> list[dict[str, str]]:
    return [{"id": s, "title": load_scenario(s).title} for s in list_scenarios()]
