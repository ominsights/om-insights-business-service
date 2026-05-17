"""Provider payload redaction helpers for Legal provider services.

Legal provider snapshots may keep redacted raw payloads for support and QA.
Every Legal provider uses this helper so new provider integrations do not
accidentally invent their own weaker secret filtering.
"""

from __future__ import annotations

from typing import Any

SECRET_KEY_PARTS = (
    "token",
    "authorization",
    "api_key",
    "apikey",
    "password",
    "secret",
    "credential",
)


def redact_secret_values(value: Any) -> Any:
    """Recursively redact secret-like keys while preserving safe structure."""
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            key_lower = str(key).lower()
            if any(secret in key_lower for secret in SECRET_KEY_PARTS):
                redacted[key] = "[REDACTED]"
            else:
                redacted[key] = redact_secret_values(item)
        return redacted
    if isinstance(value, list):
        return [redact_secret_values(item) for item in value]
    return value
