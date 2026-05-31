"""Persistence boundary for Legal intelligence rules and observations.

Business Service owns these collections because they are product QA governance
state. They are not Context Engine telemetry and not MCP tool execution logs.
Observations remain observe-only until a human-reviewed process promotes a
pattern into a Mongo rule, curated packet change, or normalizer/source-view
fixture.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service.legal.intelligence")


class LegalIntelligenceRepository:
    """Stores Legal-owned rule overrides and learning-loop observations."""

    RULES_COLLECTION = "vertical_legal_intelligence_rules"
    OBSERVATIONS_COLLECTION = "vertical_legal_intelligence_observations"

    def __init__(self, mongodb: MongoDBAdapter):
        self.mongodb = mongodb
        self._indexes_ready = False

    @property
    def rules_collection(self):
        return self.mongodb.db[self.RULES_COLLECTION]

    @property
    def observations_collection(self):
        return self.mongodb.db[self.OBSERVATIONS_COLLECTION]

    def _ensure_indexes(self) -> None:
        if self._indexes_ready:
            return
        if not getattr(self.mongodb, "auto_create_indexes", True):
            self._indexes_ready = True
            return
        try:
            self.mongodb.ensure_collection_exists(
                self.RULES_COLLECTION,
                [
                    {"keys": [("rule_id", 1)], "unique": True},
                    {"keys": [("status", 1), ("disabled", 1)], "unique": False},
                    {"keys": [("updated_at", -1)], "unique": False},
                ],
            )
            self.mongodb.ensure_collection_exists(
                self.OBSERVATIONS_COLLECTION,
                [
                    {"keys": [("business_id", 1), ("matter_id", 1), ("created_at", -1)], "unique": False},
                    {"keys": [("summary_id", 1), ("workflow", 1)], "unique": False},
                    {"keys": [("review_status", 1), ("created_at", -1)], "unique": False},
                    {"keys": [("judge_verdict", 1), ("created_at", -1)], "unique": False},
                    {"keys": [("rule_hits.rule_id", 1), ("created_at", -1)], "unique": False},
                ],
            )
        except Exception as exc:
            logger.warning(
                "Could not create Legal intelligence indexes",
                component="LegalIntelligenceRepository",
                operation="ensure_indexes",
                error_type=type(exc).__name__,
            )
        self._indexes_ready = True

    def list_rule_overrides(self) -> list[dict[str, Any]]:
        self._ensure_indexes()
        return [self._clean_doc(doc) for doc in self.rules_collection.find({})]

    def record_observation(
        self,
        *,
        business_id: str,
        matter_id: str,
        workflow: str,
        summary_id: str | None,
        classification: dict[str, Any],
        validation_result: dict[str, Any],
        rule_hits: list[dict[str, Any]],
        source_coverage: dict[str, Any],
        source_packet_hash: str | None = None,
        generation_mode: str = "initial",
        research_policy: str = "bounded_research",
        deterministic_findings: list[dict[str, Any]] | None = None,
        judge_findings: list[dict[str, Any]] | None = None,
        judge_verdict: str | None = None,
        judge_metadata: dict[str, Any] | None = None,
        candidate_rules: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        self._ensure_indexes()
        now = datetime.now(timezone.utc)
        observation_id = str(uuid4())
        doc = {
            "_id": observation_id,
            "observation_id": observation_id,
            "business_id": business_id,
            "matter_id": matter_id,
            "summary_id": summary_id,
            "workflow": workflow,
            "source_packet_hash": source_packet_hash,
            "generation_mode": generation_mode,
            "research_policy": research_policy,
            "classification": classification or {},
            "deterministic_findings": deterministic_findings or [],
            "judge_findings": judge_findings or [],
            "judge_verdict": judge_verdict,
            "judge_metadata": judge_metadata or {},
            "validation_result": validation_result or {},
            "rule_hits": rule_hits or [],
            "source_coverage": source_coverage or {},
            "candidate_rules": candidate_rules or [],
            "review_status": "unreviewed",
            "created_at": now,
            "reviewed_at": None,
            "reviewed_by": None,
        }
        self.observations_collection.insert_one(doc)
        return self._clean_doc(doc)

    def patch_observation_judge_result(
        self,
        *,
        observation_id: str,
        judge_findings: list[dict[str, Any]],
        judge_verdict: str | None,
        judge_metadata: dict[str, Any] | None = None,
        candidate_rules: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        """Attach async judge findings to an existing observe-only record."""

        self._ensure_indexes()
        update: dict[str, Any] = {
            "judge_findings": judge_findings or [],
            "judge_verdict": judge_verdict,
            "judge_metadata": judge_metadata or {},
        }
        if candidate_rules is not None:
            update["candidate_rules"] = candidate_rules
        doc = self.observations_collection.find_one_and_update(
            {"observation_id": observation_id},
            {"$set": update},
            return_document=ReturnDocument.AFTER,
        )
        return self._clean_doc(doc) if doc else None

    def hard_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        """Delete observe-only QA rows for a hard-deleted pre-prod matter."""

        self._ensure_indexes()
        result = self.observations_collection.delete_many({"business_id": business_id, "matter_id": matter_id})
        return int(result.deleted_count or 0)

    def _clean_doc(self, doc: dict[str, Any]) -> dict[str, Any]:
        clean = dict(doc)
        clean.pop("_id", None)
        return clean
