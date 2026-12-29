import asyncio

from app.core.http_client import close_http_client
from app.db.session import create_task_session_maker
from app.services.evaluation_orchestrator import execute_run_by_id
from app.workers.celery_app import celery_app


async def _run_evaluation_isolated(run_id: str) -> None:
    """Execute a run with a loop-local NullPool DB engine and clean resource teardown."""
    task_engine, task_session_maker = create_task_session_maker()
    try:
        await execute_run_by_id(run_id, session_factory=task_session_maker)
    finally:
        await close_http_client()
        await task_engine.dispose()


@celery_app.task(name="apas.execute_evaluation_run", bind=True, max_retries=2)
def execute_evaluation_run_task(self, run_id: str) -> dict[str, str]:
    """Durable Celery task wrapper for executing an evaluation run."""
    asyncio.run(_run_evaluation_isolated(run_id))
    return {"run_id": run_id, "status": "processed"}
