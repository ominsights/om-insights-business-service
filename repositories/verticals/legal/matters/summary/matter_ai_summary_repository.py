"""Persistence boundary for Legal matter AI summaries."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

from models.verticals.legal import LegalMatterAISummaryRecord
from models.verticals.legal.fingerprints import stable_normalized_payload_hash

logger = StructuredLogger.get_logger("business-service.legal.summary")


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
                    "keys": [("business_id", 1), ("matter_id", 1), ("summary_source_hash", 1), ("status", 1)],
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

    def summary_source_hash_for_payload(self, normalized_payload: dict[str, Any]) -> str:
        """Return the stable source hash that anchors one summary run.

        The eCourts normalizer intentionally stamps evidence metadata such as
        `checked_at` every time retained raw payloads are normalized. Those
        fields are audit metadata, not case facts. Keeping them in the hash
        makes the async worker reject its own freshly confirmed snapshot.
        """

        return stable_normalized_payload_hash(normalized_payload)

    def create_or_get_pending(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_snapshot_id: str | None,
        summary_source_hash: str,
        generated_by: str | None,
        generation_mode: str = "initial",
        research_policy: str = "bounded_research",
        summary_input_hash: str | None = None,
        base_summary_id: str | None = None,
        source_manifest: dict[str, Any] | None = None,
        refresh_reason: str = "initial_import",
    ) -> tuple[dict[str, Any], bool]:
        """Create one pending summary run for a matter/source hash, or return replay."""

        self._ensure_indexes()
        input_hash = summary_input_hash or summary_source_hash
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
                    source_snapshot_id=source_snapshot_id,
                    summary_source_hash=summary_source_hash,
                    generation_mode=generation_mode,
                    research_policy=research_policy,
                    summary_input_hash=input_hash,
                    base_summary_id=base_summary_id,
                    source_manifest=source_manifest,
                    refresh_reason=refresh_reason,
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
            "summary_source_hash": summary_source_hash,
            "summary_input_hash": input_hash,
            "idempotency_key": self.idempotency_key(matter_id, input_hash),
            "status": "pending",
            "generation_mode": generation_mode,
            "research_policy": research_policy,
            "base_summary_id": base_summary_id,
            "source_manifest": source_manifest or {},
            "change_log": [],
            "brief_change_summary": {},
            "refresh_reason": refresh_reason,
            "summary_sections": {},
            "research_results": {},
            "research_manifest": {},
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
        research_manifest: dict[str, Any] | None = None,
        brief_change_summary: dict[str, Any] | None = None,
        source_manifest: dict[str, Any] | None = None,
        change_log: list[dict[str, Any]] | None = None,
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
                    "research_manifest": research_manifest or {},
                    "brief_change_summary": brief_change_summary or {},
                    "warnings": warnings,
                    "model_metadata": model_metadata,
                    "failure_reason": None,
                    "completed_at": now,
                    "updated_at": now,
                    **({"source_manifest": source_manifest} if source_manifest is not None else {}),
                    **({"change_log": change_log} if change_log is not None else {}),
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
        source_snapshot_id: str | None = None,
        summary_source_hash: str | None = None,
        generation_mode: str | None = None,
        research_policy: str | None = None,
        summary_input_hash: str | None = None,
        base_summary_id: str | None = None,
        source_manifest: dict[str, Any] | None = None,
        refresh_reason: str | None = None,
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
            "research_manifest": {},
            "warnings": [],
            "model_metadata": {},
            "change_log": [],
            "brief_change_summary": {},
            "updated_at": now,
        }
        optional_updates = {
            "source_snapshot_id": source_snapshot_id,
            "summary_source_hash": summary_source_hash,
            "generation_mode": generation_mode,
            "research_policy": research_policy,
            "summary_input_hash": summary_input_hash,
            "base_summary_id": base_summary_id,
            "source_manifest": source_manifest,
            "refresh_reason": refresh_reason,
        }
        update.update({key: value for key, value in optional_updates.items() if value is not None})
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
        """Mark older completed summaries stale when the summary source hash changes."""

        self._ensure_indexes()
        now = _now()
        result = self.collection.update_many(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "status": "completed",
                "summary_source_hash": {"$ne": except_source_hash},
            },
            {"$set": {"status": "stale", "stale_at": now, "updated_at": now}},
        )
        return int(result.modified_count or 0)

    def mark_superseded(self, *, business_id: str, summary_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()
        now = _now()
        doc = self.collection.find_one_and_update(
            {"business_id": business_id, "summary_id": summary_id, "status": {"$in": ["pending", "completed"]}},
            {"$set": {"status": "superseded", "superseded_at": now, "updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(doc) if doc else None

    def supersede_pending_for_matter_except_hash(
        self,
        *,
        business_id: str,
        matter_id: str,
        summary_input_hash: str,
    ) -> int:
        self._ensure_indexes()
        now = _now()
        result = self.collection.update_many(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "status": "pending",
                "summary_input_hash": {"$ne": summary_input_hash},
            },
            {
                "$set": {
                    "status": "superseded",
                    "superseded_at": now,
                    "updated_at": now,
                }
            },
        )
        return int(result.modified_count or 0)

    def fail_started_pending_older_than(
        self,
        *,
        business_id: str,
        matter_id: str,
        cutoff: datetime,
        failure_reason: str,
    ) -> int:
        """Fail started pending runs that exceeded the worker timeout envelope."""

        self._ensure_indexes()
        now = _now()
        result = self.collection.update_many(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "status": "pending",
                "started_at": {"$ne": None, "$lt": cutoff},
            },
            {
                "$set": {
                    "status": "failed",
                    "failure_reason": str(failure_reason or "Matter summary worker did not finish")[:600],
                    "completed_at": now,
                    "updated_at": now,
                    "model_metadata.worker_timeout_status": "failed_by_read_repair",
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
        summary_source_hash: str,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        doc = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "summary_source_hash": summary_source_hash,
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

    def patch_legal_intelligence_metadata(
        self,
        *,
        business_id: str,
        summary_id: str,
        legal_intelligence_metadata: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Patch compact async QA metadata without changing summary status."""

        self._ensure_indexes()
        now = _now()
        doc = self.collection.find_one_and_update(
            {"business_id": business_id, "summary_id": summary_id, "status": "completed"},
            {
                "$set": {
                    "model_metadata.legal_intelligence": legal_intelligence_metadata,
                    "updated_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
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
        # New writes always provide `summary_source_hash`, but read-side
        # reconciliation must not take a matter detail page down if a legacy or
        # partially-written summary row is missing it. This is defensive
        # repository normalization, not a second source-hash policy.
        response.setdefault(
            "summary_source_hash",
            response.get("summary_input_hash")
            or response.get("source_snapshot_id")
            or response.get("summary_id")
            or "",
        )
        response.setdefault("summary_input_hash", response.get("summary_source_hash") or "")
        response.setdefault("generation_mode", "initial")
        response.setdefault("research_policy", "bounded_research")
        response.setdefault("base_summary_id", None)
        response.setdefault("source_manifest", {})
        response.setdefault("change_log", [])
        response.setdefault("brief_change_summary", {})
        response.setdefault("refresh_reason", "initial_import")
        response.setdefault("research_manifest", {})
        response.setdefault("superseded_at", None)
        return LegalMatterAISummaryRecord.model_validate(response).model_dump(mode="json")


def _now() -> datetime:
    return datetime.now(timezone.utc)
