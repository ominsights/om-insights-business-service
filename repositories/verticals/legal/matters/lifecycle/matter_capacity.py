"""Plan-capacity persistence helpers for legal matters.

The service layer chooses which matters should be locked or restored. This
module only applies those service-selected persistence updates.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


class LegalMatterCapacityMixin:
    """Persistence primitives used by Billing Entitlements capacity enforcement."""

    def count_active_matters_by_statuses(self, business_id: str, statuses: list[str] | tuple[str, ...]) -> int:
        """Count active matters matching service-selected capacity statuses."""
        if not statuses:
            return 0
        return self.collection.count_documents(
            {
                "business_id": business_id,
                "is_active": True,
                "status": {"$in": list(statuses)},
            }
        )

    def find_active_matter_lock_candidates(
        self,
        business_id: str,
        *,
        statuses: list[str] | tuple[str, ...],
        keep_limit: int,
    ) -> list[dict[str, Any]]:
        """Return active matter candidates after the kept capacity window."""
        if not statuses:
            return []
        cursor = (
            self.collection.find(
                {
                    "business_id": business_id,
                    "is_active": True,
                    "status": {"$in": list(statuses)},
                },
                {"matter_id": 1, "status": 1},
            )
            .sort([("next_date_sort", 1), ("updated_at", -1)])
            .skip(max(keep_limit, 0))
        )
        return [dict(doc) for doc in cursor if doc.get("matter_id")]

    def mark_matters_plan_locked(self, business_id: str, candidates: list[dict[str, Any]]) -> int:
        """Apply plan-lock updates for matter candidates selected by the service layer."""
        ids_by_status: dict[str, list[str]] = {}
        for candidate in candidates:
            matter_id = candidate.get("matter_id")
            status = candidate.get("status")
            if isinstance(matter_id, str) and isinstance(status, str):
                ids_by_status.setdefault(status, []).append(matter_id)
        if not ids_by_status:
            return 0
        now = datetime.now(timezone.utc)
        modified_count = 0
        for matter_status, matter_ids in ids_by_status.items():
            result = self.collection.update_many(
                {
                    "business_id": business_id,
                    "matter_id": {"$in": matter_ids},
                    "status": matter_status,
                },
                {
                    "$set": {
                        "status": "inactive_over_limit",
                        "plan_locked_from_status": matter_status,
                        "plan_locked_at": now,
                        "updated_at": now,
                    }
                },
            )
            modified_count += int(result.modified_count or 0)
        return modified_count

    def find_plan_locked_matter_candidates(
        self,
        business_id: str,
        *,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Return matter candidates previously locked by a plan-capacity decision."""
        cursor = self.collection.find(
            {
                "business_id": business_id,
                "is_active": True,
                "status": "inactive_over_limit",
            },
            {"matter_id": 1, "plan_locked_from_status": 1},
        ).sort([("next_date_sort", 1), ("updated_at", -1)])
        if limit is not None:
            cursor = cursor.limit(max(limit, 0))
        return [dict(doc) for doc in cursor if doc.get("matter_id")]

    def restore_plan_locked_matters(self, business_id: str, candidates: list[dict[str, Any]]) -> int:
        """Restore plan-locked matters selected by the service layer."""
        ids_by_status: dict[str, list[str]] = {"stayed": [], "active": []}
        for candidate in candidates:
            matter_id = candidate.get("matter_id")
            if not isinstance(matter_id, str):
                continue
            if candidate.get("plan_locked_from_status") == "stayed":
                ids_by_status["stayed"].append(matter_id)
            else:
                ids_by_status["active"].append(matter_id)
        if not ids_by_status["stayed"] and not ids_by_status["active"]:
            return 0
        now = datetime.now(timezone.utc)
        modified_count = 0
        for restored_status, matter_ids in ids_by_status.items():
            if not matter_ids:
                continue
            result = self.collection.update_many(
                {
                    "business_id": business_id,
                    "matter_id": {"$in": matter_ids},
                    "status": "inactive_over_limit",
                },
                {
                    "$set": {"status": restored_status, "updated_at": now},
                    "$unset": {"plan_locked_from_status": "", "plan_locked_at": ""},
                },
            )
            modified_count += int(result.modified_count or 0)
        return modified_count
