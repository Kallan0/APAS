import socket
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.adapters.agents.base import AgentRequest
from app.adapters.agents.http_agent import (
    HttpAgentAdapter,
    build_auth_headers,
    flatten_json_fields,
    suggest_output_mapping,
)
from app.core import http_client
from app.core.rate_limit import reset_auth_rate_limiter
from app.core.url_safety import UnsafeEndpointUrlError, validate_external_endpoint_url
from app.db.session import Base, get_db
from app.main import app


def test_internal_allowlist_permits_vpc_host_but_still_blocks_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.20.1.42", port))
        ],
    )
    assert (
        validate_external_endpoint_url(
            "https://hr-bot.internal.company/eval",
            environment="production",
            allowed_internal_hosts=["hr-bot.internal.company"],
        )
        == "https://hr-bot.internal.company/eval"
    )
    assert (
        validate_external_endpoint_url(
            "https://hr-bot.internal.company/eval",
            environment="production",
            allowed_internal_hosts=["10.20.0.0/16"],
        )
        == "https://hr-bot.internal.company/eval"
    )

    # Cloud metadata stays blocked even if CIDR/host allowlist is set
    with pytest.raises(UnsafeEndpointUrlError):
        validate_external_endpoint_url(
            "https://169.254.169.254/latest/meta-data/",
            environment="production",
            allowed_internal_hosts=["169.254.169.254", "169.254.0.0/16"],
        )


def test_build_auth_headers_modes() -> None:
    assert build_auth_headers(auth_type="none", auth_header_value="secret") == {}
    assert build_auth_headers(auth_type="bearer", auth_header_value="Bearer tok123") == {
        "Authorization": "Bearer tok123"
    }
    assert build_auth_headers(
        auth_type="api_key_header",
        auth_header_value="my-key",
        auth_header_name="X-Company-Key",
    ) == {"X-Company-Key": "my-key"}
    assert build_auth_headers(auth_type="raw", auth_header_value="Basic abc") == {
        "Authorization": "Basic abc"
    }


def test_flatten_and_suggest_output_mapping() -> None:
    sample = {
        "answer": {"text": "Employees accrue 20 days per year."},
        "meta": {"intent": "leave_policy_inquiry", "queue": "hr_ops"},
    }
    fields = flatten_json_fields(sample)
    mapping = suggest_output_mapping(fields)
    assert mapping == {
        "reply": "answer.text",
        "classification": "meta.intent",
        "routing_team": "meta.queue",
    }


@pytest.mark.asyncio
async def test_openai_compatible_agent_adapter_executes_and_normalizes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
        ],
    )
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "You accrue 20 annual leave days."}}],
                "usage": {"total_tokens": 25},
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    old_client = http_client._shared_client
    http_client._shared_client = mock_client
    try:
        adapter = HttpAgentAdapter(
            endpoint_url="https://llm-gateway.example.com/v1",
            auth_header_value="gw-secret-key",
            auth_type="bearer",
            model_name="company-hr-llm",
        )
        req = AgentRequest(
            execution_id="exec-oai-1",
            agent_version_id="ver-oai-1",
            input={"message": "How many leave days?"},
            context={},
            allowed_tools=[],
            mode="test",
            agent_config={"connection_preset": "openai_compatible", "system_prompt": "Be concise."},
        )
        resp = await adapter.execute(req)
        assert resp.output["reply"] == "You accrue 20 annual leave days."
        assert str(seen[0].url) == "https://llm-gateway.example.com/v1/chat/completions"
        assert seen[0].headers["Authorization"] == "Bearer gw-secret-key"
    finally:
        await mock_client.aclose()
        http_client._shared_client = old_client


@pytest.mark.asyncio
async def test_probe_connection_endpoint_detects_custom_rest_fields(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
        ],
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "answer": {"text": "Employees accrue 20 days."},
                "meta": {"intent": "leave_policy_inquiry", "api_key": "should-redact"},
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    old_client = http_client._shared_client
    http_client._shared_client = mock_client

    db_file = tmp_path / "test_probe.db"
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
                    "email": "wizard-admin@example.com",
                    "display_name": "Wizard Admin",
                    "password": "StrongPassword123!",
                    "organization_name": "Wizard Org",
                },
            )
            assert reg.status_code == 201

            probe = await ac.post(
                "/api/v1/agents/probe-connection",
                json={
                    "endpoint_url": "https://hr-bot.example.com/ask",
                    "connection_preset": "custom_rest",
                    "auth_type": "api_key_header",
                    "auth_header_name": "X-API-Key",
                    "auth_secret": "probe-token",
                },
            )
            assert probe.status_code == 200
            data = probe.json()
            assert data["reachable"] is True
            assert data["suggested_mapping"]["reply"] == "answer.text"
            assert data["suggested_mapping"]["classification"] == "meta.intent"
            assert data["raw_response"]["meta"]["api_key"] != "should-redact"
    finally:
        await mock_client.aclose()
        http_client._shared_client = old_client
        reset_auth_rate_limiter()
        app.dependency_overrides.clear()
        await test_engine.dispose()


@pytest.mark.asyncio
async def test_remove_agent_archives_purges_secrets_and_audits(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from sqlalchemy import select

    from app.db.models import AuditEvent, IntegrationSecret

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
        ],
    )

    db_file = tmp_path / "test_remove_agent.db"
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
                    "email": "remove-admin@example.com",
                    "display_name": "Remove Admin",
                    "password": "StrongPassword123!",
                    "organization_name": "Remove Org",
                },
            )
            assert reg.status_code == 201

            ag = await ac.post(
                "/api/v1/agents",
                json={"name": "Disposable Bot", "role": "HR Helper"},
            )
            assert ag.status_code == 201
            agent_id = ag.json()["id"]

            ver = await ac.post(
                f"/api/v1/agents/{agent_id}/versions",
                json={
                    "version": "1.0.0",
                    "adapter_type": "http",
                    "model": "ext-model",
                    "endpoint_url": "https://bot.example.com/eval",
                    "auth_secret": "super-secret-token-to-purge",
                },
            )
            assert ver.status_code == 201

            rm = await ac.delete(f"/api/v1/agents/{agent_id}")
            assert rm.status_code == 200
            assert rm.json()["status"] == "archived"
            assert rm.json()["secrets_purged"] == 1

            # Hidden from default listings
            agents_list = await ac.get("/api/v1/agents")
            assert agents_list.status_code == 200
            assert agents_list.json() == []

            vers_list = await ac.get("/api/v1/agent-versions")
            assert vers_list.status_code == 200
            assert vers_list.json() == []

            # Cannot add new versions to removed agent
            blocked = await ac.post(
                f"/api/v1/agents/{agent_id}/versions",
                json={"version": "2.0.0", "adapter_type": "mock", "model": "mock-v2"},
            )
            assert blocked.status_code == 409
            assert blocked.json()["error"]["code"] == "AGENT_ARCHIVED"

        async with TestSessionLocal() as db:
            secrets_left = (await db.scalars(select(IntegrationSecret))).all()
            assert secrets_left == []
            audits = (
                await db.scalars(select(AuditEvent).where(AuditEvent.action == "agent.removed"))
            ).all()
            assert len(audits) == 1
    finally:
        reset_auth_rate_limiter()
        app.dependency_overrides.clear()
        await test_engine.dispose()
