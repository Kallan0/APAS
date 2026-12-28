import asyncio
import time
from typing import Any, Literal

import httpx

from app.adapters.agents.base import AgentAdapter, AgentRequest, AgentResponse, ToolEvent
from app.adapters.agents.sandbox import PROHIBITED_SIDE_EFFECT_TOOLS
from app.core.http_client import get_http_client
from app.core.logging import redact_payload
from app.evaluators.deterministic.json_path import get_by_path, is_missing

_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})


def _set_nested(target: dict[str, Any], dot_path: str, value: Any) -> None:
    parts = dot_path.split(".")
    curr = target
    for part in parts[:-1]:
        if not isinstance(curr.get(part), dict):
            curr[part] = {}
        curr = curr[part]
    curr[parts[-1]] = value


def normalize_external_output(
    raw_output: dict[str, Any],
    output_mapping: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Map an external agent's custom JSON keys into APAS-normalized output fields."""
    if not output_mapping:
        return raw_output
    normalized = dict(raw_output)
    for target_path, source_path in output_mapping.items():
        val = get_by_path(raw_output, source_path)
        if not is_missing(val):
            _set_nested(normalized, target_path, val)
    return normalized


class HttpAgentAdapter(AgentAdapter):
    """Vendor-neutral HTTP adapter contract for externally hosted agents.

    Uses connection pooling, bounded exponential-backoff retries on transient 5xx/429
    errors, optional output field normalization, and strict untrusted-input sanitization.
    """

    def __init__(
        self,
        endpoint_url: str,
        auth_header_value: str | None = None,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
    ) -> None:
        self.endpoint_url = endpoint_url
        self.auth_header_value = auth_header_value
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries

    async def execute(self, request: AgentRequest) -> AgentResponse:
        if request.mode not in {"test", "shadow"}:
            raise ValueError(f"Unsupported execution mode '{request.mode}' for HTTP adapter.")

        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "X-APAS-Execution-Mode": request.mode,
            "X-APAS-Execution-ID": request.execution_id,
        }
        if self.auth_header_value:
            headers["Authorization"] = self.auth_header_value

        payload: dict[str, Any] = {
            "execution_id": request.execution_id,
            "agent_version_id": request.agent_version_id,
            "mode": request.mode,
            "allowed_tools": request.allowed_tools,
            "input": request.input,
            "context": request.context,
        }

        client = get_http_client()
        start = time.perf_counter()
        last_exc: Exception | None = None
        raw: Any = None

        for attempt in range(self.max_retries + 1):
            try:
                response = await client.post(
                    self.endpoint_url,
                    json=payload,
                    headers=headers,
                    timeout=self.timeout_seconds,
                )
                if (
                    response.status_code in _RETRYABLE_STATUS_CODES
                    and attempt < self.max_retries
                ):
                    await asyncio.sleep(0.25 * (2**attempt))
                    continue
                response.raise_for_status()
                raw = response.json()
                break
            except (httpx.ConnectError, httpx.ReadTimeout) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    await asyncio.sleep(0.25 * (2**attempt))
                    continue
                raise
            except httpx.HTTPError as exc:
                last_exc = exc
                raise

        if raw is None and last_exc is not None:
            raise last_exc

        latency_ms = int((time.perf_counter() - start) * 1000)
        if not isinstance(raw, dict) or not isinstance(raw.get("output"), dict):
            raise ValueError("HTTP agent response must be a JSON object containing an 'output' object.")

        raw_mapping = request.agent_config.get("output_mapping")
        output_mapping = raw_mapping if isinstance(raw_mapping, dict) else None
        normalized_output = normalize_external_output(raw["output"], output_mapping)

        allowed = set(request.allowed_tools)
        sanitized_events: list[ToolEvent] = []
        for raw_event in raw.get("tool_events", []):
            if not isinstance(raw_event, dict):
                continue
            tool_name = str(raw_event.get("tool_name", "unknown"))
            args = redact_payload(raw_event.get("arguments") or {})
            ev_status: Literal["executed_mock", "blocked_unlisted", "blocked_side_effect"]
            if tool_name in PROHIBITED_SIDE_EFFECT_TOOLS:
                ev_status = "blocked_side_effect"
            elif tool_name not in allowed:
                ev_status = "blocked_unlisted"
            else:
                ev_status = "executed_mock"
            sanitized_events.append(
                ToolEvent(
                    tool_name=tool_name,
                    arguments=args if isinstance(args, dict) else {},
                    status=ev_status,
                    result_summary=str(raw_event.get("result_summary", "")) or None,
                )
            )

        return AgentResponse(
            output=normalized_output,
            tool_events=sanitized_events,
            latency_ms=int(raw.get("latency_ms", latency_ms)),
            token_usage=raw.get("token_usage") if isinstance(raw.get("token_usage"), dict) else None,
        )

    async def check_health(self) -> dict[str, Any]:
        """Verify HTTP endpoint reachability without leaking secrets."""
        headers: dict[str, str] = {"X-APAS-Health-Check": "true"}
        if self.auth_header_value:
            headers["Authorization"] = self.auth_header_value
        client = get_http_client()
        start = time.perf_counter()
        try:
            resp = await client.head(self.endpoint_url, headers=headers, timeout=5.0)
            if resp.status_code == 405:
                resp = await client.get(self.endpoint_url, headers=headers, timeout=5.0)
            latency_ms = int((time.perf_counter() - start) * 1000)
            return {
                "healthy": resp.status_code < 500,
                "status_code": resp.status_code,
                "latency_ms": latency_ms,
                "detail": f"HTTP {resp.status_code} response received.",
            }
        except httpx.HTTPError as exc:
            latency_ms = int((time.perf_counter() - start) * 1000)
            return {
                "healthy": False,
                "status_code": None,
                "latency_ms": latency_ms,
                "detail": f"Connection check failed: {type(exc).__name__}",
            }
