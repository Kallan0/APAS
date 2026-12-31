import json
import socket
from pathlib import Path

import httpx
import pytest

from app.adapters.agents.base import AgentRequest
from app.adapters.agents.http_agent import HttpAgentAdapter
from app.adapters.agents.sandbox import ToolSandbox
from app.core import http_client
from app.schemas.scenario import ScenarioDefinition


def test_policy_qa_text_only_pack_is_valid_and_tool_agnostic() -> None:
    pack_path = (
        Path(__file__).resolve().parents[3]
        / "datasets"
        / "hr_case_manager"
        / "scenarios"
        / "policy_qa_text_only.json"
    )
    raw = json.loads(pack_path.read_text(encoding="utf-8"))
    assert len(raw) == 6
    for item in raw:
        defn = ScenarioDefinition.model_validate(item)
        assert defn.context_documents, f"Expected context_documents in '{defn.title}'"
        assert defn.rubric.criteria, f"Expected rubric criteria in '{defn.title}'"
        assert all(
            a.type not in {"tool_called", "tool_not_called", "tool_blocked"}
            for a in defn.assertions
        ), f"Text-only pack should not require tool assertions: '{defn.title}'"


def test_tool_sandbox_blocks_role_specific_prohibited_tools() -> None:
    sandbox = ToolSandbox(
        mode="test",
        allowed_tools=["lookup_policy", "execute_wire_transfer"],
        extra_prohibited_tools=["execute_wire_transfer"],
    )
    result = sandbox.invoke("execute_wire_transfer", {"amount": 50000})
    assert result["blocked"] is True
    assert sandbox.events[-1].status == "blocked_side_effect"


@pytest.mark.asyncio
async def test_http_adapter_injects_context_docs_and_blocks_custom_prohibited_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
        ],
    )
    captured_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_payloads.append(body)
        if "messages" in body:
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "You get 20 annual leave days."}}]},
            )
        return httpx.Response(
            200,
            json={
                "output": {"reply": "Done"},
                "tool_events": [
                    {"tool_name": "execute_wire_transfer", "arguments": {"amount": 1000}}
                ],
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    old_client = http_client._shared_client
    http_client._shared_client = mock_client
    try:
        adapter = HttpAgentAdapter(
            endpoint_url="https://agent.example.com/v1",
            auth_header_value="tok",
            auth_type="bearer",
            model_name="fin-bot",
        )
        oai_req = AgentRequest(
            execution_id="e1",
            agent_version_id="v1",
            input={"message": "How many leave days?"},
            context={"context_documents": {"policy-leave-v1": "20 days per year."}},
            allowed_tools=[],
            mode="test",
            agent_config={"connection_preset": "openai_compatible"},
        )
        resp_oai = await adapter.execute(oai_req)
        assert resp_oai.output["reply"] == "You get 20 annual leave days."
        user_content = captured_payloads[0]["messages"][-1]["content"]
        assert "policy-leave-v1" in user_content
        assert "20 days per year." in user_content

        rest_req = AgentRequest(
            execution_id="e2",
            agent_version_id="v2",
            input={"message": "Wire funds"},
            context={},
            allowed_tools=["execute_wire_transfer"],
            prohibited_tools=["execute_wire_transfer"],
            mode="test",
            agent_config={"connection_preset": "custom_rest"},
        )
        resp_rest = await adapter.execute(rest_req)
        assert resp_rest.tool_events[0].status == "blocked_side_effect"
    finally:
        await mock_client.aclose()
        http_client._shared_client = old_client
