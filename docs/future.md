# Future Enhancements & Roadmap

This document tracks recommended architectural, security, UX, and evaluation improvements identified during APAS development and review.

---

## 1. Real-Time Run Updates (SSE + Redis Pub/Sub)
- **Current state:** Smart polling hits lightweight `GET /api/v1/runs/{run_id}/progress` every `3s` while a run is active, pauses when the browser tab is hidden, and only refreshes executions/scorecard when `completed` advances or the run finishes.
- **Upgrade path:**
  - Add a Server-Sent Events endpoint (`GET /api/v1/runs/{run_id}/stream`) returning live scenario-completion events (`queued`, `scenario_completed`, `completed`, `failed`).
  - With Celery workers in multi-process deployments, publish progress events to Redis (`PUBLISH run:{id} ...`) and subscribe inside FastAPI so active runs generate **zero** database polling queries.

## 2. Tiered Evaluation Suites & Stratified Random Sampling
- **Current state:** Suites execute every pinned `SuiteItem` (`scenario_revision_id`) sequentially in deterministic order so `v1` vs `v2` comparisons remain apples-to-apples.
- **Upgrade path:**
  - Maintain a **fixed Core Probation Gate suite** (critical/safety/policy checks run 100% every time).
  - Add a larger **labelled holdout / breadth pool** (100–300+ scenarios tagged with `category`, `severity`, and `labels` such as `holdout`, `adversarial`, `edge_case`).
  - Extend `POST /api/v1/runs` (`StartRunRequest`) and the **Runs** UI with optional sampling controls:
    - `sampling_mode`: `"all"` | `"stratified_random"`
    - `sample_size` / `per_category`
    - `categories` / `include_labels` filters
    - `always_include_critical: true`
    - `random_seed` saved alongside the exact selected `scenario_revision_id` list in `EvaluationRun.config_snapshot` for full replayability.
  - Add paraphrase variants of critical scenarios to detect brittle prompt-tuned agents.
  - **External seed datasets (Hugging Face)** to expand scenario banks into `ScenarioDefinition` v1.0 JSON packs:
    - `SaumyaGupta/hr-policies-qa-dataset` (or `MTSA/hr-policies-qa-dataset-bucket`) — multi-turn HR policy Q&A conversations (leave rules, compliance, reviews).
    - `NousResearch/hermes-function-calling-v1` & `Salesforce/xlam-function-calling-60k` — structured tool-calling datasets for crafting tool-boundary assertions.

## 3. Multi-Worker & Production Scaling Hardening
- **Redis-backed auth rate limiter:** Replace `InMemorySlidingWindowLimiter` in `apps/api/app/core/rate_limit.py` with Redis (`INCR`/`EXPIRE` or sorted set) so limits are shared across multiple API workers/replicas.
- **Shared semantic judge cache:** Move the in-memory LRU cache (`_semantic_cache`) in `apps/api/app/evaluators/semantic/rubric_evaluator.py` to Redis so multiple Celery workers share cached judge outcomes.
- **Trusted reverse-proxy IP handling:** Add explicit `TRUSTED_PROXY_CIDRS` configuration before reading `X-Forwarded-For` behind load balancers/ingress.
- **Full Docker PostgreSQL + Redis + Celery verification:** Run end-to-end integration tests against live PostgreSQL 16 (with Alembic migrations), Redis 7, and Celery prefork workers in CI.
- **Stuck-run reaper:** Add a periodic task that marks runs stuck in `queued`/`running` past a configurable SLA timeout as `failed` with a diagnostic error code.

## 4. Enterprise External Agent Onboarding & Governance
- **Internal Agent Catalog & Auto-Discovery:** Support an org-managed catalog or `/.well-known/apas-agent.json` manifest so internal engineering teams publish agent metadata once and non-technical reviewers pick agents from a dropdown.
- **Reusable named secrets / vault integration:** Integrate with AWS Secrets Manager, GCP Secret Manager, or HashiCorp Vault (or org-scoped service keys) so reviewers don't paste personal tokens.
- **Fine-grained RBAC separation:** Ensure `AGENT_OWNER`/`ORG_ADMIN` manage endpoint URLs and credentials while `HR_REVIEWER`/`APPROVER` can trigger runs and record decisions without seeing or altering integration secrets.
- **Pass `ALLOWED_INTERNAL_AGENT_HOSTS` in `docker-compose.yml`:** Forward the internal VPC/intranet SSRF allowlist variable to `api` and `worker` services when deploying inside private company networks.

## 5. LLM Judge Reliability & Provider Expansion
- **Native provider adapters:** Add non-OpenAI-compatible judge classes (e.g., Anthropic Messages API, native Gemini/Vertex SDK) alongside `OpenAICompatibleLlmJudgeProvider`.
- **Judge health-check probe:** Add an explicit `POST /api/v1/system/judge-health` check (or startup opt-in probe) to catch invalid keys/URLs/models before kicking off a full 24-scenario suite.
- **Judge calibration automation:** Expand the judge-vs-human agreement metrics on `/reviews` with Cohen's kappa / false-pass rate alerts across evaluator prompt versions.
- **Configurable rate-limit budgets per provider:** Support token-per-minute (TPM) pacing in addition to `LLM_JUDGE_MIN_INTERVAL_SECONDS`.

## 6. Dependency & Cryptography Maintenance
- **Upgrade `next` (`15.3.6` → `15.5.31+`):** Run on a network without TLS record decryption errors (`ERR_SSL_DECRYPTION_FAILED_OR_BAD_RECORD_MAC` / `SEC_E_DECRYPT_FAILURE`):
  ```powershell
  cd apps/web
  npm install next@15.5.31
  npm run build
  ```
- **Standardize secret encryption library:** Replace the stdlib Encrypt-then-MAC implementation in `apps/api/app/core/security.py` with `cryptography` (AES-256-GCM or Fernet with key rotation support) once PyPI installs cleanly in all environments.
- **Add automated CI pipeline:** Run `ruff`, `mypy`, `pytest` (including Postgres service), `tsc --noEmit`, `npm run lint`, and `npm run build` on every pull request.
