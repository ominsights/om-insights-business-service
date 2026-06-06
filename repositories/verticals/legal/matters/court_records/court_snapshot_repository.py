"""MongoDB repository for Legal court source snapshots.

Snapshots are the durable provider evidence behind CNR import, court refresh,
readiness source views, and AI context. They intentionally store raw court
payloads separately from the lean `court_record_facts` projection so change
detection can compare court source truth without being distorted by normalizer
policy changes.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter


class LegalCourtSnapshotRepository:
    """Persistence boundary for bounded Legal court source snapshots."""

    COLLECTION_NAME = "vertical_legal_court_snapshots"
    RETENTION_DAYS = 90
    RETENTION_EPHEMERAL_PREVIEW = "ephemeral_preview"
    RETENTION_ACTIVE_SOURCE = "active_matter_source"
    RETENTION_COMPACTED_SOURCE = "compacted_matter_source"
    RETENTION_DELETED_TOMBSTONE = "deleted_matter_tombstone"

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
        if not getattr(self.mongodb, "auto_create_indexes", True):
            self._indexes_ready = True
            return
        self.mongodb.ensure_collection_exists(
            self.COLLECTION_NAME,
            [
                {"keys": [("snapshot_id", 1)], "unique": True},
                {"keys": [("business_id", 1), ("created_at", -1)], "unique": False},
                {"keys": [("business_id", 1), ("matter_id", 1)], "unique": False},
                {
                    "keys": [
                        ("business_id", 1),
                        ("matter_id", 1),
                        ("retention_state", 1),
                        ("is_active", 1),
                        ("created_at", -1),
                    ],
                    "unique": False,
                },
                {
                    "keys": [
                        ("business_id", 1),
                        ("request_kind", 1),
                        ("normalized_payload.cnr_number", 1),
                        ("created_at", -1),
                    ],
                    "unique": False,
                },
                {
                    "keys": [
                        ("business_id", 1),
                        ("request_kind", 1),
                        ("normalized_payload.court_record_facts.cnr_number", 1),
                        ("created_at", -1),
                    ],
                    "unique": False,
                },
            ],
        )
        self._ensure_retention_metadata_index()
        self._indexes_ready = True

    def _ensure_retention_metadata_index(self) -> None:
        for index in self.collection.list_indexes():
            if list(index.get("key", {}).items()) == [("expires_at", 1)] and index.get("expireAfterSeconds") != 0:
                self.collection.drop_index(index["name"])
        self.collection.create_index([("expires_at", 1)], name="expires_at_1", expireAfterSeconds=0)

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
        matter_id: str | None = None,
        status: str = "previewed",
        provider_transport: dict[str, Any] | None = None,
        quality: dict[str, Any] | None = None,
        source_index: dict[str, Any] | None = None,
        raw_payload_hash: str | None = None,
        source_view_version: str | None = None,
        source_view_hash: str | None = None,
        source_diff_summary: dict[str, Any] | None = None,
        retention_state: str | None = None,
        snapshot_id: str | None = None,
    ) -> dict[str, Any]:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        snapshot_id = snapshot_id or str(uuid4())
        retention_state = retention_state or (
            self.RETENTION_ACTIVE_SOURCE if matter_id else self.RETENTION_EPHEMERAL_PREVIEW
        )
        expires_at = self._initial_expires_at(retention_state, now)
        source_index = self._with_source_index_snapshot_metadata(
            source_index or {},
            snapshot_id=snapshot_id,
            retained_until=expires_at,
            raw_payload_retained=raw_payload is not None,
        )
        doc = {
            "_id": snapshot_id,
            "snapshot_id": snapshot_id,
            "business_id": business_id,
            "matter_id": matter_id,
            "provider": provider,
            "provider_request_id": provider_request_id,
            "request_kind": request_kind,
            "request_hash": request_hash,
            "raw_payload": raw_payload,
            "raw_payload_hash": raw_payload_hash,
            "source_view_version": source_view_version,
            "source_view_hash": source_view_hash,
            "source_diff_summary": source_diff_summary or {},
            "normalized_payload": normalized_payload,
            "provider_transport": provider_transport or {},
            "quality": quality or {},
            "source_index": source_index,
            "warnings": warnings,
            "status": status,
            "retention_state": retention_state,
            "compacted_at": None,
            "redacted": True,
            "stored": True,
            "is_active": True,
            "created_at": now,
            "updated_at": now,
            "expires_at": expires_at,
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
            query["$or"] = self._not_expired_clause()

        doc = self.collection.find_one(query)
        if not doc:
            return None
        return self._to_public_doc(doc)

    def find_latest_import_refresh_by_cnr(
        self,
        business_id: str,
        cnr_number: str,
    ) -> dict[str, Any] | None:
        """Return the newest active CNR import-refresh snapshot for resume."""
        self._ensure_indexes()

        doc = self.collection.find_one(
            {
                "business_id": business_id,
                "request_kind": "import_refresh_request",
                "normalized_payload.cnr_number": cnr_number,
                "is_active": True,
                "$or": self._not_expired_clause(),
            },
            sort=[("created_at", -1)],
        )
        return self._to_public_doc(doc) if doc else None

    def find_latest_import_preview_by_cnr(
        self,
        business_id: str,
        cnr_number: str,
    ) -> dict[str, Any] | None:
        """Return the newest active source-settled CNR import preview."""
        self._ensure_indexes()

        doc = self.collection.find_one(
            {
                "business_id": business_id,
                "request_kind": "import_cnr_preview",
                "normalized_payload.cnr_number": cnr_number,
                "provider_transport.import_freshness": "source_settled",
                "is_active": True,
                "$or": self._not_expired_clause(),
            },
            sort=[("created_at", -1)],
        )
        return self._to_public_doc(doc) if doc else None

    def update_provider_freshness(
        self,
        business_id: str,
        snapshot_id: str,
        provider_freshness: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Patch provider refresh diagnostics without rewriting raw evidence."""
        self._ensure_indexes()

        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "snapshot_id": snapshot_id,
                "is_active": True,
            },
            {
                "$set": {
                    "provider_transport.provider_freshness": provider_freshness,
                    "updated_at": datetime.now(timezone.utc),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_public_doc(result)

    def mark_confirmed(
        self,
        business_id: str,
        snapshot_id: str,
        matter_id: str,
        *,
        source_index: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        query = {
            "business_id": business_id,
            "snapshot_id": snapshot_id,
            "is_active": True,
            "$or": self._not_expired_clause(),
        }
        existing = self.collection.find_one(query)
        update_fields: dict[str, Any] = {
            "matter_id": matter_id,
            "status": "confirmed",
            "retention_state": self.RETENTION_ACTIVE_SOURCE,
            "expires_at": None,
            "compacted_at": None,
            "updated_at": datetime.now(timezone.utc),
        }
        existing_source_index = (
            existing.get("source_index") if isinstance((existing or {}).get("source_index"), dict) else {}
        )
        next_source_index = source_index if source_index is not None else existing_source_index
        if existing and next_source_index:
            update_fields["source_index"] = self._with_source_index_snapshot_metadata(
                next_source_index,
                snapshot_id=snapshot_id,
                retained_until=None,
                raw_payload_retained=existing.get("raw_payload") is not None,
            )

        result = self.collection.find_one_and_update(
            query,
            {"$set": update_fields},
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
                    "retention_state": self.RETENTION_DELETED_TOMBSTONE,
                    "expires_at": now + timedelta(days=self.RETENTION_DAYS),
                    "updated_at": now,
                    "deleted_at": now,
                }
            },
        )
        return result.modified_count

    def hard_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        """Hard-delete all court source snapshots for a matter."""
        result = self.collection.delete_many({"business_id": business_id, "matter_id": matter_id})
        return result.deleted_count

    def compact_active_matter_snapshots(
        self,
        *,
        business_id: str,
        matter_id: str,
        keep_snapshot_ids: set[str] | list[str] | tuple[str, ...] | None = None,
        keep_latest_full: int = 2,
    ) -> int:
        """Drop raw blobs beyond the bounded active-matter evidence window.

        Keep at most `keep_latest_full` full raw payloads in total, counting
        explicitly protected snapshot ids first. For normal refresh this means
        the new baseline and the previous baseline tell the whole diff story;
        older snapshots remain auditable through hashes, summaries, and durable
        change signals without carrying large raw blobs forever.
        """

        self._ensure_indexes()
        keep_ids = {str(item) for item in (keep_snapshot_ids or []) if str(item or "").strip()}
        cursor = self.collection.find(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "is_active": True,
                "raw_payload": {"$ne": None},
                "retention_state": self.RETENTION_ACTIVE_SOURCE,
            },
            {"snapshot_id": 1, "source_index": 1},
        ).sort([("created_at", -1)])
        kept_full = set()
        compact_docs: list[dict[str, Any]] = []
        for doc in cursor:
            snapshot_id = str(doc.get("snapshot_id") or "")
            if snapshot_id in keep_ids:
                kept_full.add(snapshot_id)
                continue
            if len(kept_full) < max(keep_latest_full, 0):
                kept_full.add(snapshot_id)
                continue
            compact_docs.append(doc)
        if not compact_docs:
            return 0
        now = datetime.now(timezone.utc)
        compacted = 0
        for doc in compact_docs:
            snapshot_id = str(doc.get("snapshot_id") or "")
            update_fields: dict[str, Any] = {
                "raw_payload": None,
                "retention_state": self.RETENTION_COMPACTED_SOURCE,
                "compacted_at": now,
                "updated_at": now,
            }
            source_index = doc.get("source_index")
            if isinstance(source_index, dict) and source_index:
                update_fields["source_index"] = self._with_source_index_snapshot_metadata(
                    source_index,
                    snapshot_id=snapshot_id,
                    retained_until=None,
                    raw_payload_retained=False,
                )
            result = self.collection.update_one(
                {
                    "business_id": business_id,
                    "matter_id": matter_id,
                    "snapshot_id": snapshot_id,
                    "is_active": True,
                },
                {"$set": update_fields},
            )
            compacted += result.modified_count
        return compacted

    def _to_public_doc(self, doc: dict[str, Any]) -> dict[str, Any]:
        response = dict(doc)
        response.pop("_id", None)
        return response

    def _with_source_index_snapshot_metadata(
        self,
        source_index: dict[str, Any],
        *,
        snapshot_id: str,
        retained_until: datetime | None,
        raw_payload_retained: bool,
    ) -> dict[str, Any]:
        if not isinstance(source_index, dict):
            return {}
        retained_until_value = retained_until.isoformat() if retained_until else None
        next_index: dict[str, Any] = {}
        for source_ref, entry in source_index.items():
            if not isinstance(entry, dict):
                continue
            metadata = {
                **entry,
                "snapshot_id": snapshot_id,
                "raw_payload_retained": raw_payload_retained,
            }
            metadata.pop("retained_until", None)
            if retained_until_value:
                metadata["retained_until"] = retained_until_value
            next_index[str(source_ref)] = metadata
        return next_index

    def _initial_expires_at(self, retention_state: str, now: datetime) -> datetime | None:
        if retention_state in {self.RETENTION_EPHEMERAL_PREVIEW, self.RETENTION_DELETED_TOMBSTONE}:
            return now + timedelta(days=self.RETENTION_DAYS)
        return None

    def _not_expired_clause(self) -> list[dict[str, Any]]:
        return [
            {"expires_at": {"$exists": False}},
            {"expires_at": None},
            {"expires_at": {"$gt": datetime.now(timezone.utc)}},
        ]
