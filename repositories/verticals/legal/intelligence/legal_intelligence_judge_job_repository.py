"""Workflow-state repository for async Legal faithfulness judge jobs.

Judge jobs are not observation truth. They are queue/workflow state that lets BS
run the observe-only LLM judge after a summary is already completed. Durable QA
truth remains in `vertical_legal_intelligence_observations`.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger
from shared_layer.repositories import safe_create_index

logger = StructuredLogger.get_logger("business-service.legal.intelligence")

TERMINAL_NON_DEDUPE_STATUSES = {"failed", "skipped"}


class LegalIntelligenceJudgeJobRepository:
    """Stores async judge job state for completed Legal intelligence briefs."""

    COLLECTION_NAME = "vertical_legal_intelligence_judge_jobs"
    RETENTION_DAYS = 14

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
        try:
            self.mongodb.ensure_collection_exists(
                self.COLLECTION_NAME,
                [
                    {"keys": [("job_id", 1)], "unique": True},
                    {"keys": [("summary_id", 1), ("status", 1)], "unique": False},
                    {"keys": [("status", 1), ("queued_at", 1)], "unique": False},
                    {"keys": [("business_id", 1), ("matter_id", 1), ("queued_at", -1)], "unique": False},
                    {"keys": [("expires_at", 1)], "unique": False, "expireAfterSeconds": 0},
                ],
            )
            safe_create_index(
                self.collection,
                [("judge_dedupe_key", 1)],
                name="idx_legal_intelligence_judge_jobs_active_dedupe",
                unique=True,
                partialFilterExpression={"judge_dedupe_key": {"$type": "string"}},
            )
        except Exception as exc:
            logger.warning(
                "Could not create Legal intelligence judge job indexes",
                component="LegalIntelligenceJudgeJobRepository",
                operation="ensure_indexes",
                error_type=type(exc).__name__,
            )
        self._indexes_ready = True

    def create_or_reuse(
        self,
        *,
        business_id: str,
        matter_id: str,
        summary_id: str,
        observation_id: str | None,
        generation_mode: str,
        research_policy: str,
        source_packet_hash: str | None,
        judge_packet: dict[str, Any],
    ) -> tuple[dict[str, Any], bool]:
        """Create one pending job unless this summary already has active judge work."""

        self._ensure_indexes()
        dedupe_key = _active_dedupe_key(summary_id)
        existing = self.collection.find_one({"judge_dedupe_key": dedupe_key}) or self.collection.find_one(
            {"summary_id": summary_id, "status": {"$nin": sorted(TERMINAL_NON_DEDUPE_STATUSES)}}
        )
        if existing:
            return self._clean_doc(existing), False
        now = _now()
        job_id = str(uuid4())
        doc = {
            "_id": job_id,
            "job_id": job_id,
            "business_id": business_id,
            "matter_id": matter_id,
            "summary_id": summary_id,
            "judge_dedupe_key": dedupe_key,
            "observation_id": observation_id,
            "status": "pending",
            "generation_mode": generation_mode,
            "research_policy": research_policy,
            "source_packet_hash": source_packet_hash,
            "judge_packet": judge_packet,
            "attempt_count": 0,
            "queued_at": now,
            "started_at": None,
            "completed_at": None,
            "updated_at": now,
            "expires_at": None,
            "failure_reason": None,
            "skip_reason": None,
        }
        try:
            self.collection.insert_one(doc)
        except DuplicateKeyError:
            replay = self.collection.find_one({"judge_dedupe_key": dedupe_key}) or self.collection.find_one(
                {"summary_id": summary_id, "status": {"$nin": sorted(TERMINAL_NON_DEDUPE_STATUSES)}}
            )
            if replay:
                return self._clean_doc(replay), False
            raise
        return self._clean_doc(doc), True

    def find_by_id(self, *, job_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()
        doc = self.collection.find_one({"job_id": job_id})
        return self._clean_doc(doc) if doc else None

    def mark_started(self, *, job_id: str) -> dict[str, Any] | None:
        return self._transition(job_id=job_id, allowed_statuses={"pending"}, status="started")

    def mark_completed(self, *, job_id: str) -> dict[str, Any] | None:
        return self._transition(job_id=job_id, allowed_statuses={"pending", "started"}, status="completed")

    def mark_failed(self, *, job_id: str, failure_reason: str) -> dict[str, Any] | None:
        return self._transition(
            job_id=job_id,
            allowed_statuses={"pending", "started"},
            status="failed",
            extra={"failure_reason": str(failure_reason or "Judge job failed")[:600]},
        )

    def mark_skipped(self, *, job_id: str, skip_reason: str) -> dict[str, Any] | None:
        return self._transition(
            job_id=job_id,
            allowed_statuses={"pending", "started"},
            status="skipped",
            extra={"skip_reason": str(skip_reason or "Judge job skipped")[:300]},
        )

    def _transition(
        self,
        *,
        job_id: str,
        allowed_statuses: set[str],
        status: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        now = _now()
        set_doc: dict[str, Any] = {"status": status, "updated_at": now, **(extra or {})}
        if status == "started":
            set_doc["started_at"] = now
            set_doc["attempt_count"] = 1
        if status in {"completed", "failed", "skipped"}:
            set_doc["completed_at"] = now
            set_doc["expires_at"] = now + timedelta(days=self.RETENTION_DAYS)
        if status in TERMINAL_NON_DEDUPE_STATUSES:
            # Failed/skipped jobs are workflow attempts, not durable judge truth.
            # Releasing the active key lets a future explicit retry create a new
            # job while the unique active key still blocks concurrent duplicates.
            set_doc["judge_dedupe_key"] = f"terminal:{job_id}"
        doc = self.collection.find_one_and_update(
            {"job_id": job_id, "status": {"$in": sorted(allowed_statuses)}},
            {"$set": set_doc},
            return_document=ReturnDocument.AFTER,
        )
        return self._clean_doc(doc) if doc else None

    @staticmethod
    def _clean_doc(doc: dict[str, Any]) -> dict[str, Any]:
        clean = dict(doc)
        clean.pop("_id", None)
        return clean

    def hard_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        """Delete workflow-state judge jobs when a matter is hard-deleted."""

        self._ensure_indexes()
        result = self.collection.delete_many({"business_id": business_id, "matter_id": matter_id})
        return int(result.deleted_count or 0)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _active_dedupe_key(summary_id: str) -> str:
    return f"summary:{summary_id}"
