"""Raw-source diffing for Legal court refresh.

The old sync path compared fresh normalized data against the stored matter row,
which made change detection lossy and sensitive to normalizer policy changes.
This module compares canonical source views built from raw Case Detail payloads
and then classifies only lawyer-relevant deltas into change signals.

Future-agent rule:
add new lawyer-visible signals only after the corresponding `source_view.py`
family has a stable identity key. Unknown or unstable families should stay
`qa_pattern_candidate`; the refresh summary and Angular UI must never expose raw
diff noise as if it were court activity.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from models.verticals.legal import LegalChangeSignalDraft, LegalProviderSource, LegalProviderTrustState
from models.verticals.legal.fingerprints import stable_hash

ChangeType = Literal["added", "changed", "removed", "enriched"]
Materiality = Literal["noise", "quiet", "matter_update", "review_signal", "qa_pattern_candidate"]

_COURT_FACT_SIGNAL_KINDS = {
    "case_status": "status_changed",
    "decision_date": "status_changed",
    "next_date": "next_date_changed",
    "last_hearing_date": "last_hearing_changed",
    "judges": "bench_changed",
}

_QUIET_FACT_FIELDS = {
    "cnr_number",
    "case_status_label",
    "petitioners",
    "respondents",
    "case_type",
    "case_type_label",
    "court_name",
    "court_code",
    "filing_number",
    "registration_number",
    "registration_date",
    "case_number",
    "filing_date",
    "first_hearing_date",
    "advocates",
}

_FAMILY_SIGNAL_KINDS = {
    "hearing_history": "new_timeline_events",
    "business_on_date": "new_timeline_events",
    "orders": "new_order_records",
    "order_files": "new_order_pdf_available",
    "applications": "new_application_records",
    "process_events": "process_service_update",
    "notices": "notice_update",
    "filed_documents": "filed_document_update",
    "registry_status": "registry_defect_update",
    "registry_defects": "registry_defect_update",
    "connected_matters": "connected_matter_update",
    "lower_court_context": "lower_court_context_update",
    "cause_list_entries": "cause_list_update",
    "caveats": "caveat_update",
    "criminal_context": "criminal_context_update",
}

_REVIEW_FAMILIES = set(_FAMILY_SIGNAL_KINDS)


@dataclass(frozen=True)
class LegalCourtSourceDelta:
    """A classified source-level delta between two canonical court views."""

    family: str
    change_type: ChangeType
    identity_key: str
    source_ref: str | None = None
    source_refs: list[str] = field(default_factory=list)
    changed_fields: list[str] = field(default_factory=list)
    previous_value: Any = None
    new_value: Any = None
    materiality: Materiality = "noise"
    signal_kind: str | None = None
    reason_codes: list[str] = field(default_factory=list)
    content_hash: str | None = None

    def to_summary(self) -> dict[str, Any]:
        return {
            "family": self.family,
            "change_type": self.change_type,
            "identity_key": self.identity_key,
            "changed_fields": self.changed_fields,
            "materiality": self.materiality,
            "signal_kind": self.signal_kind,
            "reason_codes": self.reason_codes,
            "content_hash": self.content_hash,
        }


def diff_source_views(
    previous_view: dict[str, Any] | None,
    fresh_view: dict[str, Any] | None,
) -> list[LegalCourtSourceDelta]:
    """Compare canonical source views and return classified deltas."""

    previous_families = _families(previous_view)
    fresh_families = _families(fresh_view)
    deltas: list[LegalCourtSourceDelta] = []
    for family in sorted(set(previous_families) | set(fresh_families)):
        previous_records = previous_families.get(family, {})
        fresh_records = fresh_families.get(family, {})
        for identity_key in sorted(set(previous_records) | set(fresh_records)):
            previous_record = previous_records.get(identity_key)
            fresh_record = fresh_records.get(identity_key)
            if previous_record is None and fresh_record is not None:
                deltas.append(_added_delta(family, identity_key, fresh_record))
                continue
            if previous_record is not None and fresh_record is None:
                deltas.append(_removed_delta(family, identity_key, previous_record))
                continue
            if not previous_record or not fresh_record:
                continue
            if previous_record.get("content_hash") == fresh_record.get("content_hash"):
                continue
            deltas.append(_changed_delta(family, identity_key, previous_record, fresh_record))
    return deltas


def source_diff_summary(
    deltas: list[LegalCourtSourceDelta],
    *,
    baseline_reset: bool = False,
    diff_base_snapshot_id: str | None = None,
    fresh_snapshot_id: str | None = None,
) -> dict[str, Any]:
    """Compact durable diff metadata; full diff detail lives in change signals."""

    material = [delta for delta in deltas if delta.materiality in {"matter_update", "review_signal"}]
    review = [delta for delta in deltas if delta.materiality == "review_signal"]
    quiet = [delta for delta in deltas if delta.materiality == "quiet"]
    noise = [delta for delta in deltas if delta.materiality == "noise"]
    qa = [delta for delta in deltas if delta.materiality == "qa_pattern_candidate"]
    return {
        "baseline_reset": baseline_reset,
        "diff_base_snapshot_id": diff_base_snapshot_id,
        "fresh_snapshot_id": fresh_snapshot_id,
        "source_diff_count": len(deltas),
        "material_source_diff_count": len(material),
        "review_signal_count": len(review),
        "quiet_source_diff_count": len(quiet),
        "noise_filtered_count": len(noise),
        "qa_pattern_candidate_count": len(qa),
        "signal_kinds": sorted({delta.signal_kind for delta in review if delta.signal_kind}),
        "families": sorted({delta.family for delta in deltas}),
    }


def change_signal_drafts_from_source_deltas(
    deltas: list[LegalCourtSourceDelta],
    *,
    detected_at: datetime,
    snapshot_id: str,
) -> list[LegalChangeSignalDraft]:
    """Create lawyer-review prompts from classified source deltas."""

    drafts: list[LegalChangeSignalDraft] = []
    for delta in deltas:
        if delta.materiality != "review_signal" or not delta.signal_kind:
            continue
        title, description = _signal_copy(delta)
        content_hash = delta.content_hash or stable_hash(
            {
                "family": delta.family,
                "identity_key": delta.identity_key,
                "changed_fields": delta.changed_fields,
                "new_value": delta.new_value,
            }
        )
        drafts.append(
            LegalChangeSignalDraft(
                provider=LegalProviderSource.ecourts_india,
                change_kind=delta.signal_kind,
                title=title,
                description=description,
                detected_at=detected_at,
                source_type="provider",
                source_ref=delta.source_ref or f"refresh:{snapshot_id}:{delta.identity_key}",
                source_refs=delta.source_refs,
                previous_value=delta.previous_value,
                new_value=delta.new_value,
                trust_state=LegalProviderTrustState.provider_verified,
                reason_codes=delta.reason_codes,
                resolution_key=f"{delta.signal_kind}:{delta.identity_key}:{content_hash}",
            )
        )
    return drafts


def _families(view: dict[str, Any] | None) -> dict[str, dict[str, dict[str, Any]]]:
    families = (view or {}).get("families")
    return families if isinstance(families, dict) else {}


def _added_delta(family: str, identity_key: str, record: dict[str, Any]) -> LegalCourtSourceDelta:
    materiality, signal_kind, reasons = _classify_added(family, record)
    return LegalCourtSourceDelta(
        family=family,
        change_type="added",
        identity_key=identity_key,
        source_ref=record.get("source_ref"),
        source_refs=_source_refs(record),
        changed_fields=sorted((record.get("values") or {}).keys()),
        previous_value=None,
        new_value=record.get("summary") or record.get("values"),
        materiality=materiality,
        signal_kind=signal_kind,
        reason_codes=reasons,
        content_hash=record.get("content_hash"),
    )


def _changed_delta(
    family: str,
    identity_key: str,
    previous_record: dict[str, Any],
    fresh_record: dict[str, Any],
) -> LegalCourtSourceDelta:
    previous_values = previous_record.get("values") if isinstance(previous_record.get("values"), dict) else {}
    fresh_values = fresh_record.get("values") if isinstance(fresh_record.get("values"), dict) else {}
    changed_fields = [
        key
        for key in sorted(set(previous_values) | set(fresh_values))
        if previous_values.get(key) != fresh_values.get(key)
    ]
    materiality, signal_kind, reasons = _classify_changed(
        family,
        identity_key,
        changed_fields,
        previous_values,
        fresh_values,
    )
    return LegalCourtSourceDelta(
        family=family,
        change_type="changed",
        identity_key=identity_key,
        source_ref=fresh_record.get("source_ref"),
        source_refs=_source_refs(fresh_record),
        changed_fields=changed_fields,
        previous_value=_compact_changed_values(previous_values, changed_fields),
        new_value=_compact_changed_values(fresh_values, changed_fields),
        materiality=materiality,
        signal_kind=signal_kind,
        reason_codes=reasons,
        content_hash=fresh_record.get("content_hash"),
    )


def _removed_delta(family: str, identity_key: str, record: dict[str, Any]) -> LegalCourtSourceDelta:
    materiality, signal_kind, reasons = _classify_removed(family, identity_key, record)
    return LegalCourtSourceDelta(
        family=family,
        change_type="removed",
        identity_key=identity_key,
        source_ref=record.get("source_ref"),
        source_refs=_source_refs(record),
        changed_fields=sorted((record.get("values") or {}).keys()),
        previous_value=record.get("summary") or record.get("values"),
        new_value=None,
        materiality=materiality,
        signal_kind=signal_kind,
        reason_codes=reasons,
        content_hash=record.get("content_hash"),
    )


def _classify_added(family: str, record: dict[str, Any]) -> tuple[Materiality, str | None, list[str]]:
    if family == "court_facts":
        field_name = _court_fact_field(record)
        signal_kind = _COURT_FACT_SIGNAL_KINDS.get(field_name or "")
        if signal_kind:
            return "review_signal", signal_kind, [f"court_fact_added:{field_name}"]
        if field_name in _QUIET_FACT_FIELDS:
            return "quiet", None, [f"quiet_court_fact_added:{field_name}"]
        return "qa_pattern_candidate", None, ["unknown_court_fact_added"]
    signal_kind = _FAMILY_SIGNAL_KINDS.get(family)
    if signal_kind:
        return "review_signal", signal_kind, [f"{family}_record_added"]
    return "qa_pattern_candidate", None, ["unknown_source_family_added"]


def _classify_changed(
    family: str,
    identity_key: str,
    changed_fields: list[str],
    previous_values: dict[str, Any],
    fresh_values: dict[str, Any],
) -> tuple[Materiality, str | None, list[str]]:
    if family == "court_facts":
        field_name = str(identity_key.removeprefix("fact:"))
        if field_name == "next_date" and fresh_values.get("value") in (None, ""):
            return "review_signal", "next_date_cleared", ["trusted_next_date_cleared"]
        signal_kind = _COURT_FACT_SIGNAL_KINDS.get(field_name)
        if signal_kind:
            return "review_signal", signal_kind, [f"trusted_court_fact_changed:{field_name}"]
        if field_name in _QUIET_FACT_FIELDS:
            return "quiet", None, [f"quiet_court_fact_changed:{field_name}"]
        return "qa_pattern_candidate", None, ["unknown_court_fact_changed"]
    if family == "orders":
        return "review_signal", "order_content_changed", ["order_content_changed"]
    if family == "order_files":
        return "review_signal", "new_order_pdf_available", ["order_file_changed"]
    if family == "applications" and {"status", "remark"} & set(changed_fields):
        return "review_signal", "new_application_records", ["application_status_or_remark_changed"]
    if family in _REVIEW_FAMILIES:
        return "review_signal", _FAMILY_SIGNAL_KINDS[family], [f"{family}_record_changed"]
    return "qa_pattern_candidate", None, ["unknown_source_family_changed"]


def _classify_removed(
    family: str,
    identity_key: str,
    record: dict[str, Any],
) -> tuple[Materiality, str | None, list[str]]:
    if family == "court_facts" and identity_key == "fact:next_date":
        return "review_signal", "next_date_cleared", ["trusted_next_date_removed"]
    if family == "court_facts" and identity_key in {"fact:case_status", "fact:decision_date"}:
        return "matter_update", None, ["trusted_terminal_fact_removed"]
    if family == "court_facts":
        return "quiet", None, ["court_fact_removed_without_user_signal"]
    # Indian court history does not normally disappear as a real court event.
    # Treat provider omissions as quiet unless a top-line trusted fact cleared.
    return "quiet", None, ["provider_record_disappeared_no_user_signal"]


def _signal_copy(delta: LegalCourtSourceDelta) -> tuple[str, str]:
    copy_by_kind = {
        "next_date_changed": ("Listed date changed", "Court source now reports a different listed date."),
        "next_date_cleared": ("Listed date not reported", "Court source no longer reports a trusted listed date."),
        "status_changed": ("Case status changed", "Court source now reports a changed case status or decision fact."),
        "last_hearing_changed": ("Last hearing updated", "Court source now reports a changed last hearing date."),
        "bench_changed": ("Bench changed", "Court source now reports a different judge or bench."),
        "new_timeline_events": ("New hearing history found", "New hearing or business history appeared in court data."),
        "new_order_records": ("New order records found", "A new court order record appeared in court data."),
        "order_content_changed": ("Order content changed", "A known order record changed in court data."),
        "new_order_pdf_available": ("Order file changed", "A court order file link or content reference changed."),
        "new_application_records": (
            "Application record updated",
            "An IA/application record appeared or changed in court data.",
        ),
        "process_service_update": (
            "Process or service update found",
            "A process/service record appeared or changed in court data.",
        ),
        "registry_defect_update": (
            "Registry update found",
            "A registry or defect record appeared or changed in court data.",
        ),
        "notice_update": ("Notice update found", "A notice record appeared or changed in court data."),
        "filed_document_update": (
            "Filed document update found",
            "A filed-document record appeared or changed in court data.",
        ),
        "connected_matter_update": (
            "Connected matter update found",
            "Connected matter context appeared or changed in court data.",
        ),
        "lower_court_context_update": (
            "Lower-court context update found",
            "Lower-court context appeared or changed in court data.",
        ),
        "cause_list_update": ("Cause list update found", "A cause-list record appeared or changed in court data."),
        "caveat_update": ("Caveat update found", "A caveat record appeared or changed in court data."),
        "criminal_context_update": (
            "Criminal context update found",
            "Criminal/FIR context appeared or changed in court data.",
        ),
    }
    title, description = copy_by_kind.get(
        delta.signal_kind or "",
        ("Court source update found", "Court source data changed and should be reviewed."),
    )
    return title, description


def _court_fact_field(record: dict[str, Any]) -> str | None:
    values = record.get("values") if isinstance(record.get("values"), dict) else {}
    field_value = values.get("field")
    return str(field_value) if field_value else None


def _source_refs(record: dict[str, Any]) -> list[str]:
    refs = record.get("source_refs")
    if isinstance(refs, list):
        return [str(item) for item in refs if str(item or "").strip()][:20]
    ref = record.get("source_ref")
    return [str(ref)] if ref else []


def _compact_changed_values(values: dict[str, Any], changed_fields: list[str]) -> dict[str, Any]:
    if not changed_fields:
        return values
    return {key: values.get(key) for key in changed_fields}
