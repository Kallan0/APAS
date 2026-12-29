import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.llm.provider import get_llm_judge_provider
from app.api.v1 import agents, auth, organizations, runs, scenarios
from app.core.config import get_settings, validate_runtime_security
from app.core.errors import ApasError, apas_exception_handler, validation_exception_handler
from app.core.http_client import close_http_client
from app.core.logging import configure_logging, correlation_id_var
from app.core.permissions import ActorContext, Capability, require_capability
from app.db.session import Base, engine, get_db
from app.services.seed_service import seed_hr_case_manager_demo

settings = get_settings()
configure_logging()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    validate_runtime_security(get_settings())
    get_llm_judge_provider(log_selection=True)
    # Ensure schema exists for rapid local SQLite development; PostgreSQL uses Alembic migrations.
    if settings.database_url.startswith("sqlite"):
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    yield
    await close_http_client()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def correlation_id_middleware(request: Request, call_next):
    cid = request.headers.get("X-Correlation-Id") or str(uuid.uuid4())
    token = correlation_id_var.set(cid)
    try:
        response = await call_next(request)
        response.headers["X-Correlation-Id"] = cid
        return response
    finally:
        correlation_id_var.reset(token)


app.add_exception_handler(ApasError, apas_exception_handler)  # type: ignore[arg-type]
app.add_exception_handler(RequestValidationError, validation_exception_handler)  # type: ignore[arg-type]


@app.get("/healthz", tags=["health"])
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/readyz", tags=["health"])
async def readyz(db: AsyncSession = Depends(get_db)) -> dict[str, str]:
    await db.execute(text("SELECT 1"))
    return {"status": "ready"}


@app.post(
    f"{settings.api_v1_prefix}/bootstrap/demo",
    status_code=status.HTTP_201_CREATED,
    tags=["bootstrap"],
)
async def bootstrap_demo(
    actor: ActorContext = Depends(require_capability(Capability.MANAGE_AGENTS)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await seed_hr_case_manager_demo(
        db,
        organization_id=actor.organization_id,
        actor_id=actor.user.id,
    )


app.include_router(auth.router, prefix=settings.api_v1_prefix)
app.include_router(organizations.router, prefix=settings.api_v1_prefix)
app.include_router(agents.router, prefix=settings.api_v1_prefix)
app.include_router(scenarios.router, prefix=settings.api_v1_prefix)
app.include_router(runs.router, prefix=settings.api_v1_prefix)
