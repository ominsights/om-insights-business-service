"""Guarded cleanup for pre-prod Legal Mongo test data.

This script exists because the product is still pre-prod and Legal Mongo rows
are disposable test state, except raw provider payloads. It never runs at app
startup and refuses destructive cleanup until a verified raw-payload corpus
export is supplied.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import certifi
from dotenv import load_dotenv
from pymongo import MongoClient

try:
    from scripts.legal.export_legal_raw_payload_corpus import SOURCE_COLLECTIONS, _stable_hash
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scripts.legal.export_legal_raw_payload_corpus import SOURCE_COLLECTIONS, _stable_hash

LEGACY_RAW_COLLECTION = "vertical_legal_court_imports"
LEGAL_COLLECTIONS = (
    "vertical_legal_matters",
    "vertical_legal_court_snapshots",
    "vertical_legal_matter_timeline",
    "vertical_legal_action_ledger",
    "vertical_legal_change_signals",
    "vertical_legal_readiness_packets",
    "vertical_legal_ai_extraction_runs",
    "vertical_legal_matter_ai_summaries",
    "vertical_legal_matter_source_ledger",
    "vertical_legal_intelligence_rules",
    "vertical_legal_intelligence_observations",
    "vertical_legal_intelligence_judge_jobs",
    "vertical_legal_deleted_matters",
)
# Keep this list to fields proven obsolete by Problems 3-5. Source-backed court
# state hints such as court_stage/current_purpose are intentionally preserved
# when present because readiness and lifecycle policy can use them safely.
STALE_MATTER_FIELDS = (
    "summary_delta_status",
    "pending_summary_delta_count",
    "last_summary_enrichment_at",
    "last_business_text",
    "stage_changed",
    "last_business_changed",
)
STALE_SUMMARY_FIELDS = (
    "source_normalized_hash",
    "source_delta_hash",
    "patch_history",
    "source_signal_hints",
)


def main() -> int:
    args = _parse_args()
    client = _mongo_client()
    try:
        db = client[_database_name()]
        _print_inventory(db)
        if not args.confirm_test_data_reset:
            print("Dry run only. Re-run with --confirm-test-data-reset for destructive cleanup.")
            return 0
        _verify_manifest(Path(args.corpus_manifest).expanduser().resolve() if args.corpus_manifest else None, db=db)
        if args.drop_legacy_imports:
            db[LEGACY_RAW_COLLECTION].drop()
            print(f"Dropped legacy raw collection {LEGACY_RAW_COLLECTION}")
        if args.prune_stale_fields:
            _prune_stale_fields(db)
        if args.clear_test_data:
            _clear_test_data(db, preserve_current_snapshots=args.preserve_current_snapshots)
        if args.drop_empty_collections:
            _drop_empty_collections(db)
    finally:
        client.close()
    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Clean pre-prod Legal Mongo test data after corpus export.")
    parser.add_argument("--corpus-manifest", help="Verified manifest from export_legal_raw_payload_corpus.py")
    parser.add_argument("--confirm-test-data-reset", action="store_true", help="Required for any destructive action.")
    parser.add_argument("--drop-legacy-imports", action="store_true", help="Drop vertical_legal_court_imports.")
    parser.add_argument("--prune-stale-fields", action="store_true", help="Unset stale compatibility fields.")
    parser.add_argument(
        "--clear-test-data",
        action="store_true",
        help="Delete Legal test rows from current collections.",
    )
    parser.add_argument(
        "--drop-empty-collections",
        action="store_true",
        help="Drop Legal collections that are empty after cleanup so pre-prod Mongo does not show dead shells.",
    )
    parser.add_argument(
        "--preserve-current-snapshots",
        action="store_true",
        help="When clearing test data, keep vertical_legal_court_snapshots.",
    )
    return parser.parse_args()


def _mongo_client() -> MongoClient:
    load_dotenv()
    uri = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
    return MongoClient(uri, tlsCAFile=certifi.where())


def _database_name() -> str:
    return os.getenv("MONGODB_DATABASE", "business-service")


def _print_inventory(db) -> None:
    names = set(db.list_collection_names())
    print("Legal Mongo inventory:")
    for collection_name in (LEGACY_RAW_COLLECTION, *LEGAL_COLLECTIONS):
        if collection_name not in names:
            print(f"  {collection_name}: absent")
            continue
        print(f"  {collection_name}: {db[collection_name].estimated_document_count()} document(s)")


def _verify_manifest(manifest_path: Path | None, *, db) -> None:
    if not manifest_path:
        raise SystemExit("--corpus-manifest is required for destructive Legal cleanup")
    if not manifest_path.exists():
        raise SystemExit(f"Corpus manifest does not exist: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    row_hashes = manifest.get("row_hashes") or {}
    if not manifest.get("row_count") or not row_hashes:
        raise SystemExit(f"Corpus manifest does not look verified/useful: {manifest_path}")
    missing, mismatched = _current_raw_payload_manifest_gaps(db, row_hashes)
    if missing or mismatched:
        raise SystemExit(
            "Corpus manifest does not cover current raw payload rows; re-export before cleanup. "
            f"missing={missing[:5]} mismatched={mismatched[:5]}"
        )


def _current_raw_payload_manifest_gaps(db, row_hashes: dict[str, str]) -> tuple[list[str], list[str]]:
    names = set(db.list_collection_names())
    missing: list[str] = []
    mismatched: list[str] = []
    for collection_name in SOURCE_COLLECTIONS:
        if collection_name not in names:
            continue
        for doc in db[collection_name].find({"raw_payload": {"$ne": None}}):
            raw_payload = doc.get("raw_payload")
            if raw_payload in (None, {}, []):
                continue
            source_id = str(doc.get("snapshot_id") or doc.get("import_id") or doc.get("_id"))
            row_key = f"{collection_name}:{source_id}"
            current_hash = doc.get("raw_payload_hash") or _stable_hash(raw_payload)
            if row_key not in row_hashes:
                missing.append(row_key)
            elif row_hashes[row_key] != current_hash:
                mismatched.append(row_key)
    return sorted(missing), sorted(mismatched)


def _prune_stale_fields(db) -> None:
    result = db["vertical_legal_matters"].update_many({}, {"$unset": {field: "" for field in STALE_MATTER_FIELDS}})
    print(f"Pruned stale matter fields from {result.modified_count} matter document(s)")
    result = db["vertical_legal_matter_ai_summaries"].update_many(
        {},
        {"$unset": {field: "" for field in STALE_SUMMARY_FIELDS}},
    )
    print(f"Pruned stale summary fields from {result.modified_count} summary document(s)")


def _clear_test_data(db, *, preserve_current_snapshots: bool) -> None:
    for collection_name in LEGAL_COLLECTIONS:
        if preserve_current_snapshots and collection_name == "vertical_legal_court_snapshots":
            continue
        result = db[collection_name].delete_many({})
        print(f"Deleted {result.deleted_count} test row(s) from {collection_name}")


def _drop_empty_collections(db) -> None:
    names = set(db.list_collection_names())
    for collection_name in LEGAL_COLLECTIONS:
        if collection_name not in names:
            continue
        if db[collection_name].count_documents({}) != 0:
            print(f"Kept non-empty Legal collection {collection_name}")
            continue
        db[collection_name].drop()
        print(f"Dropped empty Legal collection {collection_name}")


if __name__ == "__main__":
    raise SystemExit(main())
