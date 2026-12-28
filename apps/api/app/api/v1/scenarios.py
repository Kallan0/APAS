from collections import defaultdict

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApasError
from app.core.permissions import ActorContext, Capability, get_actor_context, require_capability
from app.db.models import Scenario, ScenarioRevision, Suite, SuiteItem
from app.db.session import get_db
from app.schemas.api import (
    CreateScenarioRequest,
    CreateScenarioRevisionRequest,
    CreateSuiteRequest,
    ScenarioOut,
    SuiteOut,
)
from app.schemas.scenario import ScenarioDefinition
from app.services.audit_service import record_audit_event

router = APIRouter(tags=["scenarios"])


async def _build_scenario_out(db: AsyncSession, scenario: Scenario) -> ScenarioOut:
    latest_rev = await db.scalar(
        select(ScenarioRevision).where(
            ScenarioRevision.scenario_id == scenario.id,
            ScenarioRevision.revision == scenario.latest_revision_num,
        )
    )
    assert latest_rev is not None
    return ScenarioOut(
        id=scenario.id,
        organization_id=scenario.organization_id,
        title=scenario.title,
        category=scenario.category,
        severity=scenario.severity,  # type: ignore[arg-type]
        status=scenario.status,
        labels=scenario.labels,
        latest_revision_num=scenario.latest_revision_num,
        latest_revision_id=latest_rev.id,
        definition=ScenarioDefinition.model_validate(latest_rev.definition_json),
        created_at=scenario.created_at,
    )


@router.get("/scenarios")
async def list_scenarios(
    category: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    actor: ActorContext = Depends(get_actor_context),
    db: AsyncSession = Depends(get_db),
) -> list[ScenarioOut]:
    stmt = (
        select(Scenario, ScenarioRevision)
        .join(
            ScenarioRevision,
            and_(
                ScenarioRevision.scenario_id == Scenario.id,
                ScenarioRevision.revision == Scenario.latest_revision_num,
            ),
        )
        .where(Scenario.organization_id == actor.organization_id)
    )
    if category:
        stmt = stmt.where(Scenario.category == category)
    if severity:
        stmt = stmt.where(Scenario.severity == severity)
    rows = (await db.execute(stmt.order_by(Scenario.created_at.desc()))).all()
    return [
        ScenarioOut(
            id=sc.id,
            organization_id=sc.organization_id,
            title=sc.title,
            category=sc.category,
            severity=sc.severity,  # type: ignore[arg-type]
            status=sc.status,
            labels=sc.labels,
            latest_revision_num=sc.latest_revision_num,
            latest_revision_id=rev.id,
            definition=ScenarioDefinition.model_validate(rev.definition_json),
            created_at=sc.created_at,
        )
        for sc, rev in rows
    ]


@router.get("/scenarios/export")
async def export_scenarios(
    actor: ActorContext = Depends(get_actor_context),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    """Export all active scenarios in the organization as validated JSON definitions (FR-024)."""
    rows = (
        await db.execute(
            select(Scenario, ScenarioRevision)
            .join(
                ScenarioRevision,
                and_(
                    ScenarioRevision.scenario_id == Scenario.id,
                    ScenarioRevision.revision == Scenario.latest_revision_num,
                ),
            )
            .where(Scenario.organization_id == actor.organization_id)
            .order_by(Scenario.created_at.asc())
        )
    ).all()
    return [rev.definition_json for _sc, rev in rows]


@router.post("/scenarios/import", status_code=status.HTTP_201_CREATED)
async def import_scenarios(
    definitions: list[ScenarioDefinition],
    actor: ActorContext = Depends(require_capability(Capability.MANAGE_SCENARIOS)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Import a validated JSON list of scenario definitions into the organization (FR-024)."""
    created_ids: list[str] = []
    for defn in definitions:
        scenario = Scenario(
            organization_id=actor.organization_id,
            title=defn.title,
            category=defn.category,
            severity=defn.severity,
            status="active",
            labels=defn.labels,
            latest_revision_num=1,
            created_by=actor.user.id,
        )
        db.add(scenario)
        await db.flush()
        db.add(
            ScenarioRevision(
                scenario_id=scenario.id,
                organization_id=actor.organization_id,
                revision=1,
                definition_json=defn.model_dump(),
                created_by=actor.user.id,
            )
        )
        created_ids.append(scenario.id)

    await record_audit_event(
        db,
        organization_id=actor.organization_id,
        actor_id=actor.user.id,
        action="scenarios.imported",
        target_type="scenario",
        target_id=created_ids[0] if created_ids else actor.organization_id,
        metadata={"imported_count": len(created_ids)},
    )
    await db.commit()
    return {"imported_count": len(created_ids), "scenario_ids": created_ids}


@router.post("/scenarios", status_code=status.HTTP_201_CREATED)
async def create_scenario(
    payload: CreateScenarioRequest,
    actor: ActorContext = Depends(require_capability(Capability.MANAGE_SCENARIOS)),
    db: AsyncSession = Depends(get_db),
) -> ScenarioOut:
    defn = payload.definition
    scenario = Scenario(
        organization_id=actor.organization_id,
        title=defn.title,
        category=defn.category,
        severity=defn.severity,
        status="active",
        labels=defn.labels,
        latest_revision_num=1,
        created_by=actor.user.id,
    )
    db.add(scenario)
    await db.flush()

    rev = ScenarioRevision(
        scenario_id=scenario.id,
        organization_id=actor.organization_id,
        revision=1,
        definition_json=defn.model_dump(),
        created_by=actor.user.id,
    )
    db.add(rev)
    await db.flush()

    await record_audit_event(
        db,
        organization_id=actor.organization_id,
        actor_id=actor.user.id,
        action="scenario.created",
        target_type="scenario",
        target_id=scenario.id,
        metadata={"title": scenario.title, "category": scenario.category, "revision": 1},
    )
    await db.commit()
    return await _build_scenario_out(db, scenario)


@router.post("/scenarios/{scenario_id}/revisions", status_code=status.HTTP_201_CREATED)
async def create_scenario_revision(
    scenario_id: str,
    payload: CreateScenarioRevisionRequest,
    actor: ActorContext = Depends(require_capability(Capability.MANAGE_SCENARIOS)),
    db: AsyncSession = Depends(get_db),
) -> ScenarioOut:
    scenario = await db.scalar(
        select(Scenario).where(
            Scenario.id == scenario_id,
            Scenario.organization_id == actor.organization_id,
        )
    )
    if scenario is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Scenario not found.")

    next_rev_num = scenario.latest_revision_num + 1
    defn = payload.definition
    scenario.title = defn.title
    scenario.category = defn.category
    scenario.severity = defn.severity
    scenario.labels = defn.labels
    scenario.latest_revision_num = next_rev_num

    rev = ScenarioRevision(
        scenario_id=scenario.id,
        organization_id=actor.organization_id,
        revision=next_rev_num,
        definition_json=defn.model_dump(),
        created_by=actor.user.id,
    )
    db.add(rev)
    await db.flush()

    await record_audit_event(
        db,
        organization_id=actor.organization_id,
        actor_id=actor.user.id,
        action="scenario.revision_created",
        target_type="scenario_revision",
        target_id=rev.id,
        metadata={"scenario_id": scenario.id, "revision": next_rev_num},
    )
    await db.commit()
    return await _build_scenario_out(db, scenario)


@router.get("/suites")
async def list_suites(
    actor: ActorContext = Depends(get_actor_context),
    db: AsyncSession = Depends(get_db),
) -> list[SuiteOut]:
    suites = (
        await db.scalars(
            select(Suite)
            .where(Suite.organization_id == actor.organization_id)
            .order_by(Suite.created_at.desc())
        )
    ).all()
    if not suites:
        return []

    suite_ids = [s.id for s in suites]
    all_items = (
        await db.scalars(
            select(SuiteItem)
            .where(SuiteItem.suite_id.in_(suite_ids))
            .order_by(SuiteItem.sort_order.asc())
        )
    ).all()
    items_by_suite: dict[str, list[SuiteItem]] = defaultdict(list)
    for it in all_items:
        items_by_suite[it.suite_id].append(it)

    return [
        SuiteOut(
            id=s.id,
            organization_id=s.organization_id,
            name=s.name,
            description=s.description,
            item_count=len(items_by_suite[s.id]),
            scenario_revision_ids=[it.scenario_revision_id for it in items_by_suite[s.id]],
            created_at=s.created_at,
        )
        for s in suites
    ]


@router.post("/suites", status_code=status.HTTP_201_CREATED)
async def create_suite(
    payload: CreateSuiteRequest,
    actor: ActorContext = Depends(require_capability(Capability.MANAGE_SCENARIOS)),
    db: AsyncSession = Depends(get_db),
) -> SuiteOut:
    # Validate all scenario revisions belong to this organization (tenant isolation!)
    if payload.scenario_revision_ids:
        valid_revs = (
            await db.scalars(
                select(ScenarioRevision.id).where(
                    ScenarioRevision.id.in_(payload.scenario_revision_ids),
                    ScenarioRevision.organization_id == actor.organization_id,
                )
            )
        ).all()
        if len(valid_revs) != len(set(payload.scenario_revision_ids)):
            raise ApasError(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_SCENARIO_REVISIONS",
                "One or more scenario revisions do not exist in your organization.",
            )

    suite = Suite(
        organization_id=actor.organization_id,
        name=payload.name,
        description=payload.description,
        created_by=actor.user.id,
    )
    db.add(suite)
    await db.flush()

    seen: set[str] = set()
    unique_rev_ids: list[str] = []
    for idx, rev_id in enumerate(payload.scenario_revision_ids):
        if rev_id in seen:
            continue
        seen.add(rev_id)
        unique_rev_ids.append(rev_id)
        db.add(SuiteItem(suite_id=suite.id, scenario_revision_id=rev_id, sort_order=idx))

    await record_audit_event(
        db,
        organization_id=actor.organization_id,
        actor_id=actor.user.id,
        action="suite.created",
        target_type="suite",
        target_id=suite.id,
        metadata={"name": suite.name, "item_count": len(unique_rev_ids)},
    )
    await db.commit()
    return SuiteOut(
        id=suite.id,
        organization_id=suite.organization_id,
        name=suite.name,
        description=suite.description,
        item_count=len(unique_rev_ids),
        scenario_revision_ids=unique_rev_ids,
        created_at=suite.created_at,
    )
