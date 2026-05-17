"""Document-processing handoff service.

The business action is "this uploaded document should be parsed." File
Processing transport choices stay in FileProcessingAdapter; this service only
builds the canonical handoff message from Business Service document metadata.
"""

from __future__ import annotations

from time import perf_counter
from typing import Any

from shared_layer.logging import StructuredLogger

from services.common.observability import duration_ms
from services.documents.ports import (
    DocumentProcessingMessage,
    DocumentProcessingPort,
    FileProcessingHandoffPort,
)

logger = StructuredLogger.get_logger("business-service")


class DocumentProcessingTriggerService(DocumentProcessingPort):
    """Build worker messages and delegate processing transport to the adapter."""

    def __init__(
        self,
        adapter: FileProcessingHandoffPort,
        *,
        default_bucket: str,
    ) -> None:
        self._adapter = adapter
        self._default_bucket = default_bucket

    def trigger_document_processing(self, document_meta: dict[str, Any]) -> None:
        """Trigger parsing for an uploaded document."""
        message = DocumentProcessingMessage.from_meta(
            document_meta,
            default_bucket=self._default_bucket,
        )
        started_at = perf_counter()
        try:
            self._adapter.trigger_processing(message)
        except Exception as exc:
            logger.warning(
                "Document processing handoff failed",
                component="DocumentProcessingTriggerService",
                operation="trigger_document_processing",
                business_id=message.business_id,
                document_id=message.document_id,
                vertical=message.vertical,
                duration_ms=duration_ms(started_at),
                error_type=exc.__class__.__name__,
            )
            raise
        logger.info(
            "Document processing handoff submitted",
            component="DocumentProcessingTriggerService",
            operation="trigger_document_processing",
            business_id=message.business_id,
            document_id=message.document_id,
            vertical=message.vertical,
            duration_ms=duration_ms(started_at),
        )
