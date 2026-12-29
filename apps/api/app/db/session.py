from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


def build_engine(database_url: str | None = None, *, use_null_pool: bool = False) -> AsyncEngine:
    url = database_url or get_settings().database_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    kwargs: dict[str, object] = {"echo": False, "future": True, "connect_args": connect_args}
    if use_null_pool:
        kwargs["poolclass"] = NullPool
    return create_async_engine(url, **kwargs)


def create_task_session_maker(
    database_url: str | None = None,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Create a NullPool engine + sessionmaker safe for per-invocation asyncio.run() tasks."""
    task_engine = build_engine(database_url, use_null_pool=True)
    return task_engine, async_sessionmaker(task_engine, expire_on_commit=False, class_=AsyncSession)


engine = build_engine()
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session
