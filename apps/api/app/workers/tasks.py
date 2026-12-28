import asyncio

from app.services.evaluation_orchestrator import execute_run_by_id
from app.workers.celery_app import celery_app


@celery_app.task(name="apas.execute_evaluation_run", bind=True, max_retries=2)
def execute_evaluation_run_task(self, run_id: str) -> dict[str, str]:
    """Durable Celery task wrapper for executing an evaluation run."""
    asyncio.run(execute_run_by_id(run_id))
    return {"run_id": run_id, "status": "processed"}
