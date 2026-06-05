"""Persistence boundary for Legal AI extraction runs.

Extraction runs are workflow state for candidate review, not permanent evidence.
Terminal rows get an expiry timestamp so pre-prod experimentation does not leave
unbounded run history in Mongo.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

from models.verticals.legal import AIExtractionRun

logger = StructuredLogger.get_logger("business-service.legal.extraction")


class LegalAIExtractionRunRepository:
    """Stores AI extraction attempts before candidates are accepted into matter state."""

    COLLECTION_NAME = "vertical_legal_ai_extraction_runs"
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
        self._drop_legacy_global_idempotency_index()
        self.mongodb.ensure_collection_exists(
            self.COLLECTION_NAME,
            [
                {"keys": [("business_id", 1), ("idempotency_key", 1)], "unique": True},
                {
                    "keys": [("business_id", 1), ("matter_id", 1), ("status", 1)],
                    "unique": False,
                },
                {"keys": [("business_id", 1), ("created_at", -1)], "unique": False},
                {
                    "keys": [
                        ("business_id", 1),
                        ("matter_id", 1),
                        ("tool_slug", 1),
                        ("document_scope_key", 1),
                        ("started_at", -1),
                    ],
                    "unique": False,
                },
                {
                    "keys": [
                        ("business_id", 1),
                        ("matter_id", 1),
                        ("workflow_kind", 1),
                        ("source_scope_key", 1),
                        ("started_at", -1),
                    ],
                    "unique": False,
                },
                {"keys": [("expires_at", 1)], "unique": False, "expireAfterSeconds": 0},
            ],
        )
        self._indexes_ready = True

    def _drop_legacy_global_idempotency_index(self) -> None:
        try:
            if self.COLLECTION_NAME not in self.mongodb.db.list_collection_names():
                return
            for index in self.collection.list_indexes():
                key = dict(index.get("key") or {})
                if key == {"idempotency_key": 1} and index.get("unique"):
                    self.collection.drop_index(index["name"])
                    logger.info(
                        "Dropped legacy global extraction idempotency index",
                        component="LegalAIExtractionRunRepository",
                        operation="drop_legacy_idempotency_index",
                    )
        except Exception as exc:
            logger.warning(
                "Could not inspect legacy extraction idempotency index",
                component="LegalAIExtractionRunRepository",
                operation="drop_legacy_idempotency_index",
                error_type=type(exc).__name__,
            )

    def create_or_get(
        self,
        *,
        business_id: str,
        matter_id: str,
        tool_slug: str,
        document_ids: list[str],
        idempotency_key: str,
        token_budget: int,
    ) -> tuple[dict[str, Any], bool]:
        """Create a pending run or return the existing idempotent run."""

        self._ensure_indexes()
        existing = self.find_by_idempotency_key(business_id, idempotency_key)
        if existing:
            return existing, False

        document_ids = self._normalize_document_ids(document_ids)
        document_scope_key = self.document_scope_key(document_ids)
        previous = self.find_latest_for_scope(
            business_id=business_id,
            matter_id=matter_id,
            tool_slug=tool_slug,
            document_ids=document_ids,
        )

        now = datetime.now(timezone.utc)
        run_id = str(uuid4())
        doc = {
            "_id": run_id,
            "run_id": run_id,
            "business_id": business_id,
            "matter_id": matter_id,
            "tool_slug": tool_slug,
            "document_ids": document_ids,
            "document_scope_key": document_scope_key,
            "idempotency_key": idempotency_key,
            "token_budget": token_budget,
            "actual_tokens": None,
            "cost_units": None,
            "status": "pending",
            "supersedes_run_id": previous.get("run_id") if previous else None,
            "candidates_produced": 0,
            "candidates_accepted": 0,
            "candidates_dismissed": 0,
            "degradation_level": "none",
            "degraded_reason": None,
            "started_at": now,
            "created_at": now,
            "completed_at": None,
            "expires_at": None,
        }
        try:
            self.collection.insert_one(doc)
        except DuplicateKeyError:
            replay = self.find_by_idempotency_key(business_id, idempotency_key)
            if replay:
                return replay, False
            raise
        return self._to_response_doc(doc), True

    def create_or_get_matter_source_run(
        self,
        *,
        business_id: str,
        matter_id: str,
        tool_slug: str,
        workflow_kind: str,
        source_scope_key: str,
        source_packet_hash: str,
        source_manifest: dict[str, Any],
        covered_manifest: dict[str, Any],
        source_coverage: dict[str, Any],
        document_ids: list[str],
        idempotency_key: str,
        token_budget: int,
        plan_code: str | None = None,
        requested_by: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Create or replay a pending run anchored to a matter source packet."""

        self._ensure_indexes()
        existing = self.find_by_idempotency_key(business_id, idempotency_key)
        if existing:
            return existing, False

        document_ids = self._normalize_document_ids(document_ids)
        previous = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "tool_slug": tool_slug,
                "workflow_kind": workflow_kind,
                "source_scope_key": source_scope_key,
                "status": {"$ne": "superseded"},
            },
            sort=[("started_at", -1)],
        )

        now = datetime.now(timezone.utc)
        run_id = str(uuid4())
        doc = {
            "_id": run_id,
            "run_id": run_id,
            "business_id": business_id,
            "matter_id": matter_id,
            "tool_slug": tool_slug,
            "workflow_kind": workflow_kind,
            "document_ids": document_ids,
            "document_scope_key": self.document_scope_key(document_ids),
            "source_scope_key": source_scope_key,
            "source_packet_hash": source_packet_hash,
            "source_manifest": source_manifest or {},
            "covered_manifest": covered_manifest or {},
            "source_coverage": source_coverage or {},
            "idempotency_key": idempotency_key,
            "requested_by": requested_by,
            "plan_code": plan_code,
            "token_budget": token_budget,
            "actual_tokens": None,
            "cost_units": None,
            "status": "pending",
            "supersedes_run_id": previous.get("run_id") if previous else None,
            "candidates_produced": 0,
            "candidates_accepted": 0,
            "candidates_dismissed": 0,
            "candidates_created": 0,
            "candidates_updated": 0,
            "candidates_linked_to_existing": 0,
            "candidates_downgraded": 0,
            "candidates_rejected": 0,
            "degradation_level": "none",
            "degraded_reason": None,
            "queued_at": None,
            "started_at": now,
            "created_at": now,
            "completed_at": None,
            "expires_at": None,
        }
        try:
            self.collection.insert_one(doc)
        except DuplicateKeyError:
            replay = self.find_by_idempotency_key(business_id, idempotency_key)
            if replay:
                return replay, False
            raise
        return self._to_response_doc(doc), True

    def find_by_id(self, *, business_id: str, run_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()
        doc = self.collection.find_one({"business_id": business_id, "run_id": run_id})
        return self._to_response_doc(doc) if doc else None

    def find_latest_for_workflow(
        self,
        *,
        business_id: str,
        matter_id: str,
        workflow_kind: str,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        doc = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "workflow_kind": workflow_kind,
            },
            sort=[("started_at", -1)],
        )
        return self._to_response_doc(doc) if doc else None

    def mark_queued(self, *, business_id: str, run_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()
        result = self.collection.find_one_and_update(
            {"business_id": business_id, "run_id": run_id, "status": "pending"},
            {
                "$set": {
                    "status": "queued",
                    "queued_at": datetime.now(timezone.utc),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(result) if result else self.find_by_id(business_id=business_id, run_id=run_id)

    def mark_started(self, *, business_id: str, run_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()
        result = self.collection.find_one_and_update(
            {"business_id": business_id, "run_id": run_id, "status": {"$in": ["pending", "queued"]}},
            {
                "$set": {
                    "status": "started",
                    "started_at": datetime.now(timezone.utc),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(result) if result else None

    def find_by_idempotency_key(
        self,
        business_id: str,
        idempotency_key: str,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        doc = self.collection.find_one(
            {
                "business_id": business_id,
                "idempotency_key": idempotency_key,
            }
        )
        return self._to_response_doc(doc) if doc else None

    def find_latest_for_scope(
        self,
        *,
        business_id: str,
        matter_id: str,
        tool_slug: str,
        document_ids: list[str],
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        doc = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "tool_slug": tool_slug,
                "document_scope_key": self.document_scope_key(document_ids),
                "status": {"$ne": "superseded"},
            },
            sort=[("started_at", -1)],
        )
        return self._to_response_doc(doc) if doc else None

    def mark_superseded(self, *, business_id: str, run_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()
        result = self.collection.find_one_and_update(
            {"business_id": business_id, "run_id": run_id, "status": {"$ne": "superseded"}},
            {
                "$set": {
                    "status": "superseded",
                    "completed_at": datetime.now(timezone.utc),
                    "expires_at": self._terminal_expires_at(),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(result) if result else self.find_by_id(business_id=business_id, run_id=run_id)

    def mark_completed(
        self,
        *,
        business_id: str,
        run_id: str,
        status: str,
        actual_tokens: int | None,
        cost_units: int | None,
        candidates_produced: int,
        candidates_accepted: int,
        candidates_dismissed: int,
        degradation_level: str = "none",
        degraded_reason: str | None = None,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        result = self.collection.find_one_and_update(
            {"business_id": business_id, "run_id": run_id, "status": "started"},
            {
                "$set": {
                    "status": status,
                    "actual_tokens": actual_tokens,
                    "cost_units": cost_units,
                    "candidates_produced": candidates_produced,
                    "candidates_accepted": candidates_accepted,
                    "candidates_dismissed": candidates_dismissed,
                    "degradation_level": degradation_level,
                    "degraded_reason": degraded_reason,
                    "completed_at": datetime.now(timezone.utc),
                    "expires_at": self._terminal_expires_at(),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(result) if result else self.find_by_id(business_id=business_id, run_id=run_id)

    def mark_obligation_review_completed(
        self,
        *,
        business_id: str,
        run_id: str,
        status: str,
        actual_tokens: int | None,
        candidates_produced: int,
        candidates_created: int,
        candidates_updated: int,
        candidates_linked_to_existing: int,
        candidates_downgraded: int,
        candidates_rejected: int,
        degradation_level: str = "none",
        degraded_reason: str | None = None,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        result = self.collection.find_one_and_update(
            {"business_id": business_id, "run_id": run_id, "status": "started"},
            {
                "$set": {
                    "status": status,
                    "actual_tokens": actual_tokens,
                    "candidates_produced": candidates_produced,
                    "candidates_created": candidates_created,
                    "candidates_updated": candidates_updated,
                    "candidates_linked_to_existing": candidates_linked_to_existing,
                    "candidates_downgraded": candidates_downgraded,
                    "candidates_rejected": candidates_rejected,
                    "degradation_level": degradation_level,
                    "degraded_reason": degraded_reason,
                    "completed_at": datetime.now(timezone.utc),
                    "expires_at": self._terminal_expires_at(),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(result) if result else self.find_by_id(business_id=business_id, run_id=run_id)

    def mark_failed(
        self,
        *,
        business_id: str,
        run_id: str,
        degraded_reason: str,
        degradation_level: str = "full",
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        result = self.collection.find_one_and_update(
            {"business_id": business_id, "run_id": run_id, "status": {"$in": ["pending", "queued", "started"]}},
            {
                "$set": {
                    "status": "failed",
                    "degradation_level": degradation_level,
                    "degraded_reason": degraded_reason,
                    "completed_at": datetime.now(timezone.utc),
                    "expires_at": self._terminal_expires_at(),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(result) if result else self.find_by_id(business_id=business_id, run_id=run_id)

    def document_scope_key(self, document_ids: list[str]) -> str:
        normalized = self._normalize_document_ids(document_ids)
        joined = "\n".join(normalized)
        return hashlib.sha256(joined.encode("utf-8")).hexdigest()

    def _normalize_document_ids(self, document_ids: list[str]) -> list[str]:
        return sorted({str(document_id).strip() for document_id in document_ids if str(document_id).strip()})

    def _to_response_doc(self, doc: dict[str, Any]) -> dict[str, Any]:
        response = dict(doc)
        response.pop("_id", None)
        response.pop("document_scope_key", None)
        response.pop("created_at", None)
        response.pop("expires_at", None)
        try:
            base = AIExtractionRun.model_validate(response).model_dump(mode="json")
        except Exception:
            base = {
                key: response.get(key)
                for key in (
                    "run_id",
                    "matter_id",
                    "business_id",
                    "tool_slug",
                    "document_ids",
                    "idempotency_key",
                    "plan_code",
                    "token_budget",
                    "actual_tokens",
                    "cost_units",
                    "status",
                    "supersedes_run_id",
                    "candidates_produced",
                    "candidates_accepted",
                    "candidates_dismissed",
                    "degradation_level",
                    "degraded_reason",
                    "started_at",
                    "completed_at",
                )
                if key in response
            }
        for key in (
            "workflow_kind",
            "source_scope_key",
            "source_packet_hash",
            "source_manifest",
            "covered_manifest",
            "source_coverage",
            "queued_at",
            "candidates_created",
            "candidates_updated",
            "candidates_linked_to_existing",
            "candidates_downgraded",
            "candidates_rejected",
            "requested_by",
            "plan_code",
        ):
            if key in response:
                base[key] = response.get(key)
        return base

    def _terminal_expires_at(self) -> datetime:
        return datetime.now(timezone.utc) + timedelta(days=self.RETENTION_DAYS)
