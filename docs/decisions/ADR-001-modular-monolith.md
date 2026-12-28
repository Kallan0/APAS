# ADR-001: Modular Monolith with Durable Worker & Safe Execution Boundary

- **Status:** Accepted
- **Date:** 2026-12-23

## Context
APAS requires transactional consistency across agent versions, immutable scenario revisions, evaluation runs, human reviews, probation decisions, and append-only audit logs, alongside asynchronous suite execution.

## Decision
1. Build a **modular monolith** in Python (FastAPI + SQLAlchemy 2 + Pydantic v2 + Alembic) backed by PostgreSQL and Redis/Celery.
2. Enforce a strict **code-level safe execution boundary**: every `test` or `shadow` run passes through an explicit tool allowlist and sandbox guard that blocks unlisted or side-effecting tool calls before invocation.
3. Run **deterministic assertions first**, reserving LLM-as-judge evaluators for semantic rubric criteria behind a replaceable provider interface, with structured output validation and error isolation so evaluator outages never count as agent failures.
4. Keep local development and automated testing reproducible with synthetic data and an inline async execution fallback when Redis/Celery workers are not running.
