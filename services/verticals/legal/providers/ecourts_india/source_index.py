"""Source-index construction for normalized eCourts evidence.

The source index is the lean provenance layer for Legal imports. It stays
embedded in existing import snapshots and points normalized facts back to raw
provider paths and bounded excerpts. It is intentionally not a separate
collection until query volume, retention policy, or audit workflow requires it.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

SOURCE_INDEX_KEY = "source_index"
CASE_DATA_SOURCE_MAP_KEY = "__case_data_source_map__"
CASE_DATA_RAW_BLOCKS = ("courtCaseData", "tribunalCaseData")


class EcourtsIndiaSourceIndexMixin:
    """Build compact source references for normalized provider facts."""

    _SOURCE_EXCERPT_LIMIT = 500

    _MATTER_SOURCE_ALIASES: dict[str, tuple[str, ...]] = {
        "cnr_number": ("cnr", "cnrNumber", "cino"),
        "court_name": ("courtName", "court", "establishmentName"),
        "case_type": ("caseType", "type"),
        "case_type_full": ("caseTypeSub", "caseTypeDescription"),
        "case_number": ("caseNumber", "caseNo", "registrationNumber"),
        "filing_number": ("filingNumber", "filingNo"),
        "registration_number": ("registrationNumber", "regNo"),
        "status": ("caseStatus", "statusOfCase", "courtStatus"),
        "stage": ("stageOfCase", "stageOfCaseRaw", "stage"),
        "current_purpose": ("purpose", "purposeOfListing", "nextPurpose"),
        "next_date": ("nextDate", "next_date", "dateNextList", "nextHearingDate"),
        "filing_date": ("filingDate", "filing_date"),
        "registration_date": ("registrationDate", "registration_date"),
        "decision_date": ("decisionDate", "decision_date", "disposalDate"),
        "first_hearing_date": ("firstHearingDate", "first_hearing_date"),
        "last_hearing_date": ("lastHearingDate", "last_hearing_date", "lastBusinessDate", "last_business_date"),
        "last_business_text": ("businessOnDateEntries", "businessDetails"),
        "disposal_type": ("disposalTypeRaw", "disposalType", "natureOfDisposal"),
        "contested_status": ("contestedStatus",),
        "case_duration_days": ("caseDurationDays",),
        "filing_to_first_hearing_days": ("filingToFirstHearingDays",),
        "hearing_count": ("hearingCount",),
        "order_count": ("orderCount", "interimOrderCount", "judgmentCount"),
        "district": ("district", "districtName"),
        "state": ("state", "stateName"),
        "judges": ("judges", "judge", "bench"),
        "petitioners": ("petitioners", "petitioner", "appellants"),
        "respondents": ("respondents", "respondent"),
        "advocates": ("advocates", "advocate", "counsels", "petitionerAdvocates"),
        "respondent_advocates": ("respondentAdvocates", "respondentCounsels"),
        "acts_sections": ("acts", "actsSections", "actsAndSections", "sections"),
        "provider_data_modified_at": ("entityInfo.dateModified",),
    }

    def _source_index(
        self,
        *,
        raw: Any,
        data: dict[str, Any],
        matter: Any,
        timeline: list[Any],
        orders: list[Any],
        evidence: dict[str, Any],
        request_kind: str,
        include_raw: bool,
        checked_at: datetime,
    ) -> dict[str, Any]:
        entries: dict[str, dict[str, Any]] = {}
        context = {
            "request_kind": request_kind,
            "provider_request_id": self._provider_request_id(raw),
            "checked_at": checked_at.isoformat(),
            "provider_modified_at": self._iso_or_none(getattr(matter, "provider_data_modified_at", None)),
            "raw_payload_retained": include_raw,
        }

        for entry in self._matter_source_entries(raw, data, matter, context):
            self._add_source_entry(entries, entry)
        for event in timeline:
            entry = self._model_source_entry(
                raw=raw,
                item=event,
                fallback_type="timeline_event",
                context=context,
            )
            if entry:
                self._add_source_entry(entries, entry)
        for order in orders:
            entry = self._model_source_entry(
                raw=raw,
                item=order,
                fallback_type="court_order",
                context=context,
            )
            if entry:
                self._add_source_entry(entries, entry)
        for record in self._iter_source_records(evidence):
            entry = self._dict_source_entry(raw=raw, record=record, context=context)
            if entry:
                self._add_source_entry(entries, entry)

        return entries

    def _matter_source_entries(
        self,
        raw: Any,
        data: dict[str, Any],
        matter: Any,
        context: dict[str, Any],
    ) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for field, aliases in self._MATTER_SOURCE_ALIASES.items():
            value = getattr(matter, field, None)
            if value in (None, "", [], {}):
                continue
            if field in {"stage", "current_purpose", "next_date", "last_hearing_date"}:
                source_key, raw_value = self._derived_matter_raw_value(data, field)
                if source_key is None:
                    source_key, raw_value = self._matter_raw_value(data, aliases)
            else:
                source_key, raw_value = self._matter_raw_value(data, aliases)
                if source_key is None:
                    source_key, raw_value = self._derived_matter_raw_value(data, field)
            if source_key is None:
                continue
            raw_path = self._matter_raw_path(source_key)
            entries.append(
                self._source_entry(
                    source_ref=f"matter:{field}",
                    source_type="matter_field",
                    raw_paths=[raw_path],
                    raw_keys=[source_key],
                    raw_value_excerpt=self._source_excerpt(raw_value if raw_value not in (None, "", [], {}) else value),
                    trust_state=getattr(matter, "trust_state", None),
                    context=context,
                    raw=raw,
                )
            )
        return entries

    def _derived_matter_raw_value(self, data: dict[str, Any], field: str) -> tuple[str | None, Any]:
        return None, None

    def _model_source_entry(
        self,
        *,
        raw: Any,
        item: Any,
        fallback_type: str,
        context: dict[str, Any],
    ) -> dict[str, Any] | None:
        source_ref = self._string(getattr(item, "source_ref", None))
        if not source_ref:
            return None
        raw_paths = self._source_paths_from_item(item, source_ref)
        return self._source_entry(
            source_ref=source_ref,
            source_type=self._string(getattr(item, "source_type", None)) or fallback_type,
            raw_paths=raw_paths,
            raw_keys=list(getattr(item, "source_raw_keys", []) or []),
            raw_value_excerpt=self._string(getattr(item, "source_value_excerpt", None)),
            trust_state=getattr(item, "trust_state", None),
            document_id=getattr(item, "document_id", None) or getattr(item, "linked_document_id", None),
            context=context,
            raw=raw,
        )

    def _dict_source_entry(
        self,
        *,
        raw: Any,
        record: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any] | None:
        source_ref = self._string(record.get("source_ref"))
        if not source_ref:
            return None
        raw_paths = self._source_paths_from_record(record, source_ref)
        return self._source_entry(
            source_ref=source_ref,
            source_type=self._string(record.get("source_type")) or "case_detail",
            raw_paths=raw_paths,
            raw_keys=list(record.get("raw_keys") or []),
            raw_value_excerpt=self._string(record.get("source_value_excerpt")),
            trust_state=record.get("trust_state"),
            context=context,
            raw=raw,
        )

    def _source_entry(
        self,
        *,
        source_ref: str,
        source_type: str,
        raw_paths: list[str],
        raw_keys: list[str],
        raw_value_excerpt: str | None,
        trust_state: Any,
        context: dict[str, Any],
        raw: Any,
        document_id: str | None = None,
    ) -> dict[str, Any]:
        paths = list(dict.fromkeys(path for path in raw_paths if path))
        excerpt = raw_value_excerpt or self._excerpt_from_raw_paths(raw, paths)
        entry = {
            "source_ref": source_ref,
            "provider": self.PROVIDER.value,
            "request_kind": context.get("request_kind"),
            "provider_request_id": context.get("provider_request_id"),
            "source_type": source_type,
            "raw_path": paths[0] if paths else None,
            "raw_paths": paths,
            "raw_keys": list(dict.fromkeys(str(key) for key in raw_keys if key)),
            "raw_value_excerpt": excerpt,
            "checked_at": context.get("checked_at"),
            "provider_modified_at": context.get("provider_modified_at"),
            "raw_payload_retained": context.get("raw_payload_retained"),
            "trust_state": self._string(trust_state),
        }
        if document_id:
            entry["document_id"] = document_id
        return {key: value for key, value in entry.items() if value not in (None, [], {})}

    def _add_source_entry(self, entries: dict[str, dict[str, Any]], entry: dict[str, Any]) -> None:
        source_ref = entry.get("source_ref")
        if not source_ref:
            return
        existing = entries.get(source_ref)
        if not existing:
            entries[source_ref] = entry
            return
        for key in ("raw_paths", "raw_keys"):
            existing[key] = list(dict.fromkeys([*(existing.get(key) or []), *(entry.get(key) or [])]))
        if not existing.get("raw_path") and existing.get("raw_paths"):
            existing["raw_path"] = existing["raw_paths"][0]
        if not existing.get("raw_value_excerpt") and entry.get("raw_value_excerpt"):
            existing["raw_value_excerpt"] = entry["raw_value_excerpt"]

    def _iter_source_records(self, value: Any):
        if isinstance(value, dict):
            if value.get("source_ref"):
                yield value
            for item in value.values():
                yield from self._iter_source_records(item)
        elif isinstance(value, list):
            for item in value:
                yield from self._iter_source_records(item)

    def _matter_raw_value(self, data: dict[str, Any], aliases: tuple[str, ...]) -> tuple[str | None, Any]:
        for alias in aliases:
            if "." in alias:
                value = self._value_from_data_path(data, alias)
                if self._meaningful(value):
                    return alias, value
                continue
            if alias in data and self._meaningful(data[alias]):
                return self._case_data_source_ref(data, alias), data[alias]
        return None, None

    def _matter_raw_path(self, source_key: str) -> str:
        if source_key.startswith("entityInfo."):
            return "$.data." + source_key
        if source_key == "courtCaseData" or source_key.startswith("courtCaseData."):
            return "$.data." + source_key
        if source_key == "tribunalCaseData" or source_key.startswith("tribunalCaseData."):
            return "$.data." + source_key
        return self._source_raw_path(f"courtCaseData.{source_key}")

    def _case_data_source_ref(
        self,
        data: dict[str, Any],
        source_key: str,
        *,
        index: int | None = None,
    ) -> str:
        if source_key.startswith(CASE_DATA_RAW_BLOCKS):
            ref = source_key
        else:
            source_map = data.get(CASE_DATA_SOURCE_MAP_KEY)
            block = source_map.get(source_key) if isinstance(source_map, dict) else None
            ref = f"{block or 'courtCaseData'}.{source_key}"
        if index is not None and not ref.endswith(f"[{index}]"):
            ref = f"{ref}[{index}]"
        return ref

    def _source_paths_from_item(self, item: Any, source_ref: str) -> list[str]:
        raw_paths = list(getattr(item, "source_raw_paths", []) or [])
        raw_path = self._string(getattr(item, "source_raw_path", None))
        if raw_path:
            raw_paths.insert(0, raw_path)
        if not raw_paths:
            fallback = self._source_raw_path(source_ref)
            if fallback:
                raw_paths.append(fallback)
        return list(dict.fromkeys(raw_paths))

    def _source_paths_from_record(self, record: dict[str, Any], source_ref: str) -> list[str]:
        raw_paths = list(record.get("source_raw_paths") or [])
        raw_path = self._string(record.get("source_raw_path") or record.get("raw_path"))
        if raw_path:
            raw_paths.insert(0, raw_path)
        if not raw_paths:
            fallback = self._source_raw_path(source_ref)
            if fallback:
                raw_paths.append(fallback)
        return list(dict.fromkeys(raw_paths))

    def _excerpt_from_raw_paths(self, raw: Any, raw_paths: list[str]) -> str | None:
        for raw_path in raw_paths:
            value = self._value_from_raw_path(raw, raw_path)
            excerpt = self._source_excerpt(value)
            if excerpt:
                return excerpt
        return None

    def _source_excerpt(self, value: Any) -> str | None:
        if value in (None, "", [], {}):
            return None
        if isinstance(value, str):
            text = value
        elif isinstance(value, (int, float, bool)):
            text = str(value)
        elif isinstance(value, list):
            text = " | ".join(str(item) for item in value[:5] if item not in (None, "", [], {}))
        elif isinstance(value, dict):
            parts = []
            for key, item in list(value.items())[:10]:
                if item in (None, "", [], {}):
                    continue
                parts.append(f"{key}: {item}")
            text = " | ".join(parts)
        else:
            text = str(value)
        text = " ".join(text.split())
        return text[: self._SOURCE_EXCERPT_LIMIT].rstrip() if text else None

    def _value_from_data_path(self, data: dict[str, Any], path: str) -> Any:
        value: Any = data
        for part in path.split("."):
            if not isinstance(value, dict):
                return None
            value = value.get(part)
        return value

    def _value_from_raw_path(self, raw: Any, raw_path: str) -> Any:
        if not raw_path or raw_path == "$":
            return raw
        if not raw_path.startswith("$."):
            return None
        value: Any = raw
        for token in raw_path[2:].split("."):
            if not token:
                continue
            key, indexes = self._path_token(token)
            if key:
                if not isinstance(value, dict):
                    return None
                value = value.get(key)
            for index in indexes:
                if not isinstance(value, list) or index >= len(value):
                    return None
                value = value[index]
        return value

    def _path_token(self, token: str) -> tuple[str, list[int]]:
        key = token.split("[", 1)[0]
        indexes: list[int] = []
        remainder = token[len(key) :]
        while remainder.startswith("["):
            end = remainder.find("]")
            if end == -1:
                break
            try:
                indexes.append(int(remainder[1:end]))
            except ValueError:
                break
            remainder = remainder[end + 1 :]
        return key, indexes

    def _iso_or_none(self, value: Any) -> str | None:
        if isinstance(value, datetime):
            return value.isoformat()
        return self._string(value)
