"""Ripping sessions: thin pass-through to the ripper's API.

The ripper owns the rules (which settings a kind may change, name clashes),
so its status code and message are handed to the dashboard as they are.
"""

from fastapi import APIRouter, HTTPException

from backend.models.session import (
    SessionCreateRequest,
    SessionDeleteResult,
    SessionOptions,
    SessionSchema,
    SessionUpdateRequest,
)
from backend.services import arm_client

router = APIRouter(prefix="/api", tags=["sessions"])

_UNREACHABLE = "ARM is unreachable"
_ERRORS = {
    400: {"description": "The session is not valid"},
    404: {"description": "Session not found"},
    409: {"description": "A session with that name already exists"},
    502: {"description": _UNREACHABLE},
}


def _unwrap(result):
    """Hand back the ripper's body, or raise with its status and message."""
    if result is None:
        raise HTTPException(status_code=502, detail=_UNREACHABLE)
    status, body = result
    if status >= 400:
        detail = None
        if isinstance(body, dict):
            detail = body.get("error") or body.get("detail")
        raise HTTPException(status_code=status, detail=detail or f"ARM returned HTTP {status}")
    return body


@router.get("/sessions", response_model=list[SessionSchema], responses={502: _ERRORS[502]})
async def list_sessions():
    body = _unwrap(await arm_client.request_with_status("GET", "/api/v1/sessions"))
    return body.get("sessions") or []


@router.get("/sessions/options", response_model=SessionOptions, responses={502: _ERRORS[502]})
async def session_options():
    """The kinds of session and the settings each kind may change."""
    return _unwrap(await arm_client.request_with_status("GET", "/api/v1/sessions/options"))


@router.post("/sessions", response_model=SessionSchema, responses=_ERRORS)
async def create_session(body: SessionCreateRequest):
    result = _unwrap(await arm_client.request_with_status(
        "POST", "/api/v1/sessions", json=body.model_dump()))
    return result["session"]


@router.patch("/sessions/{session_id}", response_model=SessionSchema, responses=_ERRORS)
async def update_session(session_id: int, body: SessionUpdateRequest):
    data = body.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields to update")
    result = _unwrap(await arm_client.request_with_status(
        "PATCH", f"/api/v1/sessions/{session_id}", json=data))
    return result["session"]


@router.delete("/sessions/{session_id}", response_model=SessionDeleteResult, responses=_ERRORS)
async def delete_session(session_id: int):
    """Delete a session. Drives set to it go back to ripping automatically."""
    return _unwrap(await arm_client.request_with_status("DELETE", f"/api/v1/sessions/{session_id}"))
