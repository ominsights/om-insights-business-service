"""MongoDB repository for Legal matter timeline events.

Timeline storage is array-first for linked documents and source order ids. The
serializer may still expose singular convenience fields for API compatibility,
but persistence should not need parallel single-value copies.

Raw provider path/debug fields belong in the court snapshot `source_index`, not
on every durable timeline row. Timeline rows keep source refs and snapshot ids;
the source index keeps the raw path, keys, and bounded excerpts for audit.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter

from models.verticals.legal import (
    LegalObligationReviewStatus,
    LegalTimelineEventResponse,
)
from repositories.verticals.legal.common._helpers import (
    _append_unique_strings,
    _default_provenance,
    _review_state_from_provenance,
)

_SOURCE_INDEX_ONLY_FIELDS = {
    "source_raw_path",
    "source_raw_paths",
    "source_raw_keys",
    "source_value_excerpt",
}


class LegalTimelineRepository:
    """Persistence boundary for legal matter timeline events."""

    COLLECTION_NAME = "vertical_legal_matter_timeline"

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
                {"keys": [("event_id", 1)], "unique": True},
                {
                    "keys": [("business_id", 1), ("matter_id", 1), ("event_date", 1)],
                    "unique": False,
                },
            ],
        )
        self._indexes_ready = True

    def create_many(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str | None,
        events: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        self._ensure_indexes()
        if not events:
            return []

        now = datetime.now(timezone.utc)
        docs = []
        for event in events:
            event_id = str(uuid4())
            event_doc = dict(event)
            for field in _SOURCE_INDEX_ONLY_FIELDS:
                event_doc.pop(field, None)
            source_order_ids = _append_unique_strings(
                event_doc.get("source_order_ids") or [event_doc.get("source_order_id")]
            )
            linked_document_ids = _append_unique_strings(
                event_doc.get("linked_document_ids") or [event_doc.get("linked_document_id")]
            )
            event_doc["source_order_ids"] = source_order_ids
            event_doc["linked_document_ids"] = linked_document_ids
            event_doc.pop("source_order_id", None)
            event_doc.pop("linked_document_id", None)
            source_type = (
                "user_manual"
                if event_doc.get("created_by") or event_doc.get("source_type") in {"lawyer_note", "post_hearing_note"}
                else "provider_import"
                if snapshot_id
                else "user_manual"
            )
            provenance = event_doc.get("provenance") or _default_provenance(
                source_type=source_type,
                snapshot_id=snapshot_id,
                source_refs=([event_doc["source_ref"]] if event_doc.get("source_ref") else None),
            )
            event_doc["provenance"] = provenance
            event_doc.setdefault("review_state", _review_state_from_provenance(provenance))
            docs.append(
                {
                    "_id": event_id,
                    "event_id": event_id,
                    "business_id": business_id,
                    "matter_id": matter_id,
                    **event_doc,
                    "source_snapshot_id": snapshot_id,
                    "is_active": True,
                    "created_at": now,
                    "updated_at": now,
                }
            )
        self.collection.insert_many(docs)
        return [self._to_response_doc(doc) for doc in docs]

    def create_one(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str | None,
        event: dict[str, Any],
    ) -> dict[str, Any]:
        created = self.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=snapshot_id,
            events=[event],
        )
        return created[0]

    def list_by_matter(
        self,
        *,
        business_id: str,
        matter_id: str,
        include_dismissed: bool = False,
    ) -> list[dict[str, Any]]:
        self._ensure_indexes()
        query = {
            "business_id": business_id,
            "matter_id": matter_id,
            "is_active": True,
        }
        if not include_dismissed:
            query["review_status"] = {"$ne": LegalObligationReviewStatus.dismissed.value}
        cursor = self.collection.find(query).sort([("event_date", 1), ("created_at", 1)]).limit(500)
        return [self._to_response_doc(doc) for doc in cursor]

    def list_by_matters(
        self,
        *,
        business_id: str,
        matter_ids: list[str],
    ) -> list[dict[str, Any]]:
        """Return active timeline rows for a set of matters with one scoped query."""
        self._ensure_indexes()
        normalized_ids = [matter_id for matter_id in dict.fromkeys(matter_ids) if matter_id]
        if not normalized_ids:
            return []
        rows: list[dict[str, Any]] = []
        for index in range(0, len(normalized_ids), 500):
            id_batch = normalized_ids[index : index + 500]
            cursor = (
                self.collection.find(
                    {
                        "business_id": business_id,
                        "matter_id": {"$in": id_batch},
                        "is_active": True,
                    }
                )
                .sort([("matter_id", 1), ("event_date", -1), ("created_at", -1)])
                .batch_size(1000)
            )
            rows.extend(self._to_response_doc(doc) for doc in cursor)
        return rows

    def link_document_by_event_id(
        self,
        *,
        business_id: str,
        matter_id: str,
        event_id: str,
        document_id: str,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        current = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "event_id": event_id,
                "is_active": True,
            }
        )
        if not current:
            return None
        linked_document_ids = _append_unique_strings(
            current.get("linked_document_ids") or [current.get("linked_document_id")],
            document_id,
        )
        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "event_id": event_id,
                "is_active": True,
            },
            {
                "$set": {
                    "linked_document_ids": linked_document_ids,
                    "updated_at": datetime.now(timezone.utc),
                },
                "$unset": {"linked_document_id": ""},
            },
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def unlink_document_by_event_id(
        self,
        *,
        business_id: str,
        matter_id: str,
        event_id: str,
        document_id: str,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        current = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "event_id": event_id,
                "is_active": True,
            }
        )
        if not current:
            return None

        linked_document_ids = [
            existing_id
            for existing_id in _append_unique_strings(
                current.get("linked_document_ids") or [current.get("linked_document_id")]
            )
            if existing_id != document_id
        ]
        note_document_ids = [
            existing_id
            for existing_id in _append_unique_strings(current.get("note_document_ids"))
            if existing_id != document_id
        ]
        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "event_id": event_id,
                "is_active": True,
            },
            {
                "$set": {
                    "linked_document_ids": linked_document_ids,
                    "note_document_ids": note_document_ids,
                    "updated_at": datetime.now(timezone.utc),
                },
                "$unset": {"linked_document_id": ""},
            },
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def link_document_to_order(
        self,
        *,
        business_id: str,
        matter_id: str,
        document_id: str,
        order_id: str | None,
        order_date: str | None,
    ) -> dict[str, Any] | None:
        """Link a downloaded court order PDF to the closest timeline row."""
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        query: dict[str, Any] = {
            "business_id": business_id,
            "matter_id": matter_id,
            "is_active": True,
        }
        if order_id:
            by_order_id = self._link_document_to_timeline_match(
                {
                    **query,
                    "$or": [
                        {"source_order_id": order_id},
                        {"source_order_ids": order_id},
                    ],
                },
                document_id=document_id,
                order_id=order_id,
                now=now,
            )
            if by_order_id:
                return by_order_id

        if not order_date:
            return None
        by_date = self._link_document_to_timeline_match(
            {
                **query,
                "event_date": order_date,
            },
            document_id=document_id,
            order_id=order_id,
            now=now,
            sort=[("created_at", 1)],
        )
        if not by_date:
            return None
        return by_date

    def _link_document_to_timeline_match(
        self,
        query: dict[str, Any],
        *,
        document_id: str,
        order_id: str | None,
        now: datetime,
        sort: list[tuple[str, int]] | None = None,
    ) -> dict[str, Any] | None:
        current = self.collection.find_one(query, sort=sort)
        if not current:
            return None
        linked_document_ids = _append_unique_strings(
            current.get("linked_document_ids") or [current.get("linked_document_id")],
            document_id,
        )
        source_order_ids = _append_unique_strings(
            current.get("source_order_ids") or [current.get("source_order_id")],
            order_id,
        )
        updates: dict[str, Any] = {
            "linked_document_ids": linked_document_ids,
            "updated_at": now,
        }
        unset_fields = {"linked_document_id": ""}
        if order_id:
            updates["source_order_ids"] = source_order_ids
            unset_fields["source_order_id"] = ""
        result = self.collection.find_one_and_update(
            {"business_id": current["business_id"], "event_id": current["event_id"]},
            {"$set": updates, "$unset": unset_fields},
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def find_active_event(
        self,
        *,
        business_id: str,
        matter_id: str,
        event_id: str,
    ) -> dict[str, Any] | None:
        """Fetch an active timeline event for service-owned workflow decisions."""
        self._ensure_indexes()
        result = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "event_id": event_id,
                "is_active": True,
            }
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def find_active_event_by_source_ref(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_ref: str,
    ) -> dict[str, Any] | None:
        """Fetch an active event by service-owned source ref for replay-safe writes."""
        self._ensure_indexes()
        result = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "source_ref": source_ref,
                "is_active": True,
            }
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def update_event_note_fields(
        self,
        *,
        business_id: str,
        matter_id: str,
        event_id: str,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Apply service-built hearing-note fields to an active timeline event."""
        self._ensure_indexes()
        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "event_id": event_id,
                "is_active": True,
            },
            {"$set": updates},
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def update_event_fields(
        self,
        *,
        business_id: str,
        matter_id: str,
        event_id: str,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Update provider timeline fields without leaking collection access to services."""
        self._ensure_indexes()
        allowed = {
            "title",
            "description",
            "business_text",
            "court_officer",
            "next_purpose",
            "next_hearing_date",
            "source_ref",
            "source_order_id",
            "source_order_ids",
            "linked_document_id",
            "linked_document_ids",
            "importance",
            "context_reasons",
            "confidence",
            "trust_state",
        }
        clean_updates = {key: value for key, value in updates.items() if key in allowed and value not in (None, "")}
        unset_fields: dict[str, str] = {}
        if "source_order_id" in clean_updates:
            clean_updates["source_order_ids"] = _append_unique_strings(
                clean_updates.get("source_order_ids") or [clean_updates.pop("source_order_id")]
            )
            unset_fields["source_order_id"] = ""
        if "linked_document_id" in clean_updates:
            clean_updates["linked_document_ids"] = _append_unique_strings(
                clean_updates.get("linked_document_ids") or [clean_updates.pop("linked_document_id")]
            )
            unset_fields["linked_document_id"] = ""
        if not clean_updates:
            return None
        clean_updates["updated_at"] = datetime.now(timezone.utc)
        update_doc: dict[str, Any] = {"$set": clean_updates}
        if unset_fields:
            update_doc["$unset"] = unset_fields
        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "event_id": event_id,
                "is_active": True,
            },
            update_doc,
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def soft_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        result = self.collection.update_many(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            {"$set": {"is_active": False, "updated_at": now, "deleted_at": now}},
        )
        return result.modified_count

    def hard_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        """Hard-delete all timeline records for a matter."""
        result = self.collection.delete_many({"business_id": business_id, "matter_id": matter_id})
        return result.deleted_count

    def _to_response_doc(self, doc: dict[str, Any]) -> dict[str, Any]:
        response = dict(doc)
        response.pop("_id", None)
        response.setdefault(
            "provenance",
            _default_provenance(
                source_type=("provider_import" if response.get("source_snapshot_id") else "user_manual"),
                snapshot_id=response.get("source_snapshot_id"),
                source_refs=([response["source_ref"]] if response.get("source_ref") else None),
            ),
        )
        response.setdefault("review_state", _review_state_from_provenance(response.get("provenance")))
        response.setdefault(
            "source_order_ids",
            _append_unique_strings([response.get("source_order_id")]),
        )
        response.setdefault("source_order_id", (response.get("source_order_ids") or [None])[0])
        response.setdefault(
            "linked_document_ids",
            _append_unique_strings([response.get("linked_document_id")]),
        )
        response.setdefault("linked_document_id", (response.get("linked_document_ids") or [None])[0])
        response.setdefault("importance", "normal")
        response.setdefault("context_reasons", [])
        response.setdefault("hearing_note", None)
        response.setdefault("note_document_ids", [])
        response.setdefault("note_directions", [])
        response.setdefault("note_updated_at", None)
        response.setdefault("note_updated_by", None)
        return LegalTimelineEventResponse.model_validate(response).model_dump(mode="json")
