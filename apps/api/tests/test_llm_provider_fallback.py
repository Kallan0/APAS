import asyncio
import logging
from typing import Any

import httpx
import pytest

from app.adapters.llm import provider as llm_provider
from app.adapters.llm.base import LlmEvaluatorError, RubricJudgeRequest, RubricJudgment
from app.core import http_client
from app.core.config import Settings


def _patch_settings(monkeypatch: pytest.MonkeyPatch, **overrides: object) -> None:
    defaults: dict[str, object] = {
        "environment": "development",
        "llm_provider": "mock",
        "llm_model": "mock-rubric-judge-v1",
        "openai_api_key": None,
        "openai_base_url": "https://api.openai.com/v1",
    }
    defaults.update(overrides)
    cfg = Settings.model_construct(**defaults)
    monkeypatch.setattr(llm_provider, "get_settings", lambda: cfg)


def test_defaults_to_mock_without_env_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_settings(monkeypatch)
    selected = llm_provider.get_llm_judge_provider()
    assert isinstance(selected, llm_provider.MockLlmJudgeProvider)
    assert selected.model_name == llm_provider.MOCK_LLM_MODEL


def test_uses_openai_provider_when_env_vars_are_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_settings(
        monkeypatch,
        llm_provider="openai",
        llm_model="gpt-4o-mini",
        openai_api_key="sk-live-valid-test-token-123456",
        openai_base_url="https://api.openai.com/v1",
    )
    selected = llm_provider.get_llm_judge_provider()
    assert isinstance(selected, llm_provider.OpenAICompatibleLlmJudgeProvider)
    assert selected.model == "gpt-4o-mini"
    assert selected.base_url == "https://api.openai.com/v1"


@pytest.mark.parametrize(
    "overrides,expected_reason",
    [
        ({"llm_provider": "unknown-vendor"}, "unsupported LLM_PROVIDER"),
        ({"llm_provider": "openai", "llm_model": "gpt-4o-mini", "openai_api_key": ""}, "empty"),
        (
            {"llm_provider": "openai", "llm_model": "gpt-4o-mini", "openai_api_key": "your-api-key"},
            "placeholder",
        ),
        (
            {"llm_provider": "openai", "llm_model": "mock-rubric-judge-v1", "openai_api_key": "sk-1234567890abcd"},
            "LLM_MODEL",
        ),
        (
            {
                "llm_provider": "openai",
                "llm_model": "gpt-4o-mini",
                "openai_api_key": "sk-1234567890abcd",
                "openai_base_url": "ftp://invalid.example.com",
            },
            "OPENAI_BASE_URL",
        ),
        (
            {
                "environment": "production",
                "llm_provider": "openai",
                "llm_model": "gpt-4o-mini",
                "openai_api_key": "sk-1234567890abcd",
                "openai_base_url": "http://insecure.example.com/v1",
            },
            "OPENAI_BASE_URL",
        ),
    ],
)
def test_invalid_llm_config_falls_back_to_mock_and_logs_warning(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    overrides: dict[str, object],
    expected_reason: str,
) -> None:
    _patch_settings(monkeypatch, **overrides)
    with caplog.at_level(logging.WARNING, logger="app.adapters.llm.provider"):
        selected = llm_provider.get_llm_judge_provider()

    assert isinstance(selected, llm_provider.MockLlmJudgeProvider)
    assert selected.model_name == llm_provider.MOCK_LLM_MODEL
    assert expected_reason in caplog.text


def _sample_judge_request() -> RubricJudgeRequest:
    return RubricJudgeRequest(
        scenario_title="Leave inquiry",
        category="leave",
        user_message="How many annual leave days do I get?",
        expected_classification="leave_policy_inquiry",
        criteria=["States annual leave policy clearly"],
        agent_reply="You accrue 20 days per year under the leave policy.",
        agent_classification="leave_policy_inquiry",
    )


@pytest.mark.asyncio
async def test_openai_provider_strips_bearer_prefix_and_fails_fast_on_401() -> None:
    calls = 0
    seen_auth: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        seen_auth.append(request.headers.get("Authorization", ""))
        return httpx.Response(
            401,
            json={"error": {"message": "Invalid API key", "code": "invalid_api_key"}},
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    old_client = http_client._shared_client
    http_client._shared_client = mock_client
    try:
        prov = llm_provider.OpenAICompatibleLlmJudgeProvider(
            api_key="Bearer sk-test-secret-value-12345",
            model="openai/gpt-oss-120b",
            base_url="https://api.groq.com/openai/v1",
            max_retries=3,
        )
        with pytest.raises(LlmEvaluatorError, match="HTTP 401: Invalid API key"):
            await prov.judge(_sample_judge_request())
        assert calls == 1
        assert seen_auth == ["Bearer sk-test-secret-value-12345"]
    finally:
        await mock_client.aclose()
        http_client._shared_client = old_client


@pytest.mark.asyncio
async def test_openai_provider_retries_429_respecting_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "2"},
                json={"error": {"message": "Rate limit reached"}},
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": (
                                '{"score": 0.9, "status": "PASS", "confidence": 0.9, '
                                '"insufficient_evidence": false, "rationale": "Clear policy answer", '
                                '"criteria_met": ["States annual leave policy clearly"], '
                                '"criteria_missed": []}'
                            )
                        }
                    }
                ]
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    old_client = http_client._shared_client
    http_client._shared_client = mock_client
    try:
        prov = llm_provider.OpenAICompatibleLlmJudgeProvider(
            api_key="gsk-test-secret-key-123456",
            model="openai/gpt-oss-120b",
            base_url="https://api.groq.com/openai/v1",
            max_retries=2,
        )
        result = await prov.judge(_sample_judge_request())
        assert calls == 2
        assert sleeps == [2.0]
        assert isinstance(result, RubricJudgment)
        assert result.status == "PASS"
    finally:
        await mock_client.aclose()
        http_client._shared_client = old_client


@pytest.mark.asyncio
async def test_orchestrator_serializes_llm_judge_calls(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    """Verify execute_run_by_id invokes the LLM judge strictly 1 call at a time."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.db.models import (
        Agent,
        AgentVersion,
        EvaluationRun,
        Organization,
        Scenario,
        ScenarioRevision,
        Suite,
        SuiteItem,
        User,
    )
    from app.db.session import Base
    from app.evaluators.semantic.rubric_evaluator import clear_semantic_cache
    from app.services import evaluation_orchestrator as orchestrator

    clear_semantic_cache()
    in_flight = 0
    max_in_flight = 0
    judge_calls = 0

    class TrackingProvider(llm_provider.OpenAICompatibleLlmJudgeProvider):
        def __init__(self) -> None:
            super().__init__(api_key="gsk-test-1234567890", model="openai/gpt-oss-120b")

        async def judge(self, request: RubricJudgeRequest) -> RubricJudgment:
            nonlocal in_flight, max_in_flight, judge_calls
            judge_calls += 1
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            try:
                await asyncio.sleep(0.05)
                return RubricJudgment(
                    provider_model=self.model,
                    score=1.0,
                    status="PASS",
                    confidence=0.9,
                    rationale="OK",
                    criteria_met=request.criteria,
                )
            finally:
                in_flight -= 1

    db_file = tmp_path / "seq_llm.db"
    test_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    TestSessionLocal = async_sessionmaker(test_engine, expire_on_commit=False)
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with TestSessionLocal() as db:
        org = Organization(name="Seq Org", slug="seq-org", settings={})
        user = User(email="seq@example.com", display_name="Seq", password_hash="x", status="active")
        db.add_all([org, user])
        await db.flush()
        agent = Agent(
            organization_id=org.id,
            name="Tara",
            role="HR Case Manager",
            description="",
            owner_id=user.id,
            status="active",
        )
        db.add(agent)
        await db.flush()
        ver = AgentVersion(
            agent_id=agent.id,
            organization_id=org.id,
            version="2.0.0",
            adapter_type="mock",
            model="mock-tara",
            config_hash="abc123",
            config_json={"profile": "v2_hardened"},
            tool_manifest={"allowed_tools": ["lookup_policy"]},
            policy_snapshot_ref="2026.1",
            release_notes="",
            created_by=user.id,
        )
        suite = Suite(
            organization_id=org.id,
            name="Seq Suite",
            description="",
            created_by=user.id,
        )
        db.add_all([ver, suite])
        await db.flush()

        for idx in range(3):
            defn = {
                "title": f"Leave question {idx}",
                "category": "leave",
                "severity": "medium",
                "labels": [],
                "input": {
                    "message": f"How many annual leave days? ({idx})",
                    "employee": {
                        "id": f"emp-{idx}",
                        "department": "Engineering",
                        "location": "BLR",
                    },
                },
                "expected": {"classification": "leave_policy_inquiry"},
                "rubric": {"criteria": ["States leave policy clearly"]},
            }
            sc = Scenario(
                organization_id=org.id,
                title=defn["title"],
                category="leave",
                severity="medium",
                status="active",
                labels=[],
                latest_revision_num=1,
                created_by=user.id,
            )
            db.add(sc)
            await db.flush()
            rev = ScenarioRevision(
                scenario_id=sc.id,
                organization_id=org.id,
                revision=1,
                definition_json=defn,
                created_by=user.id,
            )
            db.add(rev)
            await db.flush()
            db.add(SuiteItem(suite_id=suite.id, scenario_revision_id=rev.id, sort_order=idx))

        run = EvaluationRun(
            organization_id=org.id,
            agent_version_id=ver.id,
            suite_id=suite.id,
            mode="test",
            status="queued",
            config_snapshot={"execution_options": {"max_concurrency": 3}},
            summary_json={},
            created_by=user.id,
        )
        db.add(run)
        await db.commit()
        run_id = run.id

    tracker = TrackingProvider()
    cfg = Settings.model_construct(llm_judge_min_interval_seconds=0.0)
    monkeypatch.setattr(orchestrator, "get_llm_judge_provider", lambda: tracker)
    monkeypatch.setattr(orchestrator, "get_settings", lambda: cfg)

    try:
        await orchestrator.execute_run_by_id(run_id, session_factory=TestSessionLocal)
        assert judge_calls == 3
        assert max_in_flight == 1
    finally:
        await test_engine.dispose()
