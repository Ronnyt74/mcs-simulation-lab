"""LiveKit access tokens (HS256 JWT) without the LiveKit SDK.

The backend only signs tokens, so it does not need ``livekit-api``. The claim layout
matches ``livekit.api.AccessToken`` (``video`` grants, ``roomConfig.agents`` for
explicit agent dispatch), so a browser that joins ``room_{room_id}`` also dispatches
the AI care-team worker into that room.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass

AGENT_NAME_DEFAULT = "mcs-care-team"
TOKEN_TTL_S = 6 * 3600


@dataclass(frozen=True)
class LiveKitConfig:
    url: str
    api_key: str
    api_secret: str
    agent_name: str = AGENT_NAME_DEFAULT


def livekit_config() -> LiveKitConfig | None:
    url = os.environ.get("LIVEKIT_URL", "").strip()
    key = os.environ.get("LIVEKIT_API_KEY", "").strip()
    secret = os.environ.get("LIVEKIT_API_SECRET", "").strip()
    if not (url and key and secret):
        return None
    return LiveKitConfig(url, key, secret, os.environ.get("LIVEKIT_AGENT_NAME", AGENT_NAME_DEFAULT))


def livekit_room_name(room_id: str) -> str:
    return f"room_{room_id}"


def llm_provider() -> str | None:
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        return "gemini"
    return None


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def sign_jwt(claims: dict, secret: str) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    signing_input = f"{_b64(json.dumps(header, separators=(',', ':')).encode())}.{_b64(json.dumps(claims, separators=(',', ':')).encode())}"
    sig = hmac.new(secret.encode(), signing_input.encode(), hashlib.sha256).digest()
    return f"{signing_input}.{_b64(sig)}"


def make_participant_token(
    cfg: LiveKitConfig,
    *,
    identity: str,
    name: str,
    room: str,
    metadata: dict,
    dispatch_metadata: dict | None = None,
    now: float | None = None,
) -> str:
    t = int(now if now is not None else time.time())
    claims: dict = {
        "iss": cfg.api_key,
        "sub": identity,
        "nbf": t,
        "exp": t + TOKEN_TTL_S,
        "name": name,
        "metadata": json.dumps(metadata),
        "attributes": {k: str(v) for k, v in metadata.items()},
        "video": {
            "roomJoin": True,
            "room": room,
            "canPublish": True,
            "canSubscribe": True,
            "canPublishData": True,
        },
    }
    if dispatch_metadata is not None:
        claims["roomConfig"] = {"agents": [{"agentName": cfg.agent_name, "metadata": json.dumps(dispatch_metadata)}]}
    return sign_jwt(claims, cfg.api_secret)
