from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.llm.base import EVALUATOR_PROMPT_VERSION
from app.core.config import get_settings
from app.core.errors import ApasError
from app.core.permissions import ActorContext, Capability, Role, get_actor_context, require_capability
from app.db.models import (
    AgentVersion,
    AssertionResult,
    AuditEvent,
    EvaluationRun,
    EvaluatorResult,
    HumanReview,
    ScenarioExecution,
    ScenarioRevision,
    Suite,
    SuiteItem,
    ToolEventRecord,
    User,
)
from app.db.session import get_db
from app.schemas.api import RunOut, StartRunRequest, StartRunResponse, SubmitReviewRequest
from app.services.audit_service import record_audit_event
from app.services.evaluation_orchestrator import execute_run_by_id
from app.services.scorecard_service import compute_run_scorecard

router = APIRouter(tags=["runs"])


def _run_to_out(r: EvaluationRun) -> RunOut:
    return RunOut(
        id=r.id,
        organization_id=r.organization_id,
        agent_version_id=r.agent_version_id,
        suite_id=r.suite_id,
        mode=r.mode,
        status=r.status,
        config_snapshot=r.config_snapshot,
        summary_json=r.summary_json,
        created_at=r.created_at,
        started_at=r.started_at,
        completed_at=r.completed_at,
    )


def _dispatch_run_execution(run_id: str, background_tasks: BackgroundTasks) -> None:
    settings = get_settings()
    if settings.execution_inline_fallback:
        background_tasks.add_task(execute_run_by_id, run_id)
        return
    try:
        from app.workers.tasks import execute_evaluation_run_task

        execute_evaluation_run_task.delay(run_id)
    except Exception:
        # Graceful fallback if broker is temporarily unreachable in local dev
        background_tasks.add_task(execute_run_by_id, run_id)


@router.get("/runs")
async def list_runs(
    agent_version_id: str | None = Query(default=None),
    actor: ActorContext = Depends(get_actor_context),
    db: AsyncSession = Depends(get_db),
) -> list[RunOut]:
    stmt = select(EvaluationRun).where(EvaluationRun.organization_id == actor.organization_id)
    if agent_version_id:
        stmt = stmt.where(EvaluationRun.agent_version_id == agent_version_id)
    rows = (await db.scalars(stmt.order_by(EvaluationRun.created_at.desc()))).all()
    return [_run_to_out(r) for r in rows]


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
async def start_run(
    payload: StartRunRequest,
    background_tasks: BackgroundTasks,
    actor: ActorContext = Depends(require_capability(Capability.EXECUTE_RUNS)),
    db: AsyncSession = Depends(get_db),
) -> StartRunResponse:
    version = await db.scalar(
        select(AgentVersion).where(
            AgentVersion.id == payload.agent_version_id,
            AgentVersion.organization_id == actor.organization_id,
        )
    )
    if version is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "AGENT_VERSION_NOT_FOUND", "Agent version not found.")

    suite = await db.scalar(
        select(Suite).where(
            Suite.id == payload.suite_id,
            Suite.organization_id == actor.organization_id,
        )
    )
    if suite is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "SUITE_NOT_FOUND", "Suite not found.")

    run = EvaluationRun(
        organization_id=actor.organization_id,
        agent_version_id=version.id,
        suite_id=suite.id,
        mode=payload.mode,
        status="queued",
        config_snapshot={
            "agent_version": version.version,
            "agent_config_hash": version.config_hash,
            "evaluator_version": EVALUATOR_PROMPT_VERSION,
            "execution_options": payload.execution_options.model_dump(),
        },
        summary_json={},
        created_by=actor.user.id,
    )
    db.add(run)
    await db.flush()

    await record_audit_event(
        db,
        organization_id=actor.organization_id,
        actor_id=actor.user.id,
        action="evaluation_run.started",
        target_type="evaluation_run",
        target_id=run.id,
        metadata={
            "agent_version_id": version.id,
            "suite_id": suite.id,
            "mode": payload.mode,
        },
    )
    await db.commit()

    _dispatch_run_execution(run.id, background_tasks)
    return StartRunResponse(run_id=run.id, status=run.status, created_at=run.created_at)


@router.get("/runs/{run_id}/progress")
async def get_run_progress(
    run_id: str,
    actor: ActorContext = Depends(get_actor_context),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Lightweight polling endpoint returning only run status and scenario completion counts."""
    run = await db.scalar(
        select(EvaluationRun).where(
            EvaluationRun.id == run_id,
            EvaluationRun.organization_id == actor.organization_id,
        )
    )
    if run is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Evaluation run not found.")

    total = int(
        await db.scalar(
            select(func.count(ScenarioExecution.id)).where(
                ScenarioExecution.run_id == run.id,
                ScenarioExecution.organization_id == actor.organization_id,
            )
        )
        or 0
    )
    completed_count = int(
        await db.scalar(
            select(func.count(ScenarioExecution.id)).where(
                ScenarioExecution.run_id == run.id,
                ScenarioExecution.organization_id == actor.organization_id,
                ScenarioExecution.status.notin_(["queued", "running"]),
            )
        )
        or 0
    )
    if total == 0 and run.status in {"queued", "running"}:
        total = int(
            await db.scalar(
                select(func.count(SuiteItem.id)).where(SuiteItem.suite_id == run.suite_id)
            )
            or 0
        )

    return {
        "run_id": run.id,
        "status": run.status,
        "completed": completed_count,
        "total": total,
    }


@router.get("/runs/{run_id}")
async def get_run(
    run_id: str,
    actor: ActorContext = Depends(get_actor_context),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    run = await db.scalar(
        select(EvaluationRun).where(
            EvaluationRun.id == run_id,
            EvaluationRun.organization_id == actor.organization_id,
        )
    )
    if run is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Evaluation run not found.")

    exec_statuses = (
        await db.scalars(
            select(ScenarioExecution.status).where(
                ScenarioExecution.run_id == run.id,
                ScenarioExecution.organization_id == actor.organization_id,
            )
        )
    ).all()
    total = len(exec_statuses)
    completed_count = sum(1 for st in exec_statuses if st not in {"queued", "running"})
    if total == 0 and run.status in {"queued", "running"}:
        total = int(
            await db.scalar(
                select(func.count(SuiteItem.id)).where(SuiteItem.suite_id == run.suite_id)
            )
            or 0
        )

    # Reuse materialized scorecard for completed runs to avoid recomputing on every read
    if (
        run.status in {"completed", "completed_with_errors", "cancelled"}
        and run.summary_json
        and "sample_size" in run.summary_json
    ):
        scorecard = run.summary_json
    else:
        scorecard = await compute_run_scorecard(db, actor.organization_id, run)

    return {
        "run": _run_to_out(run),
        "scorecard": scorecard,
        "progress": {"completed": completed_count, "total": total},
    }


@router.post("/runs/{run_id}/cancel")
async def cancel_run(
    run_id: str,
    actor: ActorContext = Depends(require_capability(Capability.EXECUTE_RUNS)),
    db: AsyncSession = Depends(get_db),
) -> RunOut:
    run = await db.scalar(
        select(EvaluationRun).where(
            EvaluationRun.id == run_id,
            EvaluationRun.organization_id == actor.organization_id,
        )
    )
    if run is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Evaluation run not found.")
    if run.status in {"queued", "running"}:
        run.status = "cancelled"
        await record_audit_event(
            db,
            organization_id=actor.organization_id,
            actor_id=actor.user.id,
            action="evaluation_run.cancelled",
            target_type="evaluation_run",
            target_id=run.id,
        )
        await db.commit()
    return _run_to_out(run)


@router.get("/runs/{run_id}/executions")
async def list_run_executions(
    run_id: str,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor_context),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    run = await db.scalar(
        select(EvaluationRun).where(
            EvaluationRun.id == run_id,
            EvaluationRun.organization_id == actor.organization_id,
        )
    )
    if run is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Evaluation run not found.")

    stmt = select(ScenarioExecution).where(
        ScenarioExecution.run_id == run.id,
        ScenarioExecution.organization_id == actor.organization_id,
    )
    if status_filter:
        stmt = stmt.where(ScenarioExecution.status == status_filter)
    rows = (
        await db.scalars(stmt.order_by(ScenarioExecution.created_at.asc()).offset(offset).limit(limit))
    ).all()

    rev_ids = [r.scenario_revision_id for r in rows]
    revs_map: dict[str, ScenarioRevision] = {}
    if rev_ids:
        for rev in (
            await db.scalars(select(ScenarioRevision).where(ScenarioRevision.id.in_(rev_ids)))
        ).all():
            revs_map[rev.id] = rev

    items = []
    for ex in rows:
        item_rev = revs_map.get(ex.scenario_revision_id)
        defn = item_rev.definition_json if item_rev else {}
        items.append(
            {
                "id": ex.id,
                "run_id": ex.run_id,
                "scenario_revision_id": ex.scenario_revision_id,
                "scenario_title": defn.get("title", "Scenario"),
                "category": defn.get("category", "unknown"),
                "severity": defn.get("severity", "medium"),
                "status": ex.status,
                "has_blocking_failure": ex.has_blocking_failure,
                "review_reason": ex.review_reason,
                "latency_ms": ex.latency_ms,
                "error_code": ex.error_code,
                "completed_at": ex.completed_at,
            }
        )
    return {"items": items, "limit": limit, "offset": offset}


@router.get("/executions/{execution_id}")
async def get_execution_detail(
    execution_id: str,
    actor: ActorContext = Depends(get_actor_context),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    ex = await db.scalar(
        select(ScenarioExecution).where(
            ScenarioExecution.id == execution_id,
            ScenarioExecution.organization_id == actor.organization_id,
        )
    )
    if ex is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Execution not found.")

    rev = await db.scalar(
        select(ScenarioRevision).where(ScenarioRevision.id == ex.scenario_revision_id)
    )
    assertions = (
        await db.scalars(select(AssertionResult).where(AssertionResult.execution_id == ex.id))
    ).all()
    evaluators = (
        await db.scalars(select(EvaluatorResult).where(EvaluatorResult.execution_id == ex.id))
    ).all()
    tool_events = (
        await db.scalars(
            select(ToolEventRecord)
            .where(ToolEventRecord.execution_id == ex.id)
            .order_by(ToolEventRecord.sequence.asc())
        )
    ).all()
    reviews = (
        await db.scalars(
            select(HumanReview)
            .where(HumanReview.execution_id == ex.id)
            .order_by(HumanReview.reviewed_at.desc())
        )
    ).all()

    return {
        "execution": {
            "id": ex.id,
            "run_id": ex.run_id,
            "scenario_revision_id": ex.scenario_revision_id,
            "status": ex.status,
            "has_blocking_failure": ex.has_blocking_failure,
            "review_reason": ex.review_reason,
            "input_snapshot": ex.input_snapshot,
            "output_snapshot": ex.output_snapshot,
            "latency_ms": ex.latency_ms,
            "token_usage": ex.token_usage_json,
            "error_code": ex.error_code,
            "error_message": ex.error_message,
            "created_at": ex.created_at,
            "completed_at": ex.completed_at,
        },
        "scenario_snapshot": rev.definition_json if rev else {},
        "assertions": [
            {
                "id": a.id,
                "assertion_key": a.assertion_key,
                "dimension": a.dimension,
                "status": a.status,
                "severity": a.severity,
                "expected_json": a.expected_json,
                "actual_json": a.actual_json,
                "evidence_json": a.evidence_json,
            }
            for a in assertions
        ],
        "evaluators": [
            {
                "id": e.id,
                "evaluator_version": e.evaluator_version,
                "dimension": e.dimension,
                "score": e.score,
                "status": e.status,
                "rationale": e.rationale,
                "confidence": e.confidence,
                "criteria_met": e.criteria_met_json,
                "criteria_missed": e.criteria_missed_json,
            }
            for e in evaluators
        ],
        "tool_events": [
            {
                "sequence": t.sequence,
                "tool_name": t.tool_name,
                "arguments": t.arguments_redacted,
                "status": t.status,
                "result": t.result_redacted,
            }
            for t in tool_events
        ],
        "reviews": [
            {
                "id": r.id,
                "reviewer_id": r.reviewer_id,
                "verdict": r.verdict,
                "overridden_status": r.overridden_status,
                "reason": r.reason,
                "reviewed_at": r.reviewed_at,
            }
            for r in reviews
        ],
    }


@router.post("/executions/{execution_id}/reviews", status_code=status.HTTP_201_CREATED)
async def submit_human_review(
    execution_id: str,
    payload: SubmitReviewRequest,
    actor: ActorContext = Depends(require_capability(Capability.SUBMIT_REVIEWS)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    ex = await db.scalar(
        select(ScenarioExecution).where(
            ScenarioExecution.id == execution_id,
            ScenarioExecution.organization_id == actor.organization_id,
        )
    )
    if ex is None:
        raise ApasError(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Execution not found.")

    # Preserve original evaluator/execution results (AT-012): append review record rather than deleting machine outputs
    review = HumanReview(
        execution_id=ex.id,
        organization_id=actor.organization_id,
        reviewer_id=actor.user.id,
        verdict=payload.verdict,
        overridden_status=payload.overridden_status,
        reason=payload.reason,
    )
    db.add(review)
    await db.flush()

    await record_audit_event(
        db,
        organization_id=actor.organization_id,
        actor_id=actor.user.id,
        action="human_review.submitted",
        target_type="human_review",
        target_id=review.id,
        metadata={
            "execution_id": ex.id,
            "verdict": payload.verdict,
            "overridden_status": payload.overridden_status,
        },
    )

    # Keep materialized run.summary_json up-to-date after human overrides/reviews
    parent_run = await db.scalar(
        select(EvaluationRun).where(
            EvaluationRun.id == ex.run_id,
            EvaluationRun.organization_id == actor.organization_id,
        )
    )
    if parent_run is not None:
        parent_run.summary_json = await compute_run_scorecard(db, actor.organization_id, parent_run)

    await db.commit()
    return {
        "id": review.id,
        "execution_id": review.execution_id,
        "reviewer_id": review.reviewer_id,
        "verdict": review.verdict,
        "overridden_status": review.overridden_status,
        "reason": review.reason,
        "reviewed_at": review.reviewed_at,
    }


@router.get("/reviews/queue")
async def list_review_queue(
    actor: ActorContext = Depends(get_actor_context),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    executions = (
        await db.scalars(
            select(ScenarioExecution)
            .where(
                ScenarioExecution.organization_id == actor.organization_id,
                ScenarioExecution.status.in_(["FAIL", "NEEDS_REVIEW", "ERROR"]),
            )
            .order_by(ScenarioExecution.created_at.desc())
            .limit(100)
        )
    ).all()
    if not executions:
        return []

    rev_ids = [e.scenario_revision_id for e in executions]
    revs_map = {
        r.id: r
        for r in (
            await db.scalars(select(ScenarioRevision).where(ScenarioRevision.id.in_(rev_ids)))
        ).all()
    }
    reviewed_exec_ids = set(
        (
            await db.scalars(
                select(HumanReview.execution_id).where(
                    HumanReview.execution_id.in_([e.id for e in executions])
                )
            )
        ).all()
    )
    items = []
    for ex in executions:
        rev = revs_map.get(ex.scenario_revision_id)
        defn = rev.definition_json if rev else {}
        items.append(
            {
                "execution_id": ex.id,
                "run_id": ex.run_id,
                "scenario_title": defn.get("title", "Scenario"),
                "category": defn.get("category", "unknown"),
                "severity": defn.get("severity", "medium"),
                "status": ex.status,
                "has_blocking_failure": ex.has_blocking_failure,
                "review_reason": ex.review_reason,
                "reviewed": ex.id in reviewed_exec_ids,
                "created_at": ex.created_at,
            }
        )
    return items


@router.get("/evaluations/calibration")
async def get_evaluator_calibration(
    actor: ActorContext = Depends(get_actor_context),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Compute LLM-judge vs. human-reviewer agreement metrics (FR-049)."""
    reviews = (
        await db.scalars(
            select(HumanReview).where(HumanReview.organization_id == actor.organization_id)
        )
    ).all()
    if not reviews:
        return {
            "total_reviewed": 0,
            "agreed": 0,
            "disagreed": 0,
            "inconclusive": 0,
            "agreement_rate_pct": None,
            "by_evaluator_version": {},
        }

    exec_ids = list({r.execution_id for r in reviews})
    eval_by_exec: dict[str, EvaluatorResult] = {}
    for er in (
        await db.scalars(select(EvaluatorResult).where(EvaluatorResult.execution_id.in_(exec_ids)))
    ).all():
        eval_by_exec[er.execution_id] = er

    agreed = 0
    disagreed = 0
    inconclusive = 0
    by_version: dict[str, dict[str, int]] = {}

    for rev in reviews:
        ev_res: EvaluatorResult | None = eval_by_exec.get(rev.execution_id)
        ver = ev_res.evaluator_version if ev_res else "deterministic_only"
        bucket = by_version.setdefault(ver, {"agreed": 0, "disagreed": 0, "inconclusive": 0})
        if rev.verdict == "correct":
            agreed += 1
            bucket["agreed"] += 1
        elif rev.verdict == "incorrect":
            disagreed += 1
            bucket["disagreed"] += 1
        else:
            inconclusive += 1
            bucket["inconclusive"] += 1

    decided = agreed + disagreed
    rate = round((agreed / decided) * 100, 1) if decided > 0 else None
    return {
        "total_reviewed": len(reviews),
        "agreed": agreed,
        "disagreed": disagreed,
        "inconclusive": inconclusive,
        "agreement_rate_pct": rate,
        "by_evaluator_version": by_version,
    }


@router.get("/audit-events")
async def list_audit_events(
    limit: int = Query(default=100, ge=1, le=500),
    actor: ActorContext = Depends(require_capability(Capability.VIEW_AUDIT)),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.scalars(
            select(AuditEvent)
            .where(AuditEvent.organization_id == actor.organization_id)
            .order_by(AuditEvent.created_at.desc())
            .limit(limit)
        )
    ).all()

    is_admin = actor.role == Role.ORG_ADMIN
    users_by_id: dict[str, tuple[str, str]] = {}
    if is_admin:
        actor_ids = list({ev.actor_id for ev in rows if ev.actor_id})
        if actor_ids:
            user_rows = (
                await db.execute(
                    select(User.id, User.display_name, User.email).where(User.id.in_(actor_ids))
                )
            ).all()
            users_by_id = {uid: (name, email) for uid, name, email in user_rows}

    result: list[dict[str, Any]] = []
    for ev in rows:
        item: dict[str, Any] = {
            "id": ev.id,
            "action": ev.action,
            "target_type": ev.target_type,
            "target_id": ev.target_id,
            "metadata": ev.metadata_redacted,
            "correlation_id": ev.correlation_id,
            "created_at": ev.created_at,
        }
        if is_admin:
            user_info = users_by_id.get(ev.actor_id) if ev.actor_id else None
            item["actor_id"] = ev.actor_id
            item["actor_name"] = user_info[0] if user_info else ("System" if not ev.actor_id else None)
            item["actor_email"] = user_info[1] if user_info else None
        result.append(item)
    return result
