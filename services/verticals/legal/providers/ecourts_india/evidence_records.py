"""Raw-record evidence families for eCourts case-detail payloads."""

from __future__ import annotations

import re
from typing import Any


class EcourtsIndiaEvidenceRecordsMixin:
    """Normalize IA/process/registry/related-case evidence families."""

    _APPLICATION_CLASSIFIERS: tuple[tuple[str, str], ...] = (
        ("interim_relief", r"\binterim\b|\bstay\b|\binjunction\b"),
        (
            "vacate_stay",
            r"\bvacat(?:e|ion)\b.*\bstay\b|\bvacation\s+of\s+interim\s+order\b",
        ),
        ("early_hearing", r"\bearly\s+hearing\b|\badvanc(?:e|ing)\s+hearing\b"),
        ("impleadment_or_intervention", r"\bimplead(?:ment)?\b|\bintervention\b"),
        ("amendment", r"\bamend(?:ment|ed)\b"),
        ("exemption", r"\bexemption\b"),
        ("personal_appearance", r"\bpersonal\s+appearance\b|\bappearance\b"),
        ("substitution_or_lr", r"\blegal\s+representative\b|\blr\b|\bsubstitution\b"),
        ("compromise_or_withdrawal", r"\bcompromise\b|\bwithdraw(?:al)?\b"),
        ("bail_or_warrant", r"\bbail\b|\bwarrant\b"),
        (
            "documents_on_record",
            r"\b(document|documents|annexure|paper\s+book).*record\b|" r"\bplace\s+on\s+record\b",
        ),
        ("extension_of_time", r"\bextension\s+of\s+time\b|\bextend(?:ing)?\s+time\b"),
    )

    def _applications(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for source_key, index, item in self._records_from_aliases(
            data,
            [
                "interlocutoryApplications",
                "iaDetails",
                "interlocutoryApplicationDetails",
            ],
        ):
            text = self._record_text(item, ["particular", "type", "description", "remark"])
            records.append(
                {
                    **self._envelope(
                        self._record_source_ref(data, source_key, index),
                        raw_keys=(list(item.keys()) if isinstance(item, dict) else [source_key]),
                    ),
                    "ia_number": self._record_value(item, ["regNo", "iaNumber", "applicationNumber", "number"]),
                    "particular": self._record_value(item, ["particular", "type", "description"]),
                    "classification": self._classify_application(text),
                    "filed_by": self._record_value(item, ["filedBy", "party", "side"]),
                    "filing_date": self._record_value(item, ["filingDate", "date", "filedOn"]),
                    "filing_number": self._record_value(item, ["filingNo", "filingNumber"]),
                    "registration_date": self._record_value(item, ["registrationDate", "registeredOn"]),
                    "status": self._record_value(item, ["status", "iaStatus"]),
                    "respondent": self._record_value(item, ["respondent", "respondents"]),
                    "action_type": self._record_value(item, ["actionType", "action", "applicationAction"]),
                    "bench_location": self._record_value(item, ["benchLocation", "bench", "location"]),
                    "remark": self._record_value(item, ["remark", "remarks", "orderResult"]),
                    "source_text": text,
                }
            )
        return records

    def _process_events(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for source_key, index, item in self._records_from_aliases(
            data, ["processes", "processDetails", "processEvents"]
        ):
            text = self._record_text(item, ["processTitle", "title", "type", "status"])
            records.append(
                {
                    **self._envelope(
                        self._record_source_ref(data, source_key, index),
                        raw_keys=(list(item.keys()) if isinstance(item, dict) else [source_key]),
                    ),
                    "process_id": self._record_value(item, ["processId", "id", "number"]),
                    "process_date": self._record_value(item, ["processDate", "date"]),
                    "title": self._record_value(item, ["processTitle", "title", "type"]),
                    "status": self._record_value(item, ["status", "serviceStatus"]),
                    "recipient": self._record_value(item, ["recipient", "party", "servedOn"]),
                    "service_outcome": self._service_outcome(text),
                    "source_text": text,
                }
            )
        return records

    def _named_records(self, data: dict[str, Any], aliases: list[str], family: str) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for source_key, index, item in self._records_from_aliases(data, aliases):
            records.append(
                {
                    **self._envelope(
                        self._record_source_ref(data, source_key, index),
                        raw_keys=(list(item.keys()) if isinstance(item, dict) else [source_key]),
                    ),
                    "family": family,
                    "record": self._safe_record(item),
                    "source_text": self._record_text(
                        item,
                        ["name", "title", "type", "description", "status", "remark"],
                    ),
                }
            )
        return records

    def _registry_defects(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        records = self._named_records(
            data,
            ["registryDefects", "objections", "officeReports", "scrutinyStatus"],
            "registry_defect",
        )
        for source_key in ("filedDocuments", "notices"):
            value = data.get(source_key)
            values = value if isinstance(value, list) else []
            for index, item in enumerate(values):
                text = self._record_text(item, ["status", "remark", "remarks", "description", "documentName"])
                if not re.search(
                    r"\b(defect|objection|office report|scrutiny)\b",
                    text or "",
                    re.IGNORECASE,
                ):
                    continue
                records.append(
                    {
                        **self._envelope(
                            self._record_source_ref(data, source_key, index),
                            raw_keys=(list(item.keys()) if isinstance(item, dict) else [source_key]),
                        ),
                        "family": "registry_defect",
                        "record": self._safe_record(item),
                        "source_text": text,
                    }
                )
        return records

    def _registry_status(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for status_type, source_key in (
            ("defect_free_reported", "ncltDefectFree"),
            ("pending_at_scrutiny", "ncltPendingAtScrutiny"),
            ("refiled_reported", "ncltRefiled"),
            ("refiled_date", "ncltRefiledDate"),
            ("filing_info_backlog", "ncltFilingInfoBacklog"),
        ):
            value = data.get(source_key)
            if not self._meaningful(value):
                continue
            text = self._record_text(
                value,
                ["status", "value", "date", "remark", "remarks", "description", "message"],
            )
            text = text or self._string(value)
            records.append(
                {
                    **self._envelope(
                        self._case_data_source_ref(data, source_key),
                        raw_keys=[source_key],
                    ),
                    "registry_status_type": status_type,
                    "value": text,
                    "status_date": self._registry_status_date(source_key=source_key, value=value),
                    "record": self._safe_record(value) if isinstance(value, (dict, list)) else {"value": text},
                    "source_text": text,
                }
            )
        return records

    def _registry_status_date(self, *, source_key: str, value: Any) -> str | None:
        if source_key == "ncltRefiledDate":
            return self._string(value)
        if isinstance(value, dict):
            return self._record_value(value, ["date", "statusDate", "updatedOn", "refiledDate"])
        text = self._string(value)
        if not text:
            return None
        match = re.search(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b", text)
        return self._string(match.group(0)) if match else None

    def _criminal_context(self, data: dict[str, Any]) -> dict[str, Any]:
        source_key, value = self._first_present_with_key(data, ["firDetails", "fir", "firInfo"])
        if not self._meaningful(value):
            return {}
        return {
            **self._envelope(
                f"courtCaseData.{source_key}",
                raw_keys=(list(value.keys()) if isinstance(value, dict) else [source_key] if source_key else []),
                applicability="expected",
            ),
            "record": self._safe_record(value),
        }

    def _connected_matters(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for aliases, relationship in (
            (["linkCases", "linkedCases"], "linked"),
            (["taggedMatters", "taggedCases"], "tagged"),
            (["ncltParentCase"], "parent"),
            (["ncltAppealMapping"], "appeal_mapping"),
        ):
            for source_key, index, item in self._records_from_aliases(data, aliases):
                records.append(
                    {
                        **self._envelope(
                            self._record_source_ref(data, source_key, index),
                            raw_keys=(list(item.keys()) if isinstance(item, dict) else [source_key]),
                        ),
                        "relationship": relationship,
                        "case_number": self._record_value(
                            item,
                            ["caseNumber", "caseNo", "case_no", "caseNoDisplay", "cnr", "cnrNumber"],
                        ),
                        "filing_number": self._record_value(item, ["filingNumber", "filingNo", "filing_no"]),
                        "case_type": self._record_value(item, ["caseType", "caseTypeRaw", "case_type"]),
                        "cnr_number": self._record_value(item, ["cnr", "cnrNumber", "cino"]),
                        "record": self._safe_record(item),
                    }
                )
        return records

    def _lower_court_context(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for source_key, index, item in self._records_from_aliases(
            data,
            [
                "earlierCourtDetails",
                "earlierCourts",
                "subordinateCourt",
                "lowerCourtDetails",
            ],
        ):
            records.append(
                {
                    **self._envelope(
                        self._record_source_ref(data, source_key, index),
                        raw_keys=(list(item.keys()) if isinstance(item, dict) else [source_key]),
                    ),
                    "court_name": self._record_value(item, ["courtName", "court", "lowerCourt"]),
                    "case_number": self._record_value(item, ["caseNumber", "caseNo"]),
                    "decision_date": self._record_value(item, ["decisionDate", "orderDate", "date"]),
                    "outcome": self._record_value(item, ["outcome", "decision", "status"]),
                    "record": self._safe_record(item),
                }
            )
        return records

    def _cause_list_entries(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for source_key, index, item in self._records_from_aliases(
            data, ["causeListEntries", "causeList", "listingDates", "listings"]
        ):
            records.append(
                {
                    **self._envelope(
                        self._record_source_ref(data, source_key, index),
                        raw_keys=(list(item.keys()) if isinstance(item, dict) else [source_key]),
                        source_type=("cause_list" if "cause" in source_key.lower() else "case_detail"),
                    ),
                    "listing_date": self._record_value(item, ["date", "listingDate", "hearingDate"]),
                    "listing_no": self._record_value(item, ["listingNo", "serialNo", "itemNo"]),
                    "case_number": self._record_value(item, ["caseNumber", "caseNo"]),
                    "court_no": self._record_value(item, ["courtNo", "court"]),
                    "judge": self._record_value(item, ["judge", "judgeName"]),
                    "status": self._record_value(item, ["status", "stage"]),
                    "record": self._safe_record(item),
                }
            )
        return records

    def _provider_analysis(self, data: dict[str, Any]) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        if self._meaningful(data.get("caseAiAnalysis")):
            items.append(
                {
                    **self._envelope(
                        "caseAiAnalysis",
                        raw_keys=["caseAiAnalysis"],
                        source_type="provider_ai",
                        trust_state=self._PROVIDER_AI_TRUST,
                    ),
                    "analysis_type": "case",
                    "record": self._safe_record(data.get("caseAiAnalysis")),
                }
            )
        files = data.get("files")
        file_items = files.get("files") if isinstance(files, dict) else []
        if isinstance(file_items, list):
            for index, item in enumerate(file_items):
                if not isinstance(item, dict) or not self._meaningful(item.get("aiAnalysis")):
                    continue
                items.append(
                    {
                        **self._envelope(
                            f"files.files[{index}].aiAnalysis",
                            raw_keys=["aiAnalysis"],
                            source_type="provider_ai",
                            trust_state=self._PROVIDER_AI_TRUST,
                        ),
                        "analysis_type": "order_file",
                        "filename": self._string(item.get("pdfFile")),
                        "record": self._safe_record(item.get("aiAnalysis")),
                    }
                )
        return {
            "items": items,
            "count": len(items),
            "trust_state": self._PROVIDER_AI_TRUST if items else self._TRUST,
        }

    def _provider_transport(self, raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            return {}
        data = raw.get("data") if isinstance(raw.get("data"), dict) else raw
        meta = raw.get("meta") if isinstance(raw.get("meta"), dict) else {}
        values = {
            "request_id": self._provider_request_id(raw),
            "status": self._string(data.get("status")) if isinstance(data, dict) else None,
            "message": self._string(data.get("message")) if isinstance(data, dict) else None,
            "error": self._string(data.get("error")) if isinstance(data, dict) else None,
            "meta": self._safe_record(meta),
        }
        if not any(value not in (None, "", {}, []) for value in values.values()):
            return {}
        return {
            **self._envelope(
                "raw_payload",
                raw_keys=[key for key, value in values.items() if value not in (None, "", {}, [])],
                source_type="provider_transport",
                applicability="expected",
            ),
            **values,
        }

    def _classify_application(self, text: str | None) -> str | None:
        if not text:
            return None
        for classifier, pattern in self._APPLICATION_CLASSIFIERS:
            if re.search(pattern, text, flags=re.IGNORECASE):
                return classifier
        return None

    def _service_outcome(self, text: str | None) -> str | None:
        if not text:
            return None
        lowered = text.lower()
        if "unserved" in lowered or "not served" in lowered:
            return "unserved"
        if "served" in lowered:
            return "served"
        if "returned" in lowered:
            return "returned"
        if "issued" in lowered:
            return "issued"
        return None
