"""ARM API server - FastAPI."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import arm.config.config as cfg
from arm.api.session_cleanup import SessionCleanupRoute
from arm.database import db

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / shutdown lifecycle."""
    db.init_engine(cfg.get_db_uri())

    # Start cached disk usage - never blocks on NFS stalls
    from arm.services.disk_usage_cache import register_paths, start_background_refresh
    register_paths([
        cfg.arm_config.get("RAW_PATH", ""),
        cfg.arm_config.get("TRANSCODE_PATH", ""),
        cfg.arm_config.get("COMPLETED_PATH", ""),
        cfg.arm_config.get("LOGPATH", ""),
        cfg.arm_config.get("DBFILE", ""),
        cfg.arm_config.get("INSTALLPATH", ""),
    ])
    start_background_refresh()

    # Notification dispatcher (drains outbox, runs forever).
    import asyncio
    from arm.notifications.dispatcher import run_dispatcher_loop
    dispatcher_stop = asyncio.Event()
    dispatcher_task = asyncio.create_task(
        run_dispatcher_loop(stop_event=dispatcher_stop),
        name="notification-dispatcher",
    )

    log.info("ARM API server starting up.")
    try:
        yield
    finally:
        log.info("ARM API server shutting down.")
        dispatcher_stop.set()
        try:
            await asyncio.wait_for(dispatcher_task, timeout=10.0)
        except asyncio.TimeoutError:
            log.warning("dispatcher did not stop within 10s; cancelling")
            dispatcher_task.cancel()


app = FastAPI(title="ARM API", lifespan=lifespan)
# Routes added straight to the app get the same per-request DB cleanup as the routers.
app.router.route_class = SessionCleanupRoute

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

from arm.api.v1 import jobs, logs, metadata, notifications, settings, system, drives, files, setup, folder, iso, maintenance, sessions  # noqa: E402

app.include_router(jobs.router)
app.include_router(logs.router)
app.include_router(metadata.router)
app.include_router(notifications.router)
app.include_router(settings.router)
app.include_router(system.router)
app.include_router(drives.router)
app.include_router(files.router)
app.include_router(setup.router)
app.include_router(folder.router)
app.include_router(iso.router)
app.include_router(maintenance.router)
app.include_router(sessions.router)
