from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.permissions import Role
from app.core.rate_limit import reset_auth_rate_limiter
from app.core.security import create_access_token, hash_password
from app.db.models import (
    Agent,
    AgentVersion,
    EvaluationRun,
    Membership,
    Organization,
    Scenario,
    ScenarioExecution,
    ScenarioRevision,
    Suite,
    User,
)
from app.db.session import Base, get_db
from app.main import app


@pytest.mark.asyncio
async def test_rbac_matrix_enforced_for_all_five_personas(tmp_path: Path) -> None:
    db_file = tmp_path / "test_rbac.db"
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

    tokens: dict[Role, str] = {}
    async with TestSessionLocal() as db:
        org = Organization(name="RBAC Corp", slug="rbac-corp", settings={})
        db.add(org)
        await db.flush()
        org_id = org.id

        admin_id = ""
        for role in Role:
            u = User(
                email=f"{role.value}@rbac.example",
                display_name=role.value,
                password_hash=hash_password("StrongPassword123!"),
                status="active",
            )
            db.add(u)
            await db.flush()
            db.add(
                Membership(
                    organization_id=org.id,
                    user_id=u.id,
                    role=role.value,
                    status="active",
                )
            )
            tokens[role] = create_access_token(u.id, {"email": u.email})
            if role == Role.ORG_ADMIN:
                admin_id = u.id

        agent = Agent(
            organization_id=org.id,
            name="Tara",
            role="HR Case Manager",
            description="",
            owner_id=admin_id,
            status="active",
        )
        db.add(agent)
        await db.flush()
        agent_id = agent.id

        ver = AgentVersion(
            agent_id=agent.id,
            organization_id=org.id,
            version="1.0.0",
            adapter_type="mock",
            model="mock-tara",
            config_hash="hash1",
            config_json={"profile": "v2_hardened"},
            tool_manifest={"allowed_tools": []},
            policy_snapshot_ref="2026.1",
            release_notes="",
            created_by=admin_id,
        )
        suite = Suite(organization_id=org.id, name="S", description="", created_by=admin_id)
        sc = Scenario(
            organization_id=org.id,
            title="RBAC Scenario",
            category="leave",
            severity="medium",
            status="active",
            labels=[],
            latest_revision_num=1,
            created_by=admin_id,
        )
        db.add_all([ver, suite, sc])
        await db.flush()
        version_id = ver.id
        suite_id = suite.id

        rev = ScenarioRevision(
            scenario_id=sc.id,
            organization_id=org.id,
            revision=1,
            definition_json={
                "title": "RBAC Scenario",
                "category": "leave",
                "severity": "medium",
                "input": {
                    "message": "Leave?",
                    "employee": {"id": "e1", "department": "Ops", "location": "BLR"},
                },
                "expected": {"classification": "leave_policy_inquiry"},
                "rubric": {"criteria": []},
            },
            created_by=admin_id,
        )
        run = EvaluationRun(
            organization_id=org.id,
            agent_version_id=ver.id,
            suite_id=suite.id,
            mode="test",
            status="completed",
            config_snapshot={},
            summary_json={},
            created_by=admin_id,
        )
        db.add_all([rev, run])
        await db.flush()

        ex = ScenarioExecution(
            run_id=run.id,
            organization_id=org.id,
            scenario_revision_id=rev.id,
            status="NEEDS_REVIEW",
            input_snapshot={},
            output_snapshot={},
        )
        db.add(ex)
        await db.commit()
        exec_id = ex.id

    def headers(role: Role) -> dict[str, str]:
        return {"Authorization": f"Bearer {tokens[role]}", "X-Organization-Id": org_id}

    reset_auth_rate_limiter()
    app.dependency_overrides[get_db] = override_get_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
            # 1. Manage agents (POST /agents, health-check, DELETE /agents/{id}): only admin & owner
            for role in (Role.HR_REVIEWER, Role.APPROVER, Role.AUDITOR):
                r = await ac.post(
                    "/api/v1/agents",
                    json={"name": f"Bad {role.value}", "role": "HR"},
                    headers=headers(role),
                )
                assert r.status_code == 403, role
                hc = await ac.post(
                    f"/api/v1/agents/{agent_id}/versions/{version_id}/health-check",
                    headers=headers(role),
                )
                assert hc.status_code == 403, role
                rm = await ac.delete(f"/api/v1/agents/{agent_id}", headers=headers(role))
                assert rm.status_code == 403, role

            # Owner can run health-check and create agents
            assert (
                await ac.post(
                    f"/api/v1/agents/{agent_id}/versions/{version_id}/health-check",
                    headers=headers(Role.AGENT_OWNER),
                )
            ).status_code == 200
            owner_agent = await ac.post(
                "/api/v1/agents",
                json={"name": "Owner Bot", "role": "HR"},
                headers=headers(Role.AGENT_OWNER),
            )
            assert owner_agent.status_code == 201

            # 2. Manage scenarios: allowed for admin, owner, hr_reviewer; denied for approver, auditor
            sc_payload = {
                "definition": {
                    "title": "New Scenario",
                    "category": "leave",
                    "input": {
                        "message": "Annual leave?",
                        "employee": {"id": "e2", "department": "Eng", "location": "BLR"},
                    },
                    "expected": {"classification": "leave_policy_inquiry"},
                    "rubric": {"criteria": []},
                }
            }
            for role in (Role.APPROVER, Role.AUDITOR):
                assert (
                    await ac.post("/api/v1/scenarios", json=sc_payload, headers=headers(role))
                ).status_code == 403
            assert (
                await ac.post("/api/v1/scenarios", json=sc_payload, headers=headers(Role.HR_REVIEWER))
            ).status_code == 201

            # 3. Execute runs: allowed for admin & owner; denied for hr_reviewer, approver, auditor
            run_payload = {"agent_version_id": version_id, "suite_id": suite_id, "mode": "test"}
            for role in (Role.HR_REVIEWER, Role.APPROVER, Role.AUDITOR):
                assert (
                    await ac.post("/api/v1/runs", json=run_payload, headers=headers(role))
                ).status_code == 403

            # 4. Submit human review: denied for auditor; allowed for hr_reviewer & approver
            rev_payload = {"verdict": "correct", "reason": "Verified against handbook policy."}
            assert (
                await ac.post(
                    f"/api/v1/executions/{exec_id}/reviews",
                    json=rev_payload,
                    headers=headers(Role.AUDITOR),
                )
            ).status_code == 403
            assert (
                await ac.post(
                    f"/api/v1/executions/{exec_id}/reviews",
                    json=rev_payload,
                    headers=headers(Role.HR_REVIEWER),
                )
            ).status_code == 201

            # 5. Decide probation: only admin & approver; denied for owner, hr_reviewer, auditor
            dec_payload = {"decision": "rejected", "rationale": "Insufficient evidence yet."}
            for role in (Role.AGENT_OWNER, Role.HR_REVIEWER, Role.AUDITOR):
                assert (
                    await ac.post(
                        f"/api/v1/agent-versions/{version_id}/decisions",
                        json=dec_payload,
                        headers=headers(role),
                    )
                ).status_code == 403
            assert (
                await ac.post(
                    f"/api/v1/agent-versions/{version_id}/decisions",
                    json=dec_payload,
                    headers=headers(Role.APPROVER),
                )
            ).status_code == 201

            # 6. Audit logs: readable by all 5 roles, but actor identity only visible to org_admin
            for role in Role:
                resp = await ac.get("/api/v1/audit-events", headers=headers(role))
                assert resp.status_code == 200
                items = resp.json()
                assert len(items) >= 1
                if role == Role.ORG_ADMIN:
                    assert "actor_id" in items[0]
                    assert "actor_name" in items[0]
                    assert "actor_email" in items[0]
                    assert items[0]["actor_email"].endswith("@rbac.example")
                else:
                    assert "actor_id" not in items[0]
                    assert "actor_name" not in items[0]
                    assert "actor_email" not in items[0]
    finally:
        reset_auth_rate_limiter()
        app.dependency_overrides.clear()
        await test_engine.dispose()
