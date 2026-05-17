"""MongoDB repository for legal matters."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter

from models.verticals.legal import (
    LegalMatterDocumentLink,
    LegalMatterDocumentRole,
    LegalMatterResponse,
    normalize_cnr_number,
)

MISSING_NEXT_DATE_SORT = "9999-12-31"


class LegalMatterRepository:
    """Persistence boundary for legal matters."""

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
            {"keys": [("business_id", 1), ("import_snapshot_id", 1)], "unique": False},
            {
                "keys": [("business_id", 1), ("cnr_number", 1), ("is_active", 1)],
                "unique": False,
            },
            {
                "keys": [("business_id", 1), ("is_active", 1), ("last_synced_at", 1)],
                "unique": False,
            },
        ]
        self.mongodb.ensure_collection_exists(self.COLLECTION_NAME, indexes)
        self._ensure_deletion_tombstone_indexes()
        self._indexes_ready = True

    def _ensure_deletion_tombstone_indexes(self) -> None:
        tombstone_collection = self.mongodb.db["vertical_legal_deleted_matters"]
        for index in tombstone_collection.list_indexes():
            if list(index.get("key", {}).items()) == [("expires_at", 1)] and index.get("expireAfterSeconds") != 0:
                tombstone_collection.drop_index(index["name"])
        tombstone_collection.create_index([("expires_at", 1)], name="expires_at_1", expireAfterSeconds=0)
        tombstone_collection.create_index([("business_id", 1), ("cnr_number", 1)])

    def create(self, business_id: str, matter_data: dict[str, Any]) -> dict[str, Any]:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        matter_id = str(uuid4())
        serialized_payload = self._serialize_payload(matter_data)
        matter = {
            "_id": matter_id,
            "matter_id": matter_id,
            "business_id": business_id,
            **serialized_payload,
            "linked_document_links": self._default_document_links(serialized_payload.get("linked_document_ids")),
            "next_date_source": "manual",
            "last_verified_at": None,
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
        matter = {
            "_id": matter_id,
            "matter_id": matter_id,
            "business_id": business_id,
            **serialized_payload,
            "linked_document_links": self._default_document_links(serialized_payload.get("linked_document_ids")),
            "next_date_source": provider,
            "last_verified_at": None,
            "import_snapshot_id": snapshot_id,
            "import_provider": provider,
            "imported_at": now,
            "last_synced_at": now,
            "sync_status": "imported",
            "trust_state": "ai_extracted_needs_review",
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
        if status == "archived":
            query["is_active"] = False
            query["status"] = status
        else:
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
        if "linked_document_ids" in updates and "linked_document_links" not in updates:
            current = self.collection.find_one({"business_id": business_id, "matter_id": matter_id, "is_active": True})
            updates["linked_document_links"] = self._preserve_document_roles(
                current or {},
                updates.get("linked_document_ids") or [],
            )
        now = datetime.now(timezone.utc)
        updates["updated_at"] = now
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

    def link_documents(
        self,
        business_id: str,
        matter_id: str,
        linked_documents: list[LegalMatterDocumentLink],
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        document_links = self._normalize_document_links(linked_documents)
        document_ids = [link["document_id"] for link in document_links]
        result = self.collection.find_one_and_update(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            {
                "$set": {
                    "linked_document_ids": document_ids,
                    "linked_document_links": document_links,
                    "updated_at": datetime.now(timezone.utc),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def append_document_link(
        self,
        business_id: str,
        matter_id: str,
        link: LegalMatterDocumentLink,
    ) -> dict[str, Any] | None:
        """Add one matter document link idempotently while preserving existing roles."""
        self._ensure_indexes()

        current = self.collection.find_one({"business_id": business_id, "matter_id": matter_id, "is_active": True})
        if not current:
            return None

        links = self._document_links_for_response(current)
        if not any(item.get("document_id") == link.document_id for item in links):
            role = link.role.value if isinstance(link.role, LegalMatterDocumentRole) else str(link.role)
            links.append(
                {
                    "document_id": link.document_id,
                    "role": role or LegalMatterDocumentRole.other.value,
                }
            )
        return self.link_documents(
            business_id,
            matter_id,
            [LegalMatterDocumentLink(**item) for item in links],
        )

    def mark_checked(
        self,
        business_id: str,
        matter_id: str,
        *,
        sync_status: str,
        snapshot_id: str | None = None,
        provider_state: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        updates: dict[str, Any] = {
            "last_synced_at": now,
            "sync_status": sync_status,
            "updated_at": now,
        }
        if snapshot_id:
            updates["last_refresh_snapshot_id"] = snapshot_id
        if provider_state:
            allowed_provider_fields = {
                "status",
                "next_date",
                "next_date_source",
                "case_type_full",
                "registration_number",
                "court_stage",
                "current_purpose",
                "last_hearing_date",
                "last_business_text",
                "provider_data_modified_at",
                "registration_date",
                "decision_date",
                "first_hearing_date",
                "case_duration_days",
                "hearing_count",
                "order_count",
                "district",
                "state",
                "judges",
                "advocates",
                "respondent_advocates",
                "acts_sections",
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
        """Check if a CNR was recently deleted (within 60-day TTL)."""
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

    def _serialize_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        serialized: dict[str, Any] = {}
        for key, value in payload.items():
            if isinstance(value, date):
                serialized[key] = value.isoformat()
            elif isinstance(value, list):
                serialized[key] = list(value)
            else:
                serialized[key] = value
        return serialized

    def _search_clauses(self, query_text: str) -> list[dict[str, Any]]:
        escaped = re.escape(query_text.strip())
        regex = {"$regex": escaped, "$options": "i"}
        return [
            {"title": regex},
            {"client_name": regex},
            {"opponent_name": regex},
            {"case_number": regex},
            {"cnr_number": regex},
            {"filing_number": regex},
            {"registration_number": regex},
            {"case_type": regex},
            {"court_name": regex},
            {"petitioners": regex},
            {"respondents": regex},
            {"advocates": regex},
            {"respondent_advocates": regex},
        ]

    def _next_date_sort_value(self, next_date: str | None) -> str:
        return next_date or MISSING_NEXT_DATE_SORT

    def _to_response_doc(self, matter: dict[str, Any]) -> dict[str, Any]:
        response = dict(matter)
        response.pop("_id", None)
        response.pop("next_date_sort", None)
        response.pop("deleted_at", None)
        response.setdefault("provider", response.get("import_provider"))
        response["linked_document_links"] = self._document_links_for_response(response)
        response["linked_document_ids"] = [link["document_id"] for link in response["linked_document_links"]]
        return LegalMatterResponse.model_validate(response).model_dump(mode="json")

    def _default_document_links(self, document_ids: list[str] | None) -> list[dict[str, str]]:
        return [
            {"document_id": document_id, "role": LegalMatterDocumentRole.other.value}
            for document_id in list(dict.fromkeys(document_ids or []))
        ]

    def _normalize_document_links(
        self,
        linked_documents: list[LegalMatterDocumentLink],
    ) -> list[dict[str, str]]:
        seen: set[str] = set()
        links: list[dict[str, str]] = []
        for link in linked_documents:
            document_id = link.document_id.strip()
            if not document_id or document_id in seen:
                continue
            seen.add(document_id)
            role = link.role.value if isinstance(link.role, LegalMatterDocumentRole) else str(link.role)
            links.append(
                {
                    "document_id": document_id,
                    "role": role or LegalMatterDocumentRole.other.value,
                }
            )
        return links

    def _preserve_document_roles(
        self,
        current: dict[str, Any],
        document_ids: list[str],
    ) -> list[dict[str, str]]:
        current_roles = {
            link.get("document_id"): link.get("role") or LegalMatterDocumentRole.other.value
            for link in current.get("linked_document_links") or []
            if link.get("document_id")
        }
        return [
            {
                "document_id": document_id,
                "role": current_roles.get(document_id, LegalMatterDocumentRole.other.value),
            }
            for document_id in list(dict.fromkeys(document_ids or []))
        ]

    def _document_links_for_response(self, matter: dict[str, Any]) -> list[dict[str, str]]:
        links = matter.get("linked_document_links") or []
        if links:
            return self._normalize_legacy_document_links(links)
        return self._default_document_links(matter.get("linked_document_ids") or [])

    def _normalize_legacy_document_links(self, links: list[dict[str, Any]]) -> list[dict[str, str]]:
        seen: set[str] = set()
        normalized: list[dict[str, str]] = []
        allowed_roles = {role.value for role in LegalMatterDocumentRole}
        for link in links:
            document_id = str(link.get("document_id") or "").strip()
            if not document_id or document_id in seen:
                continue
            seen.add(document_id)
            role = str(link.get("role") or LegalMatterDocumentRole.other.value)
            normalized.append(
                {
                    "document_id": document_id,
                    "role": (role if role in allowed_roles else LegalMatterDocumentRole.other.value),
                }
            )
        return normalized
