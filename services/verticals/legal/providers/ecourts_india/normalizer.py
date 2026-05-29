"""eCourts case-detail normalization.

This module converts provider JSON into trusted court-record facts, source
evidence families, quality diagnostics, and court source snapshots. It intentionally
has no HTTP client, token handling, queue logic, UI logic, or CE/LLM calls.

Mental model:

1. Expose `courtCaseData` plus known sidecar blocks without broad merging.
2. Extract the small trusted `court_record_facts` contract.
3. Merge timeline and order records through dedicated mixins.
4. Assemble source-linked evidence families and quality diagnostics.
5. Build a compact `source_index` for raw-path/excerpt provenance.
6. Return a normalized snapshot with `obligation_candidates` intentionally empty.

The normalizer may preserve hints like "reply direction" or "costs mentioned",
but it must not decide that a lawyer has a legal obligation. Obligation creation
belongs to a later source-preserving AI/lawyer-review workflow after import.

Pattern promotion loop for future real-user CNRs:

1. Retain redacted raw payloads and group them by court family, status, case
   type, and payload block shape.
2. Measure a candidate field across the corpus: presence, value shape, date
   semantics, conflict rate, and counterexamples. A single convincing CNR is not
   enough to promote a field.
3. Promote only fields that fail safely. Unknown shapes should produce null or
   evidence-only records, never guessed UI facts.
4. Put changes in the narrow owner:
   - primary UI/matter fields -> `court_record_facts.py`
   - date/listing gates -> `date_policy.py`
   - raw block access or targeted sidecar fallback -> `payload_view.py`
   - snapshot replay shape -> `normalized_payload.py`
   - raw-path/excerpt provenance -> `source_index.py`
   - AI/QA-only material -> `evidence.py` or quality diagnostics
5. Add corpus-shaped tests in `test_ecourts_court_record_facts.py` or the closest
   provider-normalization test. Tests must include the counterexample that kept
   the rule strict.

Raw payloads are evidence memory, not a shortcut around curation. They power
audit, source-view diffing, and future pattern learning. Do not dump raw Case
Detail into UI or Legal brief prompts to "avoid missing something"; noisy raw
court/provider data in a legal product is worse than an honest absent field.
"""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from typing import Any

from models.verticals.legal import (
    CourtType,
    LegalCourtSnapshot,
    LegalProviderSource,
    LegalProviderTrustState,
    LegalProviderWarning,
    is_disposed_court_status,
)
from services.verticals.legal.errors import LegalProviderError
from services.verticals.legal.providers.redaction import redact_secret_values

from .court_record_facts import EcourtsIndiaCourtRecordFactsMixin
from .date_policy import EcourtsIndiaDatePolicyMixin
from .evidence import EcourtsIndiaEvidenceMixin
from .normalized_payload import EcourtsIndiaNormalizedPayloadMixin
from .orders import EcourtsIndiaOrderMixin
from .payload_view import EcourtsIndiaPayloadViewMixin
from .quality import EcourtsIndiaQualityMixin
from .source_index import (
    SOURCE_INDEX_KEY,
    EcourtsIndiaSourceIndexMixin,
)
from .timeline import EcourtsIndiaTimelineMixin

GENERIC_COURT_VALUES = {
    "-",
    "--",
    "NA",
    "N/A",
    "NIL",
    "NONE",
    "NULL",
    "UNKNOWN",
    "NOT AVAILABLE",
    "NOT APPLICABLE",
    "NOT KNOWN",
    "UNAVAILABLE",
}

GENERIC_COURT_ALNUM_VALUES = {
    "NA",
    "NIL",
    "NONE",
    "NULL",
    "UNKNOWN",
    "NOTAVAILABLE",
    "NOTAPPLICABLE",
    "NOTKNOWN",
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


class EcourtsIndiaCaseNormalizer(
    EcourtsIndiaPayloadViewMixin,
    EcourtsIndiaDatePolicyMixin,
    EcourtsIndiaCourtRecordFactsMixin,
    EcourtsIndiaNormalizedPayloadMixin,
    EcourtsIndiaSourceIndexMixin,
    EcourtsIndiaEvidenceMixin,
    EcourtsIndiaQualityMixin,
    EcourtsIndiaTimelineMixin,
    EcourtsIndiaOrderMixin,
):
    """Normalize eCourts provider payloads into Legal domain drafts."""

    PROVIDER = LegalProviderSource.ecourts_india

    def __init__(self, *, base_url: str):
        self._base_url = base_url

    def normalize_case_detail(
        self,
        raw: dict[str, Any],
        *,
        request_kind: str,
        include_raw: bool,
    ) -> dict[str, Any]:
        return self._normalize_case_detail(raw, request_kind=request_kind, include_raw=include_raw)

    def response_data(self, raw: Any) -> dict[str, Any]:
        return self._response_data(raw)

    def is_refresh_ack(self, data: dict[str, Any]) -> bool:
        return self._is_refresh_ack(data)

    def snapshot(self, **kwargs: Any) -> LegalCourtSnapshot:
        return self._snapshot(**kwargs)

    def warnings_for_missing(self, *args: Any, **kwargs: Any) -> list[LegalProviderWarning]:
        return self._warnings_for_missing(*args, **kwargs)

    def warning(self, *args: Any, **kwargs: Any) -> LegalProviderWarning:
        return self._warning(*args, **kwargs)

    def first_present(self, *args: Any, **kwargs: Any) -> Any:
        return self._first_present(*args, **kwargs)

    def positive_int(self, *args: Any, **kwargs: Any) -> int | None:
        return self._positive_int(*args, **kwargs)

    def provider_request_id(self, *args: Any, **kwargs: Any) -> str | None:
        return self._provider_request_id(*args, **kwargs)

    def redact(self, value: Any) -> Any:
        return self._redact(value)

    def _normalize_case_detail(
        self,
        raw: dict[str, Any],
        *,
        request_kind: str,
        include_raw: bool,
    ) -> dict[str, Any]:
        checked_at = datetime.now(timezone.utc)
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
        court_record_facts = self._court_record_facts(
            raw=raw,
            data=data,
            status_text=status_text,
            warnings=warnings,
        )
        orders = self._orders(data)
        timeline = self._timeline_with_order_events(self._timeline_events(data), orders)
        change_signals = self._change_signals(court_record_facts, orders)
        evidence = self._evidence_families(
            raw=raw,
            data=data,
            matter=court_record_facts,
            timeline=timeline,
            orders=orders,
            base_warnings=warnings,
        )
        source_index = self._source_index(
            raw=raw,
            data=data,
            matter=court_record_facts,
            timeline=timeline,
            orders=orders,
            evidence=evidence,
            request_kind=request_kind,
            include_raw=include_raw,
            checked_at=checked_at,
        )
        normalized = self._lean_normalized_payload(
            court_record_facts=court_record_facts,
            timeline=timeline,
            orders=orders,
            obligation_candidates=[],
            change_signals=change_signals,
        )
        return {
            "court_record_facts": court_record_facts,
            **evidence,
            SOURCE_INDEX_KEY: source_index,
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
                source_index=source_index,
                created_at=checked_at,
            ),
        }

    def _snapshot(
        self,
        *,
        raw: Any,
        normalized: dict[str, Any],
        request_kind: str,
        include_raw: bool,
        warnings: list[LegalProviderWarning],
        source_index: dict[str, Any] | None = None,
        created_at: datetime | None = None,
    ) -> LegalCourtSnapshot:
        return LegalCourtSnapshot(
            provider=self.PROVIDER,
            provider_request_id=self._provider_request_id(raw),
            request_kind=request_kind,
            request_hash=sha256(repr(self._hashable_normalized_payload(normalized)).encode("utf-8")).hexdigest(),
            normalized_payload=normalized,
            source_index=source_index or normalized.get(SOURCE_INDEX_KEY) or {},
            raw_payload=self._redact(raw) if include_raw else None,
            warnings=warnings,
            created_at=created_at or datetime.now(timezone.utc),
            redacted=True,
            stored=False,
        )

    def _hashable_normalized_payload(self, normalized: dict[str, Any]) -> dict[str, Any]:
        payload = dict(normalized)
        payload.pop(SOURCE_INDEX_KEY, None)
        return payload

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
            self._string(self._first_present(data, ["nextDate", "next_date", "dateNextList", "nextHearingDate"]))
        )
        disposal_text = self._string(
            self._first_present(
                data,
                ["disposalTypeRaw", "disposalType", "natureOfDisposal"],
            )
        )
        if disposal_text and not has_next_listing:
            return f"DISPOSED {disposal_text}"
        disposal_date = self._string(self._first_present(data, ["decisionDate", "disposalDate"]))
        if disposal_date and not has_next_listing:
            return f"DISPOSED {disposal_date}"
        generic_status = self._string(data.get("status"))
        if generic_status and not self._is_provider_transport_status(generic_status):
            return generic_status
        return None

    def _has_hearing_history_source(self, data: dict[str, Any]) -> bool:
        for key in (
            "businessOnDateEntries",
            "business_on_date_entries",
            "businessOnDateDetails",
            "business_on_date_details",
            "businessDetails",
            "dailyProceedings",
            "proceedings",
            "historyOfCaseHearings",
            "case_history_details",
            "caseHistoryDetails",
            "hearingHistory",
            "hearing_history",
            "history",
            "caseHistory",
        ):
            value = data.get(key)
            if isinstance(value, list) and value:
                return True
        return False

    def _latest_hearing_history_entry(self, data: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
        latest = self._latest_hearing_history_source(data)
        if latest is None:
            return None
        return latest[0], latest[1]

    def _latest_hearing_history_source(
        self,
        data: dict[str, Any],
    ) -> tuple[str, dict[str, Any], str, int] | None:
        latest: tuple[datetime, str, dict[str, Any], str, int] | None = None
        for source_key in (
            "businessOnDateEntries",
            "business_on_date_entries",
            "businessOnDateDetails",
            "business_on_date_details",
            "businessDetails",
            "dailyProceedings",
            "proceedings",
            "historyOfCaseHearings",
            "case_history_details",
            "caseHistoryDetails",
            "hearingHistory",
            "hearing_history",
            "history",
            "caseHistory",
        ):
            value = data.get(source_key)
            if not isinstance(value, list):
                continue
            rich = source_key in {
                "businessOnDateEntries",
                "business_on_date_entries",
                "businessOnDateDetails",
                "business_on_date_details",
                "businessDetails",
                "dailyProceedings",
                "proceedings",
            }
            for index, item in enumerate(value):
                if not isinstance(item, dict):
                    continue
                raw_date = self._timeline_event_date(item, rich=rich)
                parsed = self._parse_provider_date(raw_date)
                if not raw_date or not parsed:
                    continue
                candidate = (parsed, raw_date, item, source_key, index)
                if latest is None or candidate[0] > latest[0]:
                    latest = candidate
        if latest is None:
            return None
        return latest[1], latest[2], latest[3], latest[4]

    def _derived_matter_raw_value(self, data: dict[str, Any], field: str) -> tuple[str | None, Any]:
        if field == "last_hearing_date":
            selection = self._selected_last_hearing_date_source(data)
            return selection if selection else (None, None)
        if field == "next_date":
            selection = self._trusted_next_date_source(data)
            return selection if selection else (None, None)
        if field == "court_name":
            source_ref, value = self._first_case_block_value_with_source(
                data,
                ["courtCaseData", "tribunalCaseData"],
                ["courtName", "court", "establishmentName"],
            )
            return (source_ref, value) if source_ref else (None, None)
        if field == "case_number":
            source_ref, value = self._first_case_block_value_with_source(
                data,
                ["courtCaseData", "tribunalCaseData"],
                ["caseNumber", "caseNo"],
            )
            return (source_ref, value) if source_ref else (None, None)
        return None, None

    def _latest_order_date_for_terminal_case(self, data: dict[str, Any]) -> datetime | None:
        candidates: list[datetime] = []
        # Use final/judgment order families to infer a terminal date. Interim
        # order dates are real timeline facts, but not proof that the reported
        # nextHearingDate is merely the disposal/judgment date.
        for key in ("judgmentOrders", "judgmentOrderDetails", "finalOrders", "finalOrderDetails"):
            value = data.get(key)
            if not isinstance(value, list):
                continue
            for item in value:
                if not isinstance(item, dict):
                    continue
                parsed = self._parse_provider_date(self._order_date(item, None))
                if parsed:
                    candidates.append(parsed)
        if candidates:
            return max(candidates)
        for key in ("orders", "orderDetails"):
            value = data.get(key)
            if not isinstance(value, list):
                continue
            for item in value:
                if not isinstance(item, dict):
                    continue
                parsed = self._parse_provider_date(self._order_date(item, None))
                if parsed:
                    candidates.append(parsed)
        files = data.get("files")
        file_items = files.get("files") if isinstance(files, dict) else []
        if not candidates and isinstance(file_items, list):
            for item in file_items:
                if not isinstance(item, dict):
                    continue
                text = self._first_present(item, ["markdownContent", "markdown", "text", "orderText"])
                parsed = self._parse_provider_date(self._order_date(item, text))
                if parsed:
                    candidates.append(parsed)
        return max(candidates) if candidates else None

    def _specific_court_value(self, data: dict[str, Any], keys: list[str]) -> str | None:
        selection = self._specific_court_value_with_key(data, keys)
        return selection[1] if selection else None

    def _specific_court_value_with_key(self, data: dict[str, Any], keys: list[str]) -> tuple[str, str] | None:
        candidates: list[tuple[int, int, str, str]] = []
        for index, key in enumerate(keys):
            value = self._string(data.get(key))
            if not value or self._is_generic_court_value(value):
                continue
            candidates.append((self._court_value_specificity(value), -index, key, value))
        if not candidates:
            return None
        _, _, key, value = max(candidates)
        return key, value

    def _first_non_generic_court_value(self, data: dict[str, Any], keys: list[str]) -> str | None:
        for key in keys:
            value = self._string(data.get(key))
            if value and not self._is_generic_court_value(value):
                return value
        return None

    def _first_non_generic_value_with_key(self, data: dict[str, Any], keys: list[str]) -> tuple[str | None, str | None]:
        for key in keys:
            value = self._string(data.get(key))
            if value and not self._is_generic_court_value(value):
                return key, value
        return None, None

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
        if not normalized or normalized in GENERIC_COURT_VALUES:
            return True
        if not any(char.isalnum() for char in normalized):
            return True
        compact = "".join(char for char in normalized if char.isalnum())
        return compact in GENERIC_COURT_ALNUM_VALUES

    def _is_provider_transport_status(self, value: str | None) -> bool:
        if value is None:
            return False
        normalized = " ".join(str(value).strip().upper().replace("_", " ").split())
        return normalized in PROVIDER_TRANSPORT_STATUS_VALUES

    def _last_business_text(self, data: dict[str, Any]) -> str | None:
        latest = self._latest_business_entry(data)
        if latest:
            return self._limit_text(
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
                ),
                2000,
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
            parsed = self._parse_provider_date(event_date)
            if not event_date or not parsed:
                continue
            sort_key = parsed.date().isoformat()
            if latest is None or sort_key > latest[0]:
                latest = (sort_key, item)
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
        status_text = str(self._first_present(data, ["caseStatus", "status", "message", "error"]) or "").lower()
        if (
            any(marker in status_text for marker in ("not found", "no record", "no case", "not available"))
            and not has_meaningful_detail
        ):
            return True
        if not has_meaningful_detail:
            items = data.get("items")
            results = data.get("results") or data.get("cases")
            return items == [] or results == [] or not data.keys() - {"items", "results", "cases", "message", "error"}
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

    def _first_list_with_key(self, data: dict[str, Any], keys: list[str]) -> tuple[str | None, list[Any]]:
        for key in keys:
            value = data.get(key)
            if isinstance(value, list):
                return key, value
        return None, []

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

    def _warnings_for_missing(self, data: dict[str, Any], checks: list[tuple[str, str]]) -> list[LegalProviderWarning]:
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

    def _warning(self, code: str, message: str, field: str | None = None) -> LegalProviderWarning:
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
        if "district" in text or "court" in text or "chief judge" in text or "civil judge" in text:
            return CourtType.district_court
        return CourtType.other

    def _case_title(self, data: dict[str, Any]) -> str | None:
        case_title = self._first_present(data, ["caseTitle", "case_title"])
        if case_title:
            return self._string(case_title)
        petitioners = self._string_list(self._first_present(data, ["petitioners", "petitioner", "appellants"]))
        respondents = self._string_list(self._first_present(data, ["respondents", "respondent"]))
        if petitioners and respondents:
            return f"{petitioners[0]} vs {respondents[0]}"
        title = self._first_present(data, ["title"])
        if title:
            return self._string(title)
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
                text = self._string(self._first_present(item, ["name", "title", "value"]))
            else:
                text = self._string(item)
            if text:
                normalized.append(text)
        return normalized

    def _court_value_string_list(self, value: Any) -> list[str]:
        """Return court-entered string values, dropping placeholder tokens like NA."""
        return [
            item
            for item in self._string_list(value)
            if item and not self._is_generic_court_value(item)
        ]

    def _string(self, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    def _limit_text(self, value: Any, limit: int) -> str | None:
        text = self._string(value)
        if not text:
            return None
        if len(text) <= limit:
            return text
        suffix = "..."
        return text[: max(0, limit - len(suffix))].rstrip() + suffix

    def _positive_int(self, value: Any) -> int | None:
        if value is None:
            return None
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return None
        return parsed if parsed > 0 else None

    def _non_negative_int(self, value: Any) -> int | None:
        if value is None:
            return None
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return None
        return parsed if parsed >= 0 else None

    def _excerpt(self, value: Any, limit: int = 1800) -> str | None:
        return self._limit_text(value, limit)

    def _retry_after(self, response: Any) -> int | None:
        value = response.headers.get("Retry-After")
        if not value:
            return None
        try:
            return int(value)
        except ValueError:
            return None

    def _redact(self, value: Any) -> Any:
        return redact_secret_values(value)
