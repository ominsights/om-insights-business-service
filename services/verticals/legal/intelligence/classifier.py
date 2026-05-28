"""PRE-classification for CNR-native Legal matter payloads."""

from __future__ import annotations

import re
from typing import Any
from uuid import uuid4

from models.verticals.legal import LegalCourtPayloadClassification, LegalSourceCoverageSnapshot

_VAGUE_STAGE_PATTERNS = (
    "call with ias",
    "call with ia",
    "with ias",
    "ia pending",
    "miscellaneous",
    "misc",
    "for hearing",
    "hearing",
    "notice",
    "fresh summons",
    "process fee",
    "counter",
)
_ORDER_39_MARKERS = (
    "order xxxix",
    "order 39 cpc",
    "order 39 rule",
    "order 39 rules",
    "o.39",
    "o. 39",
    "temporary injunction",
    "interim injunction",
)
_STATUTE_MARKERS = {
    "Section 138": ("section 138", "s. 138", "138 ni", "negotiable instruments", "cheque dishonour", "cheque bounce"),
    "NI Act": ("ni act", "negotiable instruments", "section 138", "cheque dishonour", "cheque bounce"),
    "Negotiable Instruments Act": ("negotiable instruments", "ni act", "section 138"),
    "Section 5": ("section 5", "s. 5"),
    "Limitation Act": ("limitation act", "section 5 limitation"),
    "Section 34": ("section 34", "s. 34"),
    "Arbitration Act": ("arbitration act", "arbitration and conciliation", "section 34 arbitration"),
    "Specific Relief Act": ("specific relief act", "specific performance"),
    "Transfer of Property Act": ("transfer of property act", "tpa"),
}


class LegalCourtPayloadClassifier:
    """Classify provider-normalized court payloads without inventing legal facts."""

    def classify(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
    ) -> LegalCourtPayloadClassification:
        examined = self._examined_texts(matter=matter, normalized_payload=normalized_payload)
        combined_text = " ".join(text for _field, text in examined).lower()
        order_text_available = self._order_text_available(normalized_payload)
        timeline_count = len(self._list(normalized_payload.get("timeline_events")))
        orders_count = len(self._list(normalized_payload.get("orders")))
        legal_provisions = self._list(normalized_payload.get("legal_provisions"))
        data_quality = self._data_quality(
            order_text_available=order_text_available,
            timeline_count=timeline_count,
            orders_count=orders_count,
            legal_provision_count=len(legal_provisions),
        )
        stage_specificity = "vague" if self._stage_is_vague(combined_text) else "clear"
        marker_coverage = self._marker_coverage(combined_text, order_text_available=order_text_available)
        allowed = [marker for marker, state in marker_coverage.items() if state == "present_in_examined_source"]
        forbidden = [
            marker
            for marker in ("Order XXXIX", "Order 39", "temporary injunction", "interim injunction")
            if stage_specificity == "vague" and marker_coverage.get(marker) != "present_in_examined_source"
        ]
        coverage = LegalSourceCoverageSnapshot(
            coverage_level=data_quality,
            examined_fields=[field for field, _text in examined],
            unexamined_sources=[
                "uploaded_documents",
                "indian_kanoon_results",
                "lawyer_notes_after_import",
                "future_obligations_readiness_packets",
            ],
            source_states={
                "order_text": "available" if order_text_available else "unknown_because_order_text_missing",
                "payload": "available" if examined else "unknown_because_payload_sparse",
            },
            marker_coverage=marker_coverage,
            absence_proof_available=bool(examined),
        )
        rule_hits = []
        if forbidden:
            rule_hits.append(
                {
                    "rule_id": "legal_intel.vague_ia_no_order_39",
                    "status": "enforce",
                    "markers": forbidden,
                    "reason": "Vague IA/stage text did not include injunction markers in examined CNR fields.",
                }
            )
        return LegalCourtPayloadClassification(
            classification_id=str(uuid4()),
            data_quality=data_quality,
            matter_category=self._matter_category(combined_text),
            stage_specificity=stage_specificity,
            order_text_available=order_text_available,
            authority_search_useful=data_quality != "thin" or bool(legal_provisions),
            allowed_legal_markers=allowed,
            forbidden_inferences=forbidden,
            summary_mode=self._summary_mode(
                data_quality=data_quality,
                order_text_available=order_text_available,
            ),
            source_coverage=coverage,
            rule_hits=rule_hits,
        )

    def _examined_texts(self, *, matter: dict[str, Any], normalized_payload: dict[str, Any]) -> list[tuple[str, str]]:
        source_matter = normalized_payload.get("court_record_facts") if isinstance(normalized_payload, dict) else {}
        source_matter = source_matter if isinstance(source_matter, dict) else {}
        result: list[tuple[str, str]] = []
        for field in (
            "acts_sections",
            "case_type",
            "case_type_full",
            "court_stage",
            "current_purpose",
            "last_business_text",
        ):
            self._append_text(result, f"matter.{field}", matter.get(field) or source_matter.get(field))
        for index, event in enumerate(self._list(normalized_payload.get("timeline_events"))):
            if not isinstance(event, dict):
                continue
            for field in ("title", "description", "business_text", "next_purpose"):
                self._append_text(result, f"timeline_events[{index}].{field}", event.get(field))
        for index, order in enumerate(self._list(normalized_payload.get("orders"))):
            if not isinstance(order, dict):
                continue
            for field in ("title", "filename", "text_excerpt", "text", "order_text", "markdown"):
                self._append_text(result, f"orders[{index}].{field}", order.get(field))
        for index, application in enumerate(self._list(normalized_payload.get("applications"))):
            if not isinstance(application, dict):
                continue
            for field in (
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
            ):
                self._append_text(result, f"applications[{index}].{field}", application.get(field))
        for index, provision in enumerate(self._list(normalized_payload.get("legal_provisions"))):
            if not isinstance(provision, dict):
                continue
            for field in ("raw_text", "act_name", "provision_reference", "provision_family"):
                self._append_text(result, f"legal_provisions[{index}].{field}", provision.get(field))
        for index, signal in enumerate(self._list(normalized_payload.get("procedural_signals"))):
            if isinstance(signal, dict):
                self._append_text(result, f"procedural_signals[{index}].text_excerpt", signal.get("text_excerpt"))
        source_quality = normalized_payload.get("source_quality")
        if isinstance(source_quality, dict):
            self._append_text(result, "source_quality.warnings", source_quality.get("warnings"))
        return result

    def _append_text(self, result: list[tuple[str, str]], field: str, value: Any) -> None:
        if value in (None, "", [], {}):
            return
        if isinstance(value, list):
            text = " ".join(str(item) for item in value if item not in (None, "", [], {}))
        elif isinstance(value, dict):
            text = " ".join(str(item) for item in value.values() if item not in (None, "", [], {}))
        else:
            text = str(value)
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            result.append((field, text))

    def _order_text_available(self, normalized_payload: dict[str, Any]) -> bool:
        for order in self._list(normalized_payload.get("orders")):
            if not isinstance(order, dict):
                continue
            if any(str(order.get(field) or "").strip() for field in ("text_excerpt", "text", "order_text", "markdown")):
                return True
            if order.get("text_available") or order.get("markdown_available"):
                return True
        return False

    def _data_quality(
        self,
        *,
        order_text_available: bool,
        timeline_count: int,
        orders_count: int,
        legal_provision_count: int,
    ) -> str:
        if order_text_available and (timeline_count >= 3 or legal_provision_count):
            return "rich"
        if timeline_count >= 3 or orders_count or legal_provision_count:
            return "standard"
        return "thin"

    def _summary_mode(self, *, data_quality: str, order_text_available: bool) -> str:
        if data_quality == "thin" and not order_text_available:
            return "minimal"
        if data_quality != "rich":
            return "cautious"
        return "standard"

    def _stage_is_vague(self, text: str) -> bool:
        if not text.strip():
            return True
        return any(pattern in text for pattern in _VAGUE_STAGE_PATTERNS)

    def _matter_category(self, text: str) -> str:
        if any(marker in text for marker in ("section 138", "negotiable instruments", "cheque", "ni act")):
            return "ni_138"
        if any(marker in text for marker in ("criminal", "ipc", "bns", "fir", "crl")):
            return "criminal"
        if any(marker in text for marker in ("execution", "execution petition", "ep ")):
            return "execution"
        if any(marker in text for marker in ("family", "matrimonial", "divorce", "maintenance")):
            return "family"
        if any(marker in text for marker in ("civil", "specific performance", "suit", " c.s.", " cs ")):
            return "civil_os"
        return "unknown"

    def _marker_coverage(self, text: str, *, order_text_available: bool) -> dict[str, str]:
        coverage: dict[str, str] = {}
        for marker in ("Order XXXIX", "Order 39", "temporary injunction", "interim injunction"):
            coverage[marker] = (
                "present_in_examined_source"
                if self._contains_any(text, _ORDER_39_MARKERS)
                else ("absent_in_examined_source" if order_text_available else "unknown_because_order_text_missing")
            )
        for marker, candidates in _STATUTE_MARKERS.items():
            coverage[marker] = (
                "present_in_examined_source"
                if self._contains_any(text, candidates)
                else ("absent_in_examined_source" if text.strip() else "unknown_because_payload_sparse")
            )
        return coverage

    def _list(self, value: Any) -> list[Any]:
        return value if isinstance(value, list) else []

    def _contains_any(self, text: str, candidates: tuple[str, ...]) -> bool:
        return any(re.search(rf"(?<![a-z0-9]){re.escape(candidate)}(?![a-z0-9])", text) for candidate in candidates)
