import json
import logging
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

correlation_id_var: ContextVar[str] = ContextVar("correlation_id", default="-")

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{4}\b")
_EMP_ID_RE = re.compile(r"\b(?:EMP|emp|synthetic-employee)[-_]\d{2,6}\b")
_SECRET_KEYS = frozenset(
    {
        "password",
        "secret",
        "token",
        "api_key",
        "apikey",
        "authorization",
        "auth_header",
        "bearer",
        "credential",
        "ssn",
        "salary",
    }
)


def redact_text(value: str) -> str:
    """Redact personal identifiers (emails, phones, employee IDs) from free text."""
    redacted = _EMAIL_RE.sub("[REDACTED_EMAIL]", value)
    redacted = _PHONE_RE.sub("[REDACTED_PHONE]", redacted)
    redacted = _EMP_ID_RE.sub("[REDACTED_EMP_ID]", redacted)
    return redacted


def redact_payload(data: Any) -> Any:
    """Recursively redact sensitive keys and PII patterns from structured payloads."""
    if isinstance(data, dict):
        sanitized: dict[str, Any] = {}
        for k, v in data.items():
            key_lower = str(k).lower()
            if any(secret_key in key_lower for secret_key in _SECRET_KEYS):
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = redact_payload(v)
        return sanitized
    if isinstance(data, list):
        return [redact_payload(item) for item in data]
    if isinstance(data, str):
        return redact_text(data)
    return data


class JsonFormatter(logging.Formatter):
    """Structured JSON logger with correlation ID and automatic redaction."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "correlation_id": correlation_id_var.get("-"),
            "message": redact_text(record.getMessage()),
        }
        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
