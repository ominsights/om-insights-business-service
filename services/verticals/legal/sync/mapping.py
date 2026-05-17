"""Legal provider sync mapping methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from collections.abc import Iterable

from services.verticals.legal.sync.dependencies import *


class LegalMatterSyncMappingMixin:
    """Internal workflow slice mixed into LegalMatterSyncService."""

    def _candidate_obligations_for_orders(
        self,
        orders: list[LegalCourtOrderDraft],
    ) -> list[LegalObligationCandidateDraft]:
        candidates: list[LegalObligationCandidateDraft] = []
        for order in orders:
            label = order.order_date or order.title or order.filename or order.order_id or "refreshed order"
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

    def _timeline_identity_key(self, event: dict[str, Any]) -> str:
        candidates = self._timeline_identity_candidates(event)
        return candidates[0] if candidates else ""

    def _timeline_identity_candidates(self, event: dict[str, Any]) -> list[str]:
        """Return stable identity candidates for a provider timeline row.

        The source ref is preferred when it is stable, but provider refreshes
        can move the same hearing between compact and rich arrays. The
        date/type/title and order identities keep that row linked without
        falling back to unsafe date-only matching when multiple rows share a
        day.
        """

        event_date = self._timeline_event_date_key(event)
        if not event_date:
            return []
        title = self._timeline_title_identity(event.get("title"))
        event_type = self._timeline_event_type_identity(event.get("event_type"))
        description = self._identity_text(event.get("description") or event.get("business_text"))
        order_ids = self._timeline_order_identity_values(event)
        candidates: list[str] = []
        for order_id in order_ids:
            candidates.append(f"order:{order_id}")
        if title and event_type:
            candidates.append(f"date-type-title:{event_date}|{event_type}|{title}")
        if title and description:
            candidates.append(f"date-title-desc:{event_date}|{title}|{description[:120]}")
        if title:
            candidates.append(f"date-title:{event_date}|{title}")
        return self._dedupe_identity_values(candidates)

    def _timeline_event_date_key(self, event: dict[str, Any]) -> str:
        value = str(event.get("event_date") or "").strip()
        return self._safe_date(value) or value

    def _timeline_order_identity_values(self, event: dict[str, Any]) -> list[str]:
        values: list[Any] = []
        values.append(event.get("source_order_id"))
        values.extend(event.get("source_order_ids") or [])
        return self._dedupe_identity_values(self._identity_text(value) for value in values)

    def _identity_text(self, value: Any) -> str:
        return " ".join(str(value or "").strip().lower().split())

    def _timeline_title_identity(self, value: Any) -> str:
        text = self._identity_text(value)
        if text in {
            "hearing",
            "court hearing",
            "case hearing",
            "proceeding",
            "proceedings",
            "business",
            "court business",
            "business on date",
            "case proceedings",
        }:
            return "hearing"
        return text

    def _timeline_event_type_identity(self, value: Any) -> str:
        text = self._identity_text(value).replace("-", "_").replace(" ", "_")
        if text in {
            "hearing",
            "court_hearing",
            "hearing_history",
            "business_on_date",
            "business_on_date_entry",
            "proceeding",
            "proceedings",
        }:
            return "hearing"
        return text

    def _dedupe_identity_values(self, values: Iterable[Any]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for value in values:
            text = str(value or "").strip()
            if not text or text in seen:
                continue
            seen.add(text)
            result.append(text)
        return result

    def _signal_duplicate_key(self, change_kind: Any, new_value: Any) -> str:
        return f"{change_kind}:{new_value!r}"

    def _new_pdf_available_count(
        self,
        existing_obligations: list[dict[str, Any]],
        orders: list[LegalCourtOrderDraft],
    ) -> int:
        return len(self._new_pdf_available_refs(existing_obligations, orders))

    def _new_pdf_available_refs(
        self,
        existing_obligations: list[dict[str, Any]],
        orders: list[LegalCourtOrderDraft],
    ) -> list[str]:
        existing_by_order_id = {
            str(obligation.get("source_order_id")): obligation
            for obligation in existing_obligations
            if obligation.get("source_order_id")
        }
        refs: list[str] = []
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
                refs.append(str(order_id))
        return self._dedupe_identity_values(refs)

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
