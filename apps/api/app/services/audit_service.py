from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import correlation_id_var, redact_payload
from app.db.models import AuditEvent


async def record_audit_event(
    db: AsyncSession,
    *,
    organization_id: str,
    actor_id: str | None,
    action: str,
    target_type: str,
    target_id: str,
    metadata: dict[str, Any] | None = None,
) -> AuditEvent:
    """Append an immutable, redacted audit event to the organization's audit log."""
    event = AuditEvent(
        organization_id=organization_id,
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        metadata_redacted=redact_payload(metadata or {}),
        correlation_id=correlation_id_var.get("-"),
    )
    db.add(event)
    return event
