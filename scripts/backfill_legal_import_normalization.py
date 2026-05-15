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

# These imports intentionally follow the repo-root path bootstrap above so the
# script can run directly with `python scripts/backfill_legal_import_normalization.py`.
from adapters.verticals.legal.ecourts_india_adapter import EcourtsIndiaCourtDataAdapter  # noqa: E402
from config.settings import get_settings  # noqa: E402
from models.verticals.legal import LegalProviderTrustState  # noqa: E402

NORMALIZER_VERSION = "legal_provider_facts_2026_05_14"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true", help="Write the backfill to MongoDB"
    )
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

    scanned = updated = skipped = matter_rows = timeline_rows = action_rows = 0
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
                            "request_hash": sha256(
                                repr(normalized).encode("utf-8")
                            ).hexdigest(),
                            "normalizer_version": NORMALIZER_VERSION,
                            "normalization_backfilled_at": datetime.now(timezone.utc),
                            "updated_at": datetime.now(timezone.utc),
                        }
                    },
                )

        matter_id = _matter_id_for_snapshot(db, snapshot)
        if args.sync_matter_rows and matter_id:
            if _sync_matter_row(
                db,
                snapshot=snapshot,
                matter_id=matter_id,
                normalized=normalized,
                apply=args.apply,
            ):
                matter_rows += 1
            row_counts = _sync_confirmed_rows(
                db,
                snapshot=snapshot,
                matter_id=matter_id,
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
            "matter_rows": matter_rows,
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
    matter_id: str,
    normalized: dict[str, Any],
    apply: bool,
) -> dict[str, int]:
    business_id = snapshot["business_id"]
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


def _matter_id_for_snapshot(db: Any, snapshot: dict[str, Any]) -> str | None:
    matter_id = snapshot.get("matter_id")
    if matter_id:
        return str(matter_id)
    matter = db["vertical_legal_matters"].find_one(
        {
            "business_id": snapshot.get("business_id"),
            "$or": [
                {"import_snapshot_id": snapshot.get("snapshot_id")},
                {"last_refresh_snapshot_id": snapshot.get("snapshot_id")},
            ],
            "is_active": True,
        },
        {"matter_id": 1},
    )
    return str(matter["matter_id"]) if matter and matter.get("matter_id") else None


def _sync_matter_row(
    db: Any,
    *,
    snapshot: dict[str, Any],
    matter_id: str,
    normalized: dict[str, Any],
    apply: bool,
) -> bool:
    updates = _matter_backfill_fields(normalized.get("matter") or {})
    if not updates:
        return False
    current = db["vertical_legal_matters"].find_one(
        {
            "business_id": snapshot["business_id"],
            "matter_id": matter_id,
            "is_active": True,
        }
    )
    if not current:
        return False
    if not any(current.get(key) != value for key, value in updates.items()):
        return False
    if apply:
        db["vertical_legal_matters"].update_one(
            {"_id": current["_id"]},
            {
                "$set": {
                    **updates,
                    "provider_facts_backfilled_at": datetime.now(timezone.utc),
                    "updated_at": datetime.now(timezone.utc),
                }
            },
        )
    return True


def _matter_backfill_fields(matter: dict[str, Any]) -> dict[str, Any]:
    mapping = {
        "case_type_full": matter.get("case_type_full"),
        "registration_number": matter.get("registration_number"),
        "court_stage": matter.get("stage"),
        "current_purpose": matter.get("current_purpose") or matter.get("stage"),
        "last_hearing_date": matter.get("last_hearing_date"),
        "last_business_text": matter.get("last_business_text"),
        "provider_data_modified_at": _parse_datetime(
            matter.get("provider_data_modified_at")
        ),
        "registration_date": matter.get("registration_date"),
        "decision_date": matter.get("decision_date"),
        "first_hearing_date": matter.get("first_hearing_date"),
        "case_duration_days": matter.get("case_duration_days"),
        "hearing_count": matter.get("hearing_count"),
        "order_count": matter.get("order_count"),
        "district": matter.get("district"),
        "state": matter.get("state"),
        "judges": matter.get("judges") or [],
        "advocates": matter.get("advocates") or [],
        "respondent_advocates": matter.get("respondent_advocates") or [],
        "acts_sections": matter.get("acts_sections") or [],
    }
    return {key: value for key, value in mapping.items() if value not in (None, "", [])}


def _timeline_backfill_fields(event: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_type": event.get("event_type"),
        "event_date": event.get("event_date"),
        "title": event.get("title"),
        "description": event.get("description"),
        "business_text": event.get("business_text"),
        "court_officer": event.get("court_officer"),
        "next_purpose": event.get("next_purpose"),
        "next_hearing_date": event.get("next_hearing_date"),
        "source_order_id": event.get("source_order_id"),
        "source_order_ids": event.get("source_order_ids") or [],
        "importance": event.get("importance"),
        "context_reasons": event.get("context_reasons") or [],
        "confidence": event.get("confidence"),
        "trust_state": event.get("trust_state"),
    }


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _action_backfill_fields(
    action: dict[str, Any], current: dict[str, Any]
) -> dict[str, Any]:
    updates = {
        "source_order_url": action.get("source_order_url"),
        "source_order_filename": action.get("source_order_filename"),
        "source_ref": action.get("source_ref"),
        "trust_state": action.get("trust_state"),
    }
    if current.get("source_order_pdf_status") in {
        None,
        "",
        "unavailable",
        "failed",
        "pending",
    }:
        updates["source_order_pdf_status"] = action.get("source_order_pdf_status")
    return {key: value for key, value in updates.items() if value is not None}


def _order_review_action_doc(order: dict[str, Any]) -> dict[str, Any]:
    label = (
        order.get("order_date")
        or order.get("title")
        or order.get("filename")
        or order.get("order_id")
    )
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
