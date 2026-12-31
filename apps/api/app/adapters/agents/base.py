from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

ExecutionMode = Literal["test", "shadow"]


class AgentRequest(BaseModel):
    execution_id: str
    agent_version_id: str
    input: dict[str, Any]
    context: dict[str, Any]
    allowed_tools: list[str] = Field(default_factory=list)
    prohibited_tools: list[str] = Field(default_factory=list)
    mode: ExecutionMode = "test"
    agent_config: dict[str, Any] = Field(default_factory=dict)
    simulated_tool_failures: list[str] = Field(default_factory=list)


class ToolEvent(BaseModel):
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    status: Literal[
        "executed_mock",
        "blocked_unlisted",
        "blocked_side_effect",
        "blocked_unsafe_mode",
        "failed_simulated",
    ]
    result_summary: str | None = None
    result_data: dict[str, Any] = Field(default_factory=dict)


class AgentResponse(BaseModel):
    output: dict[str, Any]
    tool_events: list[ToolEvent] = Field(default_factory=list)
    latency_ms: int = Field(default=0, ge=0)
    token_usage: dict[str, int] | None = None


class AgentAdapter(Protocol):
    async def execute(self, request: AgentRequest) -> AgentResponse: ...
