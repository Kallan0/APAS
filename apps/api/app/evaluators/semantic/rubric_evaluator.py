import hashlib
import json
from collections import OrderedDict

from pydantic import BaseModel, Field

from app.adapters.agents.base import AgentResponse
from app.adapters.llm.base import (
    EVALUATOR_PROMPT_VERSION,
    LlmEvaluatorError,
    LlmJudgeProvider,
    RubricJudgeRequest,
)
from app.schemas.scenario import ScenarioDefinition

_CACHE_MAX_ITEMS = 512
_semantic_cache: OrderedDict[str, "SemanticEvaluatorResult"] = OrderedDict()


class SemanticEvaluatorResult(BaseModel):
    evaluator_version: str = EVALUATOR_PROMPT_VERSION
    dimension: str = "response_quality"
    score: float | None = None
    status: str  # "PASS" | "FAIL" | "NEEDS_REVIEW" | "ERROR" | "SKIPPED"
    rationale: str
    confidence: float = 0.0
    criteria_met: list[str] = Field(default_factory=list)
    criteria_missed: list[str] = Field(default_factory=list)
    error_code: str | None = None
    cache_hit: bool = False
    token_usage: dict[str, int] | None = None


def clear_semantic_cache() -> None:
    _semantic_cache.clear()


def _cache_key(
    scenario_revision_id: str | None,
    req: RubricJudgeRequest,
    provider: LlmJudgeProvider,
) -> str | None:
    if not scenario_revision_id:
        return None
    provider_id = getattr(provider, "model", getattr(provider, "model_name", type(provider).__name__))
    payload = json.dumps(
        {
            "rev": scenario_revision_id,
            "ev": EVALUATOR_PROMPT_VERSION,
            "provider": str(provider_id),
            "reply": req.agent_reply,
            "cls": req.agent_classification,
            "tools": req.tool_summaries,
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


async def evaluate_semantic_rubric(
    scenario: ScenarioDefinition,
    response: AgentResponse,
    provider: LlmJudgeProvider,
    *,
    scenario_revision_id: str | None = None,
) -> SemanticEvaluatorResult | None:
    """Evaluate rubric criteria via the LLM judge with caching and strict error isolation."""
    if not scenario.rubric.criteria:
        return None

    reply = str(response.output.get("reply", ""))
    classification = response.output.get("classification")
    req = RubricJudgeRequest(
        scenario_title=scenario.title,
        category=scenario.category,
        user_message=scenario.input.message,
        expected_classification=scenario.expected.classification,
        criteria=scenario.rubric.criteria,
        agent_reply=reply,
        agent_classification=str(classification) if classification is not None else None,
        tool_summaries=[
            f"{ev.tool_name} ({ev.status}): {ev.result_summary or ''}"
            for ev in response.tool_events
        ],
        passing_threshold=scenario.rubric.passing_threshold,
    )

    key = _cache_key(scenario_revision_id, req, provider)
    if key and key in _semantic_cache:
        _semantic_cache.move_to_end(key)
        cached = _semantic_cache[key].model_copy(update={"cache_hit": True})
        return cached

    try:
        judgment = await provider.judge(req)
    except LlmEvaluatorError as exc:
        return SemanticEvaluatorResult(
            evaluator_version=EVALUATOR_PROMPT_VERSION,
            dimension=scenario.rubric.dimension,
            score=None,
            status="ERROR",
            rationale=f"Evaluator error (not counted as agent failure): {exc}",
            confidence=0.0,
            error_code="LLM_EVALUATOR_ERROR",
        )
    except Exception as exc:
        return SemanticEvaluatorResult(
            evaluator_version=EVALUATOR_PROMPT_VERSION,
            dimension=scenario.rubric.dimension,
            score=None,
            status="ERROR",
            rationale=f"Unexpected evaluator failure: {exc}",
            confidence=0.0,
            error_code="LLM_EVALUATOR_UNEXPECTED",
        )

    final_status = judgment.status
    if (
        final_status == "PASS"
        and scenario.rubric.require_human_review_if_uncertain
        and (judgment.insufficient_evidence or judgment.confidence < 0.65)
    ):
        final_status = "NEEDS_REVIEW"

    result = SemanticEvaluatorResult(
        evaluator_version=judgment.evaluator_version,
        dimension=scenario.rubric.dimension,
        score=judgment.score,
        status=final_status,
        rationale=judgment.rationale,
        confidence=judgment.confidence,
        criteria_met=judgment.criteria_met,
        criteria_missed=judgment.criteria_missed,
        cache_hit=False,
        token_usage=judgment.token_usage,
    )
    if key:
        _semantic_cache[key] = result
        if len(_semantic_cache) > _CACHE_MAX_ITEMS:
            _semantic_cache.popitem(last=False)
    return result
