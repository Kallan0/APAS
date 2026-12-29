import socket
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.adapters.agents.http_agent import HttpAgentAdapter
from app.core.config import Settings
from app.core.rate_limit import reset_auth_rate_limiter
from app.core.url_safety import UnsafeEndpointUrlError, validate_external_endpoint_url
from app.db.session import Base, create_task_session_maker, get_db
from app.main import app
from app.workers import tasks


def test_ssrf_blocks_loopback_private_metadata_and_credentials() -> None:
    blocked_urls = [
        "http://127.0.0.1:8000/eval",
        "http://localhost/eval",
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://10.0.0.15/internal",
        "http://172.16.0.5/internal",
        "http://192.168.1.10/internal",
        "http://[::1]/eval",
        "http://[::ffff:127.0.0.1]/eval",
        "https://user:pass@public.example.com/eval",
        "ftp://public.example.com/eval",
    ]
    for url in blocked_urls:
        with pytest.raises(UnsafeEndpointUrlError):
            validate_external_endpoint_url(url, environment="development", resolve_dns=False)


def test_ssrf_enforces_https_in_production_and_blocks_private_dns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
        ],
    )
    assert (
        validate_external_endpoint_url("https://agent.example.com/eval", environment="production")
        == "https://agent.example.com/eval"
    )
    with pytest.raises(UnsafeEndpointUrlError, match="https://"):
        validate_external_endpoint_url("http://agent.example.com/eval", environment="production")

    # Simulate DNS resolving to cloud metadata / private IP (DNS rebinding guard)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port))
        ],
    )
    with pytest.raises(UnsafeEndpointUrlError, match="restricted IP"):
        validate_external_endpoint_url("https://evil.example.com/eval", environment="production")


@pytest.mark.asyncio
async def test_http_adapter_health_check_blocks_unsafe_url() -> None:
    adapter = HttpAgentAdapter(endpoint_url="http://169.254.169.254/latest/meta-data/")
    result = await adapter.check_health()
    assert result["healthy"] is False
    assert "Blocked endpoint URL" in result["detail"]


def test_celery_task_uses_isolated_nullpool_engine_across_loops(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "celery_loop_test.db"
    db_url = f"sqlite+aiosqlite:///{db_file}"
    created_pools: list[type] = []
    disposed_calls = 0
    closed_http_calls = 0
    executed_runs: list[str] = []

    orig_create = create_task_session_maker

    def tracked_create(database_url: str | None = None):
        task_engine, maker = orig_create(db_url)
        created_pools.append(type(task_engine.pool))

        class _TrackedEngine:
            async def dispose(self, *args: Any, **kwargs: Any) -> None:
                nonlocal disposed_calls
                disposed_calls += 1
                await task_engine.dispose(*args, **kwargs)

        return _TrackedEngine(), maker

    async def fake_execute_run(run_id: str, *, session_factory: Any = None) -> None:
        assert session_factory is not None
        async with session_factory() as session:
            assert session is not None
        executed_runs.append(run_id)

    async def fake_close_http_client() -> None:
        nonlocal closed_http_calls
        closed_http_calls += 1

    monkeypatch.setattr(tasks, "create_task_session_maker", tracked_create)
    monkeypatch.setattr(tasks, "execute_run_by_id", fake_execute_run)
    monkeypatch.setattr(tasks, "close_http_client", fake_close_http_client)

    res1 = tasks.execute_evaluation_run_task("run-1")
    res2 = tasks.execute_evaluation_run_task("run-2")

    assert res1 == {"run_id": "run-1", "status": "processed"}
    assert res2 == {"run_id": "run-2", "status": "processed"}
    assert executed_runs == ["run-1", "run-2"]
    assert created_pools == [NullPool, NullPool]
    assert disposed_calls == 2
    assert closed_http_calls == 2


@pytest.mark.asyncio
async def test_agents_api_rejects_ssrf_endpoint_url(tmp_path: Path) -> None:
    db_file = tmp_path / "test_ssrf_api.db"
    test_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    TestSessionLocal = async_sessionmaker(test_engine, expire_on_commit=False)
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_db():
        async with TestSessionLocal() as session:
            yield session

    reset_auth_rate_limiter()
    app.dependency_overrides[get_db] = override_get_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
            reg = await ac.post(
                "/api/v1/auth/register",
                json={
                    "email": "ssrf-admin@example.com",
                    "display_name": "SSRF Admin",
                    "password": "StrongPassword123!",
                    "organization_name": "SSRF Org",
                },
            )
            assert reg.status_code == 201

            ag = await ac.post(
                "/api/v1/agents",
                json={"name": "External Bot", "role": "HR Helper"},
            )
            assert ag.status_code == 201
            agent_id = ag.json()["id"]

            bad = await ac.post(
                f"/api/v1/agents/{agent_id}/versions",
                json={
                    "version": "1.0.0",
                    "adapter_type": "http",
                    "model": "external-hr-bot-v1",
                    "endpoint_url": "http://169.254.169.254/latest/meta-data/",
                },
            )
            assert bad.status_code == 400
            assert bad.json()["error"]["code"] == "INVALID_ENDPOINT_URL"
    finally:
        reset_auth_rate_limiter()
        app.dependency_overrides.clear()
        await test_engine.dispose()


@pytest.mark.asyncio
async def test_auth_rate_limiting_returns_429_with_retry_after(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "test_rl.db"
    test_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    TestSessionLocal = async_sessionmaker(test_engine, expire_on_commit=False)
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_db():
        async with TestSessionLocal() as session:
            yield session

    strict_limit = Settings.model_construct(
        environment="test",
        auth_rate_limit_per_minute=3,
    )
    monkeypatch.setattr("app.core.rate_limit.get_settings", lambda: strict_limit)
    reset_auth_rate_limiter()
    app.dependency_overrides[get_db] = override_get_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
            for _ in range(3):
                resp = await ac.post(
                    "/api/v1/auth/login",
                    json={"email": "nobody@example.com", "password": "wrong-password"},
                )
                assert resp.status_code == 401

            blocked = await ac.post(
                "/api/v1/auth/login",
                json={"email": "nobody@example.com", "password": "wrong-password"},
            )
            assert blocked.status_code == 429
            assert blocked.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
            assert int(blocked.headers["Retry-After"]) >= 1
    finally:
        reset_auth_rate_limiter()
        app.dependency_overrides.clear()
        await test_engine.dispose()
