"""Legal matter obligation candidate parsing and normalization methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.matters.support.dependencies import *


class LegalMatterExtractionCandidatesMixin:
    """Internal workflow slice mixed into the Legal service facade."""

    def _parse_ce_extraction_response(self, ce_response: dict[str, Any]) -> dict[str, Any]:
        """Parse the generic CE extraction response into the extraction payload.

        The generic endpoint returns:
          {"status": "completed", "response": "...", "structured_data": {...}, ...}

        The LLM's structured output (with candidates, status, etc.) lives in
        `structured_data` if CE parsed it, or in `response` as raw JSON text.
        """
        if ce_response.get("status") == "failed":
            return {
                "status": "failed",
                "degradation_level": "full",
                "candidates": [],
                "degraded_reason": ce_response.get("degraded_reason") or "Context Engine extraction failed",
            }

        # If CE already parsed structured data, use it directly.
        structured = ce_response.get("structured_data")
        if isinstance(structured, dict) and (
            "candidates" in structured or "sections" in structured or structured.get("status") == "failed"
        ):
            return structured

        # Fall back only to strict whole-body JSON. Do not extract embedded JSON
        # from narrative text; extraction output must not pass through synthesis.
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

    def _normalize_ce_obligation_candidate(
        self,
        candidate: dict[str, Any],
        *,
        matter: dict[str, Any],
        document_ids: list[str],
        run_id: str,
        source_coverage: LegalSourceCoverage,
        model_name: str | None,
    ) -> dict[str, Any]:
        confidence = self._numeric_confidence(candidate.get("confidence"))
        confidence_label = self._confidence_label(confidence)
        source_refs = self._source_refs(candidate)
        source_document_ids = self._source_document_ids(candidate)
        primary_document_id = source_document_ids[0] if source_document_ids else None
        responsible_party = candidate.get("responsible_party")
        mapped_relevance = self._relevance_for_responsible_party(
            responsible_party=responsible_party,
            client_role=matter.get("client_role"),
            representation_context=matter.get("representation_context"),
            matter=matter,
        )
        llm_relevance = self._normalized_llm_relevance(candidate.get("relevance"))
        if not matter.get("client_role") and llm_relevance in {
            LegalObligationRelevance.our_side.value,
            LegalObligationRelevance.opponent_side.value,
        }:
            llm_relevance = LegalObligationRelevance.unknown.value
        review_status = (
            LegalObligationReviewStatus.cannot_determine.value
            if confidence_label == LegalConfidenceLabel.cannot_determine.value
            else LegalObligationReviewStatus.unreviewed.value
        )
        lawyer_action = self._truncate_text(candidate.get("lawyer_action"), 80)
        urgency_reason = self._truncate_text(candidate.get("urgency_reason"), 300)
        non_compliance_risk = self._truncate_text(candidate.get("non_compliance_risk"), 300)
        obligation_kind = self._normalized_obligation_kind(candidate.get("obligation_kind"))
        appears_repeated = self._optional_bool(candidate.get("appears_repeated"))
        likely_already_addressed = self._optional_bool(candidate.get("likely_already_addressed"))
        is_obligation = self._optional_bool(candidate.get("is_obligation"))
        return {
            "action_type": "court_direction",
            "description": str(candidate.get("description") or "").strip(),
            "lawyer_action": lawyer_action,
            "obligation_kind": obligation_kind,
            "responsible_party": responsible_party,
            "owner_user_id": None,
            "due_date": candidate.get("due_date"),
            "priority": "high" if candidate.get("priority") == "high" else "normal",
            "urgency_reason": urgency_reason,
            "non_compliance_risk": non_compliance_risk,
            "appears_repeated": appears_repeated,
            "likely_already_addressed": likely_already_addressed,
            "is_obligation": is_obligation,
            "status": "needs_review",
            "source_event_id": None,
            "source_order_id": candidate.get("source_order_id"),
            "source_document_id": primary_document_id,
            "source_ref": source_refs[0] if source_refs else None,
            "proof_required": candidate.get("proof_required"),
            "proof_document_ids": [],
            "confidence": confidence,
            "review_status": review_status,
            "lifecycle_status": "open",
            "proof_status": LegalProofStatus.no_proof.value,
            "relevance": (
                llm_relevance
                if mapped_relevance == LegalObligationRelevance.unknown.value and llm_relevance
                else mapped_relevance
            ),
            "confidence_label": confidence_label,
            "source_coverage": source_coverage.model_dump(mode="json"),
            "condition": candidate.get("condition"),
            "reasoning_summary": candidate.get("reasoning_summary"),
            "trust_state": (
                "cannot_determine"
                if confidence_label == LegalConfidenceLabel.cannot_determine.value
                else "ai_extracted_needs_review"
            ),
            "client_safe_summary": None,
            "review_metadata": {
                "extraction_run_id": run_id,
                "llm_relevance": llm_relevance,
            },
            "provenance": {
                "source_type": "ai_extracted",
                "confidence": self._provenance_confidence(confidence_label),
                "source_snapshot_id": None,
                "source_document_ids": source_document_ids,
                "source_refs": source_refs,
                "extraction_run_id": run_id,
                "tool_slug": "legal_order_obligation_extraction",
                "source_model": model_name,
                "prompt_version": "legal_order_obligation_extraction",
                "extracted_at": datetime.now(timezone.utc),
                "metadata": {
                    "condition": candidate.get("condition"),
                    "reasoning_summary": candidate.get("reasoning_summary"),
                    "lawyer_action": lawyer_action,
                    "obligation_kind": obligation_kind,
                    "llm_relevance": llm_relevance,
                },
            },
        }

    def _source_refs(self, candidate: dict[str, Any]) -> list[str]:
        refs = candidate.get("source_refs") or candidate.get("source_ref") or []
        if isinstance(refs, str):
            refs = [refs]
        normalized: list[str] = []
        for ref in refs:
            if isinstance(ref, dict):
                page = ref.get("page") or ref.get("page_number")
                paragraph = ref.get("paragraph") or ref.get("paragraph_ref")
                label = ", ".join(str(part) for part in [f"page {page}" if page else None, paragraph] if part)
                if label:
                    normalized.append(label)
                continue
            text = str(ref or "").strip()
            if text:
                normalized.append(text)
        return list(dict.fromkeys(normalized))

    def _source_document_ids(self, candidate: dict[str, Any]) -> list[str]:
        source_ids = candidate.get("source_document_ids") or candidate.get("source_document_id") or []
        if isinstance(source_ids, str):
            source_ids = [source_ids]
        source_ids = [str(document_id).strip() for document_id in source_ids if str(document_id).strip()]
        return list(dict.fromkeys(source_ids))

    def _numeric_confidence(self, value: Any) -> float:
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            return 0.0
        return max(0.0, min(1.0, numeric))

    def _confidence_label(self, confidence: float) -> str:
        if confidence < 0.6:
            return LegalConfidenceLabel.cannot_determine.value
        if confidence < 0.75:
            return LegalConfidenceLabel.needs_careful_review.value
        return LegalConfidenceLabel.candidate.value

    def _provenance_confidence(self, confidence_label: str) -> str:
        if confidence_label == LegalConfidenceLabel.candidate.value:
            return "high"
        if confidence_label == LegalConfidenceLabel.needs_careful_review.value:
            return "medium"
        return "cannot_determine"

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

    def _optional_bool(self, value: Any) -> bool | None:
        if isinstance(value, bool):
            return value
        if value is None:
            return None
        text = str(value).strip().lower()
        if text in {"true", "yes", "1"}:
            return True
        if text in {"false", "no", "0"}:
            return False
        return None

    def _normalized_llm_relevance(self, value: Any) -> str | None:
        normalized = str(value or "").strip().lower()
        mapping = {
            "our_side": LegalObligationRelevance.our_side.value,
            "ours": LegalObligationRelevance.our_side.value,
            "client": LegalObligationRelevance.our_side.value,
            "opponent_side": LegalObligationRelevance.opponent_side.value,
            "opponent": LegalObligationRelevance.opponent_side.value,
            "both": LegalObligationRelevance.both.value,
            "all": LegalObligationRelevance.both.value,
            "unclear": LegalObligationRelevance.unknown.value,
            "unknown": LegalObligationRelevance.unknown.value,
        }
        return mapping.get(normalized)

    def _normalized_obligation_kind(self, value: Any) -> str | None:
        normalized = str(value or "").strip().lower()
        allowed = {
            "filing",
            "payment",
            "appearance",
            "production",
            "compliance",
            "deposit",
            "costs_payment",
            "other",
        }
        return normalized if normalized in allowed else None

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

    def _candidate_obligations_for_orders(
        self,
        orders: list[LegalCourtOrderDraft],
    ) -> list[LegalObligationCandidateDraft]:
        candidates: list[LegalObligationCandidateDraft] = []
        for order in orders:
            label = order.order_date or order.title or order.filename or order.order_id or "imported order"
            candidates.append(
                LegalObligationCandidateDraft(
                    provider=LegalProviderSource.ecourts_india,
                    description=f"Review imported order record from {label} for possible court directions",
                    source_order_id=order.order_id or order.source_ref,
                    source_order_url=order.order_url,
                    source_order_filename=order.filename,
                    source_order_pdf_status=order.pdf_status,
                    source_order_document_id=order.document_id,
                    source_order_download_attempted_at=order.download_attempted_at,
                    source_order_download_error=order.download_error,
                    source_ref=order.source_ref or order.order_id,
                    proof_required=None,
                    confidence=0.2,
                    review_status="unreviewed",
                    trust_state=LegalProviderTrustState.cannot_determine,
                )
            )
        return candidates

    def _action_doc_from_obligation(self, obligation: LegalObligationCandidateDraft) -> dict[str, Any]:
        return {
            "action_type": "imported_order_review",
            "description": obligation.description,
            "responsible_party": obligation.responsible_party,
            "owner_user_id": None,
            "due_date": obligation.due_date,
            "priority": "normal",
            "status": "needs_review",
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
            "proof_required": obligation.proof_required,
            "proof_document_ids": [],
            "confidence": obligation.confidence,
            "review_status": obligation.review_status,
            "trust_state": (
                obligation.trust_state.value
                if isinstance(obligation.trust_state, LegalProviderTrustState)
                else obligation.trust_state
            ),
            "client_safe_summary": None,
        }
