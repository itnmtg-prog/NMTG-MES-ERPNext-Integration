"""
OEE Summary - FastAPI half.

These routes call the SAME core functions the Flask blueprint calls, so
there is exactly one copy of the SQL. jms_ctx carries the session dict
and the query string into the module's existing helpers, which is why
_parse_dates, _optional_filters and _access_role work unchanged here.
"""

from fastapi import APIRouter, Depends, Request

from routes.oee_machine_summary import (
    filters_core_v1,
    flat_core_v1,
    jms_ctx,
)

from ._common import JmsJSONResponse, flask_session

router = APIRouter(
    prefix="/api/oee-machine-summary",
    tags=["OEE Summary"],
)


def _run(core, sess, request):
    """Run a core with the Flask-shaped context it expects."""
    token = jms_ctx.set((sess, dict(request.query_params)))
    try:
        return core()
    finally:
        jms_ctx.reset(token)


@router.get("/filters")
def filters(
    request: Request,
    sess: dict = Depends(flask_session),
):
    payload, status = _run(filters_core_v1, sess, request)
    return JmsJSONResponse(content=payload, status_code=status)


@router.get("/flat")
def flat(
    request: Request,
    sess: dict = Depends(flask_session),
):
    payload, status = _run(flat_core_v1, sess, request)
    return JmsJSONResponse(content=payload, status_code=status)
