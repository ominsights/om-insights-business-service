"""eCourts provider quality diagnostics.

Quality checks explain source coverage and provider inconsistencies. They do not
turn optional missing families into warnings unless the raw payload itself gives
us a count or other evidence that something should have been present.

This module is intentionally diagnostic, not advisory. It can say "provider
reported `iaCount=2` but one IA normalized"; it must not say what the lawyer
should do about the IA, whether limitation expired, or whether a party is at
fault. Those decisions require source-preserving AI/lawyer review.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any


class EcourtsIndiaQualityMixin:
    """Applicability-aware diagnostics for normalized eCourts evidence."""

    def _quality_summary(
        self,
        *,
        data: dict[str, Any],
        matter: Any,
        timeline: list[Any],
        orders: list[Any],
        families: dict[str, Any],
        base_warnings: list[Any],
    ) -> dict[str, Any]:
        checks: list[dict[str, Any]] = []
        checks.extend(self._date_quality_checks(matter, data))
        checks.extend(self._count_quality_checks(data, timeline, orders, families))
        checks.append(
            self._quality_check(
                check_id="identity_present",
                status="pass" if self._has_durable_identity(matter) else "warning",
                severity="critical",
                message=(
                    "At least one durable case identifier is present."
                    if self._has_durable_identity(matter)
                    else "Provider did not supply CNR, case number, registration number, or filing number."
                ),
                source_ref="courtCaseData",
            )
        )
        if not getattr(matter, "court_name", None) and not families.get("court_context", {}).get("court_code"):
            checks.append(
                self._quality_check(
                    check_id="court_context_missing",
                    status="warning",
                    severity="medium",
                    message="Provider did not supply court name or court code.",
                    source_ref="courtCaseData",
                )
            )
        warnings = [self._dump_quality_warning(warning) for warning in base_warnings]
        warnings.extend(check for check in checks if check["status"] in {"warning", "invalid", "conflict"})
        return {
            "archetype": self._archetype(data, matter, families),
            "checks": checks,
            "warnings": warnings,
            "source_coverage": {
                key: self._coverage_count(value) for key, value in families.items() if key != "quality"
            },
        }

    def _date_quality_checks(self, matter: Any, data: dict[str, Any]) -> list[dict[str, Any]]:
        checks: list[dict[str, Any]] = []
        date_specs = [
            (
                "filing_date",
                getattr(matter, "filing_date", None),
                "courtCaseData.filingDate",
            ),
            (
                "registration_date",
                getattr(matter, "registration_date", None),
                "courtCaseData.registrationDate",
            ),
            (
                "first_hearing_date",
                getattr(matter, "first_hearing_date", None),
                "courtCaseData.firstHearingDate",
            ),
            (
                "last_hearing_date",
                getattr(matter, "last_hearing_date", None),
                "courtCaseData.lastHearingDate",
            ),
            (
                "next_date",
                getattr(matter, "next_date", None),
                "courtCaseData.nextHearingDate",
            ),
            (
                "decision_date",
                getattr(matter, "decision_date", None),
                "courtCaseData.decisionDate",
            ),
        ]
        parsed: dict[str, datetime] = {}
        for field, value, source_ref in date_specs:
            if not value:
                continue
            parsed_date = self._parse_provider_date(value)
            if parsed_date is None:
                checks.append(
                    self._quality_check(
                        check_id=f"{field}_date_parse_failed",
                        status="warning",
                        severity="low",
                        message=(f"Provider date for {field} could not be parsed; " "raw value preserved."),
                        source_ref=source_ref,
                        field=field,
                    )
                )
            else:
                parsed[field] = parsed_date
        if (
            parsed.get("decision_date")
            and parsed.get("filing_date")
            and parsed["decision_date"] < parsed["filing_date"]
        ):
            checks.append(
                self._quality_check(
                    check_id="decision_before_filing",
                    status="invalid",
                    severity="high",
                    message="Decision date is before filing date in provider data.",
                    source_ref="courtCaseData",
                )
            )
        if (
            parsed.get("first_hearing_date")
            and parsed.get("filing_date")
            and parsed["first_hearing_date"] < parsed["filing_date"]
        ):
            checks.append(
                self._quality_check(
                    check_id="first_hearing_before_filing",
                    status="invalid",
                    severity="high",
                    message="First hearing date is before filing date in provider data.",
                    source_ref="courtCaseData",
                )
            )
        raw_last_hearing = self._string(
            self._first_present(
                data,
                ["lastHearingDate", "last_hearing_date", "lastBusinessDate", "last_business_date"],
            )
        )
        raw_next_listing = self._string(
            self._first_present(data, ["nextDate", "next_date", "dateNextList", "nextHearingDate"])
        )
        raw_last_date = self._parse_provider_date(raw_last_hearing)
        raw_next_date = self._parse_provider_date(raw_next_listing)
        if raw_last_date and raw_last_date.date() > datetime.now(timezone.utc).date():
            checks.append(
                self._quality_check(
                    check_id="future_last_hearing_date",
                    status="warning",
                    severity="high",
                    message=(
                        "Provider lastHearingDate is in the future. It was not treated as a completed hearing."
                    ),
                    source_ref="courtCaseData.lastHearingDate",
                    field="last_hearing_date",
                    actual=raw_last_hearing,
                )
            )
        if raw_next_date and raw_next_listing and self._next_date_matches_terminal_date(data, raw_next_listing):
            checks.append(
                self._quality_check(
                    check_id="terminal_next_date_not_listing",
                    status="warning",
                    severity="high",
                    message=(
                        "Provider nextHearingDate matches or predates the terminal case date. "
                        "It was treated as a disposal/closure date, not a current listed date."
                    ),
                    source_ref="courtCaseData.nextHearingDate",
                    field="next_date",
                    actual=raw_next_listing,
                )
            )
        latest_completed = self._latest_completed_hearing_date_for_listing_validation(data)
        if (
            raw_next_date
            and latest_completed
            and raw_next_date.date() <= latest_completed.date()
            and not (raw_next_listing and self._next_date_matches_terminal_date(data, raw_next_listing))
        ):
            checks.append(
                self._quality_check(
                    check_id="stale_next_date_before_latest_hearing",
                    status="warning",
                    severity="high",
                    message=(
                        "Provider nextHearingDate is not newer than the latest completed hearing. "
                        "It was not treated as the matter's current listed date."
                    ),
                    source_ref="courtCaseData.nextHearingDate",
                    field="next_date",
                    actual=raw_next_listing,
                )
            )
        elif (
            raw_last_date
            and raw_next_date
            and raw_last_date.date() == raw_next_date.date()
            and not self._has_hearing_history_source(data)
        ):
            checks.append(
                self._quality_check(
                    check_id="ambiguous_last_hearing_equals_listing",
                    status="warning",
                    severity="medium",
                    message=(
                        "Provider lastHearingDate equals nextHearingDate without hearing history. "
                        "It was treated as an ambiguous listed/order date, not an independent completed hearing."
                    ),
                    source_ref="courtCaseData.lastHearingDate",
                    field="last_hearing_date",
                    actual=raw_last_hearing,
                )
            )
        modified_at = getattr(matter, "provider_data_modified_at", None)
        if (
            data.get("entityInfo")
            and self._first_present(data["entityInfo"], ["dateModified", "date_modified"])
            and modified_at is None
        ):
            checks.append(
                self._quality_check(
                    check_id="provider_modified_date_parse_failed",
                    status="warning",
                    severity="low",
                    message=(
                        "Provider modified timestamp could not be parsed; " "raw timestamp remains in raw snapshot."
                    ),
                    source_ref="entityInfo.dateModified",
                )
            )
        return checks

    def _count_quality_checks(
        self,
        data: dict[str, Any],
        timeline: list[Any],
        orders: list[Any],
        families: dict[str, Any],
    ) -> list[dict[str, Any]]:
        hearing_events = [event for event in timeline if getattr(event, "event_type", None) == "court_hearing"]
        comparisons = [
            ("order_count_consistent", "orderCount", self._len(orders), "orders"),
            (
                "hearing_count_consistent",
                "hearingCount",
                len(hearing_events),
                "timeline_events",
            ),
            (
                "ia_count_consistent",
                "iaCount",
                self._len(families.get("applications")),
                "applications",
            ),
        ]
        checks: list[dict[str, Any]] = []
        for check_id, raw_key, normalized_count, family in comparisons:
            raw_count = self._int_or_none(data.get(raw_key))
            if raw_count is None:
                continue
            status = "pass" if raw_count == normalized_count else "warning"
            checks.append(
                self._quality_check(
                    check_id=check_id,
                    status=status,
                    severity="medium" if status == "warning" else "info",
                    message=(
                        f"Provider {raw_key} matches normalized {family} count."
                        if status == "pass"
                        else (
                            f"Provider {raw_key}={raw_count} but normalized " f"{family} count is {normalized_count}."
                        )
                    ),
                    source_ref=f"courtCaseData.{raw_key}",
                    expected=raw_count,
                    actual=normalized_count,
                )
            )
        return checks

    def _archetype(self, data: dict[str, Any], matter: Any, families: dict[str, Any]) -> dict[str, Any]:
        text = " ".join(
            str(value)
            for value in [
                getattr(matter, "case_type", None),
                getattr(matter, "case_type_full", None),
                data.get("caseCategoryFacetPath"),
                getattr(matter, "status", None),
                " ".join(item.get("raw_text", "") for item in families.get("legal_provisions", [])),
            ]
            if value
        ).lower()
        tags: list[str] = []
        rules = [
            (
                "criminal",
                r"\bcriminal\b|\bfir\b|\bipc\b|\bbns\b|\bbnss\b|\bcrpc\b|\baccused\b",
            ),
            ("civil", r"\bcivil\b|\bsuit\b|\bcpc\b|\bplaintiff\b"),
            (
                "appeal_or_revision",
                r"\bappeal\b|\brevision\b|\bslp\b|\brfa\b|\bsa\b",
            ),
            ("writ", r"\bwrit\b|\bart\.?\s*226\b|\barticle\s+226\b"),
            ("arbitration", r"\barbitration\b"),
            ("ni_138", r"\b138\b.*\b(?:ni|negotiable)\b|\bcheque\b"),
            ("tribunal_or_company", r"\bnclt\b|\bnclat\b|\bibc\b|\bcompany\b"),
            ("consumer", r"\bconsumer\b"),
        ]
        for tag, pattern in rules:
            if re.search(pattern, text, flags=re.IGNORECASE):
                tags.append(tag)
        if families.get("criminal_context") and "criminal" not in tags:
            tags.append("criminal")
        return {
            "primary": tags[0] if tags else "unknown",
            "tags": tags,
            "confidence": "medium" if tags else "cannot_determine",
            "reasons": ["derived_from_provider_fields"] if tags else [],
        }

    def _quality_check(
        self,
        *,
        check_id: str,
        status: str,
        severity: str,
        message: str,
        source_ref: str,
        field: str | None = None,
        expected: Any | None = None,
        actual: Any | None = None,
    ) -> dict[str, Any]:
        item = {
            "check_id": check_id,
            "status": status,
            "severity": severity,
            "message": message,
            "source_ref": source_ref,
        }
        if field:
            item["field"] = field
        if expected is not None:
            item["expected"] = expected
        if actual is not None:
            item["actual"] = actual
        return item

    def _dump_quality_warning(self, warning: Any) -> dict[str, Any]:
        if hasattr(warning, "model_dump"):
            return warning.model_dump(mode="json")
        return dict(warning) if isinstance(warning, dict) else {"message": str(warning)}

    def _parse_provider_date(self, value: Any) -> datetime | None:
        text = self._string(value)
        if not text:
            return None
        normalized = text.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError:
            parsed = None
        if parsed is None:
            for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
                try:
                    parsed = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    continue
        if parsed is None:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _has_durable_identity(self, matter: Any) -> bool:
        return any(
            getattr(matter, field, None)
            for field in (
                "cnr_number",
                "case_number",
                "registration_number",
                "filing_number",
            )
        )

    def _int_or_none(self, value: Any) -> int | None:
        if value is None or value == "":
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    def _len(self, value: Any) -> int:
        return len(value) if isinstance(value, list) else 0

    def _coverage_count(self, value: Any) -> int:
        if isinstance(value, list):
            return len(value)
        if isinstance(value, dict):
            if "items" in value and isinstance(value["items"], list):
                return len(value["items"])
            return 1 if any(item not in (None, "", [], {}) for item in value.values()) else 0
        return 1 if value else 0
