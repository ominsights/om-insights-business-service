"""Deletion-tombstone persistence helpers for legal matters.

Legal beta uses hard delete for matters, plus a short tombstone to prevent an
immediate accidental CNR re-import from recreating the same matter.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from models.verticals.legal import normalize_cnr_number


class LegalMatterTombstoneMixin:
    """Owns the companion tombstone collection for hard-deleted matters."""

    def _ensure_deletion_tombstone_indexes(self) -> None:
        tombstone_collection = self.mongodb.db["vertical_legal_deleted_matters"]
        for index in tombstone_collection.list_indexes():
            if list(index.get("key", {}).items()) == [("expires_at", 1)] and index.get("expireAfterSeconds") != 0:
                tombstone_collection.drop_index(index["name"])
        tombstone_collection.create_index([("expires_at", 1)], name="expires_at_1", expireAfterSeconds=0)
        tombstone_collection.create_index([("business_id", 1), ("cnr_number", 1)])

    def create_deletion_tombstone(self, business_id: str, matter: dict[str, Any]) -> None:
        """Store a lightweight tombstone for 60-day dedup safety."""
        self._ensure_indexes()
        tombstone_collection = self.mongodb.db["vertical_legal_deleted_matters"]
        now = datetime.now(timezone.utc)
        tombstone_collection.insert_one(
            {
                "business_id": business_id,
                "matter_id": matter.get("matter_id"),
                "cnr_number": matter.get("cnr_number"),
                "title": matter.get("title"),
                "deleted_at": now,
                "expires_at": now + timedelta(days=60),
            }
        )

    def find_deleted_by_cnr(self, business_id: str, cnr_number: str) -> dict[str, Any] | None:
        """Check if a CNR was recently deleted within the tombstone TTL."""
        normalized = normalize_cnr_number(cnr_number)
        if not normalized:
            return None
        tombstone_collection = self.mongodb.db["vertical_legal_deleted_matters"]
        return tombstone_collection.find_one(
            {
                "business_id": business_id,
                "cnr_number": {"$regex": f"^{re.escape(normalized)}$", "$options": "i"},
            }
        )
