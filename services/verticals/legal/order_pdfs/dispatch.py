"""Legal order PDF dispatch methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.order_pdfs.dependencies import *


class LegalOrderPdfDispatchMixin:
    """Internal workflow slice mixed into LegalOrderPdfDownloadService."""

    def dispatch_order_pdf_downloads(
        self,
        *,
        business_id: str,
        matter_id: str,
        project_id: str | None,
        orders: list[dict[str, Any]],
        user_id: str | None = None,
    ) -> None:
        """Schedule available provider PDF URLs without blocking confirm/refresh."""
        if not project_id or not orders:
            return

        existing_by_order_id = self._existing_order_actions_by_id(
            business_id=business_id,
            matter_id=matter_id,
        )

        # Also check if the project already has documents for these orders.
        # This handles duplicate dispatches/re-confirm flows without storing
        # the same court order PDF twice.
        existing_project_docs = self._existing_project_order_docs(
            business_id=business_id,
            project_id=project_id,
        )
        matter = self.matter_repository.find_by_id(business_id, matter_id) or {}

        for order in self._dedupe_orders(orders):
            order_id = self._order_identity(order)
            if not order_id:
                logger.warning(
                    "Skipping legal order PDF without stable provider identity",
                    component="LegalOrderPdfDownloadService",
                    operation="dispatch_order_pdf_downloads",
                    business_id=business_id,
                    matter_id=matter_id,
                )
                continue

            existing = existing_by_order_id.get(order_id) or {}
            existing_status = existing.get("source_order_pdf_status")
            if (
                existing.get("source_order_document_id")
                or existing_status == LegalOrderPdfStatus.downloaded.value
            ):
                continue
            if existing_status == LegalOrderPdfStatus.downloading.value:
                if not self._download_claim_is_stale(existing):
                    continue
                self.action_repository.set_order_pdf_status(
                    business_id=business_id,
                    matter_id=matter_id,
                    source_order_id=order_id,
                    pdf_status=LegalOrderPdfStatus.pending.value,
                    download_error="Previous download attempt did not finish; retrying",
                    set_attempted=False,
                )

            # Check if the project already has this order's document.
            existing_doc_id = self._find_existing_order_document_id(
                existing_project_docs,
                order=order,
                order_id=order_id,
                matter=matter,
            )
            if existing_doc_id:
                # Document already exists in project — just link it to this matter without re-downloading
                self._link_existing_order_document(
                    business_id=business_id,
                    matter_id=matter_id,
                    order_id=order_id,
                    order=order,
                    document_id=existing_doc_id,
                )
                continue

            if not self._has_download_source(order, matter=matter):
                self.action_repository.set_order_pdf_status(
                    business_id=business_id,
                    matter_id=matter_id,
                    source_order_id=order_id,
                    pdf_status=LegalOrderPdfStatus.unavailable.value,
                    download_error="Provider did not return a downloadable PDF source",
                )
                continue

            attempted_at = datetime.now(timezone.utc)
            if self.settings.is_production:
                self._queue_order_pdf_download(
                    business_id=business_id,
                    matter_id=matter_id,
                    project_id=project_id,
                    order_id=order_id,
                    order=order,
                    user_id=user_id,
                    attempted_at=attempted_at,
                )
                continue

            claimed = self.action_repository.claim_order_pdf_download(
                business_id=business_id,
                matter_id=matter_id,
                source_order_id=order_id,
                attempted_at=attempted_at,
            )
            if not claimed:
                continue
            self._download_and_store_order_pdf(
                business_id=business_id,
                matter_id=matter_id,
                project_id=project_id,
                order=dict(order),
                order_id=order_id,
                user_id=user_id,
                attempted_at=attempted_at,
            )

    def process_order_pdf_download_message(self, message: dict[str, Any]) -> None:
        """Process one production SQS order-PDF download message."""
        if message.get("action") != "download_legal_order_pdf":
            raise ValueError("Unsupported legal order PDF worker action")

        business_id = self._required_message_string(message, "business_id")
        matter_id = self._required_message_string(message, "matter_id")
        project_id = self._required_message_string(message, "project_id")
        order_id = self._required_message_string(message, "order_id")
        user_id = str(message.get("user_id") or "").strip() or None
        order = self._order_from_download_message(message, order_id=order_id)

        matter = self.matter_repository.find_by_id(business_id, matter_id)
        if not matter:
            logger.warning(
                "Skipping legal order PDF worker message because matter no longer exists",
                component="LegalOrderPdfDownloadService",
                operation="process_order_pdf_download_message",
                business_id=business_id,
                matter_id=matter_id,
                order_id=order_id,
            )
            return

        existing = (
            self._existing_order_actions_by_id(
                business_id=business_id,
                matter_id=matter_id,
            ).get(order_id)
            or {}
        )
        if (
            existing.get("source_order_document_id")
            or existing.get("source_order_pdf_status")
            == LegalOrderPdfStatus.downloaded.value
        ):
            return

        attempted_at = datetime.now(timezone.utc)
        if (
            existing.get("source_order_pdf_status")
            != LegalOrderPdfStatus.downloading.value
        ):
            claimed = self.action_repository.claim_order_pdf_download(
                business_id=business_id,
                matter_id=matter_id,
                source_order_id=order_id,
                attempted_at=attempted_at,
            )
            if not claimed:
                return
        else:
            attempted_at = (
                self._coerce_datetime(
                    existing.get("source_order_download_attempted_at")
                )
                or attempted_at
            )

        self._download_and_store_order_pdf(
            business_id=business_id,
            matter_id=matter_id,
            project_id=project_id,
            order=order,
            order_id=order_id,
            user_id=user_id,
            attempted_at=attempted_at,
        )
