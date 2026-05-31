from __future__ import annotations

import json

import pytest

from scripts.legal import cleanup_legal_vertical_test_data as cleanup
from scripts.legal import export_legal_raw_payload_corpus as exporter


def test_corpus_export_verification_checks_payload_hashes(tmp_path):
    row = {
        "row_key": "vertical_legal_court_imports:import-1",
        "raw_payload_hash": exporter._stable_hash({"data": {"cnr": "CNR1"}}),
        "raw_payload": {"data": {"cnr": "CNR1"}},
    }
    (tmp_path / exporter.CORPUS_FILENAME).write_text(json.dumps(row) + "\n", encoding="utf-8")
    (tmp_path / exporter.MANIFEST_FILENAME).write_text(
        json.dumps({"row_count": 1, "row_hashes": {row["row_key"]: row["raw_payload_hash"]}}),
        encoding="utf-8",
    )

    exporter._verify_export(tmp_path)


def test_corpus_export_verification_rejects_mismatched_hash(tmp_path):
    row = {
        "row_key": "vertical_legal_court_imports:import-1",
        "raw_payload_hash": "wrong",
        "raw_payload": {"data": {"cnr": "CNR1"}},
    }
    (tmp_path / exporter.CORPUS_FILENAME).write_text(json.dumps(row) + "\n", encoding="utf-8")
    (tmp_path / exporter.MANIFEST_FILENAME).write_text(
        json.dumps({"row_count": 1, "row_hashes": {row["row_key"]: "wrong"}}),
        encoding="utf-8",
    )

    with pytest.raises(SystemExit, match="Payload hash mismatch"):
        exporter._verify_export(tmp_path)


def test_corpus_export_refuses_accidental_overwrite(tmp_path):
    (tmp_path / exporter.CORPUS_FILENAME).write_text("", encoding="utf-8")

    with pytest.raises(SystemExit, match="Refusing to overwrite"):
        exporter._refuse_accidental_overwrite(tmp_path, overwrite=False)

    exporter._refuse_accidental_overwrite(tmp_path, overwrite=True)


def test_cleanup_drops_only_empty_legal_collections():
    db = _FakeLegalCleanupDb(
        {
            "vertical_legal_matters": 0,
            "vertical_legal_matter_timeline": 3,
            "documents": 0,
        }
    )

    cleanup._drop_empty_collections(db)

    assert db["vertical_legal_matters"].dropped is True
    assert db["vertical_legal_matter_timeline"].dropped is False
    assert db["documents"].dropped is False


def test_cleanup_stale_field_pruning_preserves_source_backed_court_state_hints():
    assert "court_stage" not in cleanup.STALE_MATTER_FIELDS
    assert "current_purpose" not in cleanup.STALE_MATTER_FIELDS


def test_cleanup_manifest_rejects_current_raw_payload_not_exported(tmp_path):
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps({"row_count": 1, "row_hashes": {"vertical_legal_court_imports:old": "hash"}}),
        encoding="utf-8",
    )
    db = _FakeLegalCleanupDb(
        {
            "vertical_legal_court_imports": [
                {"import_id": "new", "raw_payload": {"case": "new"}},
            ],
        }
    )

    with pytest.raises(SystemExit, match="re-export before cleanup"):
        cleanup._verify_manifest(manifest_path, db=db)


def test_cleanup_manifest_rejects_current_raw_payload_hash_mismatch(tmp_path):
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps({"row_count": 1, "row_hashes": {"vertical_legal_court_imports:import-1": "stale"}}),
        encoding="utf-8",
    )
    db = _FakeLegalCleanupDb(
        {
            "vertical_legal_court_imports": [
                {"import_id": "import-1", "raw_payload": {"case": "changed"}},
            ],
        }
    )

    with pytest.raises(SystemExit, match="re-export before cleanup"):
        cleanup._verify_manifest(manifest_path, db=db)


def test_cleanup_manifest_accepts_current_raw_payload_coverage(tmp_path):
    raw_payload = {"case": "covered"}
    row_key = "vertical_legal_court_imports:import-1"
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps({"row_count": 1, "row_hashes": {row_key: exporter._stable_hash(raw_payload)}}),
        encoding="utf-8",
    )
    db = _FakeLegalCleanupDb(
        {
            "vertical_legal_court_imports": [
                {"import_id": "import-1", "raw_payload": raw_payload},
            ],
        }
    )

    cleanup._verify_manifest(manifest_path, db=db)


class _FakeLegalCleanupDb:
    def __init__(self, collections: dict[str, int | list[dict]]):
        self.collections = {
            name: _FakeLegalCleanupCollection(value)
            for name, value in collections.items()
        }

    def list_collection_names(self):
        return list(self.collections)

    def __getitem__(self, name: str):
        self.collections.setdefault(name, _FakeLegalCleanupCollection(0))
        return self.collections[name]


class _FakeLegalCleanupCollection:
    def __init__(self, value: int | list[dict]):
        self.rows = list(value) if isinstance(value, list) else []
        self.count = len(self.rows) if isinstance(value, list) else value
        self.dropped = False

    def estimated_document_count(self):
        return self.count

    def count_documents(self, _filter):
        return self.count

    def find(self, _filter):
        return list(self.rows)

    def drop(self):
        self.dropped = True
