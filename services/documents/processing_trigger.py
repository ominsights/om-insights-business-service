"""Document-processing handoff service.

The business action is "this uploaded document should be parsed." File
Processing transport choices stay in FileProcessingAdapter; this service only
builds the canonical handoff message from Business Service document metadata.
"""

from __future__ import annotations

from typing import Any

from adapters.file_processing_adapter import DocumentProcessingMessage, FileProcessingAdapter


class DocumentProcessingTriggerService:
    """Build worker messages and delegate processing transport to the adapter."""

    def __init__(
        self,
        adapter: FileProcessingAdapter,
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
        self._adapter.trigger_processing(message)
