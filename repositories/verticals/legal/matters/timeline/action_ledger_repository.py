"""MongoDB repository for legal matters."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter

from models.verticals.legal import (
    LegalActionLedgerItemResponse,
    LegalConfidenceLabel,
    LegalObligationLifecycleStatus,
    LegalObligationRelevance,
    LegalObligationReviewStatus,
    LegalProofStatus,
    ReviewState,
)
from repositories.verticals.legal.common._helpers import (
    _dedupe_legacy_post_hearing_directions,
    _default_provenance,
    _normalized_action_text,
    _review_state_from_provenance,
    _truncate_at_word_boundary,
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
    ) -> list[dict[str, Any]]:
        self._ensure_indexes()
        query: dict[str, Any] = {
            "business_id": business_id,
            "matter_id": matter_id,
            "is_active": True,
        }
        if not include_dismissed:
            query["review_status"] = {"$ne": "dismissed"}
        cursor = self.collection.find(query).sort([("due_date", 1), ("created_at", 1)]).limit(500)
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
            review_metadata.setdefault("original_description", current.get("description"))
            review_metadata.setdefault("original_ai_text", current.get("description"))
            review_metadata.setdefault("original_lawyer_action", current.get("lawyer_action"))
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
            updates["source_order_download_attempted_at"] = attempted_at or datetime.now(timezone.utc)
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
                source_document_ids=[
                    document_id for document_id in [response.get("source_document_id")] if document_id
                ],
                source_refs=([response["source_ref"]] if response.get("source_ref") else None),
                confidence=("cannot_determine" if response.get("trust_state") == "cannot_determine" else None),
            ),
        )
        response.setdefault("review_state", _review_state_from_provenance(response.get("provenance")))
        response.setdefault("review_status", LegalObligationReviewStatus.unreviewed.value)
        response.setdefault("lifecycle_status", LegalObligationLifecycleStatus.open.value)
        response.setdefault(
            "proof_status",
            self._proof_status_for(response.get("proof_document_ids") or []),
        )
        response.setdefault("relevance", LegalObligationRelevance.unknown.value)
        response.setdefault("confidence_label", self._confidence_label_for(response))
        return LegalActionLedgerItemResponse.model_validate(response).model_dump(mode="json")

    def _proof_status_for(self, proof_document_ids: list[str]) -> str:
        return LegalProofStatus.proof_linked.value if proof_document_ids else LegalProofStatus.no_proof.value

    def _confidence_label_for(self, action_doc: dict[str, Any]) -> str:
        if action_doc.get("review_status") == LegalObligationReviewStatus.cannot_determine.value:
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
