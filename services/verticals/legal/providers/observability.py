"""Structured logs for Legal provider workflows.

Provider workflows already persist redacted raw snapshots in MongoDB. Logs should
therefore carry lookup identifiers and safe counts, never raw court/provider
payloads. This gives support enough to diagnose live Lambda issues without
keeping debug-only HTTP endpoints in the public API.
"""

from __future__ import annotations

import hashlib
from typing import Any

from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service.legal.provider")


def stable_log_id(value: Any) -> str | None:
    """Return a short non-reversible identifier for sensitive provider inputs."""
    if value is None:
        return None
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:12]


def log_provider_snapshot(
    *,
    operation: str,
    business_id: str,
    provider: str,
    request_kind: str,
    snapshot: dict[str, Any],
    request_id: str | None = None,
    matter_id: str | None = None,
    cnr_hash: str | None = None,
    counts: dict[str, int | bool] | None = None,
) -> None:
    """Log a stored provider snapshot without exposing provider payload data."""
    normalized_payload = snapshot.get("normalized_payload")
    normalized_keys = sorted(normalized_payload.keys()) if isinstance(normalized_payload, dict) else []
    warnings = snapshot.get("warnings") or []
    logger.info(
        "Legal provider snapshot stored",
        component="LegalProviderObservability",
        operation=operation,
        business_id=business_id,
        matter_id=matter_id,
        provider=provider,
        request_kind=request_kind,
        request_id=request_id,
        provider_request_id=snapshot.get("provider_request_id"),
        request_hash=snapshot.get("request_hash"),
        snapshot_id=snapshot.get("snapshot_id"),
        snapshot_status=snapshot.get("status"),
        raw_payload_stored=snapshot.get("raw_payload") is not None,
        warning_count=len(warnings) if isinstance(warnings, list) else 0,
        normalized_keys=normalized_keys[:20],
        cnr_hash=cnr_hash,
        **(counts or {}),
    )


def log_provider_failure(
    *,
    operation: str,
    business_id: str,
    provider: str,
    request_kind: str,
    error: Exception,
    request_id: str | None = None,
    matter_id: str | None = None,
    cnr_hash: str | None = None,
) -> None:
    """Log a provider failure with safe identifiers and typed error metadata."""
    logger.warning(
        "Legal provider request failed",
        component="LegalProviderObservability",
        operation=operation,
        business_id=business_id,
        matter_id=matter_id,
        provider=provider,
        request_kind=request_kind,
        request_id=request_id,
        cnr_hash=cnr_hash,
        error_code=getattr(error, "code", None),
        error_status_code=getattr(error, "status_code", None),
        error_message=str(getattr(error, "message", None) or error),
    )


def log_provider_freshness(
    *,
    operation: str,
    business_id: str,
    provider: str,
    request_kind: str,
    request_id: str | None = None,
    matter_id: str | None = None,
    snapshot_id: str | None = None,
    cnr_hash: str | None = None,
    provider_freshness: dict[str, Any] | None = None,
) -> None:
    """Log refresh freshness decisions without exposing raw Case Detail payloads."""

    freshness = provider_freshness if isinstance(provider_freshness, dict) else {}
    logger.info(
        "Legal provider refresh freshness observed",
        component="LegalProviderObservability",
        operation=operation,
        business_id=business_id,
        matter_id=matter_id,
        provider=provider,
        request_kind=request_kind,
        request_id=request_id,
        snapshot_id=snapshot_id,
        cnr_hash=cnr_hash,
        freshness_decision=freshness.get("decision"),
        freshness_reason=freshness.get("reason"),
        refresh_requested_at=freshness.get("refresh_requested_at"),
        baseline_provider_data_modified_at=freshness.get("baseline_provider_data_modified_at"),
        latest_observed_provider_data_modified_at=freshness.get(
            "latest_observed_provider_data_modified_at"
        ),
        poll_attempts=freshness.get("poll_attempts"),
        elapsed_seconds=freshness.get("elapsed_seconds"),
        detail_request_ids=(freshness.get("detail_request_ids") or [])[:8],
        baseline_raw_payload_hash=freshness.get("baseline_raw_payload_hash"),
        observed_raw_payload_hash=freshness.get("observed_raw_payload_hash"),
        baseline_source_view_hash=freshness.get("baseline_source_view_hash"),
        observed_source_view_hash=freshness.get("observed_source_view_hash"),
    )
