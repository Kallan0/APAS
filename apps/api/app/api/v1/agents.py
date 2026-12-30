import hashlib
import json

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.agents.http_agent import HttpAgentAdapter
from app.core.errors import ApasError
from app.core.permissions import ActorContext, Capability, get_actor_context, require_capability
from app.core.security import decrypt_secret, encrypt_secret
from app.core.url_safety import UnsafeEndpointUrlError, validate_external_endpoint_url
from app.db.models import (
    Agent,
    AgentVersion,
    EvaluationRun,
    IntegrationSecret,
    ProbationDecision,
)
from app.db.session import get_db
from app.schemas.api import (
    AgentOut,
    AgentVersionOut,
    CreateAgentRequest,
    CreateAgentVersionRequest,
    CreateProbationDecisionRequest,
    ProbeConnectionRequest,
)
from app.services.audit_service import record_audit_event
from app.services.scorecard_service import compare_runs, compute_run_scorecard

router = APIRouter(tags=["agents"])


def _version_to_out(v: AgentVersion) -> AgentVersionOut:
    return AgentVersionOut(
        id=v.id,
        agent_id=v.agent_id,
        version=v.version,
        adapter_type=v.adapter_type,
        model=v.model,
        config_hash=v.config_hash,
        config_json=v.config_json,
        tool_manifest=v.tool_manifest,
        policy_snapshot_ref=v.policy_snapshot_ref,
        release_notes=v.release_notes,
        endpoint_url=v.endpoint_url,
        has_secret=v.secret_id is not None,
        created_by=v.created_by,
        created_at=v.created_at,
    )


@router.get("/agents")
async def list_agents(
    include_archived: bool = Query(default=False),
    actor: ActorContext = Depends(get_actor_context),
    db: AsyncSession = Depends(get_db),
) -> list[AgentOut]:
    stmt = select(Agent).where(Agent.organization_id == actor.organization_id)
    if not include_archived:
        stmt = stmt.where(Agent.status != "archived")
    rows = (await db.scalars(stmt.order_by(Agent.created_at.desc()))).all()
    return [
        AgentOut(
            id=a.id,
            organization_id=a.organization_id,
            name=a.name,
            role=a.role,
            description=a.description,
            owner_id=a.owner_id,
            status=a.status,
            created_at=a.created_at,
        )
        for a in rows
    ]


@router.post("/agents", status_code=status.HTTP_201_CREATED)
async def create_agent(
    payload: CreateAgentRequest,
    actor: ActorContext = Depends(require_capability(Capability.MANAGE_AGENTS)),
    db: AsyncSession = Depends(get_db),
) -> AgentOut:
    agent = Agent(
        organization_id=actor.organization_id,
        name=payload.name,
        role=payload.role,
        description=payload.description,
        owner_id=actor.user.id,
        status="active",
    )
    db.add(agent)
    await db.flush()
    await record_audit_event(
        db,
        organization_id=actor.organization_id,
        actor_id=actor.user.id,
        action="agent.created",
        target_type="agent",
        target_id=agent.id,
        metadata={"name": agent.name, "role": agent.role},
    )
    await db.commit()
    return AgentOut(
        id=agent.id,
        organization_id=agent.organization_id,
        name=agent.name,
        role=agent.role,
        description=agent.description,
        owner_id=agent.owner_id,
        status=agent.status,
        created_at=agent.created_at,
    )


@router.get("/agents/{agent_id}")
async def get_agent(
    agent_id: str,
    actor: ActorContext = Depends(get_actor_context),
    db: AsyncSession = Depends(get_db),
) -> dict:
    agent = await db.scalar(
        select(Agent).where(Agent.id == agent_id, Agent.organization_id == actor.organization_id)
    )
    if agent is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Resource not found.")

    versions = (
        await db.scalars(
            select(AgentVersion)
            .where(
                AgentVersion.agent_id == agent.id,
                AgentVersion.organization_id == actor.organization_id,
            )
            .order_by(AgentVersion.created_at.desc())
        )
    ).all()
    decisions = (
        await db.scalars(
            select(ProbationDecision)
            .where(
                ProbationDecision.organization_id == actor.organization_id,
                ProbationDecision.agent_version_id.in_([v.id for v in versions] or ["__none__"]),
            )
            .order_by(ProbationDecision.created_at.desc())
        )
    ).all()
    return {
        "agent": AgentOut(
            id=agent.id,
            organization_id=agent.organization_id,
            name=agent.name,
            role=agent.role,
            description=agent.description,
            owner_id=agent.owner_id,
            status=agent.status,
            created_at=agent.created_at,
        ),
        "versions": [_version_to_out(v) for v in versions],
        "decisions": [
            {
                "id": d.id,
                "agent_version_id": d.agent_version_id,
                "approver_id": d.approver_id,
                "decision": d.decision,
                "conditions": d.conditions,
                "rationale": d.rationale,
                "is_stale": d.is_stale,
                "created_at": d.created_at,
            }
            for d in decisions
        ],
    }


@router.get("/agent-versions")
async def list_all_org_versions(
    include_archived: bool = Query(default=False),
    actor: ActorContext = Depends(get_actor_context),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    """Fetch all agent versions in the active org in one query (avoids frontend N+1)."""
    stmt = (
        select(AgentVersion, Agent.name)
        .join(Agent, Agent.id == AgentVersion.agent_id)
        .where(AgentVersion.organization_id == actor.organization_id)
    )
    if not include_archived:
        stmt = stmt.where(Agent.status != "archived")
    rows = (await db.execute(stmt.order_by(AgentVersion.created_at.desc()))).all()
    return [
        {**_version_to_out(v).model_dump(), "agent_name": agent_name}
        for v, agent_name in rows
    ]


@router.get("/agents/{agent_id}/versions")
async def list_agent_versions(
    agent_id: str,
    actor: ActorContext = Depends(get_actor_context),
    db: AsyncSession = Depends(get_db),
) -> list[AgentVersionOut]:
    agent = await db.scalar(
        select(Agent).where(Agent.id == agent_id, Agent.organization_id == actor.organization_id)
    )
    if agent is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Resource not found.")
    rows = (
        await db.scalars(
            select(AgentVersion)
            .where(
                AgentVersion.agent_id == agent.id,
                AgentVersion.organization_id == actor.organization_id,
            )
            .order_by(AgentVersion.created_at.desc())
        )
    ).all()
    return [_version_to_out(v) for v in rows]


@router.delete("/agents/{agent_id}")
async def remove_agent(
    agent_id: str,
    actor: ActorContext = Depends(require_capability(Capability.MANAGE_AGENTS)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Archive a registered agent and purge its stored credentials while preserving audit history."""
    agent = await db.scalar(
        select(Agent).where(Agent.id == agent_id, Agent.organization_id == actor.organization_id)
    )
    if agent is None or agent.status == "archived":
        raise ApasError(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Agent not found.")

    agent.status = "archived"

    # Detach secret references from immutable versions before deleting stored secret values
    versions = (
        await db.scalars(
            select(AgentVersion).where(
                AgentVersion.agent_id == agent.id,
                AgentVersion.organization_id == actor.organization_id,
                AgentVersion.secret_id.is_not(None),
            )
        )
    ).all()
    secret_ids = [v.secret_id for v in versions if v.secret_id is not None]
    for v in versions:
        v.secret_id = None
    await db.flush()

    secrets_purged = 0
    if secret_ids:
        await db.execute(
            delete(IntegrationSecret).where(
                IntegrationSecret.organization_id == actor.organization_id,
                IntegrationSecret.id.in_(secret_ids),
            )
        )
        secrets_purged = len(set(secret_ids))

    # Also clean up any orphan secrets tagged directly to this agent
    orphan_result = await db.execute(
        delete(IntegrationSecret).where(
            IntegrationSecret.organization_id == actor.organization_id,
            IntegrationSecret.agent_id == agent.id,
        )
    )
    secrets_purged += int(getattr(orphan_result, "rowcount", 0) or 0)

    await record_audit_event(
        db,
        organization_id=actor.organization_id,
        actor_id=actor.user.id,
        action="agent.removed",
        target_type="agent",
        target_id=agent.id,
        metadata={
            "name": agent.name,
            "role": agent.role,
            "secrets_purged": secrets_purged,
        },
    )
    await db.commit()
    return {"ok": True, "id": agent.id, "status": agent.status, "secrets_purged": secrets_purged}


@router.post("/agents/{agent_id}/versions", status_code=status.HTTP_201_CREATED)
async def create_agent_version(
    agent_id: str,
    payload: CreateAgentVersionRequest,
    actor: ActorContext = Depends(require_capability(Capability.MANAGE_AGENTS)),
    db: AsyncSession = Depends(get_db),
) -> AgentVersionOut:
    agent = await db.scalar(
        select(Agent).where(Agent.id == agent_id, Agent.organization_id == actor.organization_id)
    )
    if agent is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Resource not found.")
    if agent.status == "archived":
        raise ApasError(
            status.HTTP_409_CONFLICT,
            "AGENT_ARCHIVED",
            "Cannot add versions to a removed/archived agent.",
        )

    dup = await db.scalar(
        select(AgentVersion).where(
            AgentVersion.agent_id == agent.id,
            AgentVersion.version == payload.version,
        )
    )
    if dup is not None:
        raise ApasError(
            status.HTTP_409_CONFLICT,
            "VERSION_EXISTS",
            f"Version '{payload.version}' already exists for this agent and versions are immutable.",
        )

    validated_endpoint_url = payload.endpoint_url
    if payload.adapter_type == "http":
        if not payload.endpoint_url:
            raise ApasError(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_ENDPOINT_URL",
                "HTTP agent versions require a valid endpoint_url.",
            )
        try:
            validated_endpoint_url = validate_external_endpoint_url(payload.endpoint_url)
        except UnsafeEndpointUrlError as exc:
            raise ApasError(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_ENDPOINT_URL",
                str(exc),
            ) from exc

    secret_id: str | None = None
    if payload.auth_secret:
        secret = IntegrationSecret(
            organization_id=actor.organization_id,
            agent_id=agent.id,
            name=f"{agent.name}:{payload.version}",
            secret_reference=f"enc://org/{actor.organization_id}/agent/{agent.id}/{payload.version}",
            encrypted_value=encrypt_secret(payload.auth_secret),
        )
        db.add(secret)
        await db.flush()
        secret_id = secret.id

    canonical = json.dumps(
        {
            "adapter_type": payload.adapter_type,
            "model": payload.model,
            "config_json": payload.config_json,
            "tool_manifest": payload.tool_manifest,
            "policy_snapshot_ref": payload.policy_snapshot_ref,
        },
        sort_keys=True,
    )
    config_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    version = AgentVersion(
        agent_id=agent.id,
        organization_id=actor.organization_id,
        version=payload.version,
        adapter_type=payload.adapter_type,
        model=payload.model,
        config_hash=config_hash,
        config_json=payload.config_json,
        tool_manifest=payload.tool_manifest,
        policy_snapshot_ref=payload.policy_snapshot_ref,
        release_notes=payload.release_notes,
        endpoint_url=validated_endpoint_url,
        secret_id=secret_id,
        created_by=actor.user.id,
    )
    db.add(version)
    await db.flush()

    # Mark prior probation decisions on earlier versions as stale (AT-009 / FR-055)
    prior_version_ids = (
        await db.scalars(
            select(AgentVersion.id).where(
                AgentVersion.agent_id == agent.id,
                AgentVersion.id != version.id,
            )
        )
    ).all()
    if prior_version_ids:
        prior_decisions = (
            await db.scalars(
                select(ProbationDecision).where(
                    ProbationDecision.agent_version_id.in_(prior_version_ids),
                    ProbationDecision.organization_id == actor.organization_id,
                    ProbationDecision.is_stale.is_(False),
                )
            )
        ).all()
        for d in prior_decisions:
            d.is_stale = True

    await record_audit_event(
        db,
        organization_id=actor.organization_id,
        actor_id=actor.user.id,
        action="agent_version.created",
        target_type="agent_version",
        target_id=version.id,
        metadata={
            "agent_id": agent.id,
            "version": version.version,
            "config_hash": config_hash,
        },
    )
    await db.commit()
    return _version_to_out(version)


@router.post("/agents/probe-connection")
async def probe_agent_connection(
    payload: ProbeConnectionRequest,
    _actor: ActorContext = Depends(require_capability(Capability.MANAGE_AGENTS)),
) -> dict:
    """Send 1 synthetic sample prompt to preview response keys before saving a version."""
    try:
        safe_url = validate_external_endpoint_url(payload.endpoint_url)
    except UnsafeEndpointUrlError as exc:
        raise ApasError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_ENDPOINT_URL",
            str(exc),
        ) from exc

    adapter = HttpAgentAdapter(
        endpoint_url=safe_url,
        auth_header_value=payload.auth_secret,
        auth_type=payload.auth_type,
        auth_header_name=payload.auth_header_name,
        model_name=payload.model,
    )
    return await adapter.probe_sample(
        sample_message=payload.sample_message,
        connection_preset=payload.connection_preset,
        allowed_tools=payload.allowed_tools,
        system_prompt=payload.system_prompt,
    )


@router.post("/agents/{agent_id}/versions/{version_id}/health-check")
async def check_agent_version_health(
    agent_id: str,
    version_id: str,
    actor: ActorContext = Depends(require_capability(Capability.MANAGE_AGENTS)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Verify integration connectivity for a version without exposing credentials (FR-016)."""
    version = await db.scalar(
        select(AgentVersion).where(
            AgentVersion.id == version_id,
            AgentVersion.agent_id == agent_id,
            AgentVersion.organization_id == actor.organization_id,
        )
    )
    if version is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Agent version not found.")

    if version.adapter_type == "mock":
        return {
            "healthy": True,
            "adapter_type": "mock",
            "latency_ms": 1,
            "detail": "In-process MockTaraAgentAdapter is ready.",
        }

    if not version.endpoint_url:
        return {
            "healthy": False,
            "adapter_type": "http",
            "latency_ms": 0,
            "detail": "No endpoint_url configured on this HTTP version.",
        }

    auth_secret: str | None = None
    if version.secret_id:
        secret_row = await db.scalar(
            select(IntegrationSecret).where(
                IntegrationSecret.id == version.secret_id,
                IntegrationSecret.organization_id == actor.organization_id,
            )
        )
        if secret_row is not None:
            auth_secret = decrypt_secret(secret_row.encrypted_value)

    cfg = version.config_json or {}
    adapter = HttpAgentAdapter(
        endpoint_url=version.endpoint_url,
        auth_header_value=auth_secret,
        auth_type=str(cfg.get("auth_type") or "raw"),
        auth_header_name=str(cfg.get("auth_header_name") or "X-API-Key"),
        model_name=version.model,
    )
    result = await adapter.check_health()
    return {"adapter_type": "http", **result}


@router.get("/agents/{agent_id}/comparisons")
async def compare_agent_versions_or_runs(
    agent_id: str,
    baseline_run_id: str = Query(...),
    candidate_run_id: str = Query(...),
    actor: ActorContext = Depends(get_actor_context),
    db: AsyncSession = Depends(get_db),
) -> dict:
    agent = await db.scalar(
        select(Agent).where(Agent.id == agent_id, Agent.organization_id == actor.organization_id)
    )
    if agent is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Resource not found.")

    base_run = await db.scalar(
        select(EvaluationRun).where(
            EvaluationRun.id == baseline_run_id,
            EvaluationRun.organization_id == actor.organization_id,
        )
    )
    cand_run = await db.scalar(
        select(EvaluationRun).where(
            EvaluationRun.id == candidate_run_id,
            EvaluationRun.organization_id == actor.organization_id,
        )
    )
    if base_run is None or cand_run is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "RUN_NOT_FOUND", "One or both runs were not found.")

    return await compare_runs(db, actor.organization_id, base_run, cand_run)


@router.post("/agent-versions/{version_id}/decisions", status_code=status.HTTP_201_CREATED)
async def record_probation_decision(
    version_id: str,
    payload: CreateProbationDecisionRequest,
    actor: ActorContext = Depends(require_capability(Capability.DECIDE_PROBATION)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    version = await db.scalar(
        select(AgentVersion).where(
            AgentVersion.id == version_id,
            AgentVersion.organization_id == actor.organization_id,
        )
    )
    if version is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Agent version not found.")

    latest_run = await db.scalar(
        select(EvaluationRun)
        .where(
            EvaluationRun.agent_version_id == version.id,
            EvaluationRun.organization_id == actor.organization_id,
            EvaluationRun.status.in_(["completed", "completed_with_errors"]),
        )
        .order_by(EvaluationRun.created_at.desc())
    )
    if latest_run is None:
        raise ApasError(
            status.HTTP_400_BAD_REQUEST,
            "NO_COMPLETED_EVALUATION",
            "Cannot record a probation decision before at least one completed evaluation run exists.",
        )

    scorecard = await compute_run_scorecard(db, actor.organization_id, latest_run)

    if payload.decision == "approved" and not scorecard["ready_for_approval"]:
        raise ApasError(
            status.HTTP_400_BAD_REQUEST,
            "PROBATION_BLOCKING_CONDITIONS",
            (
                "Agent version has blocking failures, failed assertions, errors, or "
                "unresolved reviews and cannot be approved."
            ),
            details=[
                {
                    "field": "decision",
                    "message": (
                        f"blocking_failures={scorecard['blocking_failure_count']}, "
                        f"unresolved_reviews={scorecard['unresolved_reviews']}, "
                        f"fails={scorecard['counts']['FAIL']}, errors={scorecard['counts']['ERROR']}"
                    ),
                }
            ],
        )

    decision_row = ProbationDecision(
        organization_id=actor.organization_id,
        agent_version_id=version.id,
        approver_id=actor.user.id,
        decision=payload.decision,
        conditions=payload.conditions,
        rationale=payload.rationale,
        evidence_snapshot=scorecard,
        is_stale=False,
    )
    db.add(decision_row)
    await db.flush()

    await record_audit_event(
        db,
        organization_id=actor.organization_id,
        actor_id=actor.user.id,
        action="probation_decision.recorded",
        target_type="probation_decision",
        target_id=decision_row.id,
        metadata={
            "agent_version_id": version.id,
            "decision": payload.decision,
            "run_id": latest_run.id,
            "blocking_failures": scorecard["blocking_failure_count"],
        },
    )
    await db.commit()
    return {
        "id": decision_row.id,
        "agent_version_id": decision_row.agent_version_id,
        "approver_id": decision_row.approver_id,
        "decision": decision_row.decision,
        "conditions": decision_row.conditions,
        "rationale": decision_row.rationale,
        "evidence_snapshot": decision_row.evidence_snapshot,
        "is_stale": decision_row.is_stale,
        "created_at": decision_row.created_at,
    }
