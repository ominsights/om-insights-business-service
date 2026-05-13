"""Backfill retained legal import snapshots with the current normalizer.

This is intentionally provider-call-free: it only uses retained raw provider
payloads from ``vertical_legal_court_imports``. Run after fixing eCourts
normalization logic so old previews/replays do not keep stale normalized JSON.

Usage:
  python scripts/backfill_legal_import_normalization.py          # dry run
  python scripts/backfill_legal_import_normalization.py --apply  # write changes
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any

from pymongo import MongoClient

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from api.verticals.legal.adapters.ecourts_india_adapter import EcourtsIndiaCourtDataAdapter
from api.verticals.legal.models import LegalProviderTrustState
from config.settings import get_settings

NORMALIZER_VERSION = "legal_timeline_working_memory_2026_05_11"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Write the backfill to MongoDB")
    parser.add_argument(
        "--sync-matter-rows",
        action="store_true",
        help="Also update provider-derived timeline/order-review rows for confirmed snapshots",
    )
    args = parser.parse_args()

    settings = get_settings()
    adapter = EcourtsIndiaCourtDataAdapter(settings)
    client = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=5000)
    db = client[settings.mongodb_database]

    snapshots = db["vertical_legal_court_imports"]
    query = {
        "provider": "ecourts_india",
        "raw_payload": {"$type": "object"},
        "request_kind": {"$in": ["import_cnr_preview", "case_refresh"]},
    }

    scanned = updated = skipped = timeline_rows = action_rows = 0
    for snapshot in snapshots.find(query).sort("created_at", 1):
        scanned += 1
        try:
            normalized = _normalize_snapshot(adapter, snapshot)
        except Exception as exc:  # pragma: no cover - defensive migration guard
            skipped += 1
            print(f"SKIP {snapshot.get('snapshot_id')} {type(exc).__name__}: {exc}")
            continue

        current = snapshot.get("normalized_payload") or {}
        needs_snapshot_update = normalized != current
        if needs_snapshot_update:
            updated += 1
            print(
                "SNAPSHOT",
                snapshot.get("snapshot_id"),
                "status",
                snapshot.get("status"),
                "matter",
                snapshot.get("matter_id"),
                "timeline",
                f"{len(current.get('timeline_events') or [])}->{len(normalized.get('timeline_events') or [])}",
                "orders",
                f"{len(current.get('orders') or [])}->{len(normalized.get('orders') or [])}",
                "attached",
                f"{_attached_event_count(current)}->{_attached_event_count(normalized)}",
            )
            if args.apply:
                snapshots.update_one(
                    {"_id": snapshot["_id"]},
                    {
                        "$set": {
                            "normalized_payload": normalized,
                            "request_hash": sha256(repr(normalized).encode("utf-8")).hexdigest(),
                            "normalizer_version": NORMALIZER_VERSION,
                            "normalization_backfilled_at": datetime.now(timezone.utc),
                            "updated_at": datetime.now(timezone.utc),
                        }
                    },
                )

        if args.sync_matter_rows and snapshot.get("matter_id"):
            row_counts = _sync_confirmed_rows(
                db,
                snapshot=snapshot,
                normalized=normalized,
                apply=args.apply,
            )
            timeline_rows += row_counts["timeline"]
            action_rows += row_counts["actions"]

    mode = "APPLIED" if args.apply else "DRY_RUN"
    print(
        mode,
        {
            "scanned": scanned,
            "snapshot_updates": updated,
            "skipped": skipped,
            "timeline_rows": timeline_rows,
            "action_rows": action_rows,
        },
    )


def _normalize_snapshot(
    adapter: EcourtsIndiaCourtDataAdapter,
    snapshot: dict[str, Any],
) -> dict[str, Any]:
    result = adapter.normalize_cached_case_detail(
        snapshot["raw_payload"],
        request_kind=str(snapshot.get("request_kind") or "cached_case_detail"),
    )
    orders = [order.model_dump(mode="json") for order in result.get("orders") or []]
    return {
        "matter": result["matter"].model_dump(mode="json"),
        "timeline_events": [
            _drop_provider_only_fields(event.model_dump(mode="json"))
            for event in result.get("timeline_events") or []
        ],
        "orders": orders,
        "obligation_candidates": [_order_review_action_doc(order) for order in orders],
        "change_signals": [
            _drop_provider_only_fields(signal.model_dump(mode="json"))
            for signal in result.get("change_signals") or []
        ],
    }


def _sync_confirmed_rows(
    db: Any,
    *,
    snapshot: dict[str, Any],
    normalized: dict[str, Any],
    apply: bool,
) -> dict[str, int]:
    business_id = snapshot["business_id"]
    matter_id = snapshot["matter_id"]
    snapshot_id = snapshot["snapshot_id"]
    timeline_updates = 0
    action_updates = 0

    timeline = db["vertical_legal_matter_timeline"]
    for event in normalized.get("timeline_events") or []:
        source_ref = event.get("source_ref")
        if not source_ref:
            continue
        updates = _timeline_backfill_fields(event)
        current = timeline.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "source_snapshot_id": snapshot_id,
                "source_ref": source_ref,
                "is_active": True,
            }
        )
        if not current:
            continue
        if any(current.get(key) != value for key, value in updates.items()):
            timeline_updates += 1
            if apply:
                timeline.update_one(
                    {"_id": current["_id"]},
                    {"$set": {**updates, "updated_at": datetime.now(timezone.utc)}},
                )

    actions = db["vertical_legal_action_ledger"]
    for action in normalized.get("obligation_candidates") or []:
        order_id = action.get("source_order_id")
        if not order_id:
            continue
        current = actions.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "source_snapshot_id": snapshot_id,
                "source_order_id": order_id,
                "is_active": True,
            }
        )
        if not current:
            continue
        updates = _action_backfill_fields(action, current)
        if updates and any(current.get(key) != value for key, value in updates.items()):
            action_updates += 1
            if apply:
                actions.update_one(
                    {"_id": current["_id"]},
                    {"$set": {**updates, "updated_at": datetime.now(timezone.utc)}},
                )

    return {"timeline": timeline_updates, "actions": action_updates}


def _timeline_backfill_fields(event: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_type": event.get("event_type"),
        "event_date": event.get("event_date"),
        "title": event.get("title"),
        "description": event.get("description"),
        "next_hearing_date": event.get("next_hearing_date"),
        "source_order_id": event.get("source_order_id"),
        "source_order_ids": event.get("source_order_ids") or [],
        "importance": event.get("importance"),
        "context_reasons": event.get("context_reasons") or [],
        "confidence": event.get("confidence"),
        "trust_state": event.get("trust_state"),
    }


def _action_backfill_fields(action: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    updates = {
        "source_order_url": action.get("source_order_url"),
        "source_order_filename": action.get("source_order_filename"),
        "source_ref": action.get("source_ref"),
        "trust_state": action.get("trust_state"),
    }
    if current.get("source_order_pdf_status") in {None, "", "unavailable", "failed", "pending"}:
        updates["source_order_pdf_status"] = action.get("source_order_pdf_status")
    return {key: value for key, value in updates.items() if value is not None}


def _order_review_action_doc(order: dict[str, Any]) -> dict[str, Any]:
    label = order.get("order_date") or order.get("title") or order.get("filename") or order.get("order_id")
    label = label or "imported order"
    return {
        "action_type": "imported_order_review",
        "description": f"Review imported order record from {label} for possible court directions",
        "responsible_party": None,
        "owner_user_id": None,
        "due_date": None,
        "priority": "normal",
        "status": "needs_review",
        "source_event_id": None,
        "source_order_id": order.get("order_id") or order.get("source_ref"),
        "source_order_url": order.get("order_url"),
        "source_order_filename": order.get("filename"),
        "source_document_id": order.get("document_id"),
        "source_order_pdf_status": order.get("pdf_status"),
        "source_order_document_id": order.get("document_id"),
        "source_order_download_attempted_at": order.get("download_attempted_at"),
        "source_order_download_error": order.get("download_error"),
        "source_ref": order.get("source_ref") or order.get("order_id"),
        "proof_required": None,
        "proof_document_ids": [],
        "confidence": 0.2,
        "review_status": "unreviewed",
        "trust_state": LegalProviderTrustState.cannot_determine.value,
        "client_safe_summary": None,
    }


def _drop_provider_only_fields(value: dict[str, Any]) -> dict[str, Any]:
    next_value = dict(value)
    next_value.pop("provider", None)
    next_value.pop("source_warnings", None)
    return next_value


def _attached_event_count(normalized: dict[str, Any]) -> int:
    return sum(
        1
        for event in normalized.get("timeline_events") or []
        if event.get("source_order_id") or event.get("source_order_ids")
    )


if __name__ == "__main__":
    main()
