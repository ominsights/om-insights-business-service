"""Legal matter scope workflow methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.matters.support.dependencies import *


class LegalMatterScopeMixin:
    """Internal workflow slice mixed into LegalMatterService."""

    def get_matter_document_scope(self, business_id: str, matter_id: str) -> list[str]:
        """Return exact document IDs CE/MCP may use for this matter-scoped operation."""

        matter = self._get_matter_or_raise(business_id, matter_id)
        return list(matter.get("linked_document_ids") or [])

    def build_matter_record_ask_context(
        self, business_id: str, matter_id: str
    ) -> dict[str, Any]:
        """Return the bounded, prompt-visible context for Matter Record Ask V1."""

        matter = self._get_matter_or_raise(business_id, matter_id)
        timeline = self.timeline_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        obligations = self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        lifecycle = build_case_lifecycle_signal(
            matter,
            timeline=timeline,
            obligations=obligations,
        )
        all_document_ids = list(matter.get("linked_document_ids") or [])
        document_ids, skipped_document_ids = self._ready_document_ids_for_extraction(
            business_id=business_id,
            document_ids=all_document_ids,
        )
        recent_events = self._matter_ask_recent_events(timeline)
        verified_obligations = self._matter_ask_verified_obligations(obligations)
        source_coverage = {
            "linked_document_count": len(document_ids),
            "skipped_unready_document_count": len(skipped_document_ids),
            "timeline_event_count": len(timeline),
            "verified_obligation_count": len(verified_obligations),
        }

        prompt_lines = [
            "Matter record context for this question. Use only this matter context "
            "and linked matter document search results.",
            f"Matter: {matter.get('title') or 'Untitled matter'}",
            f"Court: {matter.get('court_name') or 'Not set'}",
            f"Your client: {matter.get('client_name') or 'Not set'} ({matter.get('client_role') or 'role not set'})",
            f"Opponent: {matter.get('opponent_name') or 'Not set'}",
            f"Status: {lifecycle.state}; next action: {lifecycle.next_action}",
            f"Next date: {matter.get('next_date') or 'No next date found'}",
        ]
        if recent_events:
            prompt_lines.append("Recent court timeline:")
            prompt_lines.extend(
                f"- {event['event_date'] or 'Date not set'}: {event['summary']}"
                for event in recent_events
            )
        if verified_obligations:
            prompt_lines.append("Verified directions:")
            prompt_lines.extend(
                f"- {obligation['summary']}" for obligation in verified_obligations
            )
        prompt_lines.extend(
            [
                "If the answer is not found in these matter sources, say: Not found in the linked matter sources.",
                "Do not use legal research, strategy advice, drafting, or other business documents "
                "for this matter-scoped answer.",
            ]
        )

        return {
            "matter_id": matter_id,
            "document_ids": document_ids,
            "prompt_context": "\n".join(prompt_lines),
            "source_coverage": source_coverage,
            "matter": {
                "title": matter.get("title"),
                "court_name": matter.get("court_name"),
                "client_role": matter.get("client_role"),
                "client_name": matter.get("client_name"),
                "opponent_name": matter.get("opponent_name"),
                "next_date": matter.get("next_date"),
                "case_lifecycle": lifecycle.model_dump(mode="json"),
            },
        }

    def derive_token_budget(self, plan_code: PlanCode | str, action: str) -> int:
        plan_value = (
            plan_code.value
            if isinstance(plan_code, PlanCode)
            else str(plan_code or "").lower()
        )
        return LEGAL_AI_TOKEN_BUDGETS.get(
            plan_value,
            LEGAL_AI_TOKEN_BUDGETS[PlanCode.FREE.value],
        ).get(action, 4000)

    def _legal_extraction_context(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        document_ids: list[str],
    ) -> dict[str, Any]:
        matter_id = matter["matter_id"]
        timeline = self.timeline_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        obligations = self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        return {
            "matter": {
                "matter_id": matter_id,
                "title": matter.get("title"),
                "court_name": matter.get("court_name"),
                "case_type": matter.get("case_type"),
                "case_number": matter.get("case_number"),
                "cnr_number": matter.get("cnr_number"),
                "linked_project_id": matter.get("linked_project_id"),
                "client_role": matter.get("client_role"),
                "client_name": matter.get("client_name"),
                "opponent_name": matter.get("opponent_name"),
                "petitioners": matter.get("petitioners") or [],
                "respondents": matter.get("respondents") or [],
                "next_date": matter.get("next_date"),
                "limitation_date": matter.get("limitation_date"),
            },
            "document_ids": document_ids,
            "timeline_events": [
                {
                    "event_id": event.get("event_id"),
                    "event_date": event.get("event_date"),
                    "title": event.get("title"),
                    "description": event.get("description"),
                    "next_hearing_date": event.get("next_hearing_date"),
                    "source_type": event.get("source_type"),
                    "source_ref": event.get("source_ref"),
                    "source_order_id": event.get("source_order_id"),
                    "source_order_ids": event.get("source_order_ids") or [],
                    "linked_document_id": event.get("linked_document_id"),
                    "linked_document_ids": event.get("linked_document_ids") or [],
                    "hearing_note": event.get("hearing_note"),
                    "note_directions": event.get("note_directions") or [],
                    "note_document_ids": event.get("note_document_ids") or [],
                    "importance": event.get("importance") or "normal",
                    "context_reasons": event.get("context_reasons") or [],
                    "review_state": event.get("review_state"),
                    "trust_state": event.get("trust_state"),
                }
                for event in timeline[-30:]
            ],
            "critical_timeline_events": [
                {
                    "event_id": event.get("event_id"),
                    "event_date": event.get("event_date"),
                    "title": event.get("title"),
                    "description": event.get("description"),
                    "hearing_note": event.get("hearing_note"),
                    "note_directions": event.get("note_directions") or [],
                    "linked_document_ids": event.get("linked_document_ids") or [],
                    "importance": event.get("importance"),
                    "context_reasons": event.get("context_reasons") or [],
                }
                for event in timeline
                if event.get("importance") in {"important", "critical"}
            ][-15:],
            "hearing_notes": [
                {
                    "event_id": event.get("event_id"),
                    "event_date": event.get("event_date"),
                    "title": event.get("title"),
                    "description": event.get("description"),
                    "hearing_note": event.get("hearing_note"),
                    "note_directions": event.get("note_directions") or [],
                    "note_document_ids": event.get("note_document_ids") or [],
                    "linked_document_ids": event.get("linked_document_ids") or [],
                }
                for event in timeline
                if event.get("hearing_note")
                or event.get("source_type") in {"lawyer_note", "user_manual"}
                or event.get("event_type") in {"hearing_outcome", "post_hearing_note"}
            ][-10:],
            "existing_obligations": [
                {
                    "action_id": obligation.get("action_id"),
                    "action_type": obligation.get("action_type"),
                    "description": obligation.get("description"),
                    "responsible_party": obligation.get("responsible_party"),
                    "due_date": obligation.get("due_date"),
                    "review_status": obligation.get("review_status"),
                    "lifecycle_status": obligation.get("lifecycle_status"),
                    "relevance": obligation.get("relevance"),
                    "source_event_id": obligation.get("source_event_id"),
                    "source_order_id": obligation.get("source_order_id"),
                    "source_document_id": obligation.get("source_document_id"),
                    "proof_document_ids": obligation.get("proof_document_ids") or [],
                    "priority": obligation.get("priority"),
                    "trust_state": obligation.get("trust_state"),
                }
                for obligation in obligations[-50:]
            ],
        }

    def _matter_ask_verified_obligations(
        self, obligations: list[dict[str, Any]]
    ) -> list[dict[str, str | None]]:
        verified = [
            obligation
            for obligation in obligations
            if obligation.get("review_status") in {"verified", "edited"}
            and obligation.get("is_active", True)
            and obligation.get("lifecycle_status", "open") in {"open", "in_progress"}
        ]
        ordered = sorted(
            verified,
            key=lambda obligation: (
                str(obligation.get("due_date") or "9999-12-31"),
                str(obligation.get("created_at") or ""),
            ),
        )
        results: list[dict[str, str | None]] = []
        for obligation in ordered[:5]:
            text = self._truncate_text(
                obligation.get("lawyer_action") or obligation.get("description"),
                80,
            )
            if not text:
                continue
            due_date = obligation.get("due_date")
            results.append(
                {
                    "summary": f"{text} (due {due_date})" if due_date else text,
                }
            )
        return results
