"""Soft-delete payload helpers for Business Service repositories."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def soft_delete_update(*, now: datetime | None = None) -> dict[str, Any]:
    """Return the standard `$set` update for soft-deleting one document."""

    current = now or datetime.now(timezone.utc)
    return {"$set": {"is_active": False, "deleted_at": current, "updated_at": current}}
