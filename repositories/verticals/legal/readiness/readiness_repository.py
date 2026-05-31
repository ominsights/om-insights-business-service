"""Persistence boundary for legal readiness packets.

Readiness packets are generated artifacts, not source evidence. The repository
keeps the latest active packet easy to fetch while aging older generated packets
out of Mongo so Legal state does not grow forever.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter

from models.verticals.legal import LegalReadinessPacketResponse


class LegalReadinessPacketRepository:
    """Stores deterministic and future CE-enhanced legal readiness packets."""

    COLLECTION_NAME = "vertical_legal_readiness_packets"
    RETENTION_DAYS = 30

    def __init__(self, mongodb: MongoDBAdapter):
        self.mongodb = mongodb
        self._indexes_ready = False

    @property
    def collection(self):
        return self.mongodb.db[self.COLLECTION_NAME]

    def _ensure_indexes(self) -> None:
        if self._indexes_ready:
            return
        if not getattr(self.mongodb, "auto_create_indexes", True):
            self._indexes_ready = True
            return
        self.mongodb.ensure_collection_exists(
            self.COLLECTION_NAME,
            [
                {"keys": [("packet_id", 1)], "unique": True},
                {
                    "keys": [
                        ("business_id", 1),
                        ("matter_id", 1),
                        ("generated_at", -1),
                    ],
                    "unique": False,
                },
                {
                    "keys": [("business_id", 1), ("matter_id", 1), ("status", 1)],
                    "unique": False,
                },
                {"keys": [("expires_at", 1)], "unique": False, "expireAfterSeconds": 0},
            ],
        )
        self._indexes_ready = True

    def create(self, packet: dict[str, Any]) -> dict[str, Any]:
        self._ensure_indexes()

        packet_doc = dict(packet)
        if packet_doc.get("source_map") == packet_doc.get("source_list"):
            packet_doc.pop("source_map", None)
        doc = {"_id": packet_doc["packet_id"], **packet_doc, "is_active": True, "expires_at": None}
        self.collection.insert_one(doc)
        self._expire_superseded_packets(
            business_id=doc["business_id"],
            matter_id=doc["matter_id"],
            keep_packet_id=doc["packet_id"],
            generated_at=doc.get("generated_at") or doc.get("created_at"),
        )
        return self._to_response_doc(doc)

    def find_latest(self, business_id: str, matter_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()

        doc = self.collection.find_one(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            sort=[("generated_at", -1)],
        )
        if not doc:
            return None
        return self._to_response_doc(doc)

    def find_by_id(self, business_id: str, matter_id: str, packet_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()

        doc = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "packet_id": packet_id,
                "is_active": True,
            }
        )
        if not doc:
            return None
        return self._to_response_doc(doc)

    def soft_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        result = self.collection.update_many(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            {"$set": {"is_active": False, "updated_at": now, "deleted_at": now}},
        )
        return result.modified_count

    def hard_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        """Hard-delete all readiness packets for a matter."""
        result = self.collection.delete_many({"business_id": business_id, "matter_id": matter_id})
        return result.deleted_count

    def update_feedback(
        self,
        business_id: str,
        matter_id: str,
        packet_id: str,
        *,
        missed_important: bool,
        feedback_text: str | None,
        feedback_by: str,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "packet_id": packet_id,
                "is_active": True,
            },
            {
                "$set": {
                    "missed_important_feedback": {
                        "prompt": "Did we miss anything important?",
                        "missed_important": missed_important,
                        "response": feedback_text,
                        "captured_at": now,
                        "captured_by": feedback_by,
                    },
                    "updated_at": now,
                }
            },
            return_document=True,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def _to_response_doc(self, doc: dict[str, Any]) -> dict[str, Any]:
        response = dict(doc)
        response.pop("_id", None)
        response.pop("is_active", None)
        response.pop("deleted_at", None)
        response.pop("expires_at", None)
        response.setdefault("source_map", response.get("source_list") or [])
        return LegalReadinessPacketResponse.model_validate(response).model_dump(mode="json")

    def _expire_superseded_packets(
        self,
        *,
        business_id: str,
        matter_id: str,
        keep_packet_id: str,
        generated_at: datetime | None,
    ) -> int:
        """Keep one active packet per matter and TTL superseded artifacts."""

        now = datetime.now(timezone.utc)
        cutoff = generated_at if isinstance(generated_at, datetime) else now
        older_result = self.collection.update_many(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "packet_id": {"$ne": keep_packet_id},
                "is_active": True,
                "$or": [
                    {"generated_at": {"$lte": cutoff}},
                    {"generated_at": {"$exists": False}},
                    {"generated_at": None},
                ],
            },
            {
                "$set": {
                    "is_active": False,
                    "updated_at": now,
                    "expires_at": now + timedelta(days=self.RETENTION_DAYS),
                }
            },
        )
        newer_active = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "packet_id": {"$ne": keep_packet_id},
                "is_active": True,
                "generated_at": {"$gt": cutoff},
            }
        )
        if newer_active:
            late_result = self.collection.update_many(
                {
                    "business_id": business_id,
                    "matter_id": matter_id,
                    "packet_id": keep_packet_id,
                    "is_active": True,
                },
                {
                    "$set": {
                        "is_active": False,
                        "updated_at": now,
                        "expires_at": now + timedelta(days=self.RETENTION_DAYS),
                    }
                },
            )
            return int(older_result.modified_count or 0) + int(late_result.modified_count or 0)
        return int(older_result.modified_count or 0)
