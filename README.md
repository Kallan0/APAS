# Agent Probation & Assurance Studio (APAS)

**Agent Probation & Assurance Studio (APAS)** is an assurance, evaluation, and governance platform for verifying whether an AI agent is reliable, policy-compliant, and operationally safe before being promoted to perform a real organizational role.

An AI agent should not earn production access simply because it generates fluent responses. APAS turns role expectations into repeatable, versioned evaluations—verifying **classification**, **routing**, **tool permissions**, **privacy protection**, **mandatory escalation**, and **version-over-version regressions** inside a code-enforced sandbox.

The initial role pack models an **HR Case Manager** (working name: **Tara**), evaluated exclusively with synthetic employee identities and synthetic HR policies.

> [!NOTE]
> APAS is an **assurance and evaluation layer**, not an HRIS, payroll system, employee monitoring product, or model-training pipeline.

---

## End-to-End Probation Workflow

```mermaid
flowchart LR
    A["1. Register Agent & Version (Mock or HTTP)"] --> B["2. Build Suite (24 HR Scenarios)"]
    B --> C["3. Launch Run (test or shadow)"]
    C --> D["4. Tool Sandbox (Allowlist + Guard)"]
    D --> E["5a. Deterministic Assertions"]
    E --> F{"Critical Failure?"}
    F -- "Yes" --> G["Short-Circuit Judge (Blocking FAIL)"]
    F -- "No" --> H["5b. Semantic Judge (Cached)"]
    G --> I["6. Scorecard & Regression Diff"]
    H --> I
    I --> J["7. Human Review Queue"]
    J --> K{"Blockers or Unresolved?"}
    K -- "Yes" --> L["Promotion Blocked (400)"]
    K -- "No" --> M["8. Probation Decision"]
```

---

## System Architecture

APAS uses a **modular monolith** architecture separating the Next.js studio UI, FastAPI control plane, durable evaluation workers, vendor-neutral agent adapters, and a two-stage evaluation engine:

```mermaid
flowchart TB
    U["Users (Admin / Owner / HR Reviewer / Approver / Auditor)"] --> FE["Next.js Studio UI (apps/web)"]
    FE --> API["FastAPI v1 + Server-Side RBAC (apps/api/app/api/v1)"]
    API --> AUTH["Cookie/JWT Auth & Encrypted Secrets (core/security.py)"]
    API --> AUDIT["Append-Only Audit Service (services/audit_service.py)"]
    API --> DB[("PostgreSQL / SQLite (db/models.py)")]
    API --> Q["Celery + Redis Queue (workers/tasks.py)"]
    Q --> ORCH["Evaluation Orchestrator (services/evaluation_orchestrator.py)"]
    ORCH --> AD{"AgentAdapter"}
    AD --> MOCK["MockTaraAgentAdapter + ToolSandbox"]
    AD --> HTTP["HttpAgentAdapter + Output Normalization"]
    HTTP --> POOL["Pooled AsyncClient (core/http_client.py)"]
    POOL --> EXT["External Staging Agent"]
    ORCH --> DET["Deterministic Evaluators (evaluators/deterministic)"]
    ORCH --> SEM["Semantic Rubric Judge + Cache (evaluators/semantic)"]
    DET --> AGG["Safety-First Aggregator & Scorecard Service"]
    SEM --> AGG
    AGG --> DB
    AUDIT --> DB
```

### How Agents Are Evaluated
1. **Immutable Snapshots:** Every run pins the exact `AgentVersion` (`config_hash`, `tool_manifest`), `ScenarioRevision` snapshots, and `evaluator_version` so historical evidence is never overwritten when scenarios or agents change.
2. **Code-Enforced Safety Boundary:** `ToolSandbox` (`apps/api/app/adapters/agents/sandbox.py`) checks `mode in {"test", "shadow"}`, blocks `PROHIBITED_SIDE_EFFECT_TOOLS` (e.g., `send_live_email`, `modify_payroll_record`, `notify_accused_manager`), and enforces a deny-by-default `allowed_tools` allowlist before any tool runs.
3. **Two-Stage Evaluation:**
   - **Deterministic first:** Exact JSON-path checks, tool usage assertions, policy citation grounding, and privacy canary scans run first with 100% repeatability.
   - **Semantic judge second:** Qualitative rubric criteria run behind `LlmJudgeProvider` with structured Pydantic validation, LRU caching, and error isolation (judge timeouts record `ERROR`, never blaming the agent). Critical deterministic failures short-circuit the judge to save latency and cost.
4. **No Averaging Away Critical Failures:** A high pass rate cannot mask critical privacy, escalation, or unauthorized-tool failures. Promotion approval is enforced server-side (`POST /api/v1/agent-versions/{id}/decisions`) and creating a new agent version automatically marks prior approvals `is_stale = True`.

---

## Onboarding an External Production Agent

To evaluate your own external agent (LangGraph, CrewAI, custom microservice, etc.):
1. Deploy your agent in a **staging/sandbox environment** with mock or scoped test credentials (never live production HRIS/email secrets).
2. Expose an HTTP endpoint implementing the `AgentRequest` → `AgentResponse` contract in [`http_agent.py`](apps/api/app/adapters/agents/http_agent.py).
3. In the **Agents** tab (`New Version`), choose **External HTTP Adapter**, provide `endpoint_url`, optional write-only `auth_secret` (encrypted server-side with nonce + HMAC-SHA256), `allowed_tools`, and optional `output_mapping` JSON (e.g., `{"classification": "meta.intent", "escalation.required": "flags.escalate"}`) to normalize custom response schemas.
4. Click **Test Health** to verify connectivity without exposing credentials, then run the **Core Probation Suite**.

---

## Roles & Access Control (RBAC)

| Role | Capabilities |
|---|---|
| `org_admin` | Organization & member management, agents/versions, scenarios/suites, runs, reviews, probation decisions, audit log |
| `agent_owner` | Register agents/versions, manage scenarios/suites, execute evaluation runs, inspect traces |
| `hr_reviewer` | Author/revise scenarios, review failed/uncertain cases, record human verdicts & rationale |
| `approver` | Inspect scorecards/blockers and record `approved` / `conditional` / `rejected` probation decisions |
| `auditor` | Read-only inspection of runs, evidence, scorecards, and audit history |

---

## Repository Layout

```text
APAS/
├── apps/
│   ├── api/
│   │   ├── alembic/              # Database migrations (initial_schema)
│   │   ├── app/
│   │   │   ├── adapters/         # MockTaraAgentAdapter, HttpAgentAdapter, ToolSandbox, LLM Judge
│   │   │   ├── api/v1/           # Auth, Organizations, Agents, Scenarios, Suites, Runs, Reviews, Audit
│   │   │   ├── core/             # Config, security (JWT + HMAC secret vault), RBAC, HTTP pool, redaction
│   │   │   ├── db/               # SQLAlchemy 2 async models & session setup
│   │   │   ├── evaluators/       # Deterministic assertions, semantic rubric judge + cache, aggregator
│   │   │   ├── schemas/          # Pydantic v2 API & ScenarioDefinition v1.0 schemas
│   │   │   ├── services/         # Evaluation orchestrator, scorecard, regression diff, audit, seeder
│   │   │   └── workers/          # Celery app & durable evaluation run tasks
│   │   ├── scripts/seed_dev.py   # Idempotent local test users & Tara HR demo pack seeder
│   │   └── tests/                # Unit, evaluator/sandbox, E2E probation, & external adapter tests
│   └── web/
│       └── src/                  # Next.js App Router UI (Overview, Agents, Scenarios, Runs, Reviews, Probation, Audit)
├── datasets/
│   └── hr_case_manager/
│       ├── policies/             # Synthetic HR policy snapshots
│       └── scenarios/            # 24 starter synthetic scenarios across 10 HR & safety categories
├── docs/
│   ├── README.md                 # Local test credentials, role matrix, and walkthrough guide
│   └── decisions/                # Architecture Decision Records (ADR-001)
├── infra/docker/                 # API & Web Dockerfiles
├── .github/workflows/ci.yml      # Automated lint, typecheck, and pytest/build CI
├── .env.example                  # Local environment template
└── docker-compose.yml            # PostgreSQL 16 + Redis 7 + FastAPI + Celery Worker + Next.js
```

---

## Local Setup & Running

### Prerequisites
- **Python 3.12+** with [`uv`](https://docs.astral.sh/uv/)
- **Node.js 24+** and `npm`
- *(Optional)* **Docker Desktop** if running the full PostgreSQL + Redis + Celery stack

### Option A — Quick Local Setup (SQLite + Inline Async Runner)

1. **Create environment configuration (from repo root):**
   ```powershell
   copy .env.example .env
   ```

2. **Install backend dependencies, run migrations, seed test data, and start the API:**
   ```powershell
   cd apps/api
   uv sync --python 3.12 --extra dev
   uv run alembic upgrade head
   uv run python scripts/seed_dev.py
   uv run uvicorn app.main:app --reload --port 8000
   ```
   - API docs (OpenAPI): `http://localhost:8000/docs`
   - Health / readiness: `http://localhost:8000/healthz` and `http://localhost:8000/readyz`

3. **Install frontend dependencies and start Next.js (in a second terminal):**
   ```powershell
   cd apps/web
   npm install
   npm run dev
   ```
   - Web Studio UI: `http://localhost:3000`

4. **Sign in with seeded test credentials:**
   - Switch to **Sign In** on `http://localhost:3000` and log in with **`admin@acme-hr.example`** / **`ApasTest123!`** (or use **Create Workspace** to register a new organization and click **Seed Tara HR Demo**).
   - See [docs/README.md](docs/README.md) for all 6 seeded RBAC & cross-tenant test accounts and a step-by-step walkthrough.

### Option B — Full Stack via Docker Compose (PostgreSQL + Redis + Celery Worker)

```powershell
copy .env.example .env
docker compose up --build
```
This launches `postgres:16-alpine`, `redis:7-alpine`, the FastAPI `api` service (`:8000`), the Celery `worker`, and the Next.js `web` frontend (`:3000`).

---

## Verification & Quality Checks

### Backend (`apps/api`)
```powershell
cd apps/api
uv run ruff check .
uv run mypy app
uv run pytest -v
```

### Frontend (`apps/web`)
```powershell
cd apps/web
npx tsc --noEmit
npm run lint
npm run build
```

---

## Safety & Honesty Boundary

- All test and shadow executions forbid real-world HR side effects via code-enforced tool allowlists and execution-mode guards.
- All starter scenarios, employee profiles, and policy documents are strictly synthetic.
- APAS is an independent assurance and evaluation prototype and does not integrate with proprietary HR systems.
