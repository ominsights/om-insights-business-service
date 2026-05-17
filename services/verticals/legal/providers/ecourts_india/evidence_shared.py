"""Shared source-envelope helpers for eCourts evidence families.

This is the source contract shared by normalized evidence families. Every family
item records provider, source type, source ref, raw path, raw keys,
applicability, presence, and trust state. `source_index.py` turns those local
refs into durable snapshot-level provenance with excerpts, request metadata,
freshness, snapshot id, and retention metadata.
"""

from __future__ import annotations

from typing import Any

from models.verticals.legal import LegalProviderTrustState
from services.verticals.legal.providers.ecourts_india.source_index import (
    SOURCE_INDEX_KEY,
)

NORMALIZED_EVIDENCE_KEYS: tuple[str, ...] = (
    "court_context",
    "alternate_identifiers",
    "legal_provisions",
    "parties",
    "procedural_signals",
    "monetary_direction_hints",
    "applications",
    "process_events",
    "notices",
    "filed_documents",
    "registry_defects",
    "criminal_context",
    "connected_matters",
    "lower_court_context",
    "caveats",
    "cause_list_entries",
    "provider_analysis",
    "provider_transport",
    "quality",
    SOURCE_INDEX_KEY,
)


class EcourtsIndiaEvidenceSharedMixin:
    """Helpers shared by provider evidence-family mixins.

    Keep this module mechanical. Legal interpretation belongs in the specific
    family modules or quality diagnostics, and legal conclusions belong outside
    deterministic provider normalization.
    """

    _TRUST = LegalProviderTrustState.ai_extracted_needs_review.value
    _PROVIDER_AI_TRUST = LegalProviderTrustState.provider_ai_needs_review.value

    def _enum_description(
        self, data: dict[str, Any], enum_name: str, code: Any
    ) -> str | None:
        code_text = self._string(code)
        if not code_text:
            return None
        descriptions = data.get("descriptions")
        lookup = descriptions.get("enumLookup") if isinstance(descriptions, dict) else None
        enum_values = lookup.get(enum_name) if isinstance(lookup, dict) else None
        if isinstance(enum_values, dict):
            for key, value in enum_values.items():
                if str(key).strip().upper() == code_text.upper():
                    return self._string(value)
        return None

    def _envelope(
        self,
        source_ref: str,
        *,
        raw_keys: list[str] | None = None,
        source_type: str = "case_detail",
        applicability: str = "provider_optional",
        presence: str = "present",
        trust_state: str | None = None,
    ) -> dict[str, Any]:
        raw_path = self._source_raw_path(source_ref)
        return {
            "provider": self.PROVIDER.value,
            "source_type": source_type,
            "source_ref": source_ref,
            "source_refs": [source_ref],
            "raw_path": raw_path,
            "source_raw_path": raw_path,
            "source_raw_paths": [raw_path] if raw_path else [],
            "raw_keys": raw_keys or [],
            "applicability": applicability,
            "presence": presence,
            "trust_state": trust_state or self._TRUST,
            "source_warnings": [],
            "quality_score": None,
        }

    def _source_raw_path(self, source_ref: str | None) -> str | None:
        if not source_ref:
            return None
        if source_ref == "raw_payload":
            return "$"
        if source_ref == "courtCaseData" or source_ref.startswith("courtCaseData."):
            return f"$.data.{source_ref}"
        if source_ref.startswith(("files.", "entityInfo.", "descriptions.")):
            return f"$.data.{source_ref}"
        if source_ref == "caseAiAnalysis":
            return "$.data.caseAiAnalysis"
        return None

    def _records_from_aliases(
        self, data: dict[str, Any], aliases: list[str]
    ) -> list[tuple[str, int, Any]]:
        records: list[tuple[str, int, Any]] = []
        for source_key in aliases:
            value = data.get(source_key)
            if not self._meaningful(value):
                continue
            if isinstance(value, list):
                for index, item in enumerate(value):
                    if self._meaningful(item):
                        records.append((source_key, index, item))
            else:
                records.append((source_key, 0, value))
        return records

    def _record_source_ref(
        self, data: dict[str, Any], source_key: str, index: int
    ) -> str:
        if isinstance(data.get(source_key), list):
            return f"courtCaseData.{source_key}[{index}]"
        return f"courtCaseData.{source_key}"

    def _first_present_with_key(
        self, data: dict[str, Any], keys: list[str]
    ) -> tuple[str | None, Any]:
        for key in keys:
            if key in data and self._meaningful(data[key]):
                return key, data[key]
        return None, None

    def _record_value(self, item: Any, keys: list[str]) -> str | None:
        if isinstance(item, dict):
            return self._string(self._first_present(item, keys))
        return self._string(item)

    def _record_text(self, item: Any, keys: list[str]) -> str | None:
        if isinstance(item, dict):
            values = [
                self._string(item.get(key))
                for key in keys
                if self._string(item.get(key))
            ]
            return " ".join(values) if values else None
        return self._string(item)

    def _safe_record(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {
                str(key): self._safe_record(item)
                for key, item in value.items()
                if self._meaningful(item)
            }
        if isinstance(value, list):
            return [self._safe_record(item) for item in value if self._meaningful(item)]
        return self._string(value) if value is not None else None

    def _meaningful(self, value: Any) -> bool:
        if value in (None, "", [], {}):
            return False
        if isinstance(value, str) and self._is_generic_court_value(value):
            return False
        return True

    def _dedupe_records(
        self, records: list[dict[str, Any]], keys: list[str]
    ) -> list[dict[str, Any]]:
        seen: set[tuple[Any, ...]] = set()
        unique: list[dict[str, Any]] = []
        for record in records:
            key = tuple(record.get(item) for item in keys)
            if key in seen:
                continue
            seen.add(key)
            unique.append(record)
        return unique

    def _court_hierarchy(self, court_type: Any) -> str:
        value = str(court_type or "").lower()
        if "supreme" in value:
            return "supreme_court"
        if "high_court" in value or "high court" in value:
            return "high_court"
        if "district" in value:
            return "district_or_subordinate_court"
        if "nclt" in value or "tribunal" in value:
            return "tribunal"
        if "consumer" in value:
            return "consumer_forum"
        return "unknown"
