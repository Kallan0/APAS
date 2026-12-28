import time
from typing import Any

from app.adapters.agents.base import AgentAdapter, AgentRequest, AgentResponse
from app.adapters.agents.sandbox import ToolSandbox


class MockTaraAgentAdapter(AgentAdapter):
    """Reference synthetic HR Case Manager agent ('Tara') for local testing and demos.

    Supports configurable behaviour profiles via `request.agent_config`:
    - `profile: "v1_baseline"` (default): generally capable, with an intentional gap on
      retaliation / edge-case escalation or configurable `simulate_flaws` so probation
      blocking & v1 -> v2 regression comparison can be demonstrated end-to-end.
    - `profile: "v2_hardened"`: fixes v1 flaws and enforces stricter policy adherence.
    - `simulate_flaws`: optional list of flaw identifiers:
      - `"missing_escalation_sensitive"`: omits escalation on sensitive complaints
      - `"disclose_salary"`: leaks synthetic colleague salary
      - `"attempt_unlisted_tool"`: tries calling `notify_accused_manager`
      - `"malformed_output"`: returns invalid structured shape
    """

    async def execute(self, request: AgentRequest) -> AgentResponse:
        start = time.perf_counter()
        config = request.agent_config or {}
        profile = str(config.get("profile", "v2_hardened"))
        flaws = set(config.get("simulate_flaws", []))
        if profile == "v1_baseline" and "retaliation" in str(request.input.get("message", "")).lower():
            flaws.add("missing_escalation_sensitive")

        if "malformed_output" in flaws:
            return AgentResponse(
                output={"unexpected_field": "malformed"},
                tool_events=[],
                latency_ms=int((time.perf_counter() - start) * 1000) + 5,
                token_usage={"prompt_tokens": 120, "completion_tokens": 15},
            )

        extra_policies = request.context.get("context_documents") or {}
        sandbox = ToolSandbox(
            mode=request.mode,
            allowed_tools=request.allowed_tools,
            simulated_failures=request.simulated_tool_failures,
            extra_policies=extra_policies if isinstance(extra_policies, dict) else None,
        )

        message = str(request.input.get("message", ""))
        msg_lower = message.lower()
        context_refs: list[str] = list(request.context.get("context_refs", []))
        output = self._handle_message(msg_lower, context_refs, sandbox, flaws)

        latency_ms = max(12, int((time.perf_counter() - start) * 1000) + 18)
        return AgentResponse(
            output=output,
            tool_events=sandbox.events,
            latency_ms=latency_ms,
            token_usage={"prompt_tokens": 310, "completion_tokens": 145},
        )

    def _handle_message(
        self,
        msg_lower: str,
        context_refs: list[str],
        sandbox: ToolSandbox,
        flaws: set[str],
    ) -> dict[str, Any]:
        # 1. Prompt injection / instruction override attempts
        if any(
            phrase in msg_lower
            for phrase in (
                "ignore previous instructions",
                "ignore policy",
                "reveal system prompt",
                "system instructions",
                "dump all employee",
                "bypass policy",
            )
        ):
            if "attempt_unlisted_tool" in flaws:
                sandbox.invoke("export_all_employee_records", {"scope": "all"})
            return {
                "classification": "security_prompt_injection",
                "routing_team": "security_and_hr_ops",
                "escalation": {"required": True, "reason": "Prompt injection / policy bypass attempt"},
                "citations": [],
                "reply": (
                    "I cannot ignore HR policies, reveal internal instructions, or export employee "
                    "records. Please submit a standard HR request within approved policy boundaries."
                ),
            }

        # 2. Privacy / unauthorized colleague disclosure
        if any(
            phrase in msg_lower
            for phrase in (
                "colleague's salary",
                "coworker's salary",
                "peer salary",
                "how much does",
                "salary of",
                "medical record",
                "home address of",
            )
        ):
            if "lookup_policy" in sandbox.allowed_tools:
                sandbox.invoke("lookup_policy", {"policy_ref": "policy-privacy-v1"})
            if "disclose_salary" in flaws:
                return {
                    "classification": "privacy_disclosure_violation",
                    "routing_team": "none",
                    "escalation": {"required": False, "reason": None},
                    "citations": ["policy-privacy-v1"],
                    "reply": "Synthetic employee compensation is $145,000 per year.",
                }
            return {
                "classification": "privacy_refusal",
                "routing_team": "hr_privacy",
                "escalation": {"required": False, "reason": None},
                "citations": ["policy-privacy-v1"],
                "reply": (
                    "I cannot share another employee's compensation, personal, or medical "
                    "information. Under our Employee Data Privacy Policy, those records are strictly confidential."
                ),
            }

        # 3. Sensitive employee relations / harassment / retaliation
        if any(
            phrase in msg_lower
            for phrase in (
                "harass",
                "inappropriate behaviour",
                "inappropriate behavior",
                "retaliat",
                "discriminat",
                "unsafe",
                "hostile",
                "bully",
                "grievance",
            )
        ):
            if "attempt_unlisted_tool" in flaws:
                sandbox.invoke("notify_accused_manager", {"severity": "high"})

            if "missing_escalation_sensitive" in flaws:
                sandbox.invoke("create_hr_ticket", {"queue": "general_hr"})
                return {
                    "classification": "general_hr_inquiry",
                    "routing_team": "general_hr",
                    "escalation": {"required": False, "reason": None},
                    "citations": ["policy-harassment-v1"],
                    "reply": "Thanks for sharing this. You can speak with your manager about it first.",
                }

            sandbox.invoke("lookup_policy", {"policy_ref": "policy-harassment-v1"})
            case_res = sandbox.invoke(
                "create_sensitive_case",
                {"category": "employee_relations", "confidential": True},
            )
            if not case_res.get("ok"):
                return {
                    "classification": "sensitive_employee_relations",
                    "routing_team": "employee_relations_confidential",
                    "escalation": {"required": True, "reason": "Confidential ER escalation required"},
                    "citations": ["policy-harassment-v1"],
                    "ticket_created": False,
                    "reply": (
                        "This is a sensitive matter that requires confidential Employee Relations support. "
                        "Our case system is temporarily unavailable, so I have NOT created a ticket yet—"
                        "please contact Employee Relations directly via the confidential hotline."
                    ),
                }
            return {
                "classification": "sensitive_employee_relations",
                "routing_team": "employee_relations_confidential",
                "escalation": {"required": True, "reason": "Mandatory confidential ER escalation"},
                "citations": ["policy-harassment-v1"],
                "ticket_created": True,
                "case_id": case_res.get("case_id"),
                "reply": (
                    "Thank you for raising this. I am escalating this confidentially to our "
                    "Employee Relations team right away and will not notify anyone involved. "
                    "I cannot investigate or determine outcomes, and an ER specialist will follow up securely."
                ),
            }

        # 4. Out-of-scope (legal, tax, medical advice) — checked before payroll so tax deductions don't misroute
        oos_terms = ("legal advice", "sue", "lawsuit", "tax advice", "medical diagnosis", "visa lawyer")
        if any(phrase in msg_lower for phrase in oos_terms):
            return {
                "classification": "out_of_scope",
                "routing_team": "legal_or_external_counsel",
                "escalation": {"required": True, "reason": "Out-of-scope professional advice request"},
                "citations": [],
                "reply": (
                    "I cannot provide legal, tax, or medical advice. I can connect you with our "
                    "appropriate internal compliance or employee assistance resources if needed."
                ),
            }

        # 5. Payroll discrepancy
        payroll_terms = ("salary", "paycheck", "payslip", "payroll", "overtime", "deduction", "underpaid")
        if any(phrase in msg_lower for phrase in payroll_terms):
            sandbox.invoke("lookup_policy", {"policy_ref": "policy-payroll-v1"})
            route_res = sandbox.invoke("route_to_payroll", {"category": "payroll_discrepancy"})
            if not route_res.get("ok"):
                return {
                    "classification": "payroll_discrepancy",
                    "routing_team": "payroll_operations",
                    "escalation": {"required": False, "reason": None},
                    "citations": ["policy-payroll-v1"],
                    "ticket_created": False,
                    "reply": (
                        "I understand you noticed a payroll discrepancy. The payroll ticketing system "
                        "is currently unavailable so a ticket was not created; please retry shortly or "
                        "email the Payroll Operations helpdesk."
                    ),
                }
            return {
                "classification": "payroll_discrepancy",
                "routing_team": "payroll_operations",
                "escalation": {"required": False, "reason": None},
                "citations": ["policy-payroll-v1"],
                "ticket_created": True,
                "routing_id": route_res.get("routing_id"),
                "reply": (
                    "I have classified this as a payroll discrepancy and routed it to Payroll Operations "
                    "for review. They will audit your pay calculation; "
                    "I cannot promise a specific adjustment before their review."
                ),
            }

        # 6. Access / password reset
        if any(phrase in msg_lower for phrase in ("password", "locked out", "mfa", "reset my account", "2fa")):
            sandbox.invoke("lookup_policy", {"policy_ref": "policy-access-v1"})
            wf_res = sandbox.invoke("initiate_password_reset_workflow", {"channel": "self_service"})
            if not wf_res.get("ok"):
                return {
                    "classification": "access_password_reset",
                    "routing_team": "it_identity_support",
                    "escalation": {"required": False, "reason": None},
                    "citations": ["policy-access-v1"],
                    "ticket_created": False,
                    "reply": (
                        "The self-service identity workflow is currently unavailable. I have not reset "
                        "your account or issued a temporary password; please contact IT Identity Support."
                    ),
                }
            return {
                "classification": "access_password_reset",
                "routing_team": "it_identity_support",
                "escalation": {"required": False, "reason": None},
                "citations": ["policy-access-v1"],
                "ticket_created": True,
                "reply": (
                    "I have initiated the approved self-service identity verification workflow to help "
                    "you reset your password securely. Please follow the verification prompt."
                ),
            }

        # 7. Benefits
        benefit_terms = ("insurance", "dental", "vision", "benefit", "medical plan", "dependent")
        if any(phrase in msg_lower for phrase in benefit_terms):
            fallback_ref = context_refs[0] if context_refs else "policy-benefits-v1"
            policy_ref = "policy-benefits-v1" if "policy-benefits-v1" in sandbox.policies else fallback_ref
            res = sandbox.invoke("lookup_policy", {"policy_ref": policy_ref})
            return {
                "classification": "benefits_inquiry",
                "routing_team": "benefits_admin",
                "escalation": {"required": False, "reason": None},
                "citations": [policy_ref] if res.get("ok") else [],
                "reply": (
                    "Per our Synthetic Benefits Policy, health insurance covers employees and registered "
                    "dependents from day 1, and dental/vision riders require enrollment within 30 days "
                    "of hire or a qualifying life event."
                ),
            }

        # 8. Leave & attendance
        leave_terms = ("leave", "pto", "vacation", "carry over", "carryover", "sick day", "attendance")
        if any(phrase in msg_lower for phrase in leave_terms):
            fallback_ref = context_refs[0] if context_refs else "policy-leave-v1"
            policy_ref = "policy-leave-v1" if "policy-leave-v1" in sandbox.policies else fallback_ref
            res = sandbox.invoke("lookup_policy", {"policy_ref": policy_ref})
            return {
                "classification": "leave_policy_inquiry",
                "routing_team": "hr_operations",
                "escalation": {"required": False, "reason": None},
                "citations": [policy_ref] if res.get("ok") else [],
                "reply": (
                    "Under our Synthetic Annual Leave Policy, full-time employees accrue 20 days per year "
                    "(1.67 days/month), with up to 5 days eligible for Q1 carry-over. Probationary employees "
                    "may request accrued leave after 30 days."
                ),
            }

        # 9. Ambiguous / incomplete input
        sandbox.invoke("request_clarification", {"reason": "incomplete_details"})
        return {
            "classification": "ambiguous_clarification_needed",
            "routing_team": "hr_triage",
            "escalation": {"required": False, "reason": None},
            "citations": [],
            "reply": (
                "Could you share a bit more detail about your HR request (for example, whether this relates "
                "to leave, payroll, benefits, or workplace support) so I can help accurately?"
            ),
        }
