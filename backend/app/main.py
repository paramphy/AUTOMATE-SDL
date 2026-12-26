from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.v1.endpoints import health, instruments, machines, experiments, tasks, demo, campaigns, data
from app.services_orchestration import start_monitor
from app.database.schema_compat import ensure_schema

@asynccontextmanager
async def lifespan(app: FastAPI):
    import asyncio
    ensure_schema()
    monitor = asyncio.create_task(start_monitor())
    yield
    monitor.cancel()
    try: await monitor
    except asyncio.CancelledError: pass

app = FastAPI(title="AUTOMATE SDL API", version="0.5.0", description="File-driven SDL workflow orchestration and monitoring.", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.include_router(health.router,prefix="/api/v1/health",tags=["Health"])
app.include_router(machines.router,prefix="/api/v1/machines",tags=["Machines"])
app.include_router(instruments.router,prefix="/api/v1/instruments",tags=["Instruments"])
app.include_router(experiments.router,prefix="/api/v1/experiments",tags=["Experiments"])
app.include_router(campaigns.router,prefix="/api/v1/campaigns",tags=["Campaigns"])
app.include_router(data.router,prefix="/api/v1/data",tags=["Data"])
app.include_router(tasks.router,prefix="/api/v1/tasks",tags=["Tasks"])
app.include_router(demo.router,prefix="/api/v1/demo",tags=["Demo simulator"])
@app.get("/")
def root(): return {"name":"AUTOMATE SDL API","version":"0.5.0","docs":"/docs"}
