"""Temporary probe. Proves FastAPI reads the Flask login cookie."""

from fastapi import APIRouter, Depends

from ._common import JmsJSONResponse, flask_session, role_of

router = APIRouter()


@router.get("/api/_fastapi_whoami", response_class=JmsJSONResponse)
def whoami(sess: dict = Depends(flask_session)):
    return {
        "served_by": "fastapi",
        "logged_in": bool(sess.get("user_id")),
        "user_id": sess.get("user_id"),
        "username": sess.get("username"),
        "role": role_of(sess),
        "session_keys": sorted(sess.keys()),
    }
