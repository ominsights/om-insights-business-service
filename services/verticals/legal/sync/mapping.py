"""Legal provider sync mapping methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.sync.dependencies import *


class LegalMatterSyncMappingMixin:
    """Internal workflow slice mixed into LegalMatterSyncService."""

    def _candidate_obligations_for_orders(
        self,
        orders: list[LegalCourtOrderDraft],
    ) -> list[LegalObligationCandidateDraft]:
        candidates: list[LegalObligationCandidateDraft] = []
        for order in orders:
            label = (
                order.order_date
                or order.title
                or order.filename
                or order.order_id
                or "refreshed order"
            )
            candidates.append(
                LegalObligationCandidateDraft(
                    provider=LegalProviderSource.ecourts_india,
                    description=f"Review refreshed order record from {label} for possible court directions",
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

    def _timeline_doc(self, event: LegalTimelineEventDraft) -> dict[str, Any]:
        value = self._dump_model(event)
        value.pop("provider", None)
        value.pop("source_warnings", None)
        return value

    def _action_doc_from_obligation(
        self, obligation: LegalObligationCandidateDraft
    ) -> dict[str, Any]:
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

    def _change_doc(self, signal: LegalChangeSignalDraft) -> dict[str, Any]:
        value = self._dump_model(signal)
        value.pop("provider", None)
        return value

    def _dump_model(self, value: Any) -> Any:
        if hasattr(value, "model_dump"):
            return value.model_dump(mode="json")
        return value

    def _snapshot_value(self, snapshot: Any, field: str) -> Any:
        if isinstance(snapshot, dict):
            return snapshot.get(field)
        return getattr(snapshot, field, None)

    def _timeline_fallback_key(self, event: dict[str, Any]) -> str:
        return "|".join(
            [
                str(event.get("event_date") or ""),
                str(event.get("title") or ""),
                str(event.get("event_type") or ""),
            ]
        )

    def _timeline_identity_key(self, event: dict[str, Any]) -> str:
        event_date = str(event.get("event_date") or "").strip()
        if not event_date:
            return ""
        title = str(event.get("title") or "").strip().lower()
        event_type = str(event.get("event_type") or "").strip().lower()
        return "|".join([event_date, title, event_type])

    def _signal_duplicate_key(self, change_kind: Any, new_value: Any) -> str:
        return f"{change_kind}:{new_value!r}"

    def _new_pdf_available_count(
        self,
        existing_obligations: list[dict[str, Any]],
        orders: list[LegalCourtOrderDraft],
    ) -> int:
        existing_by_order_id = {
            str(obligation.get("source_order_id")): obligation
            for obligation in existing_obligations
            if obligation.get("source_order_id")
        }
        count = 0
        for order in orders:
            order_id = order.order_id or order.source_ref
            if not order_id or not order.order_url:
                continue
            existing = existing_by_order_id.get(str(order_id))
            if not existing or existing.get("source_order_document_id"):
                continue
            status = existing.get("source_order_pdf_status")
            if status in {
                None,
                "",
                LegalOrderPdfStatus.unavailable.value,
                LegalOrderPdfStatus.failed.value,
            }:
                count += 1
        return count

    def _safe_date(self, value: str | None) -> str | None:
        if not value:
            return None
        text = value.strip()
        if len(text) >= 10:
            try:
                return date.fromisoformat(text[:10]).isoformat()
            except ValueError:
                pass
        for date_format in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
            try:
                return datetime.strptime(text, date_format).date().isoformat()
            except ValueError:
                continue
        return None

    def _matter_status_from_import(self, status: str | None) -> str | None:
        if not status:
            return None
        return normalize_court_status(status)
