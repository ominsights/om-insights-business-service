"""Stable fingerprints for Legal matter AI source packets."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def stable_hash(payload: Any) -> str:
    """Hash a JSON-compatible value in a deterministic way."""

    serialized = json.dumps(payload or {}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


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
