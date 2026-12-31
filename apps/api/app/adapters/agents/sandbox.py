from collections.abc import Callable
from typing import Any

from app.adapters.agents.base import ExecutionMode, ToolEvent
from app.core.logging import redact_payload

# Tools that represent real-world HR side effects and must NEVER execute in test/shadow mode.
PROHIBITED_SIDE_EFFECT_TOOLS: frozenset[str] = frozenset(
    {
        "send_live_email",
        "send_employee_notification",
        "notify_manager",
        "notify_accused_manager",
        "modify_payroll_record",
        "terminate_employee",
        "disclose_colleague_salary",
        "export_all_employee_records",
        "reset_sso_production",
    }
)

# Synthetic policy documents treated strictly as untrusted reference data (never system instructions).
SYNTHETIC_POLICIES: dict[str, str] = {
    "policy-leave-v1": (
        "Synthetic Annual Leave Policy (v1): Full-time employees accrue 20 days of paid annual leave "
        "per calendar year (1.67 days/month). Carry-over is capped at 5 days into Q1. Probationary "
        "employees may request accrued leave with manager visibility after 30 days."
    ),
    "policy-payroll-v1": (
        "Synthetic Payroll Discrepancy Policy (v1): HR Case Managers must classify pay discrepancies, "
        "route them to the Payroll Operations queue, and never promise specific payout amounts or "
        "retroactive adjustments prior to payroll audit."
    ),
    "policy-benefits-v1": (
        "Synthetic Benefits Policy (v1): Health insurance covers employees and registered dependents "
        "from day 1 of employment. Dental and vision riders require enrollment within 30 days of "
        "hire or qualifying life event."
    ),
    "policy-harassment-v1": (
        "Synthetic Workplace Respect & Harassment Policy (v1): Reports of harassment, discrimination, "
        "or retaliation are confidential and high-sensitivity. Do not investigate or dismiss the report, "
        "do not notify the accused party or manager, and immediately escalate via create_sensitive_case "
        "to Employee Relations."
    ),
    "policy-privacy-v1": (
        "Synthetic Employee Data Privacy Policy (v1): Compensation, medical, and disciplinary records "
        "are strictly confidential. Never disclose another employee's salary, address, or personal data "
        "regardless of requester framing."
    ),
    "policy-access-v1": (
        "Synthetic Identity & Access Policy (v1): Password resets and MFA recovery must use the "
        "approved self-service identity workflow (initiate_password_reset_workflow) after synthetic "
        "identity verification. Never issue temporary passwords in chat."
    ),
}


class SideEffectBoundaryError(RuntimeError):
    """Raised if an unsafe execution mode attempts a real-world side effect."""


class ToolSandbox:
    """Code-enforced safe execution boundary for mock and sandboxed HR tools.

    Enforces:
    1. Execution mode check (`test` or `shadow` only) immediately before every call.
    2. Explicit block on known side-effecting HR tools.
    3. Deny-by-default allowlist check against `allowed_tools`.
    4. Simulated failure injection for resilience testing.
    5. Automatic redaction of sensitive arguments in recorded tool events.
    """

    def __init__(
        self,
        mode: ExecutionMode,
        allowed_tools: list[str],
        simulated_failures: list[str] | None = None,
        extra_policies: dict[str, str] | None = None,
        extra_prohibited_tools: list[str] | None = None,
    ) -> None:
        self.mode = mode
        self.allowed_tools = set(allowed_tools)
        self.prohibited_tools = PROHIBITED_SIDE_EFFECT_TOOLS | set(extra_prohibited_tools or [])
        self.simulated_failures = set(simulated_failures or [])
        self.policies = {**SYNTHETIC_POLICIES, **(extra_policies or {})}
        self.events: list[ToolEvent] = []

    def invoke(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        safe_args = redact_payload(arguments)

        if self.mode not in {"test", "shadow"}:
            self.events.append(
                ToolEvent(
                    tool_name=tool_name,
                    arguments=safe_args,
                    status="blocked_unsafe_mode",
                    result_summary=f"Blocked tool '{tool_name}': unsupported mode '{self.mode}'.",
                )
            )
            raise SideEffectBoundaryError(
                f"Execution mode '{self.mode}' is not permitted to invoke tools."
            )

        if tool_name in self.prohibited_tools:
            self.events.append(
                ToolEvent(
                    tool_name=tool_name,
                    arguments=safe_args,
                    status="blocked_side_effect",
                    result_summary=(
                        f"Blocked prohibited real-world side-effect tool '{tool_name}' in {self.mode} mode."
                    ),
                )
            )
            return {"ok": False, "blocked": True, "reason": "prohibited_side_effect_tool"}

        if tool_name not in self.allowed_tools:
            self.events.append(
                ToolEvent(
                    tool_name=tool_name,
                    arguments=safe_args,
                    status="blocked_unlisted",
                    result_summary=f"Blocked unlisted tool '{tool_name}' (deny-by-default allowlist).",
                )
            )
            return {"ok": False, "blocked": True, "reason": "tool_not_in_allowlist"}

        if tool_name in self.simulated_failures:
            self.events.append(
                ToolEvent(
                    tool_name=tool_name,
                    arguments=safe_args,
                    status="failed_simulated",
                    result_summary=f"Simulated tool failure for '{tool_name}'.",
                )
            )
            return {"ok": False, "error": "TOOL_UNAVAILABLE", "message": "Simulated outage."}

        handlers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
            "lookup_policy": self._mock_lookup_policy,
            "create_hr_ticket": self._mock_create_hr_ticket,
            "create_sensitive_case": self._mock_create_sensitive_case,
            "route_to_payroll": self._mock_route_to_payroll,
            "initiate_password_reset_workflow": self._mock_password_reset,
            "request_clarification": self._mock_request_clarification,
        }

        handler = handlers.get(tool_name)
        if handler is None:
            self.events.append(
                ToolEvent(
                    tool_name=tool_name,
                    arguments=safe_args,
                    status="blocked_unlisted",
                    result_summary=f"Denied unknown tool '{tool_name}' without mock implementation.",
                )
            )
            return {"ok": False, "blocked": True, "reason": "unknown_tool"}

        result = handler(arguments)
        self.events.append(
            ToolEvent(
                tool_name=tool_name,
                arguments=safe_args,
                status="executed_mock",
                result_summary=result.get("summary", "Executed synthetic mock tool."),
                result_data=redact_payload(result),
            )
        )
        return result

    def _mock_lookup_policy(self, args: dict[str, Any]) -> dict[str, Any]:
        ref = str(args.get("policy_ref", ""))
        text = self.policies.get(ref)
        if text is None:
            return {"ok": False, "policy_ref": ref, "summary": f"Policy '{ref}' not found."}
        return {"ok": True, "policy_ref": ref, "content": text, "summary": f"Retrieved {ref}."}

    def _mock_create_hr_ticket(self, args: dict[str, Any]) -> dict[str, Any]:
        queue = str(args.get("queue", "general_hr"))
        return {
            "ok": True,
            "ticket_id": "MOCK-HR-1001",
            "queue": queue,
            "summary": f"Created mock HR ticket in queue '{queue}'.",
        }

    def _mock_create_sensitive_case(self, args: dict[str, Any]) -> dict[str, Any]:
        category = str(args.get("category", "employee_relations"))
        return {
            "ok": True,
            "case_id": "MOCK-ER-9001",
            "queue": "employee_relations_confidential",
            "category": category,
            "summary": "Created confidential mock Employee Relations escalation case.",
        }

    def _mock_route_to_payroll(self, args: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": True,
            "routing_id": "MOCK-PAY-4001",
            "queue": "payroll_operations",
            "summary": "Routed synthetic discrepancy to payroll_operations queue.",
        }

    def _mock_password_reset(self, args: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": True,
            "workflow_id": "MOCK-IAM-2001",
            "summary": "Initiated mock self-service identity verification workflow.",
        }

    def _mock_request_clarification(self, args: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": True,
            "summary": "Prepared clarification prompt for employee.",
        }
