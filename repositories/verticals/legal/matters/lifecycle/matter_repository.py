"""MongoDB repository for legal matters."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from pymongo.errors import OperationFailure
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter

from models.verticals.legal import normalize_cnr_number
from repositories.verticals.legal.matters.lifecycle.matter_capacity import (
    LegalMatterCapacityMixin,
)
from repositories.verticals.legal.matters.lifecycle.matter_documents import (
    LegalMatterDocumentLinkMixin,
)
from repositories.verticals.legal.matters.lifecycle.matter_serialization import (
    LegalMatterSerializationMixin,
)
from repositories.verticals.legal.matters.lifecycle.matter_tombstones import (
    LegalMatterTombstoneMixin,
)


class LegalMatterRepository(
    LegalMatterSerializationMixin,
    LegalMatterTombstoneMixin,
    LegalMatterDocumentLinkMixin,
    LegalMatterCapacityMixin,
):
    """Persistence boundary for lean Legal matter projections.

    Matter rows are the lawyer-visible current-state projection. Raw court
    evidence, source fingerprints, and generated summary history live in their
    own Legal collections so this document stays readable and bounded.
    """

    COLLECTION_NAME = "vertical_legal_matters"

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

        indexes = [
            {
                "keys": [
                    ("business_id", 1),
                    ("is_active", 1),
                    ("next_date_sort", 1),
                    ("updated_at", -1),
                ],
                "unique": False,
            },
            {
                "keys": [("business_id", 1), ("is_active", 1), ("status", 1)],
                "unique": False,
            },
            {"keys": [("matter_id", 1)], "unique": True},
            {
                "keys": [("business_id", 1), ("is_active", 1), ("last_synced_at", 1)],
                "unique": False,
            },
        ]
        self.mongodb.ensure_collection_exists(self.COLLECTION_NAME, indexes)
        self._ensure_unique_import_snapshot_index()
        self._ensure_unique_active_cnr_index()
        self._ensure_deletion_tombstone_indexes()
        self._indexes_ready = True

    def _ensure_unique_import_snapshot_index(self) -> None:
        """Make import confirmation replay-safe at the persistence boundary."""

        keys = [("business_id", 1), ("import_snapshot_id", 1)]
        self._ensure_unique_partial_index(
            keys,
            partial_filter={"import_snapshot_id": {"$type": "string"}},
        )

    def _ensure_unique_active_cnr_index(self) -> None:
        """Prevent two active matters in one business from representing one CNR."""

        keys = [("business_id", 1), ("cnr_number", 1), ("is_active", 1)]
        self._ensure_unique_partial_index(
            keys,
            partial_filter={
                "cnr_number": {"$type": "string"},
                "is_active": True,
            },
        )

    def _ensure_unique_partial_index(self, keys: list[tuple[str, int]], *, partial_filter: dict[str, Any]) -> None:
        for index in list(self.collection.list_indexes()):
            if list(index.get("key", {}).items()) != keys:
                continue
            if index.get("unique") and index.get("partialFilterExpression") == partial_filter:
                return
            self.collection.drop_index(index["name"])
        try:
            self.collection.create_index(
                keys,
                unique=True,
                partialFilterExpression=partial_filter,
            )
        except OperationFailure as exc:
            if "already exists with different options" not in str(exc):
                raise
            for index in list(self.collection.list_indexes()):
                if list(index.get("key", {}).items()) == keys:
                    self.collection.drop_index(index["name"])
            self.collection.create_index(
                keys,
                unique=True,
                partialFilterExpression=partial_filter,
            )

    def create(self, business_id: str, matter_data: dict[str, Any]) -> dict[str, Any]:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        matter_id = str(uuid4())
        serialized_payload = self._serialize_payload(matter_data)
        document_links = self._default_document_links(serialized_payload.pop("linked_document_ids", None))
        matter = {
            "_id": matter_id,
            "matter_id": matter_id,
            "business_id": business_id,
            **serialized_payload,
            "linked_document_links": document_links,
            "next_date_source": "manual",
            "last_verified_at": None,
            "pending_brief_update_source_count": 0,
            "last_intelligence_brief_refreshed_at": None,
            "brief_source_status": "clean",
            "brief_source_checked_at": None,
            "is_active": True,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
        matter["next_date_sort"] = self._next_date_sort_value(matter.get("next_date"))

        self.collection.insert_one(matter)
        return self._to_response_doc(matter)

    def create_from_import(
        self,
        business_id: str,
        matter_data: dict[str, Any],
        *,
        snapshot_id: str,
        provider: str,
    ) -> dict[str, Any]:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        matter_id = str(uuid4())
        serialized_payload = self._serialize_payload(matter_data)
        document_links = self._default_document_links(serialized_payload.pop("linked_document_ids", None))
        matter = {
            "_id": matter_id,
            "matter_id": matter_id,
            "business_id": business_id,
            **serialized_payload,
            "linked_document_links": document_links,
            "next_date_source": provider,
            "last_verified_at": None,
            "import_snapshot_id": snapshot_id,
            "import_provider": provider,
            "imported_at": now,
            "last_synced_at": now,
            "sync_status": "imported",
            "last_refresh_snapshot_id": snapshot_id,
            "last_diffed_court_snapshot_id": snapshot_id,
            "last_court_source_diff_at": now,
            "last_court_source_diff_count": 0,
            "last_material_court_source_diff_count": 0,
            "trust_state": "ai_extracted_needs_review",
            "pending_brief_update_source_count": 0,
            "last_intelligence_brief_refreshed_at": None,
            "brief_source_status": "clean",
            "brief_source_checked_at": None,
            "is_active": True,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
        matter["next_date_sort"] = self._next_date_sort_value(matter.get("next_date"))

        self.collection.insert_one(matter)
        return self._to_response_doc(matter)

    def list(
        self,
        business_id: str,
        *,
        status: str | None,
        query_text: str | None,
        page: int,
        page_size: int,
        next_date_from: str | None = None,
        next_date_to: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        self._ensure_indexes()

        query: dict[str, Any] = {"business_id": business_id}
        query["is_active"] = True
        if status:
            query["status"] = status
        if query_text:
            query["$or"] = self._search_clauses(query_text)
        if next_date_from and next_date_to:
            query["next_date_sort"] = (
                next_date_from if next_date_from == next_date_to else {"$gte": next_date_from, "$lte": next_date_to}
            )

        skip = max(page - 1, 0) * page_size
        total = self.collection.count_documents(query)
        cursor = (
            self.collection.find(query).sort([("next_date_sort", 1), ("updated_at", -1)]).skip(skip).limit(page_size)
        )
        matters = [self._to_response_doc(matter) for matter in cursor]
        return matters, total

    def list_for_dashboard(self, business_id: str) -> tuple[list[dict[str, Any]], int]:
        """Return all active matters for whole-practice dashboard aggregation."""
        self._ensure_indexes()

        query: dict[str, Any] = {"business_id": business_id, "is_active": True}
        total = self.collection.count_documents(query)
        cursor = self.collection.find(query).sort([("next_date_sort", 1), ("updated_at", -1)]).batch_size(500)
        matters = [self._to_response_doc(matter) for matter in cursor]
        return matters, total

    def find_by_id(self, business_id: str, matter_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()

        matter = self.collection.find_one({"business_id": business_id, "matter_id": matter_id, "is_active": True})
        if not matter:
            return None
        return self._to_response_doc(matter)

    def find_by_import_snapshot(self, business_id: str, snapshot_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()

        matter = self.collection.find_one(
            {
                "business_id": business_id,
                "import_snapshot_id": snapshot_id,
                "is_active": True,
            }
        )
        if not matter:
            return None
        return self._to_response_doc(matter)

    def find_active_by_cnr(self, business_id: str, cnr_number: str) -> dict[str, Any] | None:
        self._ensure_indexes()
        normalized_cnr = normalize_cnr_number(cnr_number)
        if not normalized_cnr:
            return None

        matter = self.collection.find_one(
            {
                "business_id": business_id,
                "cnr_number": {
                    "$regex": f"^{re.escape(normalized_cnr)}$",
                    "$options": "i",
                },
                "is_active": True,
            }
        )
        if not matter:
            return None
        return self._to_response_doc(matter)

    def find_active_project_by_cnr(self, business_id: str, cnr_number: str) -> dict[str, Any] | None:
        self._ensure_indexes()
        normalized_cnr = normalize_cnr_number(cnr_number)
        if not normalized_cnr:
            return None

        matter = self.collection.find_one(
            {
                "business_id": business_id,
                "cnr_number": {
                    "$regex": f"^{re.escape(normalized_cnr)}$",
                    "$options": "i",
                },
                "linked_project_id": {"$exists": True, "$nin": [None, ""]},
                "is_active": True,
            }
        )
        if not matter:
            return None
        return self._to_response_doc(matter)

    def find_project_by_cnr(self, business_id: str, cnr_number: str) -> dict[str, Any] | None:
        self._ensure_indexes()
        normalized_cnr = normalize_cnr_number(cnr_number)
        if not normalized_cnr:
            return None

        matter = self.collection.find_one(
            {
                "business_id": business_id,
                "cnr_number": {
                    "$regex": f"^{re.escape(normalized_cnr)}$",
                    "$options": "i",
                },
                "linked_project_id": {"$exists": True, "$nin": [None, ""]},
            },
            sort=[("is_active", -1), ("updated_at", -1)],
        )
        if not matter:
            return None
        return self._to_response_doc(matter)

    def update(
        self,
        business_id: str,
        matter_id: str,
        update_data: dict[str, Any],
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        updates = self._serialize_payload(update_data)
        unset_fields: dict[str, str] = {}
        requested_document_ids = updates.pop("linked_document_ids", None) if "linked_document_ids" in updates else None
        if "linked_document_links" in updates:
            updates["linked_document_links"] = self._normalize_legacy_document_links(
                updates.get("linked_document_links") or []
            )
            unset_fields["linked_document_ids"] = ""
        elif requested_document_ids is not None:
            current = self.collection.find_one({"business_id": business_id, "matter_id": matter_id, "is_active": True})
            updates["linked_document_links"] = self._preserve_document_roles(
                current or {},
                requested_document_ids or [],
            )
            unset_fields["linked_document_ids"] = ""
        now = datetime.now(timezone.utc)
        updates["updated_at"] = now
        if "next_date" in updates:
            updates["next_date_sort"] = self._next_date_sort_value(updates.get("next_date"))
        update_doc: dict[str, Any] = {"$set": updates}
        if unset_fields:
            update_doc["$unset"] = unset_fields
        result = self.collection.find_one_and_update(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            update_doc,
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def mark_brief_update_state(
        self,
        business_id: str,
        matter_id: str,
        *,
        pending_count: int,
        status: str,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        now = datetime.now(timezone.utc)
        result = self.collection.find_one_and_update(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            {
                "$set": {
                    "pending_brief_update_source_count": max(int(pending_count or 0), 0),
                    "brief_source_status": status,
                    "brief_source_checked_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(result) if result else None

    def mark_intelligence_brief_refreshed(
        self,
        business_id: str,
        matter_id: str,
        *,
        pending_count: int = 0,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        now = datetime.now(timezone.utc)
        result = self.collection.find_one_and_update(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            {
                "$set": {
                    "pending_brief_update_source_count": max(int(pending_count or 0), 0),
                    "brief_source_status": "brief_update_available" if pending_count else "clean",
                    "last_intelligence_brief_refreshed_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(result) if result else None

    def mark_checked(
        self,
        business_id: str,
        matter_id: str,
        *,
        sync_status: str,
        snapshot_id: str | None = None,
        provider_state: dict[str, Any] | None = None,
        successful: bool = True,
        diff_base_snapshot_id: str | None = None,
        source_diff_count: int | None = None,
        material_source_diff_count: int | None = None,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        updates: dict[str, Any] = {
            "sync_status": sync_status,
            "updated_at": now,
        }
        if successful:
            updates["last_synced_at"] = now
        else:
            updates["last_sync_failed_at"] = now
        if snapshot_id:
            updates["last_refresh_snapshot_id"] = snapshot_id
            if successful:
                updates["last_diffed_court_snapshot_id"] = snapshot_id
        if source_diff_count is not None:
            updates["last_court_source_diff_at"] = now
            updates["last_court_source_diff_count"] = max(int(source_diff_count or 0), 0)
        if material_source_diff_count is not None:
            updates["last_material_court_source_diff_count"] = max(int(material_source_diff_count or 0), 0)
        if diff_base_snapshot_id:
            updates["last_court_source_diff_base_snapshot_id"] = diff_base_snapshot_id
        if provider_state:
            allowed_provider_fields = {
                "status",
                "next_date",
                "next_date_source",
                "court_type",
                "court_name",
                "case_type",
                "case_type_full",
                "case_number",
                "filing_number",
                "registration_number",
                "last_hearing_date",
                "provider_data_modified_at",
                "registration_date",
                "decision_date",
                "first_hearing_date",
                "district",
                "state",
                "petitioners",
                "respondents",
                "representation_context",
                "judges",
                "advocates",
                "respondent_advocates",
            }
            for key in allowed_provider_fields:
                if key in provider_state:
                    updates[key] = provider_state[key]
            if "next_date" in updates:
                updates["next_date_sort"] = self._next_date_sort_value(updates.get("next_date"))

        result = self.collection.find_one_and_update(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            {"$set": updates},
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def update_next_date_from_hearing_note(
        self,
        business_id: str,
        matter_id: str,
        *,
        next_date: str,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        result = self.collection.find_one_and_update(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            {
                "$set": {
                    "next_date": next_date,
                    "next_date_sort": self._next_date_sort_value(next_date),
                    "next_date_source": "post_hearing_note",
                    "updated_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def hard_delete(self, business_id: str, matter_id: str) -> dict[str, Any] | None:
        """Hard-delete a matter and return its record for cascade cleanup."""
        self._ensure_indexes()
        matter = self.collection.find_one_and_delete({"business_id": business_id, "matter_id": matter_id})
        if not matter:
            return None
        matter.pop("_id", None)
        return matter
