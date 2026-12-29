"""Per-request DB session cleanup for sync endpoints.

Every router in arm.api.v1 is built with ``route_class=SessionCleanupRoute``.
The route class wraps a sync endpoint when the route is registered, so the
cleanup holds however FastAPI stores or includes the route afterwards.
"""
import functools
import inspect
import logging
from typing import Any, Callable

from fastapi.routing import APIRoute

from arm.database import db

log = logging.getLogger(__name__)

_WRAPPED_MARK = "__arm_session_wrapped__"


def cleanup_session() -> None:
    """Roll back and release the current thread's scoped session.

    Safe to call when no engine is initialised or no session has been
    bound on this thread - both paths short-circuit without acquiring
    a pool connection.
    """
    if db._engine is None:
        return
    try:
        db.session.rollback()
    except Exception as exc:
        # rollback() can raise if the session is already invalid; we still
        # want remove() to drop any held connection. Log at debug so a
        # pattern of repeated failures is visible if someone goes looking.
        log.debug("db session rollback during cleanup failed: %s", exc)
    db.session.remove()


def needs_session_cleanup(endpoint: Callable) -> bool:
    """True for a plain sync endpoint, the only kind the wrapper helps.

    Async endpoints run on the event loop, where scoped_session would
    yield a session keyed to the loop thread (shared across all async
    handlers); they manage their own DB lifecycle. Generator endpoints
    keep running after the call returns, so a cleanup in ``finally``
    would fire before they finish.
    """
    target = inspect.unwrap(endpoint)
    return not (
        inspect.iscoroutinefunction(target)
        or inspect.isasyncgenfunction(target)
        or inspect.isgeneratorfunction(target)
    )


def wrap_sync_endpoint(endpoint: Callable) -> Callable:
    """Wrap a sync endpoint so its scoped_session is cleaned on the same thread.

    FastAPI runs sync def endpoints in the AnyIO threadpool. A handler that
    queries the DB checks out a connection bound to its thread's scoped
    session, but nothing returns it: scoped_session keys by thread id, so
    only code running on that same thread can call session.remove() to
    release the pool connection. AnyIO reuses threads, so each unique
    worker thread leaks one connection on the first DB-touching request,
    permanently. Once enough distinct workers have served requests the
    pool is exhausted and every later request blocks 30s on bind.connect()
    before timing out.

    Wrapping each sync endpoint with cleanup-in-finally guarantees the
    cleanup runs on the same thread that ran the endpoint, so the
    scoped_session is the right one and the connection actually returns
    to the pool.

    Contract: the wrapper itself MUST stay sync. FastAPI decides between
    ``await call`` and ``await run_in_threadpool(call)`` from the callable
    it is given. Returning a coroutine from this wrapper would silently
    break the sync dispatch path.
    """
    if getattr(endpoint, _WRAPPED_MARK, False):
        return endpoint

    @functools.wraps(endpoint)
    def wrapper(*args, **kwargs):
        try:
            return endpoint(*args, **kwargs)
        finally:
            cleanup_session()

    setattr(wrapper, _WRAPPED_MARK, True)
    return wrapper


class SessionCleanupRoute(APIRoute):
    """An APIRoute whose sync endpoint releases its DB session after each call.

    The endpoint is wrapped before FastAPI reads it, so the route is built
    from the wrapper. functools.wraps keeps the signature, and FastAPI
    resolves annotations through ``inspect.unwrap``.
    """

    def __init__(self, path: str, endpoint: Callable[..., Any], **kwargs: Any) -> None:
        if needs_session_cleanup(endpoint):
            endpoint = wrap_sync_endpoint(endpoint)
        super().__init__(path, endpoint, **kwargs)
