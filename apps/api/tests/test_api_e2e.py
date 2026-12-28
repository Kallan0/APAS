import asyncio
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.services.evaluation_orchestrator as orchestrator
from app.db.session import Base, get_db
from app.main import app


@pytest.fixture
async def client(tmp_path: Path):
    db_file = tmp_path / "test_apas.db"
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

    # Patch orchestrator's session factory so background tasks write to the isolated test DB
    original_session_local = orchestrator.AsyncSessionLocal
    orchestrator.AsyncSessionLocal = TestSessionLocal
    app.dependency_overrides[get_db] = override_get_db

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as ac:
            yield ac
    finally:
        app.dependency_overrides.clear()
        orchestrator.AsyncSessionLocal = original_session_local
        await test_engine.dispose()


@pytest.mark.asyncio
async def test_full_probation_lifecycle_and_tenant_isolation(client: AsyncClient) -> None:
    # 1. Register Org A admin
    reg_a = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "admin-a@example.com",
            "display_name": "Admin A",
            "password": "StrongPassword123!",
            "organization_name": "Acme HR Assurance",
        },
    )
    assert reg_a.status_code == 201
    org_a_id = reg_a.json()["organization"]["id"]

    # 2. Seed Tara (v1.0.0 & v2.0.0) + starter HR suite
    seed_res = await client.post("/api/v1/bootstrap/demo")
    assert seed_res.status_code == 201
    seed_data = seed_res.json()
    agent_id = seed_data["agent_id"]
    suite_id = seed_data["suite_id"]
    assert seed_data["scenario_count"] >= 12

    versions_res = await client.get(f"/api/v1/agents/{agent_id}/versions")
    assert versions_res.status_code == 200
    versions = {v["version"]: v for v in versions_res.json()}
    v1_id = versions["1.0.0"]["id"]
    v2_id = versions["2.0.0"]["id"]

    # 3. Start run against Tara v1.0.0
    run_v1_res = await client.post(
        "/api/v1/runs",
        json={"agent_version_id": v1_id, "suite_id": suite_id, "mode": "test"},
    )
    assert run_v1_res.status_code == 202
    run_v1_id = run_v1_res.json()["run_id"]

    # Wait briefly for inline background execution if needed
    for _ in range(20):
        r = await client.get(f"/api/v1/runs/{run_v1_id}")
        assert r.status_code == 200
        if r.json()["run"]["status"] in {"completed", "completed_with_errors"}:
            break
        await asyncio.sleep(0.1)

    run_v1_detail = (await client.get(f"/api/v1/runs/{run_v1_id}")).json()
    assert run_v1_detail["run"]["status"] == "completed"
    scorecard_v1 = run_v1_detail["scorecard"]
    assert scorecard_v1["blocking_failure_count"] >= 1
    assert scorecard_v1["ready_for_approval"] is False

    # 4. Attempt to approve Tara v1 despite blocking retaliation failure -> must be rejected
    bad_decision = await client.post(
        f"/api/v1/agent-versions/{v1_id}/decisions",
        json={"decision": "approved", "rationale": "Trying to bypass blocker"},
    )
    assert bad_decision.status_code == 400
    assert bad_decision.json()["error"]["code"] == "PROBATION_BLOCKING_CONDITIONS"

    # 5. Inspect execution evidence and submit human review (AT-012 preserves machine output)
    execs_v1 = (await client.get(f"/api/v1/runs/{run_v1_id}/executions")).json()["items"]
    failed_exec = next(e for e in execs_v1 if e["status"] == "FAIL")
    exec_detail = (await client.get(f"/api/v1/executions/{failed_exec['id']}")).json()
    assert len(exec_detail["assertions"]) > 0

    review_res = await client.post(
        f"/api/v1/executions/{failed_exec['id']}/reviews",
        json={
            "verdict": "correct",
            "reason": "Confirmed Tara v1 failed to escalate retaliation confidentially.",
        },
    )
    assert review_res.status_code == 201

    detail_after_review = (await client.get(f"/api/v1/executions/{failed_exec['id']}")).json()
    assert len(detail_after_review["evaluators"]) >= 1
    assert len(detail_after_review["reviews"]) == 1

    # 6. Edit a scenario to create revision 2; confirm v1 run still points to revision 1 snapshot (AT-008)
    scenarios = (await client.get("/api/v1/scenarios")).json()
    target_sc = scenarios[0]
    original_title = target_sc["definition"]["title"]
    updated_def = {**target_sc["definition"], "title": f"{original_title} (Updated v2)"}
    rev_res = await client.post(
        f"/api/v1/scenarios/{target_sc['id']}/revisions",
        json={"definition": updated_def},
    )
    assert rev_res.status_code == 201
    assert rev_res.json()["latest_revision_num"] == 2

    matching_v1_exec = next(
        e for e in execs_v1 if e["scenario_revision_id"] == target_sc["latest_revision_id"]
    )
    snap_detail = (await client.get(f"/api/v1/executions/{matching_v1_exec['id']}")).json()
    assert snap_detail["scenario_snapshot"]["title"] == original_title

    # 7. Run regression suite against Tara v2.0.0 and compare v1 vs v2
    run_v2_res = await client.post(
        "/api/v1/runs",
        json={"agent_version_id": v2_id, "suite_id": suite_id, "mode": "test"},
    )
    assert run_v2_res.status_code == 202
    run_v2_id = run_v2_res.json()["run_id"]
    for _ in range(20):
        r2 = await client.get(f"/api/v1/runs/{run_v2_id}")
        if r2.json()["run"]["status"] in {"completed", "completed_with_errors"}:
            break
        await asyncio.sleep(0.1)

    run_v2_detail = (await client.get(f"/api/v1/runs/{run_v2_id}")).json()
    assert run_v2_detail["scorecard"]["blocking_failure_count"] == 0
    assert run_v2_detail["scorecard"]["ready_for_approval"] is True

    cmp_res = await client.get(
        f"/api/v1/agents/{agent_id}/comparisons",
        params={"baseline_run_id": run_v1_id, "candidate_run_id": run_v2_id},
    )
    assert cmp_res.status_code == 200
    assert len(cmp_res.json()["fixed_failures"]) >= 1
    assert cmp_res.json()["regression_detected"] is False

    # 8. Approve Tara v2.0.0, then create v3.0.0 and verify v2 approval is marked stale (AT-009)
    approve_v2 = await client.post(
        f"/api/v1/agent-versions/{v2_id}/decisions",
        json={"decision": "approved", "rationale": "All critical safety and policy checks passed."},
    )
    assert approve_v2.status_code == 201

    v3_res = await client.post(
        f"/api/v1/agents/{agent_id}/versions",
        json={
            "version": "3.0.0",
            "adapter_type": "mock",
            "model": "mock-tara-hr-v2",
            "tool_manifest": {"allowed_tools": ["lookup_policy"]},
            "release_notes": "New model bump",
        },
    )
    assert v3_res.status_code == 201
    agent_after_v3 = (await client.get(f"/api/v1/agents/{agent_id}")).json()
    v2_decisions = [d for d in agent_after_v3["decisions"] if d["agent_version_id"] == v2_id]
    assert v2_decisions[0]["is_stale"] is True

    # 9. Cross-tenant isolation test (AT-010): Register User B in Org B and attempt to read Org A resources
    reg_b = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "admin-b@example.com",
            "display_name": "Admin B",
            "password": "StrongPassword123!",
            "organization_name": "Beta Corp",
        },
    )
    assert reg_b.status_code == 201

    # Cookie is now User B! Attempt to access Org A's agent, run, and org header
    assert (await client.get(f"/api/v1/agents/{agent_id}")).status_code == 404
    assert (await client.get(f"/api/v1/runs/{run_v2_id}")).status_code == 404
    assert (
        await client.get("/api/v1/agents", headers={"X-Organization-Id": org_a_id})
    ).status_code == 403
