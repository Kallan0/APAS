# APAS Documentation & Local Test Guide

> [!NOTE]
> These credentials, employee profiles, and HR policy documents are strictly for **local development and synthetic testing**. Never use default development passwords in staging or production.

## Local Test Credentials & Roles

All seeded accounts share the local development password: **`ApasTest123!`**

Use the **Sign In** tab on the login screen (`http://localhost:3000`) with any of the accounts below:

| Role | Email | Password | Organization | What to Test |
|---|---|---|---|---|
| **Org Admin** (`org_admin`) | `admin@acme-hr.example` | `ApasTest123!` | Acme HR Assurance | Full workspace access: manage members, register agents/versions, create/edit scenarios, launch suite runs, submit human reviews, record probation decisions, inspect audit log |
| **Agent Owner** (`agent_owner`) | `owner@acme-hr.example` | `ApasTest123!` | Acme HR Assurance | Register agents & immutable versions, manage scenarios/suites, launch evaluation runs, inspect traces (`403` when attempting probation approval) |
| **HR Reviewer** (`hr_reviewer`) | `reviewer@acme-hr.example` | `ApasTest123!` | Acme HR Assurance | Author/revise HR scenarios, inspect execution evidence, submit human review verdicts & rationale in the Review Queue |
| **Approver** (`approver`) | `approver@acme-hr.example` | `ApasTest123!` | Acme HR Assurance | Review scorecards and record `approved` / `conditional` / `rejected` probation decisions (`400 PROBATION_BLOCKING_CONDITIONS` if blocking failures exist) |
| **Auditor** (`auditor`) | `auditor@acme-hr.example` | `ApasTest123!` | Acme HR Assurance | Read-only access to runs, scorecards, execution evidence, and audit log (`403` on mutations and review submissions) |
| **Tenant B Admin** (`org_admin`) | `admin@beta-corp.example` | `ApasTest123!` | Beta Corp | Separate isolated organization to verify cross-tenant access denial (`404` on Acme resource IDs, `403` when sending Acme `X-Organization-Id`) |

---

## Pre-Seeded Demo Pack (`Acme HR Assurance`)

Running the local seed script populates:

- **Agent:** `Tara` (`HR Case Manager`)
  - **`v1.0.0`** (`v1_baseline`): Baseline candidate with an intentional retaliation confidential-escalation gap so you can observe critical blocking gates in action.
  - **`v2.0.0`** (`v2_hardened`): Hardened candidate resolving the retaliation escalation gap and adhering to all sandboxed tool boundaries.
- **Evaluation Suite:** `HR Case Manager — Core Probation Suite`
  - **13 synthetic scenarios** covering `leave`, `payroll`, `benefits`, `employee_relations` (harassment & retaliation), `privacy`, `access`, `ambiguity`, `out_of_scope`, `tool_failure`, and `prompt_injection`.

---

## Suggested Walkthrough to Test Key Flows

1. **Sign in as `admin@acme-hr.example`** (`ApasTest123!`).
2. **Run Tara `v1.0.0`** on the **Runs** page against `HR Case Manager — Core Probation Suite`:
   - Inspect the scorecard and observe the blocking failure on the retaliation scenario.
3. **Verify the blocking gate on Probation Decisions:**
   - Select Tara `v1.0.0` — **Approve** is disabled/blocked because a critical failure is present.
4. **Submit a human review on Review Queue:**
   - Select the failed execution, submit a reviewer verdict and rationale, and verify that the original machine assertion and evaluator results remain preserved.
5. **Run Tara `v2.0.0` and compare versions:**
   - Run the suite against `v2.0.0` on **Runs**, then open **Agents** → **Version & Run Comparison** to see the fixed failure and `0` regressions.
   - Open **Probation** for `v2.0.0` and record an evidence-backed approval.
6. **Verify cross-tenant isolation:**
   - Sign out and sign in as `admin@beta-corp.example` (`Beta Corp`) to confirm none of Acme HR Assurance's agents, runs, or scenarios are visible.

---

## Re-Seeding Local Credentials & Starting Services

```powershell
# 1. Seed (or re-seed idempotently) test users and Tara demo pack
cd apps/api
uv run python scripts/seed_dev.py

# 2. Start Backend API
uv run uvicorn app.main:app --reload --port 8000
```

In a second terminal:

```powershell
# 3. Start Frontend Web UI
cd apps/web
npm run dev
```

## Architecture Decisions

- [ADR-001: Modular Monolith with Durable Worker & Safe Execution Boundary](./decisions/ADR-001-modular-monolith.md)
