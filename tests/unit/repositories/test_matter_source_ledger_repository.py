from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

from repositories.verticals.legal import MatterSourceLedgerRepository


class _UpdateResult:
    def __init__(self, modified_count: int = 0, deleted_count: int = 0) -> None:
        self.modified_count = modified_count
        self.deleted_count = deleted_count


class _SourceLedgerCollection:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.rows = list(rows or [])

    def find_one(self, query: dict[str, Any]) -> dict[str, Any] | None:
        return next((dict(row) for row in self.rows if self._matches(row, query)), None)

    def find(self, query: dict[str, Any]):
        return [dict(row) for row in self.rows if self._matches(row, query)]

    def find_one_and_update(
        self,
        query: dict[str, Any],
        update: dict[str, Any],
        *,
        upsert: bool = False,
        return_document: Any = None,
    ) -> dict[str, Any] | None:
        for index, row in enumerate(self.rows):
            if self._matches(row, query):
                row.update(update.get("$set") or {})
                self.rows[index] = row
                return dict(row)
        if not upsert:
            return None
        row = {
            **query,
            **(update.get("$setOnInsert") or {}),
            **(update.get("$set") or {}),
        }
        self.rows.append(row)
        return dict(row)

    def update_many(self, query: dict[str, Any], update: dict[str, Any]) -> _UpdateResult:
        modified = 0
        for index, row in enumerate(self.rows):
            if not self._matches(row, query):
                continue
            row.update(update.get("$set") or {})
            self.rows[index] = row
            modified += 1
        return _UpdateResult(modified_count=modified)

    def delete_many(self, query: dict[str, Any]) -> _UpdateResult:
        kept = [row for row in self.rows if not self._matches(row, query)]
        deleted_count = len(self.rows) - len(kept)
        self.rows = kept
        return _UpdateResult(deleted_count=deleted_count)

    def _matches(self, row: dict[str, Any], query: dict[str, Any]) -> bool:
        for key, expected in query.items():
            actual = row.get(key)
            if isinstance(expected, dict) and "$nin" in expected:
                if actual in expected["$nin"]:
                    return False
                continue
            if actual != expected:
                return False
        return True


def test_source_ledger_normalizes_timestamp_writes_and_sorts_mixed_legacy_rows() -> None:
    legacy_time = datetime(2026, 5, 12, 1, 6, tzinfo=timezone.utc)
    collection = _SourceLedgerCollection(
        [
            _ledger_row("legacy-court", "court_snapshot", datetime(2026, 5, 12, 1, 0, tzinfo=timezone.utc)),
            _ledger_row("legacy-note", "lawyer_note", legacy_time),
        ]
    )
    repository = MatterSourceLedgerRepository(
        SimpleNamespace(
            db={MatterSourceLedgerRepository.COLLECTION_NAME: collection},
            auto_create_indexes=False,
            ensure_collection_exists=lambda *_args, **_kwargs: None,
        )
    )

    repository.upsert_entry(
        business_id="business-1",
        matter_id="matter-1",
        source_type="hearing_outcome",
        source_id="hearing-1",
        source_hash="hearing-hash",
        linked_at="2026-05-12T01:05:00Z",
        updated_at="2026-05-12T01:05:00Z",
        fingerprint_version="legal_brief_source_fingerprint_v1",
        title="Hearing outcome",
    )

    hearing_row = next(row for row in collection.rows if row["source_id"] == "hearing-1")
    assert hearing_row["linked_at"] == "2026-05-12T01:05:00Z"
    assert hearing_row["updated_at"] == "2026-05-12T01:05:00Z"
    assert isinstance(hearing_row["updated_at"], str)
    listed = repository.list_for_matter(business_id="business-1", matter_id="matter-1")
    assert [row["source_id"] for row in listed] == [
        "legacy-note",
        "hearing-1",
        "legacy-court",
    ]


def _ledger_row(source_id: str, source_type: str, updated_at: datetime) -> dict[str, Any]:
    return {
        "_id": source_id,
        "ledger_entry_id": f"ledger-{source_id}",
        "business_id": "business-1",
        "matter_id": "matter-1",
        "source_type": source_type,
        "source_id": source_id,
        "source_role": None,
        "title": source_id,
        "source_hash": f"hash-{source_id}",
        "change_relevant_hash": f"hash-{source_id}",
        "content_hash": None,
        "context_hash": None,
        "processing_hash": None,
        "display_hash": None,
        "fingerprint_version": "legal_brief_source_fingerprint_v1",
        "linked_at": updated_at,
        "updated_at": updated_at,
        "deleted_at": None,
        "metadata": {},
    }
