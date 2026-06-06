"""Freshness proof for eCourts refresh workflows.

Refresh acceptance, Case Detail availability, and fresh court truth are three
different states. This module owns the narrow proof step so import/sync code
does not treat a successful GET as a refreshed court record unless the provider
modified timestamp or canonical source view proves it.

Why this exists:
- eCourts refresh is asynchronous. A POST refresh ACK means "scrape queued",
  not "the next Case Detail is fresh."
- `entityInfo.dateModified` advancing is the primary freshness proof. Source
  view hash change is a secondary proof when provider timestamp evidence is
  unavailable or malformed.
- `provider_data_modified_at` is diagnostic freshness evidence. It must not be
  used as material source truth for Legal summary/source hashes.

Operator/developer reference:
`ominsights-docs/verticals/legal/LEGAL_ECOURTS_REFRESH_FRESHNESS_PROOF_2026_06_02.md`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal

EcourtsRefreshFreshnessDecision = Literal[
    "freshness_proven",
    "still_refreshing",
    "not_found_after_refresh",
    "refresh_timeout",
    "provider_unavailable",
    "unverified_case_detail",
]


@dataclass(frozen=True)
class EcourtsRefreshFreshnessBaseline:
    """Evidence known before/at the provider refresh request."""

    refresh_requested_at: datetime | None = None
    baseline_provider_data_modified_at: datetime | None = None
    baseline_raw_payload_hash: str | None = None
    baseline_source_view_hash: str | None = None
    max_wait_seconds: int | None = None


@dataclass(frozen=True)
class EcourtsRefreshFreshnessObservation:
    """Evidence observed from one post-refresh Case Detail response."""

    observed_at: datetime
    provider_data_modified_at: datetime | None = None
    raw_payload_hash: str | None = None
    source_view_hash: str | None = None
    detail_request_id: str | None = None


@dataclass(frozen=True)
class EcourtsRefreshFreshnessResult:
    """Provider freshness decision plus support/debug metadata."""

    decision: EcourtsRefreshFreshnessDecision
    reason: str
    observation: EcourtsRefreshFreshnessObservation
    baseline: EcourtsRefreshFreshnessBaseline

    @property
    def proven(self) -> bool:
        return self.decision == "freshness_proven"

    def to_provider_transport(self) -> dict[str, Any]:
        elapsed_seconds = _elapsed_seconds(
            self.baseline.refresh_requested_at,
            self.observation.observed_at,
        )
        return {
            "decision": self.decision,
            "reason": self.reason,
            "refresh_requested_at": _iso(self.baseline.refresh_requested_at),
            "baseline_provider_data_modified_at": _iso(
                self.baseline.baseline_provider_data_modified_at
            ),
            "first_observed_provider_data_modified_at": _iso(
                self.observation.provider_data_modified_at
            ),
            "latest_observed_provider_data_modified_at": _iso(
                self.observation.provider_data_modified_at
            ),
            "first_observed_at": _iso(self.observation.observed_at),
            "latest_observed_at": _iso(self.observation.observed_at),
            "observed_at": _iso(self.observation.observed_at),
            "detail_request_ids": (
                [self.observation.detail_request_id]
                if self.observation.detail_request_id
                else []
            ),
            "poll_attempts": 1,
            "stable_observation_count": 1,
            "elapsed_seconds": elapsed_seconds,
            "baseline_raw_payload_hash": self.baseline.baseline_raw_payload_hash,
            "observed_raw_payload_hash": self.observation.raw_payload_hash,
            "first_raw_payload_hash": self.observation.raw_payload_hash,
            "latest_raw_payload_hash": self.observation.raw_payload_hash,
            "baseline_source_view_hash": self.baseline.baseline_source_view_hash,
            "observed_source_view_hash": self.observation.source_view_hash,
            "first_source_view_hash": self.observation.source_view_hash,
            "latest_source_view_hash": self.observation.source_view_hash,
        }


def evaluate_refresh_freshness(
    *,
    baseline: EcourtsRefreshFreshnessBaseline,
    observation: EcourtsRefreshFreshnessObservation,
) -> EcourtsRefreshFreshnessResult:
    """Return whether a post-refresh Case Detail response is safe to consume."""

    observed_modified = observation.provider_data_modified_at
    baseline_modified = baseline.baseline_provider_data_modified_at

    if observed_modified and baseline_modified and observed_modified > baseline_modified:
        return EcourtsRefreshFreshnessResult(
            decision="freshness_proven",
            reason="provider_date_modified_advanced",
            observation=observation,
            baseline=baseline,
        )
    if (
        observation.source_view_hash
        and baseline.baseline_source_view_hash
        and observation.source_view_hash != baseline.baseline_source_view_hash
    ):
        return EcourtsRefreshFreshnessResult(
            decision="freshness_proven",
            reason="source_view_hash_changed",
            observation=observation,
            baseline=baseline,
        )
    if (
        observation.raw_payload_hash
        and baseline.baseline_raw_payload_hash
        and observation.raw_payload_hash != baseline.baseline_raw_payload_hash
        and not baseline.baseline_source_view_hash
    ):
        return EcourtsRefreshFreshnessResult(
            decision="freshness_proven",
            reason="raw_payload_hash_changed_without_source_baseline",
            observation=observation,
            baseline=baseline,
        )

    if _timed_out(baseline, observation.observed_at):
        return EcourtsRefreshFreshnessResult(
            decision="refresh_timeout",
            reason=_pending_reason(baseline, observation),
            observation=observation,
            baseline=baseline,
        )
    return EcourtsRefreshFreshnessResult(
        decision="still_refreshing",
        reason=_pending_reason(baseline, observation),
        observation=observation,
        baseline=baseline,
    )


def merge_provider_freshness(
    existing: dict[str, Any] | None,
    latest: dict[str, Any] | None,
    *,
    max_observations: int = 8,
) -> dict[str, Any]:
    """Merge freshness metadata without growing snapshots unboundedly."""

    if not latest:
        return dict(existing or {})
    merged = dict(existing or {})
    observations = list(merged.get("observations") or [])
    latest_observation = {
        "decision": latest.get("decision"),
        "reason": latest.get("reason"),
        "observed_at": latest.get("observed_at"),
        "provider_data_modified_at": latest.get("latest_observed_provider_data_modified_at"),
        "raw_payload_hash": latest.get("observed_raw_payload_hash"),
        "source_view_hash": latest.get("observed_source_view_hash"),
        "detail_request_ids": latest.get("detail_request_ids") or [],
    }
    observations.append(latest_observation)
    observations = observations[-max_observations:]
    first_observed_at = (
        merged.get("first_observed_at")
        or latest.get("first_observed_at")
        or latest.get("observed_at")
    )
    first_provider_data_modified_at = (
        merged.get("first_observed_provider_data_modified_at")
        or latest.get("first_observed_provider_data_modified_at")
        or latest.get("latest_observed_provider_data_modified_at")
    )
    first_raw_payload_hash = (
        merged.get("first_raw_payload_hash")
        or latest.get("first_raw_payload_hash")
        or latest.get("observed_raw_payload_hash")
    )
    first_source_view_hash = (
        merged.get("first_source_view_hash")
        or latest.get("first_source_view_hash")
        or latest.get("observed_source_view_hash")
    )
    latest_provider_data_modified_at = latest.get("latest_observed_provider_data_modified_at")
    latest_raw_payload_hash = latest.get("latest_raw_payload_hash") or latest.get("observed_raw_payload_hash")
    latest_source_view_hash = latest.get("latest_source_view_hash") or latest.get("observed_source_view_hash")
    stable_observation_count = _stable_observation_count(
        observations,
        provider_data_modified_at=first_provider_data_modified_at,
        raw_payload_hash=first_raw_payload_hash,
        source_view_hash=first_source_view_hash,
    )
    merged.update(
        {
            key: value
            for key, value in latest.items()
            if key
            not in {
                "poll_attempts",
                "detail_request_ids",
                "first_observed_at",
                "first_observed_provider_data_modified_at",
                "first_raw_payload_hash",
                "first_source_view_hash",
            }
        }
    )
    merged["first_observed_at"] = first_observed_at
    merged["latest_observed_at"] = latest.get("latest_observed_at") or latest.get("observed_at")
    merged["first_observed_provider_data_modified_at"] = first_provider_data_modified_at
    merged["latest_observed_provider_data_modified_at"] = latest_provider_data_modified_at
    merged["first_raw_payload_hash"] = first_raw_payload_hash
    merged["latest_raw_payload_hash"] = latest_raw_payload_hash
    merged["first_source_view_hash"] = first_source_view_hash
    merged["latest_source_view_hash"] = latest_source_view_hash
    merged["stable_observation_count"] = stable_observation_count
    merged["observations"] = observations
    merged["poll_attempts"] = len(observations)
    detail_request_ids: list[str] = []
    for item in observations:
        for request_id in item.get("detail_request_ids") or []:
            if request_id and request_id not in detail_request_ids:
                detail_request_ids.append(request_id)
    merged["detail_request_ids"] = detail_request_ids[-max_observations:]
    return merged


def _pending_reason(
    baseline: EcourtsRefreshFreshnessBaseline,
    observation: EcourtsRefreshFreshnessObservation,
) -> str:
    if observation.provider_data_modified_at is None:
        return "provider_date_modified_missing_or_malformed"
    if baseline.baseline_provider_data_modified_at is not None:
        return "provider_date_modified_not_advanced"
    if baseline.refresh_requested_at is not None:
        return "first_import_observation_without_saved_baseline"
    return "no_refresh_baseline"


def _stable_observation_count(
    observations: list[dict[str, Any]],
    *,
    provider_data_modified_at: Any,
    raw_payload_hash: Any,
    source_view_hash: Any,
) -> int:
    count = 0
    for item in observations:
        if item.get("provider_data_modified_at") != provider_data_modified_at:
            continue
        if raw_payload_hash and item.get("raw_payload_hash") != raw_payload_hash:
            continue
        if source_view_hash and item.get("source_view_hash") != source_view_hash:
            continue
        count += 1
    return count


def _timed_out(
    baseline: EcourtsRefreshFreshnessBaseline,
    observed_at: datetime,
) -> bool:
    if baseline.max_wait_seconds is None or baseline.refresh_requested_at is None:
        return False
    return _elapsed_seconds(baseline.refresh_requested_at, observed_at) >= baseline.max_wait_seconds


def _elapsed_seconds(start: datetime | None, end: datetime | None) -> int | None:
    if not start or not end:
        return None
    start = _utc(start)
    end = _utc(end)
    return max(int((end - start).total_seconds()), 0)


def _iso(value: datetime | None) -> str | None:
    return _utc(value).isoformat() if value else None


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
