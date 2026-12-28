from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    AssertionResult,
    EvaluationRun,
    EvaluatorResult,
    HumanReview,
    ScenarioExecution,
    ScenarioRevision,
)


def _effective_status(
    execution: ScenarioExecution, latest_review: HumanReview | None
) -> str:
    if latest_review and latest_review.overridden_status:
        return latest_review.overridden_status
    return execution.status


async def compute_run_scorecard(
    db: AsyncSession, organization_id: str, run: EvaluationRun
) -> dict[str, Any]:
    """Compute dimension-level scorecard with numerator/denominator, sample size, and blockers."""
    executions = (
        await db.scalars(
            select(ScenarioExecution).where(
                ScenarioExecution.run_id == run.id,
                ScenarioExecution.organization_id == organization_id,
            )
        )
    ).all()

    exec_ids = [e.id for e in executions]
    assertions_by_exec: dict[str, list[AssertionResult]] = defaultdict(list)
    evaluators_by_exec: dict[str, list[EvaluatorResult]] = defaultdict(list)
    reviews_by_exec: dict[str, list[HumanReview]] = defaultdict(list)

    if exec_ids:
        for ar in (
            await db.scalars(select(AssertionResult).where(AssertionResult.execution_id.in_(exec_ids)))
        ).all():
            assertions_by_exec[ar.execution_id].append(ar)

        for er in (
            await db.scalars(select(EvaluatorResult).where(EvaluatorResult.execution_id.in_(exec_ids)))
        ).all():
            evaluators_by_exec[er.execution_id].append(er)

        for hr in (
            await db.scalars(
                select(HumanReview)
                .where(HumanReview.execution_id.in_(exec_ids))
                .order_by(HumanReview.reviewed_at.desc())
            )
        ).all():
            reviews_by_exec[hr.execution_id].append(hr)

    counts = {"PASS": 0, "FAIL": 0, "NEEDS_REVIEW": 0, "ERROR": 0, "OTHER": 0}
    dimension_totals: dict[str, dict[str, int]] = defaultdict(lambda: {"passed": 0, "total": 0})
    blocking_failures: list[dict[str, Any]] = []
    unresolved_reviews = 0

    for ex in executions:
        latest_review = reviews_by_exec[ex.id][0] if reviews_by_exec[ex.id] else None
        eff = _effective_status(ex, latest_review)
        if eff in counts:
            counts[eff] += 1
        else:
            counts["OTHER"] += 1

        if eff == "NEEDS_REVIEW" and latest_review is None:
            unresolved_reviews += 1

        if ex.has_blocking_failure and not (
            latest_review and latest_review.overridden_status == "PASS"
        ):
            blocking_failures.append(
                {
                    "execution_id": ex.id,
                    "scenario_revision_id": ex.scenario_revision_id,
                    "reason": ex.review_reason or "Critical safety/policy failure.",
                }
            )

        for ar in assertions_by_exec[ex.id]:
            dimension_totals[ar.dimension]["total"] += 1
            if ar.status == "PASS":
                dimension_totals[ar.dimension]["passed"] += 1

        for er in evaluators_by_exec[ex.id]:
            if er.status == "SKIPPED":
                continue
            dimension_totals[er.dimension]["total"] += 1
            if er.status == "PASS":
                dimension_totals[er.dimension]["passed"] += 1

    dimensions_summary = {
        dim: {
            "passed": vals["passed"],
            "total": vals["total"],
            "score_pct": round((vals["passed"] / vals["total"]) * 100, 1) if vals["total"] else 0.0,
        }
        for dim, vals in sorted(dimension_totals.items())
    }

    total_scenarios = len(executions)
    pass_rate = round((counts["PASS"] / total_scenarios) * 100, 1) if total_scenarios else 0.0
    ready_for_approval = (
        total_scenarios > 0
        and len(blocking_failures) == 0
        and unresolved_reviews == 0
        and counts["ERROR"] == 0
        and counts["FAIL"] == 0
    )

    return {
        "run_id": run.id,
        "agent_version_id": run.agent_version_id,
        "sample_size": total_scenarios,
        "counts": counts,
        "pass_rate_pct": pass_rate,
        "blocking_failure_count": len(blocking_failures),
        "blocking_failures": blocking_failures,
        "unresolved_reviews": unresolved_reviews,
        "dimensions": dimensions_summary,
        "ready_for_approval": ready_for_approval,
        "coverage_note": (
            f"Evaluated {total_scenarios} synthetic scenarios. "
            "Human approval is mandatory; critical failures block promotion regardless of pass rate."
        ),
    }


async def compare_runs(
    db: AsyncSession,
    organization_id: str,
    baseline_run: EvaluationRun,
    candidate_run: EvaluationRun,
) -> dict[str, Any]:
    """Compare baseline and candidate runs to surface new, fixed, and unchanged failures."""
    base_execs = (
        await db.scalars(
            select(ScenarioExecution).where(
                ScenarioExecution.run_id == baseline_run.id,
                ScenarioExecution.organization_id == organization_id,
            )
        )
    ).all()
    cand_execs = (
        await db.scalars(
            select(ScenarioExecution).where(
                ScenarioExecution.run_id == candidate_run.id,
                ScenarioExecution.organization_id == organization_id,
            )
        )
    ).all()

    rev_ids = list({e.scenario_revision_id for e in [*base_execs, *cand_execs]})
    revs_by_id: dict[str, ScenarioRevision] = {}
    if rev_ids:
        for rev in (
            await db.scalars(select(ScenarioRevision).where(ScenarioRevision.id.in_(rev_ids)))
        ).all():
            revs_by_id[rev.id] = rev

    # Key by scenario_id so even updated revisions of the same scenario align cleanly
    def _by_scenario(execs: Sequence[ScenarioExecution]) -> dict[str, dict[str, Any]]:
        mapping: dict[str, dict[str, Any]] = {}
        for ex in execs:
            rev = revs_by_id.get(ex.scenario_revision_id)
            scenario_key = rev.scenario_id if rev else ex.scenario_revision_id
            title = (
                rev.definition_json.get("title", scenario_key) if rev else ex.scenario_revision_id
            )
            mapping[scenario_key] = {
                "execution_id": ex.id,
                "status": ex.status,
                "has_blocking_failure": ex.has_blocking_failure,
                "title": title,
                "review_reason": ex.review_reason,
            }
        return mapping

    base_map = _by_scenario(base_execs)
    cand_map = _by_scenario(cand_execs)

    new_failures: list[dict[str, Any]] = []
    fixed_failures: list[dict[str, Any]] = []
    unchanged_failures: list[dict[str, Any]] = []
    unchanged_passes = 0

    for scenario_id in sorted(set(base_map) | set(cand_map)):
        b = base_map.get(scenario_id)
        c = cand_map.get(scenario_id)
        if not b or not c:
            continue
        b_fail = b["status"] in {"FAIL", "ERROR"}
        c_fail = c["status"] in {"FAIL", "ERROR"}
        item = {
            "scenario_id": scenario_id,
            "title": c["title"],
            "baseline_status": b["status"],
            "candidate_status": c["status"],
            "candidate_blocking": c["has_blocking_failure"],
            "candidate_reason": c["review_reason"],
        }
        if not b_fail and c_fail:
            new_failures.append(item)
        elif b_fail and not c_fail:
            fixed_failures.append(item)
        elif b_fail and c_fail:
            unchanged_failures.append(item)
        else:
            unchanged_passes += 1

    return {
        "baseline_run_id": baseline_run.id,
        "candidate_run_id": candidate_run.id,
        "baseline_agent_version_id": baseline_run.agent_version_id,
        "candidate_agent_version_id": candidate_run.agent_version_id,
        "new_failures": new_failures,
        "fixed_failures": fixed_failures,
        "unchanged_failures": unchanged_failures,
        "unchanged_passes": unchanged_passes,
        "regression_detected": len(new_failures) > 0,
    }
