"""Persistence boundary for Legal matter AI summaries."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

from models.verticals.legal import LegalMatterAISummaryRecord

logger = StructuredLogger.get_logger("business-service.legal.summary")

_VOLATILE_NORMALIZED_HASH_KEYS = {
    "checked_at",
    "created_at",
    "expires_at",
    "provider_request_id",
    "request_id",
    "raw_snapshot_id",
    "retained_until",
    "snapshot_expires_at",
    "snapshot_id",
    "stored_at",
}


class LegalMatterAISummaryRepository:
    """Stores generated matter summaries as Legal-owned durable state."""

    COLLECTION_NAME = "vertical_legal_matter_ai_summaries"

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
        self._backfill_summary_input_fields()
        self._drop_legacy_source_hash_unique_index()
        self.mongodb.ensure_collection_exists(
            self.COLLECTION_NAME,
            [
                {
                    "keys": [
                        ("business_id", 1),
                        ("matter_id", 1),
                        ("summary_input_hash", 1),
                    ],
                    "unique": True,
                },
                {"keys": [("business_id", 1), ("summary_id", 1)], "unique": True},
                {
                    "keys": [("business_id", 1), ("matter_id", 1), ("source_normalized_hash", 1), ("status", 1)],
                    "unique": False,
                },
                {
                    "keys": [
                        ("business_id", 1),
                        ("matter_id", 1),
                        ("generation_mode", 1),
                        ("status", 1),
                        ("completed_at", -1),
                    ],
                    "unique": False,
                },
                {"keys": [("business_id", 1), ("matter_id", 1), ("status", 1)], "unique": False},
                {"keys": [("business_id", 1), ("matter_id", 1), ("updated_at", -1)], "unique": False},
            ],
        )
        self._indexes_ready = True

    def _backfill_summary_input_fields(self) -> None:
        try:
            if self.COLLECTION_NAME not in self.mongodb.db.list_collection_names():
                return
            for doc in self.collection.find(
                {
                    "$or": [
                        {"summary_input_hash": {"$exists": False}},
                        {"generation_mode": {"$exists": False}},
                        {"refresh_reason": {"$exists": False}},
                    ]
                },
                {
                    "summary_id": 1,
                    "source_snapshot_id": 1,
                    "source_normalized_hash": 1,
                    "summary_input_hash": 1,
                    "generation_mode": 1,
                    "refresh_reason": 1,
                    "base_summary_id": 1,
                    "source_delta_hash": 1,
                    "source_manifest": 1,
                    "change_log": 1,
                    "patch_history": 1,
                    "source_signal_hints": 1,
                },
            ):
                source_hash = str(doc.get("source_normalized_hash") or doc.get("summary_id") or uuid4())
                source_snapshot_id = doc.get("source_snapshot_id")
                source_manifest = {
                    "schema_version": "matter_source_manifest.v1",
                    "court_snapshot": (
                        {
                            "source_id": source_snapshot_id,
                            "source_hash": source_hash,
                            "linked_at": None,
                            "updated_at": None,
                            "source_role": None,
                            "title": "Court import snapshot",
                        }
                        if source_snapshot_id
                        else None
                    ),
                    "documents": [],
                    "notes": [],
                }
                update = {
                    "$set": {
                        "summary_input_hash": doc.get("summary_input_hash") or source_hash,
                        "generation_mode": doc.get("generation_mode") or "initial",
                        "refresh_reason": doc.get("refresh_reason") or "initial_import",
                    }
                }
                set_defaults = {
                    "base_summary_id": None,
                    "source_delta_hash": None,
                    "change_log": [],
                    "patch_history": [],
                    "source_signal_hints": {},
                }
                for key, value in set_defaults.items():
                    if key not in doc:
                        update["$set"][key] = value
                if "source_manifest" not in doc:
                    update["$set"]["source_manifest"] = source_manifest
                self.collection.update_one({"_id": doc["_id"]}, update)
        except Exception as exc:
            logger.warning(
                "Could not backfill Legal matter summary input fields before index creation",
                component="LegalMatterAISummaryRepository",
                operation="backfill_summary_input_fields",
                error_type=type(exc).__name__,
            )

    def _drop_legacy_source_hash_unique_index(self) -> None:
        try:
            if self.COLLECTION_NAME not in self.mongodb.db.list_collection_names():
                return
            for index in self.collection.list_indexes():
                key = dict(index.get("key") or {})
                if key == {"business_id": 1, "matter_id": 1, "source_normalized_hash": 1} and index.get("unique"):
                    self.collection.drop_index(index["name"])
                    logger.info(
                        "Dropped legacy source-hash unique matter summary index",
                        component="LegalMatterAISummaryRepository",
                        operation="drop_legacy_source_hash_unique_index",
                    )
        except Exception as exc:
            logger.warning(
                "Could not inspect legacy matter summary source-hash index",
                component="LegalMatterAISummaryRepository",
                operation="drop_legacy_source_hash_unique_index",
                error_type=type(exc).__name__,
            )

    def normalized_hash(self, normalized_payload: dict[str, Any]) -> str:
        """Return a stable hash for the normalized provider snapshot payload.

        The eCourts normalizer intentionally stamps evidence metadata such as
        `checked_at` every time retained raw payloads are normalized. Those
        fields are audit metadata, not case facts. Keeping them in the hash
        makes the async worker reject its own freshly confirmed snapshot.
        """

        payload = json.dumps(
            _stable_normalized_payload(normalized_payload or {}),
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def create_or_get_pending(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_snapshot_id: str | None,
        source_normalized_hash: str,
        generated_by: str | None,
        generation_mode: str = "initial",
        summary_input_hash: str | None = None,
        base_summary_id: str | None = None,
        source_delta_hash: str | None = None,
        source_manifest: dict[str, Any] | None = None,
        refresh_reason: str = "initial_import",
    ) -> tuple[dict[str, Any], bool]:
        """Create one pending summary run for a matter/source hash, or return replay."""

        self._ensure_indexes()
        input_hash = summary_input_hash or source_normalized_hash
        existing = self.find_by_input_hash(
            business_id=business_id,
            matter_id=matter_id,
            summary_input_hash=input_hash,
        )
        if existing:
            if existing.get("status") == "failed":
                reset = self.reset_failed_to_pending(
                    business_id=business_id,
                    summary_id=existing["summary_id"],
                    generated_by=generated_by,
                )
                return reset or existing, False
            return existing, False

        previous_doc = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "status": {"$in": ["completed", "stale", "superseded"]},
            },
            sort=[("updated_at", -1)],
        )
        previous = self._to_response_doc(previous_doc) if previous_doc else None
        now = _now()
        summary_id = str(uuid4())
        doc = {
            "_id": summary_id,
            "summary_id": summary_id,
            "business_id": business_id,
            "matter_id": matter_id,
            "source_snapshot_id": source_snapshot_id,
            "source_normalized_hash": source_normalized_hash,
            "summary_input_hash": input_hash,
            "idempotency_key": self.idempotency_key(matter_id, input_hash),
            "status": "pending",
            "generation_mode": generation_mode,
            "base_summary_id": base_summary_id,
            "source_delta_hash": source_delta_hash,
            "source_manifest": source_manifest or {},
            "change_log": [],
            "patch_history": [],
            "source_signal_hints": {},
            "refresh_reason": refresh_reason,
            "summary_sections": {},
            "research_results": {},
            "warnings": [],
            "model_metadata": {},
            "failure_reason": None,
            "generated_by": generated_by,
            "supersedes_summary_id": previous.get("summary_id") if previous else None,
            "queued_at": None,
            "started_at": None,
            "completed_at": None,
            "stale_at": None,
            "superseded_at": None,
            "created_at": now,
            "updated_at": now,
        }
        try:
            self.collection.insert_one(doc)
        except DuplicateKeyError:
            replay = self.find_by_input_hash(
                business_id=business_id,
                matter_id=matter_id,
                summary_input_hash=input_hash,
            )
            if replay:
                return replay, False
            raise
        return self._to_response_doc(doc), True

    def mark_queued(self, *, business_id: str, summary_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()
        now = _now()
        doc = self.collection.find_one_and_update(
            {"business_id": business_id, "summary_id": summary_id, "status": "pending"},
            {"$set": {"queued_at": now, "updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(doc) if doc else None

    def mark_started(self, *, business_id: str, summary_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()
        now = _now()
        doc = self.collection.find_one_and_update(
            {"business_id": business_id, "summary_id": summary_id, "status": "pending"},
            {"$set": {"started_at": now, "updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(doc) if doc else None

    def mark_completed(
        self,
        *,
        business_id: str,
        summary_id: str,
        summary_sections: dict[str, Any],
        research_results: dict[str, Any],
        warnings: list[dict[str, Any]],
        model_metadata: dict[str, Any],
        source_manifest: dict[str, Any] | None = None,
        change_log: list[dict[str, Any]] | None = None,
        patch_history: list[dict[str, Any]] | None = None,
        source_signal_hints: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        now = _now()
        doc = self.collection.find_one_and_update(
            {"business_id": business_id, "summary_id": summary_id, "status": "pending"},
            {
                "$set": {
                    "status": "completed",
                    "summary_sections": summary_sections,
                    "research_results": research_results,
                    "warnings": warnings,
                    "model_metadata": model_metadata,
                    "failure_reason": None,
                    "completed_at": now,
                    "updated_at": now,
                    **({"source_manifest": source_manifest} if source_manifest is not None else {}),
                    **({"change_log": change_log} if change_log is not None else {}),
                    **({"patch_history": patch_history} if patch_history is not None else {}),
                    **({"source_signal_hints": source_signal_hints} if source_signal_hints is not None else {}),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(doc) if doc else None

    def reset_failed_to_pending(
        self,
        *,
        business_id: str,
        summary_id: str,
        generated_by: str | None = None,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        now = _now()
        update: dict[str, Any] = {
            "status": "pending",
            "failure_reason": None,
            "queued_at": None,
            "started_at": None,
            "completed_at": None,
            "summary_sections": {},
            "research_results": {},
            "warnings": [],
            "model_metadata": {},
            "change_log": [],
            "patch_history": [],
            "source_signal_hints": {},
            "updated_at": now,
        }
        if generated_by is not None:
            update["generated_by"] = generated_by
        doc = self.collection.find_one_and_update(
            {"business_id": business_id, "summary_id": summary_id, "status": "failed"},
            {"$set": update},
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(doc) if doc else None

    def mark_failed(
        self,
        *,
        business_id: str,
        summary_id: str,
        failure_reason: str,
        warnings: list[dict[str, Any]] | None = None,
        model_metadata: dict[str, Any] | None = None,
        change_log: list[dict[str, Any]] | None = None,
        patch_history: list[dict[str, Any]] | None = None,
        source_signal_hints: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        now = _now()
        update: dict[str, Any] = {
            "status": "failed",
            "failure_reason": str(failure_reason or "Matter summary generation failed")[:600],
            "completed_at": now,
            "updated_at": now,
        }
        if warnings is not None:
            update["warnings"] = warnings
        if model_metadata is not None:
            update["model_metadata"] = model_metadata
        if change_log is not None:
            update["change_log"] = change_log
        if patch_history is not None:
            update["patch_history"] = patch_history
        if source_signal_hints is not None:
            update["source_signal_hints"] = source_signal_hints
        doc = self.collection.find_one_and_update(
            {"business_id": business_id, "summary_id": summary_id, "status": {"$in": ["pending", "failed"]}},
            {"$set": update},
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(doc) if doc else None

    def mark_stale_for_matter(
        self,
        *,
        business_id: str,
        matter_id: str,
        except_source_hash: str,
    ) -> int:
        """Mark older completed summaries stale when the normalized source changes."""

        self._ensure_indexes()
        now = _now()
        result = self.collection.update_many(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "status": "completed",
                "source_normalized_hash": {"$ne": except_source_hash},
            },
            {"$set": {"status": "stale", "stale_at": now, "updated_at": now}},
        )
        return int(result.modified_count or 0)

    def mark_superseded(self, *, business_id: str, summary_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()
        now = _now()
        doc = self.collection.find_one_and_update(
            {"business_id": business_id, "summary_id": summary_id, "status": "completed"},
            {"$set": {"status": "superseded", "superseded_at": now, "updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(doc) if doc else None

    def fail_pending_enrichments_for_matter(
        self,
        *,
        business_id: str,
        matter_id: str,
        failure_reason: str,
    ) -> int:
        self._ensure_indexes()
        now = _now()
        result = self.collection.update_many(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "status": "pending",
                "generation_mode": "enrichment",
            },
            {
                "$set": {
                    "status": "failed",
                    "failure_reason": str(failure_reason or "Enrichment superseded")[:600],
                    "completed_at": now,
                    "updated_at": now,
                }
            },
        )
        return int(result.modified_count or 0)

    def find_by_id(self, *, business_id: str, summary_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()
        doc = self.collection.find_one({"business_id": business_id, "summary_id": summary_id})
        return self._to_response_doc(doc) if doc else None

    def find_by_source_hash(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_normalized_hash: str,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        doc = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "source_normalized_hash": source_normalized_hash,
            }
        )
        return self._to_response_doc(doc) if doc else None

    def find_by_input_hash(
        self,
        *,
        business_id: str,
        matter_id: str,
        summary_input_hash: str,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        doc = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "summary_input_hash": summary_input_hash,
            }
        )
        return self._to_response_doc(doc) if doc else None

    def find_latest_completed(
        self,
        *,
        business_id: str,
        matter_id: str,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        doc = self.collection.find_one(
            {"business_id": business_id, "matter_id": matter_id, "status": "completed"},
            sort=[("completed_at", -1), ("updated_at", -1)],
        )
        return self._to_response_doc(doc) if doc else None

    def find_latest_stale(
        self,
        *,
        business_id: str,
        matter_id: str,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        doc = self.collection.find_one(
            {"business_id": business_id, "matter_id": matter_id, "status": "stale"},
            sort=[("stale_at", -1), ("updated_at", -1)],
        )
        return self._to_response_doc(doc) if doc else None

    def find_latest(
        self,
        *,
        business_id: str,
        matter_id: str,
        include_stale: bool = True,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        query: dict[str, Any] = {"business_id": business_id, "matter_id": matter_id}
        if not include_stale:
            query["status"] = {"$nin": ["stale", "superseded"]}
        doc = self.collection.find_one(query, sort=[("updated_at", -1)])
        return self._to_response_doc(doc) if doc else None

    def hard_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        """Delete summary rows for a hard-deleted matter."""

        self._ensure_indexes()
        result = self.collection.delete_many({"business_id": business_id, "matter_id": matter_id})
        return int(result.deleted_count or 0)

    def idempotency_key(self, matter_id: str, summary_input_hash: str) -> str:
        return f"matter_ai_summary:{matter_id}:{summary_input_hash}"

    def _to_response_doc(self, doc: dict[str, Any]) -> dict[str, Any]:
        response = dict(doc)
        response.pop("_id", None)
        response.setdefault("source_snapshot_id", None)
        response.setdefault("summary_input_hash", response.get("source_normalized_hash") or "")
        response.setdefault("generation_mode", "initial")
        response.setdefault("base_summary_id", None)
        response.setdefault("source_delta_hash", None)
        response.setdefault("source_manifest", {})
        response.setdefault("change_log", [])
        response.setdefault("patch_history", [])
        response.setdefault("source_signal_hints", {})
        response.setdefault("refresh_reason", "initial_import")
        response.setdefault("superseded_at", None)
        return LegalMatterAISummaryRecord.model_validate(response).model_dump(mode="json")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stable_normalized_payload(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _stable_normalized_payload(item)
            for key, item in value.items()
            if key not in _VOLATILE_NORMALIZED_HASH_KEYS
        }
    if isinstance(value, list):
        return [_stable_normalized_payload(item) for item in value]
    return value
