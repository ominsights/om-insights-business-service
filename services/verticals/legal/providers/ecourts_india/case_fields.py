"""Case-field interpretation helpers for eCourts payloads.

These methods convert inconsistent provider field names into the court facts
Legal workflows need. They are provider interpretation, not HTTP adapter code.
"""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from typing import Any

from models.verticals.legal import CourtType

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


class EcourtsIndiaCaseFieldsMixin:
    """Normalize court status, stage, title, dates, and generic field signals."""

    def _court_status_text(self, data: dict[str, Any]) -> str | None:
        """Return the court-case status, not a provider transport status."""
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

    def _court_stage(self, data: dict[str, Any]) -> str | None:
        """Return the most useful current stage without trusting generic aliases."""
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

    def _specific_court_value(self, data: dict[str, Any], keys: list[str]) -> str | None:
        candidates: list[tuple[int, int, str]] = []
        for index, key in enumerate(keys):
            value = self._string(data.get(key))
            if not value or self._is_generic_court_value(value):
                continue
            candidates.append((self._court_value_specificity(value), -index, value))
        if not candidates:
            return None
        return max(candidates)[2]

    def _first_non_generic_court_value(self, data: dict[str, Any], keys: list[str]) -> str | None:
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
