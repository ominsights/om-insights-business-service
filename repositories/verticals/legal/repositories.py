"""MongoDB repository for legal matters."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter

from models.verticals.legal import (
    CreateLegalMatterRequest,
    LegalActionLedgerItemResponse,
    LegalChangeSignalResponse,
    LegalConfidenceLabel,
    LegalMatterDocumentLink,
    LegalMatterDocumentRole,
    LegalMatterResponse,
    LegalObligationLifecycleStatus,
    LegalObligationRelevance,
    LegalObligationReviewStatus,
    LegalProofStatus,
    LegalTimelineEventResponse,
    ReviewState,
    UpdateLegalMatterRequest,
    normalize_cnr_number,
)
from services.verticals.legal.policies.change_signal_policy import (
    BASELINE_PROVIDER_OBSERVATION_SIGNAL_KINDS,
    is_non_material_change_signal,
)

MISSING_NEXT_DATE_SORT = "9999-12-31"


def _truncate_at_word_boundary(value: Any, max_length: int) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    if len(text) <= max_length:
        return text
    if max_length <= 3:
        return text[:max_length]
    candidate = text[: max_length - 3].rstrip()
    boundary = candidate.rfind(" ")
    if boundary > 0:
        candidate = candidate[:boundary].rstrip()
    return f"{candidate}..." if candidate else text[:max_length]


def _default_provenance(
    *,
    source_type: str,
    snapshot_id: str | None = None,
    source_document_ids: list[str] | None = None,
    source_refs: list[str] | None = None,
    confidence: str | None = None,
    extraction_run_id: str | None = None,
    tool_slug: str | None = None,
) -> dict[str, Any]:
    return {
        "source_type": source_type,
        "confidence": confidence,
        "source_snapshot_id": snapshot_id,
        "source_document_ids": source_document_ids or None,
        "source_refs": source_refs or None,
        "extraction_run_id": extraction_run_id,
        "tool_slug": tool_slug,
        "source_model": None,
        "prompt_version": None,
        "extracted_at": None,
        "metadata": {},
    }


def _review_state_from_provenance(provenance: dict[str, Any] | None) -> str:
    source_type = (provenance or {}).get("source_type")
    if source_type in {"ai_extracted", "ai_enhanced"}:
        return ReviewState.AI_SUGGESTED.value
    return ReviewState.CONFIRMED.value


def _append_unique_strings(
    existing: list[str] | None, *values: str | None
) -> list[str]:
    seen: set[str] = set()
    items: list[str] = []
    for value in [*(existing or []), *values]:
        item = value.strip() if isinstance(value, str) else ""
        if item and item not in seen:
            seen.add(item)
            items.append(item)
    return items


def _normalized_action_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _post_hearing_direction_dedupe_key(
    action: dict[str, Any],
) -> tuple[str, str] | None:
    metadata = (
        action.get("review_metadata")
        if isinstance(action.get("review_metadata"), dict)
        else {}
    )
    if action.get("action_type") != "post_hearing_direction":
        return None
    if metadata.get("created_from") != "post_hearing_quick_capture":
        return None
    source_event_id = str(action.get("source_event_id") or "").strip()
    description = _normalized_action_text(action.get("description"))
    if not source_event_id or not description:
        return None
    return (source_event_id, description)


def _obligation_preference_score(action: dict[str, Any]) -> tuple[int, int, str]:
    review_rank = {
        LegalObligationReviewStatus.edited.value: 4,
        LegalObligationReviewStatus.verified.value: 3,
        LegalObligationReviewStatus.cannot_determine.value: 2,
        LegalObligationReviewStatus.unreviewed.value: 1,
    }
    updated_at = action.get("updated_at") or action.get("created_at") or ""
    return (
        review_rank.get(str(action.get("review_status") or ""), 0),
        1 if action.get("proof_document_ids") else 0,
        str(updated_at),
    )


def _dedupe_legacy_post_hearing_directions(
    actions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Hide exact duplicate quick-capture directions left by older note-save behavior."""
    deduped: list[dict[str, Any]] = []
    indexes_by_key: dict[tuple[str, str], int] = {}
    for action in actions:
        key = _post_hearing_direction_dedupe_key(action)
        if key is None:
            deduped.append(action)
            continue
        existing_index = indexes_by_key.get(key)
        if existing_index is None:
            indexes_by_key[key] = len(deduped)
            deduped.append(action)
            continue
        if _obligation_preference_score(action) > _obligation_preference_score(
            deduped[existing_index]
        ):
            deduped[existing_index] = action
    return deduped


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
            if (
                list(index.get("key", {}).items()) == [("expires_at", 1)]
                and index.get("expireAfterSeconds") != 0
            ):
                tombstone_collection.drop_index(index["name"])
        tombstone_collection.create_index(
            [("expires_at", 1)], name="expires_at_1", expireAfterSeconds=0
        )
        tombstone_collection.create_index([("business_id", 1), ("cnr_number", 1)])

    def create(
        self, business_id: str, payload: CreateLegalMatterRequest
    ) -> dict[str, Any]:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        matter_id = str(uuid4())
        serialized_payload = self._serialize_payload(payload.model_dump(mode="json"))
        matter = {
            "_id": matter_id,
            "matter_id": matter_id,
            "business_id": business_id,
            **serialized_payload,
            "linked_document_links": self._default_document_links(
                payload.linked_document_ids
            ),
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
        payload: CreateLegalMatterRequest,
        *,
        snapshot_id: str,
        provider: str,
    ) -> dict[str, Any]:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        matter_id = str(uuid4())
        serialized_payload = self._serialize_payload(payload.model_dump(mode="json"))
        matter = {
            "_id": matter_id,
            "matter_id": matter_id,
            "business_id": business_id,
            **serialized_payload,
            "linked_document_links": self._default_document_links(
                payload.linked_document_ids
            ),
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
                next_date_from
                if next_date_from == next_date_to
                else {"$gte": next_date_from, "$lte": next_date_to}
            )

        skip = max(page - 1, 0) * page_size
        total = self.collection.count_documents(query)
        cursor = (
            self.collection.find(query)
            .sort([("next_date_sort", 1), ("updated_at", -1)])
            .skip(skip)
            .limit(page_size)
        )
        matters = [self._to_response_doc(matter) for matter in cursor]
        return matters, total

    def list_for_dashboard(self, business_id: str) -> tuple[list[dict[str, Any]], int]:
        """Return all active matters for whole-practice dashboard aggregation."""
        self._ensure_indexes()

        query: dict[str, Any] = {"business_id": business_id, "is_active": True}
        total = self.collection.count_documents(query)
        cursor = (
            self.collection.find(query)
            .sort([("next_date_sort", 1), ("updated_at", -1)])
            .batch_size(500)
        )
        matters = [self._to_response_doc(matter) for matter in cursor]
        return matters, total

    def find_by_id(self, business_id: str, matter_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()

        matter = self.collection.find_one(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True}
        )
        if not matter:
            return None
        return self._to_response_doc(matter)

    def find_by_import_snapshot(
        self, business_id: str, snapshot_id: str
    ) -> dict[str, Any] | None:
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

    def find_active_by_cnr(
        self, business_id: str, cnr_number: str
    ) -> dict[str, Any] | None:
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

    def find_active_project_by_cnr(
        self, business_id: str, cnr_number: str
    ) -> dict[str, Any] | None:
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

    def find_project_by_cnr(
        self, business_id: str, cnr_number: str
    ) -> dict[str, Any] | None:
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
        payload: UpdateLegalMatterRequest,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        updates = self._serialize_payload(
            payload.model_dump(exclude_unset=True, mode="json")
        )
        if "linked_document_ids" in updates and "linked_document_links" not in updates:
            current = self.collection.find_one(
                {"business_id": business_id, "matter_id": matter_id, "is_active": True}
            )
            updates["linked_document_links"] = self._preserve_document_roles(
                current or {},
                updates.get("linked_document_ids") or [],
            )
        now = datetime.now(timezone.utc)
        updates["updated_at"] = now
        if "next_date" in updates:
            updates["next_date_sort"] = self._next_date_sort_value(
                updates.get("next_date")
            )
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

        current = self.collection.find_one(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True}
        )
        if not current:
            return None

        links = self._document_links_for_response(current)
        if not any(item.get("document_id") == link.document_id for item in links):
            role = (
                link.role.value
                if isinstance(link.role, LegalMatterDocumentRole)
                else str(link.role)
            )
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
                updates["next_date_sort"] = self._next_date_sort_value(
                    updates.get("next_date")
                )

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
        matter = self.collection.find_one_and_delete(
            {"business_id": business_id, "matter_id": matter_id}
        )
        if not matter:
            return None
        matter.pop("_id", None)
        return matter

    def create_deletion_tombstone(
        self, business_id: str, matter: dict[str, Any]
    ) -> None:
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

    def find_deleted_by_cnr(
        self, business_id: str, cnr_number: str
    ) -> dict[str, Any] | None:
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
        response["linked_document_ids"] = [
            link["document_id"] for link in response["linked_document_links"]
        ]
        return LegalMatterResponse.model_validate(response).model_dump(mode="json")

    def _default_document_links(
        self, document_ids: list[str] | None
    ) -> list[dict[str, str]]:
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
            role = (
                link.role.value
                if isinstance(link.role, LegalMatterDocumentRole)
                else str(link.role)
            )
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
            link.get("document_id"): link.get("role")
            or LegalMatterDocumentRole.other.value
            for link in current.get("linked_document_links") or []
            if link.get("document_id")
        }
        return [
            {
                "document_id": document_id,
                "role": current_roles.get(
                    document_id, LegalMatterDocumentRole.other.value
                ),
            }
            for document_id in list(dict.fromkeys(document_ids or []))
        ]

    def _document_links_for_response(
        self, matter: dict[str, Any]
    ) -> list[dict[str, str]]:
        links = matter.get("linked_document_links") or []
        if links:
            return self._normalize_legacy_document_links(links)
        return self._default_document_links(matter.get("linked_document_ids") or [])

    def _normalize_legacy_document_links(
        self, links: list[dict[str, Any]]
    ) -> list[dict[str, str]]:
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
                    "role": (
                        role
                        if role in allowed_roles
                        else LegalMatterDocumentRole.other.value
                    ),
                }
            )
        return normalized


class LegalCourtImportRepository:
    """Persistence boundary for raw provider import snapshots."""

    COLLECTION_NAME = "vertical_legal_court_imports"
    RETENTION_DAYS = 90

    def __init__(self, mongodb: MongoDBAdapter):
        self.mongodb = mongodb
        self._indexes_ready = False
        self._ensure_indexes()

    @property
    def collection(self):
        return self.mongodb.db[self.COLLECTION_NAME]

    def _ensure_indexes(self) -> None:
        if self._indexes_ready:
            return
        self.mongodb.ensure_collection_exists(
            self.COLLECTION_NAME,
            [
                {"keys": [("snapshot_id", 1)], "unique": True},
                {"keys": [("business_id", 1), ("created_at", -1)], "unique": False},
                {"keys": [("business_id", 1), ("matter_id", 1)], "unique": False},
            ],
        )
        self._ensure_retention_metadata_index()
        self._indexes_ready = True

    def _ensure_retention_metadata_index(self) -> None:
        for index in self.collection.list_indexes():
            if (
                list(index.get("key", {}).items()) == [("expires_at", 1)]
                and index.get("expireAfterSeconds") != 0
            ):
                self.collection.drop_index(index["name"])
        self.collection.create_index(
            [("expires_at", 1)], name="expires_at_1", expireAfterSeconds=0
        )

    def create_snapshot(
        self,
        *,
        business_id: str,
        provider: str,
        request_kind: str,
        provider_request_id: str | None,
        request_hash: str | None,
        raw_payload: dict[str, Any] | list[Any] | None,
        normalized_payload: dict[str, Any],
        warnings: list[dict[str, Any]],
        status: str = "previewed",
    ) -> dict[str, Any]:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        snapshot_id = str(uuid4())
        doc = {
            "_id": snapshot_id,
            "snapshot_id": snapshot_id,
            "business_id": business_id,
            "matter_id": None,
            "provider": provider,
            "provider_request_id": provider_request_id,
            "request_kind": request_kind,
            "request_hash": request_hash,
            "raw_payload": raw_payload,
            "normalized_payload": normalized_payload,
            "warnings": warnings,
            "status": status,
            "redacted": True,
            "stored": True,
            "is_active": True,
            "created_at": now,
            "updated_at": now,
            "expires_at": now + timedelta(days=self.RETENTION_DAYS),
        }
        self.collection.insert_one(doc)
        return self._to_public_doc(doc)

    def find_by_id(
        self,
        business_id: str,
        snapshot_id: str,
        *,
        include_expired: bool = False,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        query: dict[str, Any] = {
            "business_id": business_id,
            "snapshot_id": snapshot_id,
            "is_active": True,
        }
        if not include_expired:
            query["expires_at"] = {"$gt": datetime.now(timezone.utc)}

        doc = self.collection.find_one(query)
        if not doc:
            return None
        if (
            include_expired
            and self._is_expired(doc)
            and doc.get("raw_payload") is not None
        ):
            self.collection.update_one(
                {
                    "business_id": business_id,
                    "snapshot_id": snapshot_id,
                    "is_active": True,
                },
                {
                    "$set": {
                        "raw_payload": None,
                        "updated_at": datetime.now(timezone.utc),
                    }
                },
            )
            doc["raw_payload"] = None
        return self._to_public_doc(doc)

    def mark_confirmed(
        self, business_id: str, snapshot_id: str, matter_id: str
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "snapshot_id": snapshot_id,
                "is_active": True,
                "expires_at": {"$gt": datetime.now(timezone.utc)},
            },
            {
                "$set": {
                    "matter_id": matter_id,
                    "status": "confirmed",
                    "updated_at": datetime.now(timezone.utc),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_public_doc(result)

    def soft_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        result = self.collection.update_many(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            {
                "$set": {
                    "is_active": False,
                    "status": "deleted",
                    "updated_at": now,
                    "deleted_at": now,
                }
            },
        )
        return result.modified_count

    def hard_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        """Hard-delete all import snapshots for a matter."""
        result = self.collection.delete_many(
            {"business_id": business_id, "matter_id": matter_id}
        )
        return result.deleted_count

    def _to_public_doc(self, doc: dict[str, Any]) -> dict[str, Any]:
        response = dict(doc)
        response.pop("_id", None)
        return response

    def _is_expired(self, doc: dict[str, Any]) -> bool:
        expires_at = doc.get("expires_at")
        if not isinstance(expires_at, datetime):
            return False
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return expires_at <= datetime.now(timezone.utc)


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
            source_type = (
                "user_manual"
                if event_doc.get("created_by")
                or event_doc.get("source_type") in {"lawyer_note", "post_hearing_note"}
                else "provider_import" if snapshot_id else "user_manual"
            )
            provenance = event_doc.get("provenance") or _default_provenance(
                source_type=source_type,
                snapshot_id=snapshot_id,
                source_refs=(
                    [event_doc["source_ref"]] if event_doc.get("source_ref") else None
                ),
            )
            event_doc["provenance"] = provenance
            event_doc.setdefault(
                "review_state", _review_state_from_provenance(provenance)
            )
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
            query["review_status"] = {
                "$ne": LegalObligationReviewStatus.dismissed.value
            }
        cursor = (
            self.collection.find(query)
            .sort([("event_date", 1), ("created_at", 1)])
            .limit(500)
        )
        return [self._to_response_doc(doc) for doc in cursor]

    def list_by_matters(
        self,
        *,
        business_id: str,
        matter_ids: list[str],
    ) -> list[dict[str, Any]]:
        """Return active timeline rows for a set of matters with one scoped query."""
        self._ensure_indexes()
        normalized_ids = [
            matter_id for matter_id in dict.fromkeys(matter_ids) if matter_id
        ]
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
                    "linked_document_id": current.get("linked_document_id")
                    or document_id,
                    "linked_document_ids": linked_document_ids,
                    "updated_at": datetime.now(timezone.utc),
                }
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
                current.get("linked_document_ids")
                or [current.get("linked_document_id")]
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
                    "linked_document_id": (
                        linked_document_ids[0] if linked_document_ids else None
                    ),
                    "linked_document_ids": linked_document_ids,
                    "note_document_ids": note_document_ids,
                    "updated_at": datetime.now(timezone.utc),
                }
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
            "linked_document_id": current.get("linked_document_id") or document_id,
            "linked_document_ids": linked_document_ids,
            "updated_at": now,
        }
        if order_id:
            updates["source_order_id"] = current.get("source_order_id") or order_id
            updates["source_order_ids"] = source_order_ids
        result = self.collection.find_one_and_update(
            {"business_id": current["business_id"], "event_id": current["event_id"]},
            {"$set": updates},
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def annotate_event_note(
        self,
        *,
        business_id: str,
        matter_id: str,
        event_id: str,
        note: str,
        directions: list[str],
        document_ids: list[str],
        updated_by: str,
    ) -> dict[str, Any] | None:
        """Attach a lawyer note and evidence links to an existing timeline event."""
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
        prior_note_document_ids = set(
            _append_unique_strings(current.get("note_document_ids"))
        )
        retained_non_note_links = [
            existing_id
            for existing_id in _append_unique_strings(
                current.get("linked_document_ids")
                or [current.get("linked_document_id")]
            )
            if existing_id not in prior_note_document_ids
        ]
        note_document_ids = _append_unique_strings(document_ids)
        linked_document_ids = _append_unique_strings(
            retained_non_note_links, *note_document_ids
        )
        primary_linked_document_id = (
            linked_document_ids[0] if linked_document_ids else None
        )
        now = datetime.now(timezone.utc)
        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "event_id": event_id,
                "is_active": True,
            },
            {
                "$set": {
                    "hearing_note": note,
                    "note_directions": directions,
                    "note_document_ids": note_document_ids,
                    "linked_document_id": primary_linked_document_id,
                    "linked_document_ids": linked_document_ids,
                    "note_updated_at": now,
                    "note_updated_by": updated_by,
                    "review_status": "verified",
                    "review_state": ReviewState.CONFIRMED.value,
                    "trust_state": "user_verified",
                    "updated_at": now,
                }
            },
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
        clean_updates = {
            key: value
            for key, value in updates.items()
            if key in allowed and value not in (None, "")
        }
        if not clean_updates:
            return None
        clean_updates["updated_at"] = datetime.now(timezone.utc)
        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "event_id": event_id,
                "is_active": True,
            },
            {"$set": clean_updates},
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
        result = self.collection.delete_many(
            {"business_id": business_id, "matter_id": matter_id}
        )
        return result.deleted_count

    def _to_response_doc(self, doc: dict[str, Any]) -> dict[str, Any]:
        response = dict(doc)
        response.pop("_id", None)
        response.setdefault(
            "provenance",
            _default_provenance(
                source_type=(
                    "provider_import"
                    if response.get("source_snapshot_id")
                    else "user_manual"
                ),
                snapshot_id=response.get("source_snapshot_id"),
                source_refs=(
                    [response["source_ref"]] if response.get("source_ref") else None
                ),
            ),
        )
        response.setdefault(
            "review_state", _review_state_from_provenance(response.get("provenance"))
        )
        response.setdefault(
            "source_order_ids",
            _append_unique_strings([response.get("source_order_id")]),
        )
        response.setdefault(
            "linked_document_ids",
            _append_unique_strings([response.get("linked_document_id")]),
        )
        response.setdefault("importance", "normal")
        response.setdefault("context_reasons", [])
        response.setdefault("hearing_note", None)
        response.setdefault("note_document_ids", [])
        response.setdefault("note_directions", [])
        response.setdefault("note_updated_at", None)
        response.setdefault("note_updated_by", None)
        return LegalTimelineEventResponse.model_validate(response).model_dump(
            mode="json"
        )


class LegalActionLedgerRepository:
    """Persistence boundary for legal matter obligations and action ledger items."""

    COLLECTION_NAME = "vertical_legal_action_ledger"

    def __init__(self, mongodb: MongoDBAdapter):
        self.mongodb = mongodb
        self._indexes_ready = False

    @property
    def collection(self):
        return self.mongodb.db[self.COLLECTION_NAME]

    def _ensure_indexes(self) -> None:
        if self._indexes_ready:
            return
        self.mongodb.ensure_collection_exists(
            self.COLLECTION_NAME,
            [
                {"keys": [("action_id", 1)], "unique": True},
                {
                    "keys": [("business_id", 1), ("matter_id", 1), ("status", 1)],
                    "unique": False,
                },
                {
                    "keys": [
                        ("business_id", 1),
                        ("matter_id", 1),
                        ("review_status", 1),
                    ],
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
        actions: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        self._ensure_indexes()
        if not actions:
            return []

        now = datetime.now(timezone.utc)
        docs = []
        for action in actions:
            action_id = str(uuid4())
            action_doc = dict(action)
            existing_provenance = action_doc.get("provenance")
            source_document_ids = [
                document_id
                for document_id in [action_doc.get("source_document_id")]
                if document_id
            ]
            source_refs = [
                source_ref
                for source_ref in [action_doc.get("source_ref")]
                if source_ref
            ]
            source_type = (
                (existing_provenance or {}).get("source_type")
                if isinstance(existing_provenance, dict)
                else None
            )
            if not source_type:
                source_type = "provider_import" if snapshot_id else "user_manual"
            provenance = existing_provenance or _default_provenance(
                source_type=source_type,
                snapshot_id=snapshot_id,
                source_document_ids=source_document_ids,
                source_refs=source_refs,
                confidence=(
                    "cannot_determine"
                    if action_doc.get("trust_state") == "cannot_determine"
                    else None
                ),
                extraction_run_id=action_doc.get("extraction_run_id"),
                tool_slug=action_doc.get("tool_slug"),
            )
            action_doc["provenance"] = provenance
            action_doc.setdefault(
                "review_state", _review_state_from_provenance(provenance)
            )
            action_doc.setdefault(
                "review_status", LegalObligationReviewStatus.unreviewed.value
            )
            action_doc.setdefault(
                "lifecycle_status", LegalObligationLifecycleStatus.open.value
            )
            action_doc.setdefault(
                "proof_status",
                self._proof_status_for(action_doc.get("proof_document_ids") or []),
            )
            action_doc.setdefault("relevance", LegalObligationRelevance.unknown.value)
            action_doc.setdefault(
                "confidence_label", self._confidence_label_for(action_doc)
            )
            docs.append(
                {
                    "_id": action_id,
                    "action_id": action_id,
                    "business_id": business_id,
                    "matter_id": matter_id,
                    **action_doc,
                    "source_snapshot_id": snapshot_id,
                    "is_active": True,
                    "created_at": now,
                    "updated_at": now,
                }
            )
        self.collection.insert_many(docs)
        return [self._to_response_doc(doc) for doc in docs]

    def replace_post_hearing_directions(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_event_id: str,
        snapshot_id: str | None,
        actions: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Upsert note-derived directions for one timeline event without duplicating them."""
        self._ensure_indexes()
        existing = list(
            self.collection.find(
                {
                    "business_id": business_id,
                    "matter_id": matter_id,
                    "source_event_id": source_event_id,
                    "is_active": True,
                    "review_metadata.created_from": "post_hearing_quick_capture",
                }
            )
        )
        existing_by_key: dict[str, dict[str, Any]] = {}
        duplicate_ids: list[Any] = []
        for doc in existing:
            key = _normalized_action_text(doc.get("description"))
            if key and key not in existing_by_key:
                existing_by_key[key] = doc
            else:
                duplicate_ids.append(doc.get("_id"))

        desired_by_key = {
            _normalized_action_text(action.get("description")): action
            for action in actions
            if _normalized_action_text(action.get("description"))
        }
        stale_ids = [
            doc.get("_id")
            for key, doc in existing_by_key.items()
            if key not in desired_by_key
            and doc.get("review_status") not in {"verified", "edited"}
        ]
        ids_to_supersede = [
            item_id for item_id in [*duplicate_ids, *stale_ids] if item_id
        ]
        if ids_to_supersede:
            self.collection.update_many(
                {"_id": {"$in": ids_to_supersede}},
                {
                    "$set": {
                        "is_active": False,
                        "status": "superseded",
                        "lifecycle_status": LegalObligationLifecycleStatus.superseded.value,
                        "updated_at": datetime.now(timezone.utc),
                    }
                },
            )

        returned: list[dict[str, Any]] = []
        to_create: list[dict[str, Any]] = []
        now = datetime.now(timezone.utc)
        for action in actions:
            key = _normalized_action_text(action.get("description"))
            if not key:
                continue
            existing_doc = existing_by_key.get(key)
            if not existing_doc:
                to_create.append(action)
                continue
            updates = {
                field: action.get(field)
                for field in (
                    "due_date",
                    "source_document_id",
                    "source_ref",
                    "proof_required",
                    "proof_document_ids",
                    "review_metadata",
                )
                if field in action
            }
            updates["updated_at"] = now
            updated = self.collection.find_one_and_update(
                {"_id": existing_doc["_id"], "is_active": True},
                {"$set": updates},
                return_document=ReturnDocument.AFTER,
            )
            if updated:
                returned.append(self._to_response_doc(updated))

        returned.extend(
            self.create_many(
                business_id=business_id,
                matter_id=matter_id,
                snapshot_id=snapshot_id,
                actions=to_create,
            )
        )
        return returned

    def list_by_matter(
        self,
        *,
        business_id: str,
        matter_id: str,
        include_dismissed: bool = False,
    ) -> list[dict[str, Any]]:
        self._ensure_indexes()
        query: dict[str, Any] = {
            "business_id": business_id,
            "matter_id": matter_id,
            "is_active": True,
        }
        if not include_dismissed:
            query["review_status"] = {"$ne": "dismissed"}
        cursor = (
            self.collection.find(query)
            .sort([("due_date", 1), ("created_at", 1)])
            .limit(500)
        )
        actions = [self._to_response_doc(doc) for doc in cursor]
        return _dedupe_legacy_post_hearing_directions(actions)

    def list_by_matters(
        self,
        *,
        business_id: str,
        matter_ids: list[str],
        include_dismissed: bool = False,
    ) -> list[dict[str, Any]]:
        """Return active obligations for a set of matters with one scoped query."""
        self._ensure_indexes()
        normalized_ids = [
            matter_id for matter_id in dict.fromkeys(matter_ids) if matter_id
        ]
        if not normalized_ids:
            return []
        actions: list[dict[str, Any]] = []
        for index in range(0, len(normalized_ids), 500):
            id_batch = normalized_ids[index : index + 500]
            query: dict[str, Any] = {
                "business_id": business_id,
                "matter_id": {"$in": id_batch},
                "is_active": True,
            }
            if not include_dismissed:
                query["review_status"] = {"$ne": "dismissed"}
            cursor = (
                self.collection.find(query)
                .sort([("matter_id", 1), ("due_date", 1), ("created_at", 1)])
                .batch_size(1000)
            )
            actions.extend(self._to_response_doc(doc) for doc in cursor)
        by_matter: dict[str, list[dict[str, Any]]] = {}
        for action in actions:
            by_matter.setdefault(action.get("matter_id") or "", []).append(action)
        deduped: list[dict[str, Any]] = []
        for matter_id in normalized_ids:
            deduped.extend(
                _dedupe_legacy_post_hearing_directions(by_matter.get(matter_id, []))
            )
        return deduped

    def list_order_actions_by_matter(
        self, *, business_id: str, matter_id: str
    ) -> list[dict[str, Any]]:
        self._ensure_indexes()
        cursor = self.collection.find(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "is_active": True,
                "source_order_id": {"$exists": True, "$nin": [None, ""]},
            }
        ).sort([("created_at", 1)])
        return [self._to_response_doc(doc) for doc in cursor]

    def review_action(
        self,
        *,
        business_id: str,
        matter_id: str,
        action_id: str,
        review_status: str | None,
        reviewed_by: str,
        description: str | None = None,
        review_note: str | None = None,
        lifecycle_status: str | None = None,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        current = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "action_id": action_id,
                "is_active": True,
            }
        )
        if not current:
            return None

        updates: dict[str, Any] = {
            "updated_at": now,
        }
        if lifecycle_status:
            updates["lifecycle_status"] = lifecycle_status

        if review_note is not None:
            updates["review_note"] = review_note
        if description and review_status != "edited":
            updates["description"] = description

        if review_status is None:
            pass
        elif review_status == "verified":
            updates = {
                **updates,
                "status": "accepted",
                "review_status": "verified",
                "review_state": ReviewState.CONFIRMED.value,
                "trust_state": "user_verified",
                "reviewed_at": now,
                "reviewed_by": reviewed_by,
            }
        elif review_status == "dismissed":
            updates = {
                **updates,
                "status": "dismissed",
                "review_status": "dismissed",
                "review_state": ReviewState.DISMISSED.value,
                "trust_state": "user_verified",
                "reviewed_at": now,
                "reviewed_by": reviewed_by,
            }
        elif review_status == "edited":
            review_metadata = dict(current.get("review_metadata") or {})
            review_metadata.setdefault(
                "original_description", current.get("description")
            )
            review_metadata.setdefault("original_ai_text", current.get("description"))
            review_metadata.setdefault(
                "original_lawyer_action", current.get("lawyer_action")
            )
            provenance = dict(current.get("provenance") or {})
            metadata = dict(provenance.get("metadata") or {})
            metadata.setdefault("original_description", current.get("description"))
            metadata.setdefault("original_ai_text", current.get("description"))
            metadata.setdefault("original_lawyer_action", current.get("lawyer_action"))
            provenance["metadata"] = metadata
            updates = {
                **updates,
                "description": description,
                "lawyer_action": _truncate_at_word_boundary(description, 80),
                "status": "accepted",
                "review_status": "edited",
                "review_state": ReviewState.USER_MODIFIED.value,
                "trust_state": "user_verified",
                "provenance": provenance,
                "review_metadata": {
                    **review_metadata,
                    "edited_at": now,
                    "edited_by": reviewed_by,
                },
                "reviewed_at": now,
                "reviewed_by": reviewed_by,
            }
        else:
            updates = {
                **updates,
                "status": "needs_review",
                "review_status": "cannot_determine",
                "review_state": ReviewState.CONFIRMED.value,
                "trust_state": "cannot_determine",
                "confidence_label": LegalConfidenceLabel.cannot_determine.value,
                "reviewed_at": now,
                "reviewed_by": reviewed_by,
            }

        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "action_id": action_id,
                "is_active": True,
            },
            {"$set": updates},
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def restore_dismissed_action(
        self,
        *,
        business_id: str,
        matter_id: str,
        action_id: str,
        restored_by: str,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        now = datetime.now(timezone.utc)
        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "action_id": action_id,
                "is_active": True,
                "review_status": "dismissed",
            },
            {
                "$set": {
                    "status": "needs_review",
                    "review_status": LegalObligationReviewStatus.unreviewed.value,
                    "review_state": ReviewState.AI_SUGGESTED.value,
                    "trust_state": "ai_extracted_needs_review",
                    "restored_at": now,
                    "restored_by": restored_by,
                    "updated_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def supersede_ai_suggested_by_run(
        self,
        *,
        business_id: str,
        matter_id: str,
        extraction_run_id: str,
    ) -> int:
        self._ensure_indexes()
        now = datetime.now(timezone.utc)
        result = self.collection.update_many(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "is_active": True,
                "review_state": ReviewState.AI_SUGGESTED.value,
                "provenance.extraction_run_id": extraction_run_id,
            },
            {
                "$set": {
                    "is_active": False,
                    "status": "superseded",
                    "updated_at": now,
                    "superseded_at": now,
                }
            },
        )
        return result.modified_count

    def update_proof_documents(
        self,
        *,
        business_id: str,
        matter_id: str,
        action_id: str,
        proof_document_ids: list[str],
        reviewed_by: str,
        proof_status: str | None = None,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        deduped_proof_ids = list(dict.fromkeys(proof_document_ids))
        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "action_id": action_id,
                "is_active": True,
            },
            {
                "$set": {
                    "proof_document_ids": deduped_proof_ids,
                    "proof_status": proof_status
                    or self._proof_status_for(deduped_proof_ids),
                    "proof_linked_at": now,
                    "proof_linked_by": reviewed_by,
                    "updated_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def set_order_pdf_status(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_order_id: str,
        pdf_status: str,
        document_id: str | None = None,
        download_error: str | None = None,
        attempted_at: datetime | None = None,
        set_attempted: bool = True,
    ) -> int:
        self._ensure_indexes()

        updates: dict[str, Any] = {
            "source_order_pdf_status": pdf_status,
            "source_order_download_error": download_error,
            "updated_at": datetime.now(timezone.utc),
        }
        if set_attempted:
            updates["source_order_download_attempted_at"] = (
                attempted_at or datetime.now(timezone.utc)
            )
        if document_id:
            updates["source_order_document_id"] = document_id
            updates["source_document_id"] = document_id
        result = self.collection.update_many(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "source_order_id": source_order_id,
                "is_active": True,
            },
            {"$set": updates},
        )
        return result.modified_count

    def claim_order_pdf_download(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_order_id: str,
        attempted_at: datetime,
    ) -> bool:
        self._ensure_indexes()

        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "source_order_id": source_order_id,
                "is_active": True,
                "$or": [
                    {"source_order_document_id": {"$exists": False}},
                    {"source_order_document_id": None},
                    {"source_order_document_id": ""},
                ],
                "source_order_pdf_status": {
                    "$nin": ["downloading", "downloaded"],
                },
            },
            {
                "$set": {
                    "source_order_pdf_status": "downloading",
                    "source_order_download_attempted_at": attempted_at,
                    "source_order_download_error": None,
                    "updated_at": datetime.now(timezone.utc),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return result is not None

    def soft_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        result = self.collection.update_many(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            {"$set": {"is_active": False, "updated_at": now, "deleted_at": now}},
        )
        return result.modified_count

    def hard_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        """Hard-delete all action ledger records for a matter."""
        result = self.collection.delete_many(
            {"business_id": business_id, "matter_id": matter_id}
        )
        return result.deleted_count

    def _to_response_doc(self, doc: dict[str, Any]) -> dict[str, Any]:
        response = dict(doc)
        response.pop("_id", None)
        response.setdefault(
            "provenance",
            _default_provenance(
                source_type=(
                    "provider_import"
                    if response.get("source_snapshot_id")
                    else "user_manual"
                ),
                snapshot_id=response.get("source_snapshot_id"),
                source_document_ids=[
                    document_id
                    for document_id in [response.get("source_document_id")]
                    if document_id
                ],
                source_refs=(
                    [response["source_ref"]] if response.get("source_ref") else None
                ),
                confidence=(
                    "cannot_determine"
                    if response.get("trust_state") == "cannot_determine"
                    else None
                ),
            ),
        )
        response.setdefault(
            "review_state", _review_state_from_provenance(response.get("provenance"))
        )
        response.setdefault(
            "review_status", LegalObligationReviewStatus.unreviewed.value
        )
        response.setdefault(
            "lifecycle_status", LegalObligationLifecycleStatus.open.value
        )
        response.setdefault(
            "proof_status",
            self._proof_status_for(response.get("proof_document_ids") or []),
        )
        response.setdefault("relevance", LegalObligationRelevance.unknown.value)
        response.setdefault("confidence_label", self._confidence_label_for(response))
        return LegalActionLedgerItemResponse.model_validate(response).model_dump(
            mode="json"
        )

    def _proof_status_for(self, proof_document_ids: list[str]) -> str:
        return (
            LegalProofStatus.proof_linked.value
            if proof_document_ids
            else LegalProofStatus.no_proof.value
        )

    def _confidence_label_for(self, action_doc: dict[str, Any]) -> str:
        if (
            action_doc.get("review_status")
            == LegalObligationReviewStatus.cannot_determine.value
        ):
            return LegalConfidenceLabel.cannot_determine.value
        confidence = action_doc.get("confidence")
        try:
            numeric_confidence = float(confidence)
        except (TypeError, ValueError):
            provenance = action_doc.get("provenance") or {}
            if provenance.get("confidence") == "cannot_determine":
                return LegalConfidenceLabel.cannot_determine.value
            return LegalConfidenceLabel.candidate.value
        if numeric_confidence < 0.6:
            return LegalConfidenceLabel.cannot_determine.value
        if numeric_confidence < 0.75:
            return LegalConfidenceLabel.needs_careful_review.value
        return LegalConfidenceLabel.candidate.value


class LegalChangeSignalRepository:
    """Persistence boundary for imported matter change signals."""

    COLLECTION_NAME = "vertical_legal_change_signals"

    def __init__(self, mongodb: MongoDBAdapter):
        self.mongodb = mongodb
        self._indexes_ready = False

    @property
    def collection(self):
        return self.mongodb.db[self.COLLECTION_NAME]

    def _ensure_indexes(self) -> None:
        if self._indexes_ready:
            return
        self.mongodb.ensure_collection_exists(
            self.COLLECTION_NAME,
            [
                {"keys": [("change_id", 1)], "unique": True},
                {
                    "keys": [("business_id", 1), ("matter_id", 1), ("detected_at", -1)],
                    "unique": False,
                },
                {
                    "keys": [
                        ("business_id", 1),
                        ("matter_id", 1),
                        ("is_new_since_last_review", 1),
                    ],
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
        changes: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        self._ensure_indexes()
        if not changes:
            return []

        now = datetime.now(timezone.utc)
        docs = []
        for change in changes:
            change_id = str(uuid4())
            docs.append(
                {
                    "_id": change_id,
                    "change_id": change_id,
                    "business_id": business_id,
                    "matter_id": matter_id,
                    **change,
                    "source_snapshot_id": snapshot_id,
                    "is_active": True,
                    "created_at": now,
                    "updated_at": now,
                }
            )
        self.collection.insert_many(docs)
        return [self._to_response_doc(doc) for doc in docs]

    def list_by_matter(
        self, *, business_id: str, matter_id: str
    ) -> list[dict[str, Any]]:
        self._ensure_indexes()
        cursor = (
            self.collection.find(
                {
                    "business_id": business_id,
                    "matter_id": matter_id,
                    "is_active": True,
                    "change_kind": {
                        "$nin": list(BASELINE_PROVIDER_OBSERVATION_SIGNAL_KINDS)
                    },
                }
            )
            .sort("detected_at", -1)
            .limit(200)
        )
        return [
            self._to_response_doc(doc)
            for doc in cursor
            if not is_non_material_change_signal(doc)
        ]

    def soft_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        result = self.collection.update_many(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            {"$set": {"is_active": False, "updated_at": now, "deleted_at": now}},
        )
        return result.modified_count

    def hard_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        """Hard-delete all change signal records for a matter."""
        result = self.collection.delete_many(
            {"business_id": business_id, "matter_id": matter_id}
        )
        return result.deleted_count

    def review_signal(
        self,
        *,
        business_id: str,
        matter_id: str,
        change_id: str,
        reviewed: bool,
        reviewed_by: str,
        review_note: str | None = None,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        updates: dict[str, Any] = {
            "is_new_since_last_review": not reviewed,
            "updated_at": now,
        }
        if reviewed:
            updates.update(
                {
                    "reviewed_at": now,
                    "reviewed_by": reviewed_by,
                    "review_note": review_note,
                }
            )
        else:
            updates.update(
                {
                    "reviewed_at": None,
                    "reviewed_by": None,
                    "review_note": review_note,
                }
            )

        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "change_id": change_id,
                "is_active": True,
            },
            {"$set": updates},
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def unreviewed_counts_by_matter(
        self,
        *,
        business_id: str,
        matter_ids: list[str],
    ) -> dict[str, dict[str, Any]]:
        self._ensure_indexes()
        if not matter_ids:
            return {}

        cursor = self.collection.find(
            {
                "business_id": business_id,
                "matter_id": {"$in": matter_ids},
                "is_active": True,
                "is_new_since_last_review": True,
                "change_kind": {
                    "$nin": list(BASELINE_PROVIDER_OBSERVATION_SIGNAL_KINDS)
                },
            }
        )
        counts: dict[str, dict[str, Any]] = {}
        for doc in cursor:
            if is_non_material_change_signal(doc):
                continue
            matter_id = doc["matter_id"]
            summary = counts.setdefault(
                matter_id,
                {
                    "unreviewed_change_signal_count": 0,
                    "latest_change_signal_at": doc.get("detected_at"),
                },
            )
            summary["unreviewed_change_signal_count"] += 1
            detected_at = doc.get("detected_at")
            if detected_at and (
                summary.get("latest_change_signal_at") is None
                or detected_at > summary["latest_change_signal_at"]
            ):
                summary["latest_change_signal_at"] = detected_at
        return counts

    def _to_response_doc(self, doc: dict[str, Any]) -> dict[str, Any]:
        response = dict(doc)
        response.pop("_id", None)
        return LegalChangeSignalResponse.model_validate(response).model_dump(
            mode="json"
        )
