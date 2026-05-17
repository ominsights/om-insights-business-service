"""Per-plan burst rate limiting for Billing Entitlements."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from shared_layer.logging import StructuredLogger

from models.billing_entitlements.enums import ActionKey, PlanCode
from models.billing_entitlements.models import RateLimitDecision
from repositories.billing_entitlements import RateLimitRepository
from services.billing_entitlements.plan_service import PlanService
from services.billing_entitlements.ports import QueryRateLimitPort
from services.common.observability import log_fingerprint

logger = StructuredLogger.get_logger("business-service.billing")


class RateLimitService(QueryRateLimitPort):
    """Atomic one-minute limiter backed by a replaceable repository adapter."""

    WINDOW_SECONDS = 60

    def __init__(self, *, repo: RateLimitRepository, plan_service: PlanService):
        self._repo = repo
        self._plan_service = plan_service

    def check_and_increment(
        self,
        *,
        business_id: str,
        user_id: str | None,
        action_key: str | ActionKey,
        plan_code: str | PlanCode,
        idempotency_key: str | None = None,
        now: datetime | None = None,
    ) -> RateLimitDecision:
        current = now or datetime.now(timezone.utc)
        plan = self._plan_service.get_plan(plan_code)
        normalized_action = action_key.value if isinstance(action_key, ActionKey) else str(action_key)
        scope = "query" if normalized_action == ActionKey.QUERY.value else "general"
        limit_key = f"{scope}_per_minute"
        limit = int(plan.rate_limits.get(limit_key, 0))
        if limit <= 0:
            return RateLimitDecision(
                allowed=True,
                scope=scope,
                limit=limit,
                used=0,
                retry_after_seconds=0,
                current_plan=plan.plan_code,
            )

        window_start = current.replace(second=0, microsecond=0)
        expires_at = window_start + timedelta(seconds=self.WINDOW_SECONDS + 5)
        subject = user_id or "business"
        window_key = f"{business_id}:{subject}:{scope}:{window_start.strftime('%Y%m%d%H%M')}"
        used = self._repo.increment_window(
            window_key=window_key,
            business_id=business_id,
            user_id=user_id,
            scope=scope,
            window_start=window_start,
            expires_at=expires_at,
            idempotency_key=idempotency_key,
        )
        retry_after = max(self.WINDOW_SECONDS - current.second, 1)
        if used > limit:
            logger.warning(
                "Rate limit exceeded",
                component="RateLimitService",
                operation="check_and_increment",
                business_id=business_id,
                user_id=user_id,
                action_key=normalized_action,
                scope=scope,
                current_plan=plan.plan_code.value,
                limit=limit,
                used_count=used,
                retry_after_seconds=retry_after,
                idempotency_key_hash=log_fingerprint(idempotency_key),
            )
        return RateLimitDecision(
            allowed=used <= limit,
            scope=scope,
            limit=limit,
            used=used,
            retry_after_seconds=0 if used <= limit else retry_after,
            current_plan=plan.plan_code,
        )
