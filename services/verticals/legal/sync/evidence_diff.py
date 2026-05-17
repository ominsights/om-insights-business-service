"""Diff source-preserving provider evidence families into review prompts.

This module compares normalized snapshots only. It never reads raw payloads and
never creates legal obligations. The output is a small set of source-cited
change signals so lawyers can notice newly surfaced IA/process/registry/cause
list facts without the product pretending to know the legal consequence.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from models.verticals.legal import (
    LegalChangeSignalDraft,
    LegalProviderSource,
    LegalProviderTrustState,
)


@dataclass(frozen=True)
class EvidenceFamilySpec:
    key: str
    change_kind: str
    title: str
    noun: str
    severity: str
    identity_fields: tuple[str, ...]
    summary_fields: tuple[str, ...]


EVIDENCE_FAMILY_SPECS: tuple[EvidenceFamilySpec, ...] = (
    EvidenceFamilySpec(
        key="applications",
        change_kind="new_application_records",
        title="New IA/application records found",
        noun="application/IA record",
        severity="high",
        identity_fields=("ia_number", "particular", "filing_date", "filed_by"),
        summary_fields=("ia_number", "particular", "classification", "status", "filed_by", "filing_date"),
    ),
    EvidenceFamilySpec(
        key="process_events",
        change_kind="process_service_update",
        title="New process/service records found",
        noun="process/service record",
        severity="high",
        identity_fields=("process_id", "process_date", "title", "recipient"),
        summary_fields=("process_id", "process_date", "title", "status", "recipient", "service_outcome"),
    ),
    EvidenceFamilySpec(
        key="registry_defects",
        change_kind="registry_defect_update",
        title="Registry or office-report update found",
        noun="registry/office-report record",
        severity="high",
        identity_fields=("source_ref", "source_text", "record"),
        summary_fields=("source_text", "record"),
    ),
    EvidenceFamilySpec(
        key="cause_list_entries",
        change_kind="cause_list_update",
        title="Cause-list listing found",
        noun="cause-list record",
        severity="high",
        identity_fields=("listing_date", "listing_no", "court_no", "case_number", "judge"),
        summary_fields=("listing_date", "listing_no", "court_no", "judge", "status"),
    ),
    EvidenceFamilySpec(
        key="notices",
        change_kind="notice_update",
        title="New notice records found",
        noun="notice record",
        severity="medium",
        identity_fields=("source_ref", "source_text", "record"),
        summary_fields=("source_text", "record"),
    ),
    EvidenceFamilySpec(
        key="filed_documents",
        change_kind="filed_document_update",
        title="New filed document records found",
        noun="filed document record",
        severity="medium",
        identity_fields=("source_ref", "source_text", "record"),
        summary_fields=("source_text", "record"),
    ),
    EvidenceFamilySpec(
        key="connected_matters",
        change_kind="connected_matter_update",
        title="Connected matter record found",
        noun="connected matter record",
        severity="medium",
        identity_fields=("relationship", "case_number", "record"),
        summary_fields=("relationship", "case_number", "record"),
    ),
    EvidenceFamilySpec(
        key="lower_court_context",
        change_kind="lower_court_context_update",
        title="Lower-court context found",
        noun="lower-court record",
        severity="medium",
        identity_fields=("court_name", "case_number", "decision_date", "outcome"),
        summary_fields=("court_name", "case_number", "decision_date", "outcome"),
    ),
    EvidenceFamilySpec(
        key="caveats",
        change_kind="caveat_update",
        title="Caveat record found",
        noun="caveat record",
        severity="medium",
        identity_fields=("source_ref", "source_text", "record"),
        summary_fields=("source_text", "record"),
    ),
    EvidenceFamilySpec(
        key="criminal_context",
        change_kind="criminal_context_update",
        title="FIR/criminal context found",
        noun="criminal context record",
        severity="medium",
        identity_fields=("source_ref", "record"),
        summary_fields=("record",),
    ),
)


def evidence_change_signal_drafts(
    *,
    previous_payload: dict[str, Any] | None,
    fresh_payload: dict[str, Any],
    detected_at: datetime,
) -> list[LegalChangeSignalDraft]:
    """Build change signals for evidence-family records newly seen in refresh."""

    if not previous_payload:
        return []

    signals: list[LegalChangeSignalDraft] = []
    for spec in EVIDENCE_FAMILY_SPECS:
        previous_items = _family_items(previous_payload.get(spec.key))
        fresh_items = _family_items(fresh_payload.get(spec.key))
        if not fresh_items:
            continue
        previous_keys = {_item_identity(spec, item) for item in previous_items}
        new_items = [item for item in fresh_items if _item_identity(spec, item) not in previous_keys]
        if not new_items:
            continue
        summaries = [_item_summary(spec, item) for item in new_items[:5]]
        source_refs = _source_refs(new_items)
        signals.append(
            LegalChangeSignalDraft(
                provider=LegalProviderSource.ecourts_india,
                change_kind=spec.change_kind,
                title=spec.title,
                description=(
                    f"{len(new_items)} new {spec.noun}(s) appeared in refreshed court data. "
                    "Review the cited source before relying on it."
                ),
                detected_at=detected_at,
                source_type="provider_evidence",
                source_ref=source_refs[0] if source_refs else f"refresh:evidence:{spec.key}",
                source_refs=source_refs,
                previous_value=len(previous_items),
                new_value={
                    "new_count": len(new_items),
                    "total_count": len(fresh_items),
                    "records": summaries,
                },
                trust_state=LegalProviderTrustState.provider_verified,
                severity=spec.severity,
                resolution_key=(
                    f"{spec.change_kind}:"
                    f"{_identity_digest([_item_identity(spec, item) for item in new_items])}"
                ),
            )
        )
    return signals


def _family_items(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict) and value:
        if isinstance(value.get("items"), list):
            return [item for item in value["items"] if isinstance(item, dict)]
        if value.get("source_ref") or value.get("record"):
            return [value]
    return []


def _item_identity(spec: EvidenceFamilySpec, item: dict[str, Any]) -> str:
    parts: list[Any] = []
    for field in spec.identity_fields:
        value = item.get(field)
        if value not in (None, "", [], {}):
            parts.append({field: value})
    if parts:
        return _stable_value(parts)
    if item.get("source_ref"):
        return f"source_ref:{item['source_ref']}"
    return _stable_value(item)


def _item_summary(spec: EvidenceFamilySpec, item: dict[str, Any]) -> dict[str, Any]:
    summary = {
        field: item.get(field)
        for field in spec.summary_fields
        if item.get(field) not in (None, "", [], {})
    }
    if item.get("source_ref"):
        summary["source_ref"] = item.get("source_ref")
    return summary


def _source_refs(items: list[dict[str, Any]]) -> list[str]:
    seen: set[str] = set()
    refs: list[str] = []
    for item in items:
        for value in [*(item.get("source_refs") or []), item.get("source_ref")]:
            text = str(value or "").strip()
            if not text or text in seen:
                continue
            seen.add(text)
            refs.append(text)
    return refs[:20]


def _identity_digest(values: list[str]) -> str:
    joined = "\n".join(sorted(values))
    return hashlib.sha1(joined.encode("utf-8")).hexdigest()[:16]


def _stable_value(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str, ensure_ascii=True)
