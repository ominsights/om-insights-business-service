"""Provider court-order PDF download orchestration for legal matters."""

from __future__ import annotations

import re
import threading
from datetime import datetime, timezone
from typing import Any

import httpx

from config.settings import Settings
from services.document_processing_trigger import trigger_document_processing
from shared_layer.logging import StructuredLogger

from .models import (
    LegalMatterDocumentLink,
    LegalMatterDocumentRole,
    LegalOrderPdfStatus,
)
from .repository import (
    LegalActionLedgerRepository,
    LegalMatterRepository,
    LegalTimelineRepository,
)

logger = StructuredLogger.get_logger("business-service")

ORDER_PDF_SQS_TODO_MESSAGE_SHAPE: dict[str, Any] = {
    "schema_version": "1.0.0",
    "action": "download_legal_order_pdf",
    "business_id": "<business_id>",
    "matter_id": "<matter_id>",
    "project_id": "<project_id>",
    "order_id": "<provider_order_id>",
    "order_date": "<YYYY-MM-DD>",
    "filename": "<provider_order_filename.pdf>",
    "order_url": "<provider_presigned_pdf_url>",
    "idempotency_key": "legal-order-pdf:<business_id>:<matter_id>:<order_id>",
}


class LegalOrderPdfDownloadService:
    """Downloads provider order PDFs into the matter-owned project.

    Local/dev uses a daemon thread to keep CNR confirmation fast. Production
    needs a dedicated SQS/Lambda worker because Lambda request lifetimes cannot
    safely own fire-and-forget threads.
    """

    def __init__(
        self,
        *,
        settings: Settings,
        document_service: Any,
        matter_repository: LegalMatterRepository,
        timeline_repository: LegalTimelineRepository,
        action_repository: LegalActionLedgerRepository,
    ) -> None:
        self.settings = settings
        self.document_service = document_service
        self.matter_repository = matter_repository
        self.timeline_repository = timeline_repository
        self.action_repository = action_repository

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
        for order in orders:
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
            if existing.get("source_order_document_id") or existing.get("source_order_pdf_status") in {
                LegalOrderPdfStatus.downloading.value,
                LegalOrderPdfStatus.downloaded.value,
            }:
                continue

            order_url = str(order.get("order_url") or "").strip()
            if not order_url:
                self.action_repository.set_order_pdf_status(
                    business_id=business_id,
                    matter_id=matter_id,
                    source_order_id=order_id,
                    pdf_status=LegalOrderPdfStatus.unavailable.value,
                    download_error="Provider did not return a PDF URL",
                )
                continue

            attempted_at = datetime.now(timezone.utc)
            if self.settings.is_production:
                # TODO(prod): publish ORDER_PDF_SQS_TODO_MESSAGE_SHAPE to a
                # dedicated legal-order-PDF queue. The worker must download the
                # provider URL immediately, upload the PDF into project_id,
                # link it to matter_id/order_id, and then call
                # trigger_document_processing for the stored document.
                self._record_production_queue_gap(
                    business_id=business_id,
                    matter_id=matter_id,
                    project_id=project_id,
                    order_id=order_id,
                    order=order,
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
            thread = threading.Thread(
                target=self._download_and_store_order_pdf,
                kwargs={
                    "business_id": business_id,
                    "matter_id": matter_id,
                    "project_id": project_id,
                    "order": dict(order),
                    "order_id": order_id,
                    "user_id": user_id,
                    "attempted_at": attempted_at,
                },
                daemon=True,
            )
            thread.start()

    def _download_and_store_order_pdf(
        self,
        *,
        business_id: str,
        matter_id: str,
        project_id: str,
        order: dict[str, Any],
        order_id: str,
        user_id: str | None,
        attempted_at: datetime,
    ) -> None:
        try:
            content = self._download_pdf(order["order_url"])
            filename = self._order_filename(order, order_id)
            result = self.document_service.upload_document(
                business_id=business_id,
                filename=filename,
                content=content,
                mime_type="application/pdf",
                project_id=project_id,
            )
            document_id = result["document_id"]
            self.matter_repository.append_document_link(
                business_id,
                matter_id,
                LegalMatterDocumentLink(
                    document_id=document_id,
                    role=LegalMatterDocumentRole.order,
                ),
            )
            self.timeline_repository.link_document_to_order(
                business_id=business_id,
                matter_id=matter_id,
                document_id=document_id,
                order_id=order_id,
                order_date=order.get("order_date"),
            )
            self.action_repository.set_order_pdf_status(
                business_id=business_id,
                matter_id=matter_id,
                source_order_id=order_id,
                pdf_status=LegalOrderPdfStatus.downloaded.value,
                document_id=document_id,
                attempted_at=attempted_at,
            )
            self._trigger_processing(
                business_id=business_id,
                matter_id=matter_id,
                project_id=project_id,
                document_id=document_id,
                filename=filename,
                file_size=len(content),
                user_id=user_id,
                order=order,
                order_id=order_id,
            )
            logger.info(
                "Downloaded legal order PDF into matter project",
                component="LegalOrderPdfDownloadService",
                operation="download_order_pdf",
                business_id=business_id,
                matter_id=matter_id,
                project_id=project_id,
                order_id=order_id,
                document_id=document_id,
            )
        except Exception as exc:  # noqa: BLE001 - boundary logs and records provider/runtime failure.
            self.action_repository.set_order_pdf_status(
                business_id=business_id,
                matter_id=matter_id,
                source_order_id=order_id,
                pdf_status=self._failure_status(exc).value,
                download_error=self._error_message(exc),
                attempted_at=attempted_at,
            )
            logger.warning(
                "Legal order PDF download failed",
                component="LegalOrderPdfDownloadService",
                operation="download_order_pdf",
                business_id=business_id,
                matter_id=matter_id,
                order_id=order_id,
                error=str(exc),
            )

    def _download_pdf(self, order_url: str) -> bytes:
        try:
            response = httpx.get(
                order_url,
                follow_redirects=True,
                timeout=self.settings.legal_ecourts_india_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise ValueError("Provider PDF URL timed out before download completed") from exc
        except httpx.RequestError as exc:
            raise ValueError("Provider PDF URL could not be downloaded") from exc
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise ValueError(f"Provider PDF URL returned HTTP {response.status_code}") from exc
        content = response.content
        max_bytes = self.settings.max_file_size_mb * 1024 * 1024
        if len(content) > max_bytes:
            raise ValueError(f"Provider PDF exceeds {self.settings.max_file_size_mb}MB limit")
        if b"%PDF" not in content[:1024]:
            content_type = response.headers.get("content-type")
            if content_type:
                raise ValueError(
                    f"Provider returned non-PDF content ({content_type}; URL may have expired)"
                )
            raise ValueError("Provider returned non-PDF content; URL may have expired")
        return content

    def _trigger_processing(
        self,
        *,
        business_id: str,
        matter_id: str,
        project_id: str,
        document_id: str,
        filename: str,
        file_size: int,
        user_id: str | None,
        order: dict[str, Any],
        order_id: str,
    ) -> None:
        file_ext = filename.rsplit(".", 1)[-1] if "." in filename else "pdf"
        trigger_document_processing(
            {
                "document_id": document_id,
                "user_id": user_id or "system:legal-provider",
                "business_id": business_id,
                "filename": filename,
                "mime_type": "application/pdf",
                "storage_key": f"documents/{business_id}/{document_id}.{file_ext}",
                "file_size": file_size,
                "vertical": "legal",
                "metadata": {
                    "matter_id": matter_id,
                    "project_id": project_id,
                    "source": "provider_auto_download",
                    "source_order_id": order_id,
                    "order_date": order.get("order_date"),
                    "order_number": order.get("order_number"),
                    "source_ref": order.get("source_ref"),
                },
            }
        )

    def _record_production_queue_gap(
        self,
        *,
        business_id: str,
        matter_id: str,
        project_id: str,
        order_id: str,
        order: dict[str, Any],
    ) -> None:
        self.action_repository.set_order_pdf_status(
            business_id=business_id,
            matter_id=matter_id,
            source_order_id=order_id,
            pdf_status=LegalOrderPdfStatus.pending.value,
            attempted_at=datetime.now(timezone.utc),
            set_attempted=False,
        )
        message_shape = {
            **ORDER_PDF_SQS_TODO_MESSAGE_SHAPE,
            "business_id": business_id,
            "matter_id": matter_id,
            "project_id": project_id,
            "order_id": order_id,
            "order_date": order.get("order_date"),
            "filename": self._order_filename(order, order_id),
            "order_url": "<redacted-provider-presigned-url>",
            "idempotency_key": f"legal-order-pdf:{business_id}:{matter_id}:{order_id}",
        }
        logger.warning(
            "Production legal order PDF download worker is not wired yet",
            component="LegalOrderPdfDownloadService",
            operation="dispatch_order_pdf_downloads",
            business_id=business_id,
            matter_id=matter_id,
            order_id=order_id,
            sqs_message_shape=message_shape,
        )

    def _existing_order_actions_by_id(
        self,
        *,
        business_id: str,
        matter_id: str,
    ) -> dict[str, dict[str, Any]]:
        if hasattr(self.action_repository, "list_order_actions_by_matter"):
            actions = self.action_repository.list_order_actions_by_matter(
                business_id=business_id,
                matter_id=matter_id,
            )
        else:
            actions = self.action_repository.list_by_matter(
                business_id=business_id,
                matter_id=matter_id,
            )
        return {
            str(action.get("source_order_id")): action
            for action in actions
            if action.get("source_order_id")
        }

    def _order_identity(self, order: dict[str, Any]) -> str | None:
        return (
            str(order.get("order_id") or order.get("source_ref") or "").strip()
            or None
        )

    def _order_filename(self, order: dict[str, Any], order_id: str) -> str:
        raw_name = (
            order.get("filename")
            or order.get("title")
            or f"court-order-{order.get('order_date') or order_id}"
        )
        base_name = re.sub(r"[^A-Za-z0-9._ -]+", "_", str(raw_name)).strip(" ._")
        if not base_name:
            base_name = f"court-order-{order_id}"
        if not base_name.lower().endswith(".pdf"):
            base_name = f"{base_name}.pdf"
        return base_name[:180]

    def _failure_status(self, exc: Exception) -> LegalOrderPdfStatus:
        message = str(exc).lower()
        if "403" in message or "404" in message or "expired" in message:
            return LegalOrderPdfStatus.unavailable
        return LegalOrderPdfStatus.failed

    def _error_message(self, exc: Exception) -> str:
        return str(exc)[:300] or "Order PDF download failed"
