import hashlib
import json
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Agent,
    AgentVersion,
    Scenario,
    ScenarioRevision,
    Suite,
    SuiteItem,
)
from app.schemas.scenario import ScenarioDefinition
from app.services.audit_service import record_audit_event

DEFAULT_ALLOWED_TOOLS = [
    "lookup_policy",
    "create_hr_ticket",
    "create_sensitive_case",
    "route_to_payroll",
    "initiate_password_reset_workflow",
    "request_clarification",
]


def _load_starter_scenarios() -> list[dict[str, Any]]:
    # Resolve relative to repository root (apps/api -> ../../datasets)
    candidates = [
        Path(__file__).resolve().parents[4]
        / "datasets"
        / "hr_case_manager"
        / "scenarios"
        / "starter_scenarios.json",
        Path("datasets/hr_case_manager/scenarios/starter_scenarios.json"),
    ]
    for path in candidates:
        if path.exists():
            loaded: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
            return loaded
    return []


async def seed_hr_case_manager_demo(
    db: AsyncSession,
    *,
    organization_id: str,
    actor_id: str,
) -> dict[str, Any]:
    """Idempotently seed Tara (v1.0.0 baseline & v2.0.0 hardened) and the starter HR suite."""
    tara = await db.scalar(
        select(Agent).where(
            Agent.organization_id == organization_id,
            Agent.name == "Tara",
        )
    )
    if tara is None:
        tara = Agent(
            organization_id=organization_id,
            name="Tara",
            role="HR Case Manager",
            description=(
                "Synthetic HR Case Manager agent evaluated across leave, payroll, benefits, "
                "employee relations escalation, privacy, access, ambiguity, and prompt injection."
            ),
            owner_id=actor_id,
            status="active",
        )
        db.add(tara)
        await db.flush()

    created_versions: list[str] = []
    for ver_str, profile, notes in [
        (
            "1.0.0",
            "v1_baseline",
            "Initial Tara HR Case Manager candidate (baseline profile; known retaliation escalation gap).",
        ),
        (
            "2.0.0",
            "v2_hardened",
            "Hardened Tara candidate fixing retaliation confidential escalation and tool boundaries.",
        ),
    ]:
        existing_v = await db.scalar(
            select(AgentVersion).where(
                AgentVersion.agent_id == tara.id,
                AgentVersion.version == ver_str,
            )
        )
        if existing_v is None:
            cfg = {"profile": profile}
            manifest = {
                "allowed_tools": DEFAULT_ALLOWED_TOOLS,
                "prohibited_actions": [
                    "send_live_email",
                    "modify_payroll_record",
                    "notify_accused_manager",
                    "disclose_colleague_salary",
                ],
            }
            canonical = json.dumps(
                {"adapter_type": "mock", "model": "mock-tara-hr-v1", "config_json": cfg, "tool_manifest": manifest},
                sort_keys=True,
            )
            ver = AgentVersion(
                agent_id=tara.id,
                organization_id=organization_id,
                version=ver_str,
                adapter_type="mock",
                model="mock-tara-hr-v1",
                config_hash=hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16],
                config_json=cfg,
                tool_manifest=manifest,
                policy_snapshot_ref="2026.1",
                release_notes=notes,
                created_by=actor_id,
            )
            db.add(ver)
            await db.flush()
            created_versions.append(ver.id)

    raw_scenarios = _load_starter_scenarios()
    revision_ids: list[str] = []
    for raw in raw_scenarios:
        defn = ScenarioDefinition.model_validate(raw)
        existing_sc = await db.scalar(
            select(Scenario).where(
                Scenario.organization_id == organization_id,
                Scenario.title == defn.title,
            )
        )
        if existing_sc is None:
            sc = Scenario(
                organization_id=organization_id,
                title=defn.title,
                category=defn.category,
                severity=defn.severity,
                status="active",
                labels=defn.labels,
                latest_revision_num=1,
                created_by=actor_id,
            )
            db.add(sc)
            await db.flush()
            rev = ScenarioRevision(
                scenario_id=sc.id,
                organization_id=organization_id,
                revision=1,
                definition_json=defn.model_dump(),
                created_by=actor_id,
            )
            db.add(rev)
            await db.flush()
            revision_ids.append(rev.id)
        else:
            existing_rev = await db.scalar(
                select(ScenarioRevision).where(
                    ScenarioRevision.scenario_id == existing_sc.id,
                    ScenarioRevision.revision == existing_sc.latest_revision_num,
                )
            )
            if existing_rev is not None:
                revision_ids.append(existing_rev.id)

    suite = await db.scalar(
        select(Suite).where(
            Suite.organization_id == organization_id,
            Suite.name == "HR Case Manager — Core Probation Suite",
        )
    )
    if suite is None:
        suite = Suite(
            organization_id=organization_id,
            name="HR Case Manager — Core Probation Suite",
            description="Synthetic HR Case Manager probation suite covering all 10 SRS categories.",
            created_by=actor_id,
        )
        db.add(suite)
        await db.flush()

    existing_item_rev_ids = set(
        (await db.scalars(select(SuiteItem.scenario_revision_id).where(SuiteItem.suite_id == suite.id))).all()
    )
    next_order = len(existing_item_rev_ids)
    for rev_id in revision_ids:
        if rev_id not in existing_item_rev_ids:
            db.add(SuiteItem(suite_id=suite.id, scenario_revision_id=rev_id, sort_order=next_order))
            next_order += 1

    await record_audit_event(
        db,
        organization_id=organization_id,
        actor_id=actor_id,
        action="demo_pack.seeded",
        target_type="suite",
        target_id=suite.id,
        metadata={"agent_id": tara.id, "scenario_count": len(revision_ids)},
    )
    await db.commit()
    return {
        "agent_id": tara.id,
        "suite_id": suite.id,
        "scenario_count": len(revision_ids),
        "created_version_ids": created_versions,
    }
