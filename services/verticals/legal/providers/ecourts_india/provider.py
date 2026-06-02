"""Legal-owned eCourts provider service.

This class implements the Legal court-data port by composing a thin raw eCourts
HTTP adapter with Legal-owned normalization. That keeps third-party transport
replaceable while all provider meaning stays in the Legal service boundary.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from models.verticals.legal import LegalProviderSource
from services.verticals.legal.errors import LegalProviderError
from services.verticals.legal.ports.outbound import EcourtsIndiaRawClientPort
from services.verticals.legal.providers.ecourts_india.freshness import (
    EcourtsRefreshFreshnessBaseline,
    EcourtsRefreshFreshnessObservation,
    EcourtsRefreshFreshnessResult,
    evaluate_refresh_freshness,
)
from services.verticals.legal.providers.ecourts_india.normalizer import (
    EcourtsIndiaCaseNormalizer,
)
from services.verticals.legal.providers.ecourts_india.source_view import (
    EcourtsIndiaSourceViewBuilder,
)


class EcourtsIndiaCourtDataProvider:
    """Normalize raw eCourts payloads into Legal provider results."""

    PROVIDER = LegalProviderSource.ecourts_india
    REFRESH_POLL_ATTEMPTS = 3
    REFRESH_POLL_DELAY_SECONDS = 10

    def __init__(
        self,
        client: EcourtsIndiaRawClientPort,
        *,
        normalizer: EcourtsIndiaCaseNormalizer | None = None,
    ):
        self._client = client
        self._normalizer = normalizer or EcourtsIndiaCaseNormalizer(base_url=client.base_url)

    async def fetch_case_by_cnr(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._client.fetch_case_by_cnr_raw(
            cnr_number,
            request_id=request_id,
        )
        return self._normalize_case_detail(
            raw,
            request_kind="case_by_cnr",
            include_raw=include_raw,
        )

    async def search_cases(
        self,
        query: str,
        *,
        request_id: str,
        page: int = 1,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._client.search_cases_raw(
            query,
            request_id=request_id,
            page=page,
        )
        data = self._response_data(raw)
        warnings = self._warnings_for_missing(
            data,
            [("results", "Search results were not present")],
        )
        results = data.get("results") or data.get("cases") or data.get("items") or []
        return {
            "results": results,
            "warnings": warnings,
            "snapshot": self._snapshot(
                raw=raw,
                normalized={"results": results},
                request_kind="case_search",
                include_raw=include_raw,
                warnings=warnings,
            ),
        }

    async def refresh_case(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        result = await self.refresh_case_detail(
            cnr_number,
            request_id=request_id,
            include_raw=include_raw,
        )
        if result.get("court_record_facts") is not None:
            return result
        raise LegalProviderError(
            code="LEGAL_PROVIDER_REFRESH_PENDING",
            message="Court data refresh was accepted, but refreshed case detail is not available yet.",
            provider=self.PROVIDER.value,
            status_code=202,
        )

    async def refresh_case_detail(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
        freshness_baseline: dict[str, Any] | EcourtsRefreshFreshnessBaseline | None = None,
    ) -> dict[str, Any]:
        """Request provider refresh, then normalize the refreshed Case Detail.

        eCourtsIndia documents refresh as an async scrape request: the refresh
        response is transport state, while Case Detail is the full case record to
        normalize. This method preserves that distinction by returning either a
        normalized Case Detail result or an explicit refresh-pending result with
        the refresh-request snapshot.
        """
        raw = await self._client.refresh_case_raw(
            cnr_number,
            request_id=request_id,
        )
        refresh_requested_at = datetime.now(timezone.utc)
        data = self._response_data(raw)
        if self._is_refresh_ack(data):
            baseline = self._freshness_baseline(
                freshness_baseline,
                refresh_requested_at=refresh_requested_at,
            )
            refresh_request = self._refresh_request_result(
                raw=raw,
                cnr_number=cnr_number,
                include_raw=include_raw,
                freshness_baseline=baseline,
            )
            try:
                result = await self._fetch_after_refresh_ack(
                    cnr_number,
                    request_id=request_id,
                    include_raw=include_raw,
                    freshness_baseline=baseline,
                )
            except LegalProviderError as exc:
                if exc.code in {
                    "LEGAL_PROVIDER_NOT_FOUND",
                    "LEGAL_PROVIDER_UNAVAILABLE",
                    "LEGAL_PROVIDER_REFRESH_PENDING",
                }:
                    provider_freshness = getattr(exc, "provider_freshness", None)
                    status = "refresh_requested"
                    if exc.code == "LEGAL_PROVIDER_NOT_FOUND":
                        status = "not_found_after_refresh"
                    elif (
                        isinstance(provider_freshness, dict)
                        and provider_freshness.get("decision") == "refresh_timeout"
                    ):
                        status = "refresh_timeout"
                    return self._refresh_request_result(
                        raw=raw,
                        cnr_number=cnr_number,
                        include_raw=include_raw,
                        status=status,
                        warning=exc,
                        freshness_baseline=baseline,
                        provider_freshness=provider_freshness,
                    )
                raise
            result["refresh_status"] = "refreshed_case_detail"
            result["refresh_request"] = refresh_request
            return result
        result = self._normalize_case_detail(
            raw,
            request_kind="case_refresh",
            include_raw=include_raw,
        )
        result["refresh_status"] = "refreshed_case_detail"
        baseline = self._freshness_baseline(
            freshness_baseline,
            refresh_requested_at=refresh_requested_at,
        )
        if baseline:
            result = self._with_refresh_freshness(
                result,
                baseline=baseline,
                detail_request_id=request_id,
            )
        return result

    async def request_case_refresh(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._client.refresh_case_raw(
            cnr_number,
            request_id=request_id,
        )
        data = self._response_data(raw)
        if not self._is_refresh_ack(data):
            result = self._normalize_case_detail(
                raw,
                request_kind="case_refresh",
                include_raw=include_raw,
            )
            result["refresh_status"] = "refreshed_case_detail"
            return result
        return self._refresh_request_result(
            raw=raw,
            cnr_number=cnr_number,
            include_raw=include_raw,
        )

    async def fetch_case_detail_after_refresh(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
        freshness_baseline: dict[str, Any] | EcourtsRefreshFreshnessBaseline | None = None,
    ) -> dict[str, Any]:
        """Fetch Case Detail after an import refresh request has been accepted."""
        raw = await self._client.fetch_case_by_cnr_raw(
            cnr_number,
            request_id=request_id,
        )
        result = self._normalize_case_detail(
            raw,
            request_kind="case_refresh",
            include_raw=include_raw,
        )
        result["refresh_status"] = "refreshed_case_detail"
        baseline = self._freshness_baseline(freshness_baseline)
        if baseline:
            result = self._with_refresh_freshness(
                result,
                baseline=baseline,
                detail_request_id=request_id,
            )
        return result

    def _refresh_request_result(
        self,
        *,
        raw: dict[str, Any] | list[Any],
        cnr_number: str,
        include_raw: bool,
        status: str = "refresh_requested",
        warning: LegalProviderError | None = None,
        freshness_baseline: EcourtsRefreshFreshnessBaseline | None = None,
        provider_freshness: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        data = self._response_data(raw)
        retry_after_seconds = (
            self._positive_int(
                self._first_present(
                    data,
                    ["retryAfterSeconds", "retry_after_seconds", "retryAfter"],
                )
            )
            or 10
        )
        normalized = {
            "status": status,
            "cnr_number": cnr_number.strip().upper(),
            "retry_after_seconds": retry_after_seconds,
            "provider_transport": {
                "operation": "case_refresh",
                "provider_status": self._first_present(data, ["status", "state"]),
                "provider_message": self._first_present(data, ["message", "detail"]),
                "estimated_time": self._first_present(
                    data,
                    ["estimatedTime", "estimated_time", "eta"],
                ),
                "refresh_requested_at": (
                    freshness_baseline.refresh_requested_at.isoformat()
                    if freshness_baseline and freshness_baseline.refresh_requested_at
                    else None
                ),
                "provider_freshness": provider_freshness or {},
            },
        }
        warnings = (
            [
                self._warning(
                    warning.code,
                    warning.message,
                    "case_detail_after_refresh",
                )
            ]
            if warning
            else []
        )
        return {
            **normalized,
            "accepted": True,
            "warnings": warnings,
            "snapshot": self._snapshot(
                raw=raw,
                normalized=normalized,
                request_kind="case_refresh_request",
                include_raw=include_raw,
                warnings=warnings,
            ),
        }

    async def fetch_orders(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        normalized = await self.fetch_case_by_cnr(
            cnr_number,
            request_id=request_id,
            include_raw=include_raw,
        )
        return {
            "orders": normalized["orders"],
            "warnings": normalized["warnings"],
            "snapshot": normalized["snapshot"],
        }

    def normalize_retained_case_detail(
        self,
        raw: dict[str, Any],
        *,
        request_kind: str = "retained_case_detail",
    ) -> dict[str, Any]:
        """Normalize a stored provider payload without making a provider call."""
        return self._normalize_case_detail(
            raw,
            request_kind=request_kind,
            include_raw=False,
        )

    async def fetch_cause_list(
        self,
        params: dict[str, Any],
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._client.fetch_cause_list_raw(
            params,
            request_id=request_id,
        )
        data = self._response_data(raw)
        normalized = {"items": data.get("items") or data.get("results") or data.get("causeList") or []}
        return {
            **normalized,
            "warnings": [],
            "snapshot": self._snapshot(
                raw=raw,
                normalized=normalized,
                request_kind="cause_list",
                include_raw=include_raw,
                warnings=[],
            ),
        }

    async def fetch_court_structure(
        self,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._client.fetch_court_structure_raw(request_id=request_id)
        data = self._response_data(raw)
        normalized = {"states": data.get("states") or data.get("items") or data}
        return {
            **normalized,
            "warnings": [],
            "snapshot": self._snapshot(
                raw=raw,
                normalized=normalized,
                request_kind="court_structure",
                include_raw=include_raw,
                warnings=[],
            ),
        }

    async def _fetch_after_refresh_ack(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool,
        freshness_baseline: EcourtsRefreshFreshnessBaseline,
    ) -> dict[str, Any]:
        """Poll case detail after the provider accepts an async refresh request."""
        last_error: LegalProviderError | None = None
        last_freshness: dict[str, Any] | None = None
        for attempt in range(self.REFRESH_POLL_ATTEMPTS):
            await asyncio.sleep(self.REFRESH_POLL_DELAY_SECONDS)
            detail_request_id = f"{request_id}-detail-{attempt + 1}"
            try:
                result = await self.fetch_case_detail_after_refresh(
                    cnr_number,
                    request_id=detail_request_id,
                    include_raw=include_raw,
                    freshness_baseline=freshness_baseline,
                )
            except LegalProviderError as exc:
                if exc.code != "LEGAL_PROVIDER_NOT_FOUND":
                    raise
                last_error = exc
                continue
            freshness = result.get("refresh_freshness")
            if isinstance(freshness, dict):
                last_freshness = freshness
                if freshness.get("decision") == "freshness_proven":
                    return result
                if freshness.get("decision") == "refresh_timeout":
                    break
                continue
            return result
        error = LegalProviderError(
            code="LEGAL_PROVIDER_REFRESH_PENDING",
            message="Court data refresh was accepted, but refreshed case detail is not available yet.",
            provider=self.PROVIDER.value,
            status_code=202,
        )
        if last_freshness:
            setattr(error, "provider_freshness", last_freshness)
        elif last_error:
            setattr(error, "provider_last_error_code", last_error.code)
        raise error

    def _normalize_case_detail(
        self,
        raw: dict[str, Any],
        *,
        request_kind: str,
        include_raw: bool,
    ) -> dict[str, Any]:
        return self._normalizer.normalize_case_detail(
            raw,
            request_kind=request_kind,
            include_raw=include_raw,
        )

    def _response_data(self, raw: Any) -> dict[str, Any]:
        return self._normalizer.response_data(raw)

    def _is_refresh_ack(self, data: dict[str, Any]) -> bool:
        return self._normalizer.is_refresh_ack(data)

    def _snapshot(self, **kwargs: Any):
        return self._normalizer.snapshot(**kwargs)

    def _warnings_for_missing(self, *args: Any, **kwargs: Any):
        return self._normalizer.warnings_for_missing(*args, **kwargs)

    def _first_present(self, *args: Any, **kwargs: Any):
        return self._normalizer.first_present(*args, **kwargs)

    def _positive_int(self, *args: Any, **kwargs: Any):
        return self._normalizer.positive_int(*args, **kwargs)

    def _warning(self, *args: Any, **kwargs: Any):
        return self._normalizer.warning(*args, **kwargs)

    def _freshness_baseline(
        self,
        value: dict[str, Any] | EcourtsRefreshFreshnessBaseline | None,
        *,
        refresh_requested_at: datetime | None = None,
    ) -> EcourtsRefreshFreshnessBaseline | None:
        if value is None and refresh_requested_at is None:
            return None
        if isinstance(value, EcourtsRefreshFreshnessBaseline):
            if refresh_requested_at and value.refresh_requested_at is None:
                return EcourtsRefreshFreshnessBaseline(
                    refresh_requested_at=refresh_requested_at,
                    baseline_provider_data_modified_at=value.baseline_provider_data_modified_at,
                    baseline_raw_payload_hash=value.baseline_raw_payload_hash,
                    baseline_source_view_hash=value.baseline_source_view_hash,
                    max_wait_seconds=value.max_wait_seconds,
                )
            return value
        payload = dict(value or {})
        return EcourtsRefreshFreshnessBaseline(
            refresh_requested_at=self._datetime_value(
                payload.get("refresh_requested_at") or refresh_requested_at
            ),
            baseline_provider_data_modified_at=self._datetime_value(
                payload.get("baseline_provider_data_modified_at")
                or payload.get("provider_data_modified_at")
            ),
            baseline_raw_payload_hash=self._string_or_none(payload.get("baseline_raw_payload_hash")),
            baseline_source_view_hash=self._string_or_none(payload.get("baseline_source_view_hash")),
            max_wait_seconds=self._positive_int(payload.get("max_wait_seconds")),
        )

    def _with_refresh_freshness(
        self,
        result: dict[str, Any],
        *,
        baseline: EcourtsRefreshFreshnessBaseline,
        detail_request_id: str,
    ) -> dict[str, Any]:
        snapshot = result.get("snapshot")
        raw_payload = getattr(snapshot, "raw_payload", None)
        source_view_builder = EcourtsIndiaSourceViewBuilder()
        raw_payload_hash = source_view_builder.raw_payload_hash(raw_payload)
        source_view = source_view_builder.build(raw_payload)
        facts = result.get("court_record_facts")
        observed_modified = getattr(facts, "provider_data_modified_at", None)
        observation = EcourtsRefreshFreshnessObservation(
            observed_at=datetime.now(timezone.utc),
            provider_data_modified_at=observed_modified,
            raw_payload_hash=raw_payload_hash,
            source_view_hash=source_view.get("source_view_hash"),
            detail_request_id=detail_request_id,
        )
        freshness_result = evaluate_refresh_freshness(
            baseline=baseline,
            observation=observation,
        )
        return self._attach_refresh_freshness(result, freshness_result)

    def _attach_refresh_freshness(
        self,
        result: dict[str, Any],
        freshness_result: EcourtsRefreshFreshnessResult,
    ) -> dict[str, Any]:
        freshness = freshness_result.to_provider_transport()
        provider_transport = dict(result.get("provider_transport") or {})
        provider_transport["provider_freshness"] = freshness
        return {
            **result,
            "refresh_freshness": freshness,
            "provider_transport": provider_transport,
        }

    def _datetime_value(self, value: Any) -> datetime | None:
        if isinstance(value, datetime):
            if value.tzinfo is None:
                return value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc)
        if value in (None, ""):
            return None
        text = str(value).replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _string_or_none(self, value: Any) -> str | None:
        text = self._normalizer.string(value)
        return text or None

    def _redact(self, value: Any) -> Any:
        return self._normalizer.redact(value)
