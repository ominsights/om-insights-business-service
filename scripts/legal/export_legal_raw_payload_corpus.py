"""Export Legal provider raw payloads before Mongo cleanup.

The raw eCourts payload corpus is learning material for future normalizer,
source-view, canonical-diff, and CE-packet improvements. It is not trusted
matter state. This script preserves that corpus outside runtime collections so
test-data cleanup can stay aggressive without losing provider-shape evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import certifi
from dotenv import load_dotenv
from pymongo import MongoClient

CORPUS_FILENAME = "legal_raw_payload_corpus.jsonl"
MANIFEST_FILENAME = "legal_raw_payload_corpus_manifest.json"
SOURCE_COLLECTIONS = ("vertical_legal_court_imports", "vertical_legal_court_snapshots")


def main() -> int:
    args = _parse_args()
    output_dir = Path(args.output_dir).expanduser().resolve()
    if args.verify_only:
        _verify_export(output_dir)
        if args.verify_mongo:
            client = _mongo_client()
            try:
                _verify_against_mongo(output_dir, client[_database_name()])
            finally:
                client.close()
        print(f"Verified Legal raw payload corpus export at {output_dir}")
        return 0

    _refuse_unsafe_output_dir(output_dir)
    _refuse_accidental_overwrite(output_dir, overwrite=bool(args.overwrite))
    output_dir.mkdir(parents=True, exist_ok=True)
    client = _mongo_client()
    try:
        manifest = _export_corpus(output_dir, client[_database_name()])
    finally:
        client.close()
    _verify_export(output_dir)
    print(
        "Exported Legal raw payload corpus: "
        f"{manifest['row_count']} payload(s), {manifest['distinct_cnr_count']} CNR(s), "
        f"manifest={output_dir / MANIFEST_FILENAME}"
    )
    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export Legal provider raw payload corpus to JSONL.")
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Directory for JSONL and manifest. Refuses tracked repo paths unless ignored.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Verify an existing export manifest and JSONL without writing new files.",
    )
    parser.add_argument(
        "--verify-mongo",
        action="store_true",
        help="When used with --verify-only, compare exported hashes to current Mongo rows.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow replacing an existing corpus JSONL or manifest. Use only for intentional re-export.",
    )
    return parser.parse_args()


def _mongo_client() -> MongoClient:
    load_dotenv()
    uri = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
    return MongoClient(uri, tlsCAFile=certifi.where())


def _database_name() -> str:
    return os.getenv("MONGODB_DATABASE", "business-service")


def _export_corpus(output_dir: Path, db) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    collection_counts: dict[str, int] = {}
    skipped: dict[str, int] = {}
    for collection_name in SOURCE_COLLECTIONS:
        collection = db[collection_name]
        count = 0
        for doc in collection.find({"raw_payload": {"$ne": None}}):
            raw_payload = doc.get("raw_payload")
            if raw_payload in (None, {}, []):
                skipped[collection_name] = skipped.get(collection_name, 0) + 1
                continue
            row = _corpus_row(collection_name, doc)
            rows.append(row)
            count += 1
        collection_counts[collection_name] = count

    rows.sort(key=lambda item: (item["source_collection"], item.get("created_at") or "", item["source_id"]))
    corpus_path = output_dir / CORPUS_FILENAME
    with corpus_path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True, default=str, ensure_ascii=False))
            handle.write("\n")

    manifest = _manifest(rows, collection_counts=collection_counts, skipped=skipped)
    with (output_dir / MANIFEST_FILENAME).open("w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, sort_keys=True, default=str, ensure_ascii=False)
        handle.write("\n")
    return manifest


def _corpus_row(collection_name: str, doc: dict[str, Any]) -> dict[str, Any]:
    raw_payload = doc.get("raw_payload")
    normalized_payload = doc.get("normalized_payload") or {}
    source_id = str(doc.get("snapshot_id") or doc.get("import_id") or doc.get("_id"))
    payload_hash = doc.get("raw_payload_hash") or _stable_hash(raw_payload)
    return {
        "row_key": f"{collection_name}:{source_id}",
        "source_collection": collection_name,
        "source_id": source_id,
        "business_id": doc.get("business_id"),
        "matter_id": doc.get("matter_id"),
        "provider": doc.get("provider"),
        "request_kind": doc.get("request_kind"),
        "provider_request_id": doc.get("provider_request_id"),
        "cnr_number": _first_value(
            doc,
            ("cnr_number",),
            ("normalized_payload", "cnr_number"),
            ("normalized_payload", "court_record_facts", "cnr_number"),
            ("normalized_payload", "matter", "cnr_number"),
        ),
        "created_at": _json_time(doc.get("created_at") or doc.get("imported_at") or doc.get("stored_at")),
        "updated_at": _json_time(doc.get("updated_at")),
        "retention_state": doc.get("retention_state"),
        "raw_payload_hash": payload_hash,
        "source_view_version": doc.get("source_view_version"),
        "source_view_hash": doc.get("source_view_hash"),
        "normalized_payload_hash": _stable_hash(normalized_payload) if normalized_payload else None,
        "raw_payload": raw_payload,
    }


def _manifest(
    rows: list[dict[str, Any]],
    *,
    collection_counts: dict[str, int],
    skipped: dict[str, int],
) -> dict[str, Any]:
    cnrs = sorted({str(row.get("cnr_number") or "").strip() for row in rows if row.get("cnr_number")})
    provider_shapes = {}
    for row in rows:
        payload = row.get("raw_payload")
        provider_shapes.setdefault(_payload_shape(payload), 0)
        provider_shapes[_payload_shape(payload)] += 1
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "row_count": len(rows),
        "distinct_cnr_count": len(cnrs),
        "source_collections": collection_counts,
        "skipped_empty_payloads": skipped,
        "payload_shapes": provider_shapes,
        "corpus_file": CORPUS_FILENAME,
        "row_hashes": {row["row_key"]: row["raw_payload_hash"] for row in rows},
        "manifest_hash": _stable_hash(
            {
                "rows": [
                    {
                        "row_key": row["row_key"],
                        "raw_payload_hash": row["raw_payload_hash"],
                        "cnr_number": row.get("cnr_number"),
                        "provider": row.get("provider"),
                    }
                    for row in rows
                ]
            }
        ),
    }


def _verify_export(output_dir: Path) -> None:
    manifest_path = output_dir / MANIFEST_FILENAME
    corpus_path = output_dir / CORPUS_FILENAME
    if not manifest_path.exists() or not corpus_path.exists():
        raise SystemExit(f"Missing corpus export files in {output_dir}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in corpus_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(rows) != manifest.get("row_count"):
        raise SystemExit(f"Corpus row count mismatch: manifest={manifest.get('row_count')} actual={len(rows)}")
    seen: set[str] = set()
    for row in rows:
        row_key = row.get("row_key")
        if not row_key or row_key in seen:
            raise SystemExit(f"Duplicate or missing row_key in corpus export: {row_key}")
        seen.add(row_key)
        payload_hash = _stable_hash(row.get("raw_payload"))
        expected = (manifest.get("row_hashes") or {}).get(row_key)
        if expected and payload_hash != expected:
            raise SystemExit(f"Payload hash mismatch for {row_key}")


def _verify_against_mongo(output_dir: Path, db) -> None:
    manifest = json.loads((output_dir / MANIFEST_FILENAME).read_text(encoding="utf-8"))
    rows_by_key = {}
    for collection_name in SOURCE_COLLECTIONS:
        for doc in db[collection_name].find({"raw_payload": {"$ne": None}}):
            source_id = str(doc.get("snapshot_id") or doc.get("import_id") or doc.get("_id"))
            rows_by_key[f"{collection_name}:{source_id}"] = doc.get("raw_payload_hash") or _stable_hash(
                doc.get("raw_payload")
            )
    missing = sorted(set(rows_by_key) - set((manifest.get("row_hashes") or {})))
    mismatched = [
        key
        for key, payload_hash in rows_by_key.items()
        if key in (manifest.get("row_hashes") or {}) and manifest["row_hashes"][key] != payload_hash
    ]
    if missing or mismatched:
        raise SystemExit(f"Mongo verification failed: missing={missing[:5]} mismatched={mismatched[:5]}")


def _refuse_unsafe_output_dir(output_dir: Path) -> None:
    repo_root = _nearest_git_root(output_dir)
    if not repo_root:
        return
    if _is_ignored_by_git(repo_root, output_dir):
        return
    raise SystemExit(
        f"Refusing to write corpus export inside tracked repo path {output_dir}. "
        "Choose a non-repo directory or add an ignored local export path first."
    )


def _refuse_accidental_overwrite(output_dir: Path, *, overwrite: bool) -> None:
    existing = [
        path
        for path in (output_dir / CORPUS_FILENAME, output_dir / MANIFEST_FILENAME)
        if path.exists()
    ]
    if existing and not overwrite:
        names = ", ".join(path.name for path in existing)
        raise SystemExit(
            f"Refusing to overwrite existing Legal raw corpus export file(s): {names}. "
            "Use --verify-only to check the export or --overwrite for an intentional replacement."
        )


def _nearest_git_root(path: Path) -> Path | None:
    current = path
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _is_ignored_by_git(repo_root: Path, path: Path) -> bool:
    try:
        relative = path.relative_to(repo_root)
    except ValueError:
        return False
    completed = subprocess.run(
        ["git", "-C", str(repo_root), "check-ignore", "-q", str(relative)],
        check=False,
    )
    return completed.returncode == 0


def _first_value(payload: dict[str, Any], *paths: tuple[str, ...]) -> Any:
    for path in paths:
        current: Any = payload
        for key in path:
            if not isinstance(current, dict):
                current = None
                break
            current = current.get(key)
        if current not in (None, ""):
            return current
    return None


def _payload_shape(value: Any) -> str:
    if isinstance(value, dict):
        keys = ",".join(sorted(str(key) for key in value.keys())[:8])
        return f"dict:{keys}"
    if isinstance(value, list):
        return "list"
    return type(value).__name__


def _stable_hash(value: Any) -> str:
    serialized = json.dumps(value or {}, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _json_time(value: Any) -> str | None:
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value) if value else None


if __name__ == "__main__":
    raise SystemExit(main())
