"""eCourts provider evidence-family orchestration.

This module keeps only the high-level family assembly plus core case identity
evidence. Raw-record families, hint extraction, shared envelope helpers, and
quality diagnostics live in sibling modules so the provider package can scale.
"""

from __future__ import annotations

import re
from typing import Any

from .evidence_hints import EcourtsIndiaEvidenceHintMixin
from .evidence_records import EcourtsIndiaEvidenceRecordsMixin
from .evidence_shared import (
    EcourtsIndiaEvidenceSharedMixin,
)


class EcourtsIndiaEvidenceMixin(
    EcourtsIndiaEvidenceHintMixin,
    EcourtsIndiaEvidenceRecordsMixin,
    EcourtsIndiaEvidenceSharedMixin,
):
    """Source-preserving core evidence families used by the eCourts normalizer."""

    def _evidence_families(
        self,
        *,
        raw: Any,
        data: dict[str, Any],
        matter: Any,
        timeline: list[Any],
        orders: list[Any],
        base_warnings: list[Any],
    ) -> dict[str, Any]:
        families: dict[str, Any] = {
            "court_context": self._court_context(data, matter),
            "alternate_identifiers": self._alternate_identifiers(data),
            "legal_provisions": self._legal_provisions(data),
            "parties": self._party_evidence(data),
            "procedural_signals": self._procedural_signals(timeline),
            "monetary_direction_hints": self._monetary_direction_hints(timeline, data),
            "applications": self._applications(data),
            "process_events": self._process_events(data),
            "notices": self._named_records(data, ["notices", "noticeDetails"], "notice"),
            "filed_documents": self._named_records(
                data,
                ["filedDocuments", "documentsFiled", "documentDetails"],
                "filed_document",
            ),
            "registry_defects": self._registry_defects(data),
            "criminal_context": self._criminal_context(data),
            "connected_matters": self._connected_matters(data),
            "lower_court_context": self._lower_court_context(data),
            "caveats": self._named_records(
                data, ["caveatDetails", "caveats"], "caveat"
            ),
            "cause_list_entries": self._cause_list_entries(data),
            "provider_analysis": self._provider_analysis(data),
            "provider_transport": self._provider_transport(raw),
        }
        families["quality"] = self._quality_summary(
            data=data,
            matter=matter,
            timeline=timeline,
            orders=orders,
            families=families,
            base_warnings=base_warnings,
        )
        return families

    def _court_context(self, data: dict[str, Any], matter: Any) -> dict[str, Any]:
        court_code = self._string(
            self._first_present(data, ["courtCode", "court_code", "cnrCourtCode"])
        )
        judicial_section = self._string(
            self._first_present(data, ["judicialSection", "judicialSectionRaw"])
        )
        state_code = self._string(self._first_present(data, ["stateCode", "state_code"]))
        district_code = self._string(
            self._first_present(data, ["districtCode", "district_code"])
        )
        bench_type = self._string(
            self._first_present(data, ["benchType", "bench_type", "benchName"])
        )
        values = {
            "court_type": getattr(matter, "court_type", None),
            "court_hierarchy": self._court_hierarchy(getattr(matter, "court_type", None)),
            "court_name": getattr(matter, "court_name", None),
            "court_code": court_code,
            "court_code_label": self._enum_description(data, "courtCode", court_code),
            "court_no": self._string(
                self._first_present(data, ["courtNo", "court_no", "court"])
            ),
            "court_complex_code": self._string(
                self._first_present(data, ["complexCode", "courtComplexCode"])
            ),
            "district": getattr(matter, "district", None),
            "district_code": district_code,
            "state": getattr(matter, "state", None),
            "state_code": state_code,
            "state_code_label": self._enum_description(data, "stateCode", state_code),
            "establishment": self._string(
                self._first_present(data, ["establishmentName", "establishment"])
            ),
            "bench_name": self._string(self._first_present(data, ["benchName", "bench"])),
            "bench_type": bench_type,
            "bench_type_label": self._enum_description(data, "benchType", bench_type),
            "judicial_section": judicial_section,
            "judicial_section_label": self._enum_description(
                data, "judicialSection", judicial_section
            ),
            "judges": getattr(matter, "judges", []),
            "judge_codes": self._string_list(
                self._first_present(data, ["judgeCode", "judgeCodes"])
            ),
        }
        return {
            **self._envelope(
                "courtCaseData",
                raw_keys=[
                    key for key, value in values.items() if value not in (None, "", [])
                ],
                applicability="expected",
                presence=(
                    "present"
                    if any(value not in (None, "", []) for value in values.values())
                    else "missing_from_provider"
                ),
            ),
            **values,
        }

    def _alternate_identifiers(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        specs = [
            ("cnr", ["cnr", "cnrNumber", "cino"]),
            ("cnr_court_code", ["cnrCourtCode"]),
            ("cnr_case_number", ["cnrCaseNumber"]),
            ("cnr_year", ["cnrYear"]),
            ("case_number", ["caseNumber", "caseNo"]),
            ("filing_number", ["filingNumber", "filingNo"]),
            ("registration_number", ["registrationNumber", "regNo"]),
            ("diary_number", ["diaryNumber", "diaryNo"]),
            ("diary_year", ["diaryYear"]),
            ("internal_case_number", ["internalCaseNo", "internalCaseNumber"]),
            ("old_case_number", ["oldCaseNumber", "oldCaseNo"]),
            ("new_case_number", ["newCaseNumber", "newCaseNo"]),
            ("transferred_case_number", ["transferredCaseNumber", "transferCaseNo"]),
        ]
        records: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for identifier_type, aliases in specs:
            source_key, raw_value = self._first_present_with_key(data, aliases)
            for value in self._string_list(raw_value):
                key = (identifier_type, value.upper())
                if key in seen or self._is_generic_court_value(value):
                    continue
                seen.add(key)
                records.append(
                    {
                        **self._envelope(
                            f"courtCaseData.{source_key}",
                            raw_keys=[source_key] if source_key else [],
                        ),
                        "identifier_type": identifier_type,
                        "value": value,
                    }
                )
        return records

    def _legal_provisions(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        seen: set[str] = set()
        for source_key in ("acts", "actsSections", "actsAndSections", "sections"):
            value = data.get(source_key)
            values = value if isinstance(value, list) else ([value] if value else [])
            for index, item in enumerate(values):
                raw_text: str | None = None
                act_name: str | None = None
                provision_reference: str | None = None
                if isinstance(item, dict):
                    raw_text = self._string(
                        self._first_present(
                            item,
                            [
                                "raw",
                                "rawText",
                                "text",
                                "value",
                                "description",
                                "section",
                            ],
                        )
                    )
                    act_name = self._string(
                        self._first_present(item, ["act", "actName", "statute"])
                    )
                    provision_reference = self._string(
                        self._first_present(
                            item,
                            [
                                "section",
                                "sections",
                                "article",
                                "rule",
                                "order",
                                "provision",
                            ],
                        )
                    )
                    if not raw_text:
                        raw_text = " ".join(
                            part for part in [act_name, provision_reference] if part
                        ) or None
                else:
                    raw_text = self._string(item)
                    provision_reference = self._provision_reference(raw_text)
                if not raw_text or self._is_generic_court_value(raw_text):
                    continue
                dedup = f"{source_key}:{raw_text}".upper()
                if dedup in seen:
                    continue
                seen.add(dedup)
                records.append(
                    {
                        **self._envelope(
                            f"courtCaseData.{source_key}[{index}]",
                            raw_keys=(
                                list(item.keys())
                                if isinstance(item, dict)
                                else [source_key]
                            ),
                        ),
                        "raw_text": raw_text,
                        "act_name": act_name,
                        "provision_reference": provision_reference,
                        "provision_family": self._provision_family(raw_text),
                    }
                )
        return records

    def _party_evidence(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        records.extend(
            self._party_side_records(
                data,
                side="petitioner",
                party_keys=[
                    "petitioners",
                    "petitioner",
                    "appellants",
                    "complainants",
                    "plaintiffs",
                ],
                advocate_keys=[
                    "petitionerAdvocates",
                    "advocates",
                    "advocate",
                    "counsels",
                ],
            )
        )
        records.extend(
            self._party_side_records(
                data,
                side="respondent",
                party_keys=["respondents", "respondent", "accused", "defendants"],
                advocate_keys=["respondentAdvocates", "respondentCounsels"],
            )
        )
        return records

    def _party_side_records(
        self,
        data: dict[str, Any],
        *,
        side: str,
        party_keys: list[str],
        advocate_keys: list[str],
    ) -> list[dict[str, Any]]:
        source_key, raw_parties = self._first_present_with_key(data, party_keys)
        advocates = self._string_list(self._first_present(data, advocate_keys))
        records: list[dict[str, Any]] = []
        items = (
            raw_parties
            if isinstance(raw_parties, list)
            else ([raw_parties] if raw_parties else [])
        )
        for index, item in enumerate(items):
            if isinstance(item, dict):
                name = self._string(
                    self._first_present(item, ["name", "partyName", "title", "value"])
                )
                role = self._string(
                    self._first_present(item, ["role", "capacity", "type"])
                )
                serial = self._string(
                    self._first_present(item, ["serial", "serialNo", "number"])
                )
            else:
                name = self._string(item)
                role = None
                serial = None
            if not name or self._is_generic_court_value(name):
                continue
            records.append(
                {
                    **self._envelope(
                        f"courtCaseData.{source_key}[{index}]",
                        raw_keys=(
                            list(item.keys())
                            if isinstance(item, dict)
                            else [source_key]
                            if source_key
                            else []
                        ),
                    ),
                    "side": side,
                    "name": name,
                    "role": role,
                    "serial": serial,
                    "advocates": advocates,
                }
            )
        return records

    def _provision_reference(self, text: str | None) -> str | None:
        if not text:
            return None
        match = re.search(
            r"\b(?:u/s|s\.|sec(?:tion)?|article|art\.|order|rule)\s*[-.:]?\s*"
            r"([A-Za-z0-9/().& -]+)",
            text,
            flags=re.IGNORECASE,
        )
        return self._string(match.group(0)) if match else None

    def _provision_family(self, text: str | None) -> str:
        normalized = (text or "").lower()
        if re.search(r"\bipc\b|\bbns\b", normalized):
            return "criminal_offence"
        if re.search(r"\bcrpc\b|\bbnss\b", normalized):
            return "criminal_procedure"
        if "cpc" in normalized or "civil procedure" in normalized:
            return "civil_procedure"
        if "evidence" in normalized or "sakshya" in normalized:
            return "evidence"
        if "article" in normalized or "constitution" in normalized:
            return "constitutional"
        if any(
            marker in normalized
            for marker in (
                "ni act",
                "negotiable",
                "arbitration",
                "ibc",
                "sarfaesi",
                "consumer",
                "rera",
            )
        ):
            return "special_statute"
        return "unknown"
