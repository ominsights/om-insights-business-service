"""MongoDB repository for legal matters."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter

from models.verticals.legal import (
    LegalObligationLifecycleStatus,
    LegalObligationRelevance,
    LegalObligationReviewStatus,
    ReviewState,
)
from repositories.verticals.legal.common._helpers import (
    _dedupe_legacy_post_hearing_directions,
    _default_provenance,
    _normalized_action_text,
    _review_state_from_provenance,
)
from repositories.verticals.legal.matters.timeline.action_order_pdfs import (
    LegalActionLedgerOrderPdfMixin,
)
from repositories.verticals.legal.matters.timeline.action_serialization import (
    LegalActionLedgerSerializationMixin,
)


class LegalActionLedgerRepository(
    LegalActionLedgerOrderPdfMixin,
    LegalActionLedgerSerializationMixin,
):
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
        if not getattr(self.mongodb, "auto_create_indexes", True):
            self._indexes_ready = True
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
                {
                    "keys": [
                        ("business_id", 1),
                        ("matter_id", 1),
                        ("is_active", 1),
                        ("review_status", 1),
                        ("lifecycle_status", 1),
                        ("due_date", 1),
                    ],
                    "unique": False,
                },
                {
                    "keys": [("business_id", 1), ("matter_id", 1), ("obligation_group_key", 1), ("is_active", 1)],
                    "unique": False,
                },
                {
                    "keys": [("business_id", 1), ("matter_id", 1), ("source_signature_key", 1), ("is_active", 1)],
                    "unique": False,
                },
                {
                    "keys": [("business_id", 1), ("matter_id", 1), ("last_seen_at", -1)],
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
            source_document_ids = [document_id for document_id in [action_doc.get("source_document_id")] if document_id]
            source_refs = [source_ref for source_ref in [action_doc.get("source_ref")] if source_ref]
            source_type = (
                (existing_provenance or {}).get("source_type") if isinstance(existing_provenance, dict) else None
            )
            if not source_type:
                source_type = "provider_import" if snapshot_id else "user_manual"
            provenance = existing_provenance or _default_provenance(
                source_type=source_type,
                snapshot_id=snapshot_id,
                source_document_ids=source_document_ids,
                source_refs=source_refs,
                confidence=("cannot_determine" if action_doc.get("trust_state") == "cannot_determine" else None),
                extraction_run_id=action_doc.get("extraction_run_id"),
                tool_slug=action_doc.get("tool_slug"),
            )
            action_doc["provenance"] = provenance
            action_doc.setdefault("review_state", _review_state_from_provenance(provenance))
            action_doc.setdefault("review_status", LegalObligationReviewStatus.unreviewed.value)
            action_doc.setdefault("lifecycle_status", LegalObligationLifecycleStatus.open.value)
            action_doc.setdefault(
                "proof_status",
                self._proof_status_for(action_doc.get("proof_document_ids") or []),
            )
            action_doc.setdefault("relevance", LegalObligationRelevance.unknown.value)
            action_doc.setdefault("confidence_label", self._confidence_label_for(action_doc))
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
            if key not in desired_by_key and doc.get("review_status") not in {"verified", "edited"}
        ]
        ids_to_supersede = [item_id for item_id in [*duplicate_ids, *stale_ids] if item_id]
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
        review_status: str | None = None,
        lifecycle_status: str | None = None,
        source_type: str | None = None,
        limit: int | None = 500,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        self._ensure_indexes()
        query: dict[str, Any] = {
            "business_id": business_id,
            "matter_id": matter_id,
            "is_active": True,
            "is_obligation": {"$ne": False},
        }
        if not include_dismissed:
            query["review_status"] = {"$ne": "dismissed"}
        if review_status:
            query["review_status"] = review_status
        if lifecycle_status:
            query["lifecycle_status"] = lifecycle_status
        if source_type:
            query["provenance.source_type"] = source_type
        cursor = self.collection.find(query).sort([("due_date", 1), ("created_at", 1)])
        if offset > 0:
            cursor = cursor.skip(offset)
        if limit is not None:
            cursor = cursor.limit(max(1, min(int(limit), 500)))
        actions = [self._to_response_doc(doc) for doc in cursor]
        return _dedupe_legacy_post_hearing_directions(actions)

    def count_by_matter(
        self,
        *,
        business_id: str,
        matter_id: str,
        include_dismissed: bool = False,
        review_status: str | None = None,
        lifecycle_status: str | None = None,
        source_type: str | None = None,
    ) -> int:
        self._ensure_indexes()
        query: dict[str, Any] = {
            "business_id": business_id,
            "matter_id": matter_id,
            "is_active": True,
            "is_obligation": {"$ne": False},
        }
        if not include_dismissed:
            query["review_status"] = {"$ne": "dismissed"}
        if review_status:
            query["review_status"] = review_status
        if lifecycle_status:
            query["lifecycle_status"] = lifecycle_status
        if source_type:
            query["provenance.source_type"] = source_type
        return int(self.collection.count_documents(query))

    def upsert_ai_review_candidates(
        self,
        *,
        business_id: str,
        matter_id: str,
        actions: list[dict[str, Any]],
        extraction_run_id: str,
    ) -> dict[str, Any]:
        """Merge matter-source AI candidates without overwriting reviewed rows."""

        self._ensure_indexes()
        now = datetime.now(timezone.utc)
        created: list[dict[str, Any]] = []
        updated: list[dict[str, Any]] = []
        linked_to_existing: list[dict[str, Any]] = []
        to_create: list[dict[str, Any]] = []

        for action in actions:
            candidate = dict(action)
            group_key = str(candidate.get("obligation_group_key") or "").strip()
            source_key = str(candidate.get("source_signature_key") or "").strip()
            existing = self._find_matching_ai_candidate(
                business_id=business_id,
                matter_id=matter_id,
                obligation_group_key=group_key,
                source_signature_key=source_key,
            )
            if not existing:
                candidate.setdefault("first_seen_at", now)
                candidate["last_seen_at"] = now
                candidate["last_seen_run_id"] = extraction_run_id
                to_create.append(candidate)
                continue

            review_status = str(existing.get("review_status") or "").lower()
            if review_status in {"verified", "edited"}:
                updates = {
                    "last_seen_at": now,
                    "last_seen_run_id": extraction_run_id,
                    "updated_at": now,
                }
                merged_source_refs = self._merge_list(existing.get("source_refs"), candidate.get("source_refs"))
                merged_source_doc_ids = self._merge_list(
                    existing.get("source_document_ids"),
                    candidate.get("source_document_ids"),
                )
                if merged_source_refs:
                    updates["source_refs"] = merged_source_refs
                    updates["provenance.source_refs"] = self._provenance_source_ref_keys(merged_source_refs)
                if merged_source_doc_ids:
                    updates["source_document_ids"] = merged_source_doc_ids
                    updates["provenance.source_document_ids"] = merged_source_doc_ids
                result = self.collection.find_one_and_update(
                    {"_id": existing["_id"], "is_active": True},
                    {"$set": updates},
                    return_document=ReturnDocument.AFTER,
                )
                if result:
                    linked_to_existing.append(self._to_response_doc(result))
                continue

            preserved = {
                "action_id",
                "_id",
                "business_id",
                "matter_id",
                "created_at",
                "first_seen_at",
                "review_status",
                "reviewed_at",
                "reviewed_by",
            }
            updates = {key: value for key, value in candidate.items() if key not in preserved}
            updates["last_seen_at"] = now
            updates["last_seen_run_id"] = extraction_run_id
            updates["updated_at"] = now
            result = self.collection.find_one_and_update(
                {"_id": existing["_id"], "is_active": True},
                {"$set": updates},
                return_document=ReturnDocument.AFTER,
            )
            if result:
                updated.append(self._to_response_doc(result))

        if to_create:
            created = self.create_many(
                business_id=business_id,
                matter_id=matter_id,
                snapshot_id=None,
                actions=to_create,
            )
        return {
            "created": created,
            "updated": updated,
            "linked_to_existing": linked_to_existing,
            "created_count": len(created),
            "updated_count": len(updated),
            "linked_to_existing_count": len(linked_to_existing),
        }

    def _find_matching_ai_candidate(
        self,
        *,
        business_id: str,
        matter_id: str,
        obligation_group_key: str,
        source_signature_key: str,
    ) -> dict[str, Any] | None:
        clauses: list[dict[str, Any]] = []
        if source_signature_key:
            clauses.append({"source_signature_key": source_signature_key})
        if obligation_group_key:
            clauses.append({"obligation_group_key": obligation_group_key})
        if not clauses:
            return None
        return self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "is_active": True,
                "$or": clauses,
            },
            sort=[("review_status", 1), ("created_at", 1)],
        )

    def _merge_list(self, left: Any, right: Any) -> list[Any]:
        merged: list[Any] = []
        for value in [*(left or []), *(right or [])]:
            key = str(value)
            if key and key not in {str(item) for item in merged}:
                merged.append(value)
        return merged

    def _provenance_source_ref_keys(self, refs: list[Any]) -> list[str]:
        keys: list[str] = []
        for ref in refs:
            if isinstance(ref, dict):
                key = ":".join(
                    str(part)
                    for part in [ref.get("type"), ref.get("source_id"), ref.get("locator")]
                    if part
                )
            else:
                key = str(ref or "").strip()
            if key and key not in keys:
                keys.append(key)
        return keys

    def list_by_matters(
        self,
        *,
        business_id: str,
        matter_ids: list[str],
        include_dismissed: bool = False,
    ) -> list[dict[str, Any]]:
        """Return active obligations for a set of matters with one scoped query."""
        self._ensure_indexes()
        normalized_ids = [matter_id for matter_id in dict.fromkeys(matter_ids) if matter_id]
        if not normalized_ids:
            return []
        actions: list[dict[str, Any]] = []
        for index in range(0, len(normalized_ids), 500):
            id_batch = normalized_ids[index : index + 500]
            query: dict[str, Any] = {
                "business_id": business_id,
                "matter_id": {"$in": id_batch},
                "is_active": True,
                "is_obligation": {"$ne": False},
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
            deduped.extend(_dedupe_legacy_post_hearing_directions(by_matter.get(matter_id, [])))
        return deduped

    def list_order_actions_by_matter(self, *, business_id: str, matter_id: str) -> list[dict[str, Any]]:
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

    def find_active_action(
        self,
        *,
        business_id: str,
        matter_id: str,
        action_id: str,
    ) -> dict[str, Any] | None:
        """Fetch an active action row for service-owned workflow decisions."""
        self._ensure_indexes()
        result = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "action_id": action_id,
                "is_active": True,
                "is_obligation": {"$ne": False},
            }
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def update_action_fields(
        self,
        *,
        business_id: str,
        matter_id: str,
        action_id: str,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Apply service-owned field updates to an active action row."""
        self._ensure_indexes()
        if not updates:
            return self.find_active_action(
                business_id=business_id,
                matter_id=matter_id,
                action_id=action_id,
            )
        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "action_id": action_id,
                "is_active": True,
                "is_obligation": {"$ne": False},
            },
            {"$set": updates},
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
                "is_obligation": {"$ne": False},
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
                "is_obligation": {"$ne": False},
            },
            {
                "$set": {
                    "proof_document_ids": deduped_proof_ids,
                    "proof_status": proof_status or self._proof_status_for(deduped_proof_ids),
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
        result = self.collection.delete_many({"business_id": business_id, "matter_id": matter_id})
        return result.deleted_count
