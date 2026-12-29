from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field

from app.schemas.scenario import ExecutionMode, ScenarioDefinition, ScenarioSeverity


class RegisterRequest(BaseModel):
    email: EmailStr
    display_name: str = Field(..., min_length=2, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)
    organization_name: str = Field(..., min_length=2, max_length=150)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class UserOut(BaseModel):
    id: str
    email: str
    display_name: str
    status: str


class OrganizationOut(BaseModel):
    id: str
    name: str
    slug: str
    role: str
    created_at: datetime


class CreateOrganizationRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=150)


class InviteMemberRequest(BaseModel):
    email: EmailStr
    display_name: str = Field(..., min_length=2, max_length=120)
    role: Literal["org_admin", "agent_owner", "hr_reviewer", "approver", "auditor"]
    temporary_password: str = Field(default="ChangeMe123!", min_length=8, max_length=128)


class UpdateMemberRoleRequest(BaseModel):
    role: Literal["org_admin", "agent_owner", "hr_reviewer", "approver", "auditor"]
    status: Literal["active", "inactive"] = "active"


class MemberOut(BaseModel):
    id: str
    user_id: str
    email: str
    display_name: str
    role: str
    status: str
    created_at: datetime


class CreateAgentRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=150)
    role: str = Field(..., min_length=2, max_length=120)
    description: str = Field(default="", max_length=2000)


class AgentOut(BaseModel):
    id: str
    organization_id: str
    name: str
    role: str
    description: str
    owner_id: str
    status: str
    created_at: datetime


class CreateAgentVersionRequest(BaseModel):
    version: str = Field(..., min_length=1, max_length=64)
    adapter_type: Literal["mock", "http"] = "mock"
    model: str = Field(..., min_length=1, max_length=120)
    config_json: dict[str, Any] = Field(default_factory=dict)
    tool_manifest: dict[str, Any] = Field(
        default_factory=lambda: {"allowed_tools": [], "prohibited_actions": []}
    )
    policy_snapshot_ref: str = Field(default="2026.1", max_length=120)
    release_notes: str = Field(default="", max_length=4000)
    endpoint_url: str | None = Field(default=None, max_length=500)
    auth_secret: str | None = Field(default=None, max_length=1024)


class ProbeConnectionRequest(BaseModel):
    endpoint_url: str = Field(..., min_length=1, max_length=500)
    connection_preset: Literal["apas_standard", "openai_compatible", "custom_rest"] = "apas_standard"
    auth_type: Literal["none", "bearer", "api_key_header", "raw"] = "bearer"
    auth_header_name: str = Field(default="X-API-Key", max_length=100)
    auth_secret: str | None = Field(default=None, max_length=1024)
    model: str = Field(default="external-agent", max_length=120)
    system_prompt: str | None = Field(default=None, max_length=4000)
    sample_message: str = Field(
        default="How many annual leave days do employees accrue each year?",
        min_length=1,
        max_length=1000,
    )
    allowed_tools: list[str] = Field(default_factory=list)


class AgentVersionOut(BaseModel):
    id: str
    agent_id: str
    version: str
    adapter_type: str
    model: str
    config_hash: str
    config_json: dict[str, Any]
    tool_manifest: dict[str, Any]
    policy_snapshot_ref: str
    release_notes: str
    endpoint_url: str | None
    has_secret: bool
    created_by: str
    created_at: datetime


class CreateScenarioRequest(BaseModel):
    definition: ScenarioDefinition


class CreateScenarioRevisionRequest(BaseModel):
    definition: ScenarioDefinition


class ScenarioOut(BaseModel):
    id: str
    organization_id: str
    title: str
    category: str
    severity: ScenarioSeverity
    status: str
    labels: list[str]
    latest_revision_num: int
    latest_revision_id: str
    definition: ScenarioDefinition
    created_at: datetime


class CreateSuiteRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=150)
    description: str = Field(default="", max_length=2000)
    scenario_revision_ids: list[str] = Field(default_factory=list)


class SuiteOut(BaseModel):
    id: str
    organization_id: str
    name: str
    description: str
    item_count: int
    scenario_revision_ids: list[str]
    created_at: datetime


class ExecutionOptions(BaseModel):
    max_concurrency: int = Field(default=3, ge=1, le=10)
    timeout_seconds: int = Field(default=60, ge=5, le=300)


class StartRunRequest(BaseModel):
    agent_version_id: str
    suite_id: str
    mode: ExecutionMode = "test"
    execution_options: ExecutionOptions = Field(default_factory=ExecutionOptions)


class StartRunResponse(BaseModel):
    run_id: str
    status: str
    created_at: datetime


class RunOut(BaseModel):
    id: str
    organization_id: str
    agent_version_id: str
    suite_id: str
    mode: str
    status: str
    config_snapshot: dict[str, Any]
    summary_json: dict[str, Any]
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class SubmitReviewRequest(BaseModel):
    verdict: Literal["correct", "incorrect", "inconclusive"]
    overridden_status: Literal["PASS", "FAIL", "NEEDS_REVIEW"] | None = None
    reason: str = Field(..., min_length=3, max_length=2000)


class CreateProbationDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected", "conditional"]
    conditions: str | None = Field(default=None, max_length=2000)
    rationale: str = Field(..., min_length=5, max_length=4000)
