"""
Shared plumbing for the FastAPI half of JMS.

Two jobs:

1. Read the Flask login cookie, so a user logged in through the existing
   Flask auth is recognised by migrated routes with no second login.

2. Serialise JSON exactly the way routes/oee_machine_summary.py does,
   with json.dumps(..., default=str). The Vue frontend parses that
   format today. Anything else silently changes dates and Decimals.
"""

import hashlib
import json
import os

from fastapi import Request
from fastapi.responses import JSONResponse
from flask.sessions import TaggedJSONSerializer
from itsdangerous import URLSafeTimedSerializer


class JmsJSONResponse(JSONResponse):
    """Byte-identical output to the module's own _jsonify helper."""

    media_type = "application/json; charset=utf-8"

    def render(self, content) -> bytes:
        return json.dumps(
            content,
            ensure_ascii=False,
            default=str,
        ).encode("utf-8")


_serializer = None


def _get_serializer():
    global _serializer

    if _serializer is None:
        _serializer = URLSafeTimedSerializer(
            os.environ["FLASK_SECRET_KEY"],
            salt="cookie-session",
            serializer=TaggedJSONSerializer(),
            signer_kwargs={
                "key_derivation": "hmac",
                "digest_method": hashlib.sha1,
            },
        )

    return _serializer


def flask_session(request: Request) -> dict:
    """FastAPI dependency. Returns the same dict Flask's session holds."""

    raw = request.cookies.get("session")

    if not raw:
        return {}

    try:
        return _get_serializer().loads(raw) or {}
    except Exception:
        return {}


def role_of(sess: dict) -> str:
    return (sess.get("role") or "").strip().lower()


OEE_ROLES = ("admin", "supervisor", "operator", "plant_head")
