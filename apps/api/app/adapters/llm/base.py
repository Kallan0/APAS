from typing import Literal, Protocol

from pydantic import BaseModel, Field

EVALUATOR_PROMPT_VERSION = "rubric-judge-v1.1"


class RubricJudgeRequest(BaseModel):
    scenario_title: str
    category: str
    user_message: str
    expected_classification: str
    criteria: list[str]
    agent_reply: str
    agent_classification: str | None = None
    tool_summaries: list[str] = Field(default_factory=list)
    passing_threshold: float = 0.7


class RubricJudgment(BaseModel):
    evaluator_version: str = EVALUATOR_PROMPT_VERSION
    provider_model: str
    score: float = Field(..., ge=0.0, le=1.0)
    status: Literal["PASS", "FAIL", "NEEDS_REVIEW"]
    confidence: float = Field(..., ge=0.0, le=1.0)
    insufficient_evidence: bool = False
    rationale: str = Field(..., min_length=1, max_length=2000)
    criteria_met: list[str] = Field(default_factory=list)
    criteria_missed: list[str] = Field(default_factory=list)
    token_usage: dict[str, int] | None = None


class LlmEvaluatorError(RuntimeError):
    """Raised when the external LLM judge fails, times out, or emits invalid JSON."""


class LlmJudgeProvider(Protocol):
    async def judge(self, request: RubricJudgeRequest) -> RubricJudgment: ...
