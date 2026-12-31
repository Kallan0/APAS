import asyncio
import logging
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.agents.base import AgentRequest
from app.adapters.agents.http_agent import HttpAgentAdapter
from app.adapters.agents.mock_agent import MockTaraAgentAdapter
from app.adapters.llm.base import EVALUATOR_PROMPT_VERSION
from app.adapters.llm.provider import (
    OpenAICompatibleLlmJudgeProvider,
    get_llm_judge_provider,
)
from app.core.config import get_settings
from app.core.logging import redact_payload
from app.core.security import decrypt_secret
from app.db.models import (
    AgentVersion,
    AssertionResult,
    EvaluationRun,
    EvaluatorResult,
    IntegrationSecret,
    ScenarioExecution,
    ScenarioRevision,
    SuiteItem,
    ToolEventRecord,
)
from app.db.session import AsyncSessionLocal
from app.evaluators.aggregator import (
    CRITICAL_BLOCKING_DIMENSIONS,
    aggregate_execution_evaluation,
)
from app.evaluators.deterministic.rules import evaluate_deterministic_assertions
from app.evaluators.semantic.rubric_evaluator import (
    SemanticEvaluatorResult,
    evaluate_semantic_rubric,
)
from app.schemas.scenario import ScenarioDefinition
from app.services.audit_service import record_audit_event
from app.services.scorecard_service import compute_run_scorecard

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


async def execute_run_by_id(
    run_id: str,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> None:
    """Execute an EvaluationRun safely with bounded concurrency and failure isolation."""
    active_session_factory = session_factory or AsyncSessionLocal
    async with active_session_factory() as db:
        run = await db.scalar(select(EvaluationRun).where(EvaluationRun.id == run_id))
        if run is None or run.status == "cancelled":
            return

        agent_version = await db.scalar(
            select(AgentVersion).where(
                AgentVersion.id == run.agent_version_id,
                AgentVersion.organization_id == run.organization_id,
            )
        )
        if agent_version is None:
            run.status = "failed"
            run.completed_at = _utc_now()
            await db.commit()
            return

        run.status = "running"
        run.started_at = _utc_now()
        await db.commit()

        suite_items = (
            await db.scalars(
                select(SuiteItem)
                .where(SuiteItem.suite_id == run.suite_id)
                .order_by(SuiteItem.sort_order.asc())
            )
        ).all()

        rev_ids = [item.scenario_revision_id for item in suite_items]
        revisions_map: dict[str, ScenarioRevision] = {}
        if rev_ids:
            for rev in (
                await db.scalars(
                    select(ScenarioRevision).where(
                        ScenarioRevision.id.in_(rev_ids),
                        ScenarioRevision.organization_id == run.organization_id,
                    )
                )
            ).all():
                revisions_map[rev.id] = rev

        auth_secret: str | None = None
        if agent_version.secret_id:
            secret_row = await db.scalar(
                select(IntegrationSecret).where(
                    IntegrationSecret.id == agent_version.secret_id,
                    IntegrationSecret.organization_id == run.organization_id,
                )
            )
            if secret_row is not None:
                auth_secret = decrypt_secret(secret_row.encrypted_value)

        options = run.config_snapshot.get("execution_options", {})
        max_concurrency = max(1, min(10, int(options.get("max_concurrency", 3))))
        timeout_seconds = max(5, min(300, int(options.get("timeout_seconds", 60))))

        executions: list[tuple[ScenarioExecution, ScenarioRevision]] = []
        for item in suite_items:
            item_rev = revisions_map.get(item.scenario_revision_id)
            if item_rev is None:
                continue
            ex = ScenarioExecution(
                run_id=run.id,
                organization_id=run.organization_id,
                scenario_revision_id=item_rev.id,
                status="queued",
                input_snapshot=redact_payload(item_rev.definition_json.get("input", {})),
            )
            db.add(ex)
            executions.append((ex, item_rev))
        await db.commit()

        semaphore = asyncio.Semaphore(max_concurrency)
        # Always serialize LLM judge calls (1 in-flight) to stay within provider rate limits.
        llm_semaphore = asyncio.Semaphore(1)
        last_llm_call_end = [0.0]

        async def _run_one(
            target_run: EvaluationRun,
            target_version: AgentVersion,
            execution_id: str,
            rev_id: str,
            rev_def: dict[str, Any],
        ) -> None:
            async with semaphore:
                async with active_session_factory() as item_db:
                    await _execute_single_scenario(
                        db=item_db,
                        run=target_run,
                        agent_version=target_version,
                        auth_secret=auth_secret,
                        execution_id=execution_id,
                        scenario_revision_id=rev_id,
                        rev_def=rev_def,
                        timeout_seconds=timeout_seconds,
                        llm_semaphore=llm_semaphore,
                        last_llm_call_end=last_llm_call_end,
                    )

        await asyncio.gather(
            *[
                _run_one(run, agent_version, ex.id, rev.id, rev.definition_json)
                for ex, rev in executions
            ]
        )

        # Expire identity map so scorecard reads committed rows written by per-scenario sessions
        db.expire_all()
        refreshed_run = await db.scalar(select(EvaluationRun).where(EvaluationRun.id == run_id))
        assert refreshed_run is not None
        scorecard = await compute_run_scorecard(db, refreshed_run.organization_id, refreshed_run)
        refreshed_run.summary_json = scorecard
        if refreshed_run.status != "cancelled":
            refreshed_run.status = (
                "completed_with_errors"
                if scorecard["counts"]["ERROR"] > 0
                else "completed"
            )
        refreshed_run.completed_at = _utc_now()
        await record_audit_event(
            db,
            organization_id=refreshed_run.organization_id,
            actor_id=refreshed_run.created_by,
            action="evaluation_run.completed",
            target_type="evaluation_run",
            target_id=refreshed_run.id,
            metadata={
                "status": refreshed_run.status,
                "sample_size": scorecard["sample_size"],
                "blocking_failures": scorecard["blocking_failure_count"],
                "evaluator_version": EVALUATOR_PROMPT_VERSION,
            },
        )
        await db.commit()


async def _execute_single_scenario(
    *,
    db: AsyncSession,
    run: EvaluationRun,
    agent_version: AgentVersion,
    auth_secret: str | None,
    execution_id: str,
    scenario_revision_id: str,
    rev_def: dict[str, Any],
    timeout_seconds: int,
    llm_semaphore: asyncio.Semaphore | None = None,
    last_llm_call_end: list[float] | None = None,
) -> None:
    ex = await db.scalar(select(ScenarioExecution).where(ScenarioExecution.id == execution_id))
    if ex is None:
        return

    current_run = await db.scalar(select(EvaluationRun).where(EvaluationRun.id == run.id))
    if current_run and current_run.status == "cancelled":
        ex.status = "cancelled"
        ex.completed_at = _utc_now()
        await db.commit()
        return

    ex.status = "running"
    await db.commit()

    pipeline_start = time.perf_counter()
    scenario = ScenarioDefinition.model_validate(rev_def)
    allowed_tools = list(agent_version.tool_manifest.get("allowed_tools", []))
    prohibited_tools = list(agent_version.tool_manifest.get("prohibited_actions", []))
    ver_cfg = agent_version.config_json or {}
    adapter = (
        HttpAgentAdapter(
            endpoint_url=agent_version.endpoint_url or "",
            auth_header_value=auth_secret,
            timeout_seconds=float(timeout_seconds),
            auth_type=str(ver_cfg.get("auth_type") or "raw"),
            auth_header_name=str(ver_cfg.get("auth_header_name") or "X-API-Key"),
            model_name=agent_version.model,
        )
        if agent_version.adapter_type == "http"
        else MockTaraAgentAdapter()
    )

    request = AgentRequest(
        execution_id=ex.id,
        agent_version_id=agent_version.id,
        input=scenario.input.model_dump(),
        context={
            "context_refs": scenario.context_refs,
            "context_documents": scenario.context_documents,
            "applicable_policy_version": scenario.applicable_policy_version,
        },
        allowed_tools=allowed_tools,
        prohibited_tools=prohibited_tools,
        mode=run.mode if run.mode in {"test", "shadow"} else "test",  # type: ignore[arg-type]
        agent_config=agent_version.config_json,
        simulated_tool_failures=scenario.simulated_tool_failures,
    )

    try:
        agent_response = await asyncio.wait_for(
            adapter.execute(request), timeout=float(timeout_seconds)
        )
    except TimeoutError:
        ex.status = "ERROR"
        ex.error_code = "EXECUTION_TIMEOUT"
        ex.error_message = f"Agent execution exceeded {timeout_seconds}s timeout."
        ex.review_reason = ex.error_message
        ex.completed_at = _utc_now()
        logger.warning(
            "Execution %s timed out after %ss (run=%s, version=%s)",
            ex.id,
            timeout_seconds,
            run.id,
            agent_version.id,
        )
        await db.commit()
        return
    except Exception as exc:
        ex.status = "ERROR"
        ex.error_code = "ADAPTER_ERROR"
        ex.error_message = f"Agent adapter error: {exc}"
        ex.review_reason = ex.error_message
        ex.completed_at = _utc_now()
        logger.warning(
            "Execution %s failed with %s: %s (run=%s, version=%s)",
            ex.id,
            type(exc).__name__,
            exc,
            run.id,
            agent_version.id,
        )
        await db.commit()
        return

    ex.output_snapshot = redact_payload(agent_response.output)
    ex.latency_ms = agent_response.latency_ms

    for seq, ev in enumerate(agent_response.tool_events):
        db.add(
            ToolEventRecord(
                execution_id=ex.id,
                sequence=seq,
                tool_name=ev.tool_name,
                arguments_redacted=redact_payload(ev.arguments),
                status=ev.status,
                result_redacted=redact_payload(
                    {"summary": ev.result_summary, "data": ev.result_data}
                ),
            )
        )

    assertions = evaluate_deterministic_assertions(scenario, agent_response)
    for outcome in assertions:
        db.add(
            AssertionResult(
                execution_id=ex.id,
                assertion_key=outcome.assertion_key,
                dimension=outcome.dimension,
                status=outcome.status,
                expected_json=outcome.expected_json,
                actual_json=outcome.actual_json,
                severity=outcome.severity,
                evidence_json=outcome.evidence_json,
            )
        )

    has_critical_det_failure = any(
        a.status == "FAIL" and (a.severity == "critical" or a.dimension in CRITICAL_BLOCKING_DIMENSIONS)
        for a in assertions
    )

    judge_start = time.perf_counter()
    semantic_result: SemanticEvaluatorResult | None = None
    if scenario.rubric.criteria:
        if has_critical_det_failure:
            semantic_result = SemanticEvaluatorResult(
                evaluator_version=EVALUATOR_PROMPT_VERSION,
                dimension=scenario.rubric.dimension,
                score=None,
                status="SKIPPED",
                rationale=(
                    "Short-circuited LLM rubric judge: critical deterministic assertion already "
                    "blocked this execution."
                ),
                confidence=1.0,
            )
        else:
            llm_provider = get_llm_judge_provider()
            active_llm_sem = llm_semaphore or asyncio.Semaphore(1)
            min_interval = max(0.0, get_settings().llm_judge_min_interval_seconds)
            async with active_llm_sem:
                if (
                    isinstance(llm_provider, OpenAICompatibleLlmJudgeProvider)
                    and last_llm_call_end is not None
                    and last_llm_call_end[0] > 0
                    and min_interval > 0
                ):
                    elapsed = time.monotonic() - last_llm_call_end[0]
                    if elapsed < min_interval:
                        await asyncio.sleep(min_interval - elapsed)
                semantic_result = await evaluate_semantic_rubric(
                    scenario,
                    agent_response,
                    llm_provider,
                    scenario_revision_id=scenario_revision_id,
                )
                if (
                    isinstance(llm_provider, OpenAICompatibleLlmJudgeProvider)
                    and last_llm_call_end is not None
                ):
                    last_llm_call_end[0] = time.monotonic()

    judge_latency_ms = int((time.perf_counter() - judge_start) * 1000)

    if semantic_result is not None:
        db.add(
            EvaluatorResult(
                execution_id=ex.id,
                evaluator_version=semantic_result.evaluator_version,
                dimension=semantic_result.dimension,
                score=semantic_result.score,
                status=semantic_result.status,
                rationale=semantic_result.rationale,
                confidence=semantic_result.confidence,
                criteria_met_json=semantic_result.criteria_met,
                criteria_missed_json=semantic_result.criteria_missed,
            )
        )

    usage: dict[str, Any] = dict(agent_response.token_usage or {})
    if semantic_result is not None and semantic_result.token_usage:
        usage["judge_tokens"] = semantic_result.token_usage
    usage["timing_breakdown_ms"] = {
        "agent_ms": agent_response.latency_ms,
        "judge_ms": judge_latency_ms,
        "total_pipeline_ms": int((time.perf_counter() - pipeline_start) * 1000),
    }
    ex.token_usage_json = usage

    agg = aggregate_execution_evaluation(scenario, assertions, semantic_result)
    ex.status = agg.status
    ex.has_blocking_failure = agg.has_blocking_failure
    ex.review_reason = agg.review_reason
    ex.completed_at = _utc_now()
    await db.commit()
