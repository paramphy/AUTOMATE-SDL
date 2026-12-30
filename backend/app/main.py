from contextlib import asynccontextmanager
import logging

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.endpoints import (
    auth,
    active_learning,
    campaigns,
    data,
    demo,
    experiments,
    health,
    instruments,
    machines,
    tasks,
)
from app.core.auth import get_current_user
from app.database.schema_compat import ensure_schema
from app.database.session import SessionLocal
from app.models import AuditLog
from app.services_orchestration import start_monitor


@asynccontextmanager
async def lifespan(app: FastAPI):
    import asyncio

    ensure_schema()
    monitor = None
    if not getattr(app.state, "disable_scheduler", False):
        monitor = asyncio.create_task(start_monitor())
    try:
        yield
    finally:
        if monitor is not None:
            monitor.cancel()
            try:
                await monitor
            except asyncio.CancelledError:
                pass


app = FastAPI(
    title="AUTOMATE SDL API",
    version="0.5.0",
    description="File-driven SDL workflow orchestration and monitoring.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def record_authenticated_actions(request: Request, call_next):
    response = await call_next(request)
    if (
        request.url.path.startswith("/api/v1/")
        and request.method in {"POST", "PUT", "PATCH", "DELETE"}
        and getattr(request.state, "auth_user_id", None) is not None
    ):
        db = SessionLocal()
        try:
            db.add(
                AuditLog(
                    user_id=request.state.auth_user_id,
                    username=request.state.auth_username,
                    method=request.method,
                    path=request.url.path,
                    status_code=response.status_code,
                )
            )
            db.commit()
        except Exception:
            db.rollback()
            logging.exception("Could not record authenticated API action")
        finally:
            db.close()
    return response


app.include_router(health.router, prefix="/api/v1/health", tags=["Health"])
app.include_router(auth.router, prefix="/api/v1/auth", tags=["Authentication"])
app.include_router(
    active_learning.router,
    prefix="/api/v1/active-learning",
    tags=["Active learning"],
    dependencies=[Depends(get_current_user)],
)
app.include_router(
    machines.router,
    prefix="/api/v1/machines",
    tags=["Machines"],
    dependencies=[Depends(get_current_user)],
)
app.include_router(
    instruments.router,
    prefix="/api/v1/instruments",
    tags=["Instruments"],
    dependencies=[Depends(get_current_user)],
)
app.include_router(
    experiments.router,
    prefix="/api/v1/experiments",
    tags=["Experiments"],
    dependencies=[Depends(get_current_user)],
)
app.include_router(
    campaigns.router,
    prefix="/api/v1/campaigns",
    tags=["Campaigns"],
    dependencies=[Depends(get_current_user)],
)
app.include_router(
    data.router,
    prefix="/api/v1/data",
    tags=["Data"],
    dependencies=[Depends(get_current_user)],
)
app.include_router(
    tasks.router,
    prefix="/api/v1/tasks",
    tags=["Tasks"],
    dependencies=[Depends(get_current_user)],
)
app.include_router(
    demo.router,
    prefix="/api/v1/demo",
    tags=["Demo simulator"],
    dependencies=[Depends(get_current_user)],
)


@app.get("/", dependencies=[Depends(get_current_user)])
def root():
    return {"name": "AUTOMATE SDL API", "version": "0.5.0", "docs": "/docs"}
