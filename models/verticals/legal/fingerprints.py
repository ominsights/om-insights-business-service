"""Stable fingerprint helpers for Legal source contracts."""

from __future__ import annotations

import hashlib
import json
from typing import Any

_VOLATILE_NORMALIZED_HASH_KEYS = {
    "checked_at",
    "created_at",
    "expires_at",
    "import_snapshot_id",
    "imported_at",
    "last_refresh_snapshot_id",
    "last_intelligence_brief_refreshed_at",
    "last_synced_at",
    "last_verified_at",
    "normalized_at",
    "provider_data_modified_at",
    "provider_request_id",
    "provider_transport",
    "request_id",
    "request_hash",
    "raw_keys",
    "raw_path",
    "raw_paths",
    "raw_payload_retained",
    "raw_snapshot_id",
    "retained_until",
    "source_index",
    "summary_source_hash",
    "source_raw_keys",
    "source_raw_path",
    "source_raw_paths",
    "source_snapshot_id",
    "source_value_excerpt",
    "brief_source_checked_at",
    "sync_status",
    "snapshot_expires_at",
    "snapshot_id",
    "stored_at",
    "updated_at",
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


def matter_intelligence_summary_input_hash(
    *,
    generation_mode: str,
    research_policy: str,
    source_delta_fingerprint: str | None = None,
    base_summary_id: str | None = None,
    source_snapshot_id: str | None = None,
    source_hash: str | None = None,
) -> str:
    """Return the idempotency hash for one Legal intelligence brief run.

    Initial briefs are anchored to the confirmed source snapshot. Later refresh
    requests are anchored to the previous completed summary plus the BS-owned
    source-delta hash. Research policy is included because refreshing legal
    research intentionally spends a different CE budget and can produce a
    different research manifest.
    """

    return stable_hash(
        {
            "generation_mode": generation_mode,
            "research_policy": research_policy,
            "base_summary_id": base_summary_id,
            "source_delta_fingerprint": source_delta_fingerprint,
            "source_snapshot_id": source_snapshot_id,
            "source_hash": source_hash,
        }
    )
