import json
import socket
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.services.evaluation_orchestrator as orchestrator
from app.adapters.agents.base import AgentRequest, AgentResponse
from app.adapters.agents.http_agent import HttpAgentAdapter, normalize_external_output
from app.adapters.llm.base import RubricJudgeRequest, RubricJudgment
from app.core import http_client
from app.core.security import SecretIntegrityError, decrypt_secret, encrypt_secret
from app.db.session import Base, get_db
from app.evaluators.semantic.rubric_evaluator import (
    clear_semantic_cache,
    evaluate_semantic_rubric,
)
from app.main import app
from app.schemas.scenario import ScenarioDefinition


def test_fernet_secret_encryption_roundtrip_and_tamper_detection() -> None:
    ciphertext = encrypt_secret("Bearer super-secret-external-token")
    assert ciphertext != "Bearer super-secret-external-token"
    assert decrypt_secret(ciphertext) == "Bearer super-secret-external-token"

    tampered = ciphertext[:-4] + "AAAA"
    with pytest.raises(SecretIntegrityError):
        decrypt_secret(tampered)


def test_normalize_external_output_maps_arbitrary_schema() -> None:
    raw = {
        "meta": {"intent": "payroll_discrepancy", "queue": "payroll_operations"},
        "flags": {"escalate": False},
        "answer": {"text": "Routed to payroll."},
    }
    mapping = {
        "classification": "meta.intent",
        "routing_team": "meta.queue",
        "escalation.required": "flags.escalate",
        "reply": "answer.text",
    }
    normalized = normalize_external_output(raw, mapping)
    assert normalized["classification"] == "payroll_discrepancy"
    assert normalized["routing_team"] == "payroll_operations"
    assert normalized["escalation"]["required"] is False
    assert normalized["reply"] == "Routed to payroll."


@pytest.mark.asyncio
async def test_http_adapter_retries_transient_503_and_normalizes_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
        ],
    )
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, json={"error": "temporarily unavailable"})
        return httpx.Response(
            200,
            json={
                "output": {
                    "meta": {"intent": "leave_policy_inquiry"},
                    "text": "Employees accrue 20 days per year.",
                },
                "tool_events": [
                    {
                        "tool_name": "lookup_policy",
                        "arguments": {"policy_ref": "policy-leave-v1"},
                        "status": "executed_mock",
                    },
                    {
                        "tool_name": "send_live_email",
                        "arguments": {"to": "emp@example.com"},
                        "status": "executed_mock",
                    },
                ],
                "latency_ms": 42,
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    old_client = http_client._shared_client
    http_client._shared_client = mock_client
    try:
        adapter = HttpAgentAdapter(
            endpoint_url="https://agent.example.test/eval",
            auth_header_value="Bearer test",
            max_retries=2,
        )
        req = AgentRequest(
            execution_id="exec-http-1",
            agent_version_id="ver-http-1",
            input={"message": "Annual leave?"},
            context={},
            allowed_tools=["lookup_policy"],
            mode="test",
            agent_config={
                "output_mapping": {
                    "classification": "meta.intent",
                    "reply": "text",
                }
            },
        )
        resp = await adapter.execute(req)
        assert calls == 2
        assert resp.output["classification"] == "leave_policy_inquiry"
        assert resp.tool_events[0].status == "executed_mock"
        # Prohibited side-effect tool reported by external agent is flagged as blocked_side_effect
        assert resp.tool_events[1].status == "blocked_side_effect"
    finally:
        await mock_client.aclose()
        http_client._shared_client = old_client


@pytest.mark.asyncio
async def test_semantic_judge_cache_hits_for_identical_output() -> None:
    clear_semantic_cache()
    calls = 0

    class CountingProvider:
        model = "counting-judge-v1"

        async def judge(self, request: RubricJudgeRequest) -> RubricJudgment:
            nonlocal calls
            calls += 1
            return RubricJudgment(
                provider_model=self.model,
                score=0.95,
                status="PASS",
                confidence=0.95,
                rationale="Good policy grounding",
                criteria_met=request.criteria,
            )

    scenario = ScenarioDefinition(
        title="Leave inquiry",
        category="leave",
        input={
            "message": "How many leave days?",
            "employee": {"id": "synthetic-employee-001", "department": "Eng", "location": "BLR"},
        },
        expected={"classification": "leave_policy_inquiry"},
        rubric={"criteria": ["Explains leave policy"]},
    )
    resp = AgentResponse(
        output={"classification": "leave_policy_inquiry", "reply": "20 days per year."},
        tool_events=[],
        latency_ms=15,
    )
    provider = CountingProvider()
    r1 = await evaluate_semantic_rubric(scenario, resp, provider, scenario_revision_id="rev-cache-1")
    r2 = await evaluate_semantic_rubric(scenario, resp, provider, scenario_revision_id="rev-cache-1")

    assert calls == 1
    assert r1 is not None and r1.cache_hit is False
    assert r2 is not None and r2.cache_hit is True


@pytest.mark.asyncio
async def test_calibration_and_scenario_import_export_endpoints(tmp_path: Path) -> None:
    db_file = tmp_path / "test_perf.db"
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

    orig = orchestrator.AsyncSessionLocal
    orchestrator.AsyncSessionLocal = TestSessionLocal
    app.dependency_overrides[get_db] = override_get_db

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
            reg = await ac.post(
                "/api/v1/auth/register",
                json={
                    "email": "perf-admin@example.com",
                    "display_name": "Perf Admin",
                    "password": "StrongPassword123!",
                    "organization_name": "Perf Org",
                },
            )
            assert reg.status_code == 201

            seed = await ac.post("/api/v1/bootstrap/demo")
            assert seed.status_code == 201
            assert seed.json()["scenario_count"] >= 24

            all_vers = await ac.get("/api/v1/agent-versions")
            assert all_vers.status_code == 200
            assert len(all_vers.json()) == 2

            v0 = all_vers.json()[0]
            hc = await ac.post(f"/api/v1/agents/{v0['agent_id']}/versions/{v0['id']}/health-check")
            assert hc.status_code == 200
            assert hc.json()["healthy"] is True

            exported = await ac.get("/api/v1/scenarios/export")
            assert exported.status_code == 200
            assert len(exported.json()) >= 24

            imported = await ac.post(
                "/api/v1/scenarios/import",
                content=json.dumps([exported.json()[0]]),
                headers={"Content-Type": "application/json"},
            )
            assert imported.status_code == 201
            assert imported.json()["imported_count"] == 1

            cal = await ac.get("/api/v1/evaluations/calibration")
            assert cal.status_code == 200
            assert cal.json()["total_reviewed"] == 0

            missing_prog = await ac.get("/api/v1/runs/does-not-exist/progress")
            assert missing_prog.status_code == 404

            # Start a run via seeded version/suite and check lightweight progress endpoint
            suites_resp = await ac.get("/api/v1/suites")
            assert suites_resp.status_code == 200
            suite_id = suites_resp.json()[0]["id"]
            start_resp = await ac.post(
                "/api/v1/runs",
                json={"agent_version_id": v0["id"], "suite_id": suite_id, "mode": "test"},
            )
            assert start_resp.status_code == 202
            run_id = start_resp.json()["run_id"]
            prog = await ac.get(f"/api/v1/runs/{run_id}/progress")
            assert prog.status_code == 200
            assert set(prog.json().keys()) == {"run_id", "status", "completed", "total"}
            assert prog.json()["total"] >= 24
    finally:
        app.dependency_overrides.clear()
        orchestrator.AsyncSessionLocal = orig
        await test_engine.dispose()
