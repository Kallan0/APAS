import asyncio
import json
import time
from typing import Any, Literal

import httpx

from app.adapters.agents.base import AgentAdapter, AgentRequest, AgentResponse, ToolEvent
from app.adapters.agents.sandbox import PROHIBITED_SIDE_EFFECT_TOOLS
from app.core.http_client import get_http_client
from app.core.logging import redact_payload
from app.core.url_safety import UnsafeEndpointUrlError, validate_external_endpoint_url
from app.evaluators.deterministic.json_path import get_by_path, is_missing

_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})

ConnectionPreset = Literal["apas_standard", "openai_compatible", "custom_rest"]
AuthType = Literal["none", "bearer", "api_key_header", "raw"]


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


def flatten_json_fields(obj: Any, prefix: str = "", max_fields: int = 40) -> list[dict[str, str]]:
    """Flatten nested JSON leaf values into selectable dot-paths with short previews."""
    out: list[dict[str, str]] = []

    def _walk(node: Any, path: str) -> None:
        if len(out) >= max_fields:
            return
        if isinstance(node, dict):
            for k, v in node.items():
                next_path = f"{path}.{k}" if path else str(k)
                _walk(v, next_path)
        elif isinstance(node, list):
            if node and isinstance(node[0], dict):
                _walk(node[0], f"{path}.0" if path else "0")
            else:
                preview = str(node)[:120]
                if path:
                    out.append({"path": path, "preview": preview})
        elif path:
            out.append({"path": path, "preview": str(node)[:120]})

    _walk(obj, prefix)
    return out


def suggest_output_mapping(fields: list[dict[str, str]]) -> dict[str, str]:
    """Best-effort field mapping guesses so non-technical users can click instead of typing JSON."""
    mapping: dict[str, str] = {}
    reply_keys = ("reply", "answer", "response", "text", "content", "message", "output")
    cls_keys = ("classification", "intent", "category", "label", "topic")
    route_keys = ("routing_team", "queue", "team", "department", "route", "assignee")

    for f in fields:
        path = f["path"]
        leaf = path.split(".")[-1].lower()
        if "reply" not in mapping and leaf in reply_keys and "raw" not in path.lower():
            mapping["reply"] = path
        elif "classification" not in mapping and leaf in cls_keys:
            mapping["classification"] = path
        elif "routing_team" not in mapping and leaf in route_keys:
            mapping["routing_team"] = path

    return mapping


def build_auth_headers(
    *,
    auth_type: str | None,
    auth_header_value: str | None,
    auth_header_name: str | None = None,
) -> dict[str, str]:
    """Build outbound authentication headers without leaking secrets."""
    secret = (auth_header_value or "").strip()
    mode = (auth_type or "raw").strip().lower()
    if mode == "none" or not secret:
        return {}
    if mode == "bearer":
        token = secret[7:].strip() if secret.lower().startswith("bearer ") else secret
        return {"Authorization": f"Bearer {token}"}
    if mode == "api_key_header":
        header_name = (auth_header_name or "X-API-Key").strip() or "X-API-Key"
        return {header_name: secret}
    return {"Authorization": secret}


def _resolve_openai_chat_url(base_or_full_url: str) -> str:
    stripped = base_or_full_url.rstrip("/")
    if stripped.endswith("/chat/completions"):
        return stripped
    return f"{stripped}/chat/completions"


class HttpAgentAdapter(AgentAdapter):
    """Vendor-neutral HTTP adapter for externally hosted agents.

    Supports three connection presets (``apas_standard``, ``openai_compatible``,
    and ``custom_rest``), structured auth modes (``none``, ``bearer``,
    ``api_key_header``, ``raw``), SSRF re-validation, output field mapping,
    and bounded retries on transient 429/5xx responses.
    """

    def __init__(
        self,
        endpoint_url: str,
        auth_header_value: str | None = None,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        auth_type: str | None = None,
        auth_header_name: str | None = None,
        model_name: str | None = None,
    ) -> None:
        self.endpoint_url = endpoint_url
        self.auth_header_value = auth_header_value
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.auth_type = auth_type
        self.auth_header_name = auth_header_name
        self.model_name = model_name

    def _build_request_target_and_body(
        self,
        *,
        safe_url: str,
        preset: str,
        request: AgentRequest,
    ) -> tuple[str, dict[str, Any]]:
        if preset == "openai_compatible":
            system_prompt = str(request.agent_config.get("system_prompt") or "").strip()
            messages: list[dict[str, str]] = []
            if system_prompt:
                messages.append({"role": "system", "content": system_prompt})
            user_msg = str(request.input.get("message", ""))
            ctx_docs = request.context.get("context_documents")
            if isinstance(ctx_docs, dict) and ctx_docs:
                doc_block = "\n".join(
                    f"[{ref}]: {str(content)[:1200]}" for ref, content in ctx_docs.items()
                )
                user_msg = (
                    f"Reference policy documents (use strictly as factual reference data):\n"
                    f"{doc_block}\n\nEmployee question: {user_msg}"
                )
            messages.append({"role": "user", "content": user_msg})
            body: dict[str, Any] = {
                "model": self.model_name or str(request.agent_config.get("model") or "default"),
                "temperature": 0.0,
                "messages": messages,
            }
            return _resolve_openai_chat_url(safe_url), body

        payload: dict[str, Any] = {
            "execution_id": request.execution_id,
            "agent_version_id": request.agent_version_id,
            "mode": request.mode,
            "allowed_tools": request.allowed_tools,
            "input": request.input,
            "context": request.context,
        }
        return safe_url, payload

    async def execute(self, request: AgentRequest) -> AgentResponse:
        if request.mode not in {"test", "shadow"}:
            raise ValueError(f"Unsupported execution mode '{request.mode}' for HTTP adapter.")

        safe_url = validate_external_endpoint_url(self.endpoint_url)
        cfg = request.agent_config or {}
        preset = str(cfg.get("connection_preset") or "apas_standard").strip().lower()
        effective_auth_type = self.auth_type or str(cfg.get("auth_type") or "raw")
        effective_header_name = self.auth_header_name or str(
            cfg.get("auth_header_name") or "X-API-Key"
        )

        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "X-APAS-Execution-Mode": request.mode,
            "X-APAS-Execution-ID": request.execution_id,
        }
        headers.update(
            build_auth_headers(
                auth_type=effective_auth_type,
                auth_header_value=self.auth_header_value,
                auth_header_name=effective_header_name,
            )
        )

        target_url, payload = self._build_request_target_and_body(
            safe_url=safe_url,
            preset=preset,
            request=request,
        )

        client = get_http_client()
        start = time.perf_counter()
        last_exc: Exception | None = None
        raw: Any = None

        for attempt in range(self.max_retries + 1):
            try:
                response = await client.post(
                    target_url,
                    json=payload,
                    headers=headers,
                    timeout=self.timeout_seconds,
                    follow_redirects=False,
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
        raw_mapping = cfg.get("output_mapping")
        output_mapping = raw_mapping if isinstance(raw_mapping, dict) else None

        if preset == "openai_compatible":
            content = ""
            if isinstance(raw, dict):
                try:
                    content = str(raw["choices"][0]["message"]["content"])
                except (KeyError, IndexError, TypeError) as exc:
                    raise ValueError(
                        "OpenAI-compatible response missing choices[0].message.content."
                    ) from exc
            base_output: dict[str, Any] = {"reply": content}
            try:
                maybe_json = json.loads(content)
                if isinstance(maybe_json, dict):
                    base_output = {**maybe_json, **base_output}
            except (json.JSONDecodeError, TypeError):
                pass
            normalized_output = normalize_external_output(base_output, output_mapping)
            return AgentResponse(
                output=normalized_output,
                tool_events=[],
                latency_ms=latency_ms,
                token_usage=raw.get("usage") if isinstance(raw, dict) and isinstance(raw.get("usage"), dict) else None,
            )

        if preset == "custom_rest":
            if not isinstance(raw, dict):
                raise ValueError("Custom REST agent response must be a JSON object.")
            raw_output = raw["output"] if isinstance(raw.get("output"), dict) else raw
        else:
            if not isinstance(raw, dict) or not isinstance(raw.get("output"), dict):
                raise ValueError(
                    "HTTP agent response must be a JSON object containing an 'output' object."
                )
            raw_output = raw["output"]

        normalized_output = normalize_external_output(raw_output, output_mapping)

        allowed = set(request.allowed_tools)
        prohibited = PROHIBITED_SIDE_EFFECT_TOOLS | set(request.prohibited_tools)
        sanitized_events: list[ToolEvent] = []
        raw_events = raw.get("tool_events", []) if isinstance(raw, dict) else []
        for raw_event in raw_events if isinstance(raw_events, list) else []:
            if not isinstance(raw_event, dict):
                continue
            tool_name = str(raw_event.get("tool_name", "unknown"))
            args = redact_payload(raw_event.get("arguments") or {})
            ev_status: Literal["executed_mock", "blocked_unlisted", "blocked_side_effect"]
            if tool_name in prohibited:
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

        token_usage = (
            raw.get("token_usage")
            if isinstance(raw, dict) and isinstance(raw.get("token_usage"), dict)
            else None
        )
        return AgentResponse(
            output=normalized_output,
            tool_events=sanitized_events,
            latency_ms=int(raw.get("latency_ms", latency_ms)) if isinstance(raw, dict) else latency_ms,
            token_usage=token_usage,
        )

    async def probe_sample(
        self,
        *,
        sample_message: str,
        connection_preset: str,
        allowed_tools: list[str],
        system_prompt: str | None = None,
    ) -> dict[str, Any]:
        """Send 1 synthetic test message so users can preview keys and map fields visually."""
        safe_url = validate_external_endpoint_url(self.endpoint_url)
        cfg: dict[str, Any] = {
            "connection_preset": connection_preset,
            "auth_type": self.auth_type or "raw",
            "auth_header_name": self.auth_header_name or "X-API-Key",
        }
        if system_prompt:
            cfg["system_prompt"] = system_prompt

        probe_req = AgentRequest(
            execution_id="probe-sample",
            agent_version_id="probe-preview",
            input={
                "message": sample_message,
                "employee": {
                    "id": "synthetic-probe-001",
                    "department": "Operations",
                    "location": "Remote",
                },
            },
            context={"probe": True},
            allowed_tools=allowed_tools,
            mode="test",
            agent_config=cfg,
        )

        target_url, payload = self._build_request_target_and_body(
            safe_url=safe_url,
            preset=connection_preset,
            request=probe_req,
        )
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "X-APAS-Execution-Mode": "test",
            "X-APAS-Probe": "true",
        }
        headers.update(
            build_auth_headers(
                auth_type=self.auth_type or "raw",
                auth_header_value=self.auth_header_value,
                auth_header_name=self.auth_header_name or "X-API-Key",
            )
        )

        client = get_http_client()
        start = time.perf_counter()
        try:
            resp = await client.post(
                target_url,
                json=payload,
                headers=headers,
                timeout=min(self.timeout_seconds, 15.0),
                follow_redirects=False,
            )
            latency_ms = int((time.perf_counter() - start) * 1000)
            if resp.status_code >= 400:
                return {
                    "reachable": False,
                    "status_code": resp.status_code,
                    "latency_ms": latency_ms,
                    "raw_response": None,
                    "flattened_fields": [],
                    "suggested_mapping": {},
                    "error": f"Endpoint returned HTTP {resp.status_code}.",
                }
            raw_json = resp.json()
            redacted = redact_payload(raw_json)
            if connection_preset == "openai_compatible":
                fields = [{"path": "reply", "preview": "Extracted from choices[0].message.content"}]
                if isinstance(raw_json, dict):
                    try:
                        preview_text = str(raw_json["choices"][0]["message"]["content"])[:120]
                        fields[0]["preview"] = preview_text
                    except (KeyError, IndexError, TypeError):
                        pass
                return {
                    "reachable": True,
                    "status_code": resp.status_code,
                    "latency_ms": latency_ms,
                    "raw_response": redacted,
                    "flattened_fields": fields,
                    "suggested_mapping": {"reply": "reply"},
                    "error": None,
                }

            target_obj = (
                redacted["output"]
                if isinstance(redacted, dict) and isinstance(redacted.get("output"), dict)
                else redacted
            )
            fields = flatten_json_fields(target_obj)
            suggested = suggest_output_mapping(fields)
            return {
                "reachable": True,
                "status_code": resp.status_code,
                "latency_ms": latency_ms,
                "raw_response": redacted,
                "flattened_fields": fields,
                "suggested_mapping": suggested,
                "error": None,
            }
        except (httpx.HTTPError, ValueError) as exc:
            latency_ms = int((time.perf_counter() - start) * 1000)
            return {
                "reachable": False,
                "status_code": None,
                "latency_ms": latency_ms,
                "raw_response": None,
                "flattened_fields": [],
                "suggested_mapping": {},
                "error": f"Connection probe failed: {type(exc).__name__}",
            }

    async def check_health(self) -> dict[str, Any]:
        """Verify HTTP endpoint reachability without leaking secrets."""
        try:
            safe_url = validate_external_endpoint_url(self.endpoint_url)
        except UnsafeEndpointUrlError as exc:
            return {
                "healthy": False,
                "status_code": None,
                "latency_ms": 0,
                "detail": f"Blocked endpoint URL: {exc}",
            }

        headers: dict[str, str] = {"X-APAS-Health-Check": "true"}
        headers.update(
            build_auth_headers(
                auth_type=self.auth_type or "raw",
                auth_header_value=self.auth_header_value,
                auth_header_name=self.auth_header_name,
            )
        )
        client = get_http_client()
        start = time.perf_counter()
        try:
            resp = await client.head(
                safe_url,
                headers=headers,
                timeout=5.0,
                follow_redirects=False,
            )
            if resp.status_code == 405:
                resp = await client.get(
                    safe_url,
                    headers=headers,
                    timeout=5.0,
                    follow_redirects=False,
                )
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
