"""Persistence boundary for Legal matter source fingerprints."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter

from models.verticals.legal import MatterSourceLedgerEntry


class MatterSourceLedgerRepository:
    """Tracks matter source fingerprints for summary deltas and future workflows."""

    COLLECTION_NAME = "vertical_legal_matter_source_ledger"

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
                {"keys": [("business_id", 1), ("matter_id", 1), ("linked_at", -1)], "unique": False},
                {
                    "keys": [
                        ("business_id", 1),
                        ("matter_id", 1),
                        ("source_type", 1),
                        ("source_id", 1),
                    ],
                    "unique": True,
                },
                {"keys": [("business_id", 1), ("matter_id", 1), ("updated_at", -1)], "unique": False},
            ],
        )
        self._indexes_ready = True

    def upsert_entry(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_type: str,
        source_id: str,
        source_hash: str,
        change_relevant_hash: str | None = None,
        content_hash: str | None = None,
        context_hash: str | None = None,
        processing_hash: str | None = None,
        display_hash: str | None = None,
        fingerprint_version: str | None = None,
        source_role: str | None = None,
        title: str | None = None,
        metadata: dict[str, Any] | None = None,
        linked_at: datetime | str | None = None,
        updated_at: datetime | str | None = None,
        deleted_at: datetime | str | None = None,
    ) -> dict[str, Any]:
        self._ensure_indexes()
        now = _now()
        effective_linked_at = _to_utc_iso_string(linked_at or now)
        effective_updated_at = _to_utc_iso_string(updated_at or now)
        effective_deleted_at = _to_utc_iso_string(deleted_at)
        metadata_value = metadata or {}
        query = {
            "business_id": business_id,
            "matter_id": matter_id,
            "source_type": source_type,
            "source_id": source_id,
        }
        existing = self.collection.find_one(query)
        if existing and self._is_noop_upsert(
            existing,
            source_hash=source_hash,
            change_relevant_hash=change_relevant_hash,
            content_hash=content_hash,
            context_hash=context_hash,
            processing_hash=processing_hash,
            display_hash=display_hash,
            fingerprint_version=fingerprint_version,
            source_role=source_role,
            title=title,
            metadata=metadata_value,
            deleted_at=effective_deleted_at,
        ):
            return self._to_response_doc(existing)
        update = {
            "$set": {
                "source_role": source_role,
                "title": title,
                "source_hash": source_hash,
                "change_relevant_hash": change_relevant_hash,
                "content_hash": content_hash,
                "context_hash": context_hash,
                "processing_hash": processing_hash,
                "display_hash": display_hash,
                "fingerprint_version": fingerprint_version,
                "updated_at": effective_updated_at,
                "deleted_at": effective_deleted_at,
                "metadata": metadata_value,
            },
            "$setOnInsert": {
                "_id": str(uuid4()),
                "ledger_entry_id": str(uuid4()),
                "business_id": business_id,
                "matter_id": matter_id,
                "source_type": source_type,
                "source_id": source_id,
                "linked_at": effective_linked_at,
            },
        }
        doc = self.collection.find_one_and_update(
            query,
            update,
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(doc)

    def list_for_matter(self, *, business_id: str, matter_id: str) -> list[dict[str, Any]]:
        self._ensure_indexes()
        docs = list(
            self.collection.find(
                {"business_id": business_id, "matter_id": matter_id, "deleted_at": None}
            )
        )
        docs.sort(key=lambda doc: _timestamp_sort_key(doc.get("updated_at")), reverse=True)
        return [self._to_response_doc(doc) for doc in docs]

    def mark_deleted(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_type: str,
        source_id: str,
    ) -> dict[str, Any] | None:
        """Soft-delete one source entry when it is no longer linked to the matter."""

        self._ensure_indexes()
        now = _to_utc_iso_string(_now())
        doc = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "source_type": source_type,
                "source_id": source_id,
                "deleted_at": None,
            },
            {"$set": {"deleted_at": now, "updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(doc) if doc else None

    def mark_missing_sources_deleted(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_type: str,
        active_source_ids: list[str],
    ) -> int:
        """Soft-delete active ledger entries absent from the current matter source set."""

        self._ensure_indexes()
        now = _to_utc_iso_string(_now())
        normalized_ids = [source_id for source_id in dict.fromkeys(active_source_ids) if source_id]
        result = self.collection.update_many(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "source_type": source_type,
                "source_id": {"$nin": normalized_ids},
                "deleted_at": None,
            },
            {"$set": {"deleted_at": now, "updated_at": now}},
        )
        return int(result.modified_count or 0)

    def hard_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        """Delete ledger rows for a hard-deleted matter."""

        self._ensure_indexes()
        result = self.collection.delete_many({"business_id": business_id, "matter_id": matter_id})
        return int(result.deleted_count or 0)

    def _to_response_doc(self, doc: dict[str, Any]) -> dict[str, Any]:
        response = dict(doc)
        response.pop("_id", None)
        return MatterSourceLedgerEntry.model_validate(response).model_dump(mode="json")

    @staticmethod
    def _is_noop_upsert(
        existing: dict[str, Any],
        *,
        source_hash: str,
        change_relevant_hash: str | None,
        content_hash: str | None,
        context_hash: str | None,
        processing_hash: str | None,
        display_hash: str | None,
        fingerprint_version: str | None,
        source_role: str | None,
        title: str | None,
        metadata: dict[str, Any],
        deleted_at: str | None,
    ) -> bool:
        return (
            existing.get("source_hash") == source_hash
            and existing.get("change_relevant_hash") == change_relevant_hash
            and existing.get("content_hash") == content_hash
            and existing.get("context_hash") == context_hash
            and existing.get("processing_hash") == processing_hash
            and existing.get("display_hash") == display_hash
            and existing.get("fingerprint_version") == fingerprint_version
            and existing.get("source_role") == source_role
            and existing.get("title") == title
            and (existing.get("metadata") or {}) == metadata
            and existing.get("deleted_at") == deleted_at
        )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _to_utc_iso_string(value: datetime | date | str | None) -> str | None:
    if value is None:
        return None
    parsed = _parse_timestamp(value)
    if parsed:
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    text = str(value).strip()
    return text or None


def _timestamp_sort_key(value: Any) -> datetime:
    return _parse_timestamp(value) or datetime.min.replace(tzinfo=timezone.utc)


def _parse_timestamp(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        candidate = value
    elif isinstance(value, date):
        candidate = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    else:
        text = str(value).strip()
        if not text:
            return None
        normalized = text.replace("Z", "+00:00")
        try:
            candidate = datetime.fromisoformat(normalized)
        except ValueError:
            try:
                parsed_date = date.fromisoformat(text)
            except ValueError:
                return None
            candidate = datetime(parsed_date.year, parsed_date.month, parsed_date.day, tzinfo=timezone.utc)
    if candidate.tzinfo is None:
        return candidate.replace(tzinfo=timezone.utc)
    return candidate.astimezone(timezone.utc)
