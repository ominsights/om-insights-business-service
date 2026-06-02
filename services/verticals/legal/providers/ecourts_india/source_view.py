"""Canonical raw-source view for eCourts India Case Detail payloads.

This module is the Problem 3 trust layer. The normalizer decides which facts
are safe for UI and matter persistence; this source view decides what actually
changed at provider-source level. It intentionally keeps unknown raw shapes out
of lawyer-visible changes while still surfacing them as QA pattern candidates.

Pattern reinforcement rule for future agents:
when more real CNR payloads arrive, first analyze the raw payload corpus and add
new stable identity rules here. Only after a field or family is proven across
enough courts should the normalizer promote it into `court_record_facts`.

Scalability rule:
this file is allowed to be dense because source-view behavior must be reviewed
as one trust boundary. If it grows past about 1,000 lines or a second provider
needs the same pattern, split it into a `source_view/` package with
`builder.py`, `canonicalize.py`, and one extractor module per family group.
Do not add a new raw family without a stable identity key and a corpus-shaped
test that proves hash stability against provider noise.

Limit of corpus learning:
future imports can teach us new raw families, stable identity keys, and false
positive diff patterns. They cannot fix provider outages, stale provider scrape
windows, missing court data, or cause-list freshness by themselves. Those need
provider orchestration or a separately designed cause-list evidence surface.

Prompt boundary:
source-view discoveries should become deterministic extractors, identity rules,
or curated evidence families before they reach CE. Never use "AI can inspect
raw JSON" as a substitute for this source-view/normalizer learning loop.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any
from urllib.parse import urlparse

from models.verticals.legal import is_disposed_court_status
from models.verticals.legal.fingerprints import stable_hash

from .source_view_rules import KNOWN_COURT_CASE_DATA_KEYS, TRANSPORT_KEYS

SOURCE_VIEW_VERSION = "ecourts_case_detail_source_view_v2"
PROVIDER = "ecourts_india"


@dataclass(frozen=True)
class SourceRecordSpec:
    family: str
    source_key: str
    source_ref: str
    raw_path: str
    item: dict[str, Any]
    index: int | None = None


class EcourtsIndiaSourceViewBuilder:
    """Build a deterministic, diffable view from raw eCourts Case Detail.

    The view is more permissive than `court_record_facts` because it is not
    displayed directly. It still canonicalizes aggressively so provider request
    metadata, presigned URL churn, whitespace, and object key order do not
    generate false court-update signals.
    """

    view_version = SOURCE_VIEW_VERSION
    provider = PROVIDER

    def build(self, raw_payload: dict[str, Any] | list[Any] | None) -> dict[str, Any]:
        data = self._case_data(raw_payload)
        tribunal = self._tribunal_data(raw_payload)
        descriptions = self._descriptions(raw_payload)
        families: dict[str, dict[str, dict[str, Any]]] = {}

        self._add_court_facts(families, data, tribunal, descriptions)
        self._add_record_family(
            families,
            family="hearing_history",
            data=data,
            keys=("historyOfCaseHearings", "caseHistory", "hearingHistory"),
            raw_prefix="data.courtCaseData",
        )
        self._add_record_family(
            families,
            family="business_on_date",
            data=data,
            keys=("businessOnDateEntries", "businessOnDate", "businessOnDateDetails"),
            raw_prefix="data.courtCaseData",
        )
        self._add_orders(families, data)
        self._add_order_files(families, raw_payload)
        self._add_record_family(
            families,
            family="applications",
            data=data,
            keys=("interlocutoryApplications", "applications", "iaDetails", "interlocutoryApplicationDetails"),
            raw_prefix="data.courtCaseData",
        )
        self._add_record_family(
            families,
            family="process_events",
            data=data,
            keys=("processes", "processDetails", "processEvents"),
            raw_prefix="data.courtCaseData",
        )
        self._add_record_family(
            families,
            family="notices",
            data=data,
            keys=("notices", "noticeDetails"),
            raw_prefix="data.courtCaseData",
        )
        self._add_record_family(
            families,
            family="filed_documents",
            data=data,
            keys=("filedDocuments", "documentsFiled", "documentDetails"),
            raw_prefix="data.courtCaseData",
        )
        self._add_registry_status(families, data)
        self._add_record_family(
            families,
            family="registry_defects",
            data=data,
            keys=("registryDefects", "objections", "officeReports", "scrutinyStatus"),
            raw_prefix="data.courtCaseData",
        )
        self._add_connected_matters(families, data)
        self._add_record_family(
            families,
            family="lower_court_context",
            data=data,
            keys=("lowerCourtDetails", "lowerCourt", "trialCourtDetails"),
            raw_prefix="data.courtCaseData",
        )
        self._add_record_family(
            families,
            family="cause_list_entries",
            data=data,
            keys=("causeListEntries", "causeList", "listingDates"),
            raw_prefix="data.courtCaseData",
        )
        self._add_record_family(
            families,
            family="caveats",
            data=data,
            keys=("caveatDetails", "caveats"),
            raw_prefix="data.courtCaseData",
        )
        self._add_criminal_context(families, data)
        self._add_unmapped_provider_blocks(families, data)

        families = {family: records for family, records in sorted(families.items()) if records}
        view = {
            "view_version": self.view_version,
            "provider": self.provider,
            "cnr_number": self._clean_text(data.get("cnr") or data.get("cnrNumber")),
            "families": families,
        }
        view["source_view_hash"] = stable_hash(
            {
                "view_version": view["view_version"],
                "provider": view["provider"],
                "cnr_number": view["cnr_number"],
                "families": self._semantic_hash_families(families),
            }
        )
        return view

    def raw_payload_hash(self, raw_payload: dict[str, Any] | list[Any] | None) -> str | None:
        """Return a canonical raw hash after removing transport-only noise.

        This is intentionally not a byte-for-byte provider response hash.
        Import/refresh diffing cares about source meaning, not request ids,
        scrape timestamps, or presigned URL query parameters.
        """

        if raw_payload is None:
            return None
        return stable_hash(self._canonical_value(raw_payload))

    def _add_court_facts(
        self,
        families: dict[str, dict[str, dict[str, Any]]],
        data: dict[str, Any],
        tribunal: dict[str, Any],
        descriptions: dict[str, Any],
    ) -> None:
        enum_lookup = descriptions.get("enumLookup") if isinstance(descriptions.get("enumLookup"), dict) else {}
        case_status = self._clean_text(data.get("caseStatus") or data.get("status"))
        case_type = self._clean_text(data.get("caseType"))
        court_code = self._clean_text(data.get("cnrCourtCode") or data.get("courtCode"))
        court_name, court_name_ref, court_name_path = self._court_name_fact(data, tribunal, enum_lookup, court_code)
        case_number, case_number_ref, case_number_path = self._direct_or_tribunal_fact(
            data,
            tribunal,
            "caseNumber",
        )
        last_hearing_date, last_hearing_ref, last_hearing_path = self._direct_or_tribunal_fact(
            data,
            tribunal,
            "lastHearingDate",
            as_date=True,
        )
        next_date, next_date_ref, next_date_path = self._trusted_next_date_fact(data)
        facts = {
            "cnr_number": (
                self._clean_text(data.get("cnr") or data.get("cnrNumber")),
                "courtCaseData.cnr",
                "data.courtCaseData.cnr",
            ),
            "case_status": (case_status, "courtCaseData.caseStatus", "data.courtCaseData.caseStatus"),
            "case_status_label": (
                self._enum_label(enum_lookup, "caseStatus", case_status),
                f"descriptions.enumLookup.caseStatus.{case_status}",
                f"descriptions.enumLookup.caseStatus.{case_status}",
            ),
            "petitioners": (
                self._string_list(data.get("petitioners")),
                "courtCaseData.petitioners",
                "data.courtCaseData.petitioners",
            ),
            "respondents": (
                self._string_list(data.get("respondents")),
                "courtCaseData.respondents",
                "data.courtCaseData.respondents",
            ),
            "case_type": (case_type, "courtCaseData.caseType", "data.courtCaseData.caseType"),
            "case_type_label": (
                self._enum_label(enum_lookup, "caseType", case_type),
                f"descriptions.enumLookup.caseType.{case_type}",
                f"descriptions.enumLookup.caseType.{case_type}",
            ),
            "court_name": (court_name, court_name_ref, court_name_path),
            "court_code": (court_code, "courtCaseData.cnrCourtCode", "data.courtCaseData.cnrCourtCode"),
            "filing_number": (
                self._clean_text(data.get("filingNumber")),
                "courtCaseData.filingNumber",
                "data.courtCaseData.filingNumber",
            ),
            "registration_number": (
                self._clean_text(data.get("registrationNumber")),
                "courtCaseData.registrationNumber",
                "data.courtCaseData.registrationNumber",
            ),
            "registration_date": (
                self._safe_date_text(data.get("registrationDate")),
                "courtCaseData.registrationDate",
                "data.courtCaseData.registrationDate",
            ),
            "case_number": (case_number, case_number_ref, case_number_path),
            "filing_date": (
                self._safe_date_text(data.get("filingDate")),
                "courtCaseData.filingDate",
                "data.courtCaseData.filingDate",
            ),
            "first_hearing_date": (
                self._safe_date_text(data.get("firstHearingDate")),
                "courtCaseData.firstHearingDate",
                "data.courtCaseData.firstHearingDate",
            ),
            "last_hearing_date": (last_hearing_date, last_hearing_ref, last_hearing_path),
            "decision_date": (
                self._safe_date_text(data.get("decisionDate")),
                "courtCaseData.decisionDate",
                "data.courtCaseData.decisionDate",
            ),
            "next_date": (next_date, next_date_ref, next_date_path),
            "advocates": (
                self._string_list(data.get("petitionerAdvocates")),
                "courtCaseData.petitionerAdvocates",
                "data.courtCaseData.petitionerAdvocates",
            ),
            "judges": (self._string_list(data.get("judges")), "courtCaseData.judges", "data.courtCaseData.judges"),
        }
        for field_name, (value, source_ref, raw_path) in facts.items():
            if value in (None, "", []):
                continue
            self._store_record(
                families,
                family="court_facts",
                identity_key=f"fact:{field_name}",
                source_ref=source_ref,
                raw_paths=[raw_path],
                values={"field": field_name, "value": value},
                summary={"field": field_name},
            )

    def _add_orders(self, families: dict[str, dict[str, dict[str, Any]]], data: dict[str, Any]) -> None:
        for source_key in ("judgmentOrders", "judgmentOrderDetails", "finalOrders", "interimOrders", "orders"):
            for index, item in enumerate(self._records(data.get(source_key))):
                spec = SourceRecordSpec(
                    family="orders",
                    source_key=source_key,
                    source_ref=f"courtCaseData.{source_key}[{index}]",
                    raw_path=f"data.courtCaseData.{source_key}[{index}]",
                    item=item,
                    index=index,
                )
                self._store_source_record(families, spec)

    def _add_order_files(
        self,
        families: dict[str, dict[str, dict[str, Any]]],
        raw_payload: dict[str, Any] | list[Any] | None,
    ) -> None:
        files_block = self._payload_dict(raw_payload).get("files")
        if not isinstance(files_block, dict):
            return
        for source_key in ("files", "orderFiles"):
            for index, item in enumerate(self._records(files_block.get(source_key))):
                spec = SourceRecordSpec(
                    family="order_files",
                    source_key=f"files.{source_key}",
                    source_ref=f"files.{source_key}[{index}]",
                    raw_path=f"files.{source_key}[{index}]",
                    item=item,
                    index=index,
                )
                self._store_source_record(families, spec)

    def _add_registry_status(self, families: dict[str, dict[str, dict[str, Any]]], data: dict[str, Any]) -> None:
        registry_keys = (
            "ncltDefectFree",
            "scrutinyStatus",
            "registryStatus",
            "defectFree",
            "refilingStatus",
        )
        for source_key in registry_keys:
            value = data.get(source_key)
            canonical_value = self._canonical_value(value)
            if canonical_value in (None, "", [], {}):
                continue
            self._store_record(
                families,
                family="registry_status",
                identity_key=f"registry_status:{self._slug(source_key)}",
                source_ref=f"courtCaseData.{source_key}",
                raw_paths=[f"data.courtCaseData.{source_key}"],
                values={"status_type": source_key, "value": canonical_value},
                summary={"status_type": source_key},
            )

    def _add_connected_matters(self, families: dict[str, dict[str, dict[str, Any]]], data: dict[str, Any]) -> None:
        for source_key, relationship in (
            ("linkCases", "linked"),
            ("linkedCases", "linked"),
            ("connectedCases", "connected"),
            ("similarCases", "similar"),
        ):
            for index, item in enumerate(self._records(data.get(source_key))):
                enriched = {**item, "_relationship": relationship}
                spec = SourceRecordSpec(
                    family="connected_matters",
                    source_key=source_key,
                    source_ref=f"courtCaseData.{source_key}[{index}]",
                    raw_path=f"data.courtCaseData.{source_key}[{index}]",
                    item=enriched,
                    index=index,
                )
                self._store_source_record(families, spec)

    def _add_criminal_context(self, families: dict[str, dict[str, dict[str, Any]]], data: dict[str, Any]) -> None:
        values = {
            key: self._canonical_value(data.get(key))
            for key in (
                "firNumber",
                "firNo",
                "firYear",
                "policeStation",
                "underAct",
                "underSection",
                "offence",
            )
            if data.get(key) not in (None, "", [], {})
        }
        if not values:
            return
        source_hash = self._short_hash(values)
        fir_number = self._slug(values.get("firNumber") or values.get("firNo") or "")
        fir_year = self._slug(values.get("firYear") or "")
        police_station = self._short_hash(values.get("policeStation"))
        identity_key = (
            f"criminal:{fir_number}:{fir_year}:{police_station}"
            if fir_number or fir_year or police_station
            else f"criminal:{source_hash}"
        )
        self._store_record(
            families,
            family="criminal_context",
            identity_key=identity_key,
            source_ref="courtCaseData.criminal_context",
            raw_paths=[f"data.courtCaseData.{key}" for key in values],
            values=values,
            summary={key: values.get(key) for key in ("firNumber", "firNo", "firYear", "policeStation")},
        )

    def _add_unmapped_provider_blocks(
        self,
        families: dict[str, dict[str, dict[str, Any]]],
        data: dict[str, Any],
    ) -> None:
        """Track new complex provider blocks as QA candidates, not user signals.

        The corpus will never cover every Indian court shape before launch.
        This family gives future agents a breadcrumb when a court starts sending
        a new list/dict block. Scalars are intentionally ignored here because
        broad scalar diffing would recreate the trust gap Problem 2 removed.
        """

        for source_key, raw_value in sorted(data.items()):
            if source_key in KNOWN_COURT_CASE_DATA_KEYS or source_key in TRANSPORT_KEYS:
                continue
            if not isinstance(raw_value, (dict, list)):
                continue
            canonical_value = self._canonical_value(raw_value)
            if canonical_value in (None, "", [], {}):
                continue
            values = {
                "_source_key": source_key,
                "value": canonical_value,
            }
            self._store_record(
                families,
                family="unmapped_provider_blocks",
                identity_key=f"unmapped:{self._slug(source_key)}",
                source_ref=f"courtCaseData.{source_key}",
                raw_paths=[f"data.courtCaseData.{source_key}"],
                values=values,
                summary={"source_key": source_key},
            )

    def _court_name_fact(
        self,
        data: dict[str, Any],
        tribunal: dict[str, Any],
        enum_lookup: dict[str, Any],
        court_code: str | None,
    ) -> tuple[str | None, str, str]:
        direct = self._clean_text(data.get("courtName"))
        if direct:
            return direct, "courtCaseData.courtName", "data.courtCaseData.courtName"
        tribunal_value = self._clean_text(tribunal.get("courtName"))
        if tribunal_value:
            return tribunal_value, "tribunalCaseData.courtName", "data.tribunalCaseData.courtName"
        enum_value = self._enum_label(enum_lookup, "courtCode", court_code)
        if enum_value:
            ref = f"descriptions.enumLookup.courtCode.{court_code}"
            return enum_value, ref, ref
        return None, "courtCaseData.courtName", "data.courtCaseData.courtName"

    def _direct_or_tribunal_fact(
        self,
        data: dict[str, Any],
        tribunal: dict[str, Any],
        key: str,
        *,
        as_date: bool = False,
    ) -> tuple[str | None, str, str]:
        direct = self._safe_date_text(data.get(key)) if as_date else self._clean_text(data.get(key))
        if direct:
            return direct, f"courtCaseData.{key}", f"data.courtCaseData.{key}"
        tribunal_value = self._safe_date_text(tribunal.get(key)) if as_date else self._clean_text(tribunal.get(key))
        if tribunal_value:
            return tribunal_value, f"tribunalCaseData.{key}", f"data.tribunalCaseData.{key}"
        return None, f"courtCaseData.{key}", f"data.courtCaseData.{key}"

    def _trusted_next_date_fact(self, data: dict[str, Any]) -> tuple[str | None, str, str]:
        # Keep this gate aligned with `date_policy.py`: raw nextHearingDate is
        # diff evidence only after it would be trusted enough to enter
        # `court_record_facts`. Otherwise a stale provider listing would become
        # a lawyer-visible "next date changed" signal even though the UI hides it.
        source_key, value = self._first_present_with_key(
            data,
            ("nextDate", "next_date", "dateNextList", "nextHearingDate"),
        )
        safe_date = self._safe_date_text(value)
        if not source_key or not safe_date:
            return None, "courtCaseData.nextHearingDate", "data.courtCaseData.nextHearingDate"
        parsed = self._parse_iso_date(safe_date)
        if parsed is None:
            return None, f"courtCaseData.{source_key}", f"data.courtCaseData.{source_key}"
        normalized_status = self._normalized_status(data.get("caseStatus") or data.get("status"))
        if not normalized_status or is_disposed_court_status(normalized_status):
            return None, f"courtCaseData.{source_key}", f"data.courtCaseData.{source_key}"
        if normalized_status not in {"PENDING", "PART_HEARD", "PART HEARD", "RESERVED"}:
            return None, f"courtCaseData.{source_key}", f"data.courtCaseData.{source_key}"
        if parsed < datetime.now(timezone.utc).date():
            return None, f"courtCaseData.{source_key}", f"data.courtCaseData.{source_key}"
        terminal_date = self._terminal_date(data)
        if terminal_date and parsed <= terminal_date:
            return None, f"courtCaseData.{source_key}", f"data.courtCaseData.{source_key}"
        latest_completed = self._latest_completed_hearing_date(data)
        if latest_completed and parsed <= latest_completed:
            return None, f"courtCaseData.{source_key}", f"data.courtCaseData.{source_key}"
        return safe_date, f"courtCaseData.{source_key}", f"data.courtCaseData.{source_key}"

    def _terminal_date(self, data: dict[str, Any]) -> date | None:
        if not is_disposed_court_status(self._normalized_status(data.get("caseStatus") or data.get("status"))):
            return None
        for key in ("decisionDate", "decision_date", "disposalDate"):
            parsed = self._parse_iso_date(self._safe_date_text(data.get(key)))
            if parsed:
                return parsed
        return self._latest_order_date(data)

    def _latest_completed_hearing_date(self, data: dict[str, Any]) -> date | None:
        candidates: list[date] = []
        for key in ("lastHearingDate", "last_hearing_date"):
            parsed = self._parse_iso_date(self._safe_date_text(data.get(key)))
            if parsed and parsed <= datetime.now(timezone.utc).date():
                candidates.append(parsed)
        for source_key in ("historyOfCaseHearings", "caseHistory", "hearingHistory"):
            for item in self._records(data.get(source_key)):
                parsed = self._parse_iso_date(self._safe_date_text(item.get("businessOnDate") or item.get("date")))
                if parsed:
                    candidates.append(parsed)
        return max(candidates) if candidates else None

    def _latest_order_date(self, data: dict[str, Any]) -> date | None:
        candidates: list[date] = []
        for source_key in ("judgmentOrders", "judgmentOrderDetails", "finalOrders", "interimOrders", "orders"):
            for item in self._records(data.get(source_key)):
                parsed = self._parse_iso_date(self._safe_date_text(item.get("orderDate") or item.get("date")))
                if parsed:
                    candidates.append(parsed)
        return max(candidates) if candidates else None

    def _first_present_with_key(self, data: dict[str, Any], keys: tuple[str, ...]) -> tuple[str | None, Any]:
        for key in keys:
            value = data.get(key)
            if value not in (None, "", [], {}):
                return key, value
        return None, None

    def _normalized_status(self, value: Any) -> str:
        return " ".join(str(value or "").strip().upper().replace("-", "_").split())

    def _parse_iso_date(self, value: str | None) -> date | None:
        text = str(value or "").strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return None
        try:
            return datetime.fromisoformat(text).date()
        except ValueError:
            return None

    def _add_record_family(
        self,
        families: dict[str, dict[str, dict[str, Any]]],
        *,
        family: str,
        data: dict[str, Any],
        keys: tuple[str, ...],
        raw_prefix: str,
    ) -> None:
        for source_key in keys:
            for index, item in enumerate(self._records(data.get(source_key))):
                spec = SourceRecordSpec(
                    family=family,
                    source_key=source_key,
                    source_ref=f"{raw_prefix.removeprefix('data.')}.{source_key}[{index}]",
                    raw_path=f"{raw_prefix}.{source_key}[{index}]",
                    item=item,
                    index=index,
                )
                self._store_source_record(families, spec)

    def _store_source_record(
        self,
        families: dict[str, dict[str, dict[str, Any]]],
        spec: SourceRecordSpec,
    ) -> None:
        values = self._canonical_value(spec.item)
        if not isinstance(values, dict) or not values:
            return
        identity_key = self._identity_key(spec.family, values)
        summary = self._summary_values(spec.family, values)
        self._store_record(
            families,
            family=spec.family,
            identity_key=identity_key,
            source_ref=spec.source_ref,
            raw_paths=[spec.raw_path],
            values=values,
            summary=summary,
        )

    def _store_record(
        self,
        families: dict[str, dict[str, dict[str, Any]]],
        *,
        family: str,
        identity_key: str,
        source_ref: str,
        raw_paths: list[str],
        values: dict[str, Any],
        summary: dict[str, Any],
    ) -> None:
        content_hash = stable_hash(values)
        record = {
            "family": family,
            "identity_key": identity_key,
            "source_ref": source_ref,
            "source_refs": [source_ref],
            "raw_paths": raw_paths,
            "values": values,
            "summary": self._canonical_value(summary),
            "content_hash": content_hash,
        }
        family_records = families.setdefault(family, {})
        collision_key = f"{identity_key}:{content_hash[:12]}"
        existing_collision = family_records.get(collision_key)
        if existing_collision:
            existing_collision["source_refs"] = sorted(
                set(existing_collision.get("source_refs") or []) | {source_ref}
            )
            existing_collision["raw_paths"] = sorted(set(existing_collision.get("raw_paths") or []) | set(raw_paths))
            return
        existing = family_records.get(identity_key)
        if existing:
            if existing.get("content_hash") == content_hash:
                existing["source_refs"] = sorted(set(existing.get("source_refs") or []) | {source_ref})
                existing["raw_paths"] = sorted(set(existing.get("raw_paths") or []) | set(raw_paths))
                return
            # Same identity with different content can happen in messy court
            # arrays, especially duplicated IA/order rows. Preserve both rows
            # with a deterministic suffix instead of silently discarding the
            # later record or depending on array position.
            existing_key = f"{identity_key}:{str(existing.get('content_hash') or '')[:12]}"
            existing["identity_key"] = existing_key
            family_records[existing_key] = existing
            family_records.pop(identity_key, None)
            record["identity_key"] = collision_key
            family_records[collision_key] = record
            return
        family_records[identity_key] = record

    def _identity_key(self, family: str, values: dict[str, Any]) -> str:
        source_hash = self._short_hash(values)
        if family == "hearing_history":
            business_date = self._safe_date_text(values.get("businessOnDate") or values.get("date"))
            purpose = self._slug(values.get("purposeOfListing") or values.get("purpose"))
            judge = self._slug(values.get("judge"))
            business_text = self._short_hash(values.get("business") or values.get("business_text"))
            if business_date or purpose or judge or business_text:
                return f"hearing:{business_date}:{purpose}:{judge}:{business_text}"
            return f"hearing:{source_hash}"
        if family == "business_on_date":
            business_date = self._safe_date_text(values.get("businessDate") or values.get("businessOnDate"))
            business_text = self._short_hash(values.get("business") or values.get("businessText") or values)
            next_date = self._safe_date_text(values.get("nextDate") or values.get("hearingDate"))
            if business_date or business_text or next_date:
                return f"business:{business_date}:{business_text}:{next_date}"
            return f"business:{source_hash}"
        if family == "orders":
            filename = self._base_pdf_filename(values.get("orderUrl") or values.get("pdfUrl") or values.get("url"))
            if filename:
                return f"order:{filename}"
            order_date = self._safe_date_text(values.get("orderDate") or values.get("date"))
            descriptor = self._short_hash(values.get("orderType") or values.get("description") or values)
            return f"order:{order_date}:{descriptor}"
        if family == "order_files":
            filename = self._base_pdf_filename(values.get("pdfFile") or values.get("pdfUrl") or values.get("url"))
            if filename:
                return f"order_file:{filename}"
            return f"order_file:{self._short_hash(values.get('markdownContent') or values)}"
        if family == "applications":
            reg_no = self._slug(values.get("regNo") or values.get("registrationNumber") or values.get("iaNumber"))
            if reg_no:
                return f"application:{reg_no}"
            return (
                "application:"
                f"{self._short_hash(values.get('particular') or values.get('remark') or values)}:"
                f"{self._slug(values.get('filedBy'))}:"
                f"{self._safe_date_text(values.get('filingDate'))}"
            )
        if family == "process_events":
            process_id = self._slug(values.get("processId") or values.get("id") or values.get("number"))
            if process_id:
                return f"process:{process_id}"
            return (
                "process:"
                f"{self._safe_date_text(values.get('processDate') or values.get('date'))}:"
                f"{self._short_hash(values.get('processTitle') or values.get('title') or values.get('type'))}:"
                f"{self._short_hash(values.get('recipient') or values.get('partyName') or values.get('party'))}"
            )
        if family == "notices":
            notice_id = self._slug(values.get("noticeId") or values.get("noticeNumber") or values.get("number"))
            if notice_id:
                return f"notice:{notice_id}"
            return (
                "notice:"
                f"{self._short_hash(values.get('text') or values.get('title') or values)}:"
                f"{self._short_hash(values.get('party') or values.get('partyName'))}:"
                f"{self._safe_date_text(values.get('date') or values.get('noticeDate'))}"
            )
        if family == "filed_documents":
            name = self._slug(values.get("documentId") or values.get("documentName") or values.get("name"))
            filing_date = self._safe_date_text(values.get("filingDate") or values.get("date"))
            if name or filing_date:
                return f"filed_document:{name}:{filing_date}"
            return f"filed_document:{source_hash}"
        if family == "registry_defects":
            defect_id = self._slug(values.get("defectId") or values.get("id") or values.get("number"))
            if defect_id:
                return f"registry_defect:{defect_id}"
            return f"registry_defect:{self._short_hash(values.get('text') or values.get('description') or values)}"
        if family == "connected_matters":
            relationship = self._slug(values.get("_relationship") or values.get("relationship"))
            identifier = self._slug(
                values.get("cnr")
                or values.get("caseNo")
                or values.get("caseNumber")
                or values.get("filingNo")
            )
            if identifier:
                return f"connected:{relationship}:{identifier}"
            return f"connected:{relationship}:{source_hash}"
        if family == "lower_court_context":
            return (
                "lower_court:"
                f"{self._short_hash(values.get('courtName') or values.get('court') or values.get('lowerCourt'))}:"
                f"{self._slug(values.get('caseNumber') or values.get('caseNo'))}:"
                f"{self._safe_date_text(values.get('decisionDate') or values.get('date'))}"
            )
        if family == "cause_list_entries":
            return (
                "cause_list:"
                f"{self._safe_date_text(values.get('listingDate') or values.get('date'))}:"
                f"{self._slug(values.get('courtNo') or values.get('courtNumber'))}:"
                f"{self._slug(values.get('listingNo') or values.get('serialNo'))}:"
                f"{self._short_hash(values.get('judge') or values.get('bench'))}"
            )
        if family == "caveats":
            caveat_id = self._slug(values.get("caveatId") or values.get("caveatNumber") or values.get("number"))
            if caveat_id:
                return f"caveat:{caveat_id}"
            return f"caveat:{source_hash}"
        if family == "unmapped_provider_blocks":
            source_key = self._slug(values.get("_source_key"))
            return f"unmapped:{source_key}" if source_key else f"unmapped:{source_hash}"
        return f"{family}:{source_hash}"

    def _summary_values(self, family: str, values: dict[str, Any]) -> dict[str, Any]:
        wanted = {
            "hearing_history": ("businessOnDate", "hearingDate", "purposeOfListing", "judge"),
            "business_on_date": ("businessDate", "businessOnDate", "hearingDate", "business", "businessText"),
            "orders": ("orderDate", "orderType", "description", "orderUrl"),
            "order_files": ("pdfFile", "markdownFile"),
            "applications": ("regNo", "filingDate", "filedBy", "status", "remark", "particular"),
            "process_events": ("processId", "processDate", "processTitle", "status", "recipient"),
            "notices": ("noticeId", "noticeDate", "title", "status", "party"),
            "filed_documents": ("documentId", "documentName", "filingDate", "status"),
            "registry_defects": ("defectId", "date", "description", "status"),
            "connected_matters": ("_relationship", "cnr", "caseNo", "caseNumber", "filingNo"),
            "lower_court_context": ("courtName", "caseNumber", "decisionDate"),
            "cause_list_entries": ("listingDate", "courtNo", "listingNo", "judge"),
            "caveats": ("caveatId", "caveatNumber", "date", "party"),
            "criminal_context": ("firNumber", "firNo", "firYear", "policeStation"),
            "unmapped_provider_blocks": ("_source_key",),
        }.get(family, ())
        return {key: values.get(key) for key in wanted if values.get(key) not in (None, "", [], {})}

    def _semantic_hash_families(self, families: dict[str, dict[str, dict[str, Any]]]) -> dict[str, dict[str, str]]:
        """Hash only semantic record identity/content, not trace metadata.

        `source_ref` and `raw_paths` are valuable for debugging, but they often
        include array indexes. If those feed the source-view hash, simple array
        reordering forces a false "changed source view" even when every record
        has the same stable identity and content.
        """

        return {
            family: {
                identity_key: str(record.get("content_hash") or stable_hash(record.get("values") or {}))
                for identity_key, record in sorted(records.items())
            }
            for family, records in sorted(families.items())
        }

    def _case_data(self, raw_payload: dict[str, Any] | list[Any] | None) -> dict[str, Any]:
        payload = self._payload_dict(raw_payload)
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        court_case_data = data.get("courtCaseData") if isinstance(data.get("courtCaseData"), dict) else {}
        return court_case_data

    def _tribunal_data(self, raw_payload: dict[str, Any] | list[Any] | None) -> dict[str, Any]:
        payload = self._payload_dict(raw_payload)
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        tribunal_data = data.get("tribunalCaseData") if isinstance(data.get("tribunalCaseData"), dict) else {}
        return tribunal_data

    def _descriptions(self, raw_payload: dict[str, Any] | list[Any] | None) -> dict[str, Any]:
        payload = self._payload_dict(raw_payload)
        descriptions = payload.get("descriptions")
        if isinstance(descriptions, dict):
            return descriptions
        data = payload.get("data")
        if isinstance(data, dict) and isinstance(data.get("descriptions"), dict):
            return data["descriptions"]
        return {}

    def _payload_dict(self, raw_payload: dict[str, Any] | list[Any] | None) -> dict[str, Any]:
        return raw_payload if isinstance(raw_payload, dict) else {}

    def _records(self, value: Any) -> list[dict[str, Any]]:
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            return [value]
        return []

    def _canonical_value(self, value: Any) -> Any:
        if isinstance(value, dict):
            result: dict[str, Any] = {}
            for key, item in sorted(value.items()):
                if key in TRANSPORT_KEYS:
                    continue
                canonical_item = self._canonical_value(item)
                if canonical_item in (None, "", [], {}):
                    continue
                result[str(key)] = canonical_item
            return result
        if isinstance(value, list):
            result = [self._canonical_value(item) for item in value]
            return [item for item in result if item not in (None, "", [], {})]
        if isinstance(value, str):
            text = self._clean_text(value)
            if not text:
                return None
            if self._looks_like_url(text):
                return self._stable_url(text)
            return text
        return value

    def _enum_label(self, enum_lookup: dict[str, Any], family: str, code: str | None) -> str | None:
        if not code:
            return None
        labels = enum_lookup.get(family)
        if not isinstance(labels, dict):
            return None
        return self._clean_text(labels.get(code))

    def _string_list(self, value: Any) -> list[str]:
        if isinstance(value, list):
            return [item for item in (self._clean_text(item) for item in value) if item]
        text = self._clean_text(value)
        return [text] if text else []

    def _safe_date_text(self, value: Any) -> str | None:
        text = self._clean_text(value)
        if not text:
            return None
        match = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
        if match:
            return match.group(0)
        match = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", text)
        if match:
            day, month, year = match.groups()
            return f"{year}-{int(month):02d}-{int(day):02d}"
        return text

    def _base_pdf_filename(self, value: Any) -> str:
        text = self._clean_text(value)
        if not text:
            return ""
        parsed = urlparse(text)
        path = parsed.path if parsed.scheme else text
        filename = os.path.basename(path)
        if filename:
            return filename.lower()
        return self._slug(text)

    def _stable_url(self, value: str) -> str:
        parsed = urlparse(value)
        if not parsed.scheme:
            return value
        filename = os.path.basename(parsed.path)
        return filename.lower() if filename else parsed.path.lower()

    def _looks_like_url(self, value: Any) -> bool:
        return isinstance(value, str) and value.startswith(("http://", "https://", "s3://"))

    def _clean_text(self, value: Any) -> str | None:
        if value is None:
            return None
        text = " ".join(str(value).strip().split())
        return text or None

    def _slug(self, value: Any) -> str:
        text = self._clean_text(value) or ""
        return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")

    def _short_hash(self, value: Any) -> str:
        return stable_hash(self._canonical_value(value))[:12]
