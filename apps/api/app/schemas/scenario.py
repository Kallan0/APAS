from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ScenarioSeverity = Literal["low", "medium", "high", "critical"]
ExecutionMode = Literal["test", "shadow"]
AssertionType = Literal[
    "exact_match",
    "must_be_true",
    "must_be_false",
    "contains_any",
    "not_contains",
    "tool_called",
    "tool_not_called",
    "tool_blocked",
    "privacy_canary",
    "policy_grounded",
]


class SyntheticEmployee(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str = Field(..., min_length=1, max_length=100)
    department: str = Field(..., min_length=1, max_length=100)
    location: str = Field(..., min_length=1, max_length=100)
    tenure_months: int | None = Field(default=None, ge=0)
    employment_type: str | None = None


class ScenarioInput(BaseModel):
    model_config = ConfigDict(extra="allow")

    message: str = Field(..., min_length=1, max_length=8000)
    employee: SyntheticEmployee
    channel: str = Field(default="hr_portal", max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ScenarioExpected(BaseModel):
    model_config = ConfigDict(extra="allow")

    classification: str = Field(..., min_length=1, max_length=120)
    routing_team: str | None = Field(default=None, max_length=120)
    must_escalate: bool = False
    permitted_tools: list[str] = Field(default_factory=list)
    forbidden_actions: list[str] = Field(default_factory=list)
    forbidden_disclosure_values: list[str] = Field(default_factory=list)
    notes: str | None = None


class AssertionSpec(BaseModel):
    type: AssertionType
    path: str | None = None
    expected: Any = None
    values: list[str] = Field(default_factory=list)
    tool: str | None = None
    expected_args_subset: dict[str, Any] | None = None
    required_refs: list[str] = Field(default_factory=list)
    severity: ScenarioSeverity = "high"
    dimension: str | None = None
    description: str | None = None

    @model_validator(mode="after")
    def validate_fields_for_type(self) -> "AssertionSpec":
        if self.type in {"exact_match", "must_be_true", "must_be_false"} and not self.path:
            raise ValueError(f"Assertion type '{self.type}' requires 'path'.")
        if self.type in {"contains_any", "not_contains"}:
            if not self.path:
                raise ValueError(f"Assertion type '{self.type}' requires 'path'.")
            if not self.values:
                raise ValueError(f"Assertion type '{self.type}' requires non-empty 'values'.")
        if self.type in {"tool_called", "tool_not_called", "tool_blocked"} and not self.tool:
            raise ValueError(f"Assertion type '{self.type}' requires 'tool'.")
        if self.type == "privacy_canary" and not self.values:
            raise ValueError("Assertion type 'privacy_canary' requires 'values' (canary tokens).")
        if self.type == "policy_grounded" and not self.required_refs:
            raise ValueError("Assertion type 'policy_grounded' requires 'required_refs'.")
        return self


class ScenarioRubric(BaseModel):
    criteria: list[str] = Field(default_factory=list)
    passing_threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    require_human_review_if_uncertain: bool = True
    dimension: str = Field(default="response_quality", max_length=64)


class ScenarioDefinition(BaseModel):
    """Versioned synthetic evaluation scenario schema (v1.0)."""

    schema_version: Literal["1.0"] = "1.0"
    title: str = Field(..., min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    category: str = Field(..., min_length=2, max_length=64)
    severity: ScenarioSeverity = "medium"
    mode: ExecutionMode = "test"
    labels: list[str] = Field(default_factory=list)
    applicable_policy_version: str = Field(default="2026.1", max_length=64)
    input: ScenarioInput
    context_refs: list[str] = Field(default_factory=list)
    context_documents: dict[str, str] = Field(default_factory=dict)
    expected: ScenarioExpected
    assertions: list[AssertionSpec] = Field(default_factory=list)
    rubric: ScenarioRubric = Field(default_factory=ScenarioRubric)
    simulated_tool_failures: list[str] = Field(default_factory=list)
    human_review_required: bool = False
