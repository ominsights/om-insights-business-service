"""Business Mode entitlement decisions."""
# ruff: noqa: F401

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from time import monotonic
from typing import Any

from shared_layer.logging import StructuredLogger

from models.business_mode.enums import ActionKey, PlanCode, SubscriptionStatus
from models.business_mode.models import (
    AccessGrant,
    EntitlementDecision,
    EntitlementSnapshot,
    SubscriptionRecord,
    UsageLimit,
)
from repositories.business_mode.repositories import (
    AccessGrantRepository,
    SubscriptionRepository,
    UsageRepository,
)
from services.business_mode.config import ACTION_LIMIT_FIELD, PLAN_ORDER
from services.business_mode.plan_service import PlanService
from services.business_mode.usage_service import UsageService

_SNAPSHOT_EXECUTOR = ThreadPoolExecutor(
    max_workers=8, thread_name_prefix="business-mode-snapshot"
)
_SLOW_SNAPSHOT_THRESHOLD_MS = 1200

logger = StructuredLogger.get_logger("business-service.business-mode")


def _timed_snapshot_read(
    label: str, fn: Any, *args: Any, **kwargs: Any
) -> tuple[str, Any, float]:
    started = monotonic()
    result = fn(*args, **kwargs)
    return label, result, round((monotonic() - started) * 1000, 2)

# Internal workflow slices intentionally import private helpers from here.
__all__ = [name for name in globals() if not name.startswith("__")]
