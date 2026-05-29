"""Court evidence selection for Legal intelligence packets.

This is intentionally broader than `court_record_facts`: the UI shows only
trusted facts, while CE can use source-linked evidence families for analysis.
The packet still stays curated and capped; raw provider JSON is not dumped into
the prompt.

When real CNRs expose a repeated useful raw family, add a compact source-linked
family here with source refs and tests. Do not add broad alias fishing or raw
payload passthrough: the Legal brief should be useful because it is curated, not
because CE was asked to reason over inconsistent provider blobs.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterIntelligenceCourtEvidenceMixin(LegalMatterAISummaryHostContract):
    """Select source-linked court evidence families for CE analysis."""

    def _compact_legal_intelligence_classification(self, classification: dict[str, Any]) -> dict[str, Any]:
        """Keep classification useful for guards without letting field lists break prompt caps."""

        compact = {
            key: classification.get(key)
            for key in (
                "classification_id",
                "data_quality",
                "matter_category",
                "stage_specificity",
                "order_text_available",
                "authority_search_useful",
                "allowed_legal_markers",
                "forbidden_inferences",
                "summary_mode",
                "rule_hits",
            )
            if classification.get(key) not in (None, "", [], {})
        }
        raw_coverage_value = classification.get("source_coverage")
        raw_coverage = raw_coverage_value if isinstance(raw_coverage_value, dict) else {}
        coverage = {
            key: raw_coverage.get(key)
            for key in (
                "coverage_level",
                "source_states",
                "absence_proof_available",
            )
            if raw_coverage.get(key) not in (None, "", [], {})
        }
        examined_fields = coverage.get("examined_fields")
        if not isinstance(examined_fields, list):
            examined_fields = raw_coverage.get("examined_fields")
        if isinstance(examined_fields, list):
            coverage["examined_field_count"] = len(examined_fields)
        compact["source_coverage"] = coverage
        reference_context = classification.get("reference_context")
        if isinstance(reference_context, dict) and reference_context:
            compact["reference_context"] = self._compact_reference_context(reference_context)
        return compact

    def _compact_reference_context(self, reference_context: dict[str, Any]) -> dict[str, Any]:
        """Keep source-backed court shorthand clarity available under tight prompt caps."""

        return {
            "context_id": reference_context.get("context_id"),
            "resolutions": self._compact_items(
                reference_context.get("resolutions"),
                limit=24,
                fields=(
                    "raw_text",
                    "normalized_label",
                    "reference_type",
                    "resolution_status",
                    "confidence",
                    "lawyer_safe_explanation",
                    "source_refs",
                    "metadata",
                ),
            ),
            "ambiguities": self._compact_items(
                reference_context.get("ambiguities"),
                limit=16,
                fields=("raw_text", "reference_type", "reason", "safe_handling", "source_refs", "metadata"),
            ),
            "guidance": [str(item)[:220] for item in (reference_context.get("guidance") or [])[:3] if item],
            "source_coverage": self._compact_value(reference_context.get("source_coverage") or {}, 120),
        }

    def _compact_provider_evidence(self, normalized_payload: dict[str, Any]) -> dict[str, Any]:
        """Select normalized provider evidence that can materially shape the summary."""
        evidence = {
            "court_context": self._compact_dict(
                self._dict_or_empty(normalized_payload.get("court_context")),
                max_value_chars=260,
            ),
            "alternate_identifiers": self._compact_items(
                normalized_payload.get("alternate_identifiers"),
                limit=8,
                fields=("identifier_type", "value", "source_ref", "trust_state"),
            ),
            "legal_provisions": self._compact_items(
                normalized_payload.get("legal_provisions"),
                limit=10,
                fields=("raw_text", "act_name", "provision_reference", "provision_family", "source_ref"),
            ),
            "parties": self._compact_items(
                normalized_payload.get("parties"),
                limit=12,
                fields=(
                    "side",
                    "name",
                    "role",
                    "display_role",
                    "source_party_key",
                    "serial",
                    "advocates",
                    "source_ref",
                ),
            ),
            "procedural_signals": self._compact_items(
                normalized_payload.get("procedural_signals"),
                limit=8,
                fields=("signal_kind", "event_date", "title", "text_excerpt", "source_ref", "extraction_status"),
            ),
            "monetary_direction_hints": self._compact_items(
                normalized_payload.get("monetary_direction_hints"),
                limit=6,
                fields=("hint_kind", "event_date", "text_excerpt", "source_ref", "extraction_status"),
            ),
            "applications": self._compact_items(
                normalized_payload.get("applications"),
                limit=8,
                fields=(
                    "ia_number",
                    "particular",
                    "classification",
                    "filed_by",
                    "filing_date",
                    "filing_number",
                    "registration_date",
                    "status",
                    "respondent",
                    "action_type",
                    "bench_location",
                    "remark",
                    "source_ref",
                ),
            ),
            "process_events": self._compact_items(
                normalized_payload.get("process_events"),
                limit=6,
                fields=("process_id", "process_date", "title", "status", "recipient", "service_outcome"),
            ),
            "notices": self._compact_items(
                normalized_payload.get("notices"),
                limit=6,
                fields=("family", "record", "source_text", "source_ref"),
            ),
            "filed_documents": self._compact_items(
                normalized_payload.get("filed_documents"),
                limit=6,
                fields=("family", "record", "source_text", "source_ref"),
            ),
            "registry_defects": self._compact_items(
                normalized_payload.get("registry_defects"),
                limit=6,
                fields=("family", "record", "source_text", "source_ref"),
            ),
            "registry_status": self._compact_items(
                normalized_payload.get("registry_status"),
                limit=6,
                fields=(
                    "registry_status_type",
                    "value",
                    "status_date",
                    "source_text",
                    "source_ref",
                ),
            ),
            "criminal_context": self._compact_dict(
                self._dict_or_empty(normalized_payload.get("criminal_context")),
                max_value_chars=260,
            ),
            "connected_matters": self._compact_items(
                normalized_payload.get("connected_matters"),
                limit=6,
                fields=(
                    "relationship",
                    "case_number",
                    "filing_number",
                    "case_type",
                    "cnr_number",
                    "record",
                    "source_ref",
                ),
            ),
            "lower_court_context": self._compact_items(
                normalized_payload.get("lower_court_context"),
                limit=6,
                fields=("court_name", "case_number", "decision_date", "outcome", "record", "source_ref"),
            ),
            "caveats": self._compact_items(
                normalized_payload.get("caveats"),
                limit=4,
                fields=("family", "record", "source_text", "source_ref"),
            ),
            "cause_list_entries": self._compact_items(
                normalized_payload.get("cause_list_entries"),
                limit=6,
                fields=("listing_date", "listing_no", "case_number", "court_no", "judge", "status"),
            ),
            "provider_analysis": self._compact_items(
                (normalized_payload.get("provider_analysis") or {}).get("items")
                if isinstance(normalized_payload.get("provider_analysis"), dict)
                else None,
                limit=3,
                fields=("analysis_type", "filename", "record", "trust_state", "source_ref"),
            ),
        }
        return {key: value for key, value in evidence.items() if value not in (None, "", [], {})}

    def _compact_source_quality(self, normalized_payload: dict[str, Any]) -> dict[str, Any]:
        """Keep quality and provenance hints visible without sending raw provider data."""
        quality = self._dict_or_empty(normalized_payload.get("quality"))
        provider_transport = self._dict_or_empty(normalized_payload.get("provider_transport"))
        checks = [
            check
            for check in quality.get("checks", [])
            if isinstance(check, dict) and check.get("status") in {"warning", "invalid", "conflict"}
        ]
        compact = {
            "archetype": self._compact_dict(self._dict_or_empty(quality.get("archetype")), max_value_chars=180),
            "warnings": self._compact_items(
                quality.get("warnings"),
                limit=6,
                fields=("check_id", "code", "status", "severity", "message", "source_ref"),
            ),
            "checks": self._compact_items(
                checks,
                limit=6,
                fields=("check_id", "status", "severity", "message", "source_ref", "expected", "actual"),
            ),
            "source_coverage": self._compact_value(quality.get("source_coverage") or {}, 80),
            "provider_transport": self._compact_dict(
                {
                    "status": provider_transport.get("status"),
                    "message": provider_transport.get("message"),
                    "error": provider_transport.get("error"),
                    "request_id": provider_transport.get("request_id"),
                    "import_freshness": provider_transport.get("import_freshness"),
                },
                max_value_chars=180,
            ),
            "normalized_at": normalized_payload.get("normalized_at"),
        }
        return {key: value for key, value in compact.items() if value not in (None, "", [], {})}

    def _application_posture(self, normalized_payload: dict[str, Any]) -> dict[str, Any]:
        """Summarize application posture so IA-heavy matters are not reduced to dates."""
        applications = [
            item for item in self._list_or_empty(normalized_payload.get("applications")) if isinstance(item, dict)
        ]
        if not applications:
            return {}
        pending = [item for item in applications if self._is_pending_application(item)]
        latest_pending = self._latest_application(pending)
        latest_any = self._latest_application(applications)
        latest = latest_pending or latest_any
        return self._compact_dict(
            {
                "applications_total": len(applications),
                "pending_applications_total": len(pending),
                "latest_pending_or_recent_application": latest,
                "lawyer_check": (
                    "For IA-heavy tribunal matters, verify latest IA papers and registry status before "
                    "treating the listed date as the only preparation signal."
                ),
            },
            max_value_chars=420,
        )

    def _is_pending_application(self, item: dict[str, Any]) -> bool:
        status = str(item.get("status") or "").strip().lower()
        action = str(item.get("action_type") or "").strip().lower()
        terminal_markers = ("disposed", "dismissed", "allowed", "rejected", "closed")
        if any(marker in status for marker in terminal_markers):
            return False
        if any(marker in action for marker in terminal_markers):
            return False
        return "pending" in status or not status

    def _latest_application(self, applications: list[dict[str, Any]]) -> dict[str, Any]:
        dated: list[tuple[date, int, dict[str, Any]]] = []
        undated: list[tuple[int, dict[str, Any]]] = []
        for index, item in enumerate(applications):
            parsed = self._parse_date_value(item.get("registration_date")) or self._parse_date_value(
                item.get("filing_date")
            )
            if parsed:
                dated.append((parsed, index, item))
            else:
                undated.append((index, item))
        selected = (
            max(dated, key=lambda candidate: (candidate[0], candidate[1]))[2]
            if dated
            else (undated[-1][1] if undated else {})
        )
        return self._compact_dict(
            {
                "ia_number": selected.get("ia_number"),
                "particular": selected.get("particular"),
                "filed_by": selected.get("filed_by"),
                "filing_date": selected.get("filing_date"),
                "registration_date": selected.get("registration_date"),
                "status": selected.get("status"),
                "respondent": selected.get("respondent"),
                "action_type": selected.get("action_type"),
                "bench_location": selected.get("bench_location"),
                "remark": selected.get("remark"),
                "source_ref": selected.get("source_ref"),
            },
            max_value_chars=260,
        )

    def _compact_source_ref_guide(self, normalized_payload: dict[str, Any]) -> dict[str, Any]:
        """Expose exact provider refs so downstream LLMs cite checkable sources.

        The full `source_index` is too large for the summary prompt, but without
        a compact guide the model often writes fuzzy labels such as "matter
        pkt" instead of exact refs. Keep the refs most likely to support
        status, dates, legal provisions, latest hearing posture, and title.
        """
        source_index = self._dict_or_empty(normalized_payload.get("source_index"))
        preferred_refs = (
            "matter:case_type_full",
            "matter:status",
            "matter:stage",
            "matter:current_purpose",
            "matter:next_date",
            "matter:last_hearing_date",
            "matter:last_business_text",
            "matter:title",
            "matter:court_name",
            "matter:cnr_number",
        )
        core_refs = [
            self._source_ref_entry(ref, source_index.get(ref))
            for ref in preferred_refs
            if isinstance(source_index.get(ref), dict)
        ]
        timeline_refs = []
        for item in reversed(self._list_or_empty(normalized_payload.get("timeline_events"))):
            if not isinstance(item, dict) or not item.get("source_ref"):
                continue
            timeline_refs.append(
                self._compact_dict(
                    {
                        "ref": item.get("source_ref"),
                        "date": item.get("event_date"),
                        "title": item.get("title"),
                        "value_excerpt": item.get("business_text") or item.get("description"),
                    },
                    max_value_chars=220,
                )
            )
            if len(timeline_refs) >= 6:
                break
        additional_refs = []
        for ref, entry in source_index.items():
            if ref in preferred_refs or not isinstance(entry, dict):
                continue
            source_type = str(entry.get("source_type") or "")
            if source_type not in {"legal_provision", "procedural_signal", "matter_field"}:
                continue
            additional_refs.append(self._source_ref_entry(str(ref), entry))
            if len(additional_refs) >= 8:
                break
        guide = {
            "citation_rule": (
                "Use exact ref strings from this guide in source_refs; "
                "do not write fuzzy labels like matter intelligence packet."
            ),
            "core_refs": [entry for entry in core_refs if entry],
            "timeline_refs": timeline_refs,
            "additional_refs": [entry for entry in additional_refs if entry],
        }
        return {key: value for key, value in guide.items() if value not in (None, "", [], {})}

    def _source_ref_entry(self, ref: str, entry: Any) -> dict[str, Any]:
        if not isinstance(entry, dict):
            return {}
        return self._compact_dict(
            {
                "ref": ref,
                "source_type": entry.get("source_type"),
                "value_excerpt": entry.get("raw_value_excerpt"),
                "trust_state": entry.get("trust_state"),
            },
            max_value_chars=220,
        )
