"""Small helpers shared by Lambda entrypoints.

Keep this module limited to pure transport helpers that do not import the
container, settings, FastAPI app, or vertical dependencies. That keeps scheduled
jobs and workers cheap to import and easy to test.
"""

import hashlib


def bounded_int(value, *, default: int, minimum: int, maximum: int) -> int:
    """Parse and clamp an event-provided integer."""
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return min(max(parsed, minimum), maximum)


def hash_id(value) -> str:
    """Return a short non-reversible identifier for logs."""
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()[:12]
