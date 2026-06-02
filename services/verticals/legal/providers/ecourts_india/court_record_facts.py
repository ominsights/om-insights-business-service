"""Trusted court-record facts for eCourts Case Detail.

This file is the product trust gate for provider fields. It promotes only the
small set of court facts that survived corpus review and have predictable source
paths across the eCourts/NCLT-style payloads we have seen. Wider provider data
is still retained through raw payloads and evidence families; it just does not
become top-line UI or persisted matter state from here.

Production-learning rule:
when real CNR imports show repeated nulls in `court_record_facts`, compare those
nulls against retained raw payloads by court_code, case_type, and status. Promote
only stable explicit paths here, with negative tests for misleading values. Do
not solve "empty looks broken" by adding broad aliases, AI guesses, or derived
court facts.
"""

from __future__ import annotations

from typing import Any

from models.verticals.legal import (
    LegalCourtRecordFacts,
    LegalProviderTrustState,
)


class EcourtsIndiaCourtRecordFactsMixin:
    """Build the lean fact contract used by UI, import, and sync."""

    def _court_record_facts(
        self,
        *,
        raw: dict[str, Any],
        data: dict[str, Any],
        status_text: str | None,
        warnings: list[Any],
    ) -> LegalCourtRecordFacts:
        court_code = self._string(self._first_present(data, ["courtCode", "court_code", "cnrCourtCode"])) or ""
        case_type = self._string(self._first_present(data, ["caseType", "type"])) or ""
        petitioners = self._string_list(self._first_present(data, ["petitioners", "petitioner", "appellants"]))
        respondents = self._string_list(self._first_present(data, ["respondents", "respondent"]))
        facts = LegalCourtRecordFacts(
            cnr_number=self._string(self._first_present(data, ["cnr", "cnrNumber", "cino"])) or "",
            case_status=status_text or "",
            case_status_label=self._enum_description(data, "caseStatus", status_text),
            petitioners=petitioners,
            respondents=respondents,
            case_type=case_type,
            case_type_label=self._enum_description(data, "caseType", case_type),
            court_name=self._trusted_court_name(data, court_code),
            court_code=court_code,
            filing_number=self._string(self._first_present(data, ["filingNumber", "filingNo"])) or "",
            registration_date=self._string(self._first_present(data, ["registrationDate", "registration_date"])) or "",
            registration_number=self._string(self._first_present(data, ["registrationNumber", "regNo"])),
            case_number=self._trusted_case_number(data),
            filing_date=self._string(self._first_present(data, ["filingDate", "filing_date"])),
            first_hearing_date=self._string(self._first_present(data, ["firstHearingDate", "first_hearing_date"])),
            last_hearing_date=self._last_hearing_date(data),
            decision_date=self._string(self._first_present(data, ["decisionDate", "decision_date", "disposalDate"])),
            next_date=self._next_date(data),
            provider_data_modified_at=self._provider_data_modified_at(data),
            advocates=self._court_value_string_list(self._first_present(data, ["petitionerAdvocates"])),
            judges=self._court_value_string_list(self._first_present(data, ["judges"])),
            title=self._court_record_title(data, petitioners=petitioners, respondents=respondents),
            source_warnings=warnings,
            trust_state=LegalProviderTrustState.provider_verified,
        )
        return facts

    def _trusted_court_name(self, data: dict[str, Any], court_code: str) -> str | None:
        # Court identity is allowed one targeted fallback: tribunal blocks and
        # provider enum labels. This replaces the old broad "richest block wins"
        # merge that could accidentally promote unrelated sibling-block values.
        enum_name = self._enum_description(data, "courtCode", court_code)
        source_ref, value = self._first_case_block_value_with_source(
            data,
            ["courtCaseData", "tribunalCaseData"],
            ["courtName", "court", "establishmentName"],
        )
        if source_ref:
            text = self._string(value)
            if text and not self._is_generic_court_value(text):
                if enum_name and self._looks_like_provider_court_code(text):
                    return enum_name
                return text
        return enum_name

    def _looks_like_provider_court_code(self, value: str) -> bool:
        compact = "".join(ch for ch in value.strip() if ch.isalnum())
        return bool(compact and len(compact) <= 12 and compact.upper() == compact)

    def _trusted_case_number(self, data: dict[str, Any]) -> str | None:
        # Do not fall back to registration number. A missing case number is safer
        # than showing a different court identifier as if it were the case number.
        _, value = self._first_case_block_value_with_source(
            data,
            ["courtCaseData", "tribunalCaseData"],
            ["caseNumber", "caseNo"],
        )
        return self._string(value)

    def _court_record_title(
        self,
        data: dict[str, Any],
        *,
        petitioners: list[str],
        respondents: list[str],
    ) -> str | None:
        if petitioners and respondents:
            return f"{petitioners[0]} vs {respondents[0]}"
        if petitioners:
            return petitioners[0]
        cnr_number = self._string(self._first_present(data, ["cnr", "cnrNumber", "cino"]))
        return f"Matter {cnr_number}" if cnr_number else None
