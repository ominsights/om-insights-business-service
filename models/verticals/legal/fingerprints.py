"""Stable fingerprint helpers for Legal source contracts."""

from __future__ import annotations

import hashlib
import json
from typing import Any

_VOLATILE_NORMALIZED_HASH_KEYS = {
    "checked_at",
    "created_at",
    "expires_at",
    "provider_request_id",
    "request_id",
    "raw_snapshot_id",
    "retained_until",
    "snapshot_expires_at",
    "snapshot_id",
    "stored_at",
}


def stable_hash(payload: Any) -> str:
    """Hash a JSON-compatible value in a deterministic way."""

    serialized = json.dumps(payload or {}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def stable_normalized_payload(value: Any) -> Any:
    """Return normalized court facts without storage/transport volatility."""

    if isinstance(value, dict):
        return {
            key: stable_normalized_payload(item)
            for key, item in value.items()
            if key not in _VOLATILE_NORMALIZED_HASH_KEYS
        }
    if isinstance(value, list):
        return [stable_normalized_payload(item) for item in value]
    return value


def stable_normalized_payload_hash(normalized_payload: dict[str, Any]) -> str:
    """Return the durable source hash for normalized court payload facts."""

    return stable_hash(stable_normalized_payload(normalized_payload or {}))


def enrichment_summary_input_hash(
    *,
    base_summary_id: str,
    source_delta_hash: str,
    delta_document_ids: list[str] | None = None,
    delta_note_ids: list[str] | None = None,
    delta_court_snapshot_ids: list[str] | None = None,
    delta_removed_source_ids: list[str] | None = None,
) -> str:
    """Return the idempotency hash for one enrichment run."""

    return stable_hash(
        {
            "generation_mode": "enrichment",
            "base_summary_id": base_summary_id,
            "source_delta_hash": source_delta_hash,
            "delta_document_ids": sorted(set(delta_document_ids or [])),
            "delta_note_ids": sorted(set(delta_note_ids or [])),
            "delta_court_snapshot_ids": sorted(set(delta_court_snapshot_ids or [])),
            "delta_removed_source_ids": sorted(set(delta_removed_source_ids or [])),
            "schema_version": "matter_source_packet.v1",
        }
    )
