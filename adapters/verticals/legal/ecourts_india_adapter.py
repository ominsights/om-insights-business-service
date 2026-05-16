"""eCourtsIndia court lifecycle provider adapter."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from hashlib import sha256
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urljoin, urlparse

import httpx

from models.verticals.legal import (
    CourtType,
    LegalChangeSignalDraft,
    LegalCourtImportSnapshot,
    LegalCourtOrderDraft,
    LegalMatterImportDraft,
    LegalProviderSource,
    LegalProviderTrustState,
    LegalProviderWarning,
    LegalTimelineEventDraft,
    is_disposed_court_status,
)
from services.verticals.legal.policies.court_practitioner_signals import (
    status_text_as_proceeding_stage,
)
from services.verticals.legal.policies.provider_identity import (
    provider_filename_key,
    strip_cnr_filename_prefix,
)
from services.verticals.legal.policies.timeline_intelligence import (
    classify_timeline_context,
)

from .exceptions import LegalProviderError

if TYPE_CHECKING:
    from services.verticals.legal.config import LegalVerticalSettings

logger = logging.getLogger(__name__)

SECRET_KEY_PARTS = (
    "token",
    "authorization",
    "api_key",
    "apikey",
    "password",
    "secret",
    "credential",
)

GENERIC_COURT_VALUES = {
    "-",
    "--",
    "NA",
    "N/A",
    "NONE",
    "NULL",
    "UNKNOWN",
    "NOT AVAILABLE",
    "NOT APPLICABLE",
    "NOT KNOWN",
    "UNAVAILABLE",
}

PROVIDER_TRANSPORT_STATUS_VALUES = {
    "COMPLETED",
    "ERROR",
    "FAILED",
    "OK",
    "PROCESSING",
    "QUEUED",
    "REQUESTED",
    "SUCCESS",
}


class EcourtsIndiaCourtDataAdapter:
    """HTTP adapter and normalizer for eCourtsIndia court data."""

    PROVIDER = LegalProviderSource.ecourts_india
    REFRESH_POLL_ATTEMPTS = 3
    REFRESH_POLL_DELAY_SECONDS = 10

    def __init__(self, settings: "LegalVerticalSettings"):
        self._settings = settings
        self._base_url = settings.ecourts_india_base_url.rstrip("/")
        self._timeout = settings.ecourts_india_timeout_seconds

    async def fetch_case_by_cnr(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._get(
            f"/api/partner/case/{cnr_number.strip()}",
            request_id=request_id,
        )
        return self._normalize_case_detail(
            raw, request_kind="case_by_cnr", include_raw=include_raw
        )

    async def search_cases(
        self,
        query: str,
        *,
        request_id: str,
        page: int = 1,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._get(
            "/api/partner/search",
            request_id=request_id,
            params={"query": query, "page": page, "pageSize": 20},
        )
        data = self._response_data(raw)
        warnings = self._warnings_for_missing(
            data, [("results", "Search results were not present")]
        )
        return {
            "results": data.get("results")
            or data.get("cases")
            or data.get("items")
            or [],
            "warnings": warnings,
            "snapshot": self._snapshot(
                raw=raw,
                normalized={
                    "results": data.get("results")
                    or data.get("cases")
                    or data.get("items")
                    or []
                },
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
        raw = await self._request(
            "POST",
            f"/api/partner/case/{cnr_number.strip()}/refresh",
            request_id=request_id,
        )
        data = self._response_data(raw)
        if self._is_refresh_ack(data):
            return await self._fetch_after_refresh_ack(
                cnr_number,
                request_id=request_id,
                include_raw=include_raw,
            )
        return self._normalize_case_detail(
            raw, request_kind="case_refresh", include_raw=include_raw
        )

    async def request_case_refresh(
        self,
        cnr_number: str,
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._request(
            "POST",
            f"/api/partner/case/{cnr_number.strip()}/refresh",
            request_id=request_id,
        )
        data = self._response_data(raw)
        retry_after_seconds = (
            self._positive_int(
                self._first_present(
                    data, ["retryAfterSeconds", "retry_after_seconds", "retryAfter"]
                )
            )
            or 10
        )
        normalized = {
            "status": "refresh_requested",
            "cnr_number": cnr_number.strip().upper(),
            "retry_after_seconds": retry_after_seconds,
        }
        return {
            **normalized,
            "accepted": True,
            "warnings": [],
            "snapshot": self._snapshot(
                raw=raw,
                normalized=normalized,
                request_kind="case_refresh_request",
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
    ) -> dict[str, Any]:
        """Poll case detail after the provider accepts an async refresh request."""
        last_error: LegalProviderError | None = None
        for attempt in range(self.REFRESH_POLL_ATTEMPTS):
            await asyncio.sleep(self.REFRESH_POLL_DELAY_SECONDS)
            try:
                result = await self.fetch_case_by_cnr(
                    cnr_number,
                    request_id=f"{request_id}-detail-{attempt + 1}",
                    include_raw=include_raw,
                )
            except LegalProviderError as exc:
                if exc.code != "LEGAL_PROVIDER_NOT_FOUND":
                    raise
                last_error = exc
                continue
            snapshot = result.get("snapshot")
            if snapshot and hasattr(snapshot, "model_copy"):
                result["snapshot"] = snapshot.model_copy(
                    update={"request_kind": "case_refresh"}
                )
            return result
        if last_error:
            raise last_error
        raise LegalProviderError(
            code="LEGAL_PROVIDER_UNAVAILABLE",
            message="Court data refresh was accepted, but refreshed case detail is not available yet.",
            provider=self.PROVIDER.value,
            status_code=202,
        )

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

    def normalize_cached_case_detail(
        self,
        raw: dict[str, Any],
        *,
        request_kind: str = "cached_case_detail",
    ) -> dict[str, Any]:
        """Normalize a stored provider payload without making a provider call."""
        return self._normalize_case_detail(
            raw, request_kind=request_kind, include_raw=False
        )

    async def fetch_cause_list(
        self,
        params: dict[str, Any],
        *,
        request_id: str,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        raw = await self._get(
            "/api/partner/causelist/search", request_id=request_id, params=params
        )
        data = self._response_data(raw)
        normalized = {
            "items": data.get("items")
            or data.get("results")
            or data.get("causeList")
            or []
        }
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
        raw = await self._get(
            "/api/CauseList/court-structure/states",
            request_id=request_id,
            auth_required=False,
        )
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

    async def _get(
        self,
        path: str,
        *,
        request_id: str,
        params: dict[str, Any] | None = None,
        auth_required: bool = True,
    ) -> Any:
        return await self._request(
            "GET",
            path,
            request_id=request_id,
            params=params,
            auth_required=auth_required,
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        request_id: str,
        params: dict[str, Any] | None = None,
        auth_required: bool = True,
    ) -> Any:
        headers = {"Accept": "application/json", "X-Correlation-Id": request_id}
        request_params = dict(params or {})
        token = self._settings.ecourts_india_api_token
        if auth_required and not token:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_CONFIGURED",
                message="Court data provider is not configured for this environment.",
                provider=self.PROVIDER.value,
                status_code=503,
            )

        if auth_required:
            auth_mode = self._settings.ecourts_india_auth_mode.strip().lower()
            if auth_mode == "query_param":
                request_params[self._settings.ecourts_india_api_key_query_param] = token
            elif auth_mode == "header":
                headers["X-API-Key"] = str(token)
            else:
                headers["Authorization"] = f"Bearer {token}"

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.request(
                    method,
                    f"{self._base_url}{path}",
                    headers=headers,
                    params=request_params,
                )
        except httpx.TimeoutException as exc:
            logger.warning(
                "legal_provider_timeout",
                extra={
                    "provider": self.PROVIDER.value,
                    "request_id": request_id,
                    "method": method,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_TIMEOUT",
                message="The court data provider timed out",
                provider=self.PROVIDER.value,
                status_code=504,
            ) from exc
        except httpx.RequestError as exc:
            logger.warning(
                "legal_provider_unavailable",
                extra={
                    "provider": self.PROVIDER.value,
                    "request_id": request_id,
                    "method": method,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_UNAVAILABLE",
                message="The court data provider is unavailable",
                provider=self.PROVIDER.value,
                status_code=502,
            ) from exc

        return self._json_or_error(response, request_id=request_id, method=method)

    def _json_or_error(
        self, response: httpx.Response, *, request_id: str, method: str
    ) -> Any:
        if response.status_code == 429:
            logger.warning(
                "legal_provider_rate_limited",
                extra={
                    "provider": self.PROVIDER.value,
                    "request_id": request_id,
                    "method": method,
                    "status_code": response.status_code,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_RATE_LIMITED",
                message="The court data provider rate limit was reached",
                provider=self.PROVIDER.value,
                status_code=429,
                retry_after_seconds=self._retry_after(response),
            )
        if response.status_code == 404:
            logger.warning(
                "legal_provider_not_found",
                extra={
                    "provider": self.PROVIDER.value,
                    "request_id": request_id,
                    "method": method,
                    "status_code": response.status_code,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_FOUND",
                message="The court record was not found",
                provider=self.PROVIDER.value,
                status_code=404,
            )
        if response.status_code >= 400:
            logger.warning(
                "legal_provider_http_error",
                extra={
                    "provider": self.PROVIDER.value,
                    "request_id": request_id,
                    "method": method,
                    "status_code": response.status_code,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_BAD_RESPONSE",
                message="The court data provider returned an error",
                provider=self.PROVIDER.value,
                status_code=502,
            )
        try:
            payload = response.json()
        except ValueError as exc:
            logger.warning(
                "legal_provider_unreadable_response",
                extra={
                    "provider": self.PROVIDER.value,
                    "request_id": request_id,
                    "method": method,
                    "status_code": response.status_code,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_BAD_RESPONSE",
                message="The court data provider returned an unreadable response",
                provider=self.PROVIDER.value,
                status_code=502,
            ) from exc
        if not isinstance(payload, (dict, list)):
            logger.warning(
                "legal_provider_unexpected_response",
                extra={
                    "provider": self.PROVIDER.value,
                    "request_id": request_id,
                    "method": method,
                    "status_code": response.status_code,
                    "payload_type": type(payload).__name__,
                },
            )
            raise LegalProviderError(
                code="LEGAL_PROVIDER_BAD_RESPONSE",
                message="The court data provider returned an unexpected response",
                provider=self.PROVIDER.value,
                status_code=502,
            )
        return payload

    def _normalize_case_detail(
        self,
        raw: dict[str, Any],
        *,
        request_kind: str,
        include_raw: bool,
    ) -> dict[str, Any]:
        data = self._response_data(raw)
        if self._looks_not_found(data):
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_FOUND",
                message="The court record was not found",
                provider=self.PROVIDER.value,
                status_code=404,
            )
        status_text = self._court_status_text(data)
        is_disposed = is_disposed_court_status(status_text)
        warnings = self._warnings_for_missing_aliases(
            data,
            [
                (["cnr", "cnrNumber", "cino"], "CNR number was not present", "cnr"),
                (
                    ["nextDate", "next_date", "dateNextList", "nextHearingDate"],
                    "Next date was not present",
                    "next_date",
                ),
                (
                    ["caseType", "type", "caseTypeRaw"],
                    "Case type was not present",
                    "case_type",
                ),
            ],
        )
        if is_disposed:
            warnings = [warning for warning in warnings if warning.field != "next_date"]
        status_stage = status_text_as_proceeding_stage(status_text)
        court_stage = self._court_stage(data) or status_stage
        current_purpose = self._current_purpose(data) or court_stage
        matter = LegalMatterImportDraft(
            provider=self.PROVIDER,
            provider_request_id=self._provider_request_id(raw),
            cnr_number=self._string(
                self._first_present(data, ["cnr", "cnrNumber", "cino"])
            ),
            court_type=self._court_type(data),
            court_name=self._string(
                self._first_present(data, ["courtName", "court", "establishmentName"])
            ),
            case_type=self._string(self._first_present(data, ["caseType", "type"])),
            case_type_full=self._string(
                self._first_present(data, ["caseTypeSub", "caseTypeDescription"])
            ),
            case_number=self._string(
                self._first_present(
                    data, ["caseNumber", "caseNo", "registrationNumber"]
                )
            ),
            filing_number=self._string(
                self._first_present(data, ["filingNumber", "filingNo"])
            ),
            registration_number=self._string(
                self._first_present(data, ["registrationNumber", "regNo"])
            ),
            status=status_text,
            stage=court_stage,
            current_purpose=current_purpose,
            title=self._case_title(data),
            petitioners=self._string_list(
                self._first_present(data, ["petitioners", "petitioner", "appellants"])
            ),
            respondents=self._string_list(
                self._first_present(data, ["respondents", "respondent"])
            ),
            advocates=self._string_list(
                self._first_present(
                    data,
                    ["advocates", "advocate", "counsels", "petitionerAdvocates"],
                )
            ),
            respondent_advocates=self._string_list(
                self._first_present(data, ["respondentAdvocates", "respondentCounsels"])
            ),
            acts_sections=self._string_list(
                self._first_present(
                    data, ["acts", "actsSections", "actsAndSections", "sections"]
                )
            ),
            next_date=self._string(
                self._first_present(
                    data, ["nextDate", "next_date", "dateNextList", "nextHearingDate"]
                )
            ),
            filing_date=self._string(
                self._first_present(data, ["filingDate", "filing_date"])
            ),
            registration_date=self._string(
                self._first_present(data, ["registrationDate", "registration_date"])
            ),
            decision_date=self._string(
                self._first_present(
                    data, ["decisionDate", "decision_date", "disposalDate"]
                )
            ),
            first_hearing_date=self._string(
                self._first_present(data, ["firstHearingDate", "first_hearing_date"])
            ),
            last_hearing_date=self._string(
                self._first_present(data, ["lastHearingDate", "last_hearing_date"])
            ),
            last_business_text=self._last_business_text(data),
            provider_data_modified_at=self._provider_data_modified_at(data),
            disposal_type=self._string(
                self._first_present(
                    data, ["disposalTypeRaw", "disposalType", "natureOfDisposal"]
                )
            ),
            contested_status=self._string(
                self._first_present(data, ["contestedStatus"])
            ),
            case_duration_days=self._positive_int(data.get("caseDurationDays")),
            hearing_count=self._positive_int(data.get("hearingCount")),
            order_count=self._positive_int(
                data.get("orderCount")
                or (
                    (data.get("interimOrderCount") or 0)
                    + (data.get("judgmentCount") or 0)
                )
            ),
            district=self._string(
                self._first_present(data, ["district", "districtName"])
            ),
            state=self._string(self._first_present(data, ["state", "stateName"])),
            judges=self._string_list(
                self._first_present(data, ["judges", "judge", "bench"])
            ),
            source_warnings=warnings,
            trust_state=(
                LegalProviderTrustState.ai_extracted_needs_review
                if not warnings
                else LegalProviderTrustState.cannot_determine
            ),
        )
        orders = self._orders(data)
        timeline = self._timeline_with_order_events(self._timeline_events(data), orders)
        change_signals = self._change_signals(matter, orders)
        normalized = {
            "matter": matter.model_dump(mode="json"),
            "timeline_events": [event.model_dump(mode="json") for event in timeline],
            "orders": [order.model_dump(mode="json") for order in orders],
            "obligation_candidates": [],
            "change_signals": [
                signal.model_dump(mode="json") for signal in change_signals
            ],
        }
        return {
            "matter": matter,
            "timeline_events": timeline,
            "orders": orders,
            "obligation_candidates": [],
            "change_signals": change_signals,
            "warnings": warnings,
            "snapshot": self._snapshot(
                raw=raw,
                normalized=normalized,
                request_kind=request_kind,
                include_raw=include_raw,
                warnings=warnings,
            ),
        }

    def _timeline_events(self, data: dict[str, Any]) -> list[LegalTimelineEventDraft]:
        """Normalize hearing history without trusting one provider field shape.

        eCourts-style providers commonly expose both a compact listing history
        and a richer "business on date" proceeding note. The rich note is what
        lawyers care about, but compact rows often carry cleaner purpose/judge
        fields. Merge by hearing date and fall back gracefully when either side
        is absent.
        """
        rich_entries = self._first_list(
            data,
            [
                "businessOnDateEntries",
                "business_on_date_entries",
                "businessOnDateDetails",
                "business_on_date_details",
                "businessDetails",
                "dailyProceedings",
                "proceedings",
            ],
        )
        compact_entries = self._first_list(
            data,
            [
                "historyOfCaseHearings",
                "case_history_details",
                "caseHistoryDetails",
                "hearingHistory",
                "hearing_history",
                "history",
                "caseHistory",
            ],
        )
        compact_by_date: dict[str, dict[str, Any]] = {}
        for item in compact_entries:
            if not isinstance(item, dict):
                continue
            date_key = self._timeline_event_date(item, rich=False)
            if date_key and date_key not in compact_by_date:
                compact_by_date[date_key] = item

        events: list[LegalTimelineEventDraft] = []
        rich_dates: set[str] = set()
        for index, item in enumerate(rich_entries):
            if not isinstance(item, dict):
                continue
            event_date = self._timeline_event_date(item, rich=True)
            if event_date:
                rich_dates.add(event_date)
            compact = compact_by_date.get(event_date or "")
            event = self._timeline_from_hearing_pair(
                rich=item,
                compact=compact,
                index=index,
                source_family="business_on_date",
            )
            if event:
                events.append(event)

        for index, item in enumerate(compact_entries):
            if not isinstance(item, dict):
                continue
            event_date = self._timeline_event_date(item, rich=False)
            if event_date and event_date in rich_dates:
                continue
            event = self._timeline_from_hearing_pair(
                rich=None,
                compact=item,
                index=index,
                source_family="hearing_history",
            )
            if event:
                events.append(event)
        return events

    def _timeline_from_hearing_pair(
        self,
        *,
        rich: dict[str, Any] | None,
        compact: dict[str, Any] | None,
        index: int,
        source_family: str,
    ) -> LegalTimelineEventDraft | None:
        primary = rich or compact
        if not primary:
            return None
        event_date = self._timeline_event_date(primary, rich=rich is not None)
        compact_date = self._timeline_event_date(compact or {}, rich=False)
        if not event_date:
            event_date = compact_date
        business_text = self._string(
            self._first_present(
                rich or {},
                [
                    "business",
                    "businessText",
                    "business_text",
                    "proceeding",
                    "proceedingText",
                    "description",
                    "remarks",
                    "order",
                    "orderText",
                    "dailyOrder",
                    "hearingOutcome",
                ],
            )
        )
        purpose = self._string(
            self._first_present(
                {**(compact or {}), **(rich or {})},
                [
                    "purposeOfListing",
                    "purpose_of_hearing",
                    "purpose",
                    "nextPurpose",
                    "next_purpose",
                    "stage",
                    "stageOfCase",
                    "status",
                ],
            )
        )
        next_purpose = self._specific_court_value(
            {**(compact or {}), **(rich or {})},
            [
                "nextPurpose",
                "next_purpose",
                "purposeOfListing",
                "purpose_of_hearing",
                "purpose",
                "stage",
                "stageOfCase",
            ],
        )
        judge = self._string(
            self._first_present(
                {**(compact or {}), **(rich or {})},
                [
                    "courtOf",
                    "court_of",
                    "judge",
                    "judgeName",
                    "judge_name",
                    "bench",
                    "coram",
                    "presidingOfficer",
                ],
            )
        )
        next_hearing_date = self._string(
            self._first_present(
                {**(rich or {}), **(compact or {})},
                [
                    "nextHearingDate",
                    "next_hearing_date",
                    "nextDate",
                    "next_date",
                    "dateNextList",
                    "hearingDate",
                ],
            )
        )
        title = (
            purpose
            or self._derive_purpose_from_business(business_text or "")
            or "Court hearing"
        )
        description_parts: list[str] = []
        if judge:
            description_parts.append(f"Before: {judge}")
        if business_text:
            description_parts.append(business_text)
        if next_hearing_date and not business_text:
            description_parts.append(f"Next: {next_hearing_date}")
        description = " · ".join(description_parts) if description_parts else None
        context_signal = classify_timeline_context(
            title=title,
            description=description,
            has_order=False,
            has_business_text=bool(business_text),
        )
        return LegalTimelineEventDraft(
            provider=self.PROVIDER,
            event_type="court_hearing",
            event_date=event_date,
            title=title,
            description=description,
            business_text=business_text,
            court_officer=judge,
            next_purpose=next_purpose or purpose,
            next_hearing_date=(
                next_hearing_date if next_hearing_date != event_date else None
            ),
            source_ref=self._timeline_source_ref(
                source_family, index, event_date, title, description
            ),
            importance=context_signal.importance,
            context_reasons=context_signal.reasons,
            confidence=0.9 if business_text else 0.7,
        )

    def _attach_orders_to_timeline(
        self,
        timeline: list[LegalTimelineEventDraft],
        orders: list[LegalCourtOrderDraft],
    ) -> list[LegalTimelineEventDraft]:
        """Attach order identities to exact-date timeline events.

        Live provider samples across High Court and district records show
        order_date matching the hearing-history date. Treat that date match as
        the stable normalized link; do not trust display URLs/blobs as identity.
        """
        order_ids_by_date: dict[str, list[str]] = {}
        for order in orders:
            order_date = (order.order_date or "").strip()
            order_id = (
                order.order_id or order.filename or order.source_ref or ""
            ).strip()
            if not order_date or not order_id:
                continue
            order_ids_by_date.setdefault(order_date, [])
            if order_id not in order_ids_by_date[order_date]:
                order_ids_by_date[order_date].append(order_id)

        attached_order_dates: set[str] = set()
        for event in self._events_preferred_for_order_attachment(timeline):
            event_date = event.event_date or ""
            if event_date in attached_order_dates:
                continue
            order_ids = order_ids_by_date.get(event_date, [])
            if order_ids:
                event.source_order_id = event.source_order_id or order_ids[0]
                event.source_order_ids = list(
                    dict.fromkeys([*event.source_order_ids, *order_ids])
                )
                attached_order_dates.add(event_date)
        for event in timeline:
            context_signal = classify_timeline_context(
                title=event.title,
                description=event.description,
                has_order=bool(event.source_order_ids or event.source_order_id),
                has_business_text=self._has_business_text(event.description),
            )
            event.importance = context_signal.importance
            event.context_reasons = context_signal.reasons
        return timeline

    def _timeline_with_order_events(
        self,
        timeline: list[LegalTimelineEventDraft],
        orders: list[LegalCourtOrderDraft],
    ) -> list[LegalTimelineEventDraft]:
        """Attach orders to hearing rows and synthesize order-only rows.

        Some live High Court payloads return rich ``interimOrders``/
        ``judgmentOrders`` plus markdown under ``files.files`` but no hearing
        history. In the lawyer-facing timeline, those order dates are still
        legal events. We synthesize a provider-derived order row only when no
        timeline event already exists for that order date.
        """
        attached = self._attach_orders_to_timeline(timeline, orders)
        existing_dates = {event.event_date for event in attached if event.event_date}

        orders_by_date: dict[str, list[LegalCourtOrderDraft]] = {}
        for order in orders:
            order_date = (order.order_date or "").strip()
            order_id = (
                order.order_id or order.filename or order.source_ref or ""
            ).strip()
            if not order_date or not order_id:
                continue
            if order_date in existing_dates:
                continue
            orders_by_date.setdefault(order_date, []).append(order)

        for order_date, date_orders in sorted(orders_by_date.items()):
            event = self._order_timeline_event(
                order_date=order_date, orders=date_orders
            )
            if event:
                attached.append(event)
                existing_dates.add(order_date)

        return sorted(
            attached,
            key=lambda event: (
                event.event_date or "9999-12-31",
                event.source_ref or "",
            ),
        )

    def _order_timeline_event(
        self,
        *,
        order_date: str,
        orders: list[LegalCourtOrderDraft],
    ) -> LegalTimelineEventDraft | None:
        order_ids: list[str] = []
        labels: list[str] = []
        text_available = False
        for order in orders:
            order_id = (
                order.order_id or order.filename or order.source_ref or ""
            ).strip()
            if order_id and order_id not in order_ids:
                order_ids.append(order_id)
            label = (
                self._string(order.title) or self._string(order.filename) or order_id
            )
            if label and label not in labels:
                labels.append(label)
            text_available = text_available or bool(
                order.text_available or order.markdown_available
            )
        if not order_ids:
            return None

        title = self._order_event_title(labels=labels, order_count=len(order_ids))
        description_parts = labels[:4] or order_ids[:4]
        if len(labels) > 4 or len(order_ids) > 4:
            description_parts.append(f"+{max(len(labels), len(order_ids)) - 4} more")
        if text_available:
            description_parts.append("Provider supplied extracted order text")
        description = " · ".join(description_parts) if description_parts else None
        context_signal = classify_timeline_context(
            title=title,
            description=description,
            has_order=True,
            has_business_text=True,
        )
        return LegalTimelineEventDraft(
            provider=self.PROVIDER,
            event_type="court_order",
            event_date=order_date,
            title=title,
            description=description,
            source_ref=self._order_timeline_source_ref(order_date, order_ids),
            source_order_id=order_ids[0],
            source_order_ids=order_ids,
            importance=context_signal.importance,
            context_reasons=context_signal.reasons,
            confidence=0.85,
        )

    def _order_event_title(self, *, labels: list[str], order_count: int) -> str:
        combined = " ".join(labels).lower()
        if "final" in combined or "judgment" in combined:
            return "Final order" if order_count == 1 else "Final orders"
        if order_count > 1:
            return "Court orders"
        return "Court order"

    def _order_timeline_source_ref(self, order_date: str, order_ids: list[str]) -> str:
        digest_input = "|".join(["orders", order_date, *order_ids])
        digest = sha256(digest_input.encode("utf-8")).hexdigest()[:12]
        return f"orders:{order_date}:{digest}"

    def _events_preferred_for_order_attachment(
        self,
        timeline: list[LegalTimelineEventDraft],
    ) -> list[LegalTimelineEventDraft]:
        """Prefer the same-date row that looks like the actual hearing outcome."""
        return sorted(
            timeline,
            key=lambda event: (
                (
                    0
                    if event.next_hearing_date
                    and event.next_hearing_date != event.event_date
                    else 1
                ),
                0 if self._has_business_text(event.description) else 1,
                event.event_date or "",
            ),
        )

    def _has_business_text(self, description: str | None) -> bool:
        text = (description or "").strip()
        if not text:
            return False
        if text.startswith("Before:") and "·" not in text:
            return False
        if "·" in text:
            return any(part.strip() for part in text.split("·")[1:])
        return True

    def _derive_purpose_from_business(self, business_text: str) -> str | None:
        """Derive a short purpose label from the business text when no explicit purpose is available."""
        if not business_text:
            return None
        text_lower = business_text.lower()
        if "dismissed" in text_lower:
            return "Disposed"
        if "judgment" in text_lower or "decree" in text_lower:
            return "Judgment"
        if "argument" in text_lower:
            return "Arguments"
        if "hearing" in text_lower and "for hearing" in text_lower:
            return "Hearing"
        if "await lcr" in text_lower or "await record" in text_lower:
            return "Await LCR"
        if "notice" in text_lower and ("issue" in text_lower or "fresh" in text_lower):
            return "Notice"
        if (
            "exparte" in text_lower
            or "ex-parte" in text_lower
            or "ex parte" in text_lower
        ):
            return "Ex-parte"
        if "adjourned" in text_lower or "posted to" in text_lower:
            return "Adjourned"
        if "steps" in text_lower:
            return "For Steps"
        if "covid" in text_lower or "lockdown" in text_lower:
            return "COVID Adjournment"
        return None

    def _orders(self, data: dict[str, Any]) -> list[LegalCourtOrderDraft]:
        raw_orders: list[Any] = []
        for key in ("judgmentOrders", "interimOrders", "orders", "orderDetails"):
            value = data.get(key)
            if isinstance(value, list):
                raw_orders.extend(value)

        # The provider's files.files section contains enriched versions of the same
        # orders (with markdown content and CNR-prefixed filenames). Merge this data
        # INTO the existing orders rather than creating duplicates.
        files_by_base_name: dict[str, dict[str, Any]] = {}
        if isinstance(data.get("files"), dict) and isinstance(
            data["files"].get("files"), list
        ):
            for file_item in data["files"]["files"]:
                if not isinstance(file_item, dict):
                    continue
                pdf_file = self._string(file_item.get("pdfFile"))
                if pdf_file:
                    # Strip CNR prefix to get the base order filename
                    # e.g. "APGU000054682016-order-1.pdf" → "order-1.pdf"
                    base_name = self._strip_cnr_prefix(pdf_file)
                    files_by_base_name[base_name.lower()] = file_item

        if not raw_orders and not files_by_base_name:
            return []

        # If we have NO raw_orders but DO have files, use files as the source
        if not raw_orders and files_by_base_name:
            raw_orders = list(files_by_base_name.values())

        orders: list[LegalCourtOrderDraft] = []
        seen_order_keys: set[str] = set()
        for index, item in enumerate(raw_orders):
            if not isinstance(item, dict):
                continue
            order_url_source = self._first_present(
                item,
                [
                    "orderUrl",
                    "order_url",
                    "orderDetailsUrl",
                    "order_details_url",
                    "downloadUrl",
                    "download_url",
                    "pdfUrl",
                    "pdf_url",
                    "pdfFile",
                    "url",
                ],
            )
            order_url = self._safe_order_url(order_url_source)

            # Extract filename from this order entry
            filename = self._order_filename(item, order_url_source)

            # Try to merge enriched data from files.files section
            if filename and filename.lower() in files_by_base_name:
                enriched = files_by_base_name[filename.lower()]
                # Merge markdown content from the enriched version
                if not item.get("markdownContent") and enriched.get("markdownContent"):
                    item = {**item, "markdownContent": enriched["markdownContent"]}
                # Keep the bare filename (e.g. "order-1.pdf") — that's what the
                # order-md endpoint expects. Do NOT use the CNR-prefixed version.

            # Extract a stable order_id — prefer explicit ID fields
            order_id = self._string(
                self._first_present(
                    item,
                    ["orderId", "order_id", "id", "orderNumber", "order_number"],
                )
            )
            if not order_id:
                order_id = filename or str(index)

            # Deduplicate by base filename (strip CNR prefix for comparison)
            dedup_key = provider_filename_key(filename or order_id)
            if dedup_key in seen_order_keys:
                continue
            seen_order_keys.add(dedup_key)

            text = self._first_present(
                item, ["markdownContent", "markdown", "text", "orderText"]
            )

            orders.append(
                LegalCourtOrderDraft(
                    provider=self.PROVIDER,
                    order_id=order_id,
                    order_date=self._string(
                        self._first_present(item, ["orderDate", "order_date", "date"])
                    ),
                    title=self._string(
                        self._first_present(item, ["title", "orderType", "description"])
                    ),
                    filename=filename,
                    order_url=order_url,
                    text_available=bool(text),
                    text_excerpt=self._excerpt(text),
                    markdown_available=bool(
                        self._first_present(item, ["markdownContent", "markdown"])
                    ),
                    source_ref=f"orders[{index}]",
                    trust_state=LegalProviderTrustState.ai_extracted_needs_review,
                )
            )
        return orders

    def _strip_cnr_prefix(self, filename: str) -> str:
        """Strip CNR number prefix from provider filenames.

        eCourtsIndia returns files with CNR-prefixed names like
        'APGU000054682016-order-1.pdf'. Strip the prefix to get the base
        order filename 'order-1.pdf' for dedup comparison.
        """
        return strip_cnr_filename_prefix(filename)

    def _change_signals(
        self,
        matter: LegalMatterImportDraft,
        orders: list[LegalCourtOrderDraft],
    ) -> list[LegalChangeSignalDraft]:
        # Baseline import facts belong in matter/timeline/order state, not in
        # change signals. "Signal" means changed/new information requiring
        # review after a prior known state exists.
        return []

    def _snapshot(
        self,
        *,
        raw: Any,
        normalized: dict[str, Any],
        request_kind: str,
        include_raw: bool,
        warnings: list[LegalProviderWarning],
    ) -> LegalCourtImportSnapshot:
        return LegalCourtImportSnapshot(
            provider=self.PROVIDER,
            provider_request_id=self._provider_request_id(raw),
            request_kind=request_kind,
            request_hash=sha256(repr(normalized).encode("utf-8")).hexdigest(),
            normalized_payload=normalized,
            raw_payload=self._redact(raw) if include_raw else None,
            warnings=warnings,
            created_at=datetime.now(timezone.utc),
            redacted=True,
            stored=False,
        )

    def _response_data(self, raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            return {"items": raw}
        data = raw.get("data", raw)
        if isinstance(data, dict) and isinstance(data.get("courtCaseData"), dict):
            merged = dict(data["courtCaseData"])
            for key in ("entityInfo", "files", "descriptions", "caseAiAnalysis"):
                if key in data:
                    merged[key] = data[key]
            return merged
        return data if isinstance(data, dict) else {"items": data}

    def _is_refresh_ack(self, data: dict[str, Any]) -> bool:
        status = (self._string(data.get("status")) or "").upper()
        message = self._string(data.get("message"))
        has_case_detail = any(
            key in data and data[key] not in (None, "", [])
            for key in (
                "caseStatus",
                "statusOfCase",
                "courtStatus",
                "caseType",
                "courtName",
                "historyOfCaseHearings",
                "businessOnDateEntries",
                "nextHearingDate",
                "nextDate",
            )
        )
        return not has_case_detail and (
            status in {"QUEUED", "PENDING", "PROCESSING", "IN_PROGRESS"}
            or "refresh request queued" in str(message or "").lower()
        )

    def _court_status_text(self, data: dict[str, Any]) -> str | None:
        """Return the court-case status, not a provider transport status.

        Some providers expose both API status fields and court status fields.
        Prefer court-specific aliases and only fall back to generic "status"
        after checking disposal indicators. Do not infer case status from
        stage/purpose/business text; those are secondary proceeding facts.
        """
        status = self._first_non_generic_court_value(
            data,
            [
                "caseStatus",
                "case_status",
                "caseStatusRaw",
                "case_status_raw",
                "statusOfCase",
                "status_of_case",
                "courtStatus",
                "court_status",
            ],
        )
        if status:
            return status
        has_next_listing = bool(
            self._string(
                self._first_present(
                    data, ["nextDate", "next_date", "dateNextList", "nextHearingDate"]
                )
            )
        )
        disposal_text = self._string(
            self._first_present(
                data,
                ["disposalTypeRaw", "disposalType", "natureOfDisposal"],
            )
        )
        if disposal_text and not has_next_listing:
            return f"DISPOSED {disposal_text}"
        disposal_date = self._string(
            self._first_present(data, ["decisionDate", "disposalDate"])
        )
        if disposal_date and not has_next_listing:
            return f"DISPOSED {disposal_date}"
        generic_status = self._string(data.get("status"))
        if generic_status and not self._is_provider_transport_status(generic_status):
            return generic_status
        return None

    def _court_stage(self, data: dict[str, Any]) -> str | None:
        """Return the most useful current stage without trusting generic aliases.

        eCourts payloads often include both ``stageOfCase`` and
        ``stageOfCaseRaw``. Some courts populate the canonical field well;
        others send generic values like UNKNOWN while the raw/purpose fields
        contain the actual listing stage. Prefer the most specific non-garbage
        value instead of a fixed alias order.
        """
        return self._specific_court_value(
            data,
            [
                "stage",
                "caseStage",
                "stageOfCase",
                "stageOfCaseRaw",
                "purpose",
                "nextPurpose",
            ],
        )

    def _current_purpose(self, data: dict[str, Any]) -> str | None:
        return self._specific_court_value(
            data,
            [
                "purpose",
                "nextPurpose",
                "stageOfCaseRaw",
                "stageOfCase",
                "caseStage",
                "stage",
            ],
        )

    def _specific_court_value(
        self, data: dict[str, Any], keys: list[str]
    ) -> str | None:
        candidates: list[tuple[int, int, str]] = []
        for index, key in enumerate(keys):
            value = self._string(data.get(key))
            if not value or self._is_generic_court_value(value):
                continue
            candidates.append((self._court_value_specificity(value), -index, value))
        if not candidates:
            return None
        return max(candidates)[2]

    def _first_non_generic_court_value(
        self, data: dict[str, Any], keys: list[str]
    ) -> str | None:
        for key in keys:
            value = self._string(data.get(key))
            if value and not self._is_generic_court_value(value):
                return value
        return None

    def _court_value_specificity(self, value: str) -> int:
        normalized = value.replace("_", " ").replace("-", " ")
        tokens = [token for token in normalized.split() if token]
        score = len(tokens) * 10 + min(len(value), 80)
        if any(char.isdigit() for char in value):
            score += 2
        return score

    def _is_generic_court_value(self, value: str | None) -> bool:
        if value is None:
            return True
        normalized = " ".join(str(value).strip().upper().replace("_", " ").split())
        return normalized in GENERIC_COURT_VALUES

    def _is_provider_transport_status(self, value: str | None) -> bool:
        if value is None:
            return False
        normalized = " ".join(str(value).strip().upper().replace("_", " ").split())
        return normalized in PROVIDER_TRANSPORT_STATUS_VALUES

    def _last_business_text(self, data: dict[str, Any]) -> str | None:
        latest = self._latest_business_entry(data)
        if latest:
            return self._string(
                self._first_present(
                    latest,
                    [
                        "business",
                        "businessText",
                        "business_text",
                        "proceeding",
                        "proceedingText",
                        "description",
                        "remarks",
                        "order",
                        "orderText",
                        "dailyOrder",
                        "hearingOutcome",
                    ],
                )
            )
        return None

    def _latest_business_entry(self, data: dict[str, Any]) -> dict[str, Any] | None:
        entries = self._first_list(
            data,
            [
                "businessOnDateEntries",
                "business_on_date_entries",
                "businessOnDateDetails",
                "business_on_date_details",
                "businessDetails",
                "dailyProceedings",
                "proceedings",
            ],
        )
        latest: tuple[str, dict[str, Any]] | None = None
        for item in entries:
            if not isinstance(item, dict):
                continue
            event_date = self._timeline_event_date(item, rich=True)
            if not event_date:
                continue
            if latest is None or event_date > latest[0]:
                latest = (event_date, item)
        return latest[1] if latest else None

    def _provider_data_modified_at(self, data: dict[str, Any]) -> datetime | None:
        entity_info = data.get("entityInfo")
        if not isinstance(entity_info, dict):
            return None
        raw = self._string(
            self._first_present(
                entity_info,
                ["dateModified", "date_modified", "updatedAt", "updated_at"],
            )
        )
        if not raw:
            return None
        text = raw.replace("Z", "+00:00")
        try:
            value = datetime.fromisoformat(text)
        except ValueError:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def _looks_not_found(self, data: dict[str, Any]) -> bool:
        if not data:
            return True
        has_meaningful_detail = self._has_meaningful_case_detail(data)
        status_text = str(
            self._first_present(data, ["caseStatus", "status", "message", "error"])
            or ""
        ).lower()
        if (
            any(
                marker in status_text
                for marker in ("not found", "no record", "no case", "not available")
            )
            and not has_meaningful_detail
        ):
            return True
        if not has_meaningful_detail:
            items = data.get("items")
            results = data.get("results") or data.get("cases")
            return (
                items == []
                or results == []
                or not data.keys() - {"items", "results", "cases", "message", "error"}
            )
        return False

    def _has_meaningful_case_detail(self, data: dict[str, Any]) -> bool:
        for key in [
            "cnr",
            "cnrNumber",
            "cino",
            "caseNumber",
            "caseNo",
            "registrationNumber",
            "filingNumber",
            "caseType",
            "courtName",
            "caseStatus",
            "statusOfCase",
            "nextHearingDate",
            "nextDate",
            "dateNextList",
            "petitioners",
            "petitioner",
            "respondents",
            "respondent",
            "hearingHistory",
            "historyOfCaseHearings",
            "businessOnDateEntries",
            "judgmentOrders",
            "interimOrders",
            "orders",
        ]:
            value = data.get(key)
            if value in (None, "", []):
                continue
            if isinstance(value, str) and self._is_generic_court_value(value):
                continue
            return True
        return False

    def _first_list(self, data: dict[str, Any], keys: list[str]) -> list[Any]:
        value = self._first_present(data, keys)
        return value if isinstance(value, list) else []

    def _timeline_event_date(self, item: dict[str, Any], *, rich: bool) -> str | None:
        if not item:
            return None
        if rich:
            keys = [
                "businessOnDate",
                "business_on_date",
                "businessDate",
                "business_date",
                "date",
                "hearingDate",
                "hearing_date",
            ]
        else:
            # In compact eCourts-style rows, hearingDate is often the next date
            # given from this hearing, so businessOnDate/date must win.
            keys = [
                "businessOnDate",
                "business_on_date",
                "businessDate",
                "business_date",
                "date",
                "hearingDate",
                "hearing_date",
            ]
        return self._string(self._first_present(item, keys))

    def _timeline_source_ref(
        self,
        source_family: str,
        index: int,
        event_date: str | None,
        title: str,
        description: str | None,
    ) -> str:
        digest_input = "|".join(
            [
                source_family,
                str(event_date or ""),
                title,
                str(description or ""),
            ]
        )
        digest = sha256(digest_input.encode("utf-8")).hexdigest()[:12]
        return f"{source_family}:{event_date or 'unknown'}:{digest}:{index}"

    def _provider_request_id(self, raw: Any) -> str | None:
        if not isinstance(raw, dict):
            return None
        meta = raw.get("meta")
        if isinstance(meta, dict):
            return self._string(meta.get("requestId") or meta.get("request_id"))
        return self._string(raw.get("requestId") or raw.get("request_id"))

    def _warnings_for_missing(
        self, data: dict[str, Any], checks: list[tuple[str, str]]
    ) -> list[LegalProviderWarning]:
        warnings: list[LegalProviderWarning] = []
        for field, message in checks:
            if self._first_present(data, [field]) in (None, "", []):
                warnings.append(self._warning("FIELD_MISSING", message, field))
        return warnings

    def _warnings_for_missing_aliases(
        self,
        data: dict[str, Any],
        checks: list[tuple[list[str], str, str]],
    ) -> list[LegalProviderWarning]:
        warnings: list[LegalProviderWarning] = []
        for aliases, message, field in checks:
            if self._first_present(data, aliases) in (None, "", []):
                warnings.append(self._warning("FIELD_MISSING", message, field))
        return warnings

    # Disposed status detection is now in models.is_disposed_court_status

    def _warning(
        self, code: str, message: str, field: str | None = None
    ) -> LegalProviderWarning:
        return LegalProviderWarning(
            code=code,
            message=message,
            field=field,
            trust_state=LegalProviderTrustState.cannot_determine,
        )

    def _court_type(self, data: dict[str, Any]) -> CourtType:
        text = " ".join(
            str(value).lower()
            for value in [
                self._first_present(data, ["courtType", "court_type"]),
                self._first_present(data, ["courtName", "court"]),
            ]
            if value
        )
        if "supreme" in text:
            return CourtType.supreme_court
        if "high court" in text or "hc" in text:
            return CourtType.high_court
        if "tribunal" in text:
            return CourtType.tribunal
        if "consumer" in text:
            return CourtType.consumer_forum
        if "nclt" in text:
            return CourtType.nclt
        if (
            "district" in text
            or "court" in text
            or "chief judge" in text
            or "civil judge" in text
        ):
            return CourtType.district_court
        return CourtType.other

    def _case_title(self, data: dict[str, Any]) -> str | None:
        case_title = self._first_present(data, ["caseTitle", "case_title"])
        if case_title:
            return self._string(case_title)
        petitioners = self._string_list(
            self._first_present(data, ["petitioners", "petitioner", "appellants"])
        )
        respondents = self._string_list(
            self._first_present(data, ["respondents", "respondent"])
        )
        if petitioners and respondents:
            return f"{petitioners[0]} vs {respondents[0]}"
        title = self._first_present(data, ["title"])
        if title:
            return self._string(title)
        return None

    def _safe_order_url(self, value: Any) -> str | None:
        raw_url = self._string(value)
        if not raw_url:
            return None
        if not urlparse(raw_url).scheme and not raw_url.startswith("/"):
            return None
        if not urlparse(raw_url).scheme:
            raw_url = urljoin(f"{self._base_url}/", raw_url.lstrip("/"))
        parsed = urlparse(raw_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return None
        provider_host = (urlparse(self._base_url).hostname or "").lower()
        host = (parsed.hostname or "").lower()
        if provider_host and host == provider_host:
            return raw_url
        if self._is_presigned_order_url(raw_url):
            return raw_url
        return None

    def _is_presigned_order_url(self, value: str) -> bool:
        parsed = urlparse(value)
        query = {key.lower() for key in parse_qs(parsed.query)}
        if {"x-amz-signature", "x-amz-credential"} & query:
            return True
        return "amazonaws.com" in parsed.netloc.lower() and bool(parsed.query)

    def _order_filename(
        self, item: dict[str, Any], order_url_source: Any
    ) -> str | None:
        for value in [
            self._first_present(item, ["filename", "fileName", "pdfFile"]),
            order_url_source,
            self._first_present(item, ["orderUrl", "order_url"]),
            self._first_present(item, ["title"]),
        ]:
            filename = self._bare_pdf_filename(value)
            if filename:
                return filename
        return None

    def _bare_pdf_filename(self, value: Any) -> str | None:
        raw_value = self._string(value)
        if not raw_value:
            return None
        parsed = urlparse(raw_value)
        path = parsed.path if parsed.scheme else raw_value.split("?", 1)[0]
        filename = path.rsplit("/", 1)[-1].strip()
        if filename.lower().endswith(".pdf") and filename not in {".", ".."}:
            return filename
        return None

    def _first_present(self, data: dict[str, Any], keys: list[str]) -> Any:
        for key in keys:
            if key in data and data[key] not in (None, ""):
                return data[key]
        return None

    def _string_list(self, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, dict):
            items = list(value.values())
        elif isinstance(value, list):
            items = value
        else:
            items = [value]
        normalized: list[str] = []
        for item in items:
            if isinstance(item, dict):
                text = self._string(
                    self._first_present(item, ["name", "title", "value"])
                )
            else:
                text = self._string(item)
            if text:
                normalized.append(text)
        return normalized

    def _string(self, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    def _positive_int(self, value: Any) -> int | None:
        if value is None:
            return None
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return None
        return parsed if parsed > 0 else None

    def _excerpt(self, value: Any, limit: int = 1800) -> str | None:
        text = self._string(value)
        if not text:
            return None
        return text[:limit]

    def _retry_after(self, response: httpx.Response) -> int | None:
        value = response.headers.get("Retry-After")
        if not value:
            return None
        try:
            return int(value)
        except ValueError:
            return None

    def _redact(self, value: Any) -> Any:
        if isinstance(value, dict):
            redacted: dict[str, Any] = {}
            for key, item in value.items():
                key_lower = str(key).lower()
                if any(secret in key_lower for secret in SECRET_KEY_PARTS):
                    redacted[key] = "[REDACTED]"
                else:
                    redacted[key] = self._redact(item)
            return redacted
        if isinstance(value, list):
            return [self._redact(item) for item in value]
        return value
