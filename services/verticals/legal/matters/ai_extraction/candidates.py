"""Shared parser and party-relevance helpers for Legal CE extraction workflows."""

from __future__ import annotations

import json
import re
from typing import Any

from models.verticals.legal import (
    LegalCourtOrderDraft,
    LegalObligationCandidateDraft,
    LegalObligationRelevance,
    LegalProviderSource,
    LegalProviderTrustState,
)


class LegalMatterExtractionCandidatesMixin:
    """Parse CE structured responses without owning an extraction workflow."""

    def _parse_ce_extraction_response(self, ce_response: dict[str, Any]) -> dict[str, Any]:
        """Return the strict structured payload from a CE extraction response."""

        if ce_response.get("status") == "failed":
            return {
                "status": "failed",
                "degradation_level": "full",
                "candidates": [],
                "degraded_reason": ce_response.get("degraded_reason") or "Context Engine extraction failed",
            }

        structured = ce_response.get("structured_data")
        if isinstance(structured, dict) and (
            "candidates" in structured or "sections" in structured or structured.get("status") == "failed"
        ):
            return structured

        response_text = str(ce_response.get("response") or "").strip()
        if not response_text:
            return {
                "status": "failed",
                "degradation_level": "full",
                "candidates": [],
                "degraded_reason": "Empty CE response",
            }

        try:
            parsed = json.loads(response_text)
        except (TypeError, json.JSONDecodeError):
            return {
                "status": "failed",
                "degradation_level": "full",
                "candidates": [],
                "degraded_reason": "Invalid JSON in CE response",
            }

        if not isinstance(parsed, dict):
            return {
                "status": "failed",
                "degradation_level": "full",
                "candidates": [],
                "degraded_reason": "CE extraction JSON was not an object",
            }
        return parsed

    def _candidate_obligations_for_orders(
        self,
        orders: list[LegalCourtOrderDraft],
    ) -> list[LegalObligationCandidateDraft]:
        """Create internal source-tracking rows, not lawyer obligation stubs.

        Provider orders remain source material. Lawyer-visible obligation
        candidates should come from explicit matter-level review against the
        source packet, not from a low-confidence "review this order" stub.
        """

        candidates: list[LegalObligationCandidateDraft] = []
        for order in orders:
            label = order.order_date or order.title or order.filename or order.order_id or "imported order"
            candidates.append(
                LegalObligationCandidateDraft(
                    provider=LegalProviderSource.ecourts_india,
                    description=f"Track imported court order source from {label}",
                    source_order_id=order.order_id or order.source_ref,
                    source_order_url=order.order_url,
                    source_order_filename=order.filename,
                    source_order_pdf_status=order.pdf_status,
                    source_order_document_id=order.document_id,
                    source_order_download_attempted_at=order.download_attempted_at,
                    source_order_download_error=order.download_error,
                    source_ref=order.source_ref or order.order_id,
                    proof_required=None,
                    confidence=0.0,
                    review_status="source_tracking",
                    trust_state=LegalProviderTrustState.cannot_determine,
                )
            )
        return candidates

    def _action_doc_from_obligation(self, obligation: LegalObligationCandidateDraft) -> dict[str, Any]:
        return {
            "action_type": "order_source_tracking",
            "description": obligation.description,
            "responsible_party": None,
            "owner_user_id": None,
            "due_date": None,
            "priority": "normal",
            "status": "source_tracking",
            "source_event_id": None,
            "source_order_id": obligation.source_order_id,
            "source_order_url": obligation.source_order_url,
            "source_order_filename": obligation.source_order_filename,
            "source_document_id": obligation.source_order_document_id,
            "source_order_pdf_status": obligation.source_order_pdf_status,
            "source_order_document_id": obligation.source_order_document_id,
            "source_order_download_attempted_at": obligation.source_order_download_attempted_at,
            "source_order_download_error": obligation.source_order_download_error,
            "source_ref": obligation.source_ref,
            "proof_required": None,
            "proof_document_ids": [],
            "confidence": 0.0,
            "review_status": "source_tracking",
            "trust_state": (
                obligation.trust_state.value
                if hasattr(obligation.trust_state, "value")
                else obligation.trust_state
            ),
            "client_safe_summary": None,
            "is_obligation": False,
            "lifecycle_status": "source_tracking",
            "relevance": "unknown",
        }

    def _ready_document_ids_for_extraction(
        self,
        *,
        business_id: str,
        document_ids: list[str],
    ) -> tuple[list[str], list[str]]:
        ready: list[str] = []
        skipped: list[str] = []
        for document_id in document_ids:
            document = self.document_repository.find_by_id(document_id, business_id)
            if not document:
                skipped.append(document_id)
                continue
            status = str(document.get("status") or "").lower()
            if status in {"processed", "completed"}:
                ready.append(document_id)
            else:
                skipped.append(document_id)
        return ready, skipped

    def _truncate_text(self, value: Any, max_length: int) -> str | None:
        text = str(value or "").strip()
        if not text:
            return None
        if len(text) <= max_length:
            return text
        if max_length <= 3:
            return text[:max_length]
        candidate = text[: max_length - 3].rstrip()
        boundary = candidate.rfind(" ")
        if boundary > 0:
            candidate = candidate[:boundary].rstrip()
        return f"{candidate}..." if candidate else text[:max_length]

    def _relevance_for_responsible_party(
        self,
        *,
        responsible_party: Any,
        client_role: Any,
        representation_context: Any = None,
        matter: dict[str, Any] | None = None,
    ) -> str:
        party = str(responsible_party or "").strip().lower()
        role = str(client_role or "").strip().lower()
        if not party:
            return LegalObligationRelevance.unknown.value
        if any(marker in party for marker in ("both", "all parties", "parties")):
            return LegalObligationRelevance.both.value
        representation_relevance = self._representation_relevance_for_party(
            party=party,
            representation_context=representation_context,
            matter=matter,
        )
        if representation_relevance:
            return representation_relevance
        role_aliases = self._role_aliases(role)
        if any(alias in party for alias in role_aliases):
            return LegalObligationRelevance.our_side.value
        opponent_aliases = self._opponent_aliases(role)
        if any(alias in party for alias in opponent_aliases):
            return LegalObligationRelevance.opponent_side.value
        return LegalObligationRelevance.unknown.value

    def _representation_relevance_for_party(
        self,
        *,
        party: str,
        representation_context: Any,
        matter: dict[str, Any] | None = None,
    ) -> str | None:
        if not isinstance(representation_context, dict):
            return None
        represented = [
            item for item in representation_context.get("represented_parties") or [] if isinstance(item, dict)
        ]
        if not represented:
            return None
        for item in represented:
            if self._party_item_matches(party, item):
                return LegalObligationRelevance.our_side.value
        represented_side = str(representation_context.get("represented_side") or "").strip().lower()
        if represented_side:
            for item in self._opposing_party_items_from_matter(matter=matter, represented_side=represented_side):
                if self._party_item_matches(party, item):
                    return LegalObligationRelevance.opponent_side.value
            represented_side_total = int(
                (representation_context.get("metadata") or {}).get("party_count_on_represented_side") or 0
            )
            represents_whole_side = (
                representation_context.get("selection_mode") == "all_on_side"
                or (represented_side_total > 0 and len(represented) == represented_side_total)
            )
            if any(alias in party for alias in self._role_aliases(represented_side)):
                if represents_whole_side:
                    return LegalObligationRelevance.our_side.value
                return LegalObligationRelevance.unknown.value
            opponent_side = "respondent" if represented_side == "petitioner" else "petitioner"
            if any(alias in party for alias in self._role_aliases(opponent_side)):
                return LegalObligationRelevance.opponent_side.value
        return None

    def _opposing_party_items_from_matter(
        self,
        *,
        matter: dict[str, Any] | None,
        represented_side: str,
    ) -> list[dict[str, Any]]:
        if not isinstance(matter, dict):
            return []
        opposing_side = "respondent" if represented_side == "petitioner" else "petitioner"
        names = matter.get("respondents") if opposing_side == "respondent" else matter.get("petitioners")
        if not isinstance(names, list):
            return []
        return [
            {
                "party_ref": f"{opposing_side}:{index}",
                "side": opposing_side,
                "ordinal": index + 1,
                "name": str(name or "").strip(),
            }
            for index, name in enumerate(names)
            if str(name or "").strip()
        ]

    def _party_item_matches(self, party: str, item: dict[str, Any]) -> bool:
        name = " ".join(str(item.get("name") or "").split()).lower()
        if name and len(name) >= 4 and name in party:
            return True
        side = str(item.get("side") or "").strip().lower()
        ordinal = int(item.get("ordinal") or 0)
        if not side or ordinal <= 0:
            return False
        return any(re.search(pattern, party) for pattern in self._party_ordinal_patterns(side, ordinal))

    def _party_ordinal_patterns(self, side: str, ordinal: int) -> list[str]:
        label = "petitioner" if side == "petitioner" else "respondent"
        abbr = "p" if side == "petitioner" else "r"
        suffix = "th"
        if ordinal % 10 == 1 and ordinal % 100 != 11:
            suffix = "st"
        elif ordinal % 10 == 2 and ordinal % 100 != 12:
            suffix = "nd"
        elif ordinal % 10 == 3 and ordinal % 100 != 13:
            suffix = "rd"
        return [
            rf"\b{abbr}\s*[-.]?\s*{ordinal}\b",
            rf"\b{label}s?\s*(no\.?|number)?\s*[-:]?\s*{ordinal}\b",
            rf"\b{ordinal}{suffix}\s+{label}\b",
        ]

    def _role_aliases(self, role: str) -> set[str]:
        aliases = {
            "petitioner": {
                "petitioner",
                "petitioners",
                "applicant",
                "applicants",
                "complainant",
            },
            "respondent": {
                "respondent",
                "respondents",
                "defendant",
                "defendants",
                "accused",
            },
            "appellant": {"appellant", "appellants"},
            "accused": {"accused"},
            "complainant": {"complainant", "complainants"},
            "applicant": {"applicant", "applicants", "petitioner"},
            "defendant": {"defendant", "defendants", "respondent"},
            "claimant": {"claimant", "claimants", "applicant"},
        }
        return aliases.get(role, {role} if role else set())

    def _opponent_aliases(self, role: str) -> set[str]:
        opponent = {
            "petitioner": {
                "respondent",
                "respondents",
                "defendant",
                "defendants",
                "accused",
            },
            "applicant": {"respondent", "respondents", "opposite party"},
            "complainant": {"accused", "respondent", "respondents"},
            "appellant": {"respondent", "respondents"},
            "respondent": {
                "petitioner",
                "petitioners",
                "applicant",
                "applicants",
                "complainant",
            },
            "defendant": {"plaintiff", "plaintiffs", "petitioner", "petitioners"},
            "accused": {"complainant", "state", "prosecution"},
            "claimant": {"respondent", "respondents"},
        }
        return opponent.get(role, set())
