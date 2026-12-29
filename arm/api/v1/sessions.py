"""API v1: ripping sessions, the named profiles a drive can be set to."""
import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from arm.api.session_cleanup import SessionCleanupRoute
from arm.database import db
from arm.models.rip_session import RipSession
from arm.models.system_drives import SystemDrives
from arm.services import sessions as svc_sessions

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["sessions"], route_class=SessionCleanupRoute)

_NOT_FOUND = "Session not found"


def _error(message: str, status: int):
    return JSONResponse({"success": False, "error": message}, status_code=status)


def _session_dict(session, drive_counts=None):
    data = session.as_dict()
    data["kind_label"] = svc_sessions.KINDS.get(session.kind, {}).get("label", session.kind)
    if drive_counts is not None:
        data["drive_count"] = drive_counts.get(session.id, 0)
    return data


def _drive_counts() -> dict:
    counts = {}
    for drive in SystemDrives.query.filter(SystemDrives.session_id.isnot(None)).all():
        counts[drive.session_id] = counts.get(drive.session_id, 0) + 1
    return counts


def _name_taken(name: str, except_id=None) -> bool:
    wanted = name.casefold()
    for other in RipSession.query.all():
        if other.id != except_id and (other.name or "").casefold() == wanted:
            return True
    return False


@router.get('/sessions')
def list_sessions():
    """Every session, with how many drives are set to each."""
    counts = _drive_counts()
    rows = RipSession.query.order_by(RipSession.name).all()
    return {"sessions": [_session_dict(row, counts) for row in rows]}


@router.get('/sessions/options')
def session_options():
    """The kinds of session and the settings each kind may change."""
    return svc_sessions.options()


@router.post('/sessions')
def create_session(body: dict):
    try:
        cleaned = svc_sessions.clean_session(body)
    except svc_sessions.SessionError as error:
        return _error(str(error), 400)
    if _name_taken(cleaned["name"]):
        return _error(f"A session named '{cleaned['name']}' already exists", 409)

    session = RipSession(**cleaned)
    db.session.add(session)
    db.session.commit()
    log.info("Created session %s (%s)", session.id, session.name)
    return {"success": True, "session": _session_dict(session, {})}


@router.patch('/sessions/{session_id}')
def update_session(session_id: int, body: dict):
    session = RipSession.query.get(session_id)
    if not session:
        return _error(_NOT_FOUND, 404)
    if not body:
        return _error("No fields to update", 400)
    try:
        cleaned = svc_sessions.clean_session(body, existing=session.as_dict())
    except svc_sessions.SessionError as error:
        return _error(str(error), 400)
    if _name_taken(cleaned["name"], except_id=session.id):
        return _error(f"A session named '{cleaned['name']}' already exists", 409)

    session.name = cleaned["name"]
    session.description = cleaned["description"]
    session.kind = cleaned["kind"]
    session.set_overrides(cleaned["overrides"])
    db.session.commit()
    log.info("Updated session %s (%s)", session.id, session.name)
    return {"success": True, "session": _session_dict(session, _drive_counts())}


@router.delete('/sessions/{session_id}')
def delete_session(session_id: int):
    """Delete a session. Drives set to it go back to ripping automatically."""
    session = RipSession.query.get(session_id)
    if not session:
        return _error(_NOT_FOUND, 404)

    drives = SystemDrives.query.filter_by(session_id=session_id).all()
    for drive in drives:
        drive.session_id = None
    name = session.name
    db.session.delete(session)
    db.session.commit()
    log.info("Deleted session %s (%s); %d drive(s) set back to automatic", session_id, name, len(drives))
    return {"success": True, "session_id": session_id, "drives_reset": len(drives)}
