"""eCourts case-detail normalization.

This module converts provider JSON into Legal domain draft models and source
snapshots. It intentionally has no HTTP client, token handling, or queue logic.
"""

from __future__ import annotations

from typing import Any

from models.verticals.legal import (
    LegalCourtImportSnapshot,
    LegalMatterImportDraft,
    LegalProviderSource,
    LegalProviderTrustState,
    LegalProviderWarning,
    is_disposed_court_status,
)
from services.verticals.legal.errors import LegalProviderError
from services.verticals.legal.policies.court_practitioner_signals import (
    status_text_as_proceeding_stage,
)

from .case_fields import EcourtsIndiaCaseFieldsMixin
from .orders import EcourtsIndiaOrderMixin
from .support import EcourtsIndiaSupportMixin
from .timeline import EcourtsIndiaTimelineMixin


class EcourtsIndiaCaseNormalizer(
    EcourtsIndiaSupportMixin,
    EcourtsIndiaCaseFieldsMixin,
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

    def snapshot(self, **kwargs: Any) -> LegalCourtImportSnapshot:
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
            cnr_number=self._string(self._first_present(data, ["cnr", "cnrNumber", "cino"])),
            court_type=self._court_type(data),
            court_name=self._string(self._first_present(data, ["courtName", "court", "establishmentName"])),
            case_type=self._string(self._first_present(data, ["caseType", "type"])),
            case_type_full=self._string(self._first_present(data, ["caseTypeSub", "caseTypeDescription"])),
            case_number=self._string(self._first_present(data, ["caseNumber", "caseNo", "registrationNumber"])),
            filing_number=self._string(self._first_present(data, ["filingNumber", "filingNo"])),
            registration_number=self._string(self._first_present(data, ["registrationNumber", "regNo"])),
            status=status_text,
            stage=court_stage,
            current_purpose=current_purpose,
            title=self._case_title(data),
            petitioners=self._string_list(self._first_present(data, ["petitioners", "petitioner", "appellants"])),
            respondents=self._string_list(self._first_present(data, ["respondents", "respondent"])),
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
                self._first_present(data, ["acts", "actsSections", "actsAndSections", "sections"])
            ),
            next_date=self._string(
                self._first_present(data, ["nextDate", "next_date", "dateNextList", "nextHearingDate"])
            ),
            filing_date=self._string(self._first_present(data, ["filingDate", "filing_date"])),
            registration_date=self._string(self._first_present(data, ["registrationDate", "registration_date"])),
            decision_date=self._string(self._first_present(data, ["decisionDate", "decision_date", "disposalDate"])),
            first_hearing_date=self._string(self._first_present(data, ["firstHearingDate", "first_hearing_date"])),
            last_hearing_date=self._string(self._first_present(data, ["lastHearingDate", "last_hearing_date"])),
            last_business_text=self._last_business_text(data),
            provider_data_modified_at=self._provider_data_modified_at(data),
            disposal_type=self._string(
                self._first_present(data, ["disposalTypeRaw", "disposalType", "natureOfDisposal"])
            ),
            contested_status=self._string(self._first_present(data, ["contestedStatus"])),
            case_duration_days=self._positive_int(data.get("caseDurationDays")),
            hearing_count=self._positive_int(data.get("hearingCount")),
            order_count=self._positive_int(
                data.get("orderCount") or ((data.get("interimOrderCount") or 0) + (data.get("judgmentCount") or 0))
            ),
            district=self._string(self._first_present(data, ["district", "districtName"])),
            state=self._string(self._first_present(data, ["state", "stateName"])),
            judges=self._string_list(self._first_present(data, ["judges", "judge", "bench"])),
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
            "change_signals": [signal.model_dump(mode="json") for signal in change_signals],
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
