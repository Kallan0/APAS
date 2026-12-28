from typing import Any

_MISSING = object()


def get_by_path(data: Any, path: str) -> Any:
    """Safely resolve a dot-separated path (e.g., 'escalation.required') on nested dicts/lists."""
    current = data
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit():
            idx = int(part)
            if 0 <= idx < len(current):
                current = current[idx]
            else:
                return _MISSING
        else:
            return _MISSING
    return current


def is_missing(value: Any) -> bool:
    return value is _MISSING
