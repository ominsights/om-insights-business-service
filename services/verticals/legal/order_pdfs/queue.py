"""Legal order PDF queue methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.order_pdfs.dependencies import *


class LegalOrderPdfQueueMixin:
    """Internal workflow slice mixed into LegalOrderPdfDownloadService."""

    def _trigger_processing(
        self,
        *,
        business_id: str,
        matter_id: str,
        matter: dict[str, Any],
        project_id: str,
        document_id: str,
        filename: str,
        file_size: int,
        user_id: str | None,
        order: dict[str, Any],
        order_id: str,
    ) -> None:
        file_ext = filename.rsplit(".", 1)[-1] if "." in filename else "pdf"
        self.processing_trigger_service.trigger_document_processing(
            {
                "document_id": document_id,
                "user_id": user_id or "system:legal-provider",
                "business_id": business_id,
                "filename": filename,
                "mime_type": "application/pdf",
                "storage_key": f"documents/{business_id}/{document_id}.{file_ext}",
                "file_size": file_size,
                "vertical": "legal",
                "metadata": self._order_document_metadata(
                    matter=matter,
                    matter_id=matter_id,
                    project_id=project_id,
                    order=order,
                    order_id=order_id,
                ),
            }
        )

    def _queue_order_pdf_download(
        self,
        *,
        business_id: str,
        matter_id: str,
        project_id: str,
        order_id: str,
        order: dict[str, Any],
        user_id: str | None,
        attempted_at: datetime,
    ) -> None:
        if not self.settings.order_pdf_download_queue_url:
            self._record_production_queue_gap(
                business_id=business_id,
                matter_id=matter_id,
                project_id=project_id,
                order_id=order_id,
                order=order,
            )
            return

        claimed = self.action_repository.claim_order_pdf_download(
            business_id=business_id,
            matter_id=matter_id,
            source_order_id=order_id,
            attempted_at=attempted_at,
        )
        if not claimed:
            return

        message = self._order_pdf_download_message(
            business_id=business_id,
            matter_id=matter_id,
            project_id=project_id,
            order_id=order_id,
            order=order,
            user_id=user_id,
        )
        try:
            self.transport_adapter.send_download_message(
                queue_url=self.settings.order_pdf_download_queue_url,
                message=message,
                message_group_id=f"legal-order-pdf:{business_id}:{matter_id}",
                deduplication_id=message["idempotency_key"],
            )
            logger.info(
                "Queued legal order PDF download",
                component="LegalOrderPdfDownloadService",
                operation="queue_order_pdf_download",
                business_id=business_id,
                matter_id=matter_id,
                order_id=order_id,
                idempotency_key_hash=log_fingerprint(message.get("idempotency_key")),
                **safe_filename_fields(message.get("filename")),
            )
        except Exception as exc:  # noqa: BLE001 - SQS boundary records retryable state.
            self.action_repository.set_order_pdf_status(
                business_id=business_id,
                matter_id=matter_id,
                source_order_id=order_id,
                pdf_status=LegalOrderPdfStatus.failed.value,
                download_error=f"Could not queue order PDF download: {self._error_message(exc)}",
                attempted_at=attempted_at,
            )
            logger.warning(
                "Could not queue legal order PDF download",
                component="LegalOrderPdfDownloadService",
                operation="queue_order_pdf_download",
                business_id=business_id,
                matter_id=matter_id,
                order_id=order_id,
                error=str(exc),
                error_type=exc.__class__.__name__,
                idempotency_key_hash=log_fingerprint(message.get("idempotency_key")),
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
        idempotency_key = f"legal-order-pdf:{business_id}:{project_id}:{order_id}"
        message_shape = {
            **ORDER_PDF_SQS_MESSAGE_SHAPE,
            "business_id": business_id,
            "matter_id": matter_id,
            "project_id": project_id,
            "order_id": order_id,
            "order_date": order.get("order_date"),
            "filename": "<provider_order_filename.pdf>",
            "order_url": "<redacted-provider-presigned-url-or-null>",
            "order_md_endpoint": "/api/partner/case/<cnr>/order-md/<filename>",
            "idempotency_key": "<redacted-stable-dedup-key>",
        }
        logger.warning(
            "Production legal order PDF download worker is not wired yet",
            component="LegalOrderPdfDownloadService",
            operation="dispatch_order_pdf_downloads",
            business_id=business_id,
            matter_id=matter_id,
            order_id=order_id,
            idempotency_key_hash=log_fingerprint(idempotency_key),
            **safe_filename_fields(self._order_filename(order, order_id)),
            sqs_message_shape=message_shape,
        )

    def _order_pdf_download_message(
        self,
        *,
        business_id: str,
        matter_id: str,
        project_id: str,
        order_id: str,
        order: dict[str, Any],
        user_id: str | None,
    ) -> dict[str, Any]:
        provider_filename = self._provider_order_filename(order)
        return {
            "schema_version": ORDER_PDF_SQS_MESSAGE_SCHEMA_VERSION,
            "action": "download_legal_order_pdf",
            "business_id": business_id,
            "matter_id": matter_id,
            "project_id": project_id,
            "order_id": order_id,
            "order_date": order.get("order_date"),
            "filename": provider_filename,
            "order_number": order.get("order_number"),
            "order_url": order.get("order_url"),
            "title": order.get("title"),
            "source_ref": order.get("source_ref"),
            "user_id": user_id,
            "metadata": {
                "document_type": "court_order",
                "matter_id": matter_id,
                "project_id": project_id,
                "source": "provider_auto_download",
            },
            "idempotency_key": f"legal-order-pdf:{business_id}:{project_id}:{order_id}",
        }

    def _order_from_download_message(self, message: dict[str, Any], *, order_id: str) -> dict[str, Any]:
        return {
            "order_id": order_id,
            "order_date": message.get("order_date"),
            "order_number": message.get("order_number"),
            "filename": message.get("filename"),
            "order_url": message.get("order_url"),
            "title": message.get("title"),
            "source_ref": message.get("source_ref"),
        }

    def _required_message_string(self, message: dict[str, Any], key: str) -> str:
        value = str(message.get(key) or "").strip()
        if not value:
            raise ValueError(f"Legal order PDF worker message missing {key}")
        return value
